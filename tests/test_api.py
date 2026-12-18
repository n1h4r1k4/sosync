import time

from fastapi.testclient import TestClient

from sosync import server


def _client():
    return TestClient(server.app)


def test_config_city_and_a_no_ai_run():
    c = _client()
    assert c.get("/api/city").json()["w"] == 48
    cfg = c.get("/api/config").json()
    assert {s["name"] for s in cfg["strategies"]} == {"ai", "rules", "desk", "oracle"}
    assert c.post("/api/run", json={"seed": 2, "strategy": "rules", "commander": "auto"}).json() == {"ok": True}
    c.post("/api/step")
    for _ in range(50):
        if not server.runner.busy:
            break
        time.sleep(0.05)
    st = c.get("/api/state").json()
    assert st["run"]["strategy"] == "rules" and st["frame"]["turn"] >= 1
    assert st["frame"]["score"]["critical_people"] > 0


def test_bad_requests_are_explained():
    c = _client()
    assert c.post("/api/run", json={"seed": 2, "strategy": "nope"}).status_code == 400
    assert c.post("/api/run", json={"seed": 0, "strategy": "desk"}).status_code == 400
    assert c.get("/api/runs/../../etc/passwd").status_code == 404


def test_human_commander_decides_from_the_ui():
    c = _client()
    c.post("/api/run", json={"seed": 1, "strategy": "rules", "commander": "human"})
    room = server.runner.sim.room
    room.w.advance(200)
    room.receive(room.w.delivered, [])
    sos = next(m for m in room.w.delivered if m.truth.get("kind") == "sos")
    cid = room.create_case([sos.id], "A-KN-2-11", 3, ["infant"], "critical", "x")["case_id"]
    ap = room.request_helicopter(cid, "infant, boats far")["approval_id"]
    assert c.post(f"/api/approvals/{ap}", json={"approve": True}).json()["status"] == "approved"
    assert c.post(f"/api/approvals/{ap}", json={"approve": True}).status_code == 400


def test_the_hosted_session_rebuilds_the_same_run_whether_warm_or_cold():
    c = _client()
    base = {"nonce": "t1", "seed": 1, "strategy": "rules", "commander": "human"}
    # step forward one turn at a time until the helicopter request appears (flood 1 asks at 06:40)
    turns, st = 0, None
    while turns < 6:
        turns += 1
        st = c.post("/api/session", json=base | {"turns": turns}).json()
        if any(a["status"] == "pending" for a in st["frame"]["approvals"]):
            break
    ap = next(a for a in st["frame"]["approvals"] if a["status"] == "pending")
    actions = [{"at": turns, "kind": "decide", "approval_id": ap["id"], "approve": True},
               {"at": turns, "kind": "inject", "text": "Help! 4 people stuck behind Jama Masjid, water at chest"}]
    now = c.post("/api/session", json=base | {"turns": turns, "actions": actions}).json()
    assert next(a for a in now["frame"]["approvals"] if a["id"] == ap["id"])["status"] == "approved"
    warm = c.post("/api/session", json=base | {"turns": turns + 3, "actions": actions}).json()
    server._cache.clear()
    cold = c.post("/api/session", json=base | {"turns": turns + 3, "actions": actions}).json()
    for k in ("cases", "resources", "approvals", "score"):
        assert warm["frame"][k] == cold["frame"][k]
    assert len(warm["messages"]) == len(cold["messages"])
    assert any(m["channel"] == "Typed in the UI" for m in cold["messages"])
    # incremental slices, and AI is refused in the hosted demo
    part = c.post("/api/session", json=base | {"turns": turns + 3, "actions": actions, "since_message": 5}).json()
    assert len(part["messages"]) == len(cold["messages"]) - 5


def test_the_hosted_ai_run_is_rebuilt_from_the_browsers_log_without_calling_the_model(monkeypatch):
    from sosync import config, llm
    from tests.fakes import FakeModel
    fake = FakeModel()
    llm.set_backend(fake)
    c = _client()
    base = {"nonce": "ai1", "seed": 1, "strategy": "ai", "commander": "auto"}
    log, st = {}, None
    for turn in range(1, 6):
        st = c.post("/api/session", json=base | {"turns": turn, "ai_log": log}).json()
        assert st["frame"]["turn"] == turn
        log |= st["ai_log"]
    assert sorted(int(t) for t in log) == [1, 2, 3, 4, 5] and fake.calls > 0
    # asking for several turns at once still makes at most one turn of model calls
    jump = c.post("/api/session", json=base | {"nonce": "ai2", "turns": 4}).json()
    assert jump["frame"]["turn"] == 1
    # a fresh server instance rebuilds the first run from the log alone: same state, no model calls
    server._cache.clear()
    calls = fake.calls
    cold = c.post("/api/session", json=base | {"turns": 5, "ai_log": log}).json()
    assert fake.calls == calls
    for k in ("cases", "resources", "approvals", "score", "links", "flags", "stats"):
        assert cold["frame"][k] == st["frame"][k], k
    assert cold["ai_log"] == {}
    # a record the browser edits (here: a made-up dispatch) or one without the server's signature is refused
    server._cache.clear()
    import copy, json as _json
    forged = copy.deepcopy(log)
    forged["2"]["trace"].append({"kind": "tool", "name": "dispatch", "args": {"resource_id": "B1", "case_id": "C-01"}})
    assert c.post("/api/session", json=base | {"turns": 5, "ai_log": forged}).status_code == 400
    unsigned = {t: {k: v for k, v in r.items() if k != "sig"} for t, r in log.items()}
    assert c.post("/api/session", json=base | {"turns": 5, "ai_log": unsigned}).status_code == 400
    # a signed record only fits the run it was made for
    assert c.post("/api/session", json=base | {"nonce": "other", "turns": 5, "ai_log": log}).status_code == 400
    # the signature survives the browser's JSON round trip
    assert c.post("/api/session", json=base | {"turns": 5, "ai_log": _json.loads(_json.dumps(log))}).status_code == 200
    # without a key the hosted site refuses the AI strategy and offers the others
    monkeypatch.setattr(config, "API_KEY", "")
    assert c.post("/api/session", json=base | {"nonce": "ai3"}).status_code == 400
