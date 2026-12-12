"""Replay data/replay/demo_run.json into a new Run, re-timed to ~90 s, with real write-back at replay time."""
from __future__ import annotations

import json
import threading
import time
import traceback
from typing import Any

from . import config
from .events import Run, new_run

DEMO = config.REPLAY_DIR / "demo_run.json"
TARGET_END_S = 88.0
MAX_GAP_S = 6.0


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


def start_replay() -> Run:
    from . import writeback
    run = new_run("replay")
    writeback.discard_previous(run.run_id)
    threading.Thread(target=_play, args=(run,), name=f"replay-{run.run_id}", daemon=True).start()
    return run


def _play(run: Run) -> None:
    from . import config as cfg, orchestrator, writeback
    try:
        rec = json.loads(DEMO.read_text())
        events: list[dict[str, Any]] = [e for e in rec["events"] if e["type"] not in ("run.error", "approval.done")]
        times = retime([e["t"] for e in events])
        first = events[0] if events and events[0]["type"] == "run.started" else None
        if first:   # announce the run immediately, before the (slower) writes
            e0 = {k: v for k, v in first.items() if k not in ("seq", "t")}
            e0.update({"run_id": run.run_id, "mode": "replay"})
            run.emit(e0)
            events, times = events[1:], times[1:]
        # Real write-back for each variant, before the story starts, so changes exist for approval.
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
        for ev, t in zip(events, times):
            delay = t - (time.monotonic() - run.start)
            if delay > 0:
                time.sleep(delay)
            e = {k: v for k, v in ev.items() if k not in ("seq", "t")}
            typ = e["type"]
            if typ == "run.started":
                e.update({"run_id": run.run_id, "mode": "replay"})
            elif typ == "plan.written":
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
                e.update({"run_id": run.run_id, "duration_s": round(time.monotonic() - run.start, 1)})
            run.emit(e)
        if not run.done:
            run.emit({"type": "run.done", "run_id": run.run_id, "duration_s": round(time.monotonic() - run.start, 1)})
    except Exception as e:
        traceback.print_exc()
        run.error = repr(e)
        run.emit({"type": "run.error", "text": repr(e)})
