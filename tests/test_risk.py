import pytest

from storm_desk import scoring, storm
from storm_desk.agents import base, risk, watch
from storm_desk.network import build_network
from storm_desk.tools import risk_tools, watch_tools


@pytest.fixture(scope="module")
def wr():
    return watch_tools.compute_watch(storm.preset())


@pytest.fixture(scope="module")
def ranked(wr):
    return scoring.rank_candidates(wr, 40)


def test_item_shape(ranked):
    it = ranked[0]
    for k in ("rank", "id", "kind", "title", "sids", "score", "p_fail", "customers", "psr_customers", "gbp", "reasons",
              "path", "path_edges"):
        assert k in it, k
    assert set(it["gbp"]) == {"gs", "iis", "total"}
    assert all({"sid", "label", "name"} <= set(n) for n in it["path"])
    assert [i["rank"] for i in ranked] == list(range(1, len(ranked) + 1))
    assert {i["kind"] for i in ranked} >= {"span", "circuit_n1", "primary_asset"}


def test_primary_n1_and_asset_in_top15(ranked):
    top = ranked[:15]
    n1 = [i for i in top if i["kind"] == "circuit_n1" and "pss:bromyard" in i["sids"]]
    assert n1, [i["id"] for i in top]
    assert any("c33:73:seg2" in i["sids"] for i in n1)
    assert any("alarm" in r and "4100" in r.replace(",", "") for r in n1[0]["reasons"])
    assert any(i["kind"] == "primary_asset" and "pss:pershore" in i["sids"] and "xfmr:pershore:t2" in i["sids"] for i in top)


def test_top20_vegetation_and_storm_faults(ranked):
    top = ranked[:20]
    veg = [i for i in top if any("Vegetation survey overdue" in r for r in i["reasons"])]
    flt = [i for i in top if any("past storm/vegetation fault" in r for r in i["reasons"])]
    assert len(veg) >= 5 and len(flt) >= 5, (len(veg), len(flt))


def test_n1_not_dominant(ranked):
    assert sum(i['kind'] == 'circuit_n1' for i in ranked[:20]) <= 9
    assert any(i['kind'] == 'primary_asset' for i in ranked[:5])


def test_no_scenario_names_in_code():
    import inspect
    src = inspect.getsource(scoring) + inspect.getsource(risk) + inspect.getsource(risk_tools)
    for word in ("bromyard", "pershore", "darragh"):
        assert word not in src.lower().replace("storm darragh)", "")


def test_cypher_guard():
    r = risk_tools.guarded_cypher("MATCH (n:PrimarySubstation) RETURN n.sid AS sid")
    assert "LIMIT 40" in r["_cypher"] and len(r["rows"]) <= 40
    assert "error" in risk_tools.guarded_cypher("MATCH (n) SET n.x = 1 RETURN n")


def test_risk_fallback_without_key(wr, monkeypatch):
    monkeypatch.setattr(base.config, "HAS_API_KEY", False)
    events = []
    out = risk.run(wr, events.append)
    assert out["used_fallback"] and len(out["items"]) >= 12
    types = [e["type"] for e in events]
    assert types.count("risk.item") == len(out["items"]) and types[-1] == "risk.done"
    assert any(e.get("kind") == "fallback" for e in events)
    assert all("why" in i for i in out["items"])


def test_watch_fallback_without_key(monkeypatch):
    monkeypatch.setattr(base.config, "HAS_API_KEY", False)
    out = watch.run(storm.preset(), lambda e: None)
    assert out["summary"]["count"] > 400 and out["used_fallback"]


def test_agent_loop_with_fake_client(monkeypatch, wr):
    """Drive the real loop with a scripted fake Anthropic client (no network)."""
    from types import SimpleNamespace as NS
    monkeypatch.setattr(base.config, "HAS_API_KEY", True)
    cands = scoring.rank_candidates(wr, 40)
    script = [
        NS(stop_reason="tool_use", content=[NS(type="text", text="Ranking first."),
                                            NS(type="tool_use", id="t1", name="rank_candidates", input={"top": 5})]),
        NS(stop_reason="tool_use", content=[NS(type="tool_use", id="t2", name="submit_risk", input={
            "items": [{"id": cands[3]["id"], "why": "test"}, {"id": "bogus", "why": "x"}], "narrative": "n"})]),
    ]

    class FakeMessages:
        def __init__(self): self.calls = []
        def create(self, **kw):
            self.calls.append(kw)
            return script[len(self.calls) - 1]

    fake = NS(messages=FakeMessages())
    monkeypatch.setattr(base.anthropic, "Anthropic", lambda **k: fake)
    events = []
    out = risk.run(wr, events.append)
    assert not out["used_fallback"] and out["items"][0]["id"] == cands[3]["id"] and out["items"][0]["why"] == "test"
    assert fake.messages.calls[0]["tool_choice"] == {"type": "auto"}
    assert "thinking" not in fake.messages.calls[0] and "temperature" not in fake.messages.calls[0]
    sub = [t for t in fake.messages.calls[0]["tools"] if t["name"] == "submit_risk"][0]
    assert sub["strict"] is True and sub["input_schema"]["additionalProperties"] is False
    assert any(e.get("kind") == "tool_call" for e in events)


def test_flags_and_act_now(ranked):
    assert all("flags" in i and "act_now" in i and "action" in i for i in ranked)
    n1 = next(i for i in ranked if i["id"] == "n1:pss:bromyard")
    assert n1["act_now"] and "alarm" in n1["flags"] and n1["action"]
    ta = next(i for i in ranked if i["id"] == "asset:xfmr:pershore:t2")
    assert ta["act_now"] and {"alarm", "hi5"} <= set(ta["flags"]) and "inspection" in ta["action"]
    assert not any(i["act_now"] for i in ranked if i["kind"] == "span")
