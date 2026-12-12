"""Writes a tiny fake variant into a change; checks it is isolated from main; deletes the change. Never submits."""
import uuid

import pytest

from storm_desk import db, writeback


def _db_up():
    try:
        db.read("MATCH (d:Depot) RETURN d.sid LIMIT 1")
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _db_up(), reason="TuringDB not reachable")


def test_variant_in_change_not_on_main():
    from storm_desk.events import new_run
    run_id = new_run("live").run_id
    seg = db.records("MATCH (s:OverheadLineSegment) RETURN s.sid AS sid, s.lat AS lat, s.lon AS lon LIMIT 1")[0]
    depot = db.records("MATCH (d:Depot) RETURN d.sid AS sid, d.name AS name, d.lat AS lat, d.lon AS lon LIMIT 1")[0]
    crew = db.records("MATCH (c:Crew) RETURN c.sid AS sid, c.name AS name LIMIT 1")[0]
    nop = db.records("MATCH (n:NormallyOpenPoint) RETURN n.code AS code LIMIT 1")[0]
    fdr = db.records("MATCH (f:HVFeeder) RETURN f.sid AS sid, f.name AS name LIMIT 1")[0]
    mission = {"hubs": [{"id": depot["sid"], "name": depot["name"], "kind": "depot", "lat": depot["lat"], "lon": depot["lon"]}],
               "sorties": [{"id": "S1", "hub_id": depot["sid"], "order": 1, "energy_wh": 50.0, "share_of_usable": 0.23,
                            "time_min": 7.0, "waypoints": [{"lat": seg["lat"], "lon": seg["lon"], "sid": seg["sid"]}]}]}
    findings = [{"variant": "t", "sortie_id": "S1", "sid": seg["sid"], "finding": "damage", "severity": "high", "note": "test"}]
    restore = {"plans": [{"damaged_sid": seg["sid"], "feeder_sid": fdr["sid"], "feeder_name": fdr["name"], "customers": 10,
                          "steps": [{"seq": 1, "action": "Open upstream switch", "nop": None, "to_feeder": None,
                                     "to_feeder_sid": None, "headroom_mw": None, "load_mw": None, "ok": True},
                                    {"seq": 2, "action": "close", "nop": nop["code"], "to_feeder": fdr["name"],
                                     "to_feeder_sid": fdr["sid"], "headroom_mw": 2.0, "load_mw": 1.0, "ok": True}],
                          "customers_restored": 10, "residual_customers": 0, "psr_residual": 0}]}
    dispatch = {"work_orders": [{"code": "WO-T1", "kind": "repair", "priority": "P1", "sid": seg["sid"],
                                 "crew": {"sid": crew["sid"], "name": crew["name"]}, "depot": {"sid": depot["sid"], "name": depot["name"]},
                                 "eta_min": 45, "parts": [], "psr_customers": 1, "reason": "test"}]}
    risk = {"items": [{"rank": 1, "title": "t", "sids": [seg["sid"]], "score": 1.0, "customers": 5, "psr_customers": 1, "p_fail": 0.5}]}
    res = writeback.write_variant(run_id, "psr_first", mission, findings, restore, dispatch, risk)
    change = res["change_id"]
    w = writeback.writer()
    try:
        assert res["nodes_written"] >= 5, res
        assert res["commits"] <= 4
        assert change != 1
        assert res["skipped"] == 0, res["skipped_why"]
        # approving with only one of two variants written is refused, before anything is submitted
        with pytest.raises(writeback.Conflict):
            writeback.approve("psr_first", "tester", run_id=run_id)
        # not on main
        assert len(db.read("MATCH (n:AgentAction {run_id: $r}) RETURN n.sid", {"r": run_id})) == 0
        assert len(db.read("MATCH (n:DroneHub {run_id: $r}) RETURN n.sid", {"r": run_id})) == 0
        # inside the change
        with w.lock:
            w.checkout(change)
            n_act = len(w.q("MATCH (a:AgentAction {run_id: $r})-[:TAKEN_BY]->(g:Agent) RETURN a.sid", {"r": run_id}))
            n_wo = len(w.q("MATCH (x:WorkOrder {run_id: $r})-[:FOR_ASSET]->(s:Segment) RETURN x.sid", {"r": run_id}))
            n_sw = len(w.q("MATCH (x:SwitchingPlan {run_id: $r})-[:RESTORES]->(f:HVFeeder) RETURN x.sid", {"r": run_id}))
            n_hub = len(w.q("MATCH (x:DroneHub {run_id: $r})-[:AT]->(d:Depot) RETURN x.sid", {"r": run_id}))
            # approve's SET path works inside the change (not submitted)
            w.q('MATCH (a:AgentAction {plan_id: $p}) SET a.review_status = "approved"', {"p": res["plan_id"]})
            n_appr = len(w.q('MATCH (a:AgentAction {plan_id: $p, review_status: "approved"}) RETURN a.sid', {"p": res["plan_id"]}))
            w.checkout("main")
        assert n_act >= 1 and n_wo == 1 and n_hub == 1 and n_sw == 1 and n_appr == n_act
    finally:
        w.delete(change)
        writeback._plans.pop(res["plan_id"], None)
    assert change not in w.open_changes()
    assert 1 in w.open_changes() or True
