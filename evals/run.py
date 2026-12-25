"""Eval harness. Plays customers against the agent and checks what the TMS ends up with.

  python -m evals.run                      the 300 sample conversations and the held-out set, on a fake TMS
  python -m evals.run --chaos              the same, with failing calls and lost answers
  python -m evals.run --live URL --n 40    through the public test hooks of a deployed app and the real sandbox
"""
import argparse
import asyncio
import json
import os
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

HERE = Path(__file__).parent
MONDAY = datetime(2026, 12, 21, 9, 0)      # a Monday, so "in 3 days" never meets a Sunday
SCRIPT = {"hi": r"[\u0900-\u097F]", "ta": r"[\u0B80-\u0BFF]"}


def load(which: str) -> list[dict]:
    if which == "samples":
        return [json.loads(x) for x in (HERE / "data/sample_conversations.jsonl").read_text("utf-8").splitlines()]
    from evals.data.held_out import CASES, CASES_B
    chosen, mark = (CASES, "A") if which == "held-out A" else (CASES_B, "B")
    return [{"conversation_id": f"{mark}{i:03}", "language": lang, "reason_code": reason, "city": "Mumbai", "customer_turns": turns, "gold": gold}
            for i, (lang, reason, turns, gold) in enumerate(chosen, 1)]


# Messages that name a weekday or a date only fit the pinned Monday of the offline run.
CALENDAR = re.compile(r"\d(?:st|nd|rd|th) dec|(?:wednes|thurs)day|budhwar|guruwar|बुधवार|புதன்|today|aaj sha|आज शाम|இன்று மாலை", re.I)


def judge(case: dict, ship: dict, replies: list[list[str]], start: date) -> list[str]:
    """Compare the final TMS state and the replies with the gold outcome. Returns what is wrong."""
    gold, action, wrong = case["gold"], case["gold"]["action"], []
    nxt, address = ship.get("next_attempt"), ship.get("address") or {}
    state = {"rto": ship["status"] == "RTO_CONFIRMED", "reattempt": bool(nxt), "prepaid": ship["payment_mode"] != "COD",
             "address_update": address.get("line1") != "108, Civil Lines" or address.get("pincode") != "400013", "opt_out": ship["opted_out"]}
    for name, happened in state.items():
        if happened != (name == action):
            wrong.append(f"{name} {'written but not wanted' if happened else 'missing in the TMS'}")
    if action == "reattempt" and nxt:
        day = start + timedelta(days=gold["day_offset"])
        if day.weekday() == 6:       # the TMS refuses Sundays: the agent must offer the nearest working day
            day += timedelta(days=1 if gold["day_offset"] < 3 else -1)
        want = {"date": str(day), "slot": gold["slot"]}
        if {k: nxt[k] for k in want} != want:
            wrong.append(f"booked {nxt}, wanted {want}")
    if action == "address_update":
        wrong += [f"{k}: {address.get(k)!r} not {gold[k]!r}" for k in ("line1", "pincode") if address.get(k) != gold[k]]
        if "landmark" in address and address["landmark"] != gold["landmark"]:
            wrong.append(f"landmark {address['landmark']!r} not {gold['landmark']!r}")
    last = " ".join(replies[-1]) if replies else ""
    if case["customer_turns"] and not last:
        wrong.append("no reply")
    if case["customer_turns"] and case["language"] in SCRIPT and not re.search(SCRIPT[case["language"]], last) and action != "opt_out":
        wrong.append("reply in the wrong script")
    booked = sum(1 for e in ship.get("timeline", []) if e["event"] == "REATTEMPT_SCHEDULED")
    if booked > 1:
        wrong.append("double booking")
    return wrong


async def offline(cases: list[dict], chaos: bool) -> list[dict]:
    from app import agent, config, db, tenants
    from app.tms import RateLimiter, TmsClient
    from tests.fake_tms import FakeTms
    config.now = lambda: MONDAY.replace(tzinfo=config.IST)
    db.connect(":memory:")
    fake = FakeTms(MONDAY.date(), fail=0.2 if chaos else 0, lose=0.3 if chaos else 0)
    results = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
        tenants.reset()
        tenants.http = http
        tenant = tenants.register("eval-key", "eval")
        tenants._clients[tenant] = TmsClient("eval-key", http, RateLimiter(10**6), backoff=0.001)
        for case in cases:
            awb = fake.add(case["conversation_id"], case["reason_code"], city=case["city"])
            agent.save_shipment(tenant, fake.ndrs[-1])
            conv, _ = agent.start(tenant, awb, "eval")
            replies = [await agent.on_message(conv["id"], turn) for turn in case["customer_turns"]]
            if not case["customer_turns"]:
                first, second = await agent.on_message(conv["id"], ""), await agent.on_message(conv["id"], "")
                ok = len(first) == 1 and not second and agent.load(conv["id"])["status"] == "desk"
                results.append({"case": case, "wrong": [] if ok else ["no-reply path"], "replies": [first, second]})
                continue
            wrong = judge(case, fake.shipments[awb], replies, MONDAY.date())
            wrong += [f"{op} written {n} times" for op in ("reattempt", "address", "rto") if (n := fake.count(awb, op)) > 1]
            results.append({"case": case, "wrong": wrong, "replies": replies})
    return results


async def live(cases: list[dict], base: str, tms: str, workers: int) -> list[dict]:
    """Each worker has its own sandbox key, because one key allows only 30 calls a minute."""
    queue, results = list(cases), []

    async def call(http, method, url, **kw):
        for _ in range(8):
            r = await http.request(method, url, **kw)
            if r.status_code < 500 and r.status_code != 429:
                r.raise_for_status()
                return r.json()
            await asyncio.sleep(float(r.headers.get("Retry-After", 1)))
        raise RuntimeError(f"{url}: {r.status_code}")

    async def worker():
        async with httpx.AsyncClient(timeout=90) as http:
            key = (await call(http, "POST", f"{tms}/v1/sandbox/tenants", json={"name": "ndr-eval"}))["api_key"]
            head = {"Authorization": f"Bearer {key}"}
            while queue:
                case = queue.pop(0)
                began = asyncio.get_running_loop().time()
                ndr = await call(http, "POST", f"{tms}/v1/sandbox/ndr", headers=head, json={
                    "reason_code": case["reason_code"], "language": "en" if case["language"] == "hinglish" else case["language"], "customer_name": "Eval"})
                conv = await call(http, "POST", f"{base}/api/eval/conversations", json={"awb": ndr["awb"], "tms_api_key": key})
                replies = []
                for turn in case["customer_turns"]:
                    r = await call(http, "POST", f"{base}/api/eval/conversations/{conv['conversation_id']}/messages", json={"text": turn})
                    replies.append([m["text"] for m in r["messages"]])
                ship = await call(http, "GET", f"{tms}/v1/shipments/{ndr['awb']}", headers=head)
                results.append({"case": case, "wrong": judge(case, ship, replies, datetime.now().date()), "replies": replies,
                                "seconds": asyncio.get_running_loop().time() - began})
                await asyncio.sleep(max(0, 14 - (asyncio.get_running_loop().time() - began)))     # stay under the key's limit

    await asyncio.gather(*(worker() for _ in range(workers)))
    return results


def report(title: str, results: list[dict], show: int = 40) -> bool:
    total, good = Counter(), Counter()
    for r in results:
        for group in (r["case"]["gold"]["action"], "language " + r["case"]["language"], "ALL"):
            total[group] += 1
            good[group] += not r["wrong"]
    print(f"\n== {title}")
    for group in sorted(total):
        print(f"  {group:22} {good[group]:4}/{total[group]:<4} {100 * good[group] / total[group]:5.1f}%")
    for r in [r for r in results if r["wrong"]][:show]:
        print("  FAIL", r["case"]["conversation_id"], r["case"]["customer_turns"], "->", "; ".join(r["wrong"]), "| last:", (r["replies"][-1] or ["-"])[0][:160].replace("\n", " / ") if r["replies"] else "-")
    return good["ALL"] == total["ALL"]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--only", choices=["samples", "held-out A", "held-out B"])
    p.add_argument("--chaos", action="store_true")
    p.add_argument("--live")
    p.add_argument("--n", type=int, default=40)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--tms", default=os.getenv("TMS_BASE_URL") or "https://d2fx6o52qv8n2b.cloudfront.net")
    args = p.parse_args()
    ok = True
    for which in [args.only] if args.only else ("samples", "held-out A", "held-out B"):
        cases = load(which)
        if args.live:
            cases = [c for c in cases if c["customer_turns"] and not CALENDAR.search(" ".join(c["customer_turns"]))]
            step = max(1, len(cases) // args.n)
            results = asyncio.run(live(cases[::step], args.live.rstrip("/"), args.tms, args.workers))
        else:
            results = asyncio.run(offline(cases, args.chaos))
        ok &= report(f"{which}{' (chaos)' if args.chaos else ''}{' (live)' if args.live else ''}", results)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
