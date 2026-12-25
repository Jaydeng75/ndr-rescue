"""SQLite storage. One process and one connection, so plain synchronous calls are enough."""
import json
import os
import sqlite3
from typing import Any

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
  id INTEGER PRIMARY KEY, conv TEXT NOT NULL, sender TEXT NOT NULL, text TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS msg_conv ON messages(conv, id);

-- Append-only history of everything that happened to a shipment.
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, awb TEXT NOT NULL, kind TEXT NOT NULL,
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
"""

_conn: sqlite3.Connection | None = None


def connect(path: str | None = None) -> sqlite3.Connection:
    global _conn
    path = path or config.DB_PATH
    if path != ":memory:" and os.path.dirname(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    _conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    _conn.row_factory = sqlite3.Row
    _conn.execute("PRAGMA journal_mode=WAL")
    _conn.execute("PRAGMA synchronous=NORMAL")
    _conn.executescript(SCHEMA)
    return _conn


def execute(sql: str, *args: Any) -> sqlite3.Cursor:
    assert _conn is not None, "call db.connect() first"
    return _conn.execute(sql, args)


def one(sql: str, *args: Any) -> dict | None:
    row = execute(sql, *args).fetchone()
    return dict(row) if row else None


def all(sql: str, *args: Any) -> list[dict]:
    return [dict(r) for r in execute(sql, *args).fetchall()]


def insert(table: str, **values: Any) -> int:
    cols = ",".join(values)
    marks = ",".join("?" * len(values))
    return execute(f"INSERT INTO {table}({cols}) VALUES({marks})", *values.values()).lastrowid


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
