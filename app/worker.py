"""Background jobs: sync the NDR feed, contact customers, retry saved writes, send reminders."""
import asyncio
import logging
from datetime import datetime, timedelta

from . import agent, brands, config, db, outbox, tenants
from .tms import TmsError, TmsUnavailable

log = logging.getLogger("worker")
POLL_SECONDS = 60          # new NDRs are found within a minute
FULL_SWEEP_SECONDS = 1800  # and anything the short poll missed within half an hour
TICK_SECONDS = 5
CALL_RINGS_MIN = 1.0
last_sync: dict[str, str] = {}


async def forever(name: str, seconds: float, job) -> None:
    """Run a job again and again. One failure is logged and never stops the loop."""
    while True:
        try:
            await job()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("%s failed, will run again", name)
        await asyncio.sleep(seconds)


def _known(tenant: str):
    return lambda awb: db.one("SELECT 1 FROM shipments WHERE tenant=? AND awb=?", tenant, awb) is not None


async def first_sync(tenant: str) -> None:
    """Load every open NDR, then contact the newest PILOT_BATCH of them. The rest is the backlog that
    was already open before the pilot; contacting all of it at once would flood the desk."""
    async for ndr in tenants.client(tenant).iter_open_ndrs():
        agent.save_shipment(tenant, ndr)
    batch = db.all("SELECT awb FROM shipments WHERE tenant=? ORDER BY attempted_at DESC LIMIT ?", tenant, config.PILOT_BATCH)
    for row in batch:
        agent.start(tenant, row["awb"], "pilot")
    last_sync[tenant] = db.stamp()


async def poll_new(tenant: str) -> None:
    """New NDRs are contacted straight away."""
    for ndr in await tenants.client(tenant).newest_open_ndrs(_known(tenant)):
        if agent.save_shipment(tenant, ndr):
            agent.start(tenant, ndr["awb"], "pilot")
    last_sync[tenant] = db.stamp()


async def full_sweep(tenant: str) -> None:
    async for ndr in tenants.client(tenant).iter_open_ndrs():
        if agent.save_shipment(tenant, ndr):
            agent.start(tenant, ndr["awb"], "pilot")


async def fetch_one(tenant: str, awb: str) -> None:
    """Webhook hint: read that NDR from the TMS ourselves, so a forged call cannot create anything."""
    ndr = await tenants.client(tenant).ndr(awb)
    if ndr and ndr.get("status", "open") == "open" and agent.save_shipment(tenant, ndr):
        agent.start(tenant, awb, "pilot")


async def retry_writes() -> None:
    for write in outbox.pending():
        conv = agent.load(write["conv"]) if write["conv"] else None
        error = None
        if conv:
            async with agent.lock(conv):
                try:
                    await outbox.deliver(write, deadline=20)
                except TmsUnavailable:
                    continue
                except TmsError as exc:
                    error = exc
                await agent.late_answer(write["conv"], error)


def _older_than(stamp: str | None, minutes: float) -> bool:
    return bool(stamp) and config.now() - datetime.fromisoformat(stamp) >= timedelta(minutes=minutes)


async def follow_up() -> None:
    """No reply: one reminder, then (if the brand allows it) one call, then the desk."""
    rows = db.all("""SELECT id, source, last_agent_at, reminder_at, call_at, awb, tenant FROM conversations
                     WHERE status='open' AND controller='agent' AND state!='saving' AND source!='eval'
                     AND (SELECT sender FROM messages m WHERE m.conv=conversations.id ORDER BY m.id DESC LIMIT 1)!='customer'""")
    for row in rows:
        demo = row["source"] == "demo"
        remind_after = config.DEMO_REMINDER_MIN if demo else config.REMINDER_AFTER_MIN
        desk_after = config.DEMO_HANDOFF_MIN if demo else config.HANDOFF_AFTER_MIN
        conv = agent.load(row["id"])
        if not row["reminder_at"]:
            if _older_than(row["last_agent_at"], remind_after):
                agent.remind(conv)
        elif row["call_at"]:
            if _older_than(row["call_at"], CALL_RINGS_MIN):
                if conv["call_state"] == "ringing":
                    agent.save(conv, call_state="missed")
                    agent.event(conv, "CALL_MISSED")
                if conv["call_state"] != "talking" or _older_than(row["call_at"], 10):
                    agent.remind(conv)      # second time: goes to the desk without a message
        elif _older_than(row["reminder_at"], desk_after):
            if brands.get(agent.shipment(conv)["brand"])["voice_call"]:
                ring(conv)
            else:
                agent.remind(conv)


def ring(conv: dict) -> None:
    agent.save(conv, call_at=db.stamp(), call_state="ringing")
    agent.event(conv, "CALL_STARTED", f"voice call in {conv['lang']}")


async def register_webhook(tenant: str, secret: str) -> None:
    if config.PUBLIC_URL:
        try:
            await tenants.client(tenant).request("POST", "/v1/webhooks", key=f"webhook-{secret[:8]}", background=True,
                                                 json={"url": f"{config.PUBLIC_URL}/api/webhooks/tms/{secret}"})
        except (TmsError, TmsUnavailable) as exc:
            log.warning("webhook not registered, polling covers it: %s", exc)


async def run_pilot(secret: str) -> None:
    """Set up the pilot tenant, then keep all jobs running."""
    from . import simulator
    while True:
        try:
            tenant = await tenants.ensure("pilot", config.TMS_API_KEY)
            await tenants.ensure("demo")
            if not db.one("SELECT 1 FROM conversations WHERE tenant=? LIMIT 1", tenant):
                await first_sync(tenant)
            break
        except (TmsError, TmsUnavailable) as exc:
            log.warning("pilot setup waits for the TMS: %s", exc)
            await asyncio.sleep(15)
    await register_webhook(tenant, secret)

    async def sweep_later() -> None:
        await asyncio.sleep(FULL_SWEEP_SECONDS)
        await full_sweep(tenant)

    await asyncio.gather(
        forever("poll", POLL_SECONDS, lambda: poll_new(tenant)),
        forever("sweep", 1, sweep_later),
        forever("simulated customers", 12, lambda: simulator.one_customer(tenant)))
