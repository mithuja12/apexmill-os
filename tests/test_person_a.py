"""Person A tests: product catalogue pricing (portal DB), similar jobs, explanation.
No Gemini calls; the catalogue uses a temporary SQLite file."""
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from contracts import LateOrderFacts, OrderSpec
from costing import catalog
from costing.similar import find_similar
from rfq.explain import template_explanation

TODAY = date(2026, 12, 16)


@pytest.fixture
def con(tmp_path):
    return catalog.connect(tmp_path / "test.db")


def test_catalogue_seeded(con):
    assert catalog.grades(con) == ["SS 304", "SS 316", "SS 430"]
    assert len(catalog.products(con)) == 10
    assert catalog.rates(con)["bend_each"] > 0


def test_product_matching(con):
    assert catalog.match_product(con, "stainless electrical enclosure box")[0] == "ENC-300"
    assert catalog.match_product(con, "anything", hint_code="BRK-L50") == ("BRK-L50", 1.0)
    assert catalog.match_product(con, "gear shaft")[0] is None


def test_rfq_size_scales_catalogue_features(con):
    base = catalog.product(con, "PNL-FOOD")
    f = catalog.merge_features(base, {"length_mm": 2400, "width_mm": 1200})
    assert f["cut_length_m"] == pytest.approx(base["cut_length_m"] * 2)
    assert f["finish_area_m2"] == pytest.approx(base["finish_area_m2"] * 4)


def test_price_is_deterministic_and_setup_spreads(con):
    f = catalog.merge_features(catalog.product(con, "BRK-L50"), {})
    p1, p2 = catalog.price(con, f, 100), catalog.price(con, f, 100)
    assert p1.unit_price == p2.unit_price
    assert catalog.price(con, f, 1000).unit_price < p1.unit_price
    assert p1.total_price == pytest.approx(p1.unit_price * 100)
    assert p1.unit_price == pytest.approx(p1.cost_per_part * 1.2)


def test_thin_welded_sheet_has_higher_rework(con):
    f = catalog.merge_features(catalog.product(con, "ENC-300"), {})
    thin = catalog.price(con, f, 50)
    thick = catalog.price(con, {**f, "thickness_mm": 3.0}, 50)
    assert thin.rework_probability == 0.30 and thick.rework_probability == 0.08


def test_316_costs_more_than_304(con):
    f = catalog.merge_features(catalog.product(con, "PNL-FOOD"), {})
    assert catalog.price(con, {**f, "grade": "SS 316"}, 50).unit_price > \
        catalog.price(con, {**f, "grade": "SS 304"}, 50).unit_price


def test_save_quote(con):
    f = catalog.merge_features(catalog.product(con, "JB-150"), {})
    qid = catalog.save_quote(con, "Test Co", "x.pdf", "JB-150", f, catalog.price(con, f, 20), "2027-01-10")
    assert catalog.recent_quotes(con)[0]["quote_id"] == qid


def test_similar_jobs_prefers_same_material_and_name():
    hist = pd.DataFrame({
        "order_id": ["O1", "O2", "O3"], "customer": ["a", "b", "c"],
        "part_name": ["Electrical enclosure", "Base plate", "Junction box enclosure"],
        "material": ["SS 304", "SS 430", "SS 304"],
        "quantity": [40, 100, 50], "on_time": [False, True, True], "rework_count": [1, 0, 0],
        "release_date": ["2026-09-01"] * 3, "completion_date": ["2026-09-20", "2026-09-10", "2026-09-15"],
    })
    s = find_similar(OrderSpec("Electrical enclosure", "SS 304", 50, TODAY), hist, k=2)
    assert list(s.table["order_id"]) == ["O1", "O3"]
    assert s.late_pct == 50.0 and s.avg_lead_days == 16.5


def test_template_explanation_uses_only_given_facts():
    f = LateOrderFacts("O42", 3.0, "CNC Bending", {"CNC Bending": 40.0, "Passivation": 12.0}, ["TIG Welding"], 5)
    text = template_explanation(f)
    assert "O42" in text and "40 h" in text and "5 jobs" in text


def test_promise_template_uses_only_facts():
    from rfq.explain import template_promise_explanation
    facts = {"order": "50 x Enclosure", "requested_date": "2026-09-28", "probability_on_time_by_requested_date": 0.38,
             "earliest_date_with_85pct_confidence": "2026-10-04", "stage_where_order_waits_longest": "CNC Bending",
             "factory_problems_affecting_this_order": ["Only one press brake."], "existing_orders_pushed_late": ["x"]}
    t = template_promise_explanation(facts)
    assert "38%" in t and "4 Oct" in t and "CNC Bending" in t and "1 current" in t



def test_promise_decision_rule():
    from datetime import date
    from rfq.promise_slots import decide
    assert decide(0.9, date(2012, 3, 20), 0)[0] == "Accept"
    assert decide(0.9, date(2012, 3, 20), 2)[0] == "Renegotiate"
    assert decide(0.4, date(2012, 4, 2), 0)[0] == "Renegotiate"
    assert decide(0.1, None, 0)[0] == "Reject"
