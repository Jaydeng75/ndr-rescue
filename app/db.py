"""Postgres storage. Many copies of the app may run at once, so anything they must agree on lives here.

Create the tables once with `python -m app.db`.
"""
import json
import threading
import time
from typing import Any

import psycopg
from psycopg.rows import dict_row

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS tenants(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, api_key TEXT NOT NULL, created_at TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS shipments(
  tenant TEXT NOT NULL, awb TEXT NOT NULL, ndr_id TEXT, brand TEXT, reason TEXT, remark TEXT,
  attempt_no INTEGER, attempted_at TEXT, payment_mode TEXT, cod_amount INTEGER,
  name TEXT, phone TEXT, pref_lang TEXT, line1 TEXT, city TEXT, pincode TEXT, item TEXT,
  status TEXT NOT NULL DEFAULT 'NDR', next_date TEXT, next_slot TEXT,
  opted_out INTEGER NOT NULL DEFAULT 0, first_seen TEXT NOT NULL,
  PRIMARY KEY(tenant, awb));

CREATE TABLE IF NOT EXISTS conversations(
  id TEXT PRIMARY KEY, tenant TEXT NOT NULL, awb TEXT NOT NULL, source TEXT NOT NULL,
  lang TEXT NOT NULL, state TEXT NOT NULL, status TEXT NOT NULL,
  controller TEXT NOT NULL DEFAULT 'agent', draft TEXT NOT NULL DEFAULT '{}',
  outcome TEXT NOT NULL DEFAULT '', rescued INTEGER NOT NULL DEFAULT 0,
  misses INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, last_customer_at TEXT,
  last_agent_at TEXT, reminder_at TEXT, call_at TEXT, call_state TEXT,
  resolved_at TEXT, llm_in INTEGER NOT NULL DEFAULT 0, llm_out INTEGER NOT NULL DEFAULT 0,
  templates_sent INTEGER NOT NULL DEFAULT 0, handoff_reason TEXT);
CREATE INDEX IF NOT EXISTS conv_awb ON conversations(tenant, awb);

CREATE TABLE IF NOT EXISTS messages(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, conv TEXT NOT NULL, sender TEXT NOT NULL, text TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS msg_conv ON messages(conv, id);

-- Append-only history of everything that happened to a shipment.
CREATE TABLE IF NOT EXISTS events(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, tenant TEXT NOT NULL, awb TEXT NOT NULL, kind TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '', at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ev_awb ON events(tenant, awb, id);

-- Outbox. A row is saved before the TMS is called; its id is the Idempotency-Key.
CREATE TABLE IF NOT EXISTS writes(
  id TEXT PRIMARY KEY, tenant TEXT NOT NULL, awb TEXT NOT NULL, conv TEXT, op TEXT NOT NULL,
  payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
  error TEXT, response TEXT, created_at TEXT NOT NULL, done_at TEXT);
CREATE INDEX IF NOT EXISTS wr_awb ON writes(tenant, awb);

-- Hashed phone numbers that must never be messaged again.
CREATE TABLE IF NOT EXISTS opt_outs(tenant TEXT, phone_hash TEXT, at TEXT, PRIMARY KEY(tenant, phone_hash));
CREATE TABLE IF NOT EXISTS pincodes(pincode TEXT PRIMARY KEY, serviceable INTEGER, checked_at TEXT);
CREATE TABLE IF NOT EXISTS brands(name TEXT PRIMARY KEY, config TEXT NOT NULL);

-- Shared between all running copies of the app. See shared.py.
CREATE TABLE IF NOT EXISTS locks(name TEXT PRIMARY KEY, holder TEXT NOT NULL, until TIMESTAMPTZ NOT NULL);
CREATE TABLE IF NOT EXISTS rate_limits(
  name TEXT PRIMARY KEY, sent DOUBLE PRECISION[] NOT NULL DEFAULT '{}', blocked_until DOUBLE PRECISION NOT NULL DEFAULT 0);
-- Where the background jobs left off.
CREATE TABLE IF NOT EXISTS job_state(name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


_conn: psycopg.Connection | None = None
_url = ""
_last_used = 0.0
_guard = threading.RLock()
IDLE_CHECK_SECONDS = 20


def connect(url: str | None = None) -> None:
    """Remember the address and open one connection. Statements commit one by one."""
    global _conn, _url, _last_used
    with _guard:
        _url = url or _url or config.DATABASE_URL
        if _conn is not None:
            _conn.close()
        # prepare_threshold=None: the hosted pooler does not support prepared statements.
        _conn = psycopg.connect(_url, autocommit=True, row_factory=dict_row, prepare_threshold=None, connect_timeout=10)
        _last_used = time.monotonic()


def create_tables() -> None:
    execute(SCHEMA)


def _live() -> psycopg.Connection:
    """Serverless copies sleep between requests and the server may hang up meanwhile. We test an idle
    connection before using it, because repeating a failed INSERT afterwards could store it twice."""
    global _last_used
    if _conn is None or _conn.closed:
        connect()
    elif time.monotonic() - _last_used > IDLE_CHECK_SECONDS:
        try:
            _conn.execute("SELECT 1")
        except psycopg.OperationalError:
            connect()
    _last_used = time.monotonic()
    return _conn


def _clean(value: Any) -> Any:
    """Postgres text cannot hold NUL or broken emoji halves, and a customer can paste both."""
    return value.replace("\x00", "").encode("utf-8", "ignore").decode() if isinstance(value, str) else value


def execute(sql: str, *args: Any) -> psycopg.Cursor:
    with _guard:
        return _live().execute(sql.replace("?", "%s"), [_clean(a) for a in args] or None)


def one(sql: str, *args: Any) -> dict | None:
    return execute(sql, *args).fetchone()


def all(sql: str, *args: Any) -> list[dict]:
    return execute(sql, *args).fetchall()


def insert(table: str, **values: Any) -> bool:
    """Returns False when a row with the same key was already there."""
    marks = ",".join("?" * len(values))
    return execute(f"INSERT INTO {table}({','.join(values)}) VALUES({marks}) ON CONFLICT DO NOTHING", *values.values()).rowcount == 1


def update(table: str, where: dict, **values: Any) -> None:
    sets = ",".join(f"{k}=?" for k in values)
    cond = " AND ".join(f"{k}=?" for k in where)
    execute(f"UPDATE {table} SET {sets} WHERE {cond}", *values.values(), *where.values())


def stamp() -> str:
    return config.now().isoformat(timespec="milliseconds")


def log_event(tenant: str, awb: str, kind: str, detail: str = "") -> None:
    insert("events", tenant=tenant, awb=awb, kind=kind, detail=detail, at=stamp())


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def get_state(name: str) -> Any:
    row = one("SELECT value FROM job_state WHERE name=?", name)
    return json.loads(row["value"]) if row else None


def set_state(name: str, value: Any) -> None:
    execute("INSERT INTO job_state VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value", name, dumps(value))


if __name__ == "__main__":
    create_tables()
    print("tables are ready")
