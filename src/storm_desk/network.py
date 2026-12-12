"""Network snapshot for the map (PLAN.md GET /api/network), cached to data/cache/network.json."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from . import config, geo
from .db import records

CACHE_FILE = config.CACHE_DIR / "network.json"
_VEG_RANK = {"compliant": 1, "cut_due": 2, "overdue": 3}
STORM_CAUSES = ("storm damage", "vegetation", "lightning")
_mem: dict | None = None


def _r(x, n=5):
    return None if x is None else round(float(x), n)


def _kind_of(labels: list[str]) -> str:
    if "HVFeeder" in labels:
        return "hv_feeder"
    return "c33" if "Circuit33kV" in labels else "c132"


def build_network(force: bool = False) -> dict:
    global _mem
    if not force:
        if _mem is not None:
            return _mem
        if CACHE_FILE.exists():
            _mem = json.loads(CACHE_FILE.read_text())
            return _mem

    subs = records(
        "MATCH (s:Substation) WHERE s:GridSupplyPoint OR s:BulkSupplyPoint OR s:PrimarySubstation "
        "RETURN s.sid AS sid, s.name AS name, labels(s) AS lb, s.lat AS lat, s.lon AS lon, "
        "s.customers_served AS cs, s.headroom_mw AS hr, s.firm_capacity_mw AS fc")
    substations = []
    for s in subs:
        kind = "gsp" if "GridSupplyPoint" in s["lb"] else "bsp" if "BulkSupplyPoint" in s["lb"] else "primary"
        substations.append({"sid": s["sid"], "name": s["name"], "kind": kind, "lat": _r(s["lat"]), "lon": _r(s["lon"]),
                            "customers_served": s["cs"], "headroom_mw": _r(s["hr"], 2), "firm_capacity_mw": _r(s["fc"], 2)})
    sub_by = {s["sid"]: s for s in substations}

    # lines (feeders and circuits) with their upstream node
    ln = records(
        "MATCH (l)-[:FED_FROM]->(u) WHERE l:HVFeeder OR l:Circuit33kV OR l:Circuit132kV "
        "RETURN l.sid AS sid, l.name AS name, labels(l) AS lb, l.voltage AS v, l.customers_served AS cs, "
        "u.sid AS usid")
    lines = {}
    for r in ln:
        kind = _kind_of(r["lb"])
        lines[r["sid"]] = {"sid": r["sid"], "name": r["name"], "kind": kind,
                           "voltage": r["v"] or {"hv_feeder": "11kV", "c33": "33kV", "c132": "132kV"}[kind],
                           "from_sid": r["usid"], "customers_served": r["cs"], "segments": [], "coords": []}

    # segments with parent line
    raw = records(
        "MATCH (l)-[:HAS_SEGMENT]->(s:Segment) "
        "RETURN s.sid AS sid, s.name AS name, s.code AS code, l.sid AS lsid, s.seq AS seq, labels(s) AS lb, "
        "s.voltage AS v, s.lat AS lat, s.lon AS lon, s.health_index AS hi, s.hi_band AS band, "
        "s.length_km AS len, s.year_installed AS yr, s.construction AS con")
    veg = {}
    for v in records("MATCH (v:VegetationSurvey)-[:ON_SEGMENT]->(s:Segment) RETURN s.sid AS sid, v.status AS st"):
        if _VEG_RANK.get(v["st"], 0) > _VEG_RANK.get(veg.get(v["sid"]), 0):
            veg[v["sid"]] = v["st"]
    alarms = {a["sid"] for a in records(
        "MATCH (a:SensorChannel)-[:FOR_ASSET]->(s:Segment) WHERE a.alarm = true RETURN s.sid AS sid")}
    sf: dict[str, int] = {}
    for f in records(
            "MATCH (f:Fault)-[:ON_ASSET]->(s:Segment) OPTIONAL MATCH (f)-[:CAUSED]->(o:Outage)-[:DURING]->(w:WeatherEvent) "
            "RETURN s.sid AS sid, f.cause AS cause, w.sid AS wx"):
        if f["wx"] or f["cause"] in STORM_CAUSES:
            sf[f["sid"]] = sf.get(f["sid"], 0) + 1

    segments = []
    for r in sorted(raw, key=lambda r: (r["lsid"], r["seq"] or 0)):
        if r["lat"] is None or r["lsid"] not in lines:
            continue
        sid = r["sid"]
        segments.append({
            "sid": sid, "name": r["name"], "code": r["code"], "line_sid": r["lsid"], "seq": r["seq"],
            "type": "ohl" if "OverheadLineSegment" in r["lb"] else "cable", "voltage": r["v"],
            "lat": _r(r["lat"]), "lon": _r(r["lon"]), "health_index": _r(r["hi"], 2), "hi_band": r["band"],
            "length_km": _r(r["len"], 3), "year_installed": r["yr"], "construction": r["con"],
            "veg_status": veg.get(sid), "alarm": sid in alarms, "storm_faults": sf.get(sid, 0)})
        lines[r["lsid"]]["segments"].append(sid)
        lines[r["lsid"]]["coords"].append([_r(r["lat"]), _r(r["lon"])])

    # polylines: upstream substation first (and the downstream substation last for circuits)
    down = {}
    for r in records("MATCH (d:Substation)-[:FED_FROM]->(c) WHERE c:Circuit33kV OR c:Circuit132kV "
                     "RETURN c.sid AS c, d.sid AS d"):
        down.setdefault(r["c"], []).append(r["d"])
    for l in lines.values():
        up = sub_by.get(l["from_sid"])
        if up and up["lat"] is not None:
            l["coords"].insert(0, [up["lat"], up["lon"]])
        if l["kind"] != "hv_feeder":
            ds = [sub_by[d] for d in down.get(l["sid"], []) if d in sub_by and sub_by[d]["lat"] is not None]
            l["to_sid"] = ds[0]["sid"] if ds else None
            if ds:
                l["coords"].append([ds[0]["lat"], ds[0]["lon"]])
            if l["customers_served"] is None:
                l["customers_served"] = sum(d["customers_served"] or 0 for d in ds) or None
        l["segments_n"] = len(l["segments"])
    lines = {k: v for k, v in lines.items() if len(v["coords"]) >= 2}

    depots = [{"sid": d["sid"], "name": d["name"], "lat": _r(d["lat"]), "lon": _r(d["lon"])} for d in records(
        "MATCH (d:Depot) RETURN d.sid AS sid, d.name AS name, d.lat AS lat, d.lon AS lon")]

    nop_rows: dict[str, dict] = {}
    for r in records("MATCH (n:NormallyOpenPoint)-[:CONNECTS]->(x) RETURN n.sid AS sid, n.code AS code, "
                     "n.remote_controlled AS rc, x.sid AS x"):
        nop_rows.setdefault(r["sid"], {"sid": r["sid"], "code": r["code"], "remote_controlled": bool(r["rc"]),
                                       "connects": []})["connects"].append(r["x"])
    nops = []
    for n in nop_rows.values():
        pts = [lines[x]["coords"] for x in n["connects"] if x in lines]
        if len(pts) >= 2:
            a, b = pts[0], pts[1]
            best = min(((geo.haversine_km(p[0], p[1], q[0], q[1]), p, q) for p in a for q in b), key=lambda t: t[0])
            lat, lon = (best[1][0] + best[2][0]) / 2, (best[1][1] + best[2][1]) / 2
        elif pts:
            lat, lon = pts[0][len(pts[0]) // 2]
        else:
            continue
        nops.append({"sid": n["sid"], "code": n["code"], "lat": _r(lat), "lon": _r(lon),
                     "remote_controlled": n["remote_controlled"], "connects": n["connects"]})

    # fall back to centroid of segments for any substation without coordinates
    cen: dict[str, list] = {}
    for s in segments:
        cen.setdefault(s["line_sid"], []).append((s["lat"], s["lon"]))
    for s in substations:
        if s["lat"] is None:
            pts = [p for l in lines.values() if l["from_sid"] == s["sid"] for p in cen.get(l["sid"], [])]
            if pts:
                s["lat"], s["lon"] = _r(sum(p[0] for p in pts) / len(pts)), _r(sum(p[1] for p in pts) / len(pts))
    substations = [s for s in substations if s["lat"] is not None]

    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "projection": {"lat0": geo.LAT0, "lon0": geo.LON0, "metres_per_unit": geo.METRES_PER_UNIT},
           "substations": substations, "lines": list(lines.values()), "segments": segments,
           "depots": depots, "nops": nops}
    CACHE_FILE.write_text(json.dumps(out, separators=(",", ":")))
    _mem = out
    return out


if __name__ == "__main__":
    n = build_network(force=True)
    print({k: len(v) for k, v in n.items() if isinstance(v, list)}, f"{CACHE_FILE.stat().st_size/1e3:.0f} kB")
