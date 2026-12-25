"""Locks and rate limits that hold across every running copy of the app. The database's clock decides."""
import asyncio
import random
import secrets
from contextlib import asynccontextmanager
from typing import AsyncIterator

from . import db

LEASE_SECONDS = 20      # a copy that crashes blocks its shipment for at most this long
RENEW_SECONDS = 5
NOW = "extract(epoch FROM clock_timestamp())::double precision"


@asynccontextmanager
async def hold(name: str, wait: bool = True) -> AsyncIterator[bool]:
    """A lock with a lease. Yields True when we own it. With wait=False it yields False if it is taken."""
    me = secrets.token_hex(8)
    while not _take_lock(name, me):
        if not wait:
            yield False
            return
        await asyncio.sleep(random.uniform(0.05, 0.15))

    async def renew() -> None:
        while True:
            await asyncio.sleep(RENEW_SECONDS)
            db.execute("UPDATE locks SET until=clock_timestamp() + ? * interval '1 second' WHERE name=? AND holder=?", LEASE_SECONDS, name, me)

    renewing = asyncio.create_task(renew())
    try:
        yield True
    finally:
        renewing.cancel()
        db.execute("DELETE FROM locks WHERE name=? AND holder=?", name, me)


def _take_lock(name: str, me: str) -> bool:
    """One statement, so two copies can never both win. An expired lease may be taken over."""
    return db.execute("""INSERT INTO locks VALUES(?, ?, clock_timestamp() + ? * interval '1 second')
                         ON CONFLICT(name) DO UPDATE SET holder=excluded.holder, until=excluded.until
                         WHERE locks.until < clock_timestamp()""", name, me, LEASE_SECONDS).rowcount == 1


def take(name: str, limit: int, period: float) -> bool:
    """Count one call if fewer than `limit` were made in the last `period` seconds."""
    sql = f"""UPDATE rate_limits SET sent = ARRAY(SELECT t FROM unnest(sent) t WHERE t > {NOW} - ?) || {NOW}
              WHERE name=? AND blocked_until <= {NOW} AND (SELECT count(*) FROM unnest(sent) t WHERE t > {NOW} - ?) < ?"""
    if db.execute(sql, period, name, period, limit).rowcount == 1:
        return True
    if db.insert("rate_limits", name=name):          # first call under this name
        return db.execute(sql, period, name, period, limit).rowcount == 1
    return False


def forget_old_limits() -> None:
    db.execute(f"DELETE FROM rate_limits WHERE blocked_until < {NOW} AND NOT EXISTS(SELECT 1 FROM unnest(sent) t WHERE t > {NOW} - 3600)")


class RateLimiter:
    """At most `limit` calls in any `period` seconds, for one API key, across all copies.

    Background work leaves `reserve` calls free, so a bulk sync never makes a customer wait.
    """

    def __init__(self, name: str, limit: int, reserve: int = 10, period: float = 60.0):
        self.name, self.limit, self.reserve, self.period = f"tms:{name}", limit, min(reserve, limit - 1), period

    async def wait(self, background: bool = False) -> None:
        allowed = self.limit - self.reserve if background else self.limit
        while not take(self.name, allowed, self.period):
            row = db.one(f"""SELECT greatest(blocked_until - {NOW}, (SELECT t FROM unnest(sent) t ORDER BY t DESC OFFSET ? LIMIT 1) + ? - {NOW})
                             AS seconds FROM rate_limits WHERE name=?""", allowed - 1, self.period, self.name)
            await asyncio.sleep(max(0.02, (row and row["seconds"]) or 0) + random.uniform(0, 0.05))

    def pause(self, seconds: float) -> None:
        db.insert("rate_limits", name=self.name)
        db.execute(f"UPDATE rate_limits SET blocked_until=greatest(blocked_until, {NOW} + ?) WHERE name=?", seconds, self.name)
