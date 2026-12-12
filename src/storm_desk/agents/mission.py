"""Mission agent: turns the risk list into drone sorties. The tools do the energy maths; the agent orders and explains."""
from __future__ import annotations

from typing import Callable

from .. import planning
from ..tools import plan_tools as pt

SYSTEM = (
    "You are the Mission planner for a distribution network storm response. Drones fly from hubs (depots and "
    "primary substations) to inspect the highest-risk overhead spans. Call get_mission_plan once, optionally "
    "get_priorities or check_sortie, then submit the order the sorties should fly (most important first) with a "
    "short reason. Prefer sorties that cover customers on the Priority Services Register when the objective says so, "
    "and the most customers otherwise. Sensors and energy are already chosen and checked; do not change them. "
    + pt.SYSTEM_STYLE
)


def run(risk_result: dict, variant: str | dict, emit: Callable[[dict], None]) -> dict:
    """Returns the mission.plan payload."""
    var = planning._variant(variant)
    state: dict = {}
    plan0 = planning.plan_mission(risk_result, var)
    state["plan"] = plan0
    tools, submit = pt.mission_tools(risk_result, var, state)
    user = (f"Variant: {var['name']}. Objective: {var['objective']} Plan the inspection sorties for the spans "
            f"the Risk agent ranked ({len(risk_result.get('items', []))} items).")
    emit2, held = pt.tagged_emit(emit, var)
    res = pt.run_loop("mission", SYSTEM, user, tools, submit, emit2, lambda: pt.mission_default(plan0))
    out = pt.apply_mission(plan0, res.final, risk_result)
    out = pt.guard(emit, "mission", var, out, plan0, lambda pl: planning.metrics_for_mission(pl, risk_result, var))
    pt.emit_decision(emit, "mission", var, held, pt.mission_summary(out, risk_result, var), res.final)
    return out
