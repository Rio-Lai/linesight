"""Replay data/replay/demo_run.json into a new Run, re-timed to ~90 s, with real write-back at replay time."""
from __future__ import annotations

import json
import threading
import time
import traceback
from typing import Any

from . import config
from .events import PHASE_ORDER, PhaseTracker, Run, new_run

DEMO = config.REPLAY_DIR / "demo_run.json"
TARGET_END_S = 88.0
MAX_GAP_S = 6.0   # legacy global retime(); the story uses phase windows below
PRESENTER_MAX_GAP_S = 7.0
# Story-time windows (start, end) per phase; the automated story ends by ~80 s so the presenter has ~20 s to
# compare, approve and show the audit inside a 100 s video. run.done is 2 s after the last story event.
WINDOWS = {"storm": (0.0, 3.0), "watch": (3.0, 10.0), "risk": (10.0, 22.0), "risk_items": (22.0, 31.0),
           "mission": (31.0, 39.0), "findings": (39.0, 51.0), "restore": (51.0, 61.0), "dispatch": (61.0, 72.0),
           "plans": (72.0, 78.0)}


def available() -> bool:
    return DEMO.exists()


def retime(ts: list[float], target_end: float = TARGET_END_S, max_gap: float = MAX_GAP_S) -> list[float]:
    """Scale gaps so the last event lands at target_end, capping each gap at max_gap (order preserved)."""
    gaps = [max(0.0, b - a) for a, b in zip(ts, ts[1:])]
    if not gaps:
        return [0.0] * len(ts)

    def total(s: float) -> float:
        return sum(min(g * s, max_gap) for g in gaps)

    if total(1e9) <= target_end:
        s = 1e9   # everything capped; best we can do
    else:
        lo, hi = 0.0, 1e9
        for _ in range(100):
            mid = (lo + hi) / 2
            if total(mid) < target_end:
                lo = mid
            else:
                hi = mid
        s = (lo + hi) / 2
    out = [0.0]
    for g in gaps:
        out.append(out[-1] + min(g * s, max_gap))
    return out


def schedule(events: list[dict[str, Any]], n_variants: int = 2) -> list[tuple[float, dict[str, Any], bool]]:
    """Phase-based re-timing. Returns [(story_t, event, is_marker)] in order, markers (story.phase) included.

    Recorded story.phase/approval.done events are dropped and regenerated. Each phase's events are spread across
    its WINDOWS slot (70% by recorded time, 30% evenly by index), no gap exceeds PRESENTER_MAX_GAP_S."""
    tr = PhaseTracker(n_variants)
    slots: list[dict] = []
    wmax = 0
    for ev in events:
        if ev.get("type") in ("story.phase", "approval.done", "run.error"):
            continue
        before, after = tr.process(ev)
        typ = ev.get("type")
        if typ == "run.done":
            win = "done"
        else:
            if typ in ("plan.written", "plan.variant"):
                name = "plans"
            else:
                name = PHASE_ORDER[max(tr.cur, 0)]
                name = "risk" if name == "risk_top" else name
                if name == "risk" and typ in ("risk.item", "risk.done"):
                    name = "risk_items"   # the ranked list gets its own dwell time after the agent's thinking
            idx = list(WINDOWS).index(name)
            wmax = max(wmax, idx)
            win = list(WINDOWS)[wmax]
        slots.append({"ev": ev, "t": float(ev.get("t", 0)), "win": win, "before": before, "after": after})
    out_t: list[float] = [0.0] * len(slots)
    for w, (a, b) in WINDOWS.items():
        idx = [i for i, sl in enumerate(slots) if sl["win"] == w]
        if not idx:
            continue
        t0, t1 = slots[idx[0]]["t"], slots[idx[-1]]["t"]
        for k, i in enumerate(idx):
            tf = (slots[i]["t"] - t0) / (t1 - t0) if t1 > t0 else None
            xf = k / (len(idx) - 1) if len(idx) > 1 else 0.0
            f = xf if tf is None else 0.7 * tf + 0.3 * xf
            out_t[i] = a + f * (b - a)
    # gap cap (cumulative), run.done two seconds after the last story event
    prev_t, last_story = 0.0, 0.0
    for i, sl in enumerate(slots):
        if sl["win"] == "done":
            continue
        out_t[i] = prev_t + min(max(out_t[i] - prev_t, 0.0), PRESENTER_MAX_GAP_S) if i else 0.0
        prev_t = last_story = out_t[i]
    seq: list[tuple[float, dict, bool]] = []
    for i, sl in enumerate(slots):
        t = last_story + 2.0 if sl["win"] == "done" else out_t[i]
        seq += [(t, m, True) for m in sl["before"]]
        seq.append((t, sl["ev"], False))
        seq += [(t, m, True) for m in sl["after"]]
    return seq


class ReplayControl:
    """Pause / resume / step for the replay pacing thread. Story time `t` freezes while paused."""

    def __init__(self, run: Run) -> None:
        self.run = run
        self.cond = threading.Condition()
        self.paused = False
        self.stepping = False
        self.finished = False

    def pause(self) -> None:
        with self.cond:
            if not self.paused and not self.finished:
                self.run.frozen = self.run.now()
                self.paused = True
            self.cond.notify_all()

    def resume(self) -> None:
        with self.cond:
            if self.paused:
                t = self.run.frozen if self.run.frozen is not None else self.run.now()
                self.run.frozen = None
                self.run.set_story_time(t)
                self.paused = self.stepping = False
            self.cond.notify_all()

    def step(self) -> None:
        """Release events up to and including the next story.phase marker, then stay paused."""
        with self.cond:
            if not self.finished:
                if not self.paused:
                    self.run.frozen = self.run.now()
                    self.paused = True
                self.stepping = True
            self.cond.notify_all()

    def wait_for(self, T: float, is_marker: bool) -> bool:
        """Block until story time T (or a step releases it). Returns True if released by a step."""
        with self.cond:
            while True:
                if self.paused:
                    if self.stepping:
                        self.run.set_story_time(T)   # frozen = T; offset keeps the clock continuous on resume
                        return True
                    self.cond.wait()
                    continue
                d = T - self.run.now()
                if d <= 0:
                    return False
                self.cond.wait(timeout=d)

    def released(self, was_step: bool, is_marker: bool) -> None:
        if was_step and is_marker:
            with self.cond:
                self.stepping = False


def start_replay() -> Run:
    from . import writeback
    run = new_run("replay")
    run.ctl = ReplayControl(run)
    writeback.discard_previous(run.run_id)
    threading.Thread(target=_play, args=(run,), name=f"replay-{run.run_id}", daemon=True).start()
    return run


def _play(run: Run) -> None:
    from . import config as cfg, writeback
    try:
        rec = json.loads(DEMO.read_text())
        events: list[dict[str, Any]] = [e for e in rec["events"] if e["type"] not in ("run.error", "approval.done", "story.phase")]
        seq = schedule(events, len(cfg.VARIANTS))
        # announce the run immediately (story t = 0), before the slower real writes
        while seq and seq[0][0] == 0.0 and (seq[0][1]["type"] == "run.started" or seq[0][2]):
            _, e0, _m = seq.pop(0)
            e0 = {k: v for k, v in e0.items() if k not in ("seq", "t")}
            if e0["type"] == "run.started":
                e0.update({"run_id": run.run_id, "mode": "replay"})
            run.emit(e0, t=0.0)
        written: dict[str, dict] = {}
        risk = next((e for e in events if e["type"] == "risk.done"), {"items": []})
        for v in cfg.VARIANTS:
            vid = v["id"]
            pick = lambda t: next((e for e in events if e["type"] == t and e.get("variant") == vid), {})
            findings = [e for e in events if e["type"] == "drone.finding" and e.get("variant") == vid]
            try:
                written[vid] = writeback.write_variant(run.run_id, vid, pick("mission.plan"), findings,
                                                       pick("restore.plan"), pick("dispatch.plan"), risk)
            except Exception:
                traceback.print_exc()
        run.start = time.monotonic()
        ctl = run.ctl
        for T, ev, is_marker in seq:
            e = {k: v for k, v in ev.items() if k not in ("seq", "t")}
            typ = e["type"]
            if typ == "plan.written":
                w = written.get(e.get("variant_id"))
                if not w:
                    continue
                e.update({"change_id": w["change_id"], "nodes_written": w["nodes_written"]})
            elif typ == "plan.variant":
                vid = e["variant"]["id"]
                w = written.get(vid)
                if w:
                    e["variant"] = {**e["variant"], "change_id": w["change_id"]}
                run.pending[vid] = e["variant"]
            elif typ == "run.done":
                e.update({"run_id": run.run_id, "duration_s": round(T, 1)})
            stepped = ctl.wait_for(T, is_marker)
            run.emit(e)
            ctl.released(stepped, is_marker)
        if not run.done:
            run.emit({"type": "run.done", "run_id": run.run_id, "duration_s": round(run.now(), 1)})
    except Exception as e:
        traceback.print_exc()
        run.error = repr(e)
        run.emit({"type": "run.error", "text": repr(e)})
    finally:
        if run.ctl:
            with run.ctl.cond:
                run.ctl.finished = True
                run.ctl.stepping = False
                if run.ctl.paused:   # never leave a finished replay frozen
                    run.ctl.paused = False
                    run.frozen = None
                run.ctl.cond.notify_all()
