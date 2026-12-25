"""Client for the Dellivery TMS: rate limit, retries with backoff, pagination, safe writes."""
import asyncio
import logging
import random
import time
from collections import deque
from typing import AsyncIterator

import httpx

from . import config

log = logging.getLogger("tms")
RETRY_STATUS = {408, 425, 500, 502, 503, 504}
PER_PAGE = 50


class TmsError(Exception):
    """The TMS understood the request and refused it. Sending it again will not help."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code, self.message = status, code, message


class TmsUnavailable(Exception):
    """No usable answer before the deadline. For a write, the outcome is unknown."""


class RateLimiter:
    """At most `limit` calls in any 60 seconds, for one API key.

    Background work leaves `reserve` calls free, so a bulk sync never makes a customer wait.
    """

    def __init__(self, limit: int, reserve: int = 10, period: float = 60.0):
        self.limit, self.reserve, self.period = limit, min(reserve, limit - 1), period
        self.sent: deque[float] = deque()
        self.blocked_until = 0.0

    async def wait(self, background: bool = False) -> None:
        allowed = self.limit - self.reserve if background else self.limit
        while True:
            now = time.monotonic()
            while self.sent and now - self.sent[0] >= self.period:
                self.sent.popleft()
            if now < self.blocked_until:
                await asyncio.sleep(self.blocked_until - now)
            elif len(self.sent) < allowed:
                self.sent.append(now)
                return
            else:
                oldest_blocking = self.sent[len(self.sent) - allowed]
                await asyncio.sleep(max(0.02, self.period - (now - oldest_blocking)))

    def pause(self, seconds: float) -> None:
        self.blocked_until = max(self.blocked_until, time.monotonic() + seconds)


class TmsClient:
    def __init__(self, api_key: str, http: httpx.AsyncClient, limiter: RateLimiter | None = None,
                 backoff: float = 0.4):
        self.http, self.backoff = http, backoff
        # Without a key (creating a sandbox tenant) no header is sent: "Bearer " alone is not valid HTTP.
        self.headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.limiter = limiter or RateLimiter(config.TMS_RATE_PER_MIN)

    async def request(self, method: str, path: str, *, json: dict | None = None, params: dict | None = None,
                      key: str | None = None, deadline: float = 40.0, background: bool = False,
                      on_retry=None) -> dict:
        """Send one logical request, repeating it until it is answered or `deadline` seconds pass.

        Writes must carry an idempotency key. Every repeat sends the same key, so when the TMS did
        the work but its answer got lost, the repeat returns the first result and changes nothing.
        """
        if method != "GET" and not key:
            raise ValueError("TMS writes need an idempotency key")
        headers = {**self.headers, **({"Idempotency-Key": key} if key else {})}
        stop_at = time.monotonic() + deadline
        problem = "deadline passed before the first attempt"
        attempt = 0
        while time.monotonic() < stop_at:
            attempt += 1
            pause = 0.0
            try:
                if background:              # queueing behind the rate limit is not the TMS being slow
                    waiting_since = time.monotonic()
                    await self.limiter.wait(background)
                    stop_at += time.monotonic() - waiting_since
                async with asyncio.timeout(max(0.05, stop_at - time.monotonic())):
                    if not background:
                        await self.limiter.wait()
                    r = await self.http.request(method, config.TMS_BASE_URL + path, json=json, params=params,
                                                headers=headers, timeout=httpx.Timeout(10, connect=5))
                if r.status_code == 429:
                    pause = _retry_after(r)
                    self.limiter.pause(pause)
                    problem = "429 rate limited"
                elif r.status_code in RETRY_STATUS:
                    problem = f"HTTP {r.status_code}"
                elif r.status_code >= 400:
                    error = _json(r).get("error")
                    error = error if isinstance(error, dict) else {}
                    raise TmsError(r.status_code, error.get("code", "HTTP_ERROR"), error.get("message", ""))
                else:
                    try:
                        return r.json()
                    except ValueError:
                        problem = "unreadable answer"
            except httpx.LocalProtocolError:
                raise                       # our own malformed request: repeating it cannot help
            except (httpx.TransportError, TimeoutError) as exc:
                problem = type(exc).__name__
            log.warning("%s %s attempt %d: %s", method, path.split("/")[-1], attempt, problem)
            if on_retry:
                on_retry(attempt, problem)
            # Full jitter: many conversations retrying together spread out instead of knocking in step.
            pause = pause or random.uniform(0.5, 1.0) * min(self.backoff * 2 ** (attempt - 1), 8.0)
            await asyncio.sleep(min(pause, max(0.0, stop_at - time.monotonic())))
        raise TmsUnavailable(problem)

    async def ndr_page(self, page: int, **options) -> dict:
        return await self.request("GET", "/v1/ndr", background=True,
                                  params={"status": "open", "page": page, "per_page": PER_PAGE}, **options)

    async def iter_open_ndrs(self) -> AsyncIterator[dict]:
        """Every open NDR. NDRs that close during the walk pull later ones forward a page, so we step
        back one page whenever the total shrank. Callers see repeats and must ignore known AWBs."""
        page, total = 1, None
        while page:
            body = await self.ndr_page(page)
            for event in body["data"]:
                yield event
            if total is not None and body["total"] < total and page > 1:
                previous = await self.ndr_page(page - 1)
                for event in previous["data"]:
                    yield event
            total = body["total"]
            page = body.get("next_page")

    async def newest_open_ndrs(self, known) -> list[dict]:
        """New NDRs are added at the end of the feed: read backwards until a page holds nothing new."""
        first = await self.ndr_page(1)
        page = max(1, -(-first["total"] // PER_PAGE))
        found: list[dict] = []
        while page >= 1:
            body = first if page == 1 else await self.ndr_page(page)
            fresh = [e for e in body["data"] if not known(e["awb"])]
            found += fresh
            if not fresh and body["data"]:
                break
            page -= 1
        return found

    async def ndr(self, awb: str) -> dict | None:
        data = (await self.request("GET", "/v1/ndr", params={"awb": awb})).get("data") or []
        return data[0] if data else None

    async def shipment(self, awb: str) -> dict:
        return await self.request("GET", f"/v1/shipments/{awb}")

    async def pincode(self, pincode: str) -> dict:
        return await self.request("GET", f"/v1/pincodes/{pincode}", deadline=20)

    async def write(self, awb: str, op: str, payload: dict, key: str, **options) -> dict:
        return await self.request("POST", f"/v1/shipments/{awb}/{op}", json=payload, key=key, **options)


def _json(r: httpx.Response) -> dict:
    try:
        body = r.json()
        return body if isinstance(body, dict) else {}
    except ValueError:
        return {}


def _retry_after(r: httpx.Response) -> float:
    try:
        return min(60.0, max(0.5, float(r.headers.get("Retry-After", 2))))
    except ValueError:
        return 2.0
