"""TMS client and outbox under failure."""
import asyncio
import json
import time
from datetime import timedelta

import httpx
import pytest

from app import agent, config, db, outbox, shared, tenants, worker
from app.shared import RateLimiter
from app.tms import TmsClient, TmsError, TmsUnavailable
from tests.conftest import MONDAY, World


def test_retries_500_and_429_then_succeeds(world):
    world.tms.add("A1")
    world.tms.script = ["500", "429", "500", "ok"]
    assert asyncio.run(world.client.shipment("A1"))["awb"] == "A1"
    assert len(world.tms.calls) == 4


def test_refusals_are_not_retried(world):
    with pytest.raises(TmsError) as exc:
        asyncio.run(world.client.shipment("NOPE"))
    assert exc.value.code == "NOT_FOUND" and len(world.tms.calls) == 1


def test_write_without_key_is_impossible(world):
    with pytest.raises(ValueError):
        asyncio.run(world.client.request("POST", "/v1/shipments/A1/rto", json={}))


def test_lost_answer_does_not_book_twice(world):
    """The TMS does the work but its answer is lost, twice. The repeat must not add a second booking."""
    world.open()
    world.say("tomorrow evening")
    world.tms.script = ["lose", "500", "lose", "ok"]
    assert "booked" in world.say("yes")
    assert world.tms.count("A1", "reattempt") == 1
    keys = db.all("SELECT * FROM writes")
    assert len(keys) == 1 and keys[0]["status"] == "done" and keys[0]["attempts"] == 3


def test_every_retry_sends_the_same_key(world):
    seen = []

    def handler(request):
        seen.append(request.headers["Idempotency-Key"])
        return httpx.Response(500 if len(seen) < 3 else 200, json={})
    client = TmsClient("k", httpx.AsyncClient(transport=httpx.MockTransport(handler)), backoff=0.001)
    asyncio.run(client.write("A1", "rto", {"reason": "x"}, "key-1"))
    assert seen == ["key-1"] * 3


def test_outage_keeps_the_write_and_the_worker_finishes_it(world):
    world.open()
    world.say("tomorrow evening")
    world.tms.script = ["500"] * 500
    answer = world.say("yes", deadline=0.05)
    assert "still saving" in answer and "booked" not in answer
    assert world.now_conv["state"] == "saving"
    assert "still saving" in world.say("yes") and len(db.all("SELECT * FROM writes")) == 1
    world.tms.script = []
    asyncio.run(worker.retry_writes())
    assert world.tms.count("A1", "reattempt") == 1
    assert world.now_conv["status"] == "resolved"
    assert "booked" in db.all("SELECT text FROM messages ORDER BY id")[-1]["text"]


def test_saved_writes_survive_a_restart(world):
    world.open()
    write = outbox.queue(world.tenant, "A1", world.conv["id"], "rto", {"reason": "x"})
    assert [w["id"] for w in outbox.pending()] == [write["id"]]
    assert outbox.queue(world.tenant, "A1", world.conv["id"], "rto", {"reason": "x"})["id"] == write["id"]


def test_two_quick_yes_messages_book_once(world):
    world.open()
    world.say("tomorrow evening")

    async def both():
        return await asyncio.gather(agent.on_message(world.conv["id"], "yes"), agent.on_message(world.conv["id"], "yes"))
    asyncio.run(both())
    assert world.tms.count("A1", "reattempt") == 1


def test_rate_limiter_holds_the_limit_and_keeps_a_reserve(world):
    async def run():
        one, two = (RateLimiter("k", 6, reserve=3, period=1.0) for _ in range(2))     # two copies of the app
        start = time.monotonic()
        for limiter in (one, two, one):
            await limiter.wait(background=True)
        for limiter in (two, one, two):
            await limiter.wait()              # the reserve lets customers through at once
        quick = time.monotonic() - start
        await one.wait()                      # the seventh has to wait for the window
        return quick, time.monotonic() - start
    quick, full = asyncio.run(run())
    assert quick < 0.5 and full >= 0.95


def test_a_429_pauses_every_copy(world):
    async def run():
        RateLimiter("k", 6).pause(0.5)
        start = time.monotonic()
        await RateLimiter("k", 6).wait()
        return time.monotonic() - start
    assert asyncio.run(run()) >= 0.45


def test_lock_lets_one_in_and_survives_a_crash(world, monkeypatch):
    async def run():
        async with shared.hold("x") as first, shared.hold("x", wait=False) as second:
            assert first and not second
        async with shared.hold("x", wait=False) as third:
            assert third
        monkeypatch.setattr(shared, "LEASE_SECONDS", 0.3)
        shared._take_lock("x", "a copy that crashed")
        async with shared.hold("x", wait=False) as early:
            assert not early
        async with asyncio.timeout(2):
            async with shared.hold("x") as later:
                assert later
    asyncio.run(run())


def test_lock_is_renewed_while_work_goes_on(world, monkeypatch):
    monkeypatch.setattr(shared, "LEASE_SECONDS", 0.4)
    monkeypatch.setattr(shared, "RENEW_SECONDS", 0.1)

    async def run():
        async with shared.hold("x"):
            await asyncio.sleep(0.8)
            async with shared.hold("x", wait=False) as stolen:
                assert not stolen
    asyncio.run(run())


def test_pagination_reads_every_ndr_even_when_some_close(world):
    for i in range(130):
        world.tms.add(f"P{i:03}")

    async def walk():
        seen, page, total = set(), 1, None
        while page:
            events, page, total = await world.client.open_ndrs_step(page, total)
            seen |= {e["awb"] for e in events}
            for n in world.tms.ndrs[:10]:      # ten close while we are still on page one
                n["status"] = "closed"
        return seen
    assert len(asyncio.run(walk())) == 130


def test_new_ndrs_are_found_from_the_last_page(world):
    for i in range(120):
        world.tms.add(f"P{i:03}")
    known = {f"P{i:03}" for i in range(118)}
    found = asyncio.run(world.client.newest_open_ndrs(lambda events: [e for e in events if e["awb"] not in known]))
    assert {n["awb"] for n in found} == {"P118", "P119"} and len(world.tms.calls) <= 3


def test_partly_refused_plan_does_not_repeat_the_part_that_worked(friday):
    friday.open(reason="ADDRESS_ISSUE")
    friday.say("Flat 3, Rose Villa, MG Road, near City Mall, 560038", "yes")
    friday.say("tomorrow morning", "yes")
    assert friday.tms.count("A1", "address") == 1 and friday.tms.count("A1", "reattempt") == 1
    row = json.loads(db.one("SELECT payload FROM writes WHERE op='address'")["payload"])
    assert row["city"] == "Bengaluru"


def test_no_answer_raises_unavailable(world):
    world.tms.script = ["500"] * 100
    with pytest.raises(TmsUnavailable):
        asyncio.run(world.client.request("GET", "/v1/ndr", params={"awb": "x"}, deadline=0.05))


def test_creating_a_tenant_sends_no_empty_bearer_header():
    seen = []

    def handler(request):
        seen.append(dict(request.headers))
        return httpx.Response(201, json={"api_key": "new"})
    client = TmsClient("", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    asyncio.run(client.request("POST", "/v1/sandbox/tenants", json={"name": "x"}, key="k"))
    assert "authorization" not in seen[0]


def test_bulk_sync_survives_waiting_for_the_rate_limit(world):
    """Queueing longer than the deadline must not fail the sync, or it would start over forever."""
    for i in range(300):
        world.tms.add(f"P{i:03}")
    world.client.limiter = RateLimiter("k", 3, reserve=1, period=0.15)

    async def walk():
        page, seen = 1, 0
        while page:
            body = await world.client.ndr_page(page, deadline=0.1)
            seen, page = seen + len(body["data"]), body["next_page"]
        return seen
    assert asyncio.run(walk()) == 300


def test_ticks_sync_the_feed_in_pieces_and_greet_everyone_once(monkeypatch):
    world = World(kind="pilot")
    monkeypatch.setattr(config, "TMS_API_KEY", "key")
    monkeypatch.setattr(config, "PILOT_BATCH", 5)
    monkeypatch.setattr(worker, "PAGES_PER_TICK", 2)
    tenants.register("demo-key", "demo")
    for i in range(130):
        world.tms.add(f"P{i:03}")

    def tick():
        assert asyncio.run(worker.tick()) == {"busy": False, "failed": []}
        return db.one("SELECT (SELECT count(*) FROM shipments) AS s, (SELECT count(*) FROM conversations) AS c")
    assert tick() == {"s": 100, "c": 0}         # cut off after two pages
    assert tick() == {"s": 130, "c": 5}
    world.tms.add("NEW")
    world.set_time(MONDAY + timedelta(minutes=2))
    assert tick() == {"s": 131, "c": 6}
    assert tick() == {"s": 131, "c": 6}


def test_a_shipment_saved_just_before_a_crash_is_still_greeted(monkeypatch):
    world = World(kind="pilot")
    db.set_state("synced_at", db.stamp())
    world.set_time(MONDAY + timedelta(minutes=1))
    world.tms.add("A1")
    agent.save_shipment(world.tenant, world.tms.ndrs[-1])
    asyncio.run(worker.contact_new(world.tenant))
    assert db.one("SELECT count(*) AS n FROM conversations")["n"] == 1


def test_text_that_postgres_cannot_store_is_cleaned(world):
    world.open()
    assert world.say("tomorrow\x00 evening \ud83d")
