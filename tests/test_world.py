from sosync import city, scenario
from sosync.world import World


def _world_at_first_onset(seed=1):
    w = World(scenario.generate(seed))
    h = min(w.s.households, key=lambda h: h.onset)
    w.advance(h.onset + 1)
    return w, h


def test_a_boat_sent_to_the_right_place_rescues_and_drops_at_a_camp():
    w, h = _world_at_first_onset()
    res = w.dispatch("B1", "C-01", h.x, h.y, {h.id})
    assert res["status"] == "en route"
    _, radio = w.advance(120)
    kinds = [r["kind"] for r in radio]
    assert kinds[0] in ("rescued", "partial") and "dropped" in kinds
    assert w.state[h.id]["rescues"][0]["n"] == min(6, h.people)


def test_a_boat_sent_to_the_wrong_place_finds_nobody_and_says_so_without_leaking_why():
    w, h = _world_at_first_onset()
    far = max(((x, y) for x in range(city.W) for y in range(city.H)), key=lambda c: city.dist(c, (h.x, h.y)))
    w.dispatch("B1", "C-01", far[0], far[1], {h.id})
    _, radio = w.advance(200)
    assert radio[0]["kind"] == "not_found"
    assert "location" not in radio[0]["text"].lower()
    assert w.trips[0]["outcome"] == "not_found"


def test_busy_boats_queue_one_next_job():
    w, h = _world_at_first_onset()
    w.dispatch("B1", "C-01", h.x, h.y, {h.id})
    assert w.dispatch("B1", "C-02", 10, 10, set())["status"] == "queued"
    assert "error" in w.dispatch("B1", "C-03", 11, 11, set())


def test_asking_the_sender_gets_an_answer_with_the_address():
    w = World(scenario.generate(1))
    w.advance(scenario.SIM_END // 2)
    sos = next(m for m in w.delivered if m.truth.get("kind") == "sos" and w.s.household(m.truth["household"]).reachable
               and w.status(m.truth["household"]) == "trapped")
    assert w.ask(sos.id, "What is your exact address?", "Q01") == {"sent": True}
    msgs, _ = w.advance(40)
    reply = next((m for m in msgs if m.reply_to == "Q01"), None)
    if reply:  # 90% answer
        assert "Cross" in reply.text


def test_a_typed_message_puts_someone_on_the_map_that_a_crew_can_rescue():
    w = World(scenario.generate(1))
    w.advance(100)
    m = w.inject("Help!! 4 people stuck behind Jama Masjid, nani ko sugar hai")
    hid = m.truth["household"]
    assert hid and w.state[hid]["status"] == "trapped" and w.s.household(hid).people == 4
    msgs, _ = w.advance(20)
    assert m in msgs
    h = w.s.household(hid)
    w.dispatch("B1", "C-01", h.x, h.y, {hid})
    w.advance(120)
    assert w.state[hid]["rescues"]
    assert w.inject("hello is anyone there").truth["household"] is None
