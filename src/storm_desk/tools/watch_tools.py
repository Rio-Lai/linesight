"""Watch agent tools: storm summary and spans in the storm path (JSON-in, JSON-out)."""
from __future__ import annotations

from collections import Counter, defaultdict

from .. import geo, scoring, storm as storm_mod
from ..network import build_network
from ..agents.base import Tool


def compute_watch(storm: dict) -> dict:
    """The deterministic Watch result (event payload watch.result)."""
    net = build_network()
    segs = storm_mod.segments_in_path(storm, net, storm_mod.DAMAGE_MS)
    by_v = Counter(s["voltage"] for s in segs)
    return {"segments": [{"sid": s["sid"], "t_hit": s["t_hit"], "gust_ms": s["gust_ms"]} for s in segs],
            "summary": {"count": len(segs), "by_voltage": dict(by_v),
                        "overhead_spans_total": sum(1 for s in net["segments"] if s["type"] == "ohl")}}


def _area_of(net_idx: dict, sid: str) -> str:
    line = net_idx["seg"][sid]["line_sid"]
    prim = net_idx["feeder_primary"].get(line) or net_idx["circuit_primary"].get(line)
    return net_idx["sub"][prim]["name"].replace(" primary", "") if prim in net_idx["sub"] else line


def make_tools(storm: dict) -> list[Tool]:
    net = build_network()
    D = scoring._load()
    res = compute_watch(storm)
    seg_by = {s["sid"]: s for s in net["segments"]}

    def _compass(b: float) -> str:
        names = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"]
        i = int(((b + 22.5) % 360) // 45)
        return f"from the {names[(i + 4) % 8]} towards the {names[i]}"

    def storm_summary() -> dict:
        tr = storm["track"]
        return {"name": storm["name"], "start": storm["start_iso"], "end": storm["end_iso"],
                "story_seconds": storm["story_seconds"], "damage_threshold_ms": storm["damage_threshold_ms"],
                "path": [{"t": s["t"], "lat": s["lat"], "lon": s["lon"], "peak_gust_ms": s["peak_gust_ms"],
                          "radius_km": s["radius_km"]} for s in tr[:: max(1, len(tr) // 6)]],
                "direction": _compass(geo.bearing_deg(tr[0]["lat"], tr[0]["lon"], tr[-1]["lat"], tr[-1]["lon"])),
                "track_length_km": round(sum(geo.haversine_km(a["lat"], a["lon"], b["lat"], b["lon"])
                                             for a, b in zip(tr, tr[1:])), 0),
                "_note": f"Storm track read: {storm['name']}, peak gust {max(s['peak_gust_ms'] for s in tr):.0f} m/s"}

    def spans_in_path(group_by: str = "voltage") -> dict:
        segs = res["segments"]
        groups: dict[str, list] = defaultdict(list)
        for s in segs:
            full = seg_by[s["sid"]]
            key = full["voltage"] if group_by == "voltage" else _area_of(D, s["sid"]) if group_by == "area" \
                else f"t{int(s['t_hit'] // 15) * 15}-{int(s['t_hit'] // 15) * 15 + 15}s"
            groups[key].append(s)
        rows = [{"group": k, "spans": len(v), "first_hit_s": min(x["t_hit"] for x in v),
                 "last_hit_s": max(x["t_hit"] for x in v), "max_gust_ms": max(x["gust_ms"] for x in v)}
                for k, v in groups.items()]
        rows.sort(key=lambda r: -r["spans"])
        return {"total_in_path": len(segs), "overhead_spans_total": res["summary"]["overhead_spans_total"],
                "grouped_by": group_by, "groups": rows[:14],
                "_note": f"{len(segs)} overhead spans are in the path, grouped by {group_by}"}

    return [
        Tool("storm_summary", "Summary of the storm: name, times, track samples and peak gust.",
             {"type": "object", "properties": {}}, storm_summary),
        Tool("spans_in_path",
             "Overhead spans whose peak gust reaches the damage threshold, summarised. group_by: voltage, area (by "
             "primary substation) or time (15 s bands of story time).",
             {"type": "object", "properties": {"group_by": {"type": "string", "enum": ["voltage", "area", "time"]}}},
             spans_in_path),
    ]
