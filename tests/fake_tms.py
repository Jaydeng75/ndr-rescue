"""An in-memory TMS that behaves like the sandbox, including its bad days."""
import json
import os
import random
from datetime import date, timedelta

import httpx

from app import db

SERVED = {"560038", "400021", "110016", "411021", "226010", "500032", "600020", "641012", "800012", "302015", "400013"}


class FakeTms:
    def __init__(self, today: date, fail: float = 0.0, lose: float = 0.0, seed: int = 1):
        self.today, self.fail, self.lose, self.rng = today, fail, lose, random.Random(seed)
        self.shipments: dict[str, dict] = {}
        self.ndrs: list[dict] = []
        self.answers: dict[str, dict] = {}      # Idempotency-Key -> first good answer
        self.applied: list[tuple[str, str, dict]] = []
        self.calls: list[tuple[str, str]] = []
        self.script: list = []                  # forced behaviour for the next calls: "500", "lose", "429", "ok"

    def add(self, awb: str, reason: str = "CUSTOMER_NOT_REACHABLE", lang: str | None = None, city: str = "Mumbai", **extra) -> str:
        ndr = {"ndr_id": "N" + awb, "awb": awb, "brand": "Wakefit", "reason_code": reason, "courier_remark": "x", "attempt_no": 1,
               "attempted_at": f"{self.today}T03:00:00Z", "payment_mode": "COD", "cod_amount": 399,
               "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": lang},
               "address": {"line1": "108, Civil Lines", "city": city, "pincode": "400013"}, "items": [{"name": "Kurta", "qty": 1}], "status": "open", **extra}
        self.ndrs.append(ndr)
        self.shipments[awb] = {"awb": awb, "status": "NDR", "payment_mode": "COD", "address": dict(ndr["address"]), "next_attempt": None,
                               "opted_out": False, "payment_link": None, "timeline": []}
        return awb

    def count(self, awb: str, op: str) -> int:
        return sum(1 for a, o, _ in self.applied if (a, o) == (awb, op))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path))
        mode = self.script.pop(0) if self.script else (
            "500" if self.rng.random() < self.fail else "lose" if request.method == "POST" and self.rng.random() < self.lose else "ok")
        if mode == "500":
            return httpx.Response(500, json={"error": "boom"})
        if mode == "429":
            return httpx.Response(429, headers={"Retry-After": "0.5"}, json={"error": {"code": "RATE_LIMITED", "message": ""}})
        answer = self.handle(request)
        if mode == "lose":                      # the work is done, the answer never arrives
            raise httpx.ReadTimeout("lost", request=request)
        return answer

    def handle(self, request: httpx.Request) -> httpx.Response:
        parts = request.url.path.strip("/").split("/")
        if parts[1] == "ndr":
            awb = request.url.params.get("awb")
            if awb:
                return httpx.Response(200, json={"data": [n for n in self.ndrs if n["awb"] == awb], "next_page": None})
            page, size = int(request.url.params["page"]), int(request.url.params["per_page"])
            rows = [n for n in self.ndrs if n["status"] == "open"]
            more = page * size < len(rows)
            return httpx.Response(200, json={"data": rows[(page - 1) * size:page * size], "total": len(rows), "page": page, "next_page": page + 1 if more else None})
        if parts[1] == "pincodes":
            return httpx.Response(200, json={"pincode": parts[2], "valid": len(parts[2]) == 6, "serviceable": parts[2] in SERVED})
        ship = self.shipments.get(parts[2])
        if not ship:
            return refuse(404, "NOT_FOUND")
        if request.method == "GET":
            return httpx.Response(200, json=ship)
        return self.write(ship, parts[3], json.loads(request.content), request.headers.get("Idempotency-Key"))

    def write(self, ship: dict, op: str, body: dict, key: str | None) -> httpx.Response:
        if key in self.answers:
            return httpx.Response(200, json=self.answers[key])
        if ship["opted_out"] and op != "opt-out":
            return refuse(409, "OPTED_OUT")
        if op == "reattempt":
            day = date.fromisoformat(body["date"])
            if day.weekday() == 6:
                return refuse(422, "SUNDAY")
            if not self.today <= day <= self.today + timedelta(days=3):
                return refuse(422, "BAD_DATE")
            ship.update(status="REATTEMPT_SCHEDULED", next_attempt={"date": body["date"], "slot": body["slot"]})
        elif op == "address":
            if body["pincode"] not in SERVED:
                return refuse(422, "NOT_SERVICEABLE")
            ship["address"] = body
        elif op == "payment-mode":
            ship.update(payment_mode="PREPAID_PENDING", payment_link=f"https://pay.example/{ship['awb']}")
        elif op == "rto":
            ship.update(status="RTO_CONFIRMED", next_attempt=None)
        elif op == "opt-out":
            ship["opted_out"] = True
        self.applied.append((ship["awb"], op, body))
        for ndr in self.ndrs:
            if ndr["awb"] == ship["awb"] and op in ("reattempt", "rto"):
                ndr["status"] = "closed"
        if key:
            self.answers[key] = json.loads(json.dumps(ship))
        return httpx.Response(200, json=ship)


def refuse(status: int, code: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": code}})


def fresh_database() -> None:
    """Empty the test database. Refuses any database that is not clearly for tests."""
    url = os.getenv("TEST_DATABASE_URL") or "postgresql://localhost/ndr_test"
    assert url.split("?")[0].endswith("_test"), "the test database name must end in _test"
    if db._url != url:
        db.connect(url)
        db.create_tables()
    names = [r["tablename"] for r in db.all("SELECT tablename FROM pg_tables WHERE schemaname=current_schema()")]
    db.execute("TRUNCATE " + ",".join(names) + " RESTART IDENTITY")
