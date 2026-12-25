import asyncio
from datetime import datetime

import httpx
import pytest

from app import agent, config, db, tenants
from app.tms import RateLimiter, TmsClient
from tests.fake_tms import FakeTms

MONDAY = datetime(2026, 12, 21, 9, 0, tzinfo=config.IST)
FRIDAY = datetime(2026, 12, 25, 9, 0, tzinfo=config.IST)


class World:
    """An agent wired to a fake TMS, with a fixed clock."""

    def __init__(self, now=MONDAY, kind="eval"):
        self.set_time(now)
        db.connect(":memory:")
        tenants.reset()
        self.tms = FakeTms(now.date())
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.tms))
        tenants.http = self.http
        self.tenant = tenants.register("key", kind)
        self.client = tenants._clients[self.tenant] = TmsClient("key", self.http, RateLimiter(10**6), backoff=0.001)

    def set_time(self, now):
        config.now = lambda: now

    def open(self, awb="A1", reason="CUSTOMER_NOT_REACHABLE", **extra) -> str:
        self.tms.add(awb, reason, **extra)
        agent.save_shipment(self.tenant, self.tms.ndrs[-1])
        self.conv, self.first = agent.start(self.tenant, awb, "eval")
        return self.conv["id"]

    def say(self, *texts, deadline=5.0) -> str:
        """Send customer messages one after another and return the last answer."""
        async def run():
            answers = []
            for t in texts:
                answers = await agent.on_message(self.conv["id"], t, deadline)
            return "\n".join(answers)
        return asyncio.run(run())

    @property
    def now_conv(self) -> dict:
        return agent.load(self.conv["id"])


@pytest.fixture
def world():
    return World()


@pytest.fixture
def friday():
    return World(FRIDAY)
