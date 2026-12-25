"""One TMS client and one rate limiter per API key, shared by everything that uses that key."""
import hashlib

import httpx

from . import config, db, shared
from .tms import TmsClient

http: httpx.AsyncClient | None = None
_clients: dict[str, TmsClient] = {}


def register(api_key: str, kind: str) -> str:
    """Save a key and return its tenant id. The same key always gives the same id."""
    tenant = kind[0] + hashlib.sha256(api_key.encode()).hexdigest()[:15]
    db.insert("tenants", id=tenant, kind=kind, api_key=api_key, created_at=db.stamp())
    return tenant


def client(tenant: str) -> TmsClient:
    if tenant not in _clients:
        row = db.one("SELECT api_key FROM tenants WHERE id=?", tenant)
        _clients[tenant] = TmsClient(row["api_key"], http, shared.RateLimiter(tenant, config.TMS_RATE_PER_MIN))
    return _clients[tenant]


def kind(tenant: str) -> str:
    return db.one("SELECT kind FROM tenants WHERE id=?", tenant)["kind"]


async def ensure(kind_: str, api_key: str = "") -> str:
    """Return the tenant of this kind, creating a sandbox key on first boot when none is configured."""
    if api_key:
        return register(api_key, kind_)
    row = db.one("SELECT id FROM tenants WHERE kind=? ORDER BY created_at LIMIT 1", kind_)
    if row:
        return row["id"]
    # A repeat of this call only leaves an unused sandbox key behind, so a fixed key is enough.
    made = await TmsClient("", http).request("POST", "/v1/sandbox/tenants", json={"name": f"ndr-{kind_}"},
                                             key=f"create-{kind_}")
    return register(made["api_key"], kind_)


def reset() -> None:
    _clients.clear()
