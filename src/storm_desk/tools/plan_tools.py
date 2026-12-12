"""Tool wrappers over planning.py for the Mission, Restore and Dispatch agents (JSON in, JSON out).

`agents.base` is imported lazily so the deterministic core works without it.
"""
from __future__ import annotations

from typing import Any, Callable

from .. import config, planning

SYSTEM_STYLE = ("Write short plain British English for a control-room audience. Never invent numbers: every figure "
                "comes from a tool. Aircraft figures are placeholders. Use at most 3 tool calls, then submit.")


def _tool(name: str, description: str, props: dict, fn: Callable[..., Any], required: list[str] | None = None):
    from ..agents.base import Tool
    return Tool(name=name, description=description,
                input_schema={"type": "object", "properties": props, "required": required or [],
                              "additionalProperties": False}, fn=fn)


def _compact_mission(plan: dict, info: dict) -> dict:
    hub_name = {h["id"]: h["name"] for h in plan["hubs"]}
    return {
        "variant": plan["variant"], "aircraft": plan["aircraft"],
        "sorties": [{"id": s["id"], "order": s["order"], "hub": s["hub_id"], "hub_name": hub_name.get(s["hub_id"]),
                     "spans": [w["sid"] for w in s["waypoints"]], "energy_wh": s["energy_wh"],
                     "share_of_usable": s["share_of_usable"], "time_min": s["time_min"],
                     "sensors": [f"{x['sid']}:{x['sensor']}" for x in s["sensors"]]} for s in plan["sorties"]],
        "ground_patrol": plan["ground_patrol"], "deferred": plan["deferred"],
    }


# ------------------------------------------------------------------------------------------------- mission

def mission_tools(risk_result: dict, variant: dict, state: dict):
    """state['plan'] holds the deterministic mission plan once built."""
    def build() -> dict:
        if "plan" not in state:
            state["plan"] = planning.plan_mission(risk_result, variant)
        return state["plan"]

    def get_mission_plan() -> dict:
        out = _compact_mission(build(), {})
        out["_cypher"] = ("MATCH (s:Segment) WHERE s.sid IN $targets OPTIONAL MATCH (v:VegetationSurvey)-[:ON_SEGMENT]->(s) "
                          "OPTIONAL MATCH (f:Fault {cause: 'vegetation'})-[:ON_ASSET]->(s) "
                          "RETURN s.sid, s.lat, s.lon, s.voltage, v.status, count(f) AS tree_faults")
        return out

    def get_priorities(limit: int = 12) -> list[dict]:
        t = planning._prioritise(risk_result, variant)[:limit]
        return [{k: x[k] for k in ("sid", "priority", "p_fail", "customers", "psr", "gbp")} for x in t]

    tools = [
        _tool("get_mission_plan", "Deterministic sortie plan for this variant: hubs, spans per sortie, energy, "
              "sensors and spans that need a ground patrol.", {}, get_mission_plan),
        _tool("get_priorities", "Target spans ranked by this variant's weights (PSR, customers, GBP).",
              {"limit": {"type": "integer"}}, get_priorities),
        _tool("check_sortie", "Energy check for a proposed sortie: hub id and span sids. Returns feasible, "
              "energy_wh and the budget (usable energy less the 15% reserve).",
              {"hub_id": {"type": "string"}, "sids": {"type": "array", "items": {"type": "string"}}},
              planning.check_sortie, ["hub_id", "sids"]),
    ]
    submit = _tool("submit_mission", "Submit the sortie order (highest priority first) and a reason for each.",
                   {"sortie_order": {"type": "array", "items": {"type": "string"}},
                    "why": {"type": "string", "description": "One or two short sentences."},
                    "sortie_notes": {"type": "array", "items": {
                        "type": "object", "properties": {"sortie_id": {"type": "string"}, "why": {"type": "string"}},
                        "required": ["sortie_id", "why"]}}},
                   lambda **kw: kw, ["sortie_order", "why"])
    return tools, submit


def apply_mission(plan: dict, final: dict | None, risk: dict | None = None) -> dict:
    """Re-order sorties as the agent asked (ids validated), attach notes. Never changes spans or energy."""
    plan = dict(plan)
    sorties = [dict(s) for s in plan["sorties"]]
    if final:
        ids = [i for i in final.get("sortie_order", []) if i in {s["id"] for s in sorties}]
        ids += [s["id"] for s in sorties if s["id"] not in ids]
        by = {s["id"]: s for s in sorties}
        sorties = [by[i] for i in ids]
        notes = {n["sortie_id"]: n["why"] for n in final.get("sortie_notes", []) if "sortie_id" in n}
        for s in sorties:
            if s["id"] in notes:
                s["why"] = notes[s["id"]]
        plan["why"] = final.get("why", "")
    # the sortie covering an act-now item always flies first, whatever the agent proposes
    act = {x for it in (risk or {}).get("items", []) if it.get("act_now") and it.get("kind") == "circuit_n1"
           for x in planning._seg_sids(it)} if risk else set()
    sorties.sort(key=lambda s: 0 if {w["sid"] for w in s["waypoints"]} & act else 1)
    for n, s in enumerate(sorties, 1):
        s["order"] = n
    plan["sorties"] = sorties
    return plan


def mission_default(plan: dict) -> dict:
    top = plan["sorties"][0] if plan["sorties"] else None
    return {"sortie_order": [s["id"] for s in plan["sorties"]],
            "why": "Sorties follow the variant's priority order; each stays inside the energy budget."
                   + (f" First flight: {top['id']} from {top['hub_id']}." if top else ""),
            "sortie_notes": []}


# ------------------------------------------------------------------------------------------------- restore

def _compact_restore(rp: dict) -> dict:
    return {"variant": rp["variant"], "assumptions": rp["assumptions"], "plans": [
        {"damaged_sid": p["damaged_sid"], "feeder": p["feeder_name"], "customers": p["customers"],
         "restored": p["customers_restored"], "residual": p["residual_customers"], "psr_residual": p["psr_residual"],
         "ok": p["ok"], "remote": p["remote"], "restore_minutes": p["restore_minutes"], "note": p["note"],
         "steps": [f"{s['seq']}. {s['action']}" + ("" if s["ok"] else " [FAILS]") for s in p["steps"]]}
        for p in rp["plans"]]}


def restore_tools(findings: list[dict], variant: dict, state: dict, risk: dict | None = None):
    def get_restore_plan(order: list[str] | None = None) -> dict:
        state["plan"] = planning.plan_restore(findings, variant, order=order, risk_result=risk)
        out = _compact_restore(state["plan"])
        feeder = next((p["feeder_sid"] for p in state["plan"]["plans"] if p["feeder_sid"].startswith("fdr:")),
                      "fdr:1")
        out["_cypher"] = (f"MATCH (f:HVFeeder {{sid: '{feeder}'}})<-[:CONNECTS]-(n:NormallyOpenPoint)-[:CONNECTS]->"
                          "(f2:HVFeeder)-[:FED_FROM]->(p2:PrimarySubstation) WHERE f2 <> f "
                          "RETURN n.code, n.remote_controlled, f2.name, p2.name, p2.headroom_mw")
        return out

    tools = [_tool("get_restore_plan", "Back-feed plan for each damaged span, with headroom checks. Optionally pass "
                   "`order`, a list of damaged span sids, to change who gets shared headroom first.",
                   {"order": {"type": "array", "items": {"type": "string"}}}, get_restore_plan)]
    submit = _tool("submit_restore", "Submit the final order of damaged spans and a reason for each.",
                   {"order": {"type": "array", "items": {"type": "string"}},
                    "why": {"type": "string", "description": "One or two short sentences."},
                    "notes": {"type": "array", "items": {
                        "type": "object", "properties": {"damaged_sid": {"type": "string"}, "why": {"type": "string"}},
                        "required": ["damaged_sid", "why"]}}},
                   lambda **kw: kw, ["order", "why"])
    return tools, submit


def apply_restore(findings: list[dict], variant: dict, final: dict | None, risk: dict | None = None) -> dict:
    rp = planning.plan_restore(findings, variant, order=(final or {}).get("order"), risk_result=risk)
    if final:
        notes = {n["damaged_sid"]: n["why"] for n in final.get("notes", []) if "damaged_sid" in n}
        for p in rp["plans"]:
            if p["damaged_sid"] in notes:
                p["why"] = notes[p["damaged_sid"]]
        rp["why"] = final.get("why", "")
    return rp


# ------------------------------------------------------------------------------------------------ dispatch

def _compact_dispatch(dp: dict) -> dict:
    return {"variant": dp["variant"], "assumptions": dp["assumptions"], "work_orders": [
        {"code": w["code"], "kind": w["kind"], "priority": w["priority"], "sid": w["sid"],
         "crew": (w["crew"] or {}).get("name"), "depot": (w["depot"] or {}).get("name"), "eta_min": w["eta_min"],
         "customers_off": w["customers_off"], "psr": w["psr_customers"],
         "parts": [f"{p['name']} x{p['qty']} stock {p['stock']}, {p['lead_time_weeks']}w"
                   + (f" ({p['flag']})" if p.get("flag") else "") for p in w["parts"]],
         "generators": [f"{g['name']} {g['kva']:.0f} kVA, {g['eta_min']} min" for g in w.get("generators", [])]}
        for w in dp["work_orders"]]}


def dispatch_tools(findings: list[dict], restore_plan: dict, variant: dict, state: dict,
                   risk: dict | None = None):
    def get_dispatch_plan() -> dict:
        state["plan"] = planning.plan_dispatch(findings, restore_plan, variant, risk_result=risk)
        out = _compact_dispatch(state["plan"])
        out["_cypher"] = ("MATCH (c:Crew)-[:BASED_AT]->(d:Depot) RETURN c.name, c.kind, d.name, d.lat, d.lon; "
                          "MATCH (p:SparePart) WHERE p.sid IN $parts RETURN p.name, p.stock, p.lead_time_weeks; "
                          "MATCH (g:MobileGenerator)-[:BASED_AT]->(d:Depot) RETURN g.name, g.rating_kva, d.name")
        return out

    tools = [_tool("get_dispatch_plan", "Draft work orders: crew, depot, ETA, parts with stock and lead time, and "
                   "mobile generators for residual PSR customers.", {}, get_dispatch_plan)]
    submit = _tool("submit_dispatch", "Submit a reason for each work order and the parts or stock risks to flag.",
                   {"why": {"type": "string", "description": "One or two short sentences."},
                    "notes": {"type": "array", "items": {
                        "type": "object", "properties": {"code": {"type": "string"}, "why": {"type": "string"}},
                        "required": ["code", "why"]}}},
                   lambda **kw: kw, ["why"])
    return tools, submit


def apply_dispatch(findings: list[dict], restore_plan: dict, variant: dict, final: dict | None,
                   risk: dict | None = None) -> dict:
    dp = planning.plan_dispatch(findings, restore_plan, variant, risk_result=risk)
    if final:
        notes = {n["code"]: n["why"] for n in final.get("notes", []) if "code" in n}
        for w in dp["work_orders"]:
            if w["code"] in notes:
                w["why_agent"] = notes[w["code"]]
        dp["why"] = final.get("why", "")
    return dp


def run_loop(agent: str, system: str, user: str, tools: list, submit, emit, fallback: Callable[[], dict]):
    """Common call into base.run_agent with the fast model and low effort, max 4 turns."""
    from ..agents.base import run_agent
    return run_agent(agent=agent, model=config.MODEL_FAST, effort=config.EFFORT_FAST, system=system, user=user,
                     tools=tools, submit=submit, emit=emit, fallback=fallback, max_turns=4)


# ------------------------------------------------------------------------------- feed lines (per variant, no globals)

SHORT = {"psr_first": "Vulnerable first", "min_cml": "Fewest minutes lost"}


def short_name(variant: dict) -> str:
    return SHORT.get(variant["id"], variant["name"])


def tagged_emit(emit: Callable[[dict], None], variant: dict):
    """Wrap `emit`: prefix every agent.log with the variant's short name and hold back the base loop's own
    `decision` line (the caller emits a one-line summary after applying the answer). Returns (emit2, held)."""
    tag = f"[{short_name(variant)}] "
    held: dict = {}

    def emit2(ev: dict) -> None:
        if ev.get("type") == "agent.log":
            if ev.get("kind") == "decision":
                held.update(ev)
                return
            ev = {**ev, "text": tag + str(ev.get("text", ""))}
        emit(ev)
    return emit2, held


def emit_decision(emit: Callable[[dict], None], agent: str, variant: dict, held: dict, summary: str,
                  final: dict | None) -> None:
    why = held.get("why") or (final or {}).get("why")
    ev = {"type": "agent.log", "agent": agent, "kind": "decision", "text": f"[{short_name(variant)}] {summary}"}
    if why:
        ev["why"] = why
    emit(ev)


def mission_summary(plan: dict, risk: dict, variant: dict) -> str:
    from .. import planning
    ss = plan["sorties"]
    if not ss:
        return "No sorties planned."
    tg = {t["sid"]: t for t in planning._prioritise(risk, variant)}
    first = ss[0]
    sids = [w["sid"] for w in first["waypoints"]]
    info = planning.span_info(sids)
    seen: dict[str, tuple[int, int]] = {}   # count each feeder / primary once, however many spans it has
    for x in sids:
        t = tg.get(x, {})
        key = t.get("item_id") if str(t.get("item_id", "")).startswith("n1:") else info.get(x, {}).get("parent", x)
        c = int(t.get("customers") or 0)
        seen[key] = max(seen.get(key, (0, 0)), (c, min(int(t.get("psr") or 0) * config.SAMPLE_SCALE, c)))
    cust = sum(c for c, _ in seen.values())
    psr = sum(q for _, q in seen.values())
    gp = len(plan.get("ground_patrol", []))
    return (f"{len(ss)} sorties from {len({s['hub_id'] for s in ss})} hubs; first sortie covers {len(sids)} spans "
            f"with about {cust:,} customers and {psr:,} PSR customers (estimate)"
            + (f"; {gp} section(s) left to ground patrol" if gp else ""))


def restore_summary(rp: dict) -> str:
    plans = rp["plans"]
    nops = sorted({s["nop"] for p in plans for s in p["steps"] if s["nop"] and s["ok"]})
    back = sum(p["customers_restored"] for p in plans)
    res = sum(p["residual_customers"] for p in plans)
    psr = sum(p["psr_residual"] for p in plans)
    return (f"{len(nops)} normally-open points to close, {back:,} customers back on supply; {res:,} left for repair, "
            f"{psr:,} of them PSR customers (estimate) for generators")


def dispatch_summary(dp: dict) -> str:
    wos = dp["work_orders"]
    crews = {w["crew"]["sid"] for w in wos if w.get("crew")}
    gens = sum(len(w.get("generators") or []) for w in wos)
    flagged = sum(1 for w in wos for p in w["parts"] if p.get("flag"))
    return f"{len(wos)} work orders, {len(crews)} crews, {gens} generators, {flagged} parts flagged for stock or lead time"


def guard(emit: Callable[[dict], None], agent: str, variant: dict, mine: dict, planner: dict,
          evaluate: Callable[[dict], dict]) -> dict:
    """Keep the agent's re-ordering only if it does not worsen the variant's own objective; else the planner's."""
    try:
        m_mine, m_plan = evaluate(mine), evaluate(planner)
    except Exception:
        return mine
    if planning.objective(variant, m_mine) >= planning.objective(variant, m_plan):
        return mine
    emit({"type": "agent.log", "agent": agent, "kind": "thought",
          "text": f"[{short_name(variant)}] Kept the planner's order: "
                  + planning.why_worse(variant, m_mine, m_plan)})
    return planner
