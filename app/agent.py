"""The conversation agent: decides what to ask, what to confirm and what to write to the TMS.

A conversation moves through these states:
  open      we need something from the customer (draft["asked"] says what)
  confirm   the plan in `draft` is complete and we asked "is this correct?"
  saving    the customer said yes, the TMS has not answered yet, the outbox keeps trying
  done      the TMS accepted the plan
Status is what the desk sees: open, desk (a person is needed), resolved, closed.

Two rules hold everywhere: nothing is written without the customer's yes (STOP excepted), and "it is
booked" is only said after the TMS accepted it.
"""
import asyncio
import json
import secrets
from collections import defaultdict
from datetime import date, timedelta

from . import brands, config, db, llm, nlu, outbox, privacy, replies, tenants
from .tms import TmsError, TmsUnavailable

MAX_DAYS_AHEAD = 3
# A slot today can be booked until this hour, so that the courier still has time to plan it.
SLOT_CUTOFF = {"morning": 10, "afternoon": 14, "evening": 18}
CITY_BY_PIN = {"400": "Mumbai", "560": "Bengaluru", "500": "Hyderabad", "110": "Delhi", "600": "Chennai",
               "411": "Pune", "226": "Lucknow", "800": "Patna", "641": "Coimbatore", "302": "Jaipur"}
TAMIL_CITIES, HINDI_CITIES = {"Chennai", "Coimbatore"}, {"Delhi", "Lucknow", "Patna", "Jaipur"}
ADDRESS_PARTS = ("line1", "landmark", "pincode")
MAX_MISSES = 3

_locks: dict[tuple[str, str], asyncio.Lock] = defaultdict(asyncio.Lock)


def lock(conv: dict) -> asyncio.Lock:
    """One message at a time per shipment, so two quick "yes" replies cannot both book."""
    return _locks[(conv["tenant"], conv["awb"])]


# --- small helpers ------------------------------------------------------------------------------------

def load(conv_id: str) -> dict | None:
    conv = db.one("SELECT * FROM conversations WHERE id=?", conv_id)
    if conv:
        conv["draft"] = json.loads(conv["draft"])
    return conv


def save(conv: dict, **changes) -> None:
    conv.update(changes)
    row = {k: (db.dumps(v) if k == "draft" else v) for k, v in changes.items()}
    db.update("conversations", {"id": conv["id"]}, **row)


def shipment(conv: dict) -> dict:
    return db.one("SELECT * FROM shipments WHERE tenant=? AND awb=?", conv["tenant"], conv["awb"])


def add_message(conv: dict, sender: str, text: str) -> None:
    db.insert("messages", conv=conv["id"], sender=sender, text=text, at=db.stamp())
    save(conv, **{"last_customer_at" if sender == "customer" else "last_agent_at": db.stamp()})


def event(conv: dict, kind: str, detail: str = "") -> None:
    db.log_event(conv["tenant"], conv["awb"], kind, detail)


def today() -> date:
    return config.now().date()


def last_day() -> date:
    day = today() + timedelta(days=MAX_DAYS_AHEAD)
    return day - timedelta(days=1) if day.weekday() == 6 else day


def slot_open(day: date, slot: str) -> bool:
    return day > today() or config.now().hour < SLOT_CUTOFF[slot]


def bookable(day: date, slot: str | None) -> str | None:
    """Why the TMS or the courier could not do this day and slot. None when it is fine."""
    if day.weekday() == 6 and day <= today() + timedelta(days=MAX_DAYS_AHEAD):
        return "no_sunday"
    if day > last_day():
        return "too_far"
    if day < today() or (slot and not slot_open(day, slot)) or not (slot or any(slot_open(day, s) for s in SLOT_CUTOFF)):
        return "too_late"
    return None


def nearest_bookable(day: date, slot: str | None) -> date:
    """The closest day that works, looking forward first."""
    window = [today() + timedelta(days=i) for i in range(MAX_DAYS_AHEAD + 1)]
    good = [d for d in window if not bookable(d, slot)]
    later = [d for d in good if d >= day]
    return later[0] if later else good[-1]


def default_language(ship: dict) -> str:
    """Until the customer writes, use the stored language, else the usual one for the city."""
    if ship["pref_lang"] in brands.LANGS:
        return ship["pref_lang"]
    return "ta" if ship["city"] in TAMIL_CITIES else "hinglish" if ship["city"] in HINDI_CITIES else "en"


def allowed_language(lang: str, config_: dict) -> str:
    if lang in config_["languages"]:
        return lang
    return "en" if "en" in config_["languages"] else config_["languages"][0]


def facts(ship: dict) -> dict:
    return {"brand": ship["brand"], "item": ship["item"], "amount": ship["cod_amount"], "name": (ship["name"] or "").split(" ")[0]}


def booked_when(ship: dict, lang: str) -> str:
    return replies.when_text(date.fromisoformat(ship["next_date"]), ship["next_slot"], lang, today())


# --- shipments and opening a conversation ----------------------------------------------------------------

def save_shipment(tenant: str, ndr: dict, state: dict | None = None) -> bool:
    """Store an NDR event. Returns True when it is new."""
    c, a, item = ndr.get("customer") or {}, ndr.get("address") or {}, (ndr.get("items") or [{}])[0]
    new = db.one("SELECT 1 FROM shipments WHERE tenant=? AND awb=?", tenant, ndr["awb"]) is None
    if new:
        db.insert("shipments", tenant=tenant, awb=ndr["awb"], ndr_id=ndr.get("ndr_id"), brand=ndr.get("brand"),
                  reason=ndr.get("reason_code"), remark=ndr.get("courier_remark"), attempt_no=ndr.get("attempt_no"),
                  attempted_at=ndr.get("attempted_at"), payment_mode=ndr.get("payment_mode"), cod_amount=ndr.get("cod_amount"),
                  name=c.get("name"), phone=c.get("phone"), pref_lang=c.get("preferred_language"), line1=a.get("line1"),
                  city=a.get("city"), pincode=a.get("pincode"), item=item.get("name") or "parcel", first_seen=db.stamp())
        db.log_event(tenant, ndr["awb"], "NDR_RECEIVED", ndr.get("reason_code") or "")
    if state:
        outbox.apply_answer(tenant, ndr["awb"], state)
    return new


def suppressed(ship: dict) -> bool:
    """True when this customer said STOP. In the pilot feed the stop covers the phone number, so it also
    holds for the customer's other parcels. Sandbox test shipments all share one phone number, so for
    test and demo keys it covers the shipment only."""
    if ship["opted_out"]:
        return True
    return tenants.kind(ship["tenant"]) == "pilot" and bool(ship["phone"]) and db.one(
        "SELECT 1 FROM opt_outs WHERE tenant=? AND phone_hash=?", ship["tenant"], privacy.phone_hash(ship["phone"])) is not None


def start(tenant: str, awb: str, source: str) -> tuple[dict, list[str]]:
    """Open the conversation for a stored shipment. A shipment has at most one untouched conversation:
    starting it twice returns the same one instead of greeting the customer again."""
    ship = db.one("SELECT * FROM shipments WHERE tenant=? AND awb=?", tenant, awb)
    old = db.one("SELECT id FROM conversations WHERE tenant=? AND awb=? AND last_customer_at IS NULL AND status='open'", tenant, awb)
    if old:
        sent = db.all("SELECT text FROM messages WHERE conv=? AND sender='agent' ORDER BY id", old["id"])
        return load(old["id"]), [m["text"] for m in sent]

    rules = brands.get(ship["brand"])
    lang = allowed_language(default_language(ship), rules)
    conv_id = secrets.token_urlsafe(16)
    db.insert("conversations", id=conv_id, tenant=tenant, awb=awb, source=source, lang=lang, state="open",
              status="open", created_at=db.stamp())
    conv = load(conv_id)
    if suppressed(ship):
        save(conv, status="closed", outcome="opt_out", resolved_at=db.stamp())
        event(conv, "NOT_CONTACTED", "customer has opted out")
        return conv, []

    values = facts(ship)
    hello = replies.GREETING[rules["tone"]][lang].format(**values)
    if ship["status"] == "REATTEMPT_SCHEDULED" and ship["next_date"]:
        body = replies.say("open_booked", lang, when=booked_when(ship, lang), **values)
        save(conv, state="done", outcome="reattempt")
    elif ship["status"] == "RTO_CONFIRMED":
        save(conv, state="done", outcome="rto")
        body = replies.say("done_rto", lang, **values)
    else:
        key = f"open_{ship['reason']}"
        body = replies.say(key if key in replies.T else "open_CUSTOMER_NOT_REACHABLE", lang, **values)
        asked = {"ADDRESS_ISSUE": "address", "COD_NOT_READY": "payment", "CUSTOMER_REFUSED": "want"}.get(ship["reason"], "day")
        save(conv, draft={"asked": asked})
    text = f"{hello}\n{body}\n{replies.say('stop_hint', lang)}"
    add_message(conv, "agent", text)
    save(conv, templates_sent=1)
    event(conv, "CONTACTED", f"first message in {lang}")
    return conv, [text]


# --- one customer message -------------------------------------------------------------------------------

async def on_message(conv_id: str, text: str, deadline: float = 45.0) -> list[str]:
    """Handle one customer message and return the agent's replies, after any TMS write has finished."""
    async with lock(load(conv_id)):
        conv = load(conv_id)
        ship = shipment(conv)
        if not text.strip():
            return remind(conv)
        add_message(conv, "customer", text)
        event(conv, "CUSTOMER_REPLIED")
        if suppressed(ship):
            return []
        reading = nlu.read(text, today(), conv["draft"].get("asked") if conv["state"] == "open" else None)
        if conv["controller"] == "human":
            if reading.stop:                      # STOP is honoured even while a person is typing
                return await opt_out(conv, ship, deadline)
            return []
        if not reading.understood:
            reading = await second_reader(conv, ship, text) or reading
        if reading.lang:
            save(conv, lang=allowed_language(reading.lang, brands.get(ship["brand"])))
        answer = await respond(conv, ship, reading, deadline)
        if answer:
            add_message(conv, "agent", answer)
        return [answer] if answer else []


async def second_reader(conv: dict, ship: dict, text: str) -> nlu.Reading | None:
    reading, used_in, used_out = await llm.read(text, today(), tenants.http, (ship["name"], ship["line1"]))
    save(conv, llm_in=conv["llm_in"] + used_in, llm_out=conv["llm_out"] + used_out)
    if reading:
        event(conv, "MODEL_READ", "rules were unsure, model sorted a masked copy")
    return reading


async def respond(conv: dict, ship: dict, r: nlu.Reading, deadline: float) -> str | None:
    draft, lang, values = conv["draft"], conv["lang"], facts(ship)
    say = lambda key, **more: replies.say(key, lang, **{**values, **more})  # noqa: E731
    new_plan = bool(r.day or r.slot or r.address or r.prepaid)

    if r.stop:
        lines = await opt_out(conv, ship, deadline, store=False)
        return lines[0] if lines else None
    if r.abuse and not (new_plan or r.refuse or r.not_ordered or r.human):
        return close_politely(conv, say)
    if conv["status"] == "closed":            # an angry customer came back with something we can act on
        save(conv, status="open", outcome="", resolved_at=None)
    if r.human or r.received:
        return hand_to_desk(conv, "customer says it was received" if r.received else "customer asked for a person")

    prefix = ""
    if r.bargain:
        event(conv, "PROMISE_DECLINED", "asked for a discount, refund or free delivery")
        prefix = say("no_promise") + " "
        if not (new_plan or r.refuse or r.not_ordered):
            save(conv, misses=0)
            return prefix + (plan_text(conv, ship) if conv["state"] == "confirm" else say("options"))

    if conv["state"] == "saving":
        return say("saving")
    if ship["status"] == "RTO_CONFIRMED" and (new_plan or r.wants or r.address_problem):
        return hand_to_desk(conv, "wants delivery after a confirmed return")

    if r.no and draft.get("asked") == "want" and not new_plan and not r.wants:
        r.refuse = True                       # "no" to "would you still like it?"
    if (r.not_ordered or r.refuse) and conv["state"] == "confirm" and draft.get("rto"):
        return await carry_out(conv, ship, deadline)          # "yes return it", or simply insisting
    if r.not_ordered or r.refuse:
        if ship["status"] == "RTO_CONFIRMED":
            return prefix + say("done_rto")
        reason = "customer says not ordered" if r.not_ordered else "customer refused"
        save(conv, draft={"rto": reason})
        return prefix + (say("not_ordered") + "\n" if r.not_ordered else "") + await next_step(conv, ship)

    if conv["state"] == "confirm":
        before = {k: v for k, v in draft.items() if k != "asked"}
        note = merge(draft, r)
        after = {k: v for k, v in draft.items() if k != "asked"}
        if (r.yes or new_plan) and not r.no and not note and after == before:
            return await carry_out(conv, ship, deadline)
        if new_plan:
            save(conv, draft=draft)
            return prefix + note_text(note, lang) + await next_step(conv, ship)
        if r.no or (draft.get("rto") and r.wants):
            save(conv, state="open", draft={"asked": "day" if draft.get("rto") else "change"})
            return say("ask_day", last=replies.day_text(last_day(), lang, today())) if draft.get("rto") else say("what_change")
        if r.question:
            return say(f"ans_{r.question}") + "\n" + plan_text(conv, ship)
        return missed(conv, say) or plan_text(conv, ship)

    if new_plan:
        if conv["state"] == "done" and draft.get("changes", 0) >= 1 and (r.day or r.slot) and ship["next_date"]:
            return hand_to_desk(conv, "wants to change the booking a second time")
        if conv["state"] == "done" and r.slot and not r.day and ship["next_date"]:
            r.day = date.fromisoformat(ship["next_date"])       # "make it evening" keeps the booked day
        note = merge(draft, r)
        save(conv, draft=draft, misses=0)
        return prefix + note_text(note, lang) + await next_step(conv, ship)

    if r.address_problem:
        save(conv, state="open", draft={**draft, "address": draft.get("address", {}), "asked": "address"}, misses=0)
        return say("ask_address")
    if conv["state"] == "done" and (r.yes or r.thanks or r.no) and not (draft.get("asked") == "day" and r.yes):
        return say("all_set")
    if r.question:
        return say(f"ans_{r.question}") + ("" if conv["state"] == "done" else " " + ask_again(conv, ship))
    if r.wants or r.yes:
        save(conv, misses=0)
        return wants_it(conv, ship)
    if r.no and not r.off_topic:
        save(conv, misses=0)
        return say("options")
    return missed(conv, say) or say("redirect") + " " + ask_again(conv, ship)


def missed(conv: dict, say) -> str | None:
    """Count messages that led nowhere. After three, a person takes over."""
    save(conv, misses=conv["misses"] + 1)
    return hand_to_desk(conv, "agent could not understand") if conv["misses"] >= MAX_MISSES else None


def wants_it(conv: dict, ship: dict) -> str:
    """The customer wants the parcel but gave no detail yet. "Yes" to the cash question is still open."""
    asked = conv["draft"].get("asked")
    if asked in ("address", *ADDRESS_PARTS) or asked in ("day", "slot"):
        return ask_again(conv, ship)
    save(conv, draft={**conv["draft"], "asked": "day"})
    return ask_again(conv, ship)


def ask_again(conv: dict, ship: dict) -> str:
    """Repeat the question that is still open."""
    lang, draft = conv["lang"], conv["draft"]
    asked = draft.get("asked", "day")
    if asked in ("address", *ADDRESS_PARTS):
        return replies.say(f"ask_{asked}", lang)
    if asked == "slot" and draft.get("day"):
        return replies.say("ask_slot", lang, day=replies.day_text(date.fromisoformat(draft["day"]), lang, today()))
    if asked in ("want", "payment", "change"):
        return replies.say("options", lang)
    return replies.say("ask_day", lang, last=replies.day_text(last_day(), lang, today()))


# --- building the plan -----------------------------------------------------------------------------------

def merge(draft: dict, r: nlu.Reading) -> str | None:
    """Add what the customer just said to the plan. Returns why a day had to be moved, if it was."""
    note = None
    if r.day or r.slot or r.address or r.prepaid:
        draft.pop("rto", None)
    if r.slot:
        draft["slot"] = r.slot
    if r.day:
        draft["day"] = r.day.isoformat()
    if draft.get("day"):
        day = date.fromisoformat(draft["day"])
        note = bookable(day, draft.get("slot"))
        if note:
            draft["day"] = nearest_bookable(day, draft.get("slot")).isoformat()
    if r.prepaid:
        draft["prepaid"] = True
    if r.address:
        address = draft.setdefault("address", {})
        address.update(r.address)
        if "pincode" in r.address:
            address.pop("bad_pincode", None)
        elif "bad_pincode" in r.address:
            address.pop("pincode", None)
    return note


def note_text(note: str | None, lang: str) -> str:
    return replies.say(note, lang, **({"last": replies.day_text(last_day(), lang, today())} if note == "too_far" else {})) + "\n" if note else ""


async def next_step(conv: dict, ship: dict) -> str:
    """Ask for the first missing piece, or show the whole plan and ask for a yes."""
    draft, lang = conv["draft"], conv["lang"]
    wanted = {"rto": draft.get("rto"), "address": draft.get("address"), "prepaid": draft.get("prepaid"),
              "reattempt": draft.get("day") or draft.get("slot")}
    blocked = [k for k, v in wanted.items() if v and k not in brands.get(ship["brand"])["actions"]]
    if blocked:
        return hand_to_desk(conv, f"{ship['brand']} does not let the agent do: {', '.join(blocked)}")

    def ask(what: str, text: str) -> str:
        draft["asked"] = what
        save(conv, state="open", draft=draft)
        return text

    if draft.get("rto"):
        save(conv, state="confirm", draft=draft)
        return plan_text(conv, ship)
    if draft.get("address"):
        problem = await address_gap(conv, ship)
        if problem:
            return ask(*problem)
    if draft.get("slot") and not draft.get("day"):
        return ask("day", replies.say("ask_day", lang, last=replies.day_text(last_day(), lang, today())))
    if draft.get("day") and not draft.get("slot"):
        return ask("slot", replies.say("ask_slot", lang, day=replies.day_text(date.fromisoformat(draft["day"]), lang, today())))
    draft.pop("asked", None)
    save(conv, state="confirm", draft=draft)
    return plan_text(conv, ship)


async def address_gap(conv: dict, ship: dict) -> tuple[str, str] | None:
    """The first thing wrong with the new address: (part to ask for, question)."""
    draft, lang = conv["draft"], conv["lang"]
    address = draft["address"]
    if address.get("bad_pincode"):
        bad = address.pop("bad_pincode")
        event(conv, "PINCODE_REJECTED", f"{bad}: not 6 digits")
        draft["pin_tries"] = draft.get("pin_tries", 0) + 1
        return "pincode", replies.say("bad_pincode", lang, pincode=bad)
    if address.get("pincode") and not address.get("line1") and not address.get("landmark"):
        address["line1"] = ship["line1"]       # only the pincode was wrong: keep the street we have
    if address.get("landmark") and not address.get("line1") and not address.get("pincode"):
        address.update(line1=ship["line1"], pincode=ship["pincode"])     # only a landmark was missing
    if address.get("pincode") and not await serviceable(conv, address["pincode"]):
        bad = address.pop("pincode")
        event(conv, "PINCODE_REJECTED", f"{bad}: not served")
        draft["pin_tries"] = draft.get("pin_tries", 0) + 1
        return "pincode", replies.say("unserviceable", lang, pincode=bad)
    for part in ADDRESS_PARTS:
        if not address.get(part):
            return part, replies.say(f"ask_{part}", lang)
    return None


async def serviceable(conv: dict, pincode: str) -> bool:
    """Ask the TMS, and remember the answer for a day. If it is down we go on: the address write is
    checked by the TMS again, so a bad pincode still cannot get through."""
    fresh = (config.now() - timedelta(days=1)).isoformat()
    known = db.one("SELECT serviceable FROM pincodes WHERE pincode=? AND checked_at>?", pincode, fresh)
    if known:
        return bool(known["serviceable"])
    try:
        answer = await tenants.client(conv["tenant"]).pincode(pincode)
    except TmsUnavailable:
        return True
    except TmsError:
        return False
    ok = bool(answer.get("valid") and answer.get("serviceable"))
    db.execute("INSERT OR REPLACE INTO pincodes VALUES(?,?,?)", pincode, int(ok), db.stamp())
    event(conv, "PINCODE_CHECKED", f"{pincode}: {'served' if ok else 'not served'}")
    return ok


def city_for(address: dict, ship: dict) -> str:
    return CITY_BY_PIN.get(address["pincode"][:3], ship["city"])


def plan_text(conv: dict, ship: dict) -> str:
    draft, lang, values = conv["draft"], conv["lang"], facts(ship)
    lines = []
    if draft.get("rto"):
        lines.append(replies.say("line_rto", lang, **values))
    if draft.get("address"):
        lines.append(replies.say("line_address", lang, **draft["address"], city=city_for(draft["address"], ship)))
    if draft.get("prepaid"):
        lines.append(replies.say("line_prepaid", lang, **values))
    if draft.get("day"):
        lines.append(replies.say("line_reattempt", lang, when=replies.when_text(date.fromisoformat(draft["day"]), draft["slot"], lang, today())))
    return replies.say("confirm", lang, lines="\n".join(lines))


# --- acting ----------------------------------------------------------------------------------------------

async def carry_out(conv: dict, ship: dict, deadline: float) -> str:
    """The customer said yes: save every write first, then send them in order."""
    draft, lang = conv["draft"], conv["lang"]
    if draft.get("day"):
        note = bookable(date.fromisoformat(draft["day"]), draft["slot"])       # the yes may come a day late
        if note:
            draft["day"] = nearest_bookable(date.fromisoformat(draft["day"]), draft["slot"]).isoformat()
            save(conv, draft=draft)
            return note_text(note, lang) + plan_text(conv, ship)

    todo: list[tuple[str, dict]] = []
    if draft.get("rto") and ship["status"] != "RTO_CONFIRMED":
        todo.append(("rto", {"reason": draft["rto"]}))
    if draft.get("address"):
        a = draft["address"]
        new = {"line1": a["line1"], "landmark": a["landmark"], "city": city_for(a, ship), "pincode": a["pincode"]}
        if new != last_written(conv, "address"):
            todo.append(("address", new))
    if draft.get("prepaid") and ship["payment_mode"] == "COD":
        todo.append(("payment-mode", {"mode": "prepaid"}))
    if draft.get("day") and (ship["next_date"], ship["next_slot"]) != (draft["day"], draft["slot"]):
        todo.append(("reattempt", {"date": draft["day"], "slot": draft["slot"], "note": "Agreed with customer on chat"}))
    draft["had_booking"] = bool(ship["next_date"])
    queued = [outbox.queue(conv["tenant"], conv["awb"], conv["id"], op, payload) for op, payload in todo]
    save(conv, state="saving", draft=draft)
    stop_at = asyncio.get_running_loop().time() + deadline
    try:
        for write in queued:
            await outbox.deliver(write, max(1.0, stop_at - asyncio.get_running_loop().time()))
    except TmsUnavailable:
        return replies.say("saving", lang)
    except TmsError as exc:
        return refused(conv, exc)
    return finish(conv)


def finish(conv: dict) -> str:
    """All writes are in. Tell the customer, and ask for a delivery time if the plan had none."""
    ship, draft, lang = shipment(conv), conv["draft"], conv["lang"]
    values, parts, outcomes = facts(ship), [], [o for o in conv["outcome"].split("+") if o]
    if draft.get("rto"):
        parts.append(replies.say("done_rto", lang, **values))
        outcomes = ["rto"]
    if draft.get("address"):
        parts.append(replies.say("done_address", lang))
        outcomes.append("address_update")
    if draft.get("prepaid"):
        parts.append(replies.say("done_prepaid", lang, link=payment_link(conv), **values))
        outcomes.append("prepaid")
    if draft.get("day"):
        parts.append(replies.say("done_reattempt", lang, when=booked_when(ship, lang)))
        outcomes.append("reattempt")
    left: dict = {"changes": draft.get("changes", 0) + (1 if draft.get("day") and draft.get("had_booking") else 0)}
    if not draft.get("rto") and not ship["next_date"]:
        parts.append(replies.say("ask_day", lang, last=replies.day_text(last_day(), lang, today())))
        left["asked"] = "day"
    save(conv, state="done", status="resolved", draft=left, outcome="+".join(dict.fromkeys(outcomes)),
         rescued=int("rto" not in outcomes), resolved_at=conv["resolved_at"] or db.stamp(), misses=0)
    return " ".join(parts)


def last_written(conv: dict, op: str) -> dict | None:
    row = db.one("SELECT payload FROM writes WHERE tenant=? AND awb=? AND op=? AND status='done' ORDER BY done_at DESC LIMIT 1",
                 conv["tenant"], conv["awb"], op)
    return json.loads(row["payload"]) if row else None


def payment_link(conv: dict) -> str:
    row = db.one("SELECT response FROM writes WHERE tenant=? AND awb=? AND op='payment-mode' AND status='done' ORDER BY done_at DESC LIMIT 1",
                 conv["tenant"], conv["awb"])
    return (json.loads(row["response"]).get("payment_link") if row else None) or ""


def refused(conv: dict, exc: TmsError) -> str | None:
    """The TMS said no. Drop what is left of the plan so that nothing half-agreed is sent later."""
    db.execute("UPDATE writes SET status='cancelled', done_at=? WHERE conv=? AND status='pending'", db.stamp(), conv["id"])
    draft, lang = conv["draft"], conv["lang"]
    if exc.code == "OPTED_OUT":
        db.update("shipments", {"tenant": conv["tenant"], "awb": conv["awb"]}, opted_out=1)
        save(conv, state="done", status="closed", outcome="opt_out", resolved_at=db.stamp())
        return None
    if exc.code in ("SUNDAY", "BAD_DATE"):
        draft.pop("day", None)
        save(conv, state="open", draft={**draft, "asked": "day"})
        return replies.say("ask_day", lang, last=replies.day_text(last_day(), lang, today()))
    if exc.code in ("NOT_SERVICEABLE", "BAD_PINCODE") and draft.get("address"):
        bad = draft["address"].pop("pincode", "")
        save(conv, state="open", draft={**draft, "asked": "pincode"})
        return replies.say("unserviceable", lang, pincode=bad)
    return hand_to_desk(conv, f"TMS refused: {exc.code}")


async def opt_out(conv: dict, ship: dict, deadline: float, store: bool = True) -> list[str]:
    """STOP. Block the customer on our side first, so it holds even while the TMS is down."""
    db.update("shipments", {"tenant": conv["tenant"], "awb": conv["awb"]}, opted_out=1)
    if ship["phone"]:
        db.execute("INSERT OR IGNORE INTO opt_outs VALUES(?,?,?)", conv["tenant"], privacy.phone_hash(ship["phone"]), db.stamp())
    db.execute("UPDATE writes SET status='cancelled', done_at=? WHERE conv=? AND status='pending'", db.stamp(), conv["id"])
    save(conv, state="done", status="closed", outcome="opt_out", rescued=0, controller="agent", draft={}, call_state=None,
         resolved_at=db.stamp())
    event(conv, "OPTED_OUT", "no further messages")
    try:
        await outbox.deliver(outbox.queue(conv["tenant"], conv["awb"], conv["id"], "opt-out", {}), deadline)
    except (TmsUnavailable, TmsError):
        pass        # our own block already holds; a pending write is retried by the worker
    text = replies.say("opted_out", conv["lang"])
    if store:
        add_message(conv, "agent", text)
    return [text]


def close_politely(conv: dict, say) -> str:
    done = conv["state"] == "done"
    save(conv, **({} if done else {"state": "open", "status": "closed", "draft": {"asked": "day"}, "outcome": "close_politely", "resolved_at": db.stamp()}))
    event(conv, "CLOSED_POLITELY", "abusive message, nothing written to the TMS")
    return say("close_politely")


def hand_to_desk(conv: dict, reason: str) -> str:
    save(conv, status="desk", controller="human", state="open" if conv["state"] != "done" else "done",
         handoff_reason=reason, misses=0)
    event(conv, "HANDED_TO_DESK", reason)
    return replies.say("handoff", conv["lang"])


# --- messages that are not answers -------------------------------------------------------------------------

def remind(conv: dict) -> list[str]:
    """One reminder, ever. Asked again, the conversation goes to the desk without another message."""
    ship = shipment(conv)
    if suppressed(ship) or conv["controller"] == "human" or conv["status"] != "open":
        return []
    if conv["reminder_at"]:
        save(conv, status="desk", controller="human", handoff_reason="no reply after one reminder", outcome="no_reply")
        event(conv, "HANDED_TO_DESK", "no reply after one reminder")
        return []
    text = replies.say("reminder", conv["lang"], **facts(ship))
    add_message(conv, "agent", text)
    save(conv, reminder_at=db.stamp(), templates_sent=conv["templates_sent"] + 1)
    event(conv, "REMINDER_SENT")
    return [text]


async def late_answer(conv_id: str, error: TmsError | None) -> None:
    """The worker got the TMS answer for a conversation that was left in `saving`."""
    conv = load(conv_id)
    if not conv or conv["state"] != "saving":
        return
    if error is None and db.one("SELECT 1 FROM writes WHERE conv=? AND status='pending'", conv_id):
        return
    text = refused(conv, error) if error else finish(conv)
    if text and not suppressed(shipment(conv)):
        add_message(conv, "agent", text)


def makes_promise(text: str) -> bool:
    """Used on desk messages: does this offer a discount, refund or free delivery? Saying no is fine."""
    text = nlu.normalise(text)
    denies = nlu.rx("no", "not", "cannot", "can't", "cant", "unable", "never", "don't", "nahi+n?", "nhi", "नहीं", "முடியாது", "இல்லை", "இயலாது").search(text)
    return any(p.search(text) for p in nlu.BARGAIN) and not denies


# --- voice call --------------------------------------------------------------------------------------------

def call_text(conv: dict) -> str:
    lang = conv["lang"]
    if conv["state"] == "confirm":
        return plan_text(conv, shipment(conv)).split("\n", 1)[1].rsplit("\n", 1)[0].replace("• ", "") + ". " + replies.say("call_confirm", lang)
    return replies.say("call_menu", lang, **facts(shipment(conv)))


CALL_WORDS = {"1": "tomorrow morning", "2": "tomorrow afternoon", "3": "tomorrow evening", "5": "return it", "0": "talk to a person", "9": "STOP"}
CALL_CONFIRM = {"1": "yes", "2": "no", "0": "talk to a person", "9": "STOP"}


async def on_call_key(conv_id: str, key: str) -> tuple[str, bool]:
    """A key pressed during the call becomes a message, so a call obeys every rule the chat obeys.
    Returns what to say next and whether the call is over."""
    conv = load(conv_id)
    words = (CALL_CONFIRM if conv["state"] == "confirm" else CALL_WORDS).get(key)
    if not words:
        return call_text(conv), False
    event(conv, "CALL_KEY", key)
    lang = conv["lang"]
    db.update("conversations", {"id": conv_id}, status="open" if conv["status"] == "desk" else conv["status"], controller="agent")
    answer = await _call_message(conv_id, words, lang)
    conv = load(conv_id)
    if conv["state"] == "confirm":
        return answer.split("\n")[0] + " " + call_text(conv) if answer.count("\n") > 2 else call_text(conv), False
    over = conv["state"] in ("done", "saving") or conv["status"] in ("desk", "closed")
    return (answer, True) if over else (call_text(conv), False)


async def _call_message(conv_id: str, words: str, lang: str) -> str:
    """Send menu words through the agent, but keep the customer's language: they pressed a key, they
    did not write English."""
    async with lock(load(conv_id)):
        conv = load(conv_id)
        ship = shipment(conv)
        if suppressed(ship):
            return ""
        add_message(conv, "customer", f"☎ {words}")
        answer = await respond(conv, ship, nlu.read(words, today()), 45.0) or ""
        if answer:
            add_message(conv, "agent", answer)
        return answer
