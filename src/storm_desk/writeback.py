"""Write-back to TuringDB: one change per plan variant; approve = CHANGE SUBMIT, others CHANGE DELETE.

Rules followed (turingdb SKILL.md): node + edges in one MATCH ... CREATE; COMMIT only between phases
(agents -> hubs -> sorties -> findings/switching/work orders/actions); missing MATCH targets are skipped and counted.
Property types follow the graph: sid/name/code/status/priority/kind/at are strings, lat/lon doubles, seq an int.
"""
from __future__ import annotations

import threading
import time
from typing import Any

from . import config, db
from .events import Run, get_run

_writer: db.Writer | None = None
_wlock = threading.RLock()

AGENTS = {
    "watch": ("Watch", "Lists the spans in the storm's path and when the gusts arrive"),
    "risk": ("Risk", "Ranks what is at risk by GBP exposure, customers and PSR customers, with the graph path"),
    "mission": ("Mission", "Plans drone hubs, sorties and sensors for the highest-risk spans"),
    "restore": ("Restore", "Proposes back-feeds through normally-open points with headroom checks"),
    "dispatch": ("Dispatch", "Drafts work orders: crew, depot, parts and mobile generators"),
}

# plans written but not yet approved/rejected: plan_id -> {run_id, variant, change_id, action_sids, summary}
_plans: dict[str, dict[str, Any]] = {}


def writer() -> db.Writer:
    global _writer
    with _wlock:
        if _writer is None:
            _writer = db.Writer()
        return _writer


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _exists(label: str, **kv: Any) -> bool:
    k, v = next(iter(kv.items()))
    df = db.read(f"MATCH (n:{label} {{{k}: $v}}) RETURN n.sid", {"v": v})
    return len(df) > 0


class _Stmt:
    """Executes MATCH...CREATE statements, skipping (and counting) those whose MATCH finds nothing."""

    def __init__(self, w: db.Writer) -> None:
        self.w = w
        self.nodes = 0
        self.skipped = 0
        self.skipped_why: list[str] = []

    def check(self, label: str, key: str, val: Any) -> bool:
        if val is None:
            return False
        try:
            df = self.w.q(f"MATCH (n:{label} {{{key}: $v}}) RETURN n.sid", {"v": val})
            return len(df) > 0
        except Exception:
            return False

    def run(self, cypher: str, params: dict, needs: list[tuple[str, str, Any]], new_nodes: int = 1,
            why: str = "") -> bool:
        for label, key, val in needs:
            if not self.check(label, key, val):
                self.skipped += 1
                self.skipped_why.append(f"{why or cypher[:40]}: no {label} {key}={val}")
                return False
        self.w.q(cypher, params)
        self.nodes += new_nodes
        return True


def record_label(sid: str) -> str:
    """Graph label of a record from its sid prefix (used for AgentAction -ON-> record)."""
    sid = sid or ""
    if sid.startswith("pss:"):
        return "PrimarySubstation"
    if sid.startswith("xfmr:"):
        return "Transformer"
    if ":seg" in sid:
        return "Segment"
    if sid.startswith("fdr:"):
        return "HVFeeder"
    if sid.startswith(("c33:", "c132:")):
        return "Circuit"
    return "Segment"


class Conflict(Exception):
    def __init__(self, msg: str, result: dict | None = None) -> None:
        super().__init__(msg)
        self.result = result


def _num(x: Any, default: float = 0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def write_variant(run_id: str, variant: str, mission_plan: dict, findings: list[dict], restore_plan: dict,
                  dispatch_plan: dict, risk_result: dict) -> dict:
    """Write one plan variant into its own change. Returns {change_id, nodes_written, skipped, ...}.

    On any failure the just-created change is deleted. If a sibling variant was already approved, the change is
    deleted too (no double merge) and the result has discarded=True."""
    holder: dict = {}
    try:
        res = _write_variant(run_id, variant, mission_plan, findings, restore_plan, dispatch_plan, risk_result, holder)
    except Exception as e:
        cid = holder.get("change")
        if cid is not None and cid != 1:
            try:
                w = writer()
                w.delete(cid)
            except Exception:
                pass
        _plans.pop(f"plan:{run_id}:{variant}", None)
        run = get_run(run_id)
        if run is not None:
            run.emit({"type": "agent.log", "agent": "dispatch", "kind": "fallback",
                      "text": f"Write-back of plan {variant} failed ({e!r}); its change was discarded."})
        raise
    with _wlock:
        sib = any(p["run_id"] == run_id and p["variant"] != variant and p.get("status") == "approved"
                  for p in _plans.values())
        if sib:
            writer().delete(res["change_id"])
            _plans[res["plan_id"]]["status"] = "rejected"
            res["discarded"] = True
    return res


def discard_previous(current_run_id: str) -> list[int]:
    """CHANGE DELETE unapproved changes created by this process for earlier runs (tracked in _plans only)."""
    out = []
    with _wlock:
        for p in _plans.values():
            if p["run_id"] != current_run_id and p.get("status") is None:
                try:
                    writer().delete(p["change_id"])
                    p["status"] = "discarded"
                    out.append(p["change_id"])
                except Exception:
                    pass
    return out


def _write_variant(run_id: str, variant: str, mission_plan: dict, findings: list[dict], restore_plan: dict,
                   dispatch_plan: dict, risk_result: dict, holder: dict) -> dict:
    w = writer()
    plan_id = f"plan:{run_id}:{variant}"
    vinfo = next((v for v in config.VARIANTS if v["id"] == variant), {"id": variant, "name": variant})
    with w.lock:
        change = w.new_change()
        holder['change'] = change
        s = _Stmt(w)
        commits = 0
        now = _now()
        base = {"plan_id": plan_id, "run_id": run_id}
        actions: list[dict] = []   # deferred AgentAction records, written in the last phase

        # Phase 0: Agents (only those not already on main); committed together with the hubs below.
        created_agent = False
        for code, (name, purpose) in AGENTS.items():
            if _exists("Agent", code=code):
                continue
            w.q('CREATE (g:Agent {sid: $sid, code: $code, name: $name, purpose: $purpose, autonomy: "propose"})',
                {"sid": f"agent:{code}", "code": code, "name": name, "purpose": purpose})
            s.nodes += 1
            created_agent = True
        # an Agent created by another still-open plan is invisible to us: AgentActions then skip (counted).

        # Phase 1: hubs (inside the first commit group alongside nothing that matches them)
        hubs = (mission_plan or {}).get("hubs", []) or []
        for h in hubs:
            sid = f"hub:{plan_id}:{h.get('id')}"
            depot_sid = h.get("id") if h.get("kind") == "depot" else None
            target = depot_sid or h.get("id")
            label = "Depot" if h.get("kind") == "depot" else "Substation"
            s.run(f"MATCH (t:{label} {{sid: $tsid}}) CREATE (x:DroneHub {{sid: $sid, name: $name, kind: $kind, "
                  f"lat: $lat, lon: $lon, plan_id: $plan_id, run_id: $run_id}})-[:AT]->(t)",
                  {"tsid": target, "sid": sid, "name": h.get("name") or str(h.get("id")),
                   "kind": h.get("kind") or "depot", "lat": _num(h.get("lat")), "lon": _num(h.get("lon")), **base},
                  [(label, "sid", target)], why=f"hub {h.get('id')}")
        if hubs or created_agent:
            w.commit(); commits += 1

        # Phase 2: sorties (MATCH hub + first-waypoint segments)
        sorties = (mission_plan or {}).get("sorties", []) or []
        for so in sorties:
            sid = f"sortie:{plan_id}:{so.get('id')}"
            hub_sid = f"hub:{plan_id}:{so.get('hub_id')}"
            wps = [wp.get("sid") for wp in so.get("waypoints", []) if wp.get("sid")]
            ok = s.run("MATCH (h:DroneHub {sid: $hub}) CREATE (x:Sortie {sid: $sid, name: $name, ord: $ord, "
                       "energy_wh: $e, share_of_usable: $sh, time_min: $tm, plan_id: $plan_id, run_id: $run_id})"
                       "-[:FROM_HUB]->(h)",
                       {"hub": hub_sid, "sid": sid, "name": f"Sortie {so.get('id')}", "ord": int(so.get("order") or 0),
                        "e": _num(so.get("energy_wh")), "sh": _num(so.get("share_of_usable")),
                        "tm": _num(so.get("time_min")), **base},
                       [("DroneHub", "sid", hub_sid)], why=f"sortie {so.get('id')}")
            if ok:
                actions.append({"agent": "mission", "kind": "plan_sortie", "record": ("Sortie", "sid", sid),
                                "summary": f"Sortie {so.get('id')}: {len(wps)} spans, {_num(so.get('energy_wh')):.0f} Wh "
                                           f"({_num(so.get('share_of_usable')) * 100:.0f}% of usable)",
                                "cites": [("Segment", "sid", x) for x in wps[:3]], "conf": 0.8})
        if sorties:
            w.commit(); commits += 1
        # INSPECTS edges: sortie (now committed) -> segments. These add edges, not nodes.
        for so in sorties:
            sid = f"sortie:{plan_id}:{so.get('id')}"
            for wp in {wp.get("sid") for wp in so.get("waypoints", []) if wp.get("sid")}:
                if s.check("Sortie", "sid", sid) and s.check("Segment", "sid", wp):
                    w.q("MATCH (a:Sortie {sid: $a}), (b:Segment {sid: $b}) CREATE (a)-[:INSPECTS]->(b)",
                        {"a": sid, "b": wp})
        # Phase 3: findings, switching plans, work orders, actions: each a single MATCH...CREATE
        for i, f in enumerate(findings or []):
            sid = f"finding:{plan_id}:{i}"
            sortie_sid = f"sortie:{plan_id}:{f.get('sortie_id')}"
            ok = s.run("MATCH (sg:Segment {sid: $seg}), (so:Sortie {sid: $so}) CREATE (x:Finding {sid: $sid, "
                       "name: $name, kind: $kind, severity: $sev, note: $note, plan_id: $plan_id, run_id: $run_id})"
                       "-[:ON_SEGMENT]->(sg), (x)-[:FROM_SORTIE]->(so)",
                       {"seg": f.get("sid"), "so": sortie_sid, "sid": sid,
                        "name": f"{f.get('finding')} on {f.get('sid')}", "kind": f.get("finding") or "damage",
                        "sev": f.get("severity") or "low", "note": f.get("note") or "", **base},
                       [("Segment", "sid", f.get("sid")), ("Sortie", "sid", sortie_sid)], why=f"finding {i}")
            if ok and f.get("finding") != "clear":
                actions.append({"agent": "mission", "kind": "finding", "record": ("Finding", "sid", sid),
                                "summary": f"{f.get('severity')} {f.get('finding')} on {f.get('sid')}: {f.get('note', '')}",
                                "cites": [("Segment", "sid", f.get("sid"))], "conf": 0.7})

        for j, p in enumerate((restore_plan or {}).get("plans", []) or []):
            steps = p.get("steps", []) or []
            for k, st in enumerate(steps):
                if not st.get("nop"):
                    continue   # isolation steps have no NOP: nothing to link, not counted as skipped
                sid = f"switch:{plan_id}:{j}:{k}"
                tof = st.get("to_feeder_sid")
                ok = s.run("MATCH (n:NormallyOpenPoint {code: $code}), (f:HVFeeder {sid: $fdr}) "
                           "CREATE (x:SwitchingPlan {sid: $sid, name: $name, action: $action, seq: $seq, "
                           "headroom_mw: $hr, load_mw: $ld, ok: $ok, customers_restored: $cr, "
                           "plan_id: $plan_id, run_id: $run_id})-[:OPERATES]->(n), (x)-[:RESTORES]->(f)",
                           {"code": st.get("nop"), "fdr": tof, "sid": sid,
                            "name": f"{st.get('action')}"[:100], "action": str(st.get("action") or ""),
                            "seq": int(st.get("seq") or k), "hr": _num(st.get("headroom_mw")),
                            "ld": _num(st.get("load_mw")), "ok": bool(st.get("ok")),
                            "cr": int(p.get("customers_restored") or 0), **base},
                           [("NormallyOpenPoint", "code", st.get("nop")), ("HVFeeder", "sid", tof)],
                           why=f"switch {j}.{k}")
                if ok:
                    actions.append({"agent": "restore", "kind": "back_feed", "record": ("SwitchingPlan", "sid", sid),
                                    "summary": f"{st.get('action')} (damaged {p.get('damaged_sid')}, "
                                               f"{'headroom ok' if st.get('ok') else 'headroom short'})",
                                    "cites": [("NormallyOpenPoint", "code", st.get("nop"))], "conf": 0.75})

        for wo in (dispatch_plan or {}).get("work_orders", []) or []:
            sid = f"wo:{plan_id}:{wo.get('code')}"
            crew = (wo.get("crew") or {}).get("sid")
            ok = s.run("MATCH (sg:Segment {sid: $seg}), (c:Crew {sid: $crew}) CREATE (x:WorkOrder {sid: $sid, "
                       "name: $name, code: $code, kind: $kind, status: \"draft\", priority: $prio, "
                       "eta_min: $eta, psr_customers: $psr, plan_id: $plan_id, run_id: $run_id})"
                       "-[:FOR_ASSET]->(sg), (x)-[:ASSIGNED_CREW]->(c)",
                       {"seg": wo.get("sid"), "crew": crew, "sid": sid, "name": f"Work order {wo.get('code')}",
                        "code": str(wo.get("code")), "kind": wo.get("kind") or "repair",
                        "prio": str(wo.get("priority") or "normal"), "eta": _num(wo.get("eta_min")),
                        "psr": int(wo.get("psr_customers") or 0), **base},
                       [("Segment", "sid", wo.get("sid")), ("Crew", "sid", crew)], why=f"wo {wo.get('code')}")
            if ok:
                actions.append({"agent": "dispatch", "kind": "draft_work_order", "record": ("WorkOrder", "sid", sid),
                                "summary": f"{wo.get('kind')} on {wo.get('sid')}, crew {(wo.get('crew') or {}).get('name')}"
                                           f" from {(wo.get('depot') or {}).get('name')}: {wo.get('reason', '')}",
                                "cites": [("Depot", "sid", (wo.get("depot") or {}).get("sid"))], "conf": 0.75})

        # Risk actions: one per ranked item that the plan rests on (top 5)
        for it in ((risk_result or {}).get("items", []) or [])[:6]:
            sids = it.get("sids") or []
            if not sids:
                continue
            actions.append({"agent": "risk", "kind": "rank_risk", "record": (record_label(sids[0]), "sid", sids[0]),
                            "summary": f"#{it.get('rank')} {it.get('title')}: score {it.get('score')}, "
                                       f"{it.get('customers')} customers, {it.get('psr_customers')} PSR",
                            "cites": [(record_label(x), "sid", x) for x in sids[1:3]], "conf": min(0.99, _num(it.get("p_fail"), 0.7))})

        # Phase 4 (commit first so AgentActions can match new records)
        w.commit(); commits += 1
        # WorkOrder-USES_PART edges (add edges only)
        for wo in (dispatch_plan or {}).get("work_orders", []) or []:
            sid = f"wo:{plan_id}:{wo.get('code')}"
            for part in wo.get("parts", []) or []:
                psid = part.get("sid")
                if psid and s.check("WorkOrder", "sid", sid) and s.check("SparePart", "sid", psid):
                    w.q("MATCH (a:WorkOrder {sid: $a}), (b:SparePart {sid: $b}) CREATE (a)-[:USES_PART]->(b)",
                        {"a": sid, "b": psid})

        action_sids: list[str] = []
        action_records: list[dict] = []
        for n, a in enumerate(actions):
            sid = f"act:{plan_id}:{n}"
            label, key, val = a["record"]
            needs = [("Agent", "code", a["agent"]), (label, key, val)]
            cites = [c for c in a.get("cites", []) if c[2] and s.check(*c)]
            cq = "".join(f", (c{i}:{c[0]} {{{c[1]}: $cv{i}}})" for i, c in enumerate(cites))
            ce = "".join(f", (x)-[:CITES]->(c{i})" for i in range(len(cites)))
            params = {"ag": a["agent"], "rv": val, "sid": sid, "name": a["summary"][:120], "kind": a["kind"],
                      "summary": a["summary"], "at": now, "conf": float(a["conf"]), "cid": int(change), **base}
            params.update({f"cv{i}": c[2] for i, c in enumerate(cites)})
            ok = s.run(f"MATCH (g:Agent {{code: $ag}}), (r:{label} {{{key}: $rv}}){cq} "
                       "CREATE (x:AgentAction {sid: $sid, name: $name, kind: $kind, summary: $summary, "
                       "outcome: \"drafted\", at: $at, confidence: $conf, review_status: \"pending_review\", "
                       "plan_id: $plan_id, run_id: $run_id, change_id: $cid})-[:TAKEN_BY]->(g), (x)-[:ON]->(r)" + ce,
                       params, needs, why=f"action {n}")
            if ok:
                action_sids.append(sid)
                action_records.append({"sid": sid, "agent": a["agent"], "kind": a["kind"], "summary": a["summary"],
                                       "why": a["summary"], "confidence": float(a["conf"]), "review_status": "pending_review",
                                       "plan_id": plan_id, "change_id": int(change)})

        w.commit(); commits += 1   # final: makes the actions matchable for approve() (4 commits at most)
        _plans[plan_id] = {"plan_id": plan_id, "run_id": run_id, "variant": variant, "variant_name": vinfo["name"],
                           "change_id": change, "actions": action_sids, "action_records": action_records,
                           "variant_objective": vinfo.get("objective", ""), "nodes_written": s.nodes,
                           "skipped": s.skipped, "written_at": now}
        w.checkout("main")
    run = get_run(run_id)
    if run is not None:
        run.change_ids[variant] = change
    return {"change_id": change, "nodes_written": s.nodes, "skipped": s.skipped, "commits": commits,
            "skipped_why": s.skipped_why[:10], "plan_id": plan_id}


def approve(variant_id: str, approved_by: str, rationale: str = "", run_id: str | None = None) -> dict:
    """Submit the chosen variant's change and delete this run's other open changes. Idempotent; raises Conflict."""
    run = get_run(run_id)
    if run is None:
        raise ValueError("no run")
    plan_id = f"plan:{run.run_id}:{variant_id}"
    w = writer()
    with _wlock, w.lock:
        plan = _plans.get(plan_id)
        if plan is None:
            siblings = [p for p in _plans.values() if p["run_id"] == run.run_id]
            if siblings and any(p.get("status") == "approved" for p in siblings):
                done = next(p for p in siblings if p.get("status") == "approved")
                raise Conflict(f"variant {done['variant']} already approved", done.get("result"))
            raise ValueError(f"unknown plan {plan_id}")
        if plan.get("status") == "approved":
            return plan["result"]
        run_plans = [p for p in _plans.values() if p["run_id"] == run.run_id]
        other_done = next((p for p in run_plans if p.get("status") == "approved"), None)
        if other_done:
            raise Conflict(f"variant {other_done['variant']} already approved", other_done.get("result"))
        if plan.get("status") is not None:
            raise Conflict(f"plan is {plan['status']}")
        if len([p for p in run_plans if p.get("status") is None]) < len(config.VARIANTS):
            raise Conflict("plans still being written")
        others = {p["variant"]: p["change_id"] for p in run_plans if p["variant"] != variant_id and p.get("status") is None}
        change = plan["change_id"]
        rationale = rationale or f"Chose '{plan['variant_name']}': {plan.get('variant_objective', '')}"
        w.checkout(change)
        at = _now()
        dsid = f"decision:{plan_id}"
        w.q('CREATE (d:ControllerDecision {sid: $sid, name: $name, decision: "approved", approved_by: $by, '
            "at: $at, rationale: $rat, plan_id: $plan_id, run_id: $run_id, change_id: $cid})",
            {"sid": dsid, "name": f"Approved {plan['variant_name']}", "by": approved_by, "at": at,
             "rat": rationale or "", "plan_id": plan_id, "run_id": run.run_id, "cid": int(change)})
        w.commit()  # so the decision can be matched below
        w.q('MATCH (d:ControllerDecision {sid: $d}), (a:AgentAction {plan_id: $p}) CREATE (d)-[:APPROVES]->(a)',
            {"d": dsid, "p": plan_id})
        w.q('MATCH (a:AgentAction {plan_id: $p}) SET a.review_status = "approved", a.approved_by = $by',
            {"p": plan_id, "by": approved_by})
        w.q("CHANGE SUBMIT")
        w.checkout("main")
        plan["status"] = "approved"
        commit = w.head_commit()
        plan["commit"] = commit
        plan["approved_by"], plan["approved_at"], plan["rationale"] = approved_by, at, rationale or ""
        rejected = []
        open_now = set(w.open_changes())
        for v, cid in others.items():
            if cid in open_now and cid != 1:
                w.delete(cid)
            _plans[f"plan:{run.run_id}:{v}"]["status"] = "rejected"
            rejected.append({"variant_id": v, "change_id": cid})
        res = {"variant_id": variant_id, "approved_by": approved_by, "change_id": change, "commit": commit,
               "rejected": rejected}
        plan["result"] = res
    run.emit({"type": "agent.status", "agent": "controller", "state": "done",
              "text": f"{approved_by} approved {plan['variant_name']}"})
    run.emit({"type": "agent.log", "agent": "controller", "kind": "decision",
              "text": f"Approved by {approved_by}: {plan['variant_name']}; change {change} merged as commit {commit}.",
              "why": rationale or None})
    run.emit({"type": "approval.done", **res})
    from .events import phase_event
    run.emit(phase_event("approved"))
    return res


def pending_plans(run_id: str | None = None) -> list[dict]:
    return [p for p in _plans.values() if p.get("status") is None and (run_id is None or p["run_id"] == run_id)]


def _approval_rows(decisions: list[dict]) -> list[dict]:
    commits = {p["plan_id"]: p.get("commit") for p in _plans.values()}
    return [{"who": d["approved_by"], "when": d["at"], "rationale": d["rationale"], "change_id": d["change_id"],
             "plan_id": d["plan_id"], "run_id": d.get("run_id"), "commit": commits.get(d["plan_id"])} for d in decisions]


def audit(run_id: str | None = None) -> dict:
    """Audit for ONE run: proposed actions per variant (from memory), the merged record for this run read back
    from main once approved, and `history`: approvals from earlier runs, kept apart so they are never confused."""
    run = get_run(run_id)
    rid = run.run_id if run else run_id
    actions: list[dict] = []
    decisions: list[dict] = []
    hist: list[dict] = []
    err = None
    try:
        if rid:
            actions = db.records(
                "MATCH (a:AgentAction)-[:TAKEN_BY]->(g:Agent) WHERE a.run_id = $r"
                " RETURN a.sid AS sid, g.code AS agent, a.kind AS kind, a.summary AS summary,"
                " a.review_status AS review_status, a.approved_by AS approved_by, a.plan_id AS plan_id,"
                " a.run_id AS run_id, a.change_id AS change_id, a.at AS at, a.confidence AS confidence"
                " ORDER BY a.at, a.sid LIMIT 500", {"r": rid})
            decisions = db.records(
                "MATCH (d:ControllerDecision) WHERE d.run_id = $r"
                " RETURN d.sid AS sid, d.decision AS decision, d.approved_by AS approved_by, d.at AS at,"
                " d.rationale AS rationale, d.plan_id AS plan_id, d.run_id AS run_id, d.change_id AS change_id"
                " ORDER BY d.at", {"r": rid})
        hist = db.records(
            "MATCH (d:ControllerDecision)" + (" WHERE d.run_id <> $r" if rid else "") +
            " RETURN d.sid AS sid, d.decision AS decision, d.approved_by AS approved_by, d.at AS at,"
            " d.rationale AS rationale, d.plan_id AS plan_id, d.run_id AS run_id, d.change_id AS change_id"
            " ORDER BY d.at DESC LIMIT 20", {"r": rid} if rid else None)
    except Exception as e:
        err = str(e)
    by_agent: dict[str, list] = {}
    for a in actions:
        by_agent.setdefault(a["agent"], []).append({**a, "why": a["summary"]})
    proposed = [{"variant": p["variant"], "variant_name": p["variant_name"], "change_id": p["change_id"],
                 "status": p.get("status") or "proposed", "actions": p.get("action_records", [])}
                for p in _plans.values() if p["run_id"] == rid]
    return {"run_id": rid, "proposed": proposed, "actions": actions, "by_agent": by_agent, "decisions": decisions,
            "approvals": _approval_rows(decisions), "pending": pending_plans(rid),
            "history": {"label": "Earlier approvals in the graph", "approvals": _approval_rows(hist)}, "error": err}
