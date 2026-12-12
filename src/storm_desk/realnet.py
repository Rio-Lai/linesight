"""Simplified j25 Herefordshire optimiser layer + stats card, cached to data/cache/realnet.json."""
from __future__ import annotations

import json
import statistics
from typing import Any

from . import config

CACHE = config.CACHE_DIR / "realnet.json"
LICENCE = "OpenStreetMap data (c) OpenStreetMap contributors, ODbL"


def _dp(pts: list[list[float]], eps: float) -> list[list[float]]:
    """Douglas-Peucker on lon/lat (eps in degrees), iterative."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        ax, ay = pts[a]; bx, by = pts[b]
        dx, dy = bx - ax, by - ay
        den = dx * dx + dy * dy
        dmax, idx = 0.0, -1
        for i in range(a + 1, b):
            px, py = pts[i]
            if den == 0:
                d = ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / den))
                d = ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5
            if d > dmax:
                dmax, idx = d, i
        if dmax > eps and idx > 0:
            keep[idx] = True
            stack.append((a, idx)); stack.append((idx, b))
    return [p for p, k in zip(pts, keep) if k]


def _r(pts: list[list[float]]) -> list[list[float]]:
    return [[round(p[0], 5), round(p[1], 5)] for p in pts]


def build() -> dict[str, Any]:
    d = config.REALNET_DIR
    hubs = json.loads((d / "hubs.geojson").read_text())
    units = json.loads((d / "work_units.geojson").read_text())
    routes = json.loads((d / "routes.geojson").read_text())
    licence = LICENCE

    hf = hubs["features"]
    sel = [f for f in hf if f["properties"].get("selected")]
    hub_out = [{"id": f["properties"]["hub_id"], "name": f["properties"].get("name"), "kind": f["properties"].get("kind"),
                "lon": round(f["geometry"]["coordinates"][0], 5), "lat": round(f["geometry"]["coordinates"][1], 5),
                "sorties": f["properties"].get("sorties") or 0, "work_units": f["properties"].get("work_units") or 0,
                "line_km": round(f["properties"].get("line_km") or 0, 2)} for f in sel]

    total_m = sum(f["properties"].get("length_m") or 0 for f in units["features"])
    unit_out = []
    for f in units["features"]:
        pts = f["geometry"]["coordinates"]
        simp = _r(_dp(pts, 0.00004))
        unit_out.append({"v": f["properties"].get("voltage_class"), "c": simp})

    rp = [f["properties"] for f in routes["features"]]
    insp = sum(p.get("inspected_km") or 0 for p in rp)
    flown = sum(p.get("flown_km") or 0 for p in rp)
    e_kwh = sum(p.get("energy_Wh") or 0 for p in rp) / 1000
    share = [p["share_of_usable_energy"] for p in rp if p.get("share_of_usable_energy") is not None]
    times = [p["time_min"] for p in rp if p.get("time_min") is not None]
    # routes: heavily simplified, hub->sortie summary lines (keep the longest 400 to stay small)
    route_out = []
    for f in routes["features"]:
        p = f["properties"]
        route_out.append({"h": p["hub_id"], "e": round(p.get("energy_Wh") or 0, 1), "k": round(p.get("flown_km") or 0, 2),
                          "c": _r(_dp(f["geometry"]["coordinates"], 0.0006))})
    route_out.sort(key=lambda r: -r["k"])
    route_out = route_out[:400]

    stats = {
        "total_line_km": round(total_m / 1000, 1),
        "hubs_total": len(hf), "hubs_selected": len(sel),
        "sorties": len(rp),
        "flight_energy_kwh": round(e_kwh, 2),
        "mean_share_of_usable_energy": round(statistics.mean(share), 3) if share else None,
        "median_sortie_min": round(statistics.median(times), 2) if times else None,
        "inspected_km": round(insp, 1), "flown_km": round(flown, 1),
        "inspected_vs_flown": round(insp / flown, 3) if flown else None,
        "work_units": len(units["features"]),
        "licence": licence, "run_id": hubs.get("metadata", {}).get("run_id"),
        "brief_figures": {"line_km": 3393, "hubs": 356, "sorties": 2432},
        "note": "Output of the separate Herefordshire optimiser; Storm Desk displays it, it does not reproduce it.",
    }
    out = {"stats": stats, "hubs": hub_out, "work_units": unit_out, "routes": route_out}
    CACHE.write_text(json.dumps(out, separators=(",", ":")))
    return out


def get() -> dict[str, Any]:
    if CACHE.exists():
        return json.loads(CACHE.read_text())
    return build()


if __name__ == "__main__":
    o = build()
    print(json.dumps(o["stats"], indent=1), CACHE.stat().st_size / 1e6, "MB")
