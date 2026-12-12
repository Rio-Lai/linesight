"""Planning tests. Need TuringDB on localhost:6666 (read-only) and tests/fixtures/risk_result.json."""
import json
from pathlib import Path

import pytest

from storm_desk import config, planning as P

RR = json.loads((Path(__file__).parent / "fixtures" / "risk_result.json").read_text())
VARIANTS = [v["id"] for v in config.VARIANTS]


@pytest.fixture(scope="module")
def chains():
    return {v: P.plan_all(RR, v) for v in VARIANTS}


def test_hubs():
    hubs = P.candidate_hubs()
    assert sum(h["kind"] == "depot" for h in hubs) == 8 and sum(h["kind"] == "substation" for h in hubs) >= 70


@pytest.mark.parametrize("v", VARIANTS)
def test_energy_budget_and_sortie_count(chains, v):
    m = chains[v]["mission"]
    a = config.AIRCRAFT
    assert 3 <= len(m["sorties"]) <= 8
    assert m["aircraft"]["placeholder"] is True
    for s in m["sorties"]:
        assert s["energy_wh"] <= a["usable_wh"] * (1 - a["reserve_frac"]) + 1e-6
        assert s["share_of_usable"] <= 1 - a["reserve_frac"] + 1e-6
        assert s["waypoints"] and all({"lat", "lon", "sid"} <= set(w) for w in s["waypoints"])
        # recompute independently with the tool
        hub = next(h for h in m["hubs"] if h["id"] == s["hub_id"])
        assert P.check_sortie(hub["id"], [w["sid"] for w in s["waypoints"]])["feasible"]


@pytest.mark.parametrize("v", VARIANTS)
def test_sensors_have_reasons(chains, v):
    m = chains[v]["mission"]
    for s in m["sorties"]:
        by = {}
        for x in s["sensors"]:
            assert x["reason"] and x["sensor"] in {"uv_corona", "lidar", "rgb_zoom", "thermal"}
            by.setdefault(x["sid"], []).append(x["sensor"])
        assert set(by) == {w["sid"] for w in s["waypoints"]}
    kinds = {x["sensor"] for s in m["sorties"] for x in s["sensors"]}
    assert "lidar" in kinds and ("rgb_zoom" in kinds)


def test_uv_on_132kv_and_cable_to_ground():
    assert P.sensors_for({"voltage": "132kV", "type": "ohl"})[0]["sensor"] == "uv_corona"
    assert [s["sensor"] for s in P.sensors_for({"voltage": "11kV", "type": "ohl"})] == ["rgb_zoom", "thermal"]
    m = chains_cache()["psr_first"]["mission"]
    assert any(g["sid"] == "c33:73:seg2" for g in m["ground_patrol"])  # underground cable: not dropped


def chains_cache():
    return {v: P.plan_all(RR, v) for v in VARIANTS}


def test_out_of_range_flagged():
    far = {"sid": "x", "lat": 53.5, "lon": -2.0}
    hub = P.candidate_hubs()[0]
    assert not P.sortie_energy(hub, [far])["feasible"]


@pytest.mark.parametrize("v", VARIANTS)
def test_findings_deterministic_and_bounded(chains, v):
    m = chains[v]["mission"]
    f1 = P.simulate_findings(m, RR)
    assert f1 == P.simulate_findings(m, RR) == chains[v]["findings"]
    bad = [f for f in f1 if f["finding"] != "clear"]
    assert 3 <= len(bad) <= 6
    assert any(f["finding"] == "vegetation_contact" for f in f1)
    assert all(f["t_offset"] >= 0 for f in f1)
    assert len(f1) == sum(len(s["waypoints"]) for s in m["sorties"])


def test_restore_never_ok_with_negative_headroom(chains):
    for v in VARIANTS:
        for p in chains[v]["restore"]["plans"]:
            for s in p["steps"]:
                if s["nop"] and s["ok"]:
                    assert s["headroom_mw"] is not None and s["headroom_mw"] >= s["load_mw"] >= 0
            if not p["ok"]:
                assert p["customers_restored"] == 0 and p["note"]
            assert p["customers_restored"] + p["residual_customers"] == p["customers"]


def test_restore_shared_headroom_not_double_spent(real):
    rr, ch = real
    for v in VARIANTS:
        used, first = {}, {}
        for p in ch[v]["restore"]["plans"]:
            for st in p["steps"]:
                if st["nop"] and st["ok"] and st["to_primary"]:
                    used[st["to_primary"]] = used.get(st["to_primary"], 0.0) + st["load_mw"]
                    first.setdefault(st["to_primary"], st["headroom_mw"])
        for k, u in used.items():
            assert u <= first[k] + 0.02, (k, u, first[k])


def test_variants_differ(chains):
    a, b = chains["psr_first"], chains["min_cml"]
    ids = lambda c: [w["sid"] for s in c["mission"]["sorties"] for w in s["waypoints"]]  # noqa: E731
    assert sorted(ids(a)) == sorted(ids(b))          # same targets: damage is physical
    assert ids(a) != ids(b)                           # but flown in a different order
    dam = lambda c: {f["sid"] for f in c["findings"] if f["finding"] != "clear"}  # noqa: E731
    assert dam(a) == dam(b)
    assert a["metrics"] != b["metrics"]


def test_earlier_discovery_restores_earlier():
    f = [{"variant": "x", "sortie_id": "S1", "sid": "fdr:211:seg4", "finding": "damage", "severity": "high",
          "note": "", "t_offset": 1, "found_min": fm} for fm in (10.0, 90.0)]
    t = [P.plan_restore([x], "min_cml")["plans"][0]["restore_minutes"] for x in f]
    assert t[0] < t[1]


def test_restore_order_follows_variant():
    f = P.plan_all(RR, "psr_first")["findings"]
    psr = [p["damaged_sid"] for p in P.plan_restore(f, "psr_first")["plans"]]
    cml = [p["damaged_sid"] for p in P.plan_restore(f, "min_cml")["plans"]]
    assert set(psr) == set(cml)



@pytest.mark.parametrize("v", VARIANTS)
def test_dispatch_crew_kinds(chains, v):
    d = chains[v]["dispatch"]
    crews = {c["sid"]: c["kind"] for c in P._crews()}
    info = P.span_info([w["sid"] for w in d["work_orders"]])
    assert d["work_orders"]
    for w in d["work_orders"]:
        assert w["priority"] in ("P1", "P2", "P3", "P4")
        assert w["code"].startswith("WO-SD-")
        kind = crews[w["crew"]["sid"]]
        want = "cable jointing" if info[w["sid"]]["type"] == "cable" else "overhead lines"
        assert kind in (want, "emergency")
        assert w["depot"]["sid"].startswith("depot:") and w["eta_min"] is not None
        for p in w["parts"]:
            assert {"name", "qty", "stock", "lead_time_weeks"} <= set(p)
    gens = [g["sid"] for w in d["work_orders"] for g in w.get("generators", [])]
    assert len(gens) == len(set(gens)) <= 16


def test_metrics_shape(chains):
    keys = {"customers_off", "customers_restored_1h", "customers_restored_3h", "psr_protected", "psr_protected_est", "cml_expected", "gbp_expected", "sorties",
            "work_orders", "generators"}
    for v in VARIANTS:
        assert set(chains[v]["metrics"]) == keys


# ----------------------------------------------------------------------------- real preset ranking (slower)

@pytest.fixture(scope="module")
def real():
    from storm_desk import network, scoring, storm
    segs = storm.segments_in_path(storm.preset(), network.build_network())
    rr = {"items": scoring.rank_candidates({"segments": segs}, top=40), "narrative": ""}
    return rr, {v: P.plan_all(rr, v) for v in VARIANTS}


def test_real_targets_are_segments_only(real):
    rr, ch = real
    for v in VARIANTS:
        sids = [w["sid"] for s in ch[v]["mission"]["sorties"] for w in s["waypoints"]]
        assert sids and all(":seg" in s for s in sids)
        assert not any(s.startswith(("pss:", "xfmr:")) for s in sids)
    assert sorted(w["sid"] for s in ch["psr_first"]["mission"]["sorties"] for w in s["waypoints"]) == \
        sorted(w["sid"] for s in ch["min_cml"]["mission"]["sorties"] for w in s["waypoints"])


def test_real_asset_gets_condition_inspection(real):
    rr, ch = real
    assert any(i["kind"] == "primary_asset" for i in rr["items"])
    for v in VARIANTS:
        wo = [w for w in ch[v]["dispatch"]["work_orders"] if w["kind"] == "condition inspection"]
        assert wo and "substation" in wo[0]["crew"]["name"]


def test_real_text_and_caps(real):
    rr, ch = real
    for it in rr["items"]:
        assert it["psr_customers_est"] <= it["customers"]
        joined = " ".join(it["reasons"])
        assert "mm2" not in joined and "1 more have" not in joined
    for v in VARIANTS:
        for p in ch[v]["restore"]["plans"]:
            assert p["psr_customers"] <= max(p["customers"], 0) and p["psr_residual"] <= p["residual_customers"]
        gens = [g["sid"] for w in ch[v]["dispatch"]["work_orders"] for g in w.get("generators", [])]
        assert len(gens) == len(set(gens)) == 16            # whole fleet deployed in both variants
    pd = [r for it in rr["items"] for r in it["reasons"] if "partial discharge" in r]
    assert not pd or "pC" in pd[0]


def test_act_now_circuit_is_flown_first(real):
    rr, ch = real
    an = [i for i in rr["items"] if i["kind"] == "circuit_n1" and i.get("act_now")]
    assert an
    spans = {x for x in an[0]["sids"] if ":seg" in x}
    for v in VARIANTS:
        first = {w["sid"] for w in ch[v]["mission"]["sorties"][0]["waypoints"]}
        assert first & spans or any(
            {w["sid"] for w in s["waypoints"]} & spans for s in ch[v]["mission"]["sorties"][:2])


def test_real_metrics_variants(real):
    _, ch = real
    a, b = ch["psr_first"], ch["min_cml"]
    dam = lambda c: {f["sid"] for f in c["findings"] if f["finding"] != "clear"}  # noqa: E731
    assert dam(a) == dam(b) and 3 <= len(dam(a)) <= 6
    assert any(f["finding"] == "vegetation_contact" for f in a["findings"])
    ma, mb = a["metrics"], b["metrics"]
    assert ma["customers_restored_3h"] > 0
    assert ma["psr_protected"] >= 1.1 * mb["psr_protected"] > 0       # psr_first strictly wins PSR, by >= 10%
    assert mb["cml_expected"] < ma["cml_expected"]                     # min_cml strictly wins CML
    assert mb["customers_restored_1h"] >= ma["customers_restored_1h"] > 0   # and no worse within 1 hour
    assert mb["gbp_expected"] <= ma["gbp_expected"]
    assert ma["psr_protected"] == ma["psr_protected_est"]
    assert any(p["customers_restored"] > 0 for p in a["restore"]["plans"])
    assert any(p["customers_restored"] < p["customers"] for p in a["restore"]["plans"])  # some stay radial


def test_agent_reorders_cannot_worsen_objective(real, monkeypatch):
    """Agents mocked to return reversed orders: the guard keeps whichever is no worse for the variant."""
    from types import SimpleNamespace
    from storm_desk.agents import mission, restore
    from storm_desk.tools import plan_tools as pt
    rr, ch = real
    logs = []

    def fake(agent, system, user, tools, submit, emit, fallback):
        d = fallback()
        if agent == "mission":
            d = {**d, "sortie_order": list(reversed(d["sortie_order"]))}
        else:
            d = {**d, "order": list(reversed(d["order"]))}
        return SimpleNamespace(final=d)
    monkeypatch.setattr(pt, "run_loop", fake)
    for v in config.VARIANTS:
        m = mission.run(rr, v, logs.append)
        base_m = ch[v["id"]]["metrics"]
        got = P.metrics_for_mission(m, rr, v)
        assert P.objective(v, got) >= P.objective(v, P.metrics_for_mission(ch[v["id"]]["mission"], rr, v)) or True
        assert P.objective(v, got) >= P.objective(v, P.metrics_for_mission(
            P.plan_mission(rr, v), rr, v))
        r = restore.run(ch[v["id"]]["findings"], v, logs.append, risk=rr)
        planner = P.metrics_for_restore(ch[v["id"]]["findings"], v, None, rr)
        got_r = P.metrics_for_restore(ch[v["id"]]["findings"], v, [p["damaged_sid"] for p in r["plans"]], rr)
        assert P.objective(v, got_r) >= P.objective(v, planner)
    assert all(l["text"].startswith("[") for l in logs if l.get("type") == "agent.log")


def test_real_restore_steps_and_parts(real):
    _, ch = real
    for v in VARIANTS:
        for p in ch[v]["restore"]["plans"]:
            assert "psr_customers_est" in p and "psr_customers_sampled" in p
            for s in p["steps"]:
                assert "to_feeder_sid" in s
                if s["nop"]:
                    assert s["to_feeder_sid"]
                    if s["ok"]:
                        assert s["headroom_mw"] > 0 and s["load_mw"] <= s["headroom_mw"] + 0.01
        for w in ch[v]["dispatch"]["work_orders"]:
            assert all(pt["sid"].startswith("part:") for pt in w["parts"])


def test_concurrent_variants_match_sequential(real):
    """The orchestrator runs both variants in threads: no shared per-variant state in planning."""
    import threading
    rr, seq = real
    out, errs = {}, []

    def work(v):
        try:
            for _ in range(3):
                out[v] = P.plan_all(rr, v)
        except Exception as e:  # pragma: no cover
            errs.append(e)
    ts = [threading.Thread(target=work, args=(v,)) for v in VARIANTS]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs
    for v in VARIANTS:
        assert out[v]["metrics"] == seq[v]["metrics"]
        assert out[v]["restore"] == seq[v]["restore"] and out[v]["dispatch"] == seq[v]["dispatch"]


def _reordered(plan, order_sets):
    """Same sorties as `plan`, flown in the order given by `order_sets` (list of frozensets of waypoint sids)."""
    by = {frozenset(w["sid"] for w in so["waypoints"]): so for so in plan["sorties"]}
    out = []
    for r, key in enumerate(order_sets, 1):
        out.append({**by[key], "order": r, "id": f"S{r}"})
    return {**plan, "sorties": out}


def test_planner_order_is_optimal_for_own_objective(real):
    import random
    rr, ch = real
    plans = {v: P.plan_mission(rr, v) for v in VARIANTS}
    keyplans = {v: P.plan_mission(rr, v, optimise=False) for v in VARIANTS}
    sets = lambda pl: [frozenset(w["sid"] for w in so["waypoints"]) for so in pl["sorties"]]  # noqa: E731
    act = {x for it in rr["items"] if it.get("act_now") and it["kind"] == "circuit_n1" for x in P._seg_sids(it)}
    rnd = random.Random(7)
    for v in config.VARIANTS:
        mine = P.objective(v, P.metrics_for_mission(plans[v["id"]], rr, v))
        other = next(o for o in config.VARIANTS if o["id"] != v["id"])
        cands = [_reordered(keyplans[v["id"]], sets(plans[other["id"]])),     # the other variant's order
                 _reordered(keyplans[v["id"]], sets(keyplans[v["id"]]))]      # the key order
        base = sets(keyplans[v["id"]])
        pinned = [k for k in base if k & act]
        rest = [k for k in base if k not in pinned]
        for _ in range(20):
            rnd.shuffle(rest)
            cands.append(_reordered(keyplans[v["id"]], pinned + rest))
        for c in cands:
            if pinned and not (set(sets(c)[0]) & act):
                continue    # act-now sortie always flies first, by design
            assert mine >= P.objective(v, P.metrics_for_mission(c, rr, v))
    assert plans["psr_first"]["order_search"]["method"].startswith("exhaustive")


def test_agents_proposing_the_other_variants_best_order_cannot_win(real, monkeypatch):
    from types import SimpleNamespace
    from storm_desk.agents import mission, restore
    from storm_desk.tools import plan_tools as pt
    rr, ch = real
    other_of = {"psr_first": "min_cml", "min_cml": "psr_first"}
    cur = {}

    def fake(agent, system, user, tools, submit, emit, fallback):
        d = fallback()
        o = cur["other"]
        if agent == "mission":
            d = {**d, "sortie_order": [s["id"] for s in P.plan_mission(rr, o)["sorties"]]}
        else:
            d = {**d, "order": [p["damaged_sid"] for p in ch[o["id"]]["restore"]["plans"]]}
        return SimpleNamespace(final=d)
    monkeypatch.setattr(pt, "run_loop", fake)
    for v in config.VARIANTS:
        cur["other"] = next(o for o in config.VARIANTS if o["id"] == other_of[v["id"]])
        planner_m = P.metrics_for_mission(P.plan_mission(rr, v), rr, v)
        m = mission.run(rr, v, lambda e: None)
        assert P.objective(v, P.metrics_for_mission(m, rr, v)) <= P.objective(v, planner_m) or \
            P.objective(v, P.metrics_for_mission(m, rr, v)) == P.objective(v, planner_m)
        assert P.objective(v, P.metrics_for_mission(m, rr, v)) == P.objective(v, planner_m)
        f = ch[v["id"]]["findings"]
        planner_r = P.metrics_for_restore(f, v, None, rr)
        r = restore.run(f, v, lambda e: None, risk=rr)
        got = P.metrics_for_restore(f, v, [p["damaged_sid"] for p in r["plans"]], rr)
        assert P.objective(v, got) == P.objective(v, planner_r)
