"""Risk agent (Sonnet): decides what matters most. Deterministic scoring does the maths; the model orders and explains."""
from __future__ import annotations

from typing import Callable

from .. import config, scoring
from ..tools import risk_tools as rt
from .base import Tool, run_agent

SYSTEM = (
    "You are a storm risk analyst at a distribution network operator (DNO). A storm is about to cross the licence "
    "area. Your job is to decide which assets are most at risk of failing and would hurt customers most, and to say "
    "why, citing evidence.\n\n"
    "Tools: rank_candidates gives a deterministic ranking by expected loss (probability of failure x consequence in "
    "GBP from Guaranteed Standards payments and IIS penalties). Candidates are of three kinds: span (an overhead "
    "span on an 11 kV feeder), circuit_n1 (a primary substation whose 33 kV supply loses N-1 security), and "
    "primary_asset (a primary substation transformer). inspect_span, check_primary_n1, check_primary_assets, "
    "trace_path and run_cypher give the evidence behind them.\n\n"
    "Method: (1) call rank_candidates once (top 30). (2) Verify before you submit: in ONE step, call evidence tools in "
    "parallel on the candidates that look most important or most doubtful: check_primary_n1 for the primaries behind "
    "circuit_n1 items, check_primary_assets for primary_asset items, and inspect_span for 4 to 6 top spans (look for "
    "active sensor alarms, end-of-life assets, skipped inspections, overdue vegetation with past tree faults, spans that "
    "failed in earlier storms, partner circuits that are weak, many customers or PSR customers). Do not submit "
    "without having used these evidence tools. (3) Submit. Aim to finish within 4 steps. "
    "You may reorder the deterministic ranking when the evidence justifies it, but only use ids that "
    "rank_candidates returned. Keep a sensible mix of kinds. Never invent numbers: the final items carry the "
    "scores and GBP from the tools, you only choose the order and write the reasons.\n\n"
    "Keep the deterministic top 5 in place unless you have a cited reason from the evidence to demote one (say so in its `why`). Output: call submit_risk with at least 15 and at most 20 items, most important first. Each item has its id and a one-sentence "
    "`why` in plain British English that cites codes and values from the evidence (health index, alarm value "
    "against threshold, dates, customer counts). Add a narrative of two or three sentences for the control room. Items with act_now true are known defects that need action regardless of the storm: call them out separately in the narrative, with their `action`. "
    "PSR customer counts in the graph are a sample; say 'in the sample'. Always finish by calling submit_risk."
)

SUBMIT = Tool(
    "submit_risk", "Submit the ordered risk list and a short narrative.",
    {"type": "object", "properties": {
        "items": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "string"}, "why": {"type": "string"}}}},
        "narrative": {"type": "string"}}},
    lambda **k: k)


def _deterministic(cands: list[dict], n: int = 20) -> dict:
    items = [{"id": c["id"], "why": " ".join(c["reasons"][1:3])[:240]} for c in cands[:n]]
    top = cands[0] if cands else None
    narr = (f"{len(cands)} candidates scored. Highest expected loss: {top['title']} (about "
            f"{top['gbp']['total']:,} GBP expected)." if top else "No candidates in the storm path.")
    return {"items": items, "narrative": narr}


def assemble(final: dict, cands: list[dict], n_max: int = 20, n_min: int = 15) -> dict:
    by_id = {c["id"]: c for c in cands}
    by_id.update({k: v for k, v in ((i["id"], i) for i in scoring._items.values())})
    out, seen = [], set()
    for it in final.get("items", []):
        c = by_id.get(it.get("id"))
        if c is None or c["id"] in seen:
            continue
        seen.add(c["id"])
        out.append({**c, "why": it.get("why") or c["reasons"][0]})
    for c in cands:  # top up from the deterministic ranking if the model returned too few
        if len(out) >= n_min:
            break
        if c["id"] not in seen:
            seen.add(c["id"])
            out.append({**c, "why": c["reasons"][1] if len(c["reasons"]) > 1 else c["reasons"][0]})
    out = out[:n_max]
    for i, it in enumerate(out, 1):
        it["rank"] = i
    return {"items": out, "narrative": final.get("narrative", "")}


def run(watch_result: dict, emit: Callable[[dict], None]) -> dict:
    cands = scoring.rank_candidates(watch_result, 40)
    n = watch_result.get("summary", {}).get("count") or len(watch_result.get("segments", []))
    res = run_agent(agent="risk", model=config.MODEL_RISK, effort=config.EFFORT_RISK, system=SYSTEM,
                    user=f"The storm path covers {n} overhead spans. Work out what is most at risk and submit.",
                    tools=rt.make_tools(watch_result), submit=SUBMIT, emit=emit,
                    fallback=lambda: _deterministic(cands), max_turns=config.AGENT_MAX_TURNS)
    out = assemble(res.final or _deterministic(cands), cands)
    out["used_fallback"] = res.used_fallback
    out["turns"], out["duration_s"] = res.turns, round(res.duration_s, 1)
    for it in out["items"]:
        emit({"type": "risk.item", "item": it})
    emit({"type": "risk.done", "items": out["items"], "narrative": out["narrative"]})
    return out
