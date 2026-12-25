"""Simulated customers for the pilot feed.

The sandbox has shipments but no people. So that the console shows real write-backs, each step takes one
contacted shipment and replays a sample conversation with the same failure reason. The gold answer is
never shown to the agent. The console labels these conversations "simulated".
"""
import json
import random
from pathlib import Path

from . import agent, config, db

SAMPLES = Path(__file__).parent.parent / "evals" / "data" / "sample_conversations.jsonl"


def _samples() -> list[dict]:
    with open(SAMPLES, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


async def one_customer(tenant: str) -> bool:
    """Answer one contacted shipment. Returns False when there is nothing left to do."""
    done = db.one("SELECT COUNT(*) AS n FROM conversations WHERE tenant=? AND source='simulated'", tenant)["n"]
    if done >= config.SIMULATED_CUSTOMERS:
        return False
    row = db.one("""SELECT c.id, s.reason, s.city FROM conversations c JOIN shipments s ON s.tenant=c.tenant AND s.awb=c.awb
                    WHERE c.tenant=? AND c.source='pilot' AND c.last_customer_at IS NULL AND c.status='open'
                    ORDER BY c.created_at LIMIT 1""", tenant)
    if not row:
        return False
    choices = [s for s in _samples() if s["reason_code"] == row["reason"]]
    local = [s for s in choices if s["city"] == row["city"]]
    sample = random.choice(local or choices)
    db.update("conversations", {"id": row["id"]}, source="simulated")
    for turn in sample["customer_turns"]:
        await agent.on_message(row["id"], turn)
    return True
