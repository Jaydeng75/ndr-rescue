"""Background jobs, done in short ticks: sync the NDR feed, contact customers, retry saved writes, remind.

A scheduler calls `tick` about once a minute (Vercel), or our own loop does (one server). A tick does a
little of each job and saves where it stopped, so it can be cut off at any point and carry on next time.
"""
import asyncio
import logging
import time
from datetime import datetime, timedelta

from . import agent, brands, config, db, outbox, shared, simulator, tenants
from .tms import TmsError, TmsUnavailable

log = logging.getLogger("worker")
TICK_SECONDS = 10          # our own loop, when no scheduler is used
TICK_BUDGET = 45           # start no new piece of work after this many seconds
POLL_SECONDS = 50          # new NDRs are found within about a minute
FULL_SWEEP_MINUTES = 30    # and anything the short poll missed within half an hour
PAGES_PER_TICK = 8         # stays inside the 18 calls a minute that background work may use
SIMULATED_PER_TICK = 3
CALL_RINGS_MIN = 1.0


async def tick() -> dict:
    """Run every job once. Two ticks never overlap, and one failing job does not stop the others."""
    async with shared.hold("tick", wait=False) as mine:
        if not mine:
            return {"busy": True}
        stop_at, failed = time.monotonic() + TICK_BUDGET, []
        for job in (retry_writes, follow_up, pilot, simulated_customers, tidy):
            if time.monotonic() >= stop_at:
                break
            try:
                await job(stop_at)
            except (TmsError, TmsUnavailable) as exc:
                failed.append(job.__name__)
                log.warning("%s waits for the TMS: %s", job.__name__, exc)
            except Exception:
                failed.append(job.__name__)
                log.exception("%s failed, will run again", job.__name__)
        return {"busy": False, "failed": failed}


async def loop() -> None:
    while True:
        try:
            await tick()
        except Exception:
            log.exception("tick failed, will run again")
        await asyncio.sleep(TICK_SECONDS)


async def tidy(_: float) -> None:
    shared.forget_old_limits()


# --- the NDR feed ---------------------------------------------------------------------------------------

async def pilot(stop_at: float) -> None:
    """First load the whole feed, then poll for new NDRs and walk the whole feed now and then."""
    tenant = await tenants.ensure("pilot", config.TMS_API_KEY)
    await tenants.ensure("demo")
    if not db.get_state("synced_at"):
        if await walk_feed(tenant, "first_sync", stop_at):
            contact_backlog(tenant)
            db.set_state("synced_at", db.stamp())
            db.set_state("last_sweep", db.stamp())
        return
    if _older_than(db.get_state("last_sync") or db.get_state("synced_at"), POLL_SECONDS / 60):
        for ndr in await tenants.client(tenant).newest_open_ndrs(lambda events: unknown(tenant, events)):
            agent.save_shipment(tenant, ndr)
        db.set_state("last_sync", db.stamp())
    if db.get_state("sweep") or _older_than(db.get_state("last_sweep"), FULL_SWEEP_MINUTES):
        if await walk_feed(tenant, "sweep", stop_at):
            db.set_state("last_sweep", db.stamp())
    await contact_new(tenant)


def unknown(tenant: str, events: list[dict]) -> list[dict]:
    rows = db.all("SELECT awb FROM shipments WHERE tenant=? AND awb=ANY(?)", tenant, [e["awb"] for e in events])
    known = {r["awb"] for r in rows}
    return [e for e in events if e["awb"] not in known]


async def walk_feed(tenant: str, name: str, stop_at: float) -> bool:
    """Read some pages and remember the place. Returns True once the end is reached."""
    place = db.get_state(name) or {"page": 1, "total": None}
    for _ in range(PAGES_PER_TICK):
        if time.monotonic() >= stop_at:
            return False
        events, place["page"], place["total"] = await tenants.client(tenant).open_ndrs_step(place["page"], place["total"])
        for ndr in unknown(tenant, events):
            agent.save_shipment(tenant, ndr)
        if not place["page"]:
            db.set_state(name, None)
            return True
        db.set_state(name, place)
    return False


def contact_backlog(tenant: str) -> None:
    """Contact the newest PILOT_BATCH NDRs. The rest was already open before the pilot; contacting all of
    it at once would flood the desk. Running this twice greets nobody twice."""
    for row in db.all("SELECT awb FROM shipments WHERE tenant=? ORDER BY attempted_at DESC, awb LIMIT ?", tenant, config.PILOT_BATCH):
        agent.start(tenant, row["awb"], "pilot")


async def contact_new(tenant: str) -> None:
    """Greet every shipment that arrived after the first sync and has no conversation yet. Asking the
    database, not a list in memory, means a crash between saving and greeting loses nobody."""
    since = db.get_state("synced_at")
    if not since:
        return
    async with shared.hold(f"contact:{tenant}"):
        for row in db.all("""SELECT awb FROM shipments s WHERE tenant=? AND first_seen>? AND NOT EXISTS(
                             SELECT 1 FROM conversations c WHERE c.tenant=s.tenant AND c.awb=s.awb)""", tenant, since):
            agent.start(tenant, row["awb"], "pilot")


async def fetch_one(tenant: str, awb: str) -> None:
    """Webhook hint: read that NDR from the TMS ourselves, so a forged call cannot create anything."""
    ndr = await tenants.client(tenant).ndr(awb)
    if ndr and ndr.get("status", "open") == "open":
        agent.save_shipment(tenant, ndr)
        await contact_new(tenant)


async def register_webhook(secret: str) -> None:
    """Once per public address. If it fails, polling covers it and the next tick tries again."""
    url = f"{config.PUBLIC_URL}/api/webhooks/tms/{secret}"
    row = db.one("SELECT id FROM tenants WHERE kind='pilot' ORDER BY created_at LIMIT 1")
    if not config.PUBLIC_URL or not row or db.get_state("webhook") == config.PUBLIC_URL:
        return
    try:
        await tenants.client(row["id"]).request("POST", "/v1/webhooks", key=f"webhook-{secret[:8]}", background=True, json={"url": url})
        db.set_state("webhook", config.PUBLIC_URL)
    except (TmsError, TmsUnavailable) as exc:
        log.warning("webhook not registered, polling covers it: %s", exc)


async def simulated_customers(stop_at: float) -> None:
    row = db.one("SELECT id FROM tenants WHERE kind='pilot' ORDER BY created_at LIMIT 1")
    if not row or not db.get_state("synced_at"):
        return
    for _ in range(SIMULATED_PER_TICK):
        if time.monotonic() >= stop_at or not await simulator.one_customer(row["id"]):
            return


# --- unfinished conversations ---------------------------------------------------------------------------

async def retry_writes(stop_at: float = float("inf")) -> None:
    """Send saved writes again. The shipment's lock tells us that no request is sending them right now."""
    for write in outbox.pending():
        conv = agent.load(write["conv"]) if write["conv"] else None
        if time.monotonic() >= stop_at:
            return
        if not conv:
            continue
        async with agent.lock(conv, wait=False) as mine:
            if not mine or db.one("SELECT status FROM writes WHERE id=?", write["id"])["status"] != "pending":
                continue
            error = None
            try:
                await outbox.deliver(write, deadline=20)
            except TmsUnavailable:
                continue
            except TmsError as exc:
                error = exc
            await agent.late_answer(write["conv"], error)


def _older_than(stamp: str | None, minutes: float) -> bool:
    return bool(stamp) and config.now() - datetime.fromisoformat(stamp) >= timedelta(minutes=minutes)


SILENT = """SELECT id, source, last_agent_at, reminder_at, call_at, awb, tenant FROM conversations
            WHERE status='open' AND controller='agent' AND state!='saving' AND source!='eval'
            AND (SELECT sender FROM messages m WHERE m.conv=conversations.id ORDER BY m.id DESC LIMIT 1)!='customer'"""


async def follow_up(stop_at: float = float("inf")) -> None:
    """No reply: one reminder, then (if the brand allows it) one call, then the desk."""
    for row in db.all(SILENT):
        if time.monotonic() >= stop_at:
            return
        if not next_nudge(row):
            continue
        async with agent.lock(row, wait=False) as mine:
            row = db.one(SILENT + " AND id=?", row["id"]) if mine else None      # they may have answered just now
            if row and (nudge := next_nudge(row)):
                nudge(agent.load(row["id"]))


def next_nudge(row: dict):
    """The step that is due for this silent customer, or None."""
    demo = row["source"] == "demo"
    if not row["reminder_at"]:
        return agent.remind if _older_than(row["last_agent_at"], config.DEMO_REMINDER_MIN if demo else config.REMINDER_AFTER_MIN) else None
    if row["call_at"]:
        return after_call if _older_than(row["call_at"], CALL_RINGS_MIN) else None
    return call_or_desk if _older_than(row["reminder_at"], config.DEMO_HANDOFF_MIN if demo else config.HANDOFF_AFTER_MIN) else None


def after_call(conv: dict) -> None:
    if conv["call_state"] == "ringing":
        agent.save(conv, call_state="missed")
        agent.event(conv, "CALL_MISSED")
    if conv["call_state"] != "talking" or _older_than(conv["call_at"], 10):
        agent.remind(conv)      # second time: goes to the desk without a message


def call_or_desk(conv: dict) -> None:
    ring(conv) if brands.get(agent.shipment(conv)["brand"])["voice_call"] else agent.remind(conv)


def ring(conv: dict) -> None:
    agent.save(conv, call_at=db.stamp(), call_state="ringing")
    agent.event(conv, "CALL_STARTED", f"voice call in {conv['lang']}")
