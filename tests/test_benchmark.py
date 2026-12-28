"""Fast tests for process_mining/benchmark.py (the 4TU parts skip when the CSV is not downloaded)."""
import pandas as pd
import pytest

from process_mining import benchmark as b


@pytest.mark.parametrize("raw, expected", [
    ("Turning & Milling - Machine 4", "Turning & Milling"),
    ("Round Grinding - Manual", "Round Grinding"),
    ("Round Grinding - Q.C.", "Round Grinding Q.C."),
    ("SETUP     Turning & Milling - Machine 5", "Turning & Milling"),
    ("Setup - Machine 8", "Setup"),
    ("Round  Q.C.", "Round Q.C."),
    ("Fix - Machine 15M", "Fix"),
    ("Final Inspection Q.C.", "Final Inspection Q.C."),
])
def test_abstract_activity(raw, expected):
    assert b.abstract_activity(raw) == expected


def _toy():
    t = pd.Timestamp("2024-01-01")
    h = pd.Timedelta(hours=1)
    rows = [("A", "Cut", 0, 2), ("A", "Bend", 5, 6), ("A", "QC", 6, 7), ("A", "Bend Rework", 9, 10),
            ("B", "Cut", 1, 3), ("B", "Bend", 10, 12), ("B", "QC", 12, 13)]
    ev = pd.DataFrame([{"case_id": c, "activity": a, "start_time": t + s * h, "end_time": t + e * h,
                        "resource": a, "is_rework": "Rework" in a, "external": False} for c, a, s, e in rows])
    ev = b._add_timing(ev, 1.0)
    ev.attrs["hours_factor"] = 1.0
    return ev


def test_timing_and_bottleneck():
    ev = _toy()
    assert ev.loc[(ev.case_id == "B") & (ev.activity == "Bend"), "wait_h"].item() == 7
    st = b.stage_stats_generic(ev, min_visits=2)
    assert b.bottleneck(st) == "Bend"                 # Bend Rework waits too but is a rework stage
    assert not st.loc["Bend Rework", "eligible"]


def test_variants_and_back_edges():
    ev = _toy()
    v = b.variants(ev, None)
    assert v["cases"].sum() == 2 and len(v) == 2
    e = b.dfg_edges(ev)
    assert len(e) == 3                                 # Cut->Bend, Bend->QC, QC->Bend Rework
    f = b.dfg_filter_effect(e, (1, 2))
    assert f.loc[f.min_count == 2, "edges"].item() == 2


def test_selection_rule_prefers_sound_models():
    comp = pd.DataFrame([
        {"algorithm": "H", "parameter": "x", "key": "heuristics", "value": 0.5, "f1": 0.99, "sound": False,
         "simplicity": 0.9, "arcs": 10, "fitness": 1, "precision": 1, "error": "", "sound_check": "Woflan"},
        {"algorithm": "I", "parameter": "y", "key": "inductive", "value": 0.2, "f1": 0.90, "sound": True,
         "simplicity": 0.8, "arcs": 20, "fitness": 1, "precision": 0.8, "error": "", "sound_check": "tree"},
        {"algorithm": "I", "parameter": "z", "key": "inductive", "value": 0.3, "f1": 0.95, "sound": True,
         "simplicity": 0.5, "arcs": 5, "fitness": 1, "precision": 0.9, "error": "", "sound_check": "tree"},
    ])
    chosen = b.select_model(comp)
    assert chosen["parameter"] == "y"                  # unsound and too-complex models are skipped
    v = b.verdicts(comp, chosen)
    assert v[0].startswith("Rejected: unsound") and v[1].startswith("CHOSEN") and "simplicity" in v[2]


@pytest.mark.skipif(not b.FOURTU_CSV.exists(), reason="4TU CSV not downloaded")
def test_load_4tu_preprocessing():
    ev = b.load_4tu()
    pre = ev.attrs["preprocessing"]
    assert pre["raw_rows"] == 4543 and pre["raw_cases"] == 225
    assert pre["activities"] < pre["raw_activities"]
    assert len(ev) == pre["visits"] < pre["raw_rows"]
    assert (ev["wait_h"] >= 0).all()
    # merged visits never contain two consecutive rows of the same activity
    o = ev.sort_values(["case_id", "start_time"])
    assert not (o["activity"].eq(o.groupby("case_id")["activity"].shift())).any()
