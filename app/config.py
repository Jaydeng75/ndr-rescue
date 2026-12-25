"""All settings come from environment variables. See .env.example."""
import os
import secrets
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def _int(name: str, default: int) -> int:
    return int(os.getenv(name) or default)


def _float(name: str, default: float) -> float:
    return float(os.getenv(name) or default)


TMS_BASE_URL = (os.getenv("TMS_BASE_URL") or "https://d2fx6o52qv8n2b.cloudfront.net").rstrip("/")
TMS_API_KEY = os.getenv("TMS_API_KEY", "")
# The TMS allows 30 a minute. We stay two below it so clock drift never costs us a 429.
TMS_RATE_PER_MIN = _int("TMS_RATE_PER_MIN", 28)

DESK_USER = os.getenv("DESK_USER") or "desk"
DESK_PASSWORD = os.getenv("DESK_PASSWORD", "")
SESSION_SECRET = os.getenv("SESSION_SECRET") or secrets.token_hex(32)

EVAL_HOOKS = os.getenv("EVAL_HOOKS", "") == "1"

LLM_BASE_URL = os.getenv("LLM_BASE_URL", "").rstrip("/")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "")
LLM_INR_PER_1M_IN = _float("LLM_INR_PER_1M_IN", 0)
LLM_INR_PER_1M_OUT = _float("LLM_INR_PER_1M_OUT", 0)
# Assumed price of one WhatsApp message in India: 0.145 plus 18% GST. We charge it for every message we
# send, although some replies may be free, so the cost per rescue is an upper bound.
WHATSAPP_INR_PER_MESSAGE = _float("WHATSAPP_INR_PER_MESSAGE", 0.171)

REMINDER_AFTER_MIN = _float("REMINDER_AFTER_MIN", 240)
HANDOFF_AFTER_MIN = _float("HANDOFF_AFTER_MIN", 120)
# The public demo runs on fast timers so that a visitor can watch the no-reply path.
DEMO_REMINDER_MIN = _float("DEMO_REMINDER_MIN", 1.5)
DEMO_HANDOFF_MIN = _float("DEMO_HANDOFF_MIN", 1.5)

PILOT_BATCH = _int("PILOT_BATCH", 200)
SIMULATED_CUSTOMERS = _int("SIMULATED_CUSTOMERS", 0)
PUBLIC_URL = os.getenv("PUBLIC_URL", "").rstrip("/")
DATABASE_URL = os.getenv("DATABASE_URL") or "postgresql://localhost/ndr"
# On Vercel nothing runs between requests, so a scheduler calls /api/jobs/tick instead of our own loop.
ON_VERCEL = bool(os.getenv("VERCEL"))
BACKGROUND_JOBS = os.getenv("BACKGROUND_JOBS", "0" if ON_VERCEL else "1") == "1"


def now() -> datetime:
    """Current time in India. Tests replace this to pin the calendar."""
    return datetime.now(IST)
