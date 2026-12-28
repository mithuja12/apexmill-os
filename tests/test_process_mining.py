"""Process Mining Lab engine: data variety, filters, discovery algorithms, quality, conformance, root cause."""
import pytest

from process_mining import mining as m


@pytest.fixture(scope="module")
def log():
    return m.history_log()


def test_history_has_real_process_variety(log):
    ev, cases = log
    s = m.log_summary(ev, cases)
    assert s["cases"] == 300 and s["activities"] == 12
    assert s["variants"] >= 20, "routes per part family + deviations should give many variants"
    vt = m.variants_table(cases)
    assert vt["share"].iloc[0] < 0.5 and abs(vt["share"].sum() - 1) < 1e-9


def test_filters_narrow_the_log(log):
    ev, cases = log
    ev2, c2 = m.apply_filter(ev, cases, m.LogFilter(materials=("SS 316",), rush="Normal only"))
    assert set(c2["material"]) == {"SS 316"} and not c2["is_rush"].any()
    assert set(ev2["case_id"]) == set(c2["case_id"])
    _, c3 = m.apply_filter(ev, cases, m.LogFilter(variant_coverage=0.5))
    assert c3["variant"].nunique() < cases["variant"].nunique()


@pytest.mark.parametrize("algo", [k for k in m.ALGORITHMS if k != "dfg"])
def test_every_algorithm_discovers_a_scored_petri_net(log, algo):
    ev, _ = log
    model = m.discover(ev, algo, {})
    q = m.quality(ev, model)
    for k in ("fitness", "precision", "generalization", "simplicity", "f1"):
        assert 0.0 <= q[k] <= 1.0, (algo, k, q[k])
    dot = m.petri_to_dot(model, ev["activity"].value_counts().to_dict())
    assert dot.startswith("digraph") and "->" in dot


def test_algorithms_show_the_fitness_precision_trade_off(log):
    comp = m.compare_algorithms(log[0])
    assert "ILP Miner" not in comp.index                       # ILP dropped by team decision (not benchmarked)
    assert comp.loc["Inductive Miner (IMf)", "f1"] > comp.loc["Alpha Miner", "f1"]


def test_noise_threshold_trades_fitness_for_precision(log):
    sw = m.noise_sweep(log[0], values=(0.0, 0.2))
    assert sw.loc[0, "fitness"] >= sw.loc[1, "fitness"]
    assert sw.loc[1, "precision"] > sw.loc[0, "precision"]


def test_dfg_sliders_hide_arrows(log):
    ev, _ = log
    full = m.discover(ev, "dfg", {})
    slim = m.discover(ev, "dfg", {"paths_pct": 0.3})
    assert len(slim.dfg[0]) < len(full.dfg[0])


def test_conformance_finds_the_planted_deviations(log):
    ev, cases = log
    diag = m.alignment_diagnostics(ev, m.reference_model())
    assert 0.5 < diag["is_fit"].mean() < 1.0
    dev = m.deviation_counts(diag)
    found = set(zip(dev["type"].str.split(" ").str[0], dev["activity"]))
    assert ("Skipped", "Quality Inspection") in found          # rush orders shipped without inspection
    assert ("Unexpected", "Grinding and Polishing") in found   # re-polished after passivation
    assert any(a in ("Deburring", "CNC Bending") for _, a in found)   # bent before deburring
    skipped_qi = set(diag[diag["skipped"].map(lambda s: "Quality Inspection" in s)]["case_id"])
    assert skipped_qi <= set(cases.loc[cases["is_rush"], "case_id"])


def test_token_replay_and_timing(log):
    ev, _ = log
    tbr = m.token_replay_diagnostics(ev, m.reference_model())
    assert len(tbr) == 300 and 0.5 < tbr["fit"].mean() < 1.0
    td = m.timing_deviations(ev, zeta=3.0)
    assert set(td.columns) >= {"case_id", "from", "to", "z"} and (td["z"] >= 3.0).all()


def test_performance_resources_and_root_cause(log):
    ev, cases = log
    edges = m.performance_edges(ev)
    assert {"from", "to", "count", "mean_wait_h"} <= set(edges.columns)
    acts = m.activity_stats(ev)
    internal = acts.drop(index=["Material Procurement", "Passivation"])
    assert internal["avg_wait_h"].idxmax() == "CNC Bending"     # the planted bottleneck
    rs = m.resource_stats(ev)
    assert rs.loc["CNC Bending#1", "utilisation"] > 0.7
    h = m.handover_network(ev, 5)
    assert len(h) and (h["from"] != h["to"]).all()
    rc = m.root_causes(cases)
    rework = rc[(rc["attribute"] == "Had rework") & (rc["value"] == "yes")]
    assert len(rework) and rework["lift"].iloc[0] > 1.2


def test_variant_diff_describes_deviations():
    ref = m.REFERENCE_ROUTE
    assert m.variant_diff(" → ".join(ref), ref) == "standard route"
    no_qi = [s for s in ref if s != "Quality Inspection"]
    assert "skips Quality Inspection" in m.variant_diff(" → ".join(no_qi), ref)


def test_live_portal_log_is_minable():
    from portal import store
    con = store.connect()
    store.seed_demo(con)              # a fresh clone has no demo projects until the app has run once
    ev, cases = m.live_log(con)
    assert len(cases) >= 1 and set(ev["case_id"]) <= set(cases["case_id"])
    if len(ev):
        assert m.discover(ev, "inductive", {}).net is not None
