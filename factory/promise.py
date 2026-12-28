"""Promise Check: can we deliver a new order by a given date? (Person B)

For each of `n_runs` seeds, simulate the factory's current workload twice, without and with
the new order (same seed: every order gets identical random draws in both runs). That gives:
- the new order's on-time probability for each candidate date,
- which existing orders the new one pushes late, and by how much,
- the same answers under what-if improvements from factory.yaml.

Usage:
    from factory.promise import run_promise_check
    result = run_promise_check(spec)                                   # baseline
    better = run_promise_check(spec, improvements=["add_press_brake"]) # what-if
"""
from __future__ import annotations

import random
import statistics
import sys
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from contracts import DelayedOrder, OrderSpec, SimResult  # noqa: E402
from data.generate_history import make_orders  # noqa: E402
from factory.sim import (WELD_STAGE, SimOrder, apply_improvements, datetime_to_hours,  # noqa: E402
                         hours_to_datetime, load_config, run_factory)

NEW_ORDER_ID = "NEW"
BACKLOG_SIZE = 60          # existing orders in the scenario
BACKLOG_SEED = 7
NOW_INDEX = 30             # "today" = release of the 30th backlog order: ~30 in progress, ~30 confirmed
DEFAULT_THICKNESS_MM = 2.0
MIN_EXTRA_LATE_RISK = 0.10  # report an existing order if the new one raises its P(late) by >= 10 points


@lru_cache(maxsize=1)
def _backlog() -> tuple[tuple[SimOrder, ...], float]:
    """The factory's existing orders and the 'now' time (working hours). Fixed, so every check is comparable."""
    orders = make_orders(BACKLOG_SIZE, load_config(), random.Random(BACKLOG_SEED), prefix="WIP")
    return tuple(orders), orders[NOW_INDEX].release_h


def today() -> date:
    """The scenario's current date (Person A / the page should use this, not the real clock)."""
    _, now_h = _backlog()
    return hours_to_datetime(now_h, load_config()).date()


def existing_orders() -> list[SimOrder]:
    return list(_backlog()[0])


class UnknownMaterialError(ValueError):
    """The order's material is not one of factory.yaml's materials (SS 304 / SS 316 / SS 430)."""


def check_material(material: str, cfg: dict | None = None) -> None:
    known = list((cfg or load_config())["materials"])
    if material not in known:
        raise UnknownMaterialError(f"Unknown material {material!r}; the factory only processes {', '.join(known)}.")


def spec_to_sim_order(spec: OrderSpec, now_h: float, cfg: dict) -> SimOrder:
    check_material(spec.material, cfg)
    stage_names = [s["name"] for s in cfg["stages"]]
    route = [s for s in stage_names if s in set(spec.operations)] or None
    due = datetime.combine(spec.requested_due_date, time(23, 59))
    return SimOrder(
        order_id=NEW_ORDER_ID, material=spec.material,
        quantity=spec.quantity, release_h=now_h, due_h=datetime_to_hours(due, cfg),
        customer=spec.customer, part_name=spec.part_name, is_rush=spec.is_rush,
        thickness_mm=spec.thickness_mm if spec.thickness_mm is not None else DEFAULT_THICKNESS_MM,
        route=route,
    )


def live_order(order_id: str, customer: str, part_name: str, material: str, quantity: int,
               promised_date: date, remaining_route: list[str], thickness_mm: float | None = None,
               is_rush: bool = False) -> SimOrder:
    """An order already in the factory (e.g. a portal project), entering the simulation today at the
    first stage it still has to do. Pass the result to run_promise_check(live_orders=...)."""
    cfg = load_config()
    check_material(material, cfg)
    _, now_h = _backlog()
    known = {s["name"] for s in cfg["stages"]}
    return SimOrder(
        order_id=order_id, material=material, quantity=int(quantity), release_h=now_h,
        due_h=_end_of_day_h(promised_date, cfg), customer=customer, part_name=part_name,
        is_rush=bool(is_rush), thickness_mm=thickness_mm if thickness_mm is not None else DEFAULT_THICKNESS_MM,
        route=[s for s in remaining_route if s in known],
    )


def _live_key(live: list[SimOrder]) -> tuple:
    """Hashable description of live orders, so the cached 'without' runs are reused safely."""
    return tuple((o.order_id, o.customer, o.part_name, o.material, o.quantity, o.release_h, o.due_h,
                  o.is_rush, o.thickness_mm, tuple(o.route or ())) for o in live)


def _from_key(key: tuple) -> list[SimOrder]:
    return [SimOrder(order_id=k[0], customer=k[1], part_name=k[2], material=k[3], quantity=k[4],
                     release_h=k[5], due_h=k[6], is_rush=k[7], thickness_mm=k[8], route=list(k[9]))
            for k in key]


@lru_cache(maxsize=16)
def _completions_without_new(improvements: tuple[str, ...], n_runs: int, seed: int,
                             live_key: tuple = ()) -> dict[str, list[float]]:
    """Existing orders' finish times without the new order. Same for every order checked, so cached."""
    scenario_cfg = apply_improvements(load_config(), list(improvements))
    backlog = list(_backlog()[0]) + _from_key(live_key)
    res: dict[str, list[float]] = {o.order_id: [] for o in backlog}
    for r in range(n_runs):
        base = run_factory(backlog, scenario_cfg, seed=seed + r)
        for o in backlog:
            res[o.order_id].append(base.completion_h[o.order_id])
    return res


def _end_of_day_h(d: date, cfg: dict) -> float:
    return datetime_to_hours(datetime.combine(d, time(23, 59)), cfg)


def run_promise_check(spec: OrderSpec, n_runs: int = 200, improvements: list[str] | None = None,
                      seed: int = 0, details: dict | None = None,
                      live_orders: list[SimOrder] | None = None) -> SimResult:
    """Pass a dict as `details` to also receive the new order's average wait per stage
    (working hours), for `explanation_facts`.
    `live_orders` (from `live_order`) are real orders already in the factory, e.g. portal projects;
    they are simulated alongside the background workload and can appear in `delayed_orders`.
    Raises UnknownMaterialError if the order's material is not in factory.yaml."""
    cfg = load_config()
    scenario_cfg = apply_improvements(cfg, improvements)
    background, now_h = _backlog()
    new = spec_to_sim_order(spec, now_h, cfg)
    live_key = _live_key(list(live_orders or []))
    backlog = list(background) + _from_key(live_key)

    done_new: list[float] = []
    reworks: list[int] = []
    wait_by_stage: dict[str, float] = {}
    without = _completions_without_new(tuple(improvements or ()), n_runs, seed, live_key)
    with_new: dict[str, list[float]] = {o.order_id: [] for o in backlog}

    for r in range(n_runs):
        out = run_factory(backlog + [new], scenario_cfg, seed=seed + r)
        done_new.append(out.completion_h[NEW_ORDER_ID])
        reworks.append(out.rework_count[NEW_ORDER_ID])
        for e in out.events:
            if e["case_id"] == NEW_ORDER_ID:
                wait_by_stage[e["activity"]] = wait_by_stage.get(e["activity"], 0.0) + e["start_h"] - e["queued_h"]
        for o in backlog:
            with_new[o.order_id].append(out.completion_h[o.order_id])

    if details is not None:
        details["avg_wait_h_by_stage"] = {k: round(v / n_runs, 1) for k, v in
                                          sorted(wait_by_stage.items(), key=lambda kv: -kv[1]) if v / n_runs >= 0.1}
        details["now"] = hours_to_datetime(now_h, cfg).date()

    # On-time probability for each day from tomorrow until nearly every run has finished.
    start = hours_to_datetime(now_h, cfg).date()
    done_sorted = sorted(done_new)
    last = hours_to_datetime(done_sorted[int(0.99 * (n_runs - 1))], cfg).date()
    last = max(last, spec.requested_due_date) + timedelta(days=2)
    probs, d = {}, start + timedelta(days=1)
    while d <= last:
        cutoff = _end_of_day_h(d, cfg)
        probs[d] = sum(h <= cutoff for h in done_new) / n_runs
        d += timedelta(days=1)

    delayed = []
    for o in backlog:
        p_late_before = sum(h > o.due_h for h in without[o.order_id]) / n_runs
        p_late_after = sum(h > o.due_h for h in with_new[o.order_id]) / n_runs
        if p_late_after - p_late_before >= MIN_EXTRA_LATE_RISK:
            mean_with = statistics.mean(with_new[o.order_id])
            shift_h = mean_with - statistics.mean(without[o.order_id])
            delayed.append(DelayedOrder(
                order_id=o.order_id, customer=o.customer,
                due_date=hours_to_datetime(o.due_h, cfg).date(),
                expected_completion=hours_to_datetime(mean_with, cfg).date(),
                delay_days=round(shift_h / cfg["shift_hours_per_day"], 1),
            ))
    delayed.sort(key=lambda x: x.delay_days, reverse=True)

    if details is not None:
        live_ids = [k[0] for k in live_key]
        details["live_order_risk"] = [{
            "order_id": oid,
            "customer": next(o.customer for o in backlog if o.order_id == oid),
            "promised": hours_to_datetime(next(o.due_h for o in backlog if o.order_id == oid), cfg).date(),
            "p_late_without_new": sum(h > o_due for h in without[oid]) / n_runs,
            "p_late_with_new": sum(h > o_due for h in with_new[oid]) / n_runs,
            "expected_finish_with_new": hours_to_datetime(statistics.mean(with_new[oid]), cfg).date(),
        } for oid in live_ids for o_due in [next(o.due_h for o in backlog if o.order_id == oid)]]

    pct = lambda q: hours_to_datetime(done_sorted[int(q * (n_runs - 1))], cfg).date()  # noqa: E731
    return SimResult(
        n_runs=n_runs, on_time_probability=probs,
        p50_completion=pct(0.5), p90_completion=pct(0.9),
        delayed_orders=delayed,
        bottleneck_stage=max(wait_by_stage, key=wait_by_stage.get) if wait_by_stage else "",
        expected_rework_passes=round(statistics.mean(reworks), 2),
        scenario="+".join(improvements) if improvements else "baseline",
    )


def probability_by(result: SimResult, d: date) -> float:
    """P(on time) for a specific date (0 before the range, 1 after it)."""
    if d in result.on_time_probability:
        return result.on_time_probability[d]
    return 0.0 if d < min(result.on_time_probability) else 1.0


def earliest_safe_date(result: SimResult, confidence: float = 0.85) -> date | None:
    """First date the order is delivered by with at least `confidence` probability."""
    for d in sorted(result.on_time_probability):
        if result.on_time_probability[d] >= confidence:
            return d
    return None


def explanation_facts(spec: OrderSpec, result: SimResult, details: dict | None = None,
                      confidence: float = 0.85) -> dict:
    """Plain facts about a Promise Check, for Person A's Gemini explainer.
    Gemini should only put these into words; it must not invent or change numbers."""
    cfg = load_config()
    problems = cfg["planted_problems"]
    thin = problems["thin_sheet_weld_rework"]
    thickness = spec.thickness_mm if spec.thickness_mm is not None else DEFAULT_THICKNESS_MM
    improvements = result.scenario.split("+") if result.scenario != "baseline" else []
    active = {k for k, p in apply_improvements(cfg, improvements)["planted_problems"].items() if p["enabled"]}

    factors = []
    if "press_brake_bottleneck" in active:
        factors.append("Only one press brake (CNC Bending); every part needs bending, so orders queue there.")
    welded = not spec.operations or WELD_STAGE in spec.operations
    if "thin_sheet_weld_rework" in active and welded and thickness <= thin["max_thickness_mm"]:
        factors.append(f"Sheet is {thickness} mm (<= {thin['max_thickness_mm']} mm): thin sheets distort in TIG "
                       f"welding and fail inspection about {thin['fail_rate']:.0%} of the time, causing rework.")
    if "slow_outsourced_passivation" in active:
        p = problems["slow_outsourced_passivation"]
        factors.append(f"Passivation is outsourced: about {p['extra_mean_h']} working hours extra turnaround, "
                       f"varying by +/- {p['extra_std_h']} h.")
    if "rush_orders_jump_queue" in active and not spec.is_rush:
        factors.append("Rush orders jump the queue ahead of normal orders like this one.")

    safe = earliest_safe_date(result, confidence)
    return {
        "order": f"{spec.quantity} x {spec.part_name}, {spec.material}, {thickness} mm, "
                 f"{'rush' if spec.is_rush else 'normal priority'}",
        "today": str((details or {}).get("now", today())),
        "requested_date": str(spec.requested_due_date),
        "probability_on_time_by_requested_date": round(probability_by(result, spec.requested_due_date), 3),
        f"earliest_date_with_{int(confidence * 100)}pct_confidence": str(safe) if safe else "beyond simulated range",
        "typical_finish_p50": str(result.p50_completion),
        "late_case_finish_p90": str(result.p90_completion),
        "stage_where_order_waits_longest": result.bottleneck_stage,
        "average_wait_hours_by_stage": (details or {}).get("avg_wait_h_by_stage", {}),
        "expected_rework_passes": result.expected_rework_passes,
        "existing_orders_pushed_late": [
            f"{d.order_id} ({d.customer}), due {d.due_date}, pushed back {d.delay_days} days"
            for d in result.delayed_orders],
        "factory_problems_affecting_this_order": factors,
        "scenario": result.scenario,
        "simulation_runs": result.n_runs,
    }


if __name__ == "__main__":
    import time as _t
    t0 = _t.perf_counter()
    spec = OrderSpec(part_name="Electrical enclosure", material="SS 316", quantity=80,
                     requested_due_date=today() + timedelta(days=7), thickness_mm=1.2)
    cfg = load_config()
    print(f"today = {today()}  requested = {spec.requested_due_date}")
    for imps in [None, ["add_press_brake"], ["weld_fixture_thin_sheet"], ["in_house_passivation"],
                 list(cfg["improvements"])]:
        r = run_promise_check(spec, improvements=imps)
        print(f"{r.scenario:80s} P(on time by requested)={probability_by(r, spec.requested_due_date):.0%} "
              f"p50={r.p50_completion} p90={r.p90_completion} reworks={r.expected_rework_passes} "
              f"bottleneck={r.bottleneck_stage} delayed={len(r.delayed_orders)}")
    print(f"{_t.perf_counter() - t0:.1f}s for 5 checks")
    r = run_promise_check(spec)
    for d in r.delayed_orders[:5]:
        print("  delayed:", d)
