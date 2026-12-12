"""Runs the story: Watch -> Risk -> per variant (Mission -> findings -> Restore -> Dispatch -> write-back)."""
from __future__ import annotations

import importlib
import json
import threading
import time
import traceback
from typing import Any, Callable

from . import config
from .events import Run, new_run

# Pause between emitted drone findings so drones visibly find things on the map (seconds).
FINDING_GAP_S = 1.0
FINDING_TOTAL_MAX_S = 14.0


def _imp(name: str):
    try:
        return importlib.import_module(f"storm_desk.{name}")
    except Exception as e:  # not written yet, or broken
        return e


def _fallback(run: Run, agent: str, why: str) -> None:
    run.emit({"type": "agent.log", "agent": agent, "kind": "fallback",
              "text": f"{agent} module unavailable ({why}); continuing without it."})
    run.emit({"type": "agent.status", "agent": agent, "state": "error", "text": "module unavailable, skipped"})


def call_agent(run: Run, agent: str, fn_name: str, *args: Any, expect: str | None = None, **kw: Any) -> dict | None:
    """Call agents.<agent>.<fn_name>(*args, emit=...). Emits `expect` event from the result if the agent didn't."""
    mod = _imp(f"agents.{agent}")
    fn = None if isinstance(mod, Exception) else getattr(mod, fn_name, None)
    if fn is None:
        _fallback(run, agent, repr(mod) if isinstance(mod, Exception) else f"no {fn_name}()")
        return None
    seen: set[str] = set()
    try:
        return _call(run, agent, fn, expect, seen, args, kw)
    finally:
        from . import db
        st = db.stats()
        b = getattr(run, "db_base", {"queries": 0, "ms": 0.0})
        run.emit({"type": "db.stats", "queries": int(st["queries"] - b["queries"]), "ms_total": round(st["ms"] - b["ms"], 1)})


def _call(run: Run, agent: str, fn, expect, seen, args, kw):
    def emit(ev: dict) -> None:
        seen.add(ev.get("type", ""))
        run.emit(ev)

    try:
        out = fn(*args, emit=emit, **kw)
    except Exception as e:
        traceback.print_exc()
        run.emit({"type": "agent.log", "agent": agent, "kind": "fallback", "text": f"{agent} failed: {e!r}"})
        run.emit({"type": "agent.status", "agent": agent, "state": "error", "text": str(e)[:200]})
        return None
    if expect and expect not in seen and isinstance(out, dict):
        run.emit({"type": expect, **out})
    return out


def _metrics(variant: dict, restore: dict | None, dispatch: dict | None, risk: dict | None, mission: dict | None) -> dict:
    plans = (restore or {}).get("plans", []) or []
    wos = (dispatch or {}).get("work_orders", []) or []
    off = sum(int(p.get("customers") or 0) for p in plans)
    restored = sum(int(p.get("customers_restored") or 0) for p in plans)
    resid = sum(int(p.get("residual_customers") or 0) for p in plans)
    psr_res = sum(int(p.get("psr_residual") or 0) for p in plans)
    psr_total = sum(int(w.get("psr_customers") or 0) for w in wos)
    gbp = 0.0
    for it in ((risk or {}).get("items") or [])[:20]:
        gbp += float((it.get("gbp") or {}).get("total") or 0)
    frac_unrestored = (1 - restored / off) if off else 1.0
    m = {"customers_off": off, "customers_restored_1h": restored, "psr_protected": max(0, psr_total - psr_res),
         "cml_expected": round(restored * 60 + resid * 240, 0),   # TODO: replace with planning.cml when D provides it
         "gbp_expected": round(gbp * (0.3 + 0.7 * frac_unrestored), 0),
         "sorties": len((mission or {}).get("sorties", []) or []), "work_orders": len(wos),
         "generators": sum(1 for w in wos if w.get("generator"))}
    for src in (restore, dispatch):   # agents may provide their own metrics; those win
        m.update((src or {}).get("metrics") or {})
    return m


def run_variant(run: Run, variant: dict, risk: dict | None) -> None:
    vid = variant["id"]
    risk = risk or {"items": []}
    mission = call_agent(run, "mission", "run", risk, variant, expect="mission.plan")
    if mission is not None:
        mission.setdefault("variant", vid)
    findings: list[dict] = []
    pl = _imp("planning")
    if mission is not None:
        if isinstance(pl, Exception) or not hasattr(pl, "simulate_findings"):
            _fallback(run, "planning", "simulate_findings not available")
        else:
            try:
                findings = pl.simulate_findings(mission, risk) or []
            except Exception as e:
                run.emit({"type": "agent.log", "agent": "mission", "kind": "fallback", "text": f"simulate_findings failed: {e!r}"})
        # space findings by planning's t_offset, scaled so the whole sequence takes at most FINDING_TOTAL_MAX_S
        offs = [float(f.get("t_offset") or 0.0) for f in findings]
        span = (max(offs) - min(offs)) if offs else 0.0
        scale = min(1.0, FINDING_TOTAL_MAX_S / span) if span > 0 else 1.0
        prev = min(offs) if offs else 0.0
        for f in findings:
            t = float(f.get("t_offset") or 0.0)
            if t > prev:
                time.sleep((t - prev) * scale)
                prev = t
            run.emit({"type": "drone.finding", **{**f, "variant": vid}})   # includes lat/lon from planning
    restore = call_agent(run, "restore", "run", findings, variant, expect="restore.plan", risk=risk)
    if restore is not None:
        restore.setdefault("variant", vid)
    dispatch = call_agent(run, "dispatch", "run", findings, restore or {"plans": []}, variant, expect="dispatch.plan", risk=risk)
    if dispatch is not None:
        dispatch.setdefault("variant", vid)
    emit_plan(run, variant, mission, findings, restore, dispatch, risk)


def emit_plan(run: Run, variant: dict, mission, findings, restore, dispatch, risk) -> None:
    from . import writeback
    vid = variant["id"]
    change_id, nodes = None, 0
    try:
        res = writeback.write_variant(run.run_id, vid, mission or {}, findings, restore or {}, dispatch or {}, risk)
        change_id, nodes = res["change_id"], res["nodes_written"]
        run.emit({"type": "plan.written", "variant_id": vid, "change_id": change_id, "nodes_written": nodes,
                  "skipped": res.get("skipped", 0)})
    except Exception as e:
        traceback.print_exc()
        run.emit({"type": "agent.log", "agent": "dispatch", "kind": "fallback", "text": f"write-back failed for {vid}: {e!r}"})
    try:
        metrics = _imp("planning").variant_metrics(mission or {"sorties": []}, findings, restore or {"plans": []},
                                                    dispatch or {"work_orders": []}, risk)
    except Exception as e:
        run.emit({"type": "agent.log", "agent": "dispatch", "kind": "fallback",
                  "text": f"planning metrics failed ({e!r}); using estimates"})
        metrics = _metrics(variant, restore, dispatch, risk, mission)
    v = {"id": vid, "name": variant["name"], "objective": variant["objective"],
         "metrics": metrics, "change_id": change_id, "status": "proposed"}
    run.pending[vid] = v
    run.emit({"type": "plan.variant", "variant": v})


def start_run(mode: str = "live", storm_kw: dict | None = None) -> Run:
    from . import writeback
    run = new_run(mode)
    writeback.discard_previous(run.run_id)
    threading.Thread(target=_main, args=(run, storm_kw), name=f"run-{run.run_id}", daemon=True).start()
    return run


def _main(run: Run, storm_kw: dict | None = None) -> None:
    try:
        from . import storm
        st = storm.make_storm(**storm_kw) if storm_kw else storm.preset()
        run.emit({"type": "run.started", "run_id": run.run_id, "mode": run.mode,
                  "storm": {"name": st.get("name", config.STORM_NAME), "start_iso": config.STORM_START_ISO,
                            "end_iso": config.STORM_END_ISO, "story_seconds": config.STORY_SECONDS},
                  "variants": [{"id": v["id"], "name": v["name"]} for v in config.VARIANTS]})
        run.emit({"type": "storm.track", "track": st.get("track", [])})
        watch = call_agent(run, "watch", "run", st, expect="watch.result")
        risk = call_agent(run, "risk", "run", watch or {"segments": []}, expect="risk.done")
        threads = [threading.Thread(target=_safe_variant, args=(run, v, risk), daemon=True) for v in config.VARIANTS]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        run.emit({"type": "run.done", "run_id": run.run_id, "duration_s": round(time.monotonic() - run.start, 1)})
    except Exception as e:
        traceback.print_exc()
        run.error = repr(e)
        run.emit({"type": "run.error", "text": repr(e)})
    finally:
        record(run)


def _safe_variant(run: Run, variant: dict, risk: dict | None) -> None:
    try:
        run_variant(run, variant, risk)
    except Exception as e:
        traceback.print_exc()
        run.emit({"type": "agent.log", "agent": "dispatch", "kind": "fallback", "text": f"variant {variant['id']} failed: {e!r}"})


def is_complete(events: list[dict]) -> bool:
    types = [e.get("type") for e in events]
    return ("run.done" in types and "run.error" not in types and types.count("plan.variant") >= len(config.VARIANTS)
            and "risk.done" in types and "plan.written" in types)


def record(run: Run) -> None:
    if run.mode != "live":
        return
    p = config.REPLAY_DIR / f"run-{run.run_id}.json"
    p.write_text(json.dumps({"run_id": run.run_id, "mode": run.mode, "complete": is_complete(run.events),
                             "events": run.events}))


def save_demo() -> dict:
    """Copy the newest complete live recording to demo_run.json."""
    cands = sorted(config.REPLAY_DIR.glob("run-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for p in cands:
        try:
            d = json.loads(p.read_text())
        except Exception:
            continue
        if d.get("complete"):
            # Keep the story only: everything up to run.done. Later events (eval lines, approvals) belong to
            # that session, not to the recording; a replay must not show eval results nobody asked for.
            evs = d["events"]
            cut = next((i for i, e in enumerate(evs) if e.get("type") == "run.done"), len(evs) - 1)
            d["events"] = [e for e in evs[: cut + 1] if e.get("agent") != "eval"]
            (config.REPLAY_DIR / "demo_run.json").write_text(json.dumps(d))
            return {"saved": True, "from": p.name, "events": len(d["events"]),
                    "duration_s": d["events"][-1]["t"] if d["events"] else 0}
    return {"saved": False, "reason": "no complete live run recorded yet"}
