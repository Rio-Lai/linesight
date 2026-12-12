"""Watch agent (Haiku): reads the storm and reports which overhead spans are in its path."""
from __future__ import annotations

from typing import Callable

from .. import config, storm as storm_mod
from ..tools import watch_tools as wt
from .base import Tool, run_agent

SYSTEM = (
    "You are the Watch agent at a distribution network operator's storm desk. A storm is crossing the licence area. "
    "Use your tools to read the storm and to see which overhead spans lie in its path (by voltage, by area and by "
    "time). Make two or three tool calls in one step, then finish by calling submit_watch with a one-sentence "
    "headline and up to four short highlights (plain British English, with numbers from the tools). Do not invent "
    "numbers. Always finish by calling submit_watch."
)

SUBMIT = Tool(
    "submit_watch", "Submit the Watch briefing.",
    {"type": "object", "properties": {
        "headline": {"type": "string"},
        "highlights": {"type": "array", "items": {"type": "string"}}}},
    lambda **k: k)


def run(storm: dict | None, emit: Callable[[dict], None]) -> dict:
    storm = storm or storm_mod.preset()
    base = wt.compute_watch(storm)
    n, tot = base["summary"]["count"], base["summary"]["overhead_spans_total"]
    det = {"headline": f"{n} of {tot} overhead spans are in the path of {storm['name']}.",
           "highlights": [f"{v}: {c} spans" for v, c in sorted(base["summary"]["by_voltage"].items())]}
    res = run_agent(agent="watch", model=config.MODEL_FAST, effort=config.EFFORT_FAST, system=SYSTEM,
                    user=f"Brief the desk on {storm['name']}. Threshold for damage is {storm['damage_threshold_ms']:.0f} m/s.",
                    tools=wt.make_tools(storm), submit=SUBMIT, emit=emit, fallback=lambda: det, max_turns=4)
    final = res.final or det
    out = {**base, "headline": final.get("headline", det["headline"]),
           "highlights": final.get("highlights", det["highlights"]), "used_fallback": res.used_fallback}
    emit({"type": "watch.result", **out})
    return out
