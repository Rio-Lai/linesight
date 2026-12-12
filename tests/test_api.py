import pytest
from fastapi.testclient import TestClient

from storm_desk.api import app

client = TestClient(app)


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200
    j = r.json()
    assert {"turingdb", "api_key", "replay_present"} <= set(j)
    assert isinstance(j["api_key"], bool)


def test_network():
    try:
        import storm_desk.network  # noqa: F401
    except Exception:
        pytest.skip("network module not available")
    if not client.get("/api/health").json()["turingdb"]:
        pytest.skip("TuringDB not reachable")
    r = client.get("/api/network")
    assert r.status_code == 200
    assert {"substations", "lines", "segments", "projection"} <= set(r.json())


def test_realnet():
    from storm_desk import config
    if not (config.REALNET_DIR / "hubs.geojson").exists():
        pytest.skip("realnet inputs missing")
    r = client.get("/api/realnet")
    assert r.status_code == 200
    s = r.json()["stats"]
    assert s["hubs_selected"] == 356 and s["sorties"] == 2432
    assert abs(s["total_line_km"] - 3393) < 30
    assert "OpenStreetMap" in s["licence"]


def test_eval_and_plans_empty():
    assert client.get("/api/plans").status_code == 200
    assert client.get("/api/audit").status_code == 200


def test_sse_past_then_live():
    import json
    import threading
    import time

    from storm_desk.events import new_run
    run = new_run("live")
    run.emit({"type": "run.started", "run_id": run.run_id})
    threading.Timer(0.3, lambda: run.emit({"type": "run.done", "run_id": run.run_id, "duration_s": 0.3})).start()
    got = []
    with client.stream("GET", f"/api/stream?run_id={run.run_id}") as r:
        for line in r.iter_lines():
            if line.startswith("data:"):
                got.append(json.loads(line[5:]))
                if got[-1]["type"] == "run.done":
                    break
    assert [e["type"] for e in got] == ["run.started", "story.phase", "run.done"]
    assert [e["seq"] for e in got] == [0, 1, 2]


def test_retime():
    from storm_desk.replay import retime
    ts = [0, 1, 2, 3, 4, 5, 30, 31, 32, 33, 34, 35, 80, 81, 82, 83, 84, 85, 86, 200]
    out = retime(ts)
    assert out == sorted(out) and abs(out[-1] - 88) < 0.5
    assert max(b - a for a, b in zip(out, out[1:])) <= 6.0001


@pytest.mark.parametrize("storm", [
    {"waypoints": [[52.0, -2.5]]},                                   # one point
    {"waypoints": [[52.0, -2.5]] * 6},                               # too many
    {"waypoints": [[10.0, 0.0], [11.0, 1.0]]},                       # outside the network
    {"waypoints": [[52.0, -2.5], [52.1, -2.4]], "radius_km": 500},   # silly radius
])
def test_custom_storm_validation(storm):
    r = client.post("/api/run", json={"mode": "live", "storm": storm})
    assert r.status_code == 422
    assert r.json()["detail"]
