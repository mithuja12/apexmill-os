"""Promise Check on the REAL 4TU factory. The simulation is discovered from the event log.

Data: Levy (2014), "Production Analysis with Process Mining Technology", 4TU.ResearchData,
DOI 10.4121/uuid:68726926-5ac5-4fab-b873-ee76ea412399 (data/external/Production_Data.csv, not committed).

What is discovered from the log (process_mining.benchmark.load_4tu, clock hours):
- stages        = the abstracted activities;
- capacity      = number of distinct resources (machines / stations) observed per activity
                  (the alternative, peak observed parallelism, was tested and fitted the training period worse);
- routing       = a REAL historical trace of the same part type (variant replay), sampled per order;
- work time     = sampled reported busy hours of that activity (per part type when >= 10 samples), scaled
                  by quantity (sqrt of qty / the part's median qty, clipped 0.5..3);
- non-queue delay before each step (nights, weekends, batching, transport) = sampled real waiting time of
  that activity x DELAY_FACTOR. DELAY_FACTOR is the ONE calibrated parameter: it is chosen on cases
  released and finished before the cutoff (minimum median |log(simulated / real lead time)|, robust to the
  very skewed lead times) and tested on cases released after it (validate()), never seen in calibration.
Scenario (18 Dec): "today" = TODAY (1 Apr 2012), the day after the log ends. The work orders still open when
the log ends are the current backlog: a real forecast of a future the data does not contain. Their remaining
steps are predicted from how earlier orders of the same part continued (remaining_route()). The model is
still trained on Jan-Feb (before CUTOFF) and checked on March (validate(), factory/backtest_4tu.py), so the
validation is unchanged. Updates entered in the app (factory/updates_4tu.py) are applied on top of the backlog.
Due dates are not in the data: due = release + P75 lead time of the part type (all parts when < 5 cases), see
due_date_rule().
"""
from __future__ import annotations

import random
import statistics
import sys
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
import simpy

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from contracts import DelayedOrder, OrderSpec, SimResult  # noqa: E402

CUTOFF = pd.Timestamp("2012-03-01")    # train (before) / test (March) split for calibration and validation
TODAY = pd.Timestamp("2012-04-01")     # "today" in the app: the day after the log ends (forecast day)
OPEN_WINDOW_DAYS = 7                   # open on TODAY = active in the last week and not at a final step
FINAL_STEPS = ("Final Inspection Q.C.", "Packing", "Final Inspection - Weighting")
DUE_QUANTILE = 0.75
MIN_PART_CASES = 5
MIN_PART_SAMPLES = 10
DELAY_GRID = (0.3, 0.5, 0.75, 1.0, 1.25, 1.5)
DEFAULT_DELAY_FACTOR = 1.0       # replaced by calibrate() result when it has been run (cached)
MIN_EXTRA_LATE_RISK = 0.10
NEW_ORDER_ID = "NEW"
N_RUNS = 200

IMPROVEMENTS = {   # data-driven: keys -> label; filled with the mined stage names in improvements()
    "add_bottleneck_machine": "+1 machine at the bottleneck",
    "add_second_bottleneck_machine": "+1 machine at the 2nd bottleneck",
    "faster_rework": "Rework handled at once (half the waiting before rework steps)",
}


class Unavailable(RuntimeError):
    """The 4TU CSV is not in data/external/."""


# =========================================================================== data mined from the log

@lru_cache(maxsize=1)
def log() -> pd.DataFrame:
    from process_mining import benchmark
    try:
        return benchmark.load_4tu()
    except FileNotFoundError as e:
        raise Unavailable(str(e)) from e


def available() -> bool:
    try:
        log()
        return True
    except Unavailable:
        return False


@lru_cache(maxsize=1)
def cases() -> pd.DataFrame:
    ev = log()
    c = ev.sort_values("start_time").groupby("case_id").agg(
        part=("part", "first"), qty=("qty", "first"), release=("start_time", "min"), finish=("end_time", "max"),
        trace=("activity", tuple), rework_visits=("is_rework", "sum"))
    c["lead_h"] = (c["finish"] - c["release"]).dt.total_seconds() / 3600
    hist = c[c["finish"] <= CUTOFF]
    c["due"] = [due_date_rule(r.part, r.release, hist) for r in c.itertuples()]
    c["on_time"] = c["finish"] <= c["due"]
    return c


def due_date_rule(part: str, release: pd.Timestamp, hist: pd.DataFrame | None = None) -> pd.Timestamp:
    """Due dates are not in the 4TU data. Rule used everywhere: due = release + the P75 lead time of
    finished orders of the same part type before the cutoff (all parts when fewer than 5 such orders)."""
    if hist is None:
        c = cases()
        hist = c[c["finish"] <= CUTOFF]
    same = hist.loc[hist["part"] == part, "lead_h"]
    lead = (same if len(same) >= MIN_PART_CASES else hist["lead_h"]).quantile(DUE_QUANTILE)
    return release + pd.Timedelta(hours=float(lead))


def part_types() -> list[str]:
    return list(cases()["part"].value_counts().index)


@lru_cache(maxsize=1)
def model() -> dict:
    """The discovered simulation model (also written to factory_4tu.yaml by process_mining.discover_sim)."""
    ev = log()
    train = ev[ev["start_time"] < CUTOFF]
    c = cases()
    capacity = ev.groupby("activity")["resource"].nunique().clip(lower=1).astype(int).to_dict()
    busy = {a: g["busy_h"].clip(lower=0.05).to_numpy() for a, g in train.groupby("activity")}
    busy_part = {k: g["busy_h"].clip(lower=0.05).to_numpy() for k, g in train.groupby(["activity", "part"])
                 if len(g) >= MIN_PART_SAMPLES}
    delay = {a: g["wait_h"].to_numpy() for a, g in train.groupby("activity")}
    all_busy = train["busy_h"].clip(lower=0.05).to_numpy()
    all_delay = train["wait_h"].to_numpy()
    hist = c[c["release"] < CUTOFF]
    routes = {p: list(g["trace"]) for p, g in hist.groupby("part")}
    med_qty = hist.groupby("part")["qty"].median().to_dict()
    from process_mining import benchmark
    stats = benchmark.stage_stats_generic(train)
    ranking = benchmark.bottleneck_ranking(stats, top=2)
    rework_acts = sorted(a for a in capacity if benchmark._REWORK_NAME.search(a))
    return {"capacity": capacity, "busy": busy, "busy_part": busy_part, "delay": delay, "all_busy": all_busy,
            "all_delay": all_delay, "routes": routes, "all_routes": list(hist["trace"]),
            "median_qty": med_qty, "bottlenecks": ranking, "rework_activities": rework_acts}


def improvements() -> dict[str, str]:
    b = model()["bottlenecks"] + ["", ""]
    return {"add_bottleneck_machine": f"+1 machine at {b[0]} (the mined bottleneck)",
            "add_second_bottleneck_machine": f"+1 machine at {b[1]} (2nd bottleneck)",
            "faster_rework": "Rework handled at once (half the waiting before rework steps)"}


# =========================================================================== simulation

class _Job:
    __slots__ = ("oid", "part", "qty", "route", "start_h", "due_h", "rush")

    def __init__(self, oid, part, qty, route, start_h, due_h, rush=False):
        self.oid, self.part, self.qty, self.route = oid, part, qty, route
        self.start_h, self.due_h, self.rush = start_h, due_h, rush


def _h(ts: pd.Timestamp) -> float:
    """Simulation clock: hours since TODAY (only differences matter for calibration and validation)."""
    return (ts - TODAY).total_seconds() / 3600


def to_date(h: float) -> date:
    return (TODAY + pd.Timedelta(hours=h)).date()


def today() -> date:
    return TODAY.date()


def open_ids() -> list[str]:
    """Work orders still running when the log ends: active in its last week and not ended at a final step."""
    c = cases()
    end = log()["end_time"].max()
    last = c["trace"].map(lambda t: t[-1])
    return list(c.index[(c["finish"] >= end - pd.Timedelta(days=OPEN_WINDOW_DAYS)) & ~last.isin(FINAL_STEPS)])


def remaining_route(oid: str) -> tuple[str, ...]:
    """The steps still to do for an open order, predicted from completed orders of the same part type: after
    the same step (the same number of times), they continued with these steps. The most common continuation
    is used (ties: the median length); with no such order, the most common continuation of any part."""
    c = cases()
    done = c.at[oid, "trace"]
    cur, k = done[-1], done.count(done[-1])
    complete = c[c["trace"].map(lambda t: t[-1] in FINAL_STEPS) & ~c.index.isin([oid])]

    def suffixes(traces) -> list[tuple[str, ...]]:
        out = []
        for t in traces:
            idx = [i for i, a in enumerate(t) if a == cur]
            if idx:
                tail = tuple(t[idx[min(k, len(idx)) - 1] + 1:])
                if tail:
                    out.append(tail)
        return out

    cands = suffixes(complete.loc[complete["part"] == c.at[oid, "part"], "trace"]) or suffixes(complete["trace"])
    if not cands:
        return ("Final Inspection Q.C.",)
    counts = pd.Series(cands).value_counts()
    top = [t for t in counts.index if counts[t] == counts.iloc[0]]
    return sorted(top, key=len)[len(top) // 2]


@lru_cache(maxsize=1)
def _base_backlog() -> tuple[_Job, ...]:
    c = cases()
    return tuple(_Job(oid, c.at[oid, "part"], int(c.at[oid, "qty"]), remaining_route(oid), 0.0,
                      _h(c.at[oid, "due"])) for oid in open_ids())


def backlog() -> tuple[_Job, ...]:
    """Work orders open on TODAY with their predicted remaining steps and rule-based due dates, with the
    updates entered in the app applied (factory/updates_4tu.py)."""
    from factory import updates_4tu
    return updates_4tu.apply(_base_backlog())


def _sample(arr, rng: random.Random) -> float:
    return float(arr[rng.randrange(len(arr))])


def simulate(jobs: list[_Job], seed: int, delay_factor: float, improvements_: tuple[str, ...] = ()) -> dict:
    """One run. Returns {order_id: completion hour}."""
    md = model()
    rng = random.Random(seed)
    cap = dict(md["capacity"])
    b = md["bottlenecks"] + [None, None]
    if "add_bottleneck_machine" in improvements_ and b[0]:
        cap[b[0]] += 1
    if "add_second_bottleneck_machine" in improvements_ and b[1]:
        cap[b[1]] += 1
    rework_factor = 0.5 if "faster_rework" in improvements_ else 1.0
    env = simpy.Environment(initial_time=min([0.0] + [j.start_h for j in jobs]))
    res = {a: simpy.PriorityResource(env, capacity=n) for a, n in cap.items()}
    done: dict[str, float] = {}

    def run(job: _Job):
        if job.start_h > env.now:
            yield env.timeout(job.start_h - env.now)
        scale = min(3.0, max(0.5, (job.qty / max(md["median_qty"].get(job.part, job.qty), 1)) ** 0.5))
        for act in job.route:
            d = md["delay"].get(act, md["all_delay"])
            f = delay_factor * (rework_factor if act in md["rework_activities"] else 1.0)
            yield env.timeout(_sample(d, rng) * f)
            work = md["busy_part"].get((act, job.part))
            work = _sample(work if work is not None else md["busy"].get(act, md["all_busy"]), rng) * scale
            r = res.get(act)
            if r is None:
                yield env.timeout(work)
                continue
            with r.request(priority=0 if job.rush else 1) as req:
                yield req
                yield env.timeout(work)
        done[job.oid] = env.now

    for j in jobs:
        env.process(run(j))
    env.run()
    return done


# =========================================================================== calibration + validation

def _replay_jobs(c: pd.DataFrame) -> list[_Job]:
    return [_Job(oid, r["part"], int(r["qty"]), r["trace"], _h(r["release"]), _h(r["due"]))
            for oid, r in c.iterrows()]


def _replay(c_all: pd.DataFrame, target: pd.Index, factor: float, runs: int) -> pd.Series:
    jobs = _replay_jobs(c_all)
    rel = c_all["release"].map(_h)
    sims = [simulate(jobs, seed=s, delay_factor=factor) for s in range(runs)]
    return pd.Series({oid: statistics.mean(r[oid] for r in sims) - rel[oid] for oid in target})


def _log_err(sim: pd.Series, real: pd.Series) -> float:
    """Median |log(sim / real)|: 0 = perfect, 0.69 = typically off by a factor 2. Lead times < 24 h clipped."""
    return float(np.median(np.abs(np.log(sim.clip(lower=24) / real.clip(lower=24)))))


def _mape(sim: pd.Series, real: pd.Series) -> float:
    real = real.clip(lower=24)                        # ignore near-zero lead times in the percentage
    return float((abs(sim - real) / real).mean())


@lru_cache(maxsize=1)
def calibrate(runs: int = 5) -> dict:
    """Pick DELAY_FACTOR on orders released AND finished before the cutoff (training)."""
    c = cases()
    train = c[(c["release"] < CUTOFF) & (c["finish"] <= CUTOFF)]
    rows = []
    for k in DELAY_GRID:
        sim = _replay(c, train.index, k, runs)
        rows.append({"delay_factor": k, "log_err_train": _log_err(sim, train["lead_h"]),
                     "mape_train": _mape(sim, train["lead_h"]),
                     "sim_median_h": float(sim.median()), "real_median_h": float(train["lead_h"].median())})
    grid = pd.DataFrame(rows)
    best = grid.loc[grid["log_err_train"].idxmin()]
    return {"delay_factor": float(best["delay_factor"]), "grid": grid}


def delay_factor() -> float:
    try:
        return calibrate()["delay_factor"]
    except Exception:  # noqa: BLE001
        return DEFAULT_DELAY_FACTOR


@lru_cache(maxsize=2)
def validate(runs: int = 10) -> tuple[pd.DataFrame, dict]:
    """Test on orders released AFTER the cutoff that finished inside the log (never used for calibration).
    Returns (per part type table, summary)."""
    c = cases()
    k = delay_factor()
    test = c[c["release"] >= CUTOFF]
    sim = _replay(c, test.index, k, runs)
    t = pd.DataFrame({"part": test["part"], "real_h": test["lead_h"], "sim_h": sim})
    per = t.groupby("part").agg(cases=("real_h", "size"), real_mean_h=("real_h", "mean"),
                                sim_mean_h=("sim_h", "mean"), real_p90_h=("real_h", lambda s: s.quantile(.9)),
                                sim_p90_h=("sim_h", lambda s: s.quantile(.9)))
    per["error_mean_pct"] = (per["sim_mean_h"] - per["real_mean_h"]) / per["real_mean_h"] * 100
    per = per.sort_values("cases", ascending=False)
    summary = {"delay_factor": k, "test_cases": len(test), "mape_test": round(_mape(t["sim_h"], t["real_h"]), 3),
               "median_log_err_test": round(_log_err(t["sim_h"], t["real_h"]), 3),
               "real_median_h": round(float(t["real_h"].median()), 1),
               "sim_median_h": round(float(t["sim_h"].median()), 1),
               "spearman_rank": round(float(t["real_h"].rank().corr(t["sim_h"].rank())), 3)}
    return per.round(1), summary


# =========================================================================== Promise Check

def _new_job(spec: OrderSpec, rng: random.Random) -> _Job:
    md = model()
    routes = md["routes"].get(spec.part_name) or md["all_routes"]
    route = routes[rng.randrange(len(routes))]
    return _Job(NEW_ORDER_ID, spec.part_name, spec.quantity, route, 0.0,
                _h(pd.Timestamp(spec.requested_due_date) + pd.Timedelta(hours=23, minutes=59)), spec.is_rush)


def _simulate_paired(jobs: list[_Job], seed: int, factor: float, improvements_: tuple[str, ...]) -> dict:
    """simulate() with one random stream per order, as in Find a fix: a rush flag, a machine or a new order then
    changes only what it really affects, instead of reshuffling every order's luck."""
    from factory.fixes_4tu import _simulate_crn
    return _simulate_crn(jobs, seed=seed, delay_factor=factor, improvements_=improvements_)


def _without(improvements_: tuple[str, ...], n_runs: int, factor: float) -> dict[str, list[float]]:
    """The open orders' simulated finish hours with no new order (cached per set of updates)."""
    from factory import updates_4tu
    return _without_v(improvements_, n_runs, factor, updates_4tu.version())


@lru_cache(maxsize=16)
def _without_v(improvements_: tuple[str, ...], n_runs: int, factor: float, _version: tuple) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {j.oid: [] for j in backlog()}
    for r in range(n_runs):
        d = _simulate_paired(list(backlog()), r, factor, improvements_)
        for k, v in d.items():
            out[k].append(v)
    return out


def run_promise_check(spec: OrderSpec, n_runs: int = N_RUNS, improvements: list[str] | None = None,
                      details: dict | None = None) -> SimResult:
    """Same contract as factory.promise.run_promise_check, on the discovered 4TU factory.
    spec.part_name must be a 4TU part type (others use all parts' routes); material is ignored."""
    imp = tuple(sorted(improvements or ()))
    k = delay_factor()
    without = _without(imp, n_runs, k)
    jobs = list(backlog())
    done_new, with_new = [], {j.oid: [] for j in jobs}
    wait_by_stage: dict[str, int] = {}
    for r in range(n_runs):
        new = _new_job(spec, random.Random(10_000 + r))
        for a in new.route:
            wait_by_stage[a] = wait_by_stage.get(a, 0) + 1
        d = _simulate_paired(jobs + [new], r, k, imp)
        done_new.append(d[NEW_ORDER_ID])
        for j in jobs:
            with_new[j.oid].append(d[j.oid])

    done_sorted = sorted(done_new)
    start = today()
    last = max(to_date(done_sorted[int(0.99 * (n_runs - 1))]), spec.requested_due_date) + timedelta(days=2)
    probs, d = {}, start + timedelta(days=1)
    while d <= last:
        cutoff_h = _h(pd.Timestamp(d) + pd.Timedelta(hours=23, minutes=59))
        probs[d] = sum(h <= cutoff_h for h in done_new) / n_runs
        d += timedelta(days=1)

    delayed = []
    for j in jobs:
        before = sum(h > j.due_h for h in without[j.oid]) / n_runs
        after = sum(h > j.due_h for h in with_new[j.oid]) / n_runs
        if after - before >= MIN_EXTRA_LATE_RISK:
            mw = statistics.mean(with_new[j.oid])
            delayed.append(DelayedOrder(order_id=j.oid, customer=j.part, due_date=to_date(j.due_h),
                                        expected_completion=to_date(mw),
                                        delay_days=round((mw - statistics.mean(without[j.oid])) / 24, 1)))
    delayed.sort(key=lambda x: x.delay_days, reverse=True)

    md = model()
    if details is not None:
        details["now"] = start
        details["route_steps_seen"] = wait_by_stage
        details["delay_factor"] = k
        details["backlog_orders"] = len(jobs)
    pct = lambda q: to_date(done_sorted[int(q * (n_runs - 1))])  # noqa: E731
    on_route = [b for b in md["bottlenecks"] if b in wait_by_stage]
    return SimResult(n_runs=n_runs, on_time_probability=probs, p50_completion=pct(0.5), p90_completion=pct(0.9),
                     delayed_orders=delayed, bottleneck_stage=on_route[0] if on_route else "",
                     expected_rework_passes=round(sum(v for a, v in wait_by_stage.items()
                                                      if a in md["rework_activities"]) / n_runs, 2),
                     scenario="+".join(imp) if imp else "baseline")


def explanation_facts(spec: OrderSpec, result: SimResult, details: dict | None = None,
                      confidence: float = 0.85) -> dict:
    """Plain facts for the Gemini explainer (it must not add or change numbers)."""
    from factory.promise import earliest_safe_date, probability_by
    md = model()
    safe = earliest_safe_date(result, confidence)
    return {
        "factory": "real 4TU machining job shop (Levy 2014), simulation discovered from its event log",
        "order": f"{spec.quantity} x {spec.part_name}" + (" (rush)" if spec.is_rush else ""),
        "today_in_factory": str(today()),
        "requested_date": str(spec.requested_due_date),
        "probability_on_time_by_requested_date": round(probability_by(result, spec.requested_due_date), 2),
        f"earliest_date_with_{int(confidence * 100)}pct_confidence": str(safe) if safe else None,
        "typical_finish_p50": str(result.p50_completion), "late_case_finish_p90": str(result.p90_completion),
        "mined_bottleneck": md["bottlenecks"][0] if md["bottlenecks"] else None,
        "bottleneck_on_this_order_route": result.bottleneck_stage or None,
        "current_work_orders_in_factory": len(backlog()),
        "existing_orders_pushed_late": [f"{d.order_id} ({d.customer}, due {d.due_date}, +{d.delay_days} days)"
                                        for d in result.delayed_orders[:5]],
        "expected_rework_steps": result.expected_rework_passes,
        "due_date_rule": "due = release + P75 historical lead time of the part type (no due dates in the data)",
    }
