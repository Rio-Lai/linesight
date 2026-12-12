"""Risk agent tools: thin JSON wrappers over scoring.py plus a guarded read-only Cypher tool."""
from __future__ import annotations

import re

from .. import scoring
from ..agents.base import Tool
from ..db import ReadOnlyViolation, records

MAX_ROWS = 40


def _slim(it: dict) -> dict:
    return {"id": it["id"], "rank": it.get("rank"), "kind": it["kind"], "title": it["title"][:90],
            "score": it["score"], "p": it["p_fail"], "customers": it["customers"], "psr": it["psr_customers"],
            "gbp": it["gbp"]["total"], "gust": it.get("gust_ms"),
            "flags": it.get("flags"), "act_now": it.get("act_now"), "primary": (it.get("signals") or {}).get("primary"), "why": [r[:110] for r in it["reasons"][1:3]]}


def guarded_cypher(query: str) -> dict:
    q = query.strip().rstrip(";")
    m = re.search(r"\bLIMIT\s+(\d+)", q, re.I)
    if m:
        if int(m.group(1)) > MAX_ROWS:
            q = q[: m.start(1)] + str(MAX_ROWS) + q[m.end(1):]
    else:
        q += f" LIMIT {MAX_ROWS}"
    try:
        rows = records(q)
    except ReadOnlyViolation as e:
        return {"error": str(e)}
    return {"_cypher": q, "rows": rows, "_note": f"Ran a read-only query: {len(rows)} rows"}


def make_tools(watch_result: dict) -> list[Tool]:
    obj = {"type": "object"}

    def rank_candidates(top: int = 30, kind: str | None = None) -> dict:
        items = scoring.rank_candidates(watch_result, 60)
        if kind:
            items = [i for i in items if i["kind"] == kind]
        items = items[: max(1, min(int(top), 40))]
        return {"count": len(items), "items": [_slim(i) for i in items],
                "score_note": "score = expected GBP (p_fail x consequence: GS2 + IIS) plus a small PSR weight",
                "_note": f"Ranked {len(items)} candidates by expected loss"}

    def inspect_span(sid: str) -> dict:
        ev = scoring.span_evidence(sid)
        it = scoring.get_item(sid)
        if it:
            ev["scored"] = {"p_fail": it["p_fail"], "customers": it["customers"], "psr": it["psr_customers"],
                            "gbp": it["gbp"], "signals": it["signals"]}
            ev.pop("path", None); ev.pop("path_edges", None)
        ev["_note"] = f"Looked at {sid}: history, vegetation, faults, customers"
        return ev

    def check_primary_n1(primary_sid: str) -> dict:
        r = scoring.primary_n1(primary_sid, watch_result)
        r["_note"] = f"Checked both 33 kV circuits of {primary_sid}"
        return r

    def check_primary_assets(primary_sid: str) -> dict:
        r = scoring.primary_assets(primary_sid)
        r["_note"] = f"Checked transformers, alarms and inspections at {primary_sid}"
        return r

    def trace_path(sid: str) -> dict:
        r = scoring.trace(sid)
        r["path"] = [f"{n['sid']} ({n['label']}: {n['name']})" for n in r["path"]]
        r["_note"] = f"Traced {sid} up to the grid supply point"
        return r

    return [
        Tool("rank_candidates",
             "Deterministic ranking of everything at risk in the storm path: spans, primary substations whose 33 kV "
             "supply (N-1) is compromised (circuit_n1) and primary substation assets (primary_asset). Returns id, "
             "kind, score, p_fail, customers, PSR (sample), GBP and the first reasons. Call this first.",
             {"type": "object", "properties": {"top": {"type": "integer"},
                                               "kind": {"type": "string", "enum": ["span", "circuit_n1", "primary_asset"]}}},
             rank_candidates),
        Tool("inspect_span", "Full evidence for one segment sid: health history, vegetation surveys, past faults "
             "with dates and weather events, alarms, downstream customers and PSR.",
             {"type": "object", "properties": {"sid": {"type": "string"}}, "required": ["sid"]}, inspect_span),
        Tool("check_primary_n1", "For a primary substation sid, show each 33 kV circuit: spans in the storm path, "
             "section health, alarms (value vs threshold) and whether N-1 is compromised.",
             {"type": "object", "properties": {"primary_sid": {"type": "string"}}, "required": ["primary_sid"]},
             check_primary_n1),
        Tool("check_primary_assets", "For a primary substation sid: transformers (health index, trend, alarms), "
             "skipped inspections and the site's recent inspection history.",
             {"type": "object", "properties": {"primary_sid": {"type": "string"}}, "required": ["primary_sid"]},
             check_primary_assets),
        Tool("trace_path", "Graph path from a span, feeder, circuit, primary or transformer sid up to the grid "
             "supply point, with customers.", {"type": "object", "properties": {"sid": {"type": "string"}},
                                               "required": ["sid"]}, trace_path),
        Tool("run_cypher", "Read-only Cypher against the network graph (TuringDB dialect; always bound variable "
             "paths; a LIMIT of at most 40 is enforced). Supply edges point upstream (FED_FROM). Use only when the "
             "other tools cannot answer.", {"type": "object", "properties": {"query": {"type": "string"}},
                                           "required": ["query"]}, lambda query: guarded_cypher(query)),
    ]
