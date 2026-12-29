"""System check (Person A): is the real 4TU data there, and does everything built on it work?

For whoever runs the app, not the factory manager: .venv\\Scripts\\python -m portal.syscheck

Each check returns (name, ok, detail). Expected values come from the 17-18 Dec runs on the 4TU log.
"""
from __future__ import annotations

import json
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXPECTED = {"rows": 4543, "cases": 225, "activities": 27, "bottleneck": "Lapping"}


def _check(name: str, fn) -> tuple[str, bool, str]:
    t = time.perf_counter()
    try:
        ok, detail = fn()
    except Exception as exc:  # noqa: BLE001 - the page must show any failure, not crash
        ok, detail = False, f"{type(exc).__name__}: {exc}"
    return name, ok, f"{detail} ({time.perf_counter() - t:.1f} s)"


def data_file():
    from process_mining import benchmark as bm
    path = Path(bm.FOURTU_CSV)
    if not path.exists():
        return False, f"Missing: {path.relative_to(ROOT)}. Download data.zip from the 4TU DOI (see data/external/README.md)."
    import pandas as pd
    rows = len(pd.read_csv(path))
    return rows == EXPECTED["rows"], f"{path.relative_to(ROOT)}: {rows:,} rows (expected {EXPECTED['rows']:,})"


def event_log():
    from factory import promise_4tu as p4
    ev, c = p4.log(), p4.cases()
    ok = c.shape[0] == EXPECTED["cases"] and ev["activity"].nunique() == EXPECTED["activities"]
    return ok, (f"{len(c)} work orders, {len(ev):,} steps, {ev['activity'].nunique()} activities, "
                f"{ev['start_time'].min():%d %b %Y} to {ev['end_time'].max():%d %b %Y}")


def process_mining():
    from factory import promise_4tu as p4
    from process_mining import benchmark as bm
    from process_mining.analysis import discover_dfg
    ev = p4.log()
    b = bm.bottleneck(bm.stage_stats_generic(ev))
    dfg, _, _ = discover_dfg(ev)
    return b == EXPECTED["bottleneck"], f"Bottleneck {b} (expected {EXPECTED['bottleneck']}), {len(dfg)} routes between stations"


def simulation():
    from contracts import OrderSpec
    from factory import promise_4tu as p4
    from factory.promise import earliest_safe_date, probability_by
    spec = OrderSpec("Ballnut", "", 25, p4.today() + timedelta(days=15))
    r = p4.run_promise_check(spec)          # same 200 runs as the Promise Check page
    p, safe = probability_by(r, spec.requested_due_date), earliest_safe_date(r, 0.85)
    return 0 <= p <= 1, (f"Works: 25 Ballnut by {spec.requested_due_date:%d %b} = {p:.0%} on time, safe date "
                         f"{safe:%d %b}" if safe else f"{p:.0%} on time, no safe date in range")


def results_files():
    out = ROOT / "benchmark_results"
    need = ["summary.json", "4tu_sim_validation.json", "4tu_backtest.json"]
    missing = [n for n in need if not (out / n).exists()]
    if missing:
        return False, f"Missing in benchmark_results/: {', '.join(missing)}"
    bt = json.loads((out / "4tu_backtest.json").read_text())
    v = json.loads((out / "4tu_sim_validation.json").read_text())
    return True, (f"Validation: {v['sim_median_h']:.0f} h simulated vs {v['real_median_h']:.0f} h real; backtest: "
                  f"{bt['usual_late']} vs {bt['apexmill_late']} broken promises of {bt['orders']}")


def agent():
    from factory import fixes_4tu as fx
    risky = fx.at_risk()
    if not risky:
        return False, "No at-risk orders found"
    oid = max(risky, key=lambda o: len(fx.order_facts(o)["rework_steps_left"]))
    r = fx.evaluate(oid, ("faster_rework",))
    return r["days_sooner"] > 0, (f"{len(risky)} at-risk orders; tested on {oid}: {r['label']} finishes it "
                                  f"{r['days_sooner']} days sooner")


def gemini():
    from rfq import llm
    key = llm.api_key()
    if key is None:
        return False, "Not connected, so explanations use standard wording. Everything else works."
    ok, msg = llm.check_key(key, llm.model_name())
    return ok, f"{llm.model_name()}: {msg}"


CHECKS = [("Factory data file", data_file), ("Factory records", event_log),
          ("Bottleneck", process_mining), ("Delivery check", simulation),
          ("Saved results", results_files), ("Find a fix", agent), ("AI explanations", gemini)]


OPTIONAL = {"AI explanations"}   # the app works without it (templates)


def run_all() -> list[tuple[str, bool, str]]:
    return [_check(name, fn) for name, fn in CHECKS]


def main() -> int:
    """Print every check; 1 if a needed one failed."""
    import os
    from costing import mode
    for name in ("GEMINI_API_KEY", "GEMINI_MODEL"):      # Streamlit loads these for the app; here we do it ourselves
        if mode.setting(name):
            os.environ[name] = mode.setting(name)
    failed = False
    for name, ok, detail in run_all():
        optional = name in OPTIONAL
        failed = failed or not (ok or optional)
        print(f"{'OK' if ok else 'NOTE' if optional else 'FAILED':8}{name}: {detail}")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
