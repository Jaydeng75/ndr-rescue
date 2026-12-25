"""Durable, idempotent write-back.

1. The decision is saved as a row in `writes`. The row id is the Idempotency-Key.
2. The TMS is called. Any repeat, now or after a restart, sends the same id.
3. A row leaves `pending` only on a definite answer: done, or refused by the TMS.
"""
import json
import logging
import uuid

from . import db, tenants
from .tms import TmsError, TmsUnavailable

log = logging.getLogger("outbox")
DONE_EVENT = {"reattempt": "REATTEMPT_BOOKED", "address": "ADDRESS_UPDATED", "payment-mode": "PREPAID_REQUESTED",
              "rto": "RTO_CONFIRMED", "opt-out": "OPT_OUT_SAVED"}
in_flight: set[str] = set()  # writes being sent right now, so the worker does not send them in parallel


def queue(tenant: str, awb: str, conv: str | None, op: str, payload: dict) -> dict:
    """Save a write. An identical write still in flight for this shipment is reused, not repeated."""
    body = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    same = db.one("SELECT * FROM writes WHERE tenant=? AND awb=? AND op=? AND payload=? AND status='pending'",
                  tenant, awb, op, body)
    if same:
        return same
    key = str(uuid.uuid4())
    db.insert("writes", id=key, tenant=tenant, awb=awb, conv=conv, op=op, payload=body, created_at=db.stamp())
    return db.one("SELECT * FROM writes WHERE id=?", key)


async def deliver(write: dict, deadline: float = 45.0, background: bool = False) -> dict:
    """Send one saved write. Returns the TMS answer. Raises TmsError when refused, TmsUnavailable when
    there is still no answer; in that case the row stays pending and the worker carries on with it."""
    tenant, awb, op = write["tenant"], write["awb"], write["op"]

    def on_retry(attempt: int, problem: str) -> None:
        db.execute("UPDATE writes SET attempts=attempts+1, error=? WHERE id=?", problem, write["id"])
        db.log_event(tenant, awb, "WRITE_RETRY", f"{op}: {problem}, sending again with the same key")

    in_flight.add(write["id"])
    try:
        answer = await tenants.client(tenant).write(awb, op, json.loads(write["payload"]), write["id"],
                                                    deadline=deadline, background=background, on_retry=on_retry)
    except TmsError as exc:
        db.update("writes", {"id": write["id"]}, status="refused", error=str(exc), done_at=db.stamp())
        db.log_event(tenant, awb, "WRITE_REFUSED", f"{op}: {exc.code}")
        raise
    except TmsUnavailable:
        db.log_event(tenant, awb, "WRITE_WAITING", f"{op}: TMS is not answering, will keep trying")
        raise
    finally:
        in_flight.discard(write["id"])
    db.update("writes", {"id": write["id"]}, status="done", response=db.dumps(answer), done_at=db.stamp(), error=None)
    apply_answer(tenant, awb, answer)
    detail = ""
    if op == "reattempt" and answer.get("next_attempt"):
        detail = f"{answer['next_attempt']['date']} {answer['next_attempt']['slot']}"
    elif op == "address":
        detail = f"pincode {json.loads(write['payload'])['pincode']}"
    db.log_event(tenant, awb, DONE_EVENT[op], detail)
    return answer


def apply_answer(tenant: str, awb: str, answer: dict) -> None:
    """Keep our copy of the shipment equal to what the TMS just told us."""
    nxt, addr = answer.get("next_attempt") or {}, answer.get("address") or {}
    db.execute(
        """UPDATE shipments SET status=COALESCE(?,status), next_date=?, next_slot=?,
           payment_mode=COALESCE(?,payment_mode), line1=COALESCE(?,line1), city=COALESCE(?,city),
           pincode=COALESCE(?,pincode), opted_out=MAX(opted_out,?) WHERE tenant=? AND awb=?""",
        answer.get("status"), nxt.get("date"), nxt.get("slot"), answer.get("payment_mode"),
        addr.get("line1"), addr.get("city"), addr.get("pincode"), int(bool(answer.get("opted_out"))), tenant, awb)


def pending() -> list[dict]:
    rows = db.all("SELECT * FROM writes WHERE status='pending' ORDER BY created_at")
    return [r for r in rows if r["id"] not in in_flight]
