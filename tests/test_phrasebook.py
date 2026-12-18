"""The realistic message set: same floods as the templates, worded the way people really write."""
import re

from sosync import city, intake, scenario
from sosync.control import ControlRoom
from sosync.world import World


def _run(seed, wording):
    w = World(scenario.generate(seed, wording=wording))
    w.advance(scenario.SIM_END)
    return w


def test_both_wordings_describe_the_same_flood():
    a, b = scenario.generate(3, wording="templates"), scenario.generate(3, wording="realistic")
    strip = lambda h: (h.id, h.x, h.y, h.people, tuple(h.vulnerable), h.refuge, h.onset, h.deadline)
    assert [strip(h) for h in a.households] == [strip(h) for h in b.households]
    assert [(p.t, p.kind, p.household) for p in a.plans] == [(p.t, p.kind, p.household) for p in b.plans]


def test_realistic_messages_span_languages_scripts_and_voice_notes():
    msgs = [m for seed in (1, 2, 3) for m in _run(seed, "realistic").delivered]
    assert len({m.lang for m in msgs}) >= 7
    assert any(re.search(r"[ऀ-ॿ]", m.text) for m in msgs)  # Devanagari
    assert any(re.search(r"[஀-௿]", m.text) for m in msgs)  # Tamil script
    assert any(m.text.startswith("[Voice note") for m in msgs)
    assert not any("{" in m.text or "}" in m.text for m in msgs)  # no unfilled template slots


def test_the_keyword_reader_was_written_for_the_templates_and_misses_more_on_realistic_messages():
    def found(seed, wording):
        w = _run(seed, wording)
        sos = [m for m in w.delivered if m.truth.get("kind") == "sos"]
        return sum(intake.rule_read(m.public())["kind"] in ("sos", "relative_report", "update") for m in sos) / len(sos)
    assert found(2, "realistic") < found(2, "templates") - 0.2


def test_addresses_are_found_with_or_without_a_house_number_prefix():
    for text in ("No. 11, 2nd Cross, Kamala Nagar", "#11, 2nd cross, Kamala Nagar", "11, 2nd cross, kamala nagar"):
        assert city.search(text)[0].id == "A-KN-2-11"


def test_the_planner_puts_the_family_at_risk_soonest_first():
    w = World(scenario.generate(1, wording="templates"))
    w.advance(300)
    room = ControlRoom(w, strict=True)
    room.receive(w.delivered, [])
    sos = [m for m in w.delivered if m.truth.get("kind") == "sos"]
    # same street, same people: a bedridden man in a single-floor house is at risk before a family on a terrace
    frail = room.create_case([sos[0].id], "A-KN-2-11", 3, ["bedridden"], "normal", "x")["case_id"]
    roof = room.create_case([sos[1].id], "A-KN-2-13", 3, [], "normal", "y")["case_id"]
    room.cases[frail].refuge, room.cases[roof].refuge = "single_floor", "terrace"
    d_frail, d_roof = room.danger_at(room.cases[frail]), room.danger_at(room.cases[roof])
    assert d_frail is not None and (d_roof is None or d_frail < d_roof)
    assert [c.id for c in room.open_cases()][:1] == [frail]
