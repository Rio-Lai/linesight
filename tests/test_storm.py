import pytest

from storm_desk import storm
from storm_desk.db import records
from storm_desk.network import build_network


@pytest.fixture(scope="module")
def inpath():
    n = build_network()
    return {s["sid"] for s in storm.segments_in_path(storm.preset(), n)}, n


def test_track_shape():
    st = storm.preset()
    tr = st["track"]
    assert len(tr) == 91 and tr[0]["t"] == 0 and tr[-1]["t"] == 90
    assert tr[0]["lat"] < tr[-1]["lat"] and tr[0]["lon"] < tr[-1]["lon"]  # SW -> NE
    assert {"t", "lat", "lon", "radius_km", "peak_gust_ms", "heading_deg"} <= set(tr[0])


def test_gust_field():
    st = storm.preset()
    mid = st["track"][45]
    assert storm.gust_at(mid["lat"], mid["lon"], 45, st) > 35
    assert storm.gust_at(mid["lat"] + 1.0, mid["lon"], 45, st) < 5
    g, t = storm.max_gust(mid["lat"], mid["lon"], st)
    assert g >= 35 and abs(t - 45) <= 2


def test_custom_track():
    st = storm.make_storm([(51.7, -2.9), (52.0, -2.0)])
    assert len(st["track"]) == 91
    assert storm.max_gust(51.85, -2.45, st)[0] > 30


def test_coverage(inpath):
    ids, n = inpath
    ohl = [s for s in n["segments"] if s["type"] == "ohl"]
    frac = len(ids) / len(ohl)
    assert 0.35 <= frac <= 0.60, frac

    def spans(cy, p):
        return [r["s"] for r in records(cy, p)]
    brom = spans("MATCH (p:PrimarySubstation {sid:$p})-[:FED_FROM]->(c:Circuit33kV)-[:HAS_SEGMENT]->(s:OverheadLineSegment) "
                 "RETURN c.sid AS c, s.sid AS s", {"p": "pss:bromyard"})
    assert brom and all(s in ids for s in brom)
    pers = spans("MATCH (p:PrimarySubstation {sid:$p})<-[:FED_FROM]-(f:HVFeeder)-[:HAS_SEGMENT]->(s:OverheadLineSegment) "
                 "RETURN f.sid AS f, s.sid AS s", {"p": "pss:pershore"})
    assert pers and sum(s in ids for s in pers) / len(pers) > 0.8
    here = [s for s in n["segments"] if s["type"] == "ohl" and 51.95 < s["lat"] < 52.35 and -3.1 < s["lon"] < -2.5]
    assert sum(s["sid"] in ids for s in here) / len(here) > 0.6
