import threading
import time

from storm_desk import replay
from storm_desk.events import Run


def _synthetic() -> list[dict]:
    ev = [{"type": "run.started", "t": 0}, {"type": "storm.track", "t": 0.5}]
    t = 1.0

    def add(e):
        nonlocal t
        ev.append({**e, "t": t}); t += 0.7
    for a in ("watch", "risk", "mission", "restore", "dispatch"):
        add({"type": "agent.status", "agent": a, "state": "thinking"})
        for i in range(8):
            add({"type": "agent.log", "agent": a, "kind": "thought", "text": str(i)})
        if a == "watch":
            add({"type": "watch.result"})
        if a == "risk":
            for r in range(1, 6):
                add({"type": "risk.item", "item": {"rank": r, "id": f"i{r}"}})
            add({"type": "risk.done", "items": []})
        if a == "mission":
            for v in ("psr_first", "min_cml"):
                add({"type": "mission.plan", "variant": v})
            for i in range(10):
                add({"type": "drone.finding", "variant": "psr_first", "sid": str(i)})
    for v in ("psr_first", "min_cml"):
        add({"type": "plan.written", "variant_id": v})
        add({"type": "plan.variant", "variant": {"id": v}})
    add({"type": "run.done"})
    return ev


def test_schedule_phases_and_budget():
    seq = replay.schedule(_synthetic())
    ts = [t for t, _, _ in seq]
    assert ts == sorted(ts)
    assert max(b - a for a, b in zip(ts, ts[1:])) <= 7.0 + 1e-9
    phases = {e["phase"]: t for t, e, m in seq if m}
    assert list(phases) == ["storm", "watch", "risk", "risk_top", "mission", "findings", "restore", "dispatch", "plans"]
    assert phases["watch"] == 3.0 and phases["risk"] == 10.0 and phases["mission"] == 31.0
    assert 22.0 <= phases["risk_top"] <= 24.0
    assert phases["restore"] >= 51.0 and phases["dispatch"] >= 61.0
    top = next(e for _, e, m in seq if m and e["phase"] == "risk_top")
    assert top["item_id"] == "i1"
    done = [t for t, e, _ in seq if e["type"] == "run.done"][0]
    assert done <= 81 and ts[-1] == done
    pv = [t for t, e, _ in seq if e["type"] == "plan.variant"]
    assert 72 <= min(pv) and max(pv) <= 78.5
    # relative order of the recorded events is preserved
    orig = [e["type"] for e in _synthetic()]
    assert [e["type"] for _, e, m in seq if not m] == orig


def _drive(run, seq, ctl):
    for T, e, m in seq:
        s = ctl.wait_for(T, m)
        run.emit(e)
        ctl.released(s, m)
    ctl.finished = True


def test_pause_step_resume():
    run = Run("replay")
    run.ctl = ctl = replay.ReplayControl(run)
    mk = lambda ph: {"type": "story.phase", "phase": ph}
    seq = [(0.0, {"type": "a"}, False), (0.2, {"type": "b"}, False), (0.4, mk("watch"), True),
           (0.6, {"type": "c"}, False), (0.8, mk("risk"), True), (1.0, {"type": "d"}, False)]
    th = threading.Thread(target=_drive, args=(run, seq, ctl))
    ctl.pause()
    th.start()
    time.sleep(0.3)
    assert [e["type"] for e in run.events] == []           # paused before anything
    ctl.step()
    time.sleep(0.2)
    assert [e["type"] for e in run.events] == ["a", "b", "story.phase"]   # up to and including the marker
    assert run.events[-1]["t"] == 0.4 and ctl.paused
    time.sleep(0.4)
    assert len(run.events) == 3                              # still paused
    ctl.step()
    time.sleep(0.2)
    assert [e["type"] for e in run.events][-2:] == ["c", "story.phase"] and run.events[-1]["t"] == 0.8
    ctl.resume()
    th.join(3)
    assert [e["type"] for e in run.events][-1] == "d"
    assert abs(run.events[-1]["t"] - 1.0) < 0.15            # story clock continuous across the pauses
