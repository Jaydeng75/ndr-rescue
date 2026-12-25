"""HTTP contract of the test hooks, the console and the chat."""
import pytest
from fastapi.testclient import TestClient

from app import agent, config, db, main, tenants
from evals.run import load, offline


@pytest.fixture
def api(world, monkeypatch):
    monkeypatch.setattr(config, "EVAL_HOOKS", True)
    monkeypatch.setattr(config, "DESK_PASSWORD", "pw")
    world.tms.add("A1", "ADDRESS_ISSUE", "ta")
    return TestClient(main.app)       # no "with": startup would open the real database


def start(api):
    return api.post("/api/eval/conversations", json={"awb": "A1", "tms_api_key": "key"})


def test_eval_hooks_contract(api, world):
    r = start(api)
    assert r.status_code == 200 and set(r.json()) == {"conversation_id", "messages"}
    assert set(r.json()["messages"][0]) == {"text"}
    r = api.post(f"/api/eval/conversations/{r.json()['conversation_id']}/messages", json={"text": "STOP"})
    assert list(r.json()) == ["messages"] and world.tms.shipments["A1"]["opted_out"]


def test_eval_hooks_can_be_switched_off(api, monkeypatch):
    monkeypatch.setattr(config, "EVAL_HOOKS", False)
    assert start(api).status_code == 404


def test_unknown_awb_is_404(api):
    assert api.post("/api/eval/conversations", json={"awb": "ZZ", "tms_api_key": "key"}).status_code == 404


def test_console_needs_login(api):
    assert api.get("/api/desk/conversations").status_code == 401
    assert api.post("/api/desk/login", json={"user": "desk", "password": "no"}).status_code == 401


def test_console_flow(api, world):
    api.post("/api/desk/login", json={"user": "desk", "password": "pw"})
    conv = start(api).json()["conversation_id"]
    view = api.get(f"/api/desk/conversations/{conv}").json()
    assert view["shipment"]["phone"] == "••••••1521" and view["timeline"][0]["kind"] == "NDR_RECEIVED"
    base = f"/api/desk/conversations/{conv}"
    assert api.post(f"{base}/messages", json={"text": "hi"}).status_code == 409       # take over first
    assert api.post(f"{base}/takeover").status_code == 200
    assert api.post(f"{base}/messages", json={"text": "10% discount for you"}).status_code == 422
    assert api.post(f"{base}/messages", json={"text": "Hello, how can I help?"}).status_code == 200
    assert api.post(f"{base}/plan", json={"day": "2026-12-27", "slot": "morning"}).status_code == 422
    assert api.post(f"{base}/plan", json={"day": "2026-12-22", "slot": "evening"}).status_code == 200
    assert world.tms.count("A1", "reattempt") == 1
    assert api.get("/api/desk/metrics?source=eval").json()["rescued"] == 1


def test_chat_hides_eval_conversations(api):
    conv = start(api).json()["conversation_id"]
    assert api.get(f"/api/chat/{conv}").status_code == 404


def test_voice_call_books_through_the_agent(api, world):
    import asyncio
    from app import worker
    agent.save_shipment(world.tenant, world.tms.ndrs[-1])
    conv, _ = agent.start(world.tenant, "A1", "demo")
    worker.ring(agent.load(conv["id"]))
    url = f"/api/chat/{conv['id']}/call"
    assert "1" in api.post(url, json={"action": "answer"}).json()["say"]
    assert api.post(url, json={"action": "2"}).json()["over"] is False
    assert api.post(url, json={"action": "1"}).json()["over"] is True
    assert world.tms.shipments["A1"]["next_attempt"] == {"date": "2026-12-22", "slot": "afternoon"}
    assert agent.load(conv["id"])["lang"] == "ta"
    assert asyncio.run(agent.on_message(conv["id"], "நன்றி"))


@pytest.mark.parametrize("which", ["samples", "held-out A", "held-out B"])
@pytest.mark.parametrize("chaos", [False, True])
def test_evals_stay_green(which, chaos):
    import asyncio
    bad = [(r["case"]["conversation_id"], r["wrong"]) for r in asyncio.run(offline(load(which), chaos)) if r["wrong"]]
    assert bad == []
