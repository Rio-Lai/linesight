"""Demo storm (fictional preset or a user-drawn track): track, gust field and spans in its path.

Gust model: a core of peak gust moves along the track; gust decays as a Gaussian with distance from the core, scaled
so that `radius_km` is the distance at which the gust falls to DAMAGE_MS (24 m/s). The front is elongated across the
track (cross-track reach is ELONG times the along-track reach).
"""
from __future__ import annotations

import math
from typing import Iterable

import numpy as np

from . import config, geo

DAMAGE_MS = 24.0
PEAK_MS = 38.0
ELONG = 1.5
_K = math.log(PEAK_MS / DAMAGE_MS)  # gust == DAMAGE_MS at d_eff == radius

# SW -> NE across the area, Forest of Dean towards Bromsgrove, bending east across Herefordshire and Worcestershire.
PRESET_WAYPOINTS = [(51.72, -2.88), (51.98, -2.66), (52.17, -2.48), (52.22, -2.22), (52.30, -2.05)]
PRESET_RADIUS_KM = 15.0

_KM_LAT = 110.54
_KM_LON = 111.32 * math.cos(math.radians(geo.LAT0))


def _km(lat, lon):
    return (np.asarray(lon, float) - geo.LON0) * _KM_LON, (np.asarray(lat, float) - geo.LAT0) * _KM_LAT


def _resample(waypoints: list[tuple[float, float]], n: int) -> np.ndarray:
    pts = np.array(waypoints, float)
    seg = np.hypot(np.diff(pts[:, 0]) * _KM_LAT, np.diff(pts[:, 1]) * _KM_LON)
    cum = np.concatenate([[0], np.cumsum(seg)])
    s = np.linspace(0, cum[-1], n)
    return np.stack([np.interp(s, cum, pts[:, 0]), np.interp(s, cum, pts[:, 1])], axis=1)


def make_storm(waypoints: Iterable[tuple[float, float]] | None = None, radius_km: float = PRESET_RADIUS_KM,
               peak_ms: float = PEAK_MS, name: str | None = None) -> dict:
    """Build a storm from lat/lon waypoints (default: the preset). Track is sampled every 1 s over 0..90."""
    custom = waypoints is not None
    wps = [(float(a), float(b)) for a, b in (waypoints or PRESET_WAYPOINTS)]
    if len(wps) < 2:
        raise ValueError("a storm track needs at least two waypoints")
    n = int(config.STORY_SECONDS) + 1
    pos = _resample(wps, n)
    track = []
    for i in range(n):
        j0, j1 = max(i - 1, 0), min(i + 1, n - 1)
        hd = geo.bearing_deg(pos[j0][0], pos[j0][1], pos[j1][0], pos[j1][1])
        f = i / (n - 1)
        peak = peak_ms * (0.86 + 0.14 * math.sin(math.pi * f))          # builds then eases
        track.append({"t": float(i), "lat": round(float(pos[i][0]), 5), "lon": round(float(pos[i][1]), 5),
                      "radius_km": round(radius_km * (0.9 + 0.2 * math.sin(math.pi * f)), 1),
                      "peak_gust_ms": round(peak, 1), "heading_deg": round(hd, 0)})
    return {"name": name or (f"{config.STORM_NAME} (custom track)" if custom else config.STORM_NAME),
            "start_iso": config.STORM_START_ISO, "end_iso": config.STORM_END_ISO,
            "story_seconds": config.STORY_SECONDS, "damage_threshold_ms": DAMAGE_MS,
            "waypoints": [list(w) for w in wps], "track": track}


def preset() -> dict:
    return make_storm()


def _gust_matrix(storm: dict, lat, lon) -> np.ndarray:
    """gust[i_track, i_point]"""
    tr = storm["track"]
    px, py = _km(lat, lon)
    px, py = np.atleast_1d(px), np.atleast_1d(py)
    out = np.empty((len(tr), len(px)))
    for i, s in enumerate(tr):
        cx, cy = _km(s["lat"], s["lon"])
        hd = math.radians(s["heading_deg"])
        ux, uy = math.sin(hd), math.cos(hd)  # along-track unit (east, north)
        dx, dy = px - cx, py - cy
        along = dx * ux + dy * uy
        cross = -dx * uy + dy * ux
        d2 = (along / s["radius_km"]) ** 2 + (cross / (s["radius_km"] * ELONG)) ** 2
        out[i] = s["peak_gust_ms"] * np.exp(-_K * d2)
    return out


def gust_at(lat: float, lon: float, t: float, storm: dict | None = None) -> float:
    storm = storm or preset()
    tr = storm["track"]
    t = min(max(t, 0.0), tr[-1]["t"])
    i = int(t)
    j = min(i + 1, len(tr) - 1)
    w = t - i
    sub = {"track": [tr[i], tr[j]]}
    g = _gust_matrix(sub, lat, lon)[:, 0]
    return float(g[0] * (1 - w) + g[1] * w)


def max_gust(lat: float, lon: float, storm: dict | None = None) -> tuple[float, float]:
    """(peak gust in m/s at this point, story time of that peak)."""
    storm = storm or preset()
    g = _gust_matrix(storm, lat, lon)[:, 0]
    i = int(np.argmax(g))
    return float(g[i]), float(storm["track"][i]["t"])


def segments_in_path(storm: dict, network: dict, threshold: float = DAMAGE_MS, spans_only: bool = True) -> list[dict]:
    """Segments whose max gust >= threshold: [{sid, line_sid, voltage, type, lat, lon, t_hit, t_peak, gust_ms}].
    t_hit is the first story second at which the gust reaches the threshold. Overhead spans only by default."""
    segs = [s for s in network["segments"] if not spans_only or s["type"] == "ohl"]
    if not segs:
        return []
    lat = np.array([s["lat"] for s in segs])
    lon = np.array([s["lon"] for s in segs])
    g = _gust_matrix(storm, lat, lon)
    gmax = g.max(axis=0)
    tpk = g.argmax(axis=0)
    first = (g >= threshold).argmax(axis=0)
    ts = [t["t"] for t in storm["track"]]
    out = []
    for k in np.nonzero(gmax >= threshold)[0]:
        s = segs[k]
        out.append({"sid": s["sid"], "line_sid": s["line_sid"], "voltage": s["voltage"], "type": s["type"],
                    "lat": s["lat"], "lon": s["lon"], "t_hit": float(ts[first[k]]), "t_peak": float(ts[tpk[k]]),
                    "gust_ms": round(float(gmax[k]), 1)})
    out.sort(key=lambda r: r["t_hit"])
    return out
