from sosync import agent, config, llm
from sosync.llm import APIStatusError
from sosync.sim import Simulation


def test_full_ai_run_with_a_fake_model(offline):
    sim = Simulation(1, "ai")
    result = sim.run()
    assert sim.finished and len(sim.frames) == sim.total_turns + 1
    assert result["ai_calls"] > 0 and offline.read_calls > 0 and offline.agent_calls > 0
    assert any(e["kind"] == "tool" and e["name"] == "create_case" for e in sim.room.trace)
    assert any(e["kind"] == "tool" and e["name"] == "dispatch" for e in sim.room.trace)
    assert result["people_rescued_by_crews"] > 0
    first = offline.payloads[1] if not offline.payloads[0].get("tools") else offline.payloads[0]
    assert len(first.get("tools") or offline.payloads[1]["tools"]) == len(agent.TOOLS)


def test_the_report_has_what_the_agent_needs(offline):
    sim = Simulation(1, "ai")
    for _ in range(6):
        sim.step()
    report = next(e["text"] for e in reversed(sim.room.trace) if e["kind"] == "report")
    for section in ("CREWS", "OPEN CASES", "NEW MESSAGES", "OFFICIAL ALERTS"):
        assert section in report
    assert "places:" in report


def test_when_the_daily_quota_runs_out_the_room_keeps_working_without_ai(offline, monkeypatch):
    class Exhausted:
        def chat(self, payload):
            raise APIStatusError(429, '{"error": {"message": "Quota exceeded for requests per day (RPD)"}}')
    llm.set_backend(Exhausted())
    sim = Simulation(1, "ai")
    result = sim.run()
    assert "AI unavailable" in sim.room.mode_note
    assert any(e["kind"] == "fallback" for e in sim.room.trace)
    assert result["people_rescued_by_crews"] > 0  # the rules fallback still rescued people


def test_the_daily_cap_stops_calls_before_the_free_quota(offline, monkeypatch):
    monkeypatch.setattr(config, "DAILY_CALL_CAP", 2)
    monkeypatch.setattr(llm, "calls_today", lambda: 2)
    sim = Simulation(1, "ai")
    sim.step(); sim.step()
    assert offline.calls == 0
    assert "cap" in sim.room.mode_note


def test_bad_tool_arguments_go_back_to_the_model():
    sim = Simulation(1, "rules")
    assert "error" in agent.execute(sim.room, "dispatch", {"resource_id": "B1"})
    assert "error" in agent.execute(sim.room, "dispatch", None)
    assert "error" in agent.execute(sim.room, "launch_missiles", {})


def test_tool_schemas_are_portable():
    for t in agent.tool_defs():
        params = t["function"]["parameters"]
        assert params["type"] == "object" and "$defs" not in str(params) and "anyOf" not in str(params)


def test_the_autopilot_sends_idle_crews_the_agent_left_waiting():
    from sosync.sim import Simulation
    sim = Simulation(1, "ai")
    sim.room.commander = "auto"
    for _ in range(6):
        sim.step()
    f = sim.frames[-1]
    waiting = [c for c in f["cases"] if c["status"] == "open" and c["place"]["precision"] != "area"]
    idle = [r for r in f["resources"] if r["status"] == "idle" and r["kind"] != "helicopter"]
    assert not (waiting and idle)
