"""Backtest (Person A): would ApexMill OS have kept more delivery promises in the real 4TU factory?

For every work order released after the cutoff (March 2012, never used to calibrate the simulation):
- the USUAL promise = release + P75 historical lead time of the part type (the due-date rule, history only);
- the APEXMILL promise = release + the 85%-safe lead time from the simulation, run AT THAT ORDER'S RELEASE TIME
  with the work orders open at that moment, and the new order's route sampled from past orders of its part
  type (its own real route is never used, so the promise uses only what was known that day).
Then both promises are checked against when the order really finished. A third, equally cautious baseline
needs no simulation: release + the P85 historical lead time of the part type ("static_p85"). On this log it
keeps as many promises as the simulation while quoting fewer extra days, so the simulation's value is NOT a
more accurate promise; it is what a percentile cannot do: seeing today's workload, which existing orders a new
order delays, and testing fixes (what-if). The result is reported as found.

Censoring: the log ends on 31 Mar 2012. An order whose last event is near the end may not have finished. It
counts as "late" only when a promise is earlier than its last recorded event (certainly late); otherwise it is
"unknown" and reported separately, never counted as kept.

    python -m factory.backtest_4tu      -> benchmark_results/4tu_backtest.csv + 4tu_backtest.json
"""
from __future__ import annotations

import json
import random
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from factory import promise_4tu as p4  # noqa: E402

CONFIDENCE = 0.85
RUNS = 60
CENSOR_DAYS = 2          # last event within 2 days of the log end: may be unfinished
OUT = ROOT / "benchmark_results"


def _open_at(t: pd.Timestamp, exclude: str) -> list:
    """Work orders in the factory at time t, with their remaining real steps (as the backlog at the cutoff)."""
    ev, c = p4.log(), p4.cases()
    ids = c.index[(c["release"] < t) & (c["finish"] > t) & (c.index != exclude)]
    jobs = []
    for oid in ids:
        rest = ev[(ev["case_id"] == oid) & (ev["end_time"] > t)].sort_values("start_time")
        if rest.empty:
            continue
        r = c.loc[oid]
        jobs.append(p4._Job(oid, r["part"], int(r["qty"]), tuple(rest["activity"]), p4._h(t), p4._h(r["due"])))
    return jobs


def promise_for(oid: str, runs: int = RUNS) -> pd.Timestamp:
    """ApexMill's 85%-safe promise for one order, using only what was known at its release."""
    c, md = p4.cases(), p4.model()
    r = c.loc[oid]
    t = r["release"]
    backlog = _open_at(t, oid)
    routes = md["routes"].get(r["part"]) or md["all_routes"]
    k = p4.delay_factor()
    leads = []
    for s in range(runs):
        rng = random.Random(50_000 + s)
        new = p4._Job("NEW", r["part"], int(r["qty"]), routes[rng.randrange(len(routes))], p4._h(t), 0.0)
        done = p4.simulate(backlog + [new], seed=s, delay_factor=k)
        leads.append(done["NEW"] - p4._h(t))
    return t + pd.Timedelta(hours=float(np.quantile(leads, CONFIDENCE)))


def static_promise(part: str, release: pd.Timestamp, q: float = CONFIDENCE) -> pd.Timestamp:
    c = p4.cases()
    hist = c[c["finish"] <= p4.CUTOFF]
    same = hist.loc[hist["part"] == part, "lead_h"]
    lead = (same if len(same) >= p4.MIN_PART_CASES else hist["lead_h"]).quantile(q)
    return release + pd.Timedelta(hours=float(lead))


def _verdict(promise: pd.Timestamp, finish: pd.Timestamp, censored: bool) -> str:
    if finish > promise:
        return "late"
    return "unknown" if censored else "kept"


@lru_cache(maxsize=1)
def run(runs: int = RUNS) -> tuple[pd.DataFrame, dict]:
    c, ev = p4.cases(), p4.log()
    end = ev["end_time"].max()
    test = c[c["release"] >= p4.CUTOFF]
    rows = []
    for oid, r in test.iterrows():
        ours = promise_for(oid, runs)
        censored = r["finish"] >= end - pd.Timedelta(days=CENSOR_DAYS)
        rows.append({"order": oid, "part": r["part"], "qty": int(r["qty"]), "release": r["release"],
                     "finished": r["finish"], "maybe_unfinished": bool(censored),
                     "usual_promise": r["due"], "apexmill_promise": ours,
                     "static_p85_promise": static_promise(r["part"], r["release"]),
                     "usual": _verdict(r["due"], r["finish"], censored),
                     "apexmill": _verdict(ours, r["finish"], censored),
                     "static_p85": _verdict(static_promise(r["part"], r["release"]), r["finish"], censored),
                     "extra_days_quoted": round((ours - r["due"]).total_seconds() / 86400, 1)})
    df = pd.DataFrame(rows)
    known = df[~df["maybe_unfinished"]]
    s = {
        "orders": len(df), "fully_observed": len(known), "maybe_unfinished": int(df["maybe_unfinished"].sum()),
        "usual_late": int((df["usual"] == "late").sum()), "apexmill_late": int((df["apexmill"] == "late").sum()),
        "usual_late_observed": int((known["usual"] == "late").sum()),
        "apexmill_late_observed": int((known["apexmill"] == "late").sum()),
        "usual_kept_rate_observed": round(float((known["usual"] == "kept").mean()), 3),
        "apexmill_kept_rate_observed": round(float((known["apexmill"] == "kept").mean()), 3),
        "median_extra_days_quoted": round(float(df["extra_days_quoted"].median()), 1),
        "static_p85_late": int((df["static_p85"] == "late").sum()),
        "static_p85_late_observed": int((known["static_p85"] == "late").sum()),
        "static_p85_median_extra_days": round(float(((df["static_p85_promise"] - df["usual_promise"])
                                                     .dt.total_seconds() / 86400).median()), 1),
        "confidence": CONFIDENCE, "runs_per_order": runs, "delay_factor": p4.delay_factor(),
    }
    return df, s


def main() -> None:
    df, s = run()
    OUT.mkdir(exist_ok=True)
    df.to_csv(OUT / "4tu_backtest.csv", index=False)
    (OUT / "4tu_backtest.json").write_text(json.dumps(s, indent=2))
    print(json.dumps(s, indent=2))


if __name__ == "__main__":
    main()
