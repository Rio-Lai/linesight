"""Restore agent: back-feed plans through normally-open points, checked against headroom by the tools."""
from __future__ import annotations

from typing import Callable

from .. import planning
from ..tools import plan_tools as pt

SYSTEM = (
    "You are the Restore planner. For each damaged span a tool proposes switching steps: isolate the damage, then "
    "close a normally-open point to back-feed from a neighbouring feeder, if its primary has headroom. Call "
    "get_restore_plan once. If two feeders compete for the same headroom, you may call it again with a different "
    "`order` (damaged span sids) so the right one gets it first: the objective decides. Never claim a back-feed "
    "the tool marked as failing. Then submit the order and a reason. " + pt.SYSTEM_STYLE
)


def run(findings: list[dict], variant: str | dict, emit: Callable[[dict], None], risk=None) -> dict:
    """Returns the restore.plan payload."""
    var = planning._variant(variant)
    state: dict = {}
    tools, submit = pt.restore_tools(findings, var, state, risk)
    base = planning.plan_restore(findings, var, risk_result=risk)
    user = (f"Variant: {var['name']}. Objective: {var['objective']} There are {len(base['plans'])} damaged spans: "
            + ", ".join(p["damaged_sid"] for p in base["plans"]) + ".")
    fallback = lambda: {"order": [p["damaged_sid"] for p in base["plans"]],  # noqa: E731
                        "why": "Order follows the variant's weights; headroom is shared in that order.", "notes": []}
    emit2, held = pt.tagged_emit(emit, var)
    res = pt.run_loop("restore", SYSTEM, user, tools, submit, emit2, fallback)
    out = pt.apply_restore(findings, var, res.final, risk)
    if res.final and res.final.get("order"):
        def ev(rp):
            return planning.metrics_for_restore(findings, var, [p["damaged_sid"] for p in rp["plans"]], risk)
        out = pt.guard(emit, "restore", var, out, base, ev)
    pt.emit_decision(emit, "restore", var, held, pt.restore_summary(out), res.final)
    return out
