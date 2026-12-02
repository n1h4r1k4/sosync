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
