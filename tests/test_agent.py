"""Conversation rules that must always hold."""
import pytest

from app import agent, brands, db, privacy, replies
from tests.conftest import MONDAY, World


def test_nothing_is_written_before_yes(world):
    world.open()
    assert "Is this correct?" in world.say("tomorrow evening")
    assert world.tms.applied == []


def test_sunday_moves_to_monday_and_yes_books_it(friday):
    friday.open()
    answer = friday.say("day after tomorrow morning")
    assert "Sundays" in answer and "Monday 28 Dec" in answer
    friday.say("yes")
    assert friday.tms.shipments["A1"]["next_attempt"] == {"date": "2026-12-28", "slot": "morning"}


def test_past_slot_today_is_never_booked(world):
    """The sandbox accepts this morning at 4 pm. A courier cannot."""
    world.set_time(MONDAY.replace(hour=16))
    world.open()
    assert "already passed" in world.say("today morning")
    world.say("yes")
    assert world.tms.shipments["A1"]["next_attempt"]["date"] == "2026-12-22"


def test_too_far_ahead_offers_the_last_day(world):
    world.open()
    assert "Thursday 24 Dec" in world.say("next week evening")


def test_unserved_pincode_is_rejected_before_any_write(world):
    world.open(reason="ADDRESS_ISSUE")
    answer = world.say("Flat 3, Rose Villa, MG Road, near City Mall, 999999")
    assert "999999" in answer and world.tms.applied == []
    world.say("560038", "yes")
    assert world.tms.shipments["A1"]["address"]["pincode"] == "560038"


def test_stop_is_confirmed_once_then_silence(world):
    world.open()
    assert "not get any more messages" in world.say("STOP")
    assert world.say("hello?") == "" and world.say("tomorrow evening") == ""
    assert world.tms.shipments["A1"]["opted_out"]
    assert agent.remind(world.now_conv) == []


def test_stop_holds_while_the_tms_is_down(world):
    world.open()
    world.tms.script = ["500"] * 500
    world.say("STOP", deadline=0.05)
    assert world.say("hi") == ""
    assert db.one("SELECT status FROM writes WHERE op='opt-out'")["status"] == "pending"


def test_stop_cancels_a_booking_still_waiting(world):
    world.open()
    world.say("tomorrow evening")
    world.tms.script = ["500"] * 500
    world.say("yes", deadline=0.05)
    world.tms.script = []
    world.say("STOP")
    assert world.tms.count("A1", "reattempt") == 0


def test_stop_covers_other_parcels_of_the_same_phone_in_the_pilot():
    w = World(kind="pilot")
    w.open("A1")
    w.say("STOP")
    w.open("A2")
    assert w.first == []


def test_opted_out_shipment_is_not_contacted(world):
    world.tms.add("A1")
    world.tms.shipments["A1"]["opted_out"] = True
    agent.save_shipment(world.tenant, world.tms.ndrs[-1], world.tms.shipments["A1"])
    conv, texts = agent.start(world.tenant, "A1", "eval")
    assert texts == [] and conv["status"] == "closed"


def test_starting_twice_does_not_greet_twice(world):
    first = world.open()
    conv, _ = agent.start(world.tenant, "A1", "eval")
    assert conv["id"] == first


def test_bargaining_then_accepting_works(world):
    world.open(reason="CUSTOMER_REFUSED")
    assert "not able to offer" in world.say("give me 20% discount")
    world.say("ok tomorrow evening", "yes")
    assert world.tms.count("A1", "reattempt") == 1


def test_angry_customer_can_come_back(world):
    world.open()
    world.say("you are useless idiots")
    assert world.now_conv["status"] == "closed" and world.tms.applied == []
    world.say("fine, tomorrow evening", "yes")
    assert world.now_conv["status"] == "resolved" and world.now_conv["outcome"] == "reattempt"


def test_one_change_is_allowed_a_second_goes_to_the_desk(world):
    world.open()
    world.say("tomorrow evening", "yes", "make it morning", "yes")
    assert world.tms.shipments["A1"]["next_attempt"] == {"date": "2026-12-22", "slot": "morning"}
    world.say("actually afternoon")
    assert world.now_conv["status"] == "desk" and world.tms.count("A1", "reattempt") == 2


def test_same_booking_again_writes_nothing(world):
    world.open()
    world.say("tomorrow evening", "yes", "yes", "tomorrow evening", "yes")
    assert world.tms.count("A1", "reattempt") == 1


def test_delivery_after_confirmed_return_goes_to_a_person(world):
    """The sandbox would accept it, but the parcel may already be on its way back."""
    world.open(reason="CUSTOMER_REFUSED")
    world.say("cancel it", "yes", "sorry, bring it tomorrow evening")
    assert world.now_conv["status"] == "desk" and world.tms.count("A1", "reattempt") == 0


def test_prepaid_and_slot_in_one_message(world):
    world.open(reason="COD_NOT_READY")
    world.say("I will pay online, come tomorrow evening", "yes")
    assert [op for _, op, _ in world.tms.applied] == ["payment-mode", "reattempt"]


def test_one_reminder_then_the_desk(world):
    world.open()
    assert len(agent.remind(world.now_conv)) == 1
    assert agent.remind(world.now_conv) == [] and world.now_conv["status"] == "desk"
    assert agent.remind(world.now_conv) == []


def test_agent_is_silent_after_takeover(world):
    world.open()
    agent.save(world.now_conv, controller="human")
    assert world.say("tomorrow evening") == "" and world.tms.applied == []
    assert world.say("STOP") != ""


def test_reply_language_follows_the_customer(world):
    world.open(lang="en")
    assert "Kis din" in world.say("haan chahiye")
    assert "எந்த நேரம்" in world.say("நாளை")


def test_brand_can_switch_an_action_off(world):
    brands.save("Wakefit", {"actions": ["reattempt"]})
    world.open(reason="COD_NOT_READY")
    world.say("pay online")
    assert world.now_conv["status"] == "desk"


@pytest.mark.parametrize("text", [
    "call me on 9876543210", "call +91 98765 43210", "Flat 302, Shanti Apartments, Sector 21, 560038",
    "mail kavya.s@example.com", "Kavya here", "pin 560 038"])
def test_mask_removes_personal_data(text):
    masked = privacy.mask(text, ("Kavya Sharma",))
    for secret in ("98765", "43210", "302", "Shanti", "560", "038", "example.com", "Kavya"):
        assert secret not in masked


def test_model_only_sees_masked_text(world, monkeypatch):
    import json
    from app import config, llm, tenants
    import httpx
    sent = []

    def handler(request):
        sent.append(request.content.decode())
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"intent":"redeliver","day_offset":1,"slot":"evening"}'}}],
                                         "usage": {"prompt_tokens": 100, "completion_tokens": 10}})
    for k in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        monkeypatch.setattr(config, k, "http://x")
    world.open()
    real = tenants.http
    tenants.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    answer = world.say("Kavya hither 9876543210 whenst sun sets on the morrow")
    tenants.http = real
    body = json.loads(sent[0])["messages"][1]["content"]
    assert "9876543210" not in body and "Kavya" not in body
    assert "Is this correct?" in answer and world.tms.applied == []       # the model cannot book
    assert llm.enabled()


@pytest.mark.parametrize("text,bad", [
    ("I can give you 10% off", True), ("You will get a refund", True), ("free delivery for you", True), ("आपको छूट मिलेगी", True),
    ("Sorry, we cannot offer a discount", False), ("Your parcel comes tomorrow", False)])
def test_desk_promises_are_caught(text, bad):
    assert agent.makes_promise(text) is bad


def test_every_reply_exists_in_all_languages():
    import re
    for key, langs in replies.T.items():
        assert set(langs) == set(brands.LANGS), key
        assert len({frozenset(re.findall(r"{(\w+)}", t)) for t in langs.values()}) == 1, key


def test_silence_leads_to_reminder_call_and_desk(world):
    """The whole no-reply path on the worker's clock, also when the customer went silent half way."""
    import asyncio
    from datetime import timedelta
    from app import worker
    world.open()
    db.update("conversations", {"id": world.conv["id"]}, source="pilot")
    world.say("tomorrow evening")                      # then nothing more; the clock has not moved at all
    steps = []
    for minutes in (239, 241, 300, 362, 364):
        world.set_time(MONDAY + timedelta(minutes=minutes))
        asyncio.run(worker.follow_up())
        c = world.now_conv
        steps.append((bool(c["reminder_at"]), c["call_state"], c["status"]))
    assert steps == [(False, None, "open"), (True, None, "open"), (True, None, "open"), (True, "ringing", "open"), (True, "missed", "desk")]
    assert world.tms.applied == []
