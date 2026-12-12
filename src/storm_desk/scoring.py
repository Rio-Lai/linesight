"""Deterministic storm risk model (PLAN.md "Risk model"). Generic signals only; no asset is named in this file.

Every number the Risk agent shows comes from here. Expected values = p_fail x consequence.

Assumptions (labelled in each item's `assumptions`):
  - p_fail is a storm-day failure probability built from gust exposure and multipliers for condition, vegetation,
    past weather faults and age. It is a ranking model, not a forecast.
  - Share of affected customers off for more than 12 h (GS2 trigger) and mean outage minutes depend on the item kind.
  - GS2 amounts come from config (GBP 95 domestic, GBP 150 non-domestic); the non-domestic share is taken from the
    sampled customers behind the item (or the whole sample when too few).
  - IIS GBP per customer-minute is derived from the graph's penalised IISImpact rows.
  - Customers in the graph are a ~1 in 70 sample: `psr_customers` is the sampled count, `psr_customers_est` x70.
"""
from __future__ import annotations

import math
import threading
from collections import defaultdict
from typing import Any

from . import config
from .db import records
from .network import build_network

TODAY = "2026-12-02"
THRESHOLD = 24.0
MIN_P_N1 = 0.04  # joint probability of losing every 33 kV circuit before an item is raised
MAX_PER_LINE = 2  # diversity cap on span items per feeder in a ranking

# assumptions per item kind: (share of affected customers off > 12 h, mean minutes off)
ASSUME = {
    "span": {"share_over_12h": 0.25, "mean_minutes_off": 240},
    "circuit_n1": {"share_over_12h": 0.5, "mean_minutes_off": 480},
    "primary_asset": {"share_over_12h": 0.8, "mean_minutes_off": 720},
    # a weak underground cable section means a long repair (joint or section replacement)
    "circuit_n1_cable": {"share_over_12h": 0.65, "mean_minutes_off": 720},
}

_lock = threading.RLock()
_D: dict | None = None
_items: dict[str, dict] = {}          # last ranked candidates by id (for tools)


# --------------------------------------------------------------------------------------------- data load
def _load() -> dict:
    global _D
    with _lock:
        if _D is not None:
            return _D
        net = build_network()
        D: dict[str, Any] = {"net": net}
        D["seg"] = {s["sid"]: s for s in net["segments"]}
        D["line"] = {l["sid"]: l for l in net["lines"]}
        D["sub"] = {s["sid"]: s for s in net["substations"]}
        D["segs_by_line"] = defaultdict(list)
        for s in net["segments"]:
            D["segs_by_line"][s["line_sid"]].append(s)

        # supply tree
        D["primary_circuits"] = defaultdict(list)        # primary -> [c33 sid]
        D["circuit_bsp"] = {}
        for r in records("MATCH (p:PrimarySubstation)-[:FED_FROM]->(c:Circuit33kV)-[:FED_FROM]->(b) "
                         "RETURN p.sid AS p, c.sid AS c, b.sid AS b"):
            D["primary_circuits"][r["p"]].append(r["c"])
            D["circuit_bsp"][r["c"]] = r["b"]
        D["bsp_up"] = {}
        for r in records("MATCH (b:BulkSupplyPoint)-[:FED_FROM]->(c)-[:FED_FROM]->(g) "
                         "RETURN b.sid AS b, c.sid AS c, g.sid AS g"):
            D["bsp_up"].setdefault(r["b"], (r["c"], r["g"]))
        D["feeder_primary"] = {l["sid"]: l["from_sid"] for l in net["lines"] if l["kind"] == "hv_feeder"}
        D["primary_feeders"] = defaultdict(list)
        for f, p in D["feeder_primary"].items():
            D["primary_feeders"][p].append(f)
        D["circuit_primary"] = {c: p for p, cs in D["primary_circuits"].items() for c in cs}

        D["nop_feeders"] = {x for n in net["nops"] for x in n["connects"]}

        # secondaries (customers) per feeder and span
        sec = {}
        for r in records("MATCH (s:SecondarySubstation)-[:TEED_FROM]->(g:Segment), (s)-[:FED_FROM]->(f:HVFeeder) "
                         "RETURN s.sid AS ss, s.customers_served AS cs, g.sid AS seg, f.sid AS fdr"):
            sec[r["ss"]] = {"cs": r["cs"] or 0, "seg": r["seg"], "fdr": r["fdr"], "n": 0, "dom": 0, "psr": 0}
        tot_n = tot_dom = 0
        for r in records("MATCH (c:Customer)-[:SUPPLIED_VIA]->(:ServicePoint)-[:FED_FROM]->(:LVFeeder)"
                         "-[:FED_FROM]->(ss:SecondarySubstation) OPTIONAL MATCH (c)-[:HAS_PSR]->(p:PSRRegistration) "
                         "RETURN ss.sid AS ss, c.kind AS kind, count(c) AS n, count(p) AS psr"):
            e = sec.get(r["ss"])
            if not e:
                continue
            e["n"] += r["n"]
            e["psr"] += r["psr"]
            if r["kind"] == "domestic":
                e["dom"] += r["n"]
            tot_n += r["n"]
            tot_dom += r["n"] if r["kind"] == "domestic" else 0
        D["sec"] = sec
        D["global_nondom_share"] = (1 - tot_dom / tot_n) if tot_n else 0.15
        D["sec_by_feeder"] = defaultdict(list)
        for e in sec.values():
            D["sec_by_feeder"][e["fdr"]].append(e)

        # vegetation
        veg = defaultdict(list)
        for r in records("MATCH (v:VegetationSurvey)-[:ON_SEGMENT]->(s:Segment) RETURN s.sid AS seg, v.sid AS vsid, "
                         "v.status AS st, v.ash_dieback AS ash, v.next_cut_due AS due, v.clearance_m AS cl, "
                         "v.required_clearance_m AS req, v.species AS sp"):
            veg[r["seg"]].append(r)
        D["veg"] = veg
        # faults
        faults = defaultdict(list)
        for r in records("MATCH (f:Fault)-[:ON_ASSET]->(s:Segment) OPTIONAL MATCH (f)-[:CAUSED]->(o:Outage) "
                         "OPTIONAL MATCH (o)-[:DURING]->(w:WeatherEvent) RETURN s.sid AS seg, f.sid AS fid, "
                         "f.cause AS cause, f.code AS fcode, f.occurred_at AS at, o.customers_interrupted AS ci, "
                         "o.duration_min AS dur, w.name AS wx"):
            faults[r["seg"]].append(r)
        D["faults"] = faults
        attributed = {(r["seg"], r["fid"]) for r in records(
            "MATCH (f:Fault)-[:ATTRIBUTED_TO]->(:VegetationSurvey)-[:ON_SEGMENT]->(s:Segment) "
            "RETURN s.sid AS seg, f.sid AS fid")}
        D["veg_faults"] = {sid: [f for f in fl if f["cause"] == "vegetation" or (sid, f["fid"]) in attributed]
                           for sid, fl in faults.items()}
        # alarms on any asset
        D["alarms"] = defaultdict(list)
        D["alarm_wo"] = {}
        for r in records("MATCH (a:SensorChannel)-[:FOR_ASSET]->(x) WHERE a.alarm = true RETURN x.sid AS x, "
                         "x.name AS xname, a.sid AS asid, a.measure AS measure, a.last_value AS val, "
                         "a.threshold AS thr, a.unit AS unit, a.alarm_since AS since"):
            D["alarms"][r["x"]].append(r)

        if D["alarms"]:
            for r in records("MATCH (w:WorkOrder)-[:FOR_ASSET]->(x) WHERE x.sid IN $ids AND w.status <> 'completed' "
                             "RETURN x.sid AS x, w.code AS code, w.sid AS wsid, w.status AS st, w.kind AS kind",
                             {"ids": list(D["alarms"].keys())}):
                D["alarm_wo"].setdefault(r["x"], r)

        # primary assets: transformers, HI history, inspections
        tr = {}
        for r in records("MATCH (t:PrimaryTransformer)-[:LOCATED_AT]->(p) RETURN t.sid AS sid, t.name AS name, "
                         "t.health_index AS hi, t.hi_band AS band, t.year_installed AS yr, p.sid AS p"):
            tr[r["sid"]] = {**r, "history": []}
        for r in records("MATCH (h:HealthIndexScore)-[:FOR_ASSET]->(t:PrimaryTransformer) RETURN t.sid AS t, "
                         "h.quarter AS q, h.health_index AS hi, h.pof AS pof ORDER BY h.quarter"):
            if r["t"] in tr:
                tr[r["t"]]["history"].append(r)
        D["transformers"] = tr
        D["primary_transformers"] = defaultdict(list)
        for t in tr.values():
            D["primary_transformers"][t["p"]].append(t["sid"])
        insp = defaultdict(list)
        for r in records("MATCH (i:Inspection)-[:INSPECTED]->(x) WHERE x:PrimarySubstation OR x:PrimaryTransformer "
                         "RETURN x.sid AS x, i.sid AS isid, i.status AS st, i.scheduled AS d, i.skip_reason AS why, "
                         "i.kind AS kind"):
            insp[r["x"]].append(r)
        D["insp"] = insp

        # IIS: GBP per customer-minute from penalised impacts
        rate = records("MATCH (i:IISImpact) WHERE i.penalty_gbp > 0.0 RETURN sum(i.penalty_gbp) AS pen, "
                       "sum(i.cml_actual) AS cml")
        base = records("MATCH (p:IISPeriod) RETURN max(p.customers_base) AS b")
        pen, cml = (rate[0]["pen"], rate[0]["cml"]) if rate else (0.0, 0.0)
        cbase = (base[0]["b"] if base else None) or 771326
        D["customers_base"] = cbase
        D["iis_gbp_per_cm"] = (pen / (cml * cbase)) if cml else 0.4
        _D = D
        return D


def iis_rate() -> dict:
    D = _load()
    return {"gbp_per_customer_minute": round(D["iis_gbp_per_cm"], 4), "customers_base": D["customers_base"]}


# --------------------------------------------------------------------------------------------- span model
def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _veg_of(D, sid) -> dict | None:
    rank = {"overdue": 3, "cut_due": 2, "compliant": 1}
    vs = D["veg"].get(sid) or []
    return max(vs, key=lambda v: rank.get(v["st"], 0)) if vs else None


def _storm_faults(D, sid) -> list[dict]:
    return [f for f in D["faults"].get(sid, [])
            if f["wx"] or f["cause"] in ("storm damage", "vegetation", "lightning")]


def span_probability(D, seg: dict, gust: float) -> tuple[float, dict]:
    """(p_fail, factors). Odds model: base from gust exposure x multipliers."""
    e = _clamp((gust - THRESHOLD) / 14.0, 0.0, 1.0)
    base = (0.01 + 0.07 * e) * (0.5 if seg["voltage"] in ("33kV", "132kV") else 1.0)
    hi = seg["health_index"] if seg["health_index"] is not None else 4.0
    f = {"gust_exposure": round(e, 2), "condition": round(_clamp(math.exp(0.30 * (hi - 4.0)), 0.5, 4.0), 2)}
    v = _veg_of(D, seg["sid"])
    vm = 1.0
    if v:
        vm *= {"overdue": 1.8, "cut_due": 1.25}.get(v["st"], 1.0)
        if v["ash"]:
            vm *= 1.4
        if v["cl"] is not None and v["req"] is not None and v["cl"] < v["req"]:
            vm *= 1.2
    vf = D["veg_faults"].get(seg["sid"], [])
    recur = 1.0
    if vf and v and v["st"] == "overdue":
        recur = 2.5          # tree fault already happened here and the survey is still overdue
    elif vf and v and v["st"] == "cut_due":
        recur = 1.3
    f["vegetation"] = round(vm, 2)
    f["veg_recurrence"] = recur
    sf = _storm_faults(D, seg["sid"])
    other = len(D["faults"].get(seg["sid"], [])) - len(sf)
    f["history"] = round(min(3.5, 1 + 0.8 * len(sf)) * (1 + 0.1 * min(other, 3)), 2)
    age = max(0, int(TODAY[:4]) - (seg["year_installed"] or 2000))
    wood = 1.1 if "wood" in (seg["construction"] or "").lower() else 1.0
    f["age_construction"] = round(min(1.6, 1 + 0.012 * max(0, age - 35)) * wood, 2)
    odds = base / (1 - base)
    for k in ("condition", "vegetation", "veg_recurrence", "history", "age_construction"):
        odds *= f[k]
    p = min(0.85, odds / (1 + odds))
    return round(p, 4), f


def _beyond(D, seg: dict) -> dict:
    """Customers downstream of an 11 kV span: secondaries teed at or beyond this seq, scaled to feeder total."""
    line = D["line"].get(seg["line_sid"])
    secs = D["sec_by_feeder"].get(seg["line_sid"], [])
    total = line["customers_served"] or 0
    seqs = {s["sid"]: s["seq"] for s in D["segs_by_line"].get(seg["line_sid"], [])}
    tot_cs = sum(e["cs"] for e in secs)
    after = [e for e in secs if seqs.get(e["seg"], 0) >= (seg["seq"] or 0)]
    if tot_cs > 0:
        frac = sum(e["cs"] for e in after) / tot_cs
    else:
        n = max(len(seqs), 1)
        frac = (n - (seg["seq"] or 1) + 1) / n
    n_s, dom, psr = (sum(e[k] for e in after) for k in ("n", "dom", "psr"))
    return {"customers": int(round(total * frac)), "sample_n": n_s, "sample_dom": dom, "psr": psr,
            "feeder_customers": total, "secondaries": len(after)}


def _money(D, p: float, customers: float, sample_n: int, sample_dom: int, kind: str,
           share_over_12h: float | None = None, minutes_off: float | None = None) -> dict:
    a = dict(ASSUME[kind])
    if share_over_12h is not None:
        a["share_over_12h"] = round(share_over_12h, 2)
    if minutes_off is not None:
        a["mean_minutes_off"] = minutes_off
    nd = (1 - sample_dom / sample_n) if sample_n >= 5 else D["global_nondom_share"]
    per = (1 - nd) * config.GS2_DOMESTIC_GBP + nd * config.GS2_NON_DOMESTIC_GBP
    gs = p * customers * a["share_over_12h"] * per
    cm = customers * a["mean_minutes_off"]
    iis = p * cm * D["iis_gbp_per_cm"]
    return {"gs": round(gs), "iis": round(iis), "total": round(gs + iis),
            "cml_expected": round(p * cm / D["customers_base"], 4), "non_domestic_share": round(nd, 3)}


REMOTE_MIN, MANUAL_MIN, LONG_MIN = 60, 180, 900
KW_PER_CUSTOMER = 1.5


def restorability(D, feeder: str) -> dict:
    """Can this feeder be back-fed through a NOP to another primary with enough headroom?"""
    if "nop_by" not in D:
        nb = defaultdict(list)
        for n in D["net"]["nops"]:
            for x in n["connects"]:
                for y in n["connects"]:
                    if x != y:
                        nb[x].append((n["code"], n["remote_controlled"], y))
        D["nop_by"] = nb
    line = D["line"][feeder]
    cust = line["customers_served"] or 0
    load = cust * KW_PER_CUSTOMER / 1000.0
    own = D["feeder_primary"].get(feeder)
    best, partners = None, []
    for code, remote, other in D["nop_by"].get(feeder, []):
        pp = D["feeder_primary"].get(other)
        if not pp or pp == own:
            continue
        hr = D["sub"].get(pp, {}).get("headroom_mw")
        ok = hr is not None and hr >= load
        partners.append({"primary": pp, "nop": code, "remote": remote, "headroom_mw": hr, "ok": ok})
        if ok and (best is None or (remote and not best["remote"])):
            best = partners[-1]
    minutes = LONG_MIN if best is None else (REMOTE_MIN if best["remote"] else MANUAL_MIN)
    return {"feeder": feeder, "customers": cust, "restorable": best is not None, "minutes": minutes,
            "partners": partners, "best": best}


def _primary_restorability(D, feeders: list[str], long_min: int = LONG_MIN) -> dict:
    rs = [restorability(D, f) for f in feeders]
    for r in rs:
        if not r["restorable"]:
            r["minutes"] = long_min
    tot = sum(r["customers"] for r in rs) or 1
    share_long = sum(r["customers"] for r in rs if not r["restorable"]) / tot
    minutes = sum(r["customers"] * r["minutes"] for r in rs) / tot
    radial = [r for r in rs if not r["partners"]]
    short = [r for r in rs if r["partners"] and not r["restorable"]]
    bad = sorted({p["primary"] for r in short for p in r["partners"] if not p["ok"]})
    txt = (f"{len(radial)} of {len(rs)} feeder{'s' if len(rs) != 1 else ''} radial "
           "(no normally-open point to another primary)")
    if short:
        names = ", ".join(D["sub"][b]["name"].replace(" primary", "") + f" ({D['sub'][b]['headroom_mw']:+.1f} MW)" for b in bad[:3])
        txt += f"; {len(short)} more {'has' if len(short) == 1 else 'have'} back-feed partners without enough headroom: {names}"
    ok = [r for r in rs if r["restorable"]]
    txt += f"; {len(ok)} can be back-fed in about {round(sum(r['minutes'] for r in ok)/len(ok)) if ok else 0} min."
    return {"share_long": share_long, "minutes": minutes, "text": txt}


def _fmt_int(n) -> str:
    return f"{int(round(n)):,}"


def _score(total: float, p: float, psr_est: float) -> float:
    return round(total + 1200.0 * p * psr_est)


# --------------------------------------------------------------------------------------------- path helpers
def _node(D, sid: str) -> dict:
    if sid in D["seg"]:
        s = D["seg"][sid]
        return {"sid": sid, "label": "OverheadLineSegment" if s["type"] == "ohl" else "CableSegment", "name": s["name"]}
    if sid in D["line"]:
        l = D["line"][sid]
        return {"sid": sid, "label": {"hv_feeder": "HVFeeder", "c33": "Circuit33kV", "c132": "Circuit132kV"}[l["kind"]],
                "name": l["name"]}
    if sid in D["sub"]:
        s = D["sub"][sid]
        return {"sid": sid, "label": {"gsp": "GridSupplyPoint", "bsp": "BulkSupplyPoint", "primary": "PrimarySubstation"}[s["kind"]],
                "name": s["name"]}
    if sid in D["transformers"]:
        return {"sid": sid, "label": "PrimaryTransformer", "name": D["transformers"][sid]["name"]}
    return {"sid": sid, "label": "Node", "name": sid}


def _chain(D, sids: list[str]) -> tuple[list[dict], list[str]]:
    """Path nodes and edge strings for a chain listed from the asset outwards (supply direction, FED_FROM)."""
    nodes = [_node(D, s) for s in sids]
    edges = []
    for a, b in zip(sids, sids[1:]):
        if a in D["seg"] and b == D["seg"][a]["line_sid"]:
            edges.append(f"{b} -HAS_SEGMENT-> {a}")
        elif a in D["transformers"]:
            edges.append(f"{a} -LOCATED_AT-> {b}")
        else:
            edges.append(f"{a} -FED_FROM-> {b}")
    return nodes, edges


def _upstream_of_primary(D, primary: str) -> list[str]:
    out = []
    for c in D["primary_circuits"].get(primary, [])[:1]:
        out.append(c)
        b = D["circuit_bsp"].get(c)
        if b:
            out.append(b)
            up = D["bsp_up"].get(b)
            if up:
                out += [up[0], up[1]]
    return out


def trace(sid: str) -> dict:
    """Graph path from any span/feeder/circuit/primary/transformer outwards to the GSP, with customer summary."""
    D = _load()
    chain = [sid]
    cust = None
    if sid in D["seg"]:
        line = D["seg"][sid]["line_sid"]
        chain.append(line)
        sid_line = line
    else:
        sid_line = sid
    if sid_line in D["feeder_primary"]:
        p = D["feeder_primary"][sid_line]
        chain += [p] + _upstream_of_primary(D, p)
        b = _beyond(D, D["seg"][sid]) if sid in D["seg"] else None
        cust = (b["customers"], b["psr"]) if b else (D["line"][sid_line]["customers_served"], None)
    elif sid in D["transformers"]:
        p = D["transformers"][sid]["p"]
        chain += [p] + _upstream_of_primary(D, p)
        cust = (D["sub"].get(p, {}).get("customers_served"), None)
    elif sid in D["sub"] and D["sub"][sid]["kind"] == "primary":
        chain += _upstream_of_primary(D, sid)
        cust = (D["sub"][sid]["customers_served"], None)
    elif sid_line in D["circuit_primary"]:
        p = D["circuit_primary"][sid_line]
        chain += [p]
        b = D["circuit_bsp"].get(sid_line)
        if b:
            chain.append(b)
            up = D["bsp_up"].get(b)
            if up:
                chain += list(up)
        cust = (D["sub"].get(p, {}).get("customers_served"), None)
    nodes, edges = _chain(D, chain)
    if cust and cust[0]:
        txt = f"{_fmt_int(cust[0])} customers" + (f", {cust[1]} PSR (sample)" if cust[1] is not None else "")
        nodes.append({"sid": f"cust:{sid}", "label": "Customers", "name": txt})
        edges.append(f"{sid} -SUPPLIES-> cust:{sid}")
    return {"path": nodes, "path_edges": edges}


# --------------------------------------------------------------------------------------------- item builders
def _span_item(D, seg: dict, gust: float, t_hit: float | None) -> dict | None:
    line = D["line"].get(seg["line_sid"])
    if not line or line["kind"] != "hv_feeder":
        return None
    p, factors = span_probability(D, seg, gust)
    b = _beyond(D, seg)
    cust = b["customers"]
    psr_est = min(b["psr"] * config.SAMPLE_SCALE, cust)   # an estimate cannot exceed the customers it belongs to
    rf = restorability(D, line["sid"])
    money = _money(D, p, cust, b["sample_n"], b["sample_dom"], "span",
                   share_over_12h=0.0 if rf["restorable"] else 1.0, minutes_off=rf["minutes"])
    v = _veg_of(D, seg["sid"])
    sf = _storm_faults(D, seg["sid"])
    reasons = [f"Peak gust about {gust:.0f} m/s at this span (damage threshold {THRESHOLD:.0f} m/s)."]
    hi = seg["health_index"]
    if hi is not None:
        reasons.append(f"Health index {hi:.1f} ({seg['hi_band']}); built {seg['year_installed']}, {seg['construction']}.")
    if v and v["st"] == "overdue":
        reasons.append(f"Vegetation survey overdue (clearance {v['cl']} m against {v['req']} m required; "
                       f"cut was due {v['due']})" + ("; ash dieback recorded." if v["ash"] else "."))
    elif v and v["st"] == "cut_due":
        reasons.append(f"Vegetation cut due {v['due']} (clearance {v['cl']} m against {v['req']} m)"
                       + ("; ash dieback recorded." if v["ash"] else "."))
    elif v and v["ash"]:
        reasons.append("Ash dieback recorded in the vegetation survey.")
    vf = D["veg_faults"].get(seg["sid"], [])
    if vf and v and v["st"] in ("overdue", "cut_due"):
        lf = max(vf, key=lambda f: str(f["at"]))
        reasons.append(f"Tree fault here on {str(lf['at'])[:10]} ({lf['fcode'] or lf['fid']}); survey still "
                       f"{v['st'].replace('_', ' ')} (next cut {'was ' if v['st'] == 'overdue' else ''}due {v['due']}).")
    if sf:
        desc = ", ".join(f"{f['cause']} {str(f['at'])[:10]}" + (f" ({f['wx']})" if f["wx"] else "") for f in
                         sorted(sf, key=lambda f: str(f["at"]))[:3])
        reasons.append(f"{len(sf)} past storm/vegetation fault{'s' if len(sf) > 1 else ''} on this span: {desc}.")
    reasons.append(f"Feeder {line['sid']} ({line['name']}) serves {_fmt_int(b['feeder_customers'])} customers; "
                   f"about {_fmt_int(cust)} lose supply if this span fails, {b['psr']} PSR in the sample "
                   f"(about {_fmt_int(psr_est)} estimated at x{config.SAMPLE_SCALE}).")
    reasons.append("Restorability: " + (f"can be back-fed from {rf['best']['primary']} via {rf['best']['nop']} "
                   f"({'remote' if rf['best']['remote'] else 'manual'}, about {rf['minutes']} min)." if rf["restorable"]
                   else "no back-feed with enough headroom, so a long outage (over 12 h) is assumed."))
    sids = [seg["sid"]]
    nodes, edges = trace(seg["sid"]).values()
    return {"id": seg["sid"], "kind": "span", "title": f"{seg['name']} ({seg['code']})", "sids": sids,
            "score": _score(money["total"], p, psr_est), "p_fail": p, "customers": cust,
            "psr_customers": b["psr"], "psr_customers_est": int(psr_est),
            "gbp": {"gs": money["gs"], "iis": money["iis"], "total": money["total"]},
            "cml_expected": money["cml_expected"], "reasons": reasons, "path": nodes, "path_edges": edges,
            "lat": seg["lat"], "lon": seg["lon"], "gust_ms": round(gust, 1), "t_hit": t_hit,
            "signals": {"not_restorable": not rf["restorable"], "veg_status": v["st"] if v else None, "ash_dieback": bool(v and v["ash"]),
                        "storm_faults": len(sf), "veg_recurrence": len(vf) > 0 and bool(v) and v["st"] in ("overdue", "cut_due"), "health_index": hi, "factors": factors,
                        "feeder": line["sid"], "primary": D["feeder_primary"].get(line["sid"])},
            "assumptions": ASSUME["span"], "psr_scaling_note": f"PSR estimate = sample count x {config.SAMPLE_SCALE}"}


def _weak_sections(D, circuit: str) -> list[dict]:
    """Sections of a circuit that are alarmed or end of life (HI5)."""
    out = []
    for s in D["segs_by_line"].get(circuit, []):
        al = D["alarms"].get(s["sid"], [])
        if al or s["hi_band"] == "HI5" or (s["type"] == "cable" and s["hi_band"] == "HI4"):
            out.append({"seg": s, "alarms": al})
    return out


def _weak_p(w: dict) -> float:
    """Condition-driven chance an underground/weak section fails during the event."""
    if w["alarms"]:
        a = w["alarms"][0]
        ratio = (a["val"] / a["thr"]) if a["val"] and a["thr"] else 1.0
        return min(0.9, 0.55 * max(ratio, 1.0))  # deeper over the threshold, closer to failure
    return {"HI5": 0.08, "HI4": 0.03}.get(w["seg"]["hi_band"], 0.0)


def _circuit_state(D, circuit: str, gmap: dict[str, tuple[float, float | None]]) -> dict:
    spans = [s for s in D["segs_by_line"].get(circuit, []) if s["sid"] in gmap and s["type"] == "ohl"]
    ps = [span_probability(D, s, gmap[s["sid"]][0])[0] for s in spans]
    weak = _weak_sections(D, circuit)
    pw = [_weak_p(w) for w in weak]
    surv = 1.0
    for x in ps + pw:
        surv *= (1 - x)
    return {"circuit": circuit, "spans": spans, "p_spans": ps, "weak": weak, "p_fail": 1 - surv,
            "max_gust": max([gmap[s["sid"]][0] for s in spans], default=0.0)}


def _n1_item(D, primary: str, gmap) -> dict | None:
    circuits = D["primary_circuits"].get(primary, [])
    prim = D["sub"].get(primary)
    if not circuits or not prim:
        return None
    st = [_circuit_state(D, c, gmap) for c in circuits]
    exposed = [s for s in st if s["spans"]]
    if not exposed:
        return None
    single = len(circuits) == 1
    p = 1.0
    for s in st:
        p *= s["p_fail"]
    p = round(p, 4)
    if p < MIN_P_N1:
        return None
    cust = prim["customers_served"] or 0
    feeders = D["primary_feeders"].get(primary, [])
    sec = [e for f in feeders for e in D["sec_by_feeder"].get(f, [])]
    n_s, dom, psr = (sum(e[k] for e in sec) for k in ("n", "dom", "psr"))
    psr_est = min(psr * config.SAMPLE_SCALE, cust)
    cable_weak = any(w["seg"]["type"] == "cable" for x in st for w in x["weak"])
    # an underground section needs a joint or section replacement: a longer repair than overhead
    rest = _primary_restorability(D, feeders, 1200 if cable_weak else LONG_MIN)
    akind = "circuit_n1_cable" if cable_weak else "circuit_n1"
    money = _money(D, p, cust, n_s, dom, akind, share_over_12h=rest["share_long"], minutes_off=rest["minutes"])
    reasons = []
    for s in st:
        c = D["line"][s["circuit"]]
        if s["spans"]:
            reasons.append(f"Circuit {c['sid']} ({c['name']}) has {len(s['spans'])} overhead span"
                           f"{'s' if len(s['spans']) > 1 else ''} in the storm path (peak gust {s['max_gust']:.0f} m/s).")
    for s in st:
        for w in s["weak"]:
            seg = w["seg"]
            c = D["line"][s["circuit"]]
            if w["alarms"]:
                a = w["alarms"][0]
                reasons.append(f"Section {seg['name']} ({seg['sid']}, {seg['type']}) on {c['sid']} has a {a['measure']} alarm: "
                               f"{_alarm_vals(a)} since {a['since']}; health index "
                               f"{seg['health_index']:.1f} ({seg['hi_band']}).")
            else:
                reasons.append(f"Section {seg['name']} ({seg['sid']}) on {c['sid']} is end of life: health index "
                               f"{seg['health_index']:.1f} ({seg['hi_band']}).")
    if single:
        reasons.append(f"{prim['name']} ({primary}) hangs off a single 33 kV circuit, so there is no second path (N-1 not met).")
    else:
        reasons.append(f"N-1 is compromised: the other circuit is also exposed or weak, so {prim['name']} ({primary}) "
                       f"could lose its whole 33 kV supply.")
    reasons.append("Restorability: " + rest["text"])
    reasons.append(f"Consequence: whole primary, {_fmt_int(cust)} customers on {len(feeders)} 11 kV feeders, {psr} PSR in the "
                   f"sample (about {_fmt_int(psr_est)} estimated at x{config.SAMPLE_SCALE}).")
    cs = [s["circuit"] for s in st]
    sids = [primary] + cs + [s["seg"]["sid"] for x in st for s in x["weak"]] + \
        [s["sid"] for x in exposed for s in x["spans"][:6]]
    chain = [primary] + _upstream_of_primary(D, primary)
    nodes, edges = _chain(D, chain)
    for c in cs[1:]:
        nodes.insert(2, _node(D, c))
        edges.append(f"{primary} -FED_FROM-> {c}")
    for x in st:
        for w in x["weak"]:
            nodes.append(_node(D, w["seg"]["sid"]))
            edges.append(f"{x['circuit']} -HAS_SEGMENT-> {w['seg']['sid']}")
    nodes.append({"sid": f"cust:{primary}", "label": "Customers",
                  "name": f"{_fmt_int(cust)} customers, {psr} PSR (sample)"})
    edges.append(f"{primary} -SUPPLIES-> cust:{primary}")
    names = " / ".join(D["line"][c]["name"] for c in cs)
    return {"id": f"n1:{primary}", "kind": "circuit_n1",
            "title": f"{prim['name']}: 33 kV supply (N-1) at risk ({names})", "sids": list(dict.fromkeys(sids)),
            "score": _score(money["total"], p, psr_est), "p_fail": p, "customers": cust, "psr_customers": psr,
            "psr_customers_est": int(psr_est),
            "gbp": {"gs": money["gs"], "iis": money["iis"], "total": money["total"]},
            "cml_expected": money["cml_expected"], "reasons": reasons, "path": nodes, "path_edges": edges,
            "lat": prim["lat"], "lon": prim["lon"],
            "gust_ms": round(max(x["max_gust"] for x in st), 1), "t_hit": None,
            "signals": {"not_restorable": round(rest["share_long"], 2), "primary": primary, "circuits": cs, "single_circuit": single,
                        "alarmed_sections": [w["seg"]["sid"] for x in st for w in x["weak"] if w["alarms"]],
                        "hi5_sections": [w["seg"]["sid"] for x in st for w in x["weak"] if w["seg"]["hi_band"] == "HI5"]},
            "assumptions": {"share_over_12h": round(rest["share_long"], 2), "mean_minutes_off": round(rest["minutes"]), "note": "back-feed: remote NOP 60 min, manual 180 min, not restorable 900 min (1200 if an underground section failed)"}, "psr_scaling_note": f"PSR estimate = sample count x {config.SAMPLE_SCALE}"}


def transformer_evidence(D, tsid: str) -> dict:
    t = D["transformers"][tsid]
    hist = t["history"]
    skipped = [i for i in D["insp"].get(t["p"], []) + D["insp"].get(tsid, [])
               if i["st"] == "skipped" and str(i["d"]) >= "2025-12-02"]
    rising = bool(hist) and len(hist) >= 2 and (hist[-1]["hi"] - hist[max(0, len(hist) - 5)]["hi"]) >= 2.0
    alarms = D["alarms"].get(tsid, [])
    return {"t": t, "hi5": t["band"] == "HI5", "alarms": alarms, "rising": rising, "skipped": skipped,
            "pof": hist[-1]["pof"] if hist else None,
            "signals": (2 if t["band"] == "HI5" else 0) + (2 if alarms else 0) + (1 if rising else 0) +
                       min(len(skipped), 3)}


def _asset_item(D, primary: str, tsid: str, gmap) -> dict | None:
    prim = D["sub"].get(primary)
    feeders = D["primary_feeders"].get(primary, [])
    spans = [s for f in feeders for s in D["segs_by_line"].get(f, []) if s["sid"] in gmap]
    spans += [s for c in D["primary_circuits"].get(primary, []) for s in D["segs_by_line"].get(c, []) if s["sid"] in gmap]
    if not prim or not spans:
        return None
    ev = transformer_evidence(D, tsid)
    own = (2 if ev["hi5"] else 0) + (2 if ev["alarms"] else 0) + (1 if ev["rising"] else 0)
    if own < 1 or ev["signals"] < 3:
        return None
    t = ev["t"]
    gmax = max(gmap[s["sid"]][0] for s in spans)
    e = _clamp((gmax - THRESHOLD) / 14.0, 0.0, 1.0)
    pof = ev["pof"] if ev["pof"] is not None else 0.05
    p = 0.45 * pof * (0.6 + 0.8 * e) * (1 + 0.1 * min(len(ev["skipped"]), 4)) + (0.06 if ev["alarms"] else 0)
    p = round(min(0.5, p), 4)
    others = [D["transformers"][o] for o in D["primary_transformers"].get(primary, []) if o != tsid]
    frac = 1.0 if not others or any(o["band"] in ("HI4", "HI5") for o in others) else 0.5
    cust = int(round((prim["customers_served"] or 0) * frac))
    sec = [e2 for f in feeders for e2 in D["sec_by_feeder"].get(f, [])]
    n_s, dom, psr = (sum(e2[k] for e2 in sec) for k in ("n", "dom", "psr"))
    psr_c = int(round(psr * frac))
    psr_est = min(psr_c * config.SAMPLE_SCALE, cust)
    money = _money(D, p, cust, n_s, dom, "primary_asset")
    reasons = []
    if ev["hi5"]:
        reasons.append(f"{t['name']} ({tsid}) is end of life: health index {t['hi']:.1f} ({t['band']}), installed {t['yr']}.")
    else:
        reasons.append(f"{t['name']} ({tsid}) health index {t['hi']:.1f} ({t['band']}), installed {t['yr']}.")
    for a in ev["alarms"]:
        reasons.append(f"Sensor alarm: {a['measure']} {_alarm_vals(a)}"
                       + (f" since {a['since']}" if a["since"] else "") + ".")
    h = ev["t"]["history"]
    if ev["rising"]:
        reasons.append(f"Health index rising: {h[0]['hi']:.1f} ({h[0]['q']}) to {h[-1]['hi']:.1f} ({h[-1]['q']}); "
                       f"probability of failure {h[-1]['pof']:.2f}.")
    if ev["skipped"]:
        why = "; ".join(dict.fromkeys(str(i["why"]) for i in ev["skipped"] if i["why"]))
        reasons.append(f"{len(ev['skipped'])} inspection{'s' if len(ev['skipped']) > 1 else ''} at {primary} skipped "
                       f"since Dec 2025 ({why}).")
    reasons.append(f"{prim['name']} feeders have {len(spans)} spans in the storm path (peak gust {gmax:.0f} m/s); "
                   f"it serves {_fmt_int(prim['customers_served'] or 0)} customers"
                   + (f" ({'single transformer' if not others else 'its twin transformer cannot carry the full load' if frac == 1.0 else 'half the load on this transformer'})."))
    reasons.append(f"Consequence used: {_fmt_int(cust)} customers, {psr_c} PSR in the sample "
                   f"(about {_fmt_int(psr_est)} estimated at x{config.SAMPLE_SCALE}).")
    chain = [tsid, primary] + _upstream_of_primary(D, primary)
    nodes, edges = _chain(D, chain)
    nodes.append({"sid": f"cust:{primary}", "label": "Customers",
                  "name": f"{_fmt_int(cust)} customers, {psr_c} PSR (sample)"})
    edges.append(f"{primary} -SUPPLIES-> cust:{primary}")
    return {"id": f"asset:{tsid}", "kind": "primary_asset",
            "title": f"{t['name']} at {prim['name']}: {t['band']} transformer in the storm path",
            "sids": [tsid, primary], "score": _score(money["total"], p, psr_est), "p_fail": p, "customers": cust,
            "psr_customers": psr_c, "psr_customers_est": int(psr_est),
            "gbp": {"gs": money["gs"], "iis": money["iis"], "total": money["total"]},
            "cml_expected": money["cml_expected"], "reasons": reasons, "path": nodes, "path_edges": edges,
            "lat": prim["lat"], "lon": prim["lon"], "gust_ms": round(gmax, 1), "t_hit": None,
            "signals": {"primary": primary, "transformer": tsid, "hi_band": t["band"], "alarm": bool(ev["alarms"]),
                        "rising": ev["rising"], "skipped_inspections": len(ev["skipped"])},
            "assumptions": ASSUME["primary_asset"], "psr_scaling_note": f"PSR estimate = sample count x {config.SAMPLE_SCALE}"}


# --------------------------------------------------------------------------------------------- public API
def _gmap(watch_result: dict) -> dict[str, tuple[float, float | None]]:
    return {s["sid"]: (float(s.get("gust_ms", THRESHOLD)), s.get("t_hit")) for s in watch_result.get("segments", [])}


def _alarm_vals(a: dict) -> str:
    """'4,100 pC against a threshold of 2,500 pC'."""
    u = f" {a['unit']}" if a.get("unit") else ""
    return f"{a['val']:,g}{u} against a threshold of {a['thr']:,g}{u}"


def sup(text: str) -> str:
    """Typographic units for display."""
    return text.replace("mm2", "mm\u00b2").replace(" in2", " in\u00b2")


def _wo_text(D, sid: str) -> str:
    w = D["alarm_wo"].get(sid)
    return f" Open work order {w['code'] or w['wsid']} is {w['st']}." if w else ""


def _flag(D, it: dict) -> None:
    sg = it["signals"]
    flags: list[str] = []
    action = ""
    if it["kind"] == "span":
        sid = it["id"]
        if D["alarms"].get(sid):
            flags.append("alarm")
        if D["seg"][sid]["hi_band"] == "HI5":
            flags.append("hi5")
        if sg.get("not_restorable"):
            flags.append("radial")
    elif it["kind"] == "circuit_n1":
        if sg["alarmed_sections"]:
            flags.append("alarm")
            sec = sg["alarmed_sections"][0]
            action = ("Keep the healthy circuit in service: defer planned outages on it; expedite the open work order "
                      f"on the alarmed section {sec}." + _wo_text(D, sec))
        if sg["hi5_sections"]:
            flags.append("hi5")
        if sg["single_circuit"]:
            flags.append("single_circuit")
        if sg.get("not_restorable", 0) >= 0.5:
            flags.append("radial")
    else:
        t = sg["transformer"]
        if sg["alarm"]:
            flags.append("alarm")
            sk = sg["skipped_inspections"]
            action = ("Book an urgent condition inspection and oil sample" +
                      (f"; {sk} inspection{'s' if sk != 1 else ''} at the site {'were' if sk != 1 else 'was'} skipped." if sk else ".") + _wo_text(D, t))
        if sg["hi_band"] == "HI5":
            flags.append("hi5")
    it["flags"] = flags
    it["act_now"] = "alarm" in flags
    if it["act_now"] and not action:
        action = "Investigate the alarm and expedite the open work order." + _wo_text(D, it["id"])
    it["action"] = action if it["act_now"] else ""


def all_candidates(watch_result: dict) -> list[dict]:
    """Every scored item (spans, circuit N-1, primary assets), unsorted-capped, best first."""
    D = _load()
    gmap = _gmap(watch_result)
    items: list[dict] = []
    for sid, (g, t) in gmap.items():
        seg = D["seg"].get(sid)
        if seg and seg["type"] == "ohl":
            it = _span_item(D, seg, g, t)
            if it:
                items.append(it)
    primaries = set()
    for sid in gmap:
        seg = D["seg"].get(sid)
        if not seg:
            continue
        ln = seg["line_sid"]
        p = D["feeder_primary"].get(ln) or D["circuit_primary"].get(ln)
        if p:
            primaries.add(p)
    for p in sorted(primaries):
        it = _n1_item(D, p, gmap)
        if it:
            items.append(it)
        for t in D["primary_transformers"].get(p, []):
            it = _asset_item(D, p, t, gmap)
            if it:
                items.append(it)
    for it in items:
        _flag(D, it)
        it["reasons"] = [sup(r) for r in it["reasons"]]
        it["title"] = sup(it["title"])
        it["action"] = sup(it.get("action") or "")
    items.sort(key=lambda i: -i["score"])
    return items


def rank_candidates(watch_result: dict, top: int = 40) -> list[dict]:
    """Ranked, diversified candidate items (rank 1..n). Caches them for the agent tools."""
    items = all_candidates(watch_result)
    per_line: dict[str, int] = defaultdict(int)
    out = []
    for it in items:
        if it["kind"] == "span":
            ln = it["signals"]["feeder"]
            if per_line[ln] >= MAX_PER_LINE:
                continue
            per_line[ln] += 1
        out.append(it)
        if len(out) >= top:
            break
    for i, it in enumerate(out, 1):
        it["rank"] = i
    with _lock:
        _items.clear()
        _items.update({it["id"]: it for it in items})
        for it in out:
            _items[it["id"]] = it
    return out


def get_item(item_id: str) -> dict | None:
    return _items.get(item_id)


def summarise(item: dict) -> dict:
    """Compact view for model-facing tool results."""
    return {"id": item["id"], "rank": item.get("rank"), "kind": item["kind"], "title": item["title"],
            "score": item["score"], "p_fail": item["p_fail"], "customers": item["customers"],
            "psr_customers": item["psr_customers"], "gbp_total": item["gbp"]["total"],
            "gust_ms": item.get("gust_ms"), "reasons": item["reasons"][:4]}


# --------------------------------------------------------------------------------------------- evidence for tools
def span_evidence(sid: str) -> dict:
    D = _load()
    seg = D["seg"].get(sid)
    if not seg:
        return {"error": f"unknown segment {sid}"}
    cy = ("MATCH (h:HealthIndexScore)-[:FOR_ASSET]->(s:Segment {sid: $sid}) "
          "RETURN h.quarter AS quarter, h.health_index AS hi, h.pof AS pof ORDER BY h.quarter")
    hist = records(cy, {"sid": sid})
    line = D["line"].get(seg["line_sid"], {})
    b = _beyond(D, seg) if line.get("kind") == "hv_feeder" else None
    return {"_cypher": cy.replace("$sid", f"'{sid}'"),
            "segment": {k: seg[k] for k in ("sid", "name", "code", "type", "voltage", "seq", "health_index", "hi_band",
                                            "year_installed", "construction", "length_km")},
            "line": {"sid": line.get("sid"), "name": line.get("name"), "customers_served": line.get("customers_served")},
            "health_history": hist[-8:],
            "vegetation": [{"status": v["st"], "ash_dieback": v["ash"], "next_cut_due": v["due"],
                            "clearance_m": v["cl"], "required_m": v["req"], "species": v["sp"]} for v in D["veg"].get(sid, [])],
            "past_faults": [{"cause": f["cause"], "at": f["at"], "weather_event": f["wx"],
                             "customers_interrupted": f["ci"]} for f in sorted(D["faults"].get(sid, []), key=lambda f: str(f["at"]))],
            "alarms": [{"measure": a["measure"], "value": a["val"], "threshold": a["thr"], "since": a["since"]}
                       for a in D["alarms"].get(sid, [])],
            "downstream": b, "psr_note": f"PSR counts are a sample; multiply by {config.SAMPLE_SCALE} for an estimate",
            **trace(sid)}


def _resolve_primary(D, x: str) -> str:
    x = (x or "").strip()
    if x in D["sub"]:
        return x
    low = x.lower().replace(" primary", "").replace(" ", "_")
    for cand in (f"pss:{low}", low):
        if cand in D["sub"]:
            return cand
    for sid, sub in D["sub"].items():
        if sub["kind"] == "primary" and sub["name"].lower().replace(" primary", "") == x.lower().replace(" primary", ""):
            return sid
    if x in D["transformers"]:
        return D["transformers"][x]["p"]
    return x


def primary_n1(primary: str, watch_result: dict) -> dict:
    D = _load()
    primary = _resolve_primary(D, primary)
    if primary not in D["primary_circuits"]:
        return {"error": f"{primary} is not a primary substation with 33 kV circuits"}
    gmap = _gmap(watch_result)
    out = []
    for c in D["primary_circuits"][primary]:
        st = _circuit_state(D, c, gmap)
        out.append({"circuit": c, "name": D["line"][c]["name"], "spans_total": len(D["segs_by_line"][c]),
                    "spans_in_path": len(st["spans"]), "max_gust_ms": round(st["max_gust"], 1),
                    "p_fail": round(st["p_fail"], 3),
                    "sections": [{"sid": s["sid"], "type": s["type"], "health_index": s["health_index"], "hi_band": s["hi_band"],
                                  "alarm": [{"measure": a["measure"], "value": a["val"], "threshold": a["thr"], "since": a["since"]}
                                            for a in D["alarms"].get(s["sid"], [])]} for s in D["segs_by_line"][c]]})
    p = D["sub"][primary]
    it = _n1_item(D, primary, gmap)
    return {"primary": primary, "name": p["name"], "customers_served": p["customers_served"],
            "feeders": len(D["primary_feeders"].get(primary, [])), "circuits": out,
            "n1_compromised": bool(it), "candidate_id": it["id"] if it else None}


def primary_assets(primary: str) -> dict:
    D = _load()
    primary = _resolve_primary(D, primary)
    p = D["sub"].get(primary)
    if not p:
        return {"error": f"unknown substation {primary}"}
    ts = []
    for t in D["primary_transformers"].get(primary, []):
        ev = transformer_evidence(D, t)
        ts.append({"sid": t, "name": ev["t"]["name"], "hi": ev["t"]["hi"], "band": ev["t"]["band"], "year": ev["t"]["yr"],
                   "alarms": [{"measure": a["measure"], "value": a["val"], "threshold": a["thr"], "since": a["since"]} for a in ev["alarms"]],
                   "hi_trend": [(h["q"], h["hi"]) for h in ev["t"]["history"]][-6:], "latest_pof": ev["pof"],
                   "skipped_inspections_since_dec_2025": [{"on": i["d"], "reason": i["why"]} for i in ev["skipped"]],
                   "signal_score": ev["signals"]})
    insp = sorted(D["insp"].get(primary, []), key=lambda i: str(i["d"]))[-6:]
    return {"primary": primary, "name": p["name"], "customers_served": p["customers_served"],
            "headroom_mw": p["headroom_mw"], "transformers": ts,
            "site_inspections": [{"on": i["d"], "status": i["st"], "reason": i["why"]} for i in insp]}


def line_summary(sid: str) -> dict:
    D = _load()
    return D["line"].get(sid) or {}
