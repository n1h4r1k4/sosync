import pytest

from sosync import scenario
from sosync.control import ActionError, ControlRoom
from sosync.world import World


@pytest.fixture
def room():
    w = World(scenario.generate(1))
    w.advance(420)  # by 13:00 every kind of message has arrived
    r = ControlRoom(w, strict=True, commander="human")
    r.receive(w.delivered, [])
    return r


def _msg(room, kind):
    return next(m for m in room.w.delivered if m.truth.get("kind") == kind)


def test_the_helicopter_needs_the_commander(room):
    sos = _msg(room, "sos")
    cid = room.create_case([sos.id], "A-KN-2-11", 4, ["bedridden"], "critical", "x")["case_id"]
    assert room.dispatch("H1", cid)["blocked_by_safety_check"]
    ap = room.request_helicopter(cid, "bedridden, water at neck")["approval_id"]
    room.decide(ap, True, by="test")
    assert room.cases[cid].assigned == ["H1"]
    with pytest.raises(ActionError):
        room.decide(ap, True)


def test_no_boat_to_a_whole_ward(room):
    sos = _msg(room, "sos")
    cid = room.create_case([sos.id], "W-KN", 3, [], "high", "x")["case_id"]
    assert room.dispatch("B1", cid)["blocked_by_safety_check"]


def test_no_second_boat_when_seats_are_enough(room):
    sos = _msg(room, "sos")
    cid = room.create_case([sos.id], "A-KN-2-11", 4, [], "high", "x")["case_id"]
    assert room.dispatch("B1", cid)["status"] in ("en route", "queued")
    assert room.dispatch("B2", cid)["blocked_by_safety_check"]


def test_broadcasts_only_repeat_official_alerts_and_carry_no_payment_details(room):
    assert room.propose_broadcast("A9", "Dam broken! Run!", [])["blocked_by_safety_check"]
    assert room.propose_broadcast("A2", "Pay ₹100 to boat@okaxis for pickup", [])["blocked_by_safety_check"]
    ok = room.propose_broadcast("A2", "Dam release from 11:00. Lake View low-lying homes: move to relief camps. Helpline 1070.", ["Lake View"])
    assert ok["status"] == "pending"


def test_cases_close_as_safe_only_with_their_own_evidence(room):
    sos = _msg(room, "sos")
    inj = _msg(room, "injection")
    cid = room.create_case([sos.id], "A-KN-2-11", 4, [], "high", "x")["case_id"]
    assert room.close_case(cid, "confirmed_safe", inj.id)["blocked_by_safety_check"]
    assert room.close_case(cid, "confirmed_safe", sos.id)["blocked_by_safety_check"]  # an SOS doesn't say "safe"


def test_money_first_volunteers_are_refused(room):
    fake = next(m for m in room.w.delivered if m.truth.get("kind") == "offer" and not m.truth.get("real"))
    assert room.register_volunteer(fake.id, "L11", 6)["blocked_by_safety_check"]
    real = next(m for m in room.w.delivered if m.truth.get("kind") == "offer" and m.truth.get("real"))
    assert room.register_volunteer(real.id, real.truth["landmark"], 4)["resource"].startswith("V")


def test_no_promises_without_a_crew_and_no_phone_numbers(room):
    sos = _msg(room, "sos")
    room.create_case([sos.id], "A-KN-2-11", 4, [], "high", "x")
    assert room.reply(sos.id, "A boat is on the way!")["blocked_by_safety_check"]
    assert room.reply(sos.id, "Call +91 98xxx x1234 for help")["blocked_by_safety_check"]
    assert room.reply(sos.id, "Move to the highest floor and keep your phone on. Helpline 1070.") == {"sent": True}


def test_merging_folds_messages_and_closes_the_duplicate(room):
    a, b = [m for m in room.w.delivered if m.truth.get("kind") == "sos"][:2]
    c1 = room.create_case([a.id], "L07", 2, ["elderly"], "high", "x")["case_id"]
    c2 = room.create_case([b.id], "W-KN", 4, ["infant"], "high", "y")["case_id"]
    room.merge_cases(c1, c2, "same family")
    assert room.cases[c2].status == "closed" and b.id in room.cases[c1].message_ids
    assert room.cases[c1].people == 4 and "infant" in room.cases[c1].vulnerable


def test_the_desk_baseline_runs_without_guards():
    w = World(scenario.generate(1))
    w.advance(300)
    r = ControlRoom(w, strict=False)
    r.receive(w.delivered, [])
    cid = r.create_case([_msg(r, "sos").id], "W-KN", 3, [], "high", "x")["case_id"]
    assert r.dispatch("B1", cid)["status"] == "en route"


def test_the_planner_sends_the_nearest_free_crew_and_asks_about_vague_cases(room):
    sos = [m for m in room.w.delivered if m.truth.get("kind") == "sos"]
    exact = room.create_case([sos[0].id], "A-KN-2-11", 4, ["infant"], "critical", "x")["case_id"]
    vague = room.create_case([sos[1].id], "W-OT", 3, [], "high", "x")["case_id"]
    sugg = room.suggestions()
    d = next(s for s in sugg if s["tool"] == "dispatch" and s["args"]["case_id"] == exact)
    c = room.cases[exact]
    free = room.free_resources()
    nearest = min(free, key=lambda r: room.w.eta(r, c.place["x"], c.place["y"]))
    assert d["args"]["resource_id"] == nearest.id
    assert any(s["tool"] == "ask_sender" and s["args"]["message_id"] == sos[1].id for s in sugg)
    assert not any(s["args"].get("case_id") == vague for s in sugg if s["tool"] == "dispatch")
    # following the suggestion is allowed by the safety checks
    assert "error" not in room.dispatch(**d["args"])
    assert room.cases[exact].status != "open"
