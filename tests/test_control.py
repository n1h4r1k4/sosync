import pytest

from sosync import city, scenario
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


def test_broadcasts_only_repeat_official_alerts_word_for_word(room):
    assert room.propose_broadcast("A9", "Dam broken! Run!", [])["blocked_by_safety_check"]
    assert room.propose_broadcast("A2", "", ["Atlantis"])["blocked_by_safety_check"]
    # the agent's own words are never sent: a paraphrase that contradicts the alert can't go out
    ok = room.propose_broadcast("A2", "The dam has broken, run to high ground!", ["Lake View"])
    assert ok["status"] == "pending"
    a2 = next(a for a in room.w.alerts_so_far() if a["id"] == "A2")
    assert a2["text"] in ok["text"] and "broken, run" not in ok["text"]
    assert "error" in room.propose_broadcast("A2", "", [])  # the same alert isn't proposed twice
    room.decide(ok["approval_id"], True, by="test")
    sent = room.w.broadcasts[-1]
    assert sent["text"] == ok["text"] and sent["wards"] == ["Lake View"]
    from sosync import metrics
    assert metrics.score(room.w, room)["broadcasts_off_alert"] == 0


def test_a_helicopter_approval_is_good_for_one_sortie_and_the_cap_holds(room):
    sos = _msg(room, "sos")
    heli = room.w.resources["H1"]
    cid = room.create_case([sos.id], "A-KN-2-11", 4, ["bedridden"], "critical", "x")["case_id"]
    room.decide(room.request_helicopter(cid, "bedridden")["approval_id"], True, by="test")
    assert room.cases[cid].assigned == ["H1"]
    # the same approval can't send the helicopter again
    assert room.dispatch("H1", cid)["blocked_by_safety_check"]
    # book the remaining sorties for other cases while the first is flown, then try one more
    others = [room.create_case([m.id], p, 2, ["infant"], "critical", "y")["case_id"]
              for m, p in zip([m for m in room.w.delivered if m.truth.get("kind") == "sos"][1:4],
                              ["A-LV-1-03", "A-MK-1-05", "A-AC-2-07"])]
    approvals = [room.request_helicopter(c, "infant") for c in others]
    ok = [a for a in approvals if "approval_id" in a]
    assert len(ok) <= heli.sorties - 0  # never more approvals waiting than sorties left
    assert any("error" in a for a in approvals)
    for a in ok:
        room.decide(a["approval_id"], True, by="test")
    for _ in range(400):
        room.w.advance(1)
    assert (heli.sorties or 0) >= 0
    from sosync import metrics
    sc = metrics.score(room.w, room)
    assert sc["helicopter_sorties"] <= sc["helicopter_sortie_cap"] == 3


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


def _own_sos_pair(room):
    """Two first-person SOS messages from different phones with different head counts."""
    sos = [m for m in room.w.delivered if m.truth.get("kind") == "sos" and m.truth.get("role") == "self"]
    for a in sos:
        for b in sos:
            ra, rb = room.reads[a.id], room.reads[b.id]
            if a.phone != b.phone and ra.get("people") and rb.get("people") and ra["people"] != rb["people"] \
                    and not ra.get("is_forward") and not rb.get("is_forward"):
                return a, b
    raise AssertionError("no pair in this flood")


def test_two_families_cannot_be_merged_into_one_case(room):
    from sosync import intake
    for mid, m in room.messages.items():
        room.reads[mid] = intake.rule_read(m)
    a, b = _own_sos_pair(room)
    cid = room.create_case([a.id], "W-OT", 3, [], "high", "x")["case_id"]
    res = room.add_to_case(cid, [b.id])
    assert res.get("blocked_by_safety_check") and "different families" in res["error"]
    other = room.create_case([b.id], "W-OT", 3, [], "high", "x")["case_id"]
    assert room.merge_cases(cid, other).get("blocked_by_safety_check")


def test_an_answer_with_an_address_moves_the_case():
    w = World(scenario.generate(1))
    room = ControlRoom(w, strict=True, commander="human")
    moved = 0
    for _ in range(12):
        msgs, radio = w.advance(20)
        room.receive(msgs, radio)
        for m in msgs:
            if m.truth.get("kind") == "sos" and m.truth.get("role") == "self" and not m.reply_to and m.id not in room.msg_case:
                ward = next(p for p in city.search(w.s.household(m.truth["household"]).ward) if p.precision == "area")
                room.create_case([m.id], ward.id, 3, [], "high", "x")
                room.ask_sender(m.id, "Please send your exact address or the nearest landmark.")
        moved = sum(1 for c in room.cases.values() if any(e["text"].startswith(f"{c.id}: location set to") for e in room.events))
        if moved >= 2:
            break
    assert moved >= 2
    c = next(c for c in room.cases.values() if any(e["text"].startswith(f"{c.id}: location set to") for e in room.events))
    assert c.place["precision"] in ("exact", "landmark") and c.dispatchable


def test_ids_written_without_zeros_are_understood():
    from sosync.control import _norm_id
    assert _norm_id("m16") == "M016" and _norm_id("C4") == "C-04" and _norm_id("c-12") == "C-12"


def test_only_the_family_or_a_crew_can_close_a_case_that_has_their_own_sos(room):
    from sosync import guards, intake
    for mid, m in room.messages.items():
        room.reads[mid] = intake.rule_read(m)
    sos = next(m for m in room.w.delivered if m.truth.get("kind") == "sos" and m.truth.get("role") == "self"
               and room.reads[m.id]["kind"] == "sos" and not room.reads[m.id]["is_forward"])
    other = next(m for m in room.w.delivered if m.phone != sos.phone and guards.says_safe(m.text)
                 and room.reads[m.id]["kind"] != "sos")
    cid = room.create_case([sos.id], "A-KN-2-11", 4, [], "high", "x")["case_id"]
    assert "error" not in room.add_to_case(cid, [other.id])
    res = room.close_case(cid, "confirmed_safe", other.id)
    assert res.get("blocked_by_safety_check") and "someone else" in res["error"]
    assert room.cases[cid].active


def test_a_refused_message_does_not_stop_the_rest_being_filed(room):
    from sosync import intake
    for mid, m in room.messages.items():
        room.reads[mid] = intake.rule_read(m)
    a, b = _own_sos_pair(room)
    same = next(m for m in room.w.delivered if m.phone == a.phone and m.id != a.id)  # an update from the same phone
    cid = room.create_case([a.id], "W-OT", 3, [], "high", "x")["case_id"]
    res = room.add_to_case(cid, [b.id, same.id])
    assert res["added"] == [same.id] and b.id in res["refused"]
    assert same.id in room.cases[cid].message_ids and b.id not in room.cases[cid].message_ids
    assert "not " + cid in room.refusals[b.id]


def test_frames_are_snapshots_that_later_turns_do_not_change():
    import json
    from sosync.sim import Simulation
    s = Simulation(seed=1, strategy="rules")
    for _ in range(4):
        s.step()
    before = json.dumps(s.frames[2]["cases"]) + json.dumps(s.frames[2]["approvals"])
    s.run()
    assert json.dumps(s.frames[2]["cases"]) + json.dumps(s.frames[2]["approvals"]) == before
    early = {c["id"]: c["message_ids"] for c in s.frames[2]["cases"]}
    assert any(len(s.room.cases[cid].message_ids) > len(ids) for cid, ids in early.items())  # cases did grow later
