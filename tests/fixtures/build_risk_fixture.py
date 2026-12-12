"""Builds tests/fixtures/risk_result.json from real graph spans (stand-in for Risk output).
Run: uv run python tests/fixtures/build_risk_fixture.py"""
import json
import warnings
from pathlib import Path

warnings.simplefilter("ignore")
from storm_desk import db  # noqa: E402
from storm_desk.planning import feeder_profile, span_info  # noqa: E402

# c33:73 (Bromyard), Pershore 11 kV feeders, plus overdue-vegetation / past-storm-fault spans in Herefordshire/Worcs.
rows = db.records(
    "MATCH (f:HVFeeder)-[:FED_FROM]->(p:PrimarySubstation {sid: 'pss:pershore'})-[:FED_FROM]->(:Circuit) "
    "MATCH (f)-[:HAS_SEGMENT]->(s:OverheadLineSegment) RETURN s.sid AS sid ORDER BY s.sid")
pershore = [r["sid"] for r in rows if r["sid"].endswith(("seg2", "seg4"))][:8]
veg = [r["sid"] for r in db.records(
    "MATCH (v:VegetationSurvey {status: 'overdue'})-[:ON_SEGMENT]->(s:OverheadLineSegment) "
    "WHERE s.voltage = '11kV' AND s.lat > 51.95 AND s.lon < -2.3 AND s.sid STARTS WITH 'fdr:' "
    "MATCH (f:Fault {cause: 'vegetation'})-[:ON_ASSET]->(s) RETURN DISTINCT s.sid AS sid ORDER BY sid LIMIT 8")]
storm = [r["sid"] for r in db.records(
    "MATCH (f:Fault {cause: 'storm damage'})-[:ON_ASSET]->(s:OverheadLineSegment) WHERE s.voltage = '11kV' "
    "AND s.lat > 52.0 AND s.sid STARTS WITH 'fdr:' RETURN DISTINCT s.sid AS sid ORDER BY sid LIMIT 4")]
c132 = [r["sid"] for r in db.records(
    "MATCH (s:OverheadLineSegment) WHERE s.voltage = '132kV' AND s.lon < -2.1 AND s.lat > 52.0 "
    "RETURN s.sid AS sid ORDER BY sid LIMIT 1")]
sids = ["c33:73:seg1", "c33:73:seg2", "c33:73:seg3", "c33:73:seg4"] + pershore + veg + storm + c132
sids = list(dict.fromkeys(sids))[:22]
info = span_info(sids)
items = []
for rank, sid in enumerate(sids, 1):
    i = info[sid]
    if i["parent_kind"] == "feeder":
        pr = feeder_profile(i["parent"])
        cust, psr = pr["customers"], sum(s["psr"] for s in pr["secs"])
    else:
        cust, psr = 5000, 0
    p = min(0.92, 0.12 + 0.05 * (i["hi"] or 3) + (0.2 if i["veg_status"] == "overdue" else 0)
            + 0.08 * min(i["storm_faults"] + i["tree_faults"], 3))
    gs, iis = round(cust * 0.12 * 95), round(cust * 0.9 * 1.4)
    items.append({"id": f"fx{rank}", "rank": rank, "kind": "span", "title": f"{i['name']} ({sid})", "sids": [sid],
                  "score": round(p * (cust ** 0.5), 2), "p_fail": round(p, 3), "customers": cust,
                  "psr_customers": psr, "gbp": {"gs": gs, "iis": iis, "total": gs + iis},
                  "reasons": [f"p_fail {p:.2f}", f"vegetation {i['veg_status']}", f"{i['tree_faults']} tree faults"]})
items.sort(key=lambda x: -x["score"])
for n, it in enumerate(items, 1):
    it["rank"] = n
out = {"items": items, "narrative": "Fixture built from real graph spans; not Risk output."}
Path(__file__).with_name("risk_result.json").write_text(json.dumps(out, indent=1))
print(len(items), [it["sids"][0] for it in items])
