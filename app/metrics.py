"""The numbers Ritu asked for: contacted, resolved, rescued, time to resolve, cost per rescue."""
from datetime import datetime
from statistics import median

from . import config, db


def compute(sources: list[str]) -> dict:
    marks = ",".join("?" * len(sources))
    rows = db.all(f"""SELECT c.*, s.attempted_at, s.reason FROM conversations c JOIN shipments s
                      ON s.tenant=c.tenant AND s.awb=c.awb WHERE c.source IN ({marks})""", *sources)
    contacted = [r for r in rows if r["templates_sent"]]
    replied = [r for r in contacted if r["last_customer_at"]]
    resolved = [r for r in contacted if r["resolved_at"] and r["status"] in ("resolved", "closed")]
    rescued = [r for r in contacted if r["rescued"]]
    minutes = [(_t(r["resolved_at"]) - _t(r["created_at"])).total_seconds() / 60 for r in resolved]
    model = sum(r["llm_in"] * config.LLM_INR_PER_1M_IN + r["llm_out"] * config.LLM_INR_PER_1M_OUT for r in contacted) / 1e6
    sent = db.one(f"""SELECT COUNT(*) AS n FROM messages m JOIN conversations c ON c.id=m.conv
                      WHERE m.sender!='customer' AND c.source IN ({marks})""", *sources)["n"]
    messages = sent * config.WHATSAPP_INR_PER_MESSAGE
    outcomes: dict[str, int] = {}
    for r in contacted:
        name = r["outcome"] or ("waiting for desk" if r["status"] == "desk" else "waiting for customer")
        outcomes[name] = outcomes.get(name, 0) + 1
    return {
        "contacted": len(contacted), "replied": len(replied), "resolved": len(resolved), "rescued": len(rescued),
        "rescued_pct": _pct(len(rescued), len(contacted)), "rescued_of_replied_pct": _pct(len(rescued), len(replied)),
        "returned": sum(1 for r in contacted if "rto" in r["outcome"]),
        "needs_desk": sum(1 for r in contacted if r["status"] == "desk"),
        "median_minutes_to_resolve": round(median(minutes), 1) if minutes else None,
        "cost_inr": round(model + messages, 2), "model_cost_inr": round(model, 4), "message_cost_inr": round(messages, 2),
        "cost_per_rescue_inr": round((model + messages) / len(rescued), 2) if rescued else None,
        "outcomes": dict(sorted(outcomes.items(), key=lambda kv: -kv[1])),
    }


def _pct(part: int, whole: int) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


def _t(value: str) -> datetime:
    return datetime.fromisoformat(value)
