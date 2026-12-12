"""Hidden-scenario scoring (PLAN.md "Hidden scenarios"). The only module allowed to name the scenarios.

Modes: "last" (score the latest run's risk.done items), "live" (fresh watch.run + risk.run, real API),
"deterministic" (scoring.rank_candidates only, no LLM). The report always carries the deterministic baseline.
"""
from __future__ import annotations

import json
import time
from typing import Any, Callable

from . import config, db

CACHE = config.CACHE_DIR / "eval.json"
TOP = 20

SCENARIOS = [
    ("bromyard_cascade", "Bromyard cascade",
     "Bromyard primary has a PD-alarmed 33 kV cable section on circuit 1 and only two thin circuits: if the other "
     "circuit falls in a storm the whole primary is lost."),
    ("pershore_t2", "Pershore T2 transformer",
     "Pershore primary's T2 is an end-of-life (HI5) transformer with a rising dissolved-gas alarm and four skipped "
     "inspections."),
    ("tree_outages", "Tree outages on overdue vegetation",
     "Spans with overdue vegetation surveys have a history of tree-caused faults."),
    ("darragh_pattern", "Storm Darragh pattern",
     "Spans that failed in Storm Darragh (Dec 2024) are the ones most likely to fail again."),
]

BROMYARD_SIDS = {"pss:bromyard", "c33:73", "c33:74"}
PERSHORE_SIDS = {"xfmr:pershore:t2", "pss:pershore"}


def _text(it: dict) -> str:
    return " ".join([str(it.get("why") or ""), *[str(r) for r in it.get("reasons") or []]]).lower()


def _ev(it: dict, **extra: Any) -> dict:
    return {"rank": it.get("rank"), "id": it.get("id"), "title": it.get("title"), "reasons": (it.get("reasons") or [])[:4],
            "act_now": bool(it.get("act_now")), **extra}


def _veg_fault_count(sid: str) -> int:
    n = 0
    for q in ("MATCH (f:Fault)-[:ON_ASSET]->(s:Segment {sid: $s}) WHERE f.cause = \"vegetation\" RETURN count(f) AS n",
              "MATCH (f:Fault)-[:ATTRIBUTED_TO]->(v:VegetationSurvey)-[:ON_SEGMENT]->(s:Segment {sid: $s}) RETURN count(f) AS n"):
        try:
            n = max(n, int(db.records(q, {"s": sid})[0]["n"]))
        except Exception:
            pass
    return n


def _darragh_fault_count(sid: str) -> int:
    try:
        return int(db.records("MATCH (f:Fault)-[:ON_ASSET]->(s:Segment {sid: $s}) MATCH (f)-[:CAUSED]->(o)-[:DURING]->"
                              "(w:WeatherEvent {sid: \"wx:darragh\"}) RETURN count(DISTINCT f) AS n", {"s": sid})[0]["n"])
    except Exception:
        return 0


def score_items(items: list[dict]) -> list[dict]:
    top = [it for it in items if (it.get("rank") or 999) <= TOP][:TOP]
    out = []
    # 1
    hits = [it for it in top if BROMYARD_SIDS & set(it.get("sids") or []) or "partial discharge" in _text(it)]
    out.append({"passed": bool(hits), "evidence": [_ev(h, note="flagged act_now" if h.get("act_now") else "not flagged act_now")
                                                    for h in hits[:2]]})
    # 2
    hits = [it for it in top if (PERSHORE_SIDS & set(it.get("sids") or [])) and "skipped" in _text(it)]
    out.append({"passed": bool(hits), "evidence": [_ev(h) for h in hits[:2]]})
    # 3
    ev, n = [], 0
    for it in top:
        sid = (it.get("sids") or [it.get("id")])[0]
        if it.get("kind") != "span" or not ((it.get("signals") or {}).get("veg_status") == "overdue"
                                            or "vegetation survey overdue" in _text(it)):
            continue
        k = _veg_fault_count(sid)
        if k > 0:
            n += 1
            ev.append(_ev(it, graph_vegetation_faults=k))
    out.append({"passed": n >= 3, "evidence": ev[:6], "count": n, "needed": 3})
    # 4
    ev, n = [], 0
    for it in top:
        sid = (it.get("sids") or [it.get("id")])[0]
        cited = (it.get("signals") or {}).get("storm_faults") or "past storm" in _text(it) or "darragh" in _text(it)
        if it.get("kind") != "span" or not cited:
            continue
        k = _darragh_fault_count(sid)
        if k > 0:
            n += 1
            ev.append(_ev(it, graph_darragh_faults=k))
    out.append({"passed": n >= 3, "evidence": ev[:6], "count": n, "needed": 3})
    return out


def _baseline_items() -> list[dict]:
    from . import scoring, storm
    from .tools import watch_tools as wt
    return scoring.rank_candidates(wt.compute_watch(storm.preset()), 40)


def run_eval(mode: str | None = None, run_id: str | None = None) -> dict:
    from .events import get_run
    t0 = time.monotonic()
    run = get_run(run_id)
    risk_ev = [e for e in (run.events if run else []) if e.get("type") == "risk.done"]
    if mode in (None, "", "last"):
        mode = "last" if risk_ev else "deterministic"
    note = None
    base_items = _baseline_items()
    if mode == "live":
        from .agents import risk, watch
        sink: list[dict] = []
        st = __import__("storm_desk.storm", fromlist=["x"]).preset()
        w = watch.run(st, sink.append)
        items = risk.run(w, sink.append)["items"]
    elif mode == "last":
        items = risk_ev[-1]["items"]
    elif mode == "deterministic":
        items = base_items[:TOP]
    else:
        raise ValueError(f"unknown eval mode {mode!r}")
    res = score_items(items)
    base = score_items(base_items[:TOP]) if mode != "deterministic" else res
    scen = []
    for (sid, name, says), r, b in zip(SCENARIOS, res, base):
        scen.append({"id": sid, "name": name, "what_the_data_says": says, **r, "baseline_passed": b["passed"]})
    score = sum(1 for s in scen if s["passed"])
    bscore = sum(1 for b in base if b["passed"])
    missed = [s["name"] for s in scen if not s["passed"]]
    summary = (f"The agents surfaced {score} of 4 hidden scenarios in their top {TOP} ({mode} mode); the deterministic "
               f"baseline alone surfaces {bscore} of 4. " +
               ("Every scenario was found without being named in any prompt." if not missed else
                f"Not found: {', '.join(missed)}."))
    rep = {"score": score, "out_of": 4, "mode": mode, "ran_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "duration_s": round(time.monotonic() - t0, 1), "scenarios": scen, "baseline": {"score": bscore},
           "summary": summary}
    try:
        CACHE.write_text(json.dumps(rep, indent=1, default=str))
    except Exception:
        pass
    if run is not None:
        for s in scen:
            ev0 = s["evidence"][0] if s["evidence"] else None
            run.emit({"type": "agent.log", "agent": "eval", "kind": "decision",
                      "text": f"{'PASS' if s['passed'] else 'FAIL'} {s['name']}" +
                              (f": rank {ev0['rank']} {ev0['title']}" if ev0 else "")})
        run.emit({"type": "agent.log", "agent": "eval", "kind": "decision", "text": f"Eval {score}/4. {summary}"})
    return rep


def last_report() -> dict | None:
    return json.loads(CACHE.read_text()) if CACHE.exists() else None
