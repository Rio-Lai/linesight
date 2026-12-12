"""Map projection (PLAN.md contract, mirrored in web/js/geo.js) and distances."""
from __future__ import annotations

import math

LAT0 = 52.0
LON0 = -2.45
METRES_PER_UNIT = 10.0
_KX = 111320.0 * math.cos(math.radians(LAT0))
_KZ = 110540.0


def to_xz(lat: float, lon: float) -> tuple[float, float]:
    """lat/lon -> map units (x east, z south)."""
    return ((lon - LON0) * _KX / METRES_PER_UNIT, -(lat - LAT0) * _KZ / METRES_PER_UNIT)


def to_latlon(x: float, z: float) -> tuple[float, float]:
    return (LAT0 - z * METRES_PER_UNIT / _KZ, LON0 + x * METRES_PER_UNIT / _KX)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360
