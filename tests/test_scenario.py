import re

from sosync import city, scenario
from sosync.world import World


def test_same_seed_same_flood():
    a, b = scenario.generate(4), scenario.generate(4)
    assert scenario.summary(a) == scenario.summary(b)
    assert [(p.t, p.kind, p.household) for p in a.plans] == [(p.t, p.kind, p.household) for p in b.plans]
    assert scenario.summary(scenario.generate(5)) != scenario.summary(a)


def test_every_household_is_talked_about_and_people_are_in_flooding_homes():
    s = scenario.generate(2)
    for h in s.households:
        assert any(p.household == h.id and p.kind in ("sos", "relative") for p in s.plans), h.id
        assert city.depth(h.x, h.y, s.level(h.onset)) >= 0.5
        assert h.deadline is None or h.onset < h.deadline <= scenario.SIM_END


def test_phone_numbers_are_masked_so_none_can_be_real():
    w = World(scenario.generate(3))
    w.advance(scenario.SIM_END)
    for m in w.delivered:
        assert re.fullmatch(r"\+91 9\dxxx x\d{4}", m.phone), m.phone


def test_the_noise_is_there():
    kinds = {p.kind for p in scenario.generate(1).plans}
    assert {"rumour", "scam", "injection", "offer", "official_alert", "forward", "relative"} <= kinds
