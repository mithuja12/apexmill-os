"""Action agent "Find a fix": fixed menu, simulation-tested results, ranking rule, no-key fallback."""
import pytest

from factory import fixes_4tu as fx
from factory import promise_4tu as p4

pytestmark = pytest.mark.skipif(not p4.available(), reason="data/external/Production_Data.csv not present")


def _order_with_rework():
    for oid in fx.at_risk():
        if fx.order_facts(oid)["rework_steps_left"]:
            return oid
    pytest.skip("no at-risk order with rework ahead")


def test_doing_nothing_changes_nothing():
    oid = fx.at_risk()[0]
    r = fx.evaluate(oid, ())
    assert r["days_sooner"] == 0 and r["hurts"] == [] and r["label"] == "Do nothing"


def test_faster_rework_helps_an_order_with_rework_ahead():
    r = fx.evaluate(_order_with_rework(), ("faster_rework",))
    assert r["days_sooner"] > 0


def test_unknown_actions_are_ignored():
    oid = fx.at_risk()[0]
    assert fx.evaluate(oid, ("buy_a_robot",))["label"] == "Do nothing"


def test_rank_puts_side_effects_last():
    a = {"hurts": [{"order": "x"}], "days_sooner": 9.0, "kind": "free"}
    b = {"hurts": [], "days_sooner": 2.0, "kind": "investment"}
    c = {"hurts": [], "days_sooner": 2.0, "kind": "free"}
    assert fx.rank([a, b, c]) == [c, b, a]


def test_agent_without_gemini_tries_every_action(monkeypatch):
    from rfq import agent, llm
    monkeypatch.setattr(llm, "demo_mode", lambda: True)
    out = agent.find_fix(_order_with_rework())
    assert out["source"] == "template" and len(out["results"]) >= len(fx.actions())
    assert out["results"][0]["days_sooner"] >= out["results"][-1]["days_sooner"] or out["results"][-1]["hurts"]


def test_agent_drops_off_menu_actions_and_always_tests_every_single_action(monkeypatch):
    from rfq import agent, llm
    monkeypatch.setattr(llm, "demo_mode", lambda: False)
    replies = iter([{"proposals": [{"actions": ["prioritise", "teleport"], "why": "go first"},
                                   {"actions": ["hire_100_people"], "why": "x"}]},
                    {"proposals": []}])
    monkeypatch.setattr(llm, "generate_json", lambda prompt, *a, **k: next(replies))
    monkeypatch.setattr(llm, "generate_text", lambda prompt: "Speed up rework.")
    out = agent.find_fix(_order_with_rework())
    assert out["source"] == "gemini"
    tested = [r["actions"] for r in out["results"]]
    assert sorted(tested) == sorted((a,) for a in fx.actions())   # nothing off the menu, nothing missed or repeated
    assert out["results"] == fx.rank(out["results"])
    assert out["recommendation"] == "Speed up rework."


def test_system_check_passes_on_the_real_data(monkeypatch):
    from portal import syscheck
    from rfq import llm
    monkeypatch.setattr(llm, "api_key", lambda: None)
    results = {name: ok for name, ok, _ in syscheck.run_all()}
    assert all(ok for name, ok in results.items() if name not in syscheck.OPTIONAL), results


def test_find_a_fix_and_the_overview_agree_on_late_orders():
    from factory.promise_4tu_view import open_orders
    seen = open_orders().set_index("Work order")["Late risk"]
    assert set(fx.at_risk()) == set(seen[seen >= 50].index)
    for oid in seen.index:
        assert abs(100 * fx.order_facts(oid)["chance_of_being_late"] - seen[oid]) <= 1   # rounding only
