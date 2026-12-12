"""Dispatch agent: draft work orders, crews, parts and mobile generators. Tools do the matching; the agent explains."""
from __future__ import annotations

from typing import Callable

from .. import planning
from ..tools import plan_tools as pt

SYSTEM = (
    "You are the Dispatch planner. A tool drafts work orders: the nearest suitable crew by kind, ETA, spare parts "
    "with stock and lead time, and mobile generators for Priority Services Register customers who stay off. Call "
    "get_dispatch_plan once, then submit a short reason for each work order and flag any part that is out of stock "
    "or has a long lead time. All work orders are drafts for a human to approve. " + pt.SYSTEM_STYLE
)


def run(findings: list[dict], restore_plan: dict, variant: str | dict, emit: Callable[[dict], None],
        risk=None) -> dict:
    """Returns the dispatch.plan payload."""
    var = planning._variant(variant)
    state: dict = {}
    tools, submit = pt.dispatch_tools(findings, restore_plan, var, state, risk)
    base = planning.plan_dispatch(findings, restore_plan, var, risk_result=risk)
    user = f"Variant: {var['name']}. Objective: {var['objective']} {len(base['work_orders'])} work orders to draft."
    fallback = lambda: {"why": "Nearest suitable crew for each repair; generators go to PSR customers who stay off.",  # noqa: E731
                        "notes": []}
    emit2, held = pt.tagged_emit(emit, var)
    res = pt.run_loop("dispatch", SYSTEM, user, tools, submit, emit2, fallback)
    out = pt.apply_dispatch(findings, restore_plan, var, res.final, risk)
    pt.emit_decision(emit, "dispatch", var, held, pt.dispatch_summary(out), res.final)
    return out
