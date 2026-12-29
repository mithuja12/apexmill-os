"""4TU real factory: log, due-date rule, discovered simulation, Promise Check. Skipped without the CSV."""
from datetime import date, timedelta

import pandas as pd
import pytest

from contracts import OrderSpec
from factory import promise_4tu as p4

pytestmark = pytest.mark.skipif(not p4.available(), reason="data/external/Production_Data.csv not present")


def test_real_log_is_primary_shape():
    from process_mining import mining as m
    ev, cases = m.real_log()
    assert ev["case_id"].nunique() == 225 and len(cases) == 225
    assert {"wait_h", "process_h", "arrival_time", "is_rework"} <= set(ev.columns)
    assert {"part_name", "on_time", "variant", "lead_days"} <= set(cases.columns)


def test_due_date_rule_is_p75_of_part():
    c = p4.cases()
    hist = c[c["finish"] <= p4.CUTOFF]
    lead = hist.loc[hist["part"] == "Ballnut", "lead_h"].quantile(0.75)
    rel = pd.Timestamp("2012-03-05")
    assert p4.due_date_rule("Ballnut", rel) == rel + pd.Timedelta(hours=float(lead))


def test_model_mined_bottleneck_is_lapping():
    md = p4.model()
    assert md["bottlenecks"][0] == "Lapping"
    assert md["capacity"]["Lapping"] >= 1 and "Grinding Rework" in md["rework_activities"]


def test_today_is_cutoff_and_backlog_is_open_orders():
    assert p4.today() == date(2012, 4, 1)          # the day after the log ends
    assert 20 <= len(p4.backlog()) <= 60


def test_promise_check_contract():
    spec = OrderSpec("Ballnut", "", 50, date(2012, 3, 20))
    r = p4.run_promise_check(spec, n_runs=40)
    probs = list(r.on_time_probability.values())
    assert probs == sorted(probs) and 0 <= probs[0] <= probs[-1] <= 1
    assert r.p50_completion <= r.p90_completion
    better = p4.run_promise_check(spec, n_runs=40, improvements=["add_bottleneck_machine"])
    assert better.scenario == "add_bottleneck_machine"


def test_validation_is_reported_on_unseen_orders():
    per, s = p4.validate(runs=3)
    assert s["test_cases"] > 30 and 0 < s["spearman_rank"] <= 1
    assert "error_mean_pct" in per.columns


def test_report_section_survives_benchmark_rewrite(tmp_path):
    from process_mining import discover_sim as ds
    md = tmp_path / "BENCHMARK.md"
    md.write_text("# Title\n\nbody from benchmark.py\n")          # what run_benchmark() writes
    per, s = p4.validate(runs=3)
    ds.update_report(per, s, md)
    ds.update_report(per, s, md)                                  # twice: replaced, not duplicated
    text = md.read_text()
    assert text.startswith("# Title") and text.count(ds.START) == 1 and text.count(ds.NOTE_START) == 1
    assert "body from benchmark.py" in text and "Simulation validation" in text


def test_a_rush_order_or_a_better_factory_is_never_a_worse_answer():
    from factory.promise import probability_by
    due = p4.today() + timedelta(days=15)

    def chance(rush=False, imp=None):
        return probability_by(p4.run_promise_check(OrderSpec("Ballnut", "", 25, due, is_rush=rush), improvements=imp), due)
    normal = chance()
    assert chance(rush=True) >= normal
    for imp in ("add_bottleneck_machine", "add_second_bottleneck_machine", "faster_rework"):
        assert chance(imp=[imp]) >= normal
