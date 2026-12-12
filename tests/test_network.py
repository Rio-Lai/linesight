import json

from storm_desk import geo
from storm_desk.network import CACHE_FILE, build_network


def test_network_counts_and_shape():
    n = build_network()
    assert CACHE_FILE.exists() and json.loads(CACHE_FILE.read_text())["projection"]["lat0"] == 52.0
    ohl = [s for s in n["segments"] if s["type"] == "ohl"]
    cab = [s for s in n["segments"] if s["type"] == "cable"]
    assert len(ohl) == 1182 and len(cab) == 1709
    assert len(n["lines"]) == 570 and len(n["nops"]) == 321 and len(n["depots"]) == 8
    kinds = {s["kind"] for s in n["substations"]}
    assert kinds == {"gsp", "bsp", "primary"}
    assert sum(1 for s in n["substations"] if s["kind"] == "primary") == 73
    assert sum(s["alarm"] for s in n["segments"]) == 1
    assert {s["veg_status"] for s in n["segments"]} <= {None, "compliant", "cut_due", "overdue"}
    assert any(s["storm_faults"] for s in n["segments"])


def test_lines_polylines_and_links():
    n = build_network()
    seg_ids = {s["sid"] for s in n["segments"]}
    for l in n["lines"]:
        assert len(l["coords"]) >= 2, l["sid"]
        assert all(sid in seg_ids for sid in l["segments"])
    sub = {s["sid"]: s for s in n["substations"]}
    f = next(l for l in n["lines"] if l["kind"] == "hv_feeder")
    assert f["coords"][0] == [sub[f["from_sid"]]["lat"], sub[f["from_sid"]]["lon"]]
    for nop in n["nops"][:50]:
        assert len(nop["connects"]) == 2


def test_projection_sane():
    n = build_network()
    for s in n["segments"]:
        x, z = geo.to_xz(s["lat"], s["lon"])
        assert abs(x) < 6500 and abs(z) < 6500
    for p in n["substations"]:
        x, z = geo.to_xz(p["lat"], p["lon"])
        assert abs(x) < 6500 and abs(z) < 6500
