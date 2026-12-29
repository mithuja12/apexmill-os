"""Quick self-checks for the simulation and process mining (no pytest needed).

    .venv\\Scripts\\python -m tests.check_factory

Uses few simulation runs so it finishes in well under a minute.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from contracts import EVENT_LOG_COLUMNS, ORDER_COLUMNS, OrderSpec, SimResult  # noqa: E402
from factory.promise import (existing_orders, explanation_facts, probability_by,  # noqa: E402
                             run_promise_check, today)
from factory.sim import SimOrder, load_config, run_factory  # noqa: E402

N = 40  # simulation runs per check here (the app uses 200)
failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}{'  ' + detail if detail else ''}")
    if not ok:
        failures.append(name)


def spec(**kw) -> OrderSpec:
    base = dict(part_name="Electrical enclosure", material="SS 316", quantity=80,
                requested_due_date=today() + timedelta(days=7), thickness_mm=1.2)
    base.update(kw)
    return OrderSpec(**base)


# ---------------------------------------------------------------- simulation
cfg = load_config()
orders = existing_orders()
a = run_factory(orders, cfg, seed=3)
b = run_factory(orders, cfg, seed=3)
check("sim: same seed gives same result", a.completion_h == b.completion_h)

extra = SimOrder("EXTRA", "SS 304", 50, release_h=orders[-1].release_h + 1000, due_h=1e9)
c = run_factory(orders + [extra], cfg, seed=3)
check("sim: an order released after all others leaves them unchanged",
      all(abs(c.completion_h[o.order_id] - a.completion_h[o.order_id]) < 1e-9 for o in orders))

lead = lambda out: sum(out.completion_h[o.order_id] - o.release_h for o in orders) / len(orders)  # noqa: E731
fixed = run_factory(orders, cfg, seed=3, improvements=list(cfg["improvements"]))
check("sim: all improvements shorten average lead time", lead(fixed) < lead(a),
      f"{lead(a):.0f} h -> {lead(fixed):.0f} h")

# ---------------------------------------------------------------- history data
od = pd.read_csv(ROOT / "data/orders.csv")
ev = pd.read_csv(ROOT / "data/event_log.csv")
check("data: orders.csv has 300 orders and contract columns", len(od) == 300 and list(od.columns) == ORDER_COLUMNS)
check("data: event_log.csv has contract columns", list(ev.columns) == EVENT_LOG_COLUMNS)
n_stages = ev.groupby("case_id")["activity"].nunique()
check("data: every order visits 8-12 stages (part-family routes)", n_stages.between(8, 12).all(), f"{n_stages.min()}-{n_stages.max()}")
n_variants = ev.groupby("case_id")["activity"].apply(tuple).nunique()
check("data: realistic process variety (>= 20 trace variants)", n_variants >= 20, str(n_variants))
thin = od["thickness_mm"] <= cfg["planted_problems"]["thin_sheet_weld_rework"]["max_thickness_mm"]
check("data: thin sheets rework more", od.loc[thin, "rework_count"].mean() > 2 * od.loc[~thin, "rework_count"].mean())
check("data: rush orders more often on time", od.loc[od.is_rush, "on_time"].mean() > od.loc[~od.is_rush, "on_time"].mean())

# ---------------------------------------------------------------- process mining (pandas part)
from process_mining.analysis import (find_bottleneck, late_order_facts, load_event_log,  # noqa: E402
                                     load_orders, stage_stats)
evl, odl = load_event_log(), load_orders()
stats = stage_stats(evl)
check("analysis: bottleneck is CNC Bending", find_bottleneck(stats) == "CNC Bending", find_bottleneck(stats))
late_id = odl.loc[~odl.on_time, "order_id"].iloc[0]
f = late_order_facts(late_id, evl, odl, stats)
check("analysis: late order facts filled", f.days_late >= 0 and bool(f.slowest_stage))
try:
    import pm4py  # noqa: F401
    from process_mining.analysis import dfg_to_dot, discover_dfg
    dfg, _, _ = discover_dfg(evl)
    check("analysis: PM4Py DFG has a rework loop", ("Quality Inspection", "TIG Welding") in dfg)
    check("analysis: DOT renders text", dfg_to_dot(dfg, stats, "CNC Bending").startswith("digraph"))
except ImportError:
    print("SKIP  analysis: PM4Py not installed yet")

# ---------------------------------------------------------------- promise check
t0 = time.perf_counter()
details: dict = {}
r = run_promise_check(spec(), n_runs=N, details=details)
check("promise: returns SimResult", isinstance(r, SimResult))
p = [r.on_time_probability[d] for d in sorted(r.on_time_probability)]
check("promise: probability never decreases with later dates", all(x <= y for x, y in zip(p, p[1:])))
check("promise: reaches ~100% at the end of the range", p[-1] >= 0.97, f"{p[-1]:.2f}")
check("promise: p50 <= p90", r.p50_completion <= r.p90_completion)
better = run_promise_check(spec(), n_runs=N, improvements=list(cfg["improvements"]))
d = spec().requested_due_date
check("promise: all fixes raise on-time probability", probability_by(better, d) > probability_by(r, d),
      f"{probability_by(r, d):.0%} -> {probability_by(better, d):.0%}")
thick = run_promise_check(spec(thickness_mm=3.0), n_runs=N)
check("promise: thick sheet reworks less than thin", thick.expected_rework_passes < r.expected_rework_passes)
print(f"      ({time.perf_counter() - t0:.1f}s for 3 checks of {N} runs)")

# Edge cases from imperfect RFQ extraction or user input
for name, s in [("date in the past", spec(requested_due_date=today() - timedelta(days=3))),
                ("no thickness", spec(thickness_mm=None)),
                ("quantity 1", spec(quantity=1)),
                ("rush order", spec(is_rush=True)),
                ("custom route", spec(operations=["Laser Cutting", "CNC Bending", "Quality Inspection"])),
                ("unknown operations", spec(operations=["Anodising"]))]:
    try:
        res = run_promise_check(s, n_runs=10)
        check(f"promise edge: {name}", 0 <= probability_by(res, s.requested_due_date) <= 1)
    except Exception as e:  # noqa: BLE001
        check(f"promise edge: {name}", False, repr(e))

from factory.promise import UnknownMaterialError, live_order  # noqa: E402
try:
    run_promise_check(spec(material="Inconel 625"), n_runs=5)
    check("promise edge: unknown material is rejected", False, "no error raised")
except UnknownMaterialError:
    check("promise edge: unknown material is rejected", True)

# Live orders (e.g. portal projects) are simulated alongside the background workload.
lo = [live_order("P-TEST", "Test Co", "Panel", "SS 304", 200, today() + timedelta(days=6),
                 ["CNC Bending", "TIG Welding", "Quality Inspection", "Packing and Shipping"], 1.2)]
dl: dict = {}
with_live = run_promise_check(spec(), n_runs=N, live_orders=lo, details=dl)
check("live orders: reported with late risk", [x["order_id"] for x in dl.get("live_order_risk", [])] == ["P-TEST"])
check("live orders: extra workload lowers on-time chance",
      probability_by(with_live, d) <= probability_by(r, d),
      f"{probability_by(r, d):.0%} -> {probability_by(with_live, d):.0%}")
try:
    from pathlib import Path as _P
    import tempfile as _tf
    from portal import store as _store
    from factory.promise_view import portal_live_orders
    _con = _store.connect(_P(_tf.mkdtemp()) / "check.db")
    _store.seed_demo(_con, today())
    _ids = sorted(o.order_id for o in portal_live_orders(_con))
    check("live orders: open portal projects become live orders", _ids == ["P-1001", "P-1002", "P-1003", "P-1004"],
          ", ".join(_ids))
except ImportError:
    print("SKIP  live orders: portal not available")

no_weld = ["Order Entry", "Laser Cutting", "CNC Bending", "Quality Inspection", "Packing and Shipping"]
nw = run_promise_check(spec(operations=no_weld, thickness_mm=1.0), n_runs=N)
check("rework: unwelded parts can still fail inspection (normal rate, not thin-sheet weld rate)",
      0 < nw.expected_rework_passes < r.expected_rework_passes,
      f"{nw.expected_rework_passes} vs welded {r.expected_rework_passes}")
check("facts: probability matches the page (3 decimals)",
      explanation_facts(spec(), r, details)["probability_on_time_by_requested_date"] == round(probability_by(r, d), 3))

facts = explanation_facts(spec(), r, details)
try:
    json.dumps(facts)
    check("facts: JSON-serialisable for Gemini", True)
except TypeError as e:
    check("facts: JSON-serialisable for Gemini", False, repr(e))
check("facts: mention thin-sheet problem", any("thin sheets" in x for x in facts["factory_problems_affecting_this_order"]))

# ---------------------------------------------------------------- history replay with improvements
from factory.impact import improvement_impact  # noqa: E402
imp = {r["scenario"]: r for r in improvement_impact()}
check("impact: replay matches the generated history (within 10 pts)",
      abs(imp["Current factory"]["on_time"] - od["on_time"].mean()) < 0.10,
      f"{imp['Current factory']['on_time']:.0%} vs {od['on_time'].mean():.0%}")
check("impact: press brake is the biggest single fix",
      max((r for k, r in imp.items() if k not in ("Current factory", "All improvements")),
          key=lambda r: r["on_time"])["scenario"] == "add_press_brake")
check("impact: weld fixture cuts rework",
      imp["weld_fixture_thin_sheet"]["orders_with_rework"] < imp["Current factory"]["orders_with_rework"])
check("impact: all improvements beat any single one",
      imp["All improvements"]["on_time"] > max(r["on_time"] for k, r in imp.items() if k != "All improvements"))

# ---------------------------------------------------------------- process-mining benchmark (both logs)
import warnings  # noqa: E402

warnings.simplefilter("ignore")
from process_mining import benchmark as bm  # noqa: E402

for tag, loader in [("shop", bm.load_shop), ("4tu", bm.load_4tu)]:
    if tag == "4tu" and not bm.FOURTU_CSV.exists():
        print("SKIP  benchmark 4tu: data/external/Production_Data.csv not downloaded (see data/external/README.md)")
        continue
    ev_b = loader()
    check(f"benchmark {tag}: standard columns",
          {"case_id", "activity", "start_time", "end_time", "resource", "is_rework", "wait_h", "process_h"}
          <= set(ev_b.columns))
    check(f"benchmark {tag}: no negative waits or work", (ev_b["wait_h"] >= 0).all() and (ev_b["process_h"] >= 0).all())
    st_b = bm.stage_stats_generic(ev_b)
    bn_b = bm.bottleneck(st_b)
    check(f"benchmark {tag}: bottleneck found", bn_b == {"shop": "CNC Bending", "4tu": "Lapping"}[tag],
          f"{bn_b} ({st_b.loc[bn_b, 'avg_wait_h']:.1f} h avg wait)")
    row_b, _ = bm._score(ev_b, "inductive", {"noise_threshold": 0.2})
    check(f"benchmark {tag}: IMf scores and is sound", row_b["sound"] is True and 0 < row_b["f1"] <= 1,
          f"fitness {row_b['fitness']:.3f}, precision {row_b['precision']:.3f}")
    if tag == "shop":
        val = bm.validate_shop(ev_b, st_b, bm.dfg_edges(ev_b))
        check("benchmark shop: all planted problems rediscovered", bool(val["rediscovered"].all()),
              f"{int(val['rediscovered'].sum())}/{len(val)}")
    else:
        pre = ev_b.attrs["preprocessing"]
        check("benchmark 4tu: preprocessing counts", pre["raw_rows"] == 4543 and pre["raw_cases"] == 225
              and pre["activities"] < pre["raw_activities"] and pre["visits"] < pre["raw_rows"],
              f"{pre['raw_rows']} rows -> {pre['visits']} visits, {pre['raw_activities']} -> "
              f"{pre['activities']} activities")

cached = bm.load_results()
check("benchmark: cached results readable", bool(cached) and "shop_algorithms" in cached,
      "run python -m process_mining.benchmark" if not cached else f"{len(cached) - 1} tables")

print(f"\n{'ALL PASSED' if not failures else f'{len(failures)} FAILED: ' + ', '.join(failures)}")
sys.exit(1 if failures else 0)
