"""Write the simulation model discovered from the 4TU log to factory_4tu.yaml, its validation to
benchmark_results/4tu_sim_validation.csv|json + 4tu_sim_calibration.csv, and the "What changed" note and the
"Simulation validation" section into benchmark_results/BENCHMARK.md (Person B).

process_mining.benchmark.run_benchmark() calls main() after it rewrites BENCHMARK.md, so the section survives
every re-run. The section sits between marker comments and is replaced (never duplicated) each time.

    python -m process_mining.discover_sim

The simulation itself lives in factory/promise_4tu.py and is rebuilt from the log at start-up; this file is
the human-readable record of what was discovered (for the report and for review).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from factory import promise_4tu as p4  # noqa: E402

OUT_YAML = ROOT / "factory_4tu.yaml"
RESULTS = ROOT / "benchmark_results"


def _q(a) -> dict:
    a = np.asarray(a, dtype=float)
    return {k: round(float(np.quantile(a, q)), 2) for k, q in (("p10", .1), ("p50", .5), ("p90", .9))} | {
        "mean": round(float(a.mean()), 2), "n": int(len(a))}


def build() -> dict:
    md = p4.model()
    cal = p4.calibrate()
    return {
        "source": "Levy (2014) Production Analysis with Process Mining Technology, 4TU.ResearchData, "
                  "DOI 10.4121/uuid:68726926-5ac5-4fab-b873-ee76ea412399",
        "time_basis": "clock hours",
        "today": str(p4.today()),
        "due_date_rule": f"release + P{int(p4.DUE_QUANTILE * 100)} lead time of the part type "
                         f"(all parts if < {p4.MIN_PART_CASES} finished orders before today)",
        "delay_factor": cal["delay_factor"],
        "calibration": cal["grid"].round(3).to_dict(orient="records"),
        "bottlenecks": md["bottlenecks"],
        "rework_activities": md["rework_activities"],
        "improvements": p4.improvements(),
        "backlog_work_orders": [j.oid for j in p4.backlog()],
        "stages": {a: {"capacity": int(md["capacity"][a]),
                       "work_h": _q(md["busy"][a]) if a in md["busy"] else None,
                       "delay_h": _q(md["delay"][a]) if a in md["delay"] else None}
                   for a in sorted(md["capacity"])},
        "routes_per_part": {p: len(r) for p, r in sorted(md["routes"].items(), key=lambda kv: -len(kv[1]))},
        "median_qty_per_part": {p: float(q) for p, q in md["median_qty"].items()},
    }


START, END = "<!-- 4TU-SIM START -->", "<!-- 4TU-SIM END -->"
NOTE_START, NOTE_END = "<!-- 4TU-NOTE START -->", "<!-- 4TU-NOTE END -->"

NOTE = """> **What changed (17 Dec).** The real 4TU log is now the app's PRIMARY data: Process Mining Lab, Process Map and
> Promise Check run on it. The simulated sheet-metal shop is kept as the ground-truth test (its planted problems
> are known) and as a fallback. Promise Check now uses a simulation **discovered from the 4TU log** and validated
> against real lead times (section at the end)."""


def report_section(per, v: dict) -> str:
    cols = ["part", *per.columns]
    rows = per.head(8).reset_index()
    tbl = "| " + " | ".join(cols) + " |\n|" + "---|" * len(cols) + "\n" + "\n".join(
        "| " + " | ".join(str(x) for x in r) + " |" for r in rows.itertuples(index=False))
    def pct(part):
        return f"{per.at[part, 'error_mean_pct']:+.0f}%" if part in per.index else "n/a"
    return f"""## Simulation validation: discovered model vs real lead times (4TU)

**Model discovered from the log** (`factory/promise_4tu.py`, record in `factory_4tu.yaml`): stages = abstracted
activities; capacity = distinct resources per activity; routing = replay of a real trace of the same part type;
work time = sampled reported busy hours (per part type when >= 10 samples, scaled by sqrt(qty / median qty));
non-queue delay before each step (nights, weekends, batching, transport) = sampled real waiting time x one
**delay factor**. Due dates are not in the data: due = release + P75 lead time of the part type.

**Protocol.** Cutoff 1 Mar 2012. The delay factor is chosen on orders released and finished before the cutoff
(grid 0.3–1.5, criterion = median |log(simulated / real lead time)|, robust to the very skewed lead times; see
`4tu_sim_calibration.csv`). It is then **tested on the {v['test_cases']} orders released after the cutoff**, never used in
calibration (all orders are replayed together so they compete for machines).

**Result.** Delay factor {v['delay_factor']:g}. Test median lead time {v['sim_median_h']:.0f} h simulated vs {v['real_median_h']:.0f} h real;
Spearman rank correlation {v['spearman_rank']:.2f}; median |log error| {v['median_log_err_test']:.2f} (typical error a factor
{np.exp(v['median_log_err_test']):.1f}); MAPE {v['mape_test']:.0%} (inflated by short orders and a long tail).

{tbl}

**Reading.** The model gets the typical lead time and the ranking of orders right (mean error: Cable Head
{pct('Cable Head')}, Bearing {pct('Bearing')}, Ballnut {pct('Ballnut')}); small part types have few cases and high variance.
It is good enough to rank risk and compare scenarios, not to promise an exact day: that is why Promise Check reports
a probability curve and an 85%-safe date instead of a single date. Tried and rejected: capacity = peak observed
parallelism (worse fit on the training period). Not modelled: shift calendar (unknown), setup sequencing,
material availability."""


def _put_block(text: str, start: str, end: str, block: str, at_top: bool) -> str:
    text = re.sub(re.escape(start) + r".*?" + re.escape(end) + r"\n*", "", text, flags=re.S)
    wrapped = f"{start}\n{block}\n{end}\n"
    if not at_top:
        return text.rstrip() + "\n\n" + wrapped
    head, _, rest = text.partition("\n")          # keep the title line first
    return f"{head}\n\n{wrapped}\n{rest.lstrip()}"


def update_report(per, summary: dict, path: Path = RESULTS / "BENCHMARK.md") -> None:
    if not path.exists():
        return
    text = path.read_text(encoding="utf-8")
    text = _put_block(text, NOTE_START, NOTE_END, NOTE, at_top=True)
    text = _put_block(text, START, END, report_section(per, summary), at_top=False)
    path.write_text(text, encoding="utf-8")


def main() -> None:
    cfg = build()
    OUT_YAML.write_text("# Discovered from the 4TU event log by process_mining/discover_sim.py. Do not edit.\n"
                        + yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")
    RESULTS.mkdir(exist_ok=True)
    per, summary = p4.validate()
    per.to_csv(RESULTS / "4tu_sim_validation.csv")
    p4.calibrate()["grid"].to_csv(RESULTS / "4tu_sim_calibration.csv", index=False)
    (RESULTS / "4tu_sim_validation.json").write_text(json.dumps(summary, indent=2))
    update_report(per, summary)
    print(f"wrote {OUT_YAML.name}; validation: {summary}")


if __name__ == "__main__":
    main()
