"""Deterministic planning cores: mission (hubs, sorties, energy, sensors), simulated findings, restore, dispatch.

No LLM here. The agents call these through tools/plan_tools.py and may only re-order or re-assign within what
these functions validate. Every number in the payloads comes from this module or from the graph (read-only).

Assumptions (stated in the payloads where they matter):
- Aircraft figures are PLACEHOLDERS (config.AIRCRAFT).
- Load per customer: ADMD of 1.5 kW when no AssetMetric is available; otherwise the feeder's peak monthly load.
- Customers in the graph are a ~1 in 70 sample; PSR counts are sampled counts x config.SAMPLE_SCALE.
- Road distance = haversine x 1.3 at 40 km/h.
"""
from __future__ import annotations

import hashlib
import math
import threading
from typing import Any

from . import config, db
from .geo import haversine_km

ADMD_KW = 1.5
ROAD_FACTOR = 1.3
ROAD_KMH = 40.0
REMOTE_SWITCH_MIN = 8.0     # control room, per remote-controlled plan (open, open, close)
MANUAL_SWITCH_MIN = 25.0     # on site, after travel
REPAIR_MIN = {"damage": 150.0, "vegetation_contact": 90.0}
GEN_SETUP_MIN = 30.0
HUB_SHARE_KM = 6.0           # reuse an already-open hub if it is at most this much further than the nearest
MAX_SORTIES = 8
MAX_GEN_PER_WO = 4
MIN_DAMAGED = 4
DEFAULT_SEED = "storm-severn-42"   # tuned on the preset so the damage mix shows back-feeds and radial outages
MIN_SORTIES = 3
MAX_SIDS_PER_ITEM = 3
PSR_HORIZON_MIN = 120.0     # PSR customer counts as protected if back on supply or on a generator by then (min from mission start)
SORTIE_GAP_MIN = 20.0         # minutes between sortie launches (aircraft turnaround, one launch crew)

_cache: dict[str, Any] = {}   # idempotent graph-lookup caches only; no per-run or per-variant state
_lock = threading.RLock()


def _variant(variant: str | dict) -> dict:
    if isinstance(variant, dict):
        return variant
    for v in config.VARIANTS:
        if v["id"] == variant:
            return v
    raise KeyError(f"unknown variant {variant}")


# --------------------------------------------------------------------------------------------- graph lookups

def candidate_hubs() -> list[dict]:
    """8 depots + primary substations as drone hubs: [{id, name, kind, lat, lon}]."""
    if "hubs" not in _cache:
        hubs = [
            {"id": r["sid"], "name": r["name"], "kind": "depot", "lat": float(r["lat"]), "lon": float(r["lon"])}
            for r in db.records("MATCH (d:Depot) RETURN d.sid AS sid, d.name AS name, d.lat AS lat, d.lon AS lon")
            if r["lat"] is not None
        ]
        hubs += [
            {"id": r["sid"], "name": r["name"], "kind": "substation", "lat": float(r["lat"]), "lon": float(r["lon"])}
            for r in db.records("MATCH (p:PrimarySubstation) RETURN p.sid AS sid, p.name AS name, p.lat AS lat, "
                                "p.lon AS lon")
            if r["lat"] is not None
        ]
        _cache["hubs"] = hubs
    return _cache["hubs"]


def span_info(sids: list[str]) -> dict[str, dict]:
    with _lock:
        return _span_info(sids)


def _span_info(sids: list[str]) -> dict[str, dict]:
    """Per segment (or substation) sid: position, voltage, type, parent line, vegetation and fault history."""
    miss = [s for s in dict.fromkeys(sids) if s not in _cache.setdefault("spans", {})]
    if miss:
        out = _cache["spans"]
        for r in db.records(
            "MATCH (s:Segment) WHERE s.sid IN $l OPTIONAL MATCH (p)-[:HAS_SEGMENT]->(s) "
            "RETURN s.sid AS sid, s.name AS name, s.lat AS lat, s.lon AS lon, s.voltage AS voltage, s.seq AS seq, "
            "s.health_index AS hi, labels(s) AS labels, p.sid AS parent, p.name AS parent_name, labels(p) AS plabels",
            {"l": miss},
        ):
            labels = r["labels"] or []
            out[r["sid"]] = {
                "sid": r["sid"], "name": r["name"], "lat": r["lat"], "lon": r["lon"], "voltage": r["voltage"],
                "seq": int(r["seq"] or 0), "hi": r["hi"],
                "type": "cable" if "CableSegment" in labels else "ohl",
                "parent": r["parent"], "parent_name": r["parent_name"],
                "parent_kind": "circuit" if "Circuit" in (r["plabels"] or []) else "feeder",
                "veg_status": None, "ash_dieback": False, "veg_code": None, "tree_faults": 0, "storm_faults": 0,
            }
        for r in db.records(
            "MATCH (v:VegetationSurvey)-[:ON_SEGMENT]->(s:Segment) WHERE s.sid IN $l "
            "RETURN s.sid AS sid, v.status AS status, v.ash_dieback AS ash, v.code AS code", {"l": miss}):
            if r["sid"] in out:
                out[r["sid"]].update(veg_status=r["status"], ash_dieback=bool(r["ash"]), veg_code=r["code"])
        for r in db.records(
            "MATCH (f:Fault)-[:ON_ASSET]->(s:Segment) WHERE s.sid IN $l "
            "RETURN s.sid AS sid, f.cause AS cause, count(f) AS n", {"l": miss}):
            if r["sid"] in out:
                key = "tree_faults" if r["cause"] == "vegetation" else "storm_faults" if r["cause"] == "storm damage" \
                    else None
                if key:
                    out[r["sid"]][key] += int(r["n"])
        left = [s for s in miss if s not in out]
        if left:  # substations (primary asset items)
            for r in db.records("MATCH (s:Substation) WHERE s.sid IN $l RETURN s.sid AS sid, s.name AS name, "
                                "s.lat AS lat, s.lon AS lon", {"l": left}):
                out[r["sid"]] = {"sid": r["sid"], "name": r["name"], "lat": r["lat"], "lon": r["lon"],
                                 "voltage": "33kV", "seq": 0, "hi": None, "type": "substation", "parent": r["sid"],
                                 "parent_name": r["name"], "parent_kind": "substation", "veg_status": None,
                                 "ash_dieback": False, "veg_code": None, "tree_faults": 0, "storm_faults": 0}
    return {s: _cache["spans"][s] for s in sids if s in _cache["spans"]}


def _depots() -> list[dict]:
    return [h for h in candidate_hubs() if h["kind"] == "depot"]


def _nearest(lat: float, lon: float, pts: list[dict]) -> tuple[dict, float]:
    best = min(pts, key=lambda p: haversine_km(lat, lon, p["lat"], p["lon"]))
    return best, haversine_km(lat, lon, best["lat"], best["lon"])


def _road_min(km: float) -> float:
    return km * ROAD_FACTOR / ROAD_KMH * 60.0


# ------------------------------------------------------------------------------------------------- mission

def _norm(vals: list[float]) -> list[float]:
    m = max(vals) if vals and max(vals) > 0 else 1.0
    return [v / m for v in vals]


NEUTRAL = {"psr": 0.0, "customers": 0.0, "gbp": 0.0}


def _seg_sids(it: dict) -> list[str]:
    """Line-segment sids of a risk item (never substations/transformers/circuits)."""
    sids = it.get("sids") or []
    segs = [x for x in sids if ":seg" in x]
    return segs if segs or it.get("kind") != "span" else list(sids[:1])


def _prioritise(risk_result: dict, variant: dict | None = None) -> list[dict]:
    """Per-span targets. With no variant: ordered by risk score only (the physical target set, the same for every
    variant). With a variant: ordered by its weights. Each: {sid, item_id, p_fail, customers, psr, gbp, priority}."""
    items = risk_result.get("items", [])
    w = variant["weights"] if variant else NEUTRAL
    n_psr = _norm([float(i.get("psr_customers") or 0) for i in items])
    n_cus = _norm([float(i.get("customers") or 0) for i in items])
    n_gbp = _norm([float((i.get("gbp") or {}).get("total") or 0) for i in items])
    n_scr = _norm([float(i.get("score") or 0) for i in items])
    targets: dict[str, dict] = {}
    span_info([x for it in items if it.get("kind") != "primary_asset" for x in _seg_sids(it)])
    for i, it in enumerate(items):
        if it.get("kind") == "primary_asset":   # substation assets are not flown: they get an inspection crew
            continue
        boost = 10.0 if it.get("act_now") and it.get("kind") == "circuit_n1" else 0.0   # act-now: first in both
        pr = boost + w["psr"] * n_psr[i] + w["customers"] * n_cus[i] + w["gbp"] * n_gbp[i] + (1.0 if not variant else 0.05) * n_scr[i]
        segs = _seg_sids(it)
        inf = span_info(segs)
        cap = MAX_SIDS_PER_ITEM if it.get("kind") == "span" else (4 if it.get("act_now") else 2)
        ohl = [x for x in segs if inf.get(x, {}).get("type") == "ohl"][:cap]
        cab = [x for x in segs if inf.get(x, {}).get("type") == "cable"][:2]
        for sid in ohl + cab:
            t = {"sid": sid, "item_id": it.get("id"), "p_fail": float(it.get("p_fail") or 0.3),
                 "customers": it.get("customers") or 0, "psr": it.get("psr_customers") or 0,
                 "gbp": (it.get("gbp") or {}).get("total") or 0, "priority": round(pr, 4)}
            if sid not in targets or t["priority"] > targets[sid]["priority"]:
                targets[sid] = t
    return sorted(targets.values(), key=lambda t: (-t["priority"], t["sid"]))


def sensors_for(info: dict) -> list[dict]:
    """Sensors with a reason for one span: [{sensor, reason}]. UV on 132 kV, LiDAR where vegetation is flagged,
    otherwise RGB zoom + thermal."""
    out: list[dict] = []
    veg = info.get("veg_status")
    if info.get("voltage") == "132kV":
        out.append({"sensor": "uv_corona", "reason": "corona discharge on 132 kV insulators"})
    if veg in ("overdue", "cut_due") or info.get("tree_faults"):
        bits = []
        if veg in ("overdue", "cut_due"):
            bits.append(f"vegetation survey {veg}" + (", ash dieback" if info.get("ash_dieback") else ""))
        if info.get("tree_faults"):
            bits.append(f"{info['tree_faults']} past tree fault(s)")
        out.append({"sensor": "lidar", "reason": "measure tree clearance: " + ", ".join(bits)})
    out.append({"sensor": "rgb_zoom", "reason": "broken strands, damaged cross-arms and insulators"})
    if info.get("voltage") != "132kV" and not any(o["sensor"] == "lidar" for o in out):
        out.append({"sensor": "thermal", "reason": "hot joints and connectors"})
    return out


def _tour(hub: dict, pts: list[dict]) -> list[dict]:
    left, cur, order = list(pts), (hub["lat"], hub["lon"]), []
    while left:
        nxt = min(left, key=lambda p: haversine_km(cur[0], cur[1], p["lat"], p["lon"]))
        order.append(nxt)
        left.remove(nxt)
        cur = (nxt["lat"], nxt["lon"])
    return order


def sortie_energy(hub: dict, spans: list[dict]) -> dict:
    """Energy for one sortie from `hub` over `spans` (each with lat/lon/sid), nearest-neighbour tour, out and back.
    Feasible when energy <= usable_wh x (1 - reserve_frac)."""
    a = config.AIRCRAFT
    order = _tour(hub, spans)
    pts = [(hub["lat"], hub["lon"])] + [(p["lat"], p["lon"]) for p in order] + [(hub["lat"], hub["lon"])]
    km = sum(haversine_km(*pts[k], *pts[k + 1]) for k in range(len(pts) - 1))
    flight_h = km * 1000.0 / a["cruise_ms"] / 3600.0
    hover_h = a["hover_min_per_span"] * len(order) / 60.0
    wh = a["cruise_w"] * flight_h + a["hover_w"] * hover_h
    budget = a["usable_wh"] * (1 - a["reserve_frac"])
    return {"order": order, "distance_km": round(km, 1), "energy_wh": round(wh, 1),
            "share_of_usable": round(wh / a["usable_wh"], 3), "time_min": round((flight_h + hover_h) * 60, 1),
            "budget_wh": round(budget, 1), "feasible": wh <= budget + 1e-9}


def check_sortie(hub_id: str, sids: list[str]) -> dict:
    """Tool-facing energy check for a proposed sortie."""
    hub = next((h for h in candidate_hubs() if h["id"] == hub_id), None)
    if hub is None:
        return {"error": f"unknown hub {hub_id}"}
    info = span_info(sids)
    pts = [{"sid": s, "lat": info[s]["lat"], "lon": info[s]["lon"]} for s in sids if s in info]
    e = sortie_energy(hub, pts)
    return {"hub": hub_id, "spans": [p["sid"] for p in e["order"]], "distance_km": e["distance_km"],
            "energy_wh": e["energy_wh"], "budget_wh": e["budget_wh"], "share_of_usable": e["share_of_usable"],
            "time_min": e["time_min"], "feasible": e["feasible"]}


def plan_mission(risk_result: dict, variant: str | dict, top_n: int = 12, optimise: bool = True,
                 seed: str = "") -> dict:
    """mission.plan payload (PLAN.md). Aircraft figures are placeholders."""
    var = _variant(variant)
    a = config.AIRCRAFT
    targets = _prioritise(risk_result)   # variant-independent: the same spans are inspected in every variant
    vprio = {t["sid"]: t["priority"] for t in _prioritise(risk_result, var)}
    info = span_info([t["sid"] for t in targets])
    flyable, ground = [], []
    for t in targets:
        if len(flyable) >= top_n:
            break
        i = info.get(t["sid"])
        if not i or i["lat"] is None:
            continue
        if i["type"] == "cable":
            ground.append({"sid": t["sid"], "reason": "underground cable section: drones cannot inspect it, ground "
                                                      "patrol"})
            continue
        flyable.append({**t, "lat": float(i["lat"]), "lon": float(i["lon"])})
    hubs = candidate_hubs()
    # assign each span to its nearest hub; reuse a hub already open when it is nearly as close (keeps sorties few)
    opened: dict[str, dict] = {}
    by_hub: dict[str, list[dict]] = {}
    for t in flyable:
        h, d = _nearest(t["lat"], t["lon"], hubs)
        for oh in opened.values():
            if haversine_km(t["lat"], t["lon"], oh["lat"], oh["lon"]) <= d + HUB_SHARE_KM:
                h = oh
                break
        opened[h["id"]] = h
        by_hub.setdefault(h["id"], []).append(t)
    # pack into sorties per hub, in priority order, under the energy budget
    packs: list[dict] = []
    for hid, spans in by_hub.items():
        hub = opened[hid]
        cur: list[dict] = []
        for t in spans:
            if sortie_energy(hub, cur + [t])["feasible"]:
                cur.append(t)
                continue
            if cur:
                packs.append({"hub": hub, "spans": cur})
                cur = []
            if sortie_energy(hub, [t])["feasible"]:
                cur = [t]
            else:
                ground.append({"sid": t["sid"], "reason": "out of range: ground patrol"})
        if cur:
            packs.append({"hub": hub, "spans": cur})
    # 3..8 sorties: split the biggest if too few, defer the lowest priority if too many
    while len(packs) < MIN_SORTIES:
        big = max(packs, key=lambda p: len(p["spans"]), default=None)
        if not big or len(big["spans"]) < 2:
            break
        half = len(big["spans"]) // 2
        packs.append({"hub": big["hub"], "spans": big["spans"][half:]})
        big["spans"] = big["spans"][:half]
    # only the order differs by variant: sorties fly in the variant's priority order
    packs.sort(key=lambda p: (-max(vprio[s["sid"]] for s in p["spans"]), p["hub"]["id"]))
    deferred = []
    for p in packs[MAX_SORTIES:]:
        deferred += [{"sid": s["sid"], "reason": "second wave: beyond the 8-sortie limit"} for s in p["spans"]]
    packs = packs[:MAX_SORTIES]
    sorties = []
    for n, p in enumerate(packs, 1):
        e = sortie_energy(p["hub"], p["spans"])
        sens = [{"sid": s["sid"], **sn} for s in e["order"] for sn in sensors_for(info[s["sid"]])]
        sorties.append({
            "id": f"S{n}", "hub_id": p["hub"]["id"], "order": n,
            "waypoints": [{"lat": s["lat"], "lon": s["lon"], "sid": s["sid"]} for s in e["order"]],
            "energy_wh": e["energy_wh"], "share_of_usable": e["share_of_usable"], "time_min": e["time_min"],
            "distance_km": e["distance_km"], "sensors": sens,
        })
    search = None
    if optimise and len(sorties) > 1:
        sorties, search = _best_sortie_order(sorties, risk_result, var, seed or DEFAULT_SEED)
    used = {s["hub_id"] for s in sorties}
    return {
        "variant": var["id"],
        "hubs": [h for h in hubs if h["id"] in used],
        "sorties": sorties,
        "aircraft": {"label": a["label"], "hover_w": a["hover_w"], "cruise_w": a["cruise_w"],
                     "usable_wh": a["usable_wh"], "cruise_ms": a["cruise_ms"], "reserve_frac": a["reserve_frac"],
                     "hover_min_per_span": a["hover_min_per_span"], "placeholder": True},
        "ground_patrol": ground, "deferred": deferred, "order_search": search,
    }


def _best_sortie_order(sorties: list[dict], risk: dict, var: dict, seed: str) -> tuple[list[dict], dict]:
    """Search sortie flying orders for the variant's own objective (exhaustive up to 6 sorties, otherwise the
    key order, its reverse and 400 seeded random orders). Only the discovery times of damaged spans matter,
    so orders are de-duplicated on them and each distinct case is scored with the full restore + dispatch chain."""
    import itertools
    import random
    base = simulate_findings({"variant": var["id"], "sorties": sorties}, risk, seed)
    dam = {f["sid"] for f in base if f["finding"] != "clear"}
    pos = {w["sid"]: (si, k) for si, so in enumerate(sorties) for k, w in enumerate(so["waypoints"]) if w["sid"] in dam}
    n = len(sorties)
    act = {x for it in risk.get("items", []) if it.get("act_now") and it.get("kind") == "circuit_n1"
           for x in _seg_sids(it)}
    pinned = [i for i, so in enumerate(sorties) if {w["sid"] for w in so["waypoints"]} & act]   # act-now flies first
    free = [i for i in range(n) if i not in pinned]
    if len(free) <= 6:
        perms = [tuple(pinned) + q for q in itertools.permutations(free)]
        perms.sort(key=lambda q: q != tuple(range(n)) and q != tuple(pinned) + tuple(free))   # key order first
    else:
        rnd = random.Random(seed)
        perms = [tuple(pinned) + tuple(free), tuple(pinned) + tuple(reversed(free))]
        for _ in range(400):
            q = list(free)
            rnd.shuffle(q)
            perms.append(tuple(pinned) + tuple(q))
    memo: dict[tuple, tuple] = {}
    best, best_o = None, None
    for q in perms:
        rank = {si: r for r, si in enumerate(q)}
        found = {sid: round(rank[si] * SORTIE_GAP_MIN + 8.0 + k * 3.0, 1) for sid, (si, k) in pos.items()}
        key = tuple(sorted(found.items()))
        if key not in memo:
            fs = [{**f, "found_min": found[f["sid"]]} if f["sid"] in found else f for f in base]
            r = plan_restore(fs, var, risk_result=risk, exact=False)   # exhaustive up to 5 damaged spans
            d = plan_dispatch(fs, r, var, risk_result=risk)
            memo[key] = objective(var, variant_metrics({"sorties": sorties}, fs, r, d, risk))
        o = memo[key]
        if best is None or o > best_o:
            best, best_o = q, o
    out = [dict(sorties[i]) for i in best]
    for r, so in enumerate(out, 1):
        so["order"] = r
        so["id"] = f"S{r}"
    return out, {"orders_scored": len(memo), "orders_considered": len(perms),
                 "method": "exhaustive" if len(free) <= 6 else "key order, reverse and 400 random orders"}


# ------------------------------------------------------------------------------------------------ findings

def _u(seed: str, sid: str) -> float:
    return int.from_bytes(hashlib.sha256(f"{seed}|{sid}".encode()).digest()[:8], "big") / 2 ** 64


def simulate_findings(mission_plan: dict, risk_result: dict, seed: str = DEFAULT_SEED) -> list[dict]:
    """Deterministic drone findings. 3-6 spans show damage or vegetation contact (at least one vegetation contact),
    the rest are clear. Independent of the variant for any span that is inspected. `t_offset` is in seconds."""
    pf: dict[str, float] = {}
    for it in risk_result.get("items", []):
        for s in _seg_sids(it):
            pf[s] = max(pf.get(s, 0.0), float(it.get("p_fail") or 0.3))
    rows = []
    for so in mission_plan["sorties"]:
        lidar = {s["sid"] for s in so["sensors"] if s["sensor"] == "lidar"}
        for pos, wp in enumerate(so["waypoints"]):
            p, u = pf.get(wp["sid"], 0.3), _u(seed, wp["sid"])
            rows.append({"sortie": so, "pos": pos, "sid": wp["sid"], "lat": wp["lat"], "lon": wp["lon"], "p": p,
                         "u": u, "rank": u / (0.05 + p), "veg": wp["sid"] in lidar})
    natural = sum(1 for r in rows if r["u"] < 0.8 * r["p"])
    k = min(max(natural, MIN_DAMAGED), 6, len(rows))
    chosen = sorted(rows, key=lambda r: (r["rank"], r["sid"]))[:k]
    veg_rows = sorted([r for r in rows if r["veg"]], key=lambda r: (r["rank"], r["sid"]))
    cs = {r["sid"] for r in chosen}
    veg_pick = next((r for r in veg_rows if r["sid"] in cs), None)
    if veg_pick is None and veg_rows and chosen:
        drop = chosen[-1]
        chosen = chosen[:-1] + [veg_rows[0]]
        veg_pick = veg_rows[0]
        cs = {r["sid"] for r in chosen}
    if veg_pick is None and chosen:
        veg_pick = chosen[0]
    out = []
    for r in rows:
        so = r["sortie"]
        if r["sid"] in cs:
            if r is veg_pick or r["sid"] == veg_pick["sid"]:
                kind, note = "vegetation_contact", "Tree limb touching the conductor; LiDAR shows no clearance."
            else:
                kind = "damage"
                note = ("Conductor down between poles." if r["rank"] < 0.25 else
                        "Cracked cross-arm and flashed insulators." if r["rank"] < 0.6 else
                        "Leaning pole and slack conductor.")
            sev = "high" if r["rank"] < 0.35 else "medium"
        else:
            kind, sev, note = "clear", "low", "No fault seen on the pass."
        out.append({"variant": mission_plan["variant"], "sortie_id": so["id"], "sid": r["sid"], "finding": kind,
                    "severity": sev, "note": note, "lat": r["lat"], "lon": r["lon"],
                    "t_offset": round(4.0 + (so["order"] - 1) * 5.0 + r["pos"] * 4.0, 1),
                    "found_min": round((so["order"] - 1) * SORTIE_GAP_MIN + 8.0 + r["pos"] * 3.0, 1)})
    return sorted(out, key=lambda f: (f["t_offset"], f["sid"]))


# ---------------------------------------------------------------------------------------------- restore

def _peak_load(sid: str) -> float | None:
    key = f"peak:{sid}"
    if key not in _cache:
        r = db.records("MATCH (m:AssetMetric)-[:FOR_ASSET]->(a {sid: $s}) RETURN max(m.load_mw) AS l", {"s": sid})
        _cache[key] = float(r[0]["l"]) if r and r[0]["l"] is not None else None
    return _cache[key]


def feeder_profile(feeder_sid: str) -> dict:
    """Customers and PSR per segment seq of a feeder (from the secondaries teed on its spans)."""
    key = f"fp:{feeder_sid}"
    if key not in _cache:
        f = db.records("MATCH (f:HVFeeder {sid: $f})-[:FED_FROM]->(p:PrimarySubstation) RETURN f.name AS name, "
                       "f.customers_served AS cust, f.rating_mva AS rating, p.sid AS psid, p.name AS pname, "
                       "p.headroom_mw AS headroom", {"f": feeder_sid})
        f = f[0] if f else {"name": feeder_sid, "cust": 0, "rating": None, "psid": None, "pname": None,
                            "headroom": None}
        secs = db.records("MATCH (s:SecondarySubstation)-[:TEED_FROM]->(g:Segment)<-[:HAS_SEGMENT]-(:HVFeeder "
                          "{sid: $f}) RETURN s.sid AS sid, g.seq AS seq, s.customers_served AS c, s.lat AS lat, "
                          "s.lon AS lon", {"f": feeder_sid})
        psr = {r["sid"]: int(r["n"]) for r in db.records(
            "MATCH (:HVFeeder {sid: $f})<-[:FED_FROM]-(s:SecondarySubstation)<-[:FED_FROM]-(:LVFeeder)"
            "<-[:FED_FROM]-(:ServicePoint)<-[:SUPPLIED_VIA]-(c:Customer)-[:HAS_PSR]->(:PSRRegistration) "
            "RETURN s.sid AS sid, count(DISTINCT c) AS n", {"f": feeder_sid})}
        nseg = db.records("MATCH (:HVFeeder {sid: $f})-[:HAS_SEGMENT]->(g:Segment) RETURN count(g) AS n",
                          {"f": feeder_sid})
        _cache[key] = {"feeder_sid": feeder_sid, "name": f["name"], "customers": int(f["cust"] or 0),
                       "rating_mva": f["rating"], "primary_sid": f["psid"], "primary_name": f["pname"],
                       "headroom_mw": f["headroom"], "n_seg": int(nseg[0]["n"]) if nseg else 0,
                       "secs": [{"sid": s["sid"], "seq": int(s["seq"] or 0), "customers": int(s["c"] or 0),
                                 "psr": min(psr.get(s["sid"], 0) * config.SAMPLE_SCALE, int(s["c"] or 0)),
                                 "lat": s["lat"], "lon": s["lon"]} for s in secs]}
    return _cache[key]


def _split(profile: dict, seq: int) -> dict:
    """Customers/PSR off from span `seq` downstream, those on the damaged span itself, and those beyond it."""
    secs = profile["secs"]
    if secs and sum(s["customers"] for s in secs):
        on = [s for s in secs if s["seq"] == seq]
        beyond = [s for s in secs if s["seq"] > seq]
        return {"on": sum(s["customers"] for s in on), "beyond": sum(s["customers"] for s in beyond),
                "psr_on": sum(s["psr"] for s in on), "psr_beyond": sum(s["psr"] for s in beyond),
                "method": "secondaries teed from the span and downstream"}
    n, c = max(profile["n_seg"], 1), profile["customers"]
    beyond = round(c * max(n - seq, 0) / n)
    on = round(c / n)
    return {"on": on, "beyond": beyond, "psr_on": 0, "psr_beyond": 0,
            "method": "feeder total shared evenly along its spans (no secondaries teed on it)"}


def _feeder_options(feeder_sid: str) -> list[dict]:
    key = f"fo:{feeder_sid}"
    if key not in _cache:
        _cache[key] = _feeder_options_q(feeder_sid)
    return [dict(o) for o in _cache[key]]   # callers annotate the rows


def _feeder_options_q(feeder_sid: str) -> list[dict]:
    return db.records(
        "MATCH (f:HVFeeder {sid: $f})<-[:CONNECTS]-(n:NormallyOpenPoint)-[:CONNECTS]->(f2:HVFeeder)"
        "-[:FED_FROM]->(p2:PrimarySubstation) WHERE f2 <> f "
        "RETURN n.sid AS nop_sid, n.code AS nop, n.remote_controlled AS remote, f2.sid AS f2, f2.name AS f2name, "
        "f2.rating_mva AS f2rating, p2.sid AS p2, p2.name AS p2name, p2.headroom_mw AS headroom",
        {"f": feeder_sid})


def _circuit_info(csid: str) -> dict:
    key = f"ci:{csid}"
    if key not in _cache:
        c = db.records("MATCH (c:Circuit {sid: $c}) RETURN c.name AS name, c.rating_mva AS rating", {"c": csid})
        prim = db.records("MATCH (p:PrimarySubstation)-[:FED_FROM]->(c:Circuit {sid: $c}) RETURN p.sid AS sid, "
                          "p.name AS name, p.customers_served AS cust, p.headroom_mw AS headroom", {"c": csid})
        sib = db.records("MATCH (p:PrimarySubstation)-[:FED_FROM]->(c:Circuit {sid: $c}) "
                         "MATCH (p)-[:FED_FROM]->(c2:Circuit) WHERE c2 <> c "
                         "RETURN c2.sid AS sid, c2.name AS name, c2.rating_mva AS rating", {"c": csid})
        nops = db.records("MATCH (c:Circuit {sid: $c})<-[:CONNECTS]-(n:NormallyOpenPoint)-[:CONNECTS]->(c2:Circuit) "
                          "WHERE c2 <> c RETURN n.sid AS nop_sid, n.code AS nop, n.remote_controlled AS remote, "
                          "c2.sid AS sid, c2.name AS name, c2.rating_mva AS rating", {"c": csid})
        _cache[key] = {"name": c[0]["name"] if c else csid, "rating": c[0]["rating"] if c else None,
                       "primaries": prim, "siblings": sib, "nops": nops}
    return _cache[key]


def _circuit_load_mw(ci: dict) -> float:
    tot = 0.0
    for p in ci["primaries"]:
        tot += _peak_load(p["sid"]) or (int(p["cust"] or 0) * ADMD_KW / 1000.0)
    return tot


def _restore_one(f: dict, info: dict, pool: dict, taken_feeders: set[str], queues: dict,
                 risk: dict | None = None) -> dict:
    """One restore plan for a damaged span. `pool` maps primary sid -> remaining headroom (mutated)."""
    sid, seq = f["sid"], info["seq"]
    if info["parent_kind"] == "circuit":
        return _restore_circuit(f, info, pool, queues, risk)
    prof = feeder_profile(info["parent"])
    sp = _split(prof, seq)
    customers = sp["on"] + sp["beyond"]
    psr = sp["psr_on"] + sp["psr_beyond"]
    feeder_load = _peak_load(prof["feeder_sid"])
    basis = sum(x["customers"] for x in prof["secs"]) or prof["customers"]
    if feeder_load is None:
        load = round(sp["beyond"] * ADMD_KW / 1000.0, 3)
    else:   # peak monthly load of the feeder (AssetMetric), share beyond the damage
        load = round(feeder_load * min(1.0, sp["beyond"] / basis) if basis else 0.0, 3)
    steps = [{"seq": 1, "action": f"Open the switch upstream of span {sid} to isolate the damage", "nop": None,
              "to_feeder": None, "to_feeder_sid": None, "to_primary": None, "headroom_mw": None, "load_mw": None,
              "ok": True}]
    ok, note, remote, chosen, frac = False, "", True, None, 0.0
    if sp["beyond"] > 0:
        steps.append({"seq": 2, "action": f"Open the switch downstream of span {sid}", "nop": None,
                      "to_feeder": None, "to_feeder_sid": None, "to_primary": None, "headroom_mw": None,
                      "load_mw": None, "ok": True})
        opts = [o for o in _feeder_options(prof["feeder_sid"]) if o["f2"] not in taken_feeders]
        best = None
        for o in opts:
            same = o["p2"] == prof["primary_sid"]
            if same:  # neighbour on the same primary: the feeder's own rating limits, not the primary headroom
                avail = (float(o["f2rating"] or 0) - (_peak_load(o["f2"]) or 0.0)) * 0.9 if o["f2rating"] else 0.0
            else:
                avail = pool.setdefault(o["p2"], float(o["headroom"] if o["headroom"] is not None else 0.0))
            o["_avail"] = round(avail, 2)
            o["_frac"] = 0.0 if avail <= 0 else (1.0 if load <= 0 else min(1.0, avail / load))
            o["_same"] = same
            key = (-o["_frac"], not bool(o["remote"]), -avail)
            if best is None or key < best[0]:
                best = (key, o)
        if best:
            o = best[1]
            chosen, remote, frac = o, bool(o["remote"]), o["_frac"]
            ok = frac > 0.0
            moved = round(load * frac, 3)
            steps.append({"seq": 3, "action": f"Close {o['nop']} to back-feed from {o['f2name']}"
                                              + (" (remote)" if remote else " (manual, crew needed)"),
                          "nop": o["nop"], "to_feeder": o["f2name"], "to_feeder_sid": o["f2"],
                          "to_primary": o["p2name"], "headroom_mw": o["_avail"], "load_mw": moved, "ok": ok})
            if ok:
                if not o["_same"]:
                    pool[o["p2"]] -= moved
                taken_feeders.add(o["f2"])
                note = (f"{o['f2name']} on {o['p2name']} has {o['_avail']} MW spare for {load} MW"
                        + ("" if frac >= 1.0 else f": partial back-feed, {round(frac * 100)}% of the customers "
                           f"beyond the damage ({moved} MW); the rest wait for repair"))
            else:
                note = (f"No spare capacity: {o['_avail']} MW headroom on {o['p2name']} against {load} MW needed; "
                        f"no back-feed")
        else:
            steps.append({"seq": 3, "action": "No normally-open point to a neighbour feeder: radial, no back-feed",
                          "nop": None, "to_feeder": None, "to_feeder_sid": None, "to_primary": None,
                          "headroom_mw": None, "load_mw": load, "ok": False})
            note = "Radial feeder: no alternative supply"
    else:
        note = "Damage at the end of the feeder: nothing beyond it to back-feed"
    restored = int(sp["beyond"] * frac) if ok else 0
    psr_res = psr - (int(sp["psr_beyond"] * frac) if ok else 0)
    # switching time: remote ops queue in the control room; manual ops queue per nearest depot
    found = float(f.get("found_min") or 0.0)
    if not ok:
        t_restore = None
    elif remote:
        t_restore = round(max(found, queues.get("control", 0.0)) + REMOTE_SWITCH_MIN, 1)
        queues["control"] = t_restore
    else:
        depot, d = _nearest(info["lat"], info["lon"], _depots())
        t_restore = round(max(found, queues.get(depot["id"], 0.0)) + _road_min(d) + MANUAL_SWITCH_MIN, 1)
        queues[depot["id"]] = t_restore
    return {"damaged_sid": sid, "feeder_sid": prof["feeder_sid"], "feeder_name": prof["name"],
            "customers": customers, "steps": steps, "customers_restored": restored,
            "residual_customers": customers - restored, "psr_residual": psr_res, "psr_customers": psr,
            "ok": ok, "remote": remote if chosen else None, "restore_minutes": t_restore, "note": note,
            "method": sp["method"], "lat": info["lat"], "lon": info["lon"], "finding": f["finding"],
            "found_min": found, "schedule": ([{"t": t_restore, "customers": restored,
                                               "psr": psr - psr_res}] if ok and t_restore is not None else []),
            "severity": f["severity"], "load_mw": load}


def _risk_psr_est(sid: str, risk: dict | None) -> int:
    """PSR estimate (x70) of the risk item that cites this segment, from the last mission's risk result."""
    best = 0
    for it in (risk or {}).get("items", []):
        if sid in (it.get("sids") or []):
            est = it.get("psr_customers_est")
            if est is None:
                est = int(it.get("psr_customers") or 0) * config.SAMPLE_SCALE
            best = max(best, int(est))
    return best


def _restore_circuit(f: dict, info: dict, pool: dict, queues: dict, risk: dict | None = None) -> dict:
    ci = _circuit_info(info["parent"])
    customers = sum(int(p["cust"] or 0) for p in ci["primaries"])
    psr_est = min(_risk_psr_est(f["sid"], risk), customers)
    load = round(_circuit_load_mw(ci), 3)
    steps = [{"seq": 1, "action": f"Open the circuit breaker at both ends of {ci['name']}", "nop": None,
              "to_feeder": None, "to_feeder_sid": None, "to_primary": None, "headroom_mw": None, "load_mw": None, "ok": True}]
    ok, note, remote = False, "", True
    pname = ci["primaries"][0]["name"] if ci["primaries"] else None
    cand = []
    for s in ci["siblings"]:   # N-1: the other circuit of the same primary carries the whole primary load
        avail = float(s["rating"] or 0) - 0.0
        cand.append({"kind": "sibling", "sid": s["sid"], "name": s["name"], "nop": None, "remote": True, "avail": round(avail, 2),
                     "ok": avail >= load})
    for n in ci["nops"]:
        avail = float(n["rating"] or 0) - _circuit_load_mw(_circuit_info(n["sid"]))
        cand.append({"kind": "nop", "sid": n["sid"], "name": n["name"], "nop": n["nop"], "remote": bool(n["remote"]),
                     "avail": round(avail, 2), "ok": avail >= load})
    cand_ok = [c for c in cand if c["ok"]]
    restored_n = 0
    psr_back = 0
    times: list[float] = []
    sched: list[dict] = []
    found = float(f.get("found_min") or 0.0)
    if cand_ok:
        cand_ok.sort(key=lambda c: (not c["remote"], -c["avail"]))
        c = cand_ok[0]
        ok, remote = True, c["remote"]
        restored_n, psr_back = customers, psr_est
        steps.append({"seq": 2, "action": (f"Carry the load on {c['name']} (N-1)" if c["kind"] == "sibling"
                                           else f"Close {c['nop']} to back-feed from {c['name']}"),
                      "nop": c["nop"], "to_feeder": c["name"], "to_feeder_sid": c["sid"], "to_primary": pname,
                      "headroom_mw": c["avail"], "load_mw": load, "ok": True})
        note = f"{c['name']} has {c['avail']} MW spare for {load} MW"
        times.append(round(max(found, queues.get("control", 0.0)) + REMOTE_SWITCH_MIN, 1) if remote else
                     round(found + _road_min(_nearest(info["lat"], info["lon"], _depots())[1]) + MANUAL_SWITCH_MIN,
                           1))
        if remote:
            queues["control"] = times[-1]
        sched.append({"t": times[-1], "customers": customers, "psr": psr_est})
    else:
        # the primary has lost its 33 kV supply: back-feed its 11 kV feeders one by one through their own NOPs
        if f"fl:{info['parent']}" not in _cache:
            _cache[f"fl:{info['parent']}"] = db.records(
                "MATCH (f:HVFeeder)-[:FED_FROM]->(p:PrimarySubstation)-[:FED_FROM]->(c:Circuit {sid: $c}) "
                "RETURN f.sid AS sid ORDER BY sid", {"c": info["parent"]})
        fl = _cache[f"fl:{info['parent']}"]
        n_ok = n_fail = 0
        taken = {x["sid"] for x in fl}
        for fr in fl:
            fp = feeder_profile(fr["sid"])
            fload = _peak_load(fr["sid"])
            fload = fload if fload is not None else fp["customers"] * ADMD_KW / 1000.0
            best = None
            for o in _feeder_options(fr["sid"]):
                if o["f2"] in taken or o["p2"] == fp["primary_sid"]:
                    continue
                avail = pool.setdefault(o["p2"], float(o["headroom"] if o["headroom"] is not None else 0.0))
                frac = 0.0 if avail <= 0 else (1.0 if fload <= 0 else min(1.0, avail / fload))
                key = (-frac, not bool(o["remote"]), -avail)
                if best is None or key < best[0]:
                    best = (key, o, avail, frac)
            if best and best[3] > 0:
                _, o, avail, frac = best
                moved = round(fload * frac, 3)
                pool[o["p2"]] -= moved
                taken.add(o["f2"])
                n_ok += 1
                restored_n += int(fp["customers"] * frac)
                fpsr = sum(x["psr"] for x in fp["secs"])
                psr_back += int(fpsr * frac)
                steps.append({"seq": len(steps) + 1, "action": f"Close {o['nop']} to back-feed {fp['name']} from "
                              f"{o['f2name']}" + (" (remote)" if o["remote"] else " (manual, crew needed)")
                              + ("" if frac >= 1 else f", {round(frac * 100)}% of the load"),
                              "nop": o["nop"], "to_feeder": o["f2name"], "to_feeder_sid": o["f2"],
                              "to_primary": o["p2name"], "headroom_mw": round(avail, 2), "load_mw": moved,
                              "ok": True})
                if o["remote"]:
                    t = round(max(found, queues.get("control", 0.0)) + REMOTE_SWITCH_MIN, 1)
                    queues["control"] = t
                else:
                    t = round(found + _road_min(_nearest(fp["secs"][0]["lat"] or info["lat"],
                                                         fp["secs"][0]["lon"] or info["lon"], _depots())[1])
                              + MANUAL_SWITCH_MIN, 1) if fp["secs"] else round(found + 60 + MANUAL_SWITCH_MIN, 1)
                times.append(t)
                sched.append({"t": t, "customers": int(fp["customers"] * frac),
                              "psr": int(sum(x["psr"] for x in fp["secs"]) * frac)})
            else:
                n_fail += 1
                steps.append({"seq": len(steps) + 1, "action": f"{fp['name']}: no back-feed with spare capacity "
                              "(radial, or neighbour has no headroom)", "nop": None, "to_feeder": None,
                              "to_feeder_sid": None, "to_primary": None, "headroom_mw": None, "load_mw": None,
                              "ok": False})
        ok = restored_n > 0
        remote = True
        note = (f"33 kV supply lost; {n_ok} of {n_ok + n_fail} feeders back-fed through neighbours "
                f"({restored_n} customers), the rest wait for repair" if fl else "No alternative circuit")
    t = max(times) if times else None
    restored_n = min(restored_n, customers)
    return {"damaged_sid": f["sid"], "feeder_sid": info["parent"], "feeder_name": ci["name"],
            "customers": customers, "steps": steps, "customers_restored": restored_n,
            "residual_customers": customers - restored_n, "psr_residual": max(0, psr_est - psr_back),
            "psr_customers": psr_est, "ok": ok,
            "remote": remote, "restore_minutes": t, "note": note, "method": "primary customers via the circuit",
            "lat": info["lat"], "lon": info["lon"], "finding": f["finding"], "severity": f["severity"],
            "load_mw": load, "found_min": found, "schedule": sched}


def _same_outage(f: dict, info: dict, first: dict) -> dict:
    """A second damaged span on a line already out: no extra customers, repaired by its own work order."""
    return {"damaged_sid": f["sid"], "feeder_sid": first["feeder_sid"], "feeder_name": first["feeder_name"],
            "customers": 0, "steps": [{"seq": 1, "action": f"Isolate span {f['sid']} with the same switching as "
                                       f"{first['damaged_sid']}", "nop": None, "to_feeder": None,
                                       "to_feeder_sid": None, "to_primary": None, "headroom_mw": None,
                                       "load_mw": None, "ok": True}],
            "customers_restored": 0, "residual_customers": 0, "psr_residual": 0, "psr_customers": 0,
            "ok": first["ok"], "remote": first["remote"], "restore_minutes": None,
            "note": f"Same outage as {first['damaged_sid']}; customers counted there", "method": "duplicate",
            "lat": info["lat"], "lon": info["lon"], "finding": f["finding"], "severity": f["severity"],
            "load_mw": 0.0, "found_min": float(f.get("found_min") or 0.0), "same_outage_as": first["damaged_sid"],
            "schedule": []}


def damaged_findings(findings: list[dict]) -> list[dict]:
    return [f for f in findings if f.get("finding") in ("damage", "vegetation_contact")]


def _plan_restore_raw(findings: list[dict], variant: str | dict, order: list[str] | None = None,
                      risk_result: dict | None = None) -> dict:
    """restore.plan payload. `order` (optional) is an agent-proposed order of damaged sids; the variant's
    deterministic order is used for any sid it leaves out."""
    var = _variant(variant)
    dam = damaged_findings(findings)
    info = span_info([f["sid"] for f in dam])
    dam = [f for f in dam if f["sid"] in info]
    w = var["weights"]
    prof = {}
    for f in dam:
        i = info[f["sid"]]
        if i["parent_kind"] == "feeder":
            sp = _split(feeder_profile(i["parent"]), i["seq"])
            prof[f["sid"]] = (sp["psr_on"] + sp["psr_beyond"], sp["on"] + sp["beyond"])
        else:
            prof[f["sid"]] = (_risk_psr_est(f["sid"], risk_result), sum(int(p["cust"] or 0) for p in _circuit_info(i["parent"])["primaries"]))
    dam.sort(key=lambda f: (-(w["psr"] * prof[f["sid"]][0] / 100.0 + w["customers"] * prof[f["sid"]][1] / 1000.0),
                            f["sid"]))
    if order:
        rank = {s: n for n, s in enumerate(order)}
        pos = {f["sid"]: n for n, f in enumerate(dam)}
        dam.sort(key=lambda f: rank.get(f["sid"], len(rank) + pos[f["sid"]]))
    pool: dict[str, float] = {}
    queues: dict[str, float] = {}
    taken: set[str] = {info[f["sid"]]["parent"] for f in dam}
    plans, seen = [], {}
    for f in dam:
        i = info[f["sid"]]
        if i["parent"] in seen:   # same feeder/circuit already out: count its customers once
            plans.append(_same_outage(f, i, seen[i["parent"]]))
        else:
            pl = _restore_one(f, i, pool, taken, queues, risk_result)
            seen[i["parent"]] = pl
            plans.append(pl)
    for p in plans:
        p["psr_customers"] = min(p["psr_customers"], p["customers"])
        p["psr_residual"] = min(p["psr_residual"], p["residual_customers"], p["psr_customers"])
        p["psr_customers_est"] = p["psr_customers"]
        p["psr_customers_sampled"] = round(p["psr_customers"] / config.SAMPLE_SCALE)
        p["psr_residual_est"] = p["psr_residual"]
    return {"variant": var["id"], "plans": plans,
            "assumptions": f"Load from peak monthly metrics, else {ADMD_KW} kW per customer; PSR counts are the "
                           f"sampled count x {config.SAMPLE_SCALE}."}


def plan_restore(findings: list[dict], variant: str | dict, order: list[str] | None = None,
                 risk_result: dict | None = None, exact: bool = True) -> dict:
    """restore.plan payload. With no `order`, the planner searches for the order (adjacent swaps from the variant's
    weighted order) that is best for the variant's own objective, so the planner is never beaten by a re-order."""
    var = _variant(variant)
    base = _plan_restore_raw(findings, var, order, risk_result)
    if order is not None or len(base["plans"]) < 2:
        return base

    def score(rp: dict) -> tuple:
        d = plan_dispatch(findings, rp, var, risk_result=risk_result)
        return objective(var, variant_metrics({"sorties": []}, findings, rp, d, risk_result))
    key_order = [p["damaged_sid"] for p in base["plans"]]
    if len(key_order) <= (6 if exact else 5):   # exhaustive: the planner holds the global optimum over restore priority orders
        import itertools
        best, best_s = base, score(base)
        for q in itertools.permutations(key_order):
            if list(q) == key_order:
                continue
            rp = _plan_restore_raw(findings, var, list(q), risk_result)
            sc = score(rp)
            if sc > best_s:
                best, best_s = rp, sc
        return best
    starts = [key_order]
    best, best_s = base, score(base)
    for cur in starts:
        rp = _plan_restore_raw(findings, var, cur, risk_result)
        sc = score(rp)
        if sc > best_s:
            best, best_s = rp, sc
        improved = True
        while improved:
            improved = False
            for k in range(len(cur) - 1):
                cand = cur[:k] + [cur[k + 1], cur[k]] + cur[k + 2:]
                rp = _plan_restore_raw(findings, var, cand, risk_result)
                sc = score(rp)
                if sc > best_s:
                    best, best_s, cur, improved = rp, sc, cand, True
    return best


# ---------------------------------------------------------------------------------------------- dispatch

def _crews() -> list[dict]:
    if "crews" not in _cache:
        _cache["crews"] = db.records(
            "MATCH (c:Crew)-[:BASED_AT]->(d:Depot) RETURN c.sid AS sid, c.name AS name, c.kind AS kind, "
            "d.sid AS depot, d.name AS depot_name, d.lat AS lat, d.lon AS lon")
    return _cache["crews"]


def _generators() -> list[dict]:
    if "gens" not in _cache:
        _cache["gens"] = db.records(
            "MATCH (g:MobileGenerator)-[:BASED_AT]->(d:Depot) RETURN g.sid AS sid, g.name AS name, "
            "g.rating_kva AS kva, d.sid AS depot, d.name AS depot_name, d.lat AS lat, d.lon AS lon")
    return _cache["gens"]


def _part(sid: str) -> dict | None:
    key = f"part:{sid}"
    if key not in _cache:
        r = db.records("MATCH (p:SparePart {sid: $s}) RETURN p.name AS name, p.stock AS stock, "
                       "p.lead_time_weeks AS lead, p.critical AS critical", {"s": sid})
        _cache[key] = r[0] if r else None
    return _cache[key]


def _parts_for(info: dict, finding: dict) -> list[dict]:
    hv33 = info.get("voltage") in ("33kV", "132kV")
    if info["type"] == "cable":
        want = [("part:7" if hv33 else "part:9", 1)]
    elif finding["finding"] == "vegetation_contact":
        want = [("part:19", 3)] if not hv33 else []
    else:
        want = [("part:14" if hv33 else "part:13", 1), ("part:18" if hv33 else "part:17", 1),
                ("part:16" if hv33 else "part:15", 6)]
        if finding.get("severity") == "high" and not hv33:
            want.append(("part:3", 1))
    out = []
    for sid, qty in want:
        p = _part(sid)
        if not p:
            continue
        flag = None
        if (p["stock"] or 0) < qty:
            flag = "out of stock"
        elif (p["lead"] or 0) >= 12:
            flag = "long lead time"
        out.append({"sid": sid, "name": p["name"].replace("mm2", "mm\u00b2"), "qty": qty, "stock": int(p["stock"] or 0),
                    "lead_time_weeks": int(p["lead"] or 0), **({"flag": flag} if flag else {})})
    return out


def _allocate_generators(wos: list[dict], gens: list[dict], var: dict) -> None:
    """Deploy the whole fleet. The variant decides the ORDER: psr_first serves PSR clusters first (nearest
    generators first), then the largest remaining blocks; min_cml serves the largest residual blocks first,
    then PSR clusters, then the rest."""
    free = {g["sid"]: g for g in gens}
    given: dict[int, list[dict]] = {id(w): [] for w in wos}

    def give(wo: dict, target_kva: float, cap: int) -> None:
        cover = sum(float(g["kva"] or 0) for g in given[id(wo)])
        near = sorted(free.values(), key=lambda g: haversine_km(wo["_lat"], wo["_lon"], g["lat"], g["lon"]))
        for g in near:
            if cover >= target_kva or len(given[id(wo)]) >= cap:
                break
            d = haversine_km(wo["_lat"], wo["_lon"], g["lat"], g["lon"])
            given[id(wo)].append({"sid": g["sid"], "name": g["name"], "kva": g["kva"], "depot": g["depot_name"],
                                  "eta_min": round(_road_min(d) + GEN_SETUP_MIN),
                                  "on_site_min": round(float(wo.get("found_min") or 0) + _road_min(d)
                                                       + GEN_SETUP_MIN)})
            cover += float(g["kva"] or 0)
            del free[g["sid"]]
    psr_wos = sorted((w for w in wos if w.get("_residual") and w["psr_customers"] > 0),
                     key=lambda w: -w["psr_customers"])
    big_wos = sorted((w for w in wos if w.get("_residual")), key=lambda w: -w["_residual"])
    psr_mode = var["weights"]["psr"] > var["weights"]["customers"]
    plan = ([(psr_wos, "psr"), (big_wos, "res")] if psr_mode else [(big_wos, "res"), (psr_wos, "psr")])
    for group, kind in plan:
        for w in group:
            need = (w["psr_customers"] if kind == "psr" else w["_residual"]) * ADMD_KW
            give(w, need, MAX_GEN_PER_WO)
    for w in big_wos:   # whatever is left is still deployed, to the largest blocks
        give(w, float("inf"), 99)
    for w in wos:
        gl = given.get(id(w)) or []
        if gl:
            w["generator_cover_kva"] = round(sum(float(g["kva"] or 0) for g in gl))
            w["generator_need_kva"] = round(w["_residual"] * ADMD_KW)
            w["generator"] = {"sid": gl[0]["sid"], "name": gl[0]["name"]}
            w["generators"] = gl
        for k in ("_lat", "_lon", "_residual"):
            w.pop(k, None)


def plan_dispatch(findings: list[dict], restore_plan: dict, variant: str | dict, run_id: str = "R1",
                  risk_result: dict | None = None) -> dict:
    """dispatch.plan payload: draft work orders, crews, parts, mobile generators."""
    var = _variant(variant)
    w = var["weights"]
    dam = {f["sid"]: f for f in damaged_findings(findings)}
    plans = [p for p in restore_plan["plans"] if p["damaged_sid"] in dam]
    info = span_info([p["damaged_sid"] for p in plans])
    plans.sort(key=lambda p: -(w["psr"] * p["psr_residual"] / 100.0 + w["customers"] * p["residual_customers"] / 1000.0))
    crews, gens = _crews(), _generators()
    busy: dict[str, float] = {}
    wos = []
    for n, p in enumerate(plans, 1):
        f, i = dam[p["damaged_sid"]], info[p["damaged_sid"]]
        veg = f["finding"] == "vegetation_contact"
        kind_needed = "cable jointing" if i["type"] == "cable" else "overhead lines"
        p1 = p["psr_residual"] > 0 or f["severity"] == "high" and p["residual_customers"] > 500
        prio = "P1" if p1 else "P2"

        found = float(p.get("found_min") or 0.0)

        def cost(c: dict) -> float:   # absolute minute the crew would arrive (mission start = 0)
            return max(found, busy.get(c["sid"], 0.0)) + _road_min(haversine_km(i["lat"], i["lon"], c["lat"], c["lon"]))
        pool = [c for c in crews if c["kind"] == kind_needed]
        best = min(pool, key=cost) if pool else None
        em = [c for c in crews if c["kind"] == "emergency"]
        if p1 and em and (best is None or cost(best) > 90):
            e = min(em, key=cost)
            if best is None or cost(e) < cost(best):
                best = e
        eta = round(cost(best) - found, 0) if best else None
        dur = REPAIR_MIN["vegetation_contact" if veg else "damage"]
        parts = _parts_for(i, f)
        wait = max([(pt["lead_time_weeks"] * 7 * 24 * 60) for pt in parts if pt.get("flag") == "out of stock"],
                   default=0)
        if best:
            busy[best["sid"]] = cost(best) + dur
        reason = (f"{f['finding'].replace('_', ' ')} ({f['severity']}) on {i['name'] or i['sid']}; "
                  + (f"same outage as {p['same_outage_as']}" if p.get("same_outage_as") else
                   f"{p['residual_customers']} customers stay off until repair")
                  + (f", {p['psr_residual']} on the PSR" if p["psr_residual"] else "")
                  + (f"; {best['name']} is nearest free {best['kind']} crew" if best else "; no suitable crew"))
        wo = {"code": f"WO-SD-{run_id}-{n:03d}", "kind": "vegetation clearance" if veg else "storm repair",
              "priority": prio, "sid": p["damaged_sid"],
              "crew": {"sid": best["sid"], "name": best["name"]} if best else None,
              "depot": {"sid": best["depot"], "name": best["depot_name"]} if best else None,
              "eta_min": eta, "parts": parts, "psr_customers": p["psr_residual"],
              "psr_customers_est": p["psr_residual"], "psr_customers_sampled": round(p["psr_residual"] / config.SAMPLE_SCALE),
              "customers_off": p["residual_customers"], "reason": reason,
              "repair_done_min": round(cost(best) + dur + wait) if best else None, "found_min": found,
              "awaiting_parts": bool(wait)}
        wo["_lat"], wo["_lon"], wo["_residual"] = i["lat"], i["lon"], p["residual_customers"]
        wos.append(wo)
    _allocate_generators(wos, gens, var)
    # act-now condition inspections for substation assets (not flown by drones)
    risk = risk_result or {}
    crews_sf = [c for c in crews if c["kind"] == "substation fitting"] or crews
    for it in risk.get("items", []):
        if it.get("kind") != "primary_asset":
            continue
        loc = next((x for x in (it.get("sids") or []) if x.startswith("pss:")), None)
        inf = span_info([loc]).get(loc) if loc else None
        if not inf or inf["lat"] is None:
            continue
        def acost(c: dict) -> float:
            return _road_min(haversine_km(inf["lat"], inf["lon"], c["lat"], c["lon"])) + busy.get(c["sid"], 0.0)
        c = min(crews_sf, key=acost)
        busy[c["sid"]] = acost(c) + 120.0
        est = int(it.get("psr_customers_est") or int(it.get("psr_customers") or 0) * config.SAMPLE_SCALE)
        wos.append({
            "code": f"WO-SD-{run_id}-{len(wos) + 1:03d}", "kind": "condition inspection",
            "priority": "P1" if it.get("act_now") else "P2", "sid": it["sids"][0],
            "crew": {"sid": c["sid"], "name": c["name"]}, "depot": {"sid": c["depot"], "name": c["depot_name"]},
            "eta_min": round(acost(c)), "parts": [], "psr_customers": est, "psr_customers_est": est,
            "psr_customers_sampled": round(est / config.SAMPLE_SCALE), "customers_off": 0,
            "reason": (it.get("action") or "Inspect before the storm arrives.") + " " + " ".join(
                (it.get("reasons") or [])[:2]), "repair_done_min": None, "found_min": 0.0,
                "awaiting_parts": False, "item_id": it.get("id")})
    return {"variant": var["id"], "work_orders": wos,
            "assumptions": "ETA is straight-line distance x 1.3 at 40 km/h plus the crew's queue; generator demand "
                           f"is PSR customers x {ADMD_KW} kVA."}


# ------------------------------------------------------------------------------------------------ metrics

def variant_metrics(mission_plan: dict, findings: list[dict], restore_plan: dict, dispatch_plan: dict,
                    risk_result: dict | None = None) -> dict:
    """plan.variant metrics. cml_expected is customer-minutes lost across the damaged spans; gbp_expected scales the
    risk item's £ exposure by minutes lost against a 4 h baseline."""
    wo = {w["sid"]: w for w in dispatch_plan["work_orders"]}
    gbp_item: dict[str, float] = {}
    for it in (risk_result or {}).get("items", []):
        for s in _seg_sids(it):
            gbp_item[s] = max(gbp_item.get(s, 0.0), float((it.get("gbp") or {}).get("total") or 0))
    off = r1h = r3h = psr_prot = 0
    cml = gbp = 0.0
    for p in restore_plan["plans"]:
        w = wo.get(p["damaged_sid"])
        t_fix = (w or {}).get("repair_done_min") or 480
        t_res = p["restore_minutes"]
        off += p["customers"]
        sched = p.get("schedule")
        if sched is None:
            sched = ([{"t": t_res, "customers": p["customers_restored"], "psr": p["psr_customers"] - p["psr_residual"]}]
                     if p["customers_restored"] and t_res is not None else [])
        lost = sum(x["customers"] * x["t"] for x in sched) + p["residual_customers"] * t_fix
        cml += lost
        for x in sched:
            if x["t"] <= 60:
                r1h += x["customers"]
            if x["t"] <= 180:
                r3h += x["customers"]
            if x["t"] <= PSR_HORIZON_MIN:
                psr_prot += x["psr"]
        gens = (w or {}).get("generators") or []
        if gens and p["residual_customers"]:
            # customers carried by generators from the time they are on site (1.5 kVA each)
            in_time = sum(float(g["kva"] or 0) for g in gens if g["on_site_min"] <= PSR_HORIZON_MIN)
            t_gen = max(g["on_site_min"] for g in gens)
            on_gen = min(p["residual_customers"], sum(float(g["kva"] or 0) for g in gens) / ADMD_KW)
            lost -= max(0.0, on_gen * (t_fix - t_gen))
            cml -= max(0.0, on_gen * (t_fix - t_gen))
            if p["psr_residual"]:
                psr_prot += int(p["psr_residual"] * min(1.0, in_time / (p["psr_residual"] * ADMD_KW)))
        if p["customers"]:
            gbp += gbp_item.get(p["damaged_sid"], 0.0) * lost / (p["customers"] * 240.0)
    return {"customers_off": int(off), "customers_restored_1h": int(r1h), "customers_restored_3h": int(r3h),
            "psr_protected": int(psr_prot), "psr_protected_est": int(psr_prot),
            "cml_expected": int(round(cml)), "gbp_expected": int(round(gbp)),
            "sorties": len(mission_plan["sorties"]), "work_orders": len(dispatch_plan["work_orders"]),
            "generators": sum(len(w.get("generators") or []) for w in dispatch_plan["work_orders"])}


def plan_all(risk_result: dict, variant: str | dict, top_n: int = 12, seed: str = DEFAULT_SEED,
             run_id: str = "R1") -> dict:
    """Whole deterministic chain for one variant (tests, fallbacks, previews)."""
    var = _variant(variant)
    m = plan_mission(risk_result, var, top_n)
    f = simulate_findings(m, risk_result, seed)
    r = plan_restore(f, var, risk_result=risk_result)
    d = plan_dispatch(f, r, var, run_id, risk_result)
    return {"mission": m, "findings": f, "restore": r, "dispatch": d,
            "metrics": variant_metrics(m, f, r, d, risk_result)}


# ------------------------------------------------------------------------- objective guard (agent re-orders)

def objective(variant: str | dict, m: dict) -> tuple:
    """Comparable tuple, higher is better, for the variant's own objective."""
    if _variant(variant)["id"] == "psr_first":
        return (m["psr_protected"], -m["cml_expected"])
    return (-m["cml_expected"], m["customers_restored_1h"])


def why_worse(variant: str | dict, mine: dict, planner: dict) -> str:
    """Plain-English reason an agent's order is worse than the planner's, for the variant's objective."""
    if _variant(variant)["id"] == "psr_first":
        if mine["psr_protected"] < planner["psr_protected"]:
            return (f"your order protects fewer PSR customers ({mine['psr_protected']:,} vs "
                    f"{planner['psr_protected']:,})")
        return (f"your order loses more customer minutes ({mine['cml_expected']:,} vs "
                f"{planner['cml_expected']:,})")
    if mine["cml_expected"] > planner["cml_expected"]:
        return (f"your order loses more customer minutes ({mine['cml_expected']:,} vs "
                f"{planner['cml_expected']:,})")
    return (f"your order restores fewer customers within an hour ({mine['customers_restored_1h']:,} vs "
            f"{planner['customers_restored_1h']:,})")


def metrics_for_mission(mission: dict, risk: dict, variant: str | dict, seed: str = DEFAULT_SEED) -> dict:
    var = _variant(variant)
    f = simulate_findings(mission, risk, seed)
    r = plan_restore(f, var, risk_result=risk)
    d = plan_dispatch(f, r, var, risk_result=risk)
    return variant_metrics(mission, f, r, d, risk)


def metrics_for_restore(findings: list[dict], variant: str | dict, order: list[str] | None, risk: dict | None) -> dict:
    var = _variant(variant)
    r = plan_restore(findings, var, order=order, risk_result=risk)
    d = plan_dispatch(findings, r, var, risk_result=risk)
    return variant_metrics({"sorties": []}, findings, r, d, risk)
