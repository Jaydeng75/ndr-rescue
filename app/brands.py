"""Per-brand settings: tone, languages, allowed actions, voice call. Editable in the console."""
import json

from . import db

ACTIONS = ("reattempt", "address", "prepaid", "rto")
LANGS = ("en", "hinglish", "hi", "ta")
DEFAULT = {"tone": "warm", "languages": list(LANGS), "actions": list(ACTIONS), "voice_call": True}
# Brands that asked for a formal voice in the pilot. Everything else uses DEFAULT.
SEED = {"Wakefit": {"tone": "formal"}, "Lenskart Lite": {"tone": "formal"}, "Bombay Shaving Co": {"tone": "formal"}}


def get(name: str) -> dict:
    row = db.one("SELECT config FROM brands WHERE name=?", name)
    return {**DEFAULT, **(json.loads(row["config"]) if row else SEED.get(name, {}))}


def save(name: str, new: dict) -> dict:
    """Keep only known values. A brand must keep one language, and customers can always reach the desk."""
    current = get(name)
    clean = {
        "tone": new.get("tone") if new.get("tone") in ("warm", "formal") else current["tone"],
        "languages": [x for x in LANGS if x in new.get("languages", current["languages"])] or ["en"],
        "actions": [x for x in ACTIONS if x in new.get("actions", current["actions"])],
        "voice_call": bool(new.get("voice_call", current["voice_call"])),
    }
    db.execute("INSERT INTO brands VALUES(?,?) ON CONFLICT(name) DO UPDATE SET config=excluded.config",
               name, json.dumps(clean))
    return clean


def names() -> list[str]:
    rows = db.all("SELECT DISTINCT brand AS n FROM shipments UNION SELECT name FROM brands ORDER BY 1")
    return [r["n"] for r in rows if r["n"]]
