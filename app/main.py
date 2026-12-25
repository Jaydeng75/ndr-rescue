"""HTTP routes. The logic lives in agent.py, outbox.py and worker.py."""
import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import agent, auth, brands, config, db, metrics, privacy, shared, tenants, worker
from .tms import TmsError, TmsUnavailable

WEB = Path(__file__).parent.parent / "web"
WEBHOOK_SECRET = auth.sign("webhook")[:32]
TICK_SECRET = auth.sign("tick")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
for handler in logging.getLogger().handlers:
    handler.addFilter(privacy.MaskingFilter())


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.connect()
    tenants.reset()
    tasks = []
    async with httpx.AsyncClient(limits=httpx.Limits(max_connections=50)) as http:
        tenants.http = http
        if config.BACKGROUND_JOBS:
            tasks = [asyncio.create_task(worker.loop())]
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


app = FastAPI(title="NDR Rescue", lifespan=lifespan, docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    if not request.url.path.startswith("/api/docs"):
        response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def caller(request: Request) -> str:
    """Vercel sets this header itself and drops whatever the visitor sent under that name."""
    if config.ON_VERCEL:
        return request.headers.get("x-real-ip", "?")
    return request.client.host if request.client else "?"


@app.get("/healthz")
def healthz():
    pending = db.one("SELECT COUNT(*) AS n FROM writes WHERE status='pending'")["n"]
    return {"ok": True, "pending_writes": pending, "last_sync": db.get_state("last_sync") or db.get_state("synced_at")}


# --- test hooks ---------------------------------------------------------------------------------------------

class EvalStart(BaseModel):
    awb: str = Field(min_length=1, max_length=64)
    tms_api_key: str = Field(min_length=1, max_length=200)


class Text(BaseModel):
    text: str = Field(max_length=2000)


def eval_enabled() -> None:
    if not config.EVAL_HOOKS:
        raise HTTPException(404)


def as_messages(texts: list[str]) -> list[dict]:
    return [{"text": t} for t in texts]


async def open_shipment(tenant: str, awb: str) -> None:
    """Read the NDR and the shipment. The shipment tells us about an earlier STOP or booking, which the
    NDR feed does not show."""
    client = tenants.client(tenant)
    try:
        ndr, state = await asyncio.gather(client.ndr(awb), client.shipment(awb))
    except TmsError as exc:
        raise HTTPException(404 if exc.status == 404 else 502 if exc.status >= 500 else 400, f"TMS: {exc.code}")
    except TmsUnavailable:
        raise HTTPException(503, "The TMS is not answering, please try again")
    if not ndr:
        raise HTTPException(404, "No NDR for this AWB")
    agent.save_shipment(tenant, ndr, state)


@app.post("/api/eval/conversations", dependencies=[Depends(eval_enabled)])
async def eval_start(body: EvalStart):
    tenant = tenants.register(body.tms_api_key, "eval")
    await open_shipment(tenant, body.awb)
    async with shared.hold(f"{tenant}:{body.awb}"):
        conv, texts = agent.start(tenant, body.awb, "eval")
    return {"conversation_id": conv["id"], "messages": as_messages(texts)}


@app.post("/api/eval/conversations/{conv_id}/messages", dependencies=[Depends(eval_enabled)])
async def eval_message(conv_id: str, body: Text):
    conv = agent.load(conv_id)
    if not conv or conv["source"] != "eval":
        raise HTTPException(404, "No such conversation")
    return {"messages": as_messages(await agent.on_message(conv_id, body.text))}


# --- TMS webhook --------------------------------------------------------------------------------------------

@app.post("/api/webhooks/tms/{secret}")
async def tms_webhook(secret: str, body: dict = Body(...)):
    """Only a hint: the worker reads the NDR from the TMS itself. Polling covers lost calls."""
    if not secrets.compare_digest(secret.encode(), WEBHOOK_SECRET.encode()):
        raise HTTPException(404)
    data = body.get("data") if isinstance(body.get("data"), dict) else body
    awb = data.get("awb") or (data.get("ndr") or {}).get("awb") if isinstance(data, dict) else None
    row = db.one("SELECT id FROM tenants WHERE kind='pilot' LIMIT 1")
    if awb and row:
        await worker.fetch_one(row["id"], str(awb)[:64])
    return {"ok": True}


# --- scheduled jobs -----------------------------------------------------------------------------------------

@app.post("/api/jobs/tick")
async def jobs_tick(request: Request):
    """Called by the scheduler once a minute, and every 10 seconds while a write is waiting."""
    given = request.headers.get("authorization", "")
    if not secrets.compare_digest(given.encode(), f"Bearer {TICK_SECRET}".encode()):
        raise HTTPException(404)
    await worker.register_webhook(WEBHOOK_SECRET)
    return await worker.tick()


# --- customer chat --------------------------------------------------------------------------------------------

chat_throttle = auth.Throttle("chat", 30, 60)
demo_throttle = auth.Throttle("demo", 6, 300)
REASONS = ("CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "FUTURE_DELIVERY_REQUESTED", "CUSTOMER_REFUSED", "COD_NOT_READY")


class DemoStart(BaseModel):
    reason: str
    language: str
    name: str = Field(default="Asha", max_length=40)


@app.post("/api/demo")
async def demo_start(body: DemoStart, request: Request):
    """Create a fresh NDR in our demo sandbox and open the chat for it."""
    demo_throttle.check(caller(request))
    if body.reason not in REASONS or body.language not in brands.LANGS:
        raise HTTPException(422, "Unknown reason or language")
    try:
        tenant = await tenants.ensure("demo")
        ndr = await tenants.client(tenant).request(
            "POST", "/v1/sandbox/ndr", key=secrets.token_hex(8), deadline=25,
            json={"reason_code": body.reason, "language": body.language, "customer_name": body.name.strip() or "Asha"})
    except (TmsError, TmsUnavailable):
        raise HTTPException(503, "The TMS sandbox is not answering, please try again")
    agent.save_shipment(tenant, ndr)
    conv, _ = agent.start(tenant, ndr["awb"], "demo")
    return {"id": conv["id"]}


def chat_of(conv_id: str) -> dict:
    conv = agent.load(conv_id)
    if not conv or conv["source"] == "eval":
        raise HTTPException(404, "This chat does not exist")
    return conv


@app.get("/api/chat/{conv_id}")
def chat_read(conv_id: str, after: int = 0):
    conv = chat_of(conv_id)
    ship = agent.shipment(conv)
    return {"brand": ship["brand"], "lang": conv["lang"], "with_person": conv["controller"] == "human",
            "opted_out": bool(ship["opted_out"]), "call": conv["call_state"],
            "messages": db.all("SELECT id, sender, text, at FROM messages WHERE conv=? AND id>? ORDER BY id", conv_id, after)}


@app.post("/api/chat/{conv_id}")
async def chat_send(conv_id: str, body: Text, request: Request):
    chat_throttle.check(caller(request))
    chat_of(conv_id)
    if not body.text.strip():
        raise HTTPException(422, "Empty message")
    await agent.on_message(conv_id, body.text)
    return {"ok": True}


@app.post("/api/chat/{conv_id}/call")
async def chat_call(conv_id: str, request: Request, action: str = Body(embed=True)):
    """The browser phone: answer, decline, or a pressed key."""
    chat_throttle.check(caller(request))
    conv = chat_of(conv_id)
    if action == "answer" and conv["call_state"] == "ringing":
        agent.save(conv, call_state="talking")
        agent.event(conv, "CALL_ANSWERED")
        return {"say": agent.call_text(conv), "lang": conv["lang"], "over": False}
    if action == "hangup" and conv["call_state"] in ("ringing", "talking"):
        agent.save(conv, call_state="ended")
        agent.event(conv, "CALL_ENDED")
        return {"over": True}
    if len(action) == 1 and action in "0123456789" and conv["call_state"] == "talking":
        text, over = await agent.on_call_key(conv_id, action)
        if over:
            agent.save(agent.load(conv_id), call_state="ended")
            agent.event(conv, "CALL_ENDED")
        return {"say": text, "lang": conv["lang"], "over": over}
    raise HTTPException(409, "There is no call to do that on")


# --- ops console --------------------------------------------------------------------------------------------

login_throttle = auth.Throttle("login", 10, 300)
SOURCES = {"live": ["pilot", "simulated", "demo"], "pilot": ["pilot", "simulated"], "demo": ["demo"], "eval": ["eval"]}
desk = [Depends(auth.require_desk)]


@app.post("/api/desk/login")
def desk_login(request: Request, response: Response, user: str = Body(), password: str = Body()):
    login_throttle.check(caller(request))
    if not auth.check_password(user, password):
        raise HTTPException(401, "Wrong user name or password")
    response.set_cookie(auth.COOKIE, auth.make_cookie(), httponly=True, samesite="strict", max_age=auth.HOURS * 3600,
                        secure=config.PUBLIC_URL.startswith("https"))
    return {"ok": True}


@app.post("/api/desk/logout")
def desk_logout(response: Response):
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


@app.get("/api/desk/conversations", dependencies=desk)
def desk_list(source: str = "live", status: str = "", reason: str = "", brand: str = "", lang: str = "", q: str = "", limit: int = 200):
    sources = SOURCES.get(source, SOURCES["live"])
    where, args = [f"c.source IN ({','.join('?' * len(sources))})"], list(sources)
    for column, value in (("c.status", status), ("s.reason", reason), ("s.brand", brand), ("c.lang", lang)):
        if value:
            where.append(f"{column}=?")
            args.append(value)
    if q:
        where.append("(s.awb ILIKE ? OR s.name ILIKE ? OR s.city ILIKE ?)")
        args += [f"%{q}%"] * 3
    rows = db.all(f"""SELECT c.id, c.awb, c.source, c.lang, c.status, c.controller, c.outcome, c.rescued, c.created_at,
                      c.last_customer_at, c.resolved_at, c.handoff_reason, s.brand, s.reason, s.name, s.city, s.attempt_no, s.attempted_at,
                      s.next_date, s.next_slot, (SELECT text FROM messages m WHERE m.conv=c.id ORDER BY id DESC LIMIT 1) AS last_text
                      FROM conversations c JOIN shipments s ON s.tenant=c.tenant AND s.awb=c.awb WHERE {' AND '.join(where)}
                      ORDER BY c.status='desk' DESC, COALESCE(c.last_customer_at, c.created_at) DESC LIMIT ?""", *args, min(limit, 500))
    counts = db.all(f"SELECT status, COUNT(*) AS n FROM conversations WHERE source IN ({','.join('?' * len(sources))}) GROUP BY status", *sources)
    return {"rows": rows, "counts": {c["status"]: c["n"] for c in counts}, "brands": brands.names()}


@app.get("/api/desk/metrics", dependencies=desk)
def desk_metrics(source: str = "live"):
    backlog = db.one("""SELECT COUNT(*) AS n FROM shipments s JOIN tenants t ON t.id=s.tenant AND t.kind='pilot'
                        WHERE NOT EXISTS(SELECT 1 FROM conversations c WHERE c.tenant=s.tenant AND c.awb=s.awb)""")["n"]
    return {**metrics.compute(SOURCES.get(source, SOURCES["live"])), "backlog": backlog,
            "pending_writes": db.one("SELECT COUNT(*) AS n FROM writes WHERE status='pending'")["n"],
            "last_sync": db.get_state("last_sync") or db.get_state("synced_at")}


def conversation(conv_id: str) -> dict:
    conv = agent.load(conv_id)
    if not conv:
        raise HTTPException(404, "No such conversation")
    return conv


@app.get("/api/desk/conversations/{conv_id}", dependencies=desk)
def desk_view(conv_id: str):
    conv = conversation(conv_id)
    ship = agent.shipment(conv)
    ship.pop("tenant")
    ship["phone"] = privacy.mask_phone(ship["phone"])
    return {"conversation": {k: conv[k] for k in ("id", "awb", "source", "lang", "state", "status", "controller", "outcome", "rescued",
                                                  "handoff_reason", "call_state", "created_at", "resolved_at")},
            "shipment": ship,
            "messages": db.all("SELECT id, sender, text, at FROM messages WHERE conv=? ORDER BY id", conv_id),
            "timeline": db.all("SELECT kind, detail, at FROM events WHERE tenant=? AND awb=? ORDER BY id", conv["tenant"], conv["awb"]),
            "writes": db.all("SELECT id, op, payload, status, attempts, error, created_at, done_at FROM writes WHERE tenant=? AND awb=? ORDER BY created_at",
                             conv["tenant"], conv["awb"])}


@app.get("/api/desk/conversations/{conv_id}/tms", dependencies=desk)
async def desk_tms(conv_id: str):
    """What the TMS itself says right now, to compare with our own timeline."""
    conv = conversation(conv_id)
    try:
        answer = await tenants.client(conv["tenant"]).shipment(conv["awb"])
    except (TmsError, TmsUnavailable) as exc:
        raise HTTPException(503, f"TMS did not answer: {exc}")
    return {k: answer.get(k) for k in ("status", "next_attempt", "address", "payment_mode", "opted_out", "timeline")}


@app.post("/api/desk/conversations/{conv_id}/takeover", dependencies=desk)
async def desk_takeover(conv_id: str):
    async with agent.lock(conversation(conv_id)):
        conv = conversation(conv_id)
        agent.save(conv, controller="human", call_state=None)
        agent.event(conv, "DESK_TOOK_OVER")
    return {"ok": True}


@app.post("/api/desk/conversations/{conv_id}/release", dependencies=desk)
async def desk_release(conv_id: str):
    async with agent.lock(conversation(conv_id)):
        conv = conversation(conv_id)
        agent.save(conv, controller="agent", handoff_reason=None, status="open" if conv["status"] == "desk" else conv["status"])
        agent.event(conv, "RETURNED_TO_AGENT")
    return {"ok": True}


@app.post("/api/desk/conversations/{conv_id}/messages", dependencies=desk)
async def desk_message(conv_id: str, body: Text):
    async with agent.lock(conversation(conv_id)):
        conv = conversation(conv_id)
        if agent.suppressed(agent.shipment(conv)):
            raise HTTPException(409, "This customer said STOP. No more messages can be sent.")
        if conv["controller"] != "human":
            raise HTTPException(409, "Take over the conversation first")
        if agent.makes_promise(body.text):
            raise HTTPException(422, "This looks like a promise of a discount, refund or free delivery. Brands do not allow that.")
        if not body.text.strip():
            raise HTTPException(422, "Empty message")
        agent.add_message(conv, "desk", body.text.strip())
        agent.event(conv, "DESK_MESSAGE")
    return {"ok": True}


@app.post("/api/desk/conversations/{conv_id}/resolve", dependencies=desk)
async def desk_resolve(conv_id: str):
    async with agent.lock(conversation(conv_id)):
        conv = conversation(conv_id)
        agent.save(conv, status="resolved", controller="agent", state="done", draft={}, resolved_at=db.stamp(),
                   outcome=conv["outcome"] if conv["outcome"] not in ("", "no_reply") else "handled_by_desk")
        agent.event(conv, "RESOLVED_BY_DESK")
    return {"ok": True}


@app.post("/api/desk/conversations/{conv_id}/plan", dependencies=desk)
async def desk_plan(conv_id: str, day: str = Body(), slot: str = Body()):
    """The desk books a re-attempt it agreed with the customer. Same outbox and same date rules."""
    from datetime import date
    async with agent.lock(conversation(conv_id)):
        conv = conversation(conv_id)
        ship = agent.shipment(conv)
        try:
            chosen = date.fromisoformat(day)
        except ValueError:
            raise HTTPException(422, "Bad date")
        if slot not in agent.SLOT_CUTOFF or agent.bookable(chosen, slot):
            raise HTTPException(422, "Choose a day from today to 3 days ahead, not a Sunday, and a time that has not passed")
        if agent.suppressed(ship) or ship["status"] == "RTO_CONFIRMED":
            raise HTTPException(409, "This shipment can no longer be booked")
        agent.save(conv, draft={**conv["draft"], "rto": None, "day": day, "slot": slot})
        agent.event(conv, "DESK_BOOKED", f"{day} {slot}")
        text = await agent.carry_out(conv, ship, 30)
        if text:
            agent.add_message(conv, "agent", text)
    return {"ok": True}


@app.post("/api/desk/conversations/{conv_id}/call", dependencies=desk)
async def desk_call(conv_id: str):
    async with agent.lock(conversation(conv_id)):
        conv = conversation(conv_id)
        if agent.suppressed(agent.shipment(conv)):
            raise HTTPException(409, "This customer said STOP. No calls can be made.")
        worker.ring(conv)
    return {"ok": True}


@app.get("/api/desk/brands", dependencies=desk)
def desk_brands():
    return {"brands": {n: brands.get(n) for n in brands.names()}, "actions": brands.ACTIONS, "languages": brands.LANGS}


@app.put("/api/desk/brands/{name}", dependencies=desk)
def desk_brand_save(name: str, body: dict = Body(...)):
    if name not in brands.names():
        raise HTTPException(404, "No such brand")
    return brands.save(name, body)


# --- pages --------------------------------------------------------------------------------------------------

@app.get("/")
def home():
    return FileResponse(WEB / "index.html")


@app.get("/c/{conv_id}")
def chat_page(conv_id: str):
    return FileResponse(WEB / "chat.html")


@app.get("/console")
def console_page():
    return FileResponse(WEB / "console.html")
