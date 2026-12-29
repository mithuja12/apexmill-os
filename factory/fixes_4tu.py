"""Test fixes for an at-risk work order on the discovered 4TU factory (factory/promise_4tu.py).

Every number here comes from factory.promise_4tu.simulate. The action agent (rfq/agent.py) may only pick
actions from ACTIONS; this module runs them and measures, for the chosen order and for everyone else:
- how much sooner the order finishes (mean of the runs), its chance of meeting its due date, its safe date;
- side effects: other open orders whose chance of being late rises by 10 points or more;
- other open orders it helps (late chance falls by 10 points or more).
"""
from __future__ import annotations

import random
import statistics
import zlib
from functools import lru_cache

import numpy as np
import simpy

from factory import promise_4tu as p4

RUNS = p4.N_RUNS       # the same runs as the Overview, so every page gives an order the same late risk
SAFE = 0.85
SIDE_EFFECT = 0.10
KIND_ORDER = {"free": 0, "process": 1, "investment": 2}


def actions() -> dict[str, dict]:
    """The fixed action menu. Labels use the mined bottlenecks."""
    b = p4.model()["bottlenecks"] + ["", ""]
    return {
        "prioritise": {"label": "Prioritise this order", "kind": "free",
                       "what": "It goes first in the queue at every machine it still needs."},
        "faster_rework": {"label": "Faster rework turnaround", "kind": "process", "improvement": "faster_rework",
                          "what": "Rework jobs are picked up at once: half the waiting before rework steps."},
        "add_bottleneck": {"label": f"+1 machine at {b[0]}", "kind": "investment",
                           "improvement": "add_bottleneck_machine",
                           "what": f"One more {b[0]} machine (the mined bottleneck)."},
        "add_second": {"label": f"+1 machine at {b[1]}", "kind": "investment",
                       "improvement": "add_second_bottleneck_machine",
                       "what": f"One more {b[1]} machine (the second bottleneck)."},
    }


def _kind(combo: tuple[str, ...]) -> str:
    menu = actions()
    return max((menu[a]["kind"] for a in combo), key=KIND_ORDER.get, default="free")


def _simulate_crn(jobs: list, seed: int, delay_factor: float, improvements_: tuple[str, ...] = ()) -> dict:
    """Same model as factory.promise_4tu.simulate, with one random stream PER ORDER (common random numbers):
    an order draws the same waits and work times in every scenario, so the difference between two scenarios
    is the action, not random noise. The delivery check uses this too.
    promise_4tu.simulate itself is unchanged (published validation and backtest numbers stay)."""
    md = p4.model()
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

    def run(job):
        rng = random.Random(zlib.crc32(f"{seed}|{job.oid}".encode()))
        if job.start_h > env.now:
            yield env.timeout(job.start_h - env.now)
        scale = min(3.0, max(0.5, (job.qty / max(md["median_qty"].get(job.part, job.qty), 1)) ** 0.5))
        for act in job.route:
            d = md["delay"].get(act, md["all_delay"])
            f = delay_factor * (rework_factor if act in md["rework_activities"] else 1.0)
            wait = p4._sample(d, rng) * f
            work = md["busy_part"].get((act, job.part))
            work = p4._sample(work if work is not None else md["busy"].get(act, md["all_busy"]), rng) * scale
            yield env.timeout(wait)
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


def _runs(priority: str | None, improvements: tuple[str, ...], runs: int = RUNS) -> dict[str, list[float]]:
    from factory import updates_4tu
    return _runs_v(priority, improvements, runs, updates_4tu.version())


@lru_cache(maxsize=64)
def _runs_v(priority: str | None, improvements: tuple[str, ...], runs: int, _version: tuple) -> dict[str, list[float]]:
    jobs = [p4._Job(j.oid, j.part, j.qty, j.route, j.start_h, j.due_h, j.oid == priority) for j in p4.backlog()]
    out: dict[str, list[float]] = {j.oid: [] for j in jobs}
    k = p4.delay_factor()
    for s in range(runs):
        done = _simulate_crn(jobs, seed=s, delay_factor=k, improvements_=improvements)
        for oid, h in done.items():
            out[oid].append(h)
    return out


def _late(times: list[float], due_h: float) -> float:
    return sum(t > due_h for t in times) / len(times)


def at_risk(min_late: float = 0.5) -> list[str]:
    """Open orders likely to be late, worst first. Whole percentages, like the Overview."""
    base = _runs(None, ())
    jobs = sorted(p4.backlog(), key=lambda j: -_late(base[j.oid], j.due_h))
    return [j.oid for j in jobs if round(100 * _late(base[j.oid], j.due_h)) >= 100 * min_late]


def evaluate(oid: str, combo: tuple[str, ...]) -> dict:
    """Run one combination of actions for order oid and measure it against doing nothing."""
    menu = actions()
    combo = tuple(sorted(set(a for a in combo if a in menu)))
    priority = oid if "prioritise" in combo else None
    imp = tuple(sorted(menu[a]["improvement"] for a in combo if "improvement" in menu[a]))
    base, new = _runs(None, ()), _runs(priority, imp)
    jobs = {j.oid: j for j in p4.backlog()}
    j = jobs[oid]
    t0, t1 = base[oid], new[oid]
    hurt, helped = [], []
    for other, oj in jobs.items():
        if other == oid:
            continue
        before, after = _late(base[other], oj.due_h), _late(new[other], oj.due_h)
        shift = (statistics.mean(new[other]) - statistics.mean(base[other])) / 24
        if after - before >= SIDE_EFFECT:
            hurt.append({"order": other, "part": oj.part, "late_before": round(before, 2),
                         "late_after": round(after, 2), "days_later": round(shift, 1)})
        elif before - after >= SIDE_EFFECT:
            helped.append(other)
    finish0, finish1 = statistics.mean(t0), statistics.mean(t1)
    return {
        "actions": combo, "label": " + ".join(menu[a]["label"] for a in combo) or "Do nothing",
        "kind": _kind(combo),
        "due": p4.to_date(j.due_h), "already_overdue": j.due_h <= 0,
        "finish_before": p4.to_date(finish0), "finish_after": p4.to_date(finish1),
        "days_sooner": round((finish0 - finish1) / 24, 1),
        "on_time_before": round(1 - _late(t0, j.due_h), 2), "on_time_after": round(1 - _late(t1, j.due_h), 2),
        "safe_date_after": p4.to_date(float(np.quantile(t1, SAFE))),
        "hurts": sorted(hurt, key=lambda h: -h["days_later"]), "helps": len(helped),
    }


def rank(results: list[dict]) -> list[dict]:
    """Fixed rule: no side effects first, then most days saved, then the cheaper kind of action."""
    return sorted(results, key=lambda r: (bool(r["hurts"]), -r["days_sooner"], KIND_ORDER[r["kind"]]))


def order_facts(oid: str) -> dict:
    """Plain facts about the order, for the agent (all from the log and the simulation)."""
    jobs = {j.oid: j for j in p4.backlog()}
    j = jobs[oid]
    base = _runs(None, ())
    md = p4.model()
    now_at = {}
    for x in jobs.values():
        now_at[x.route[0]] = now_at.get(x.route[0], 0) + 1
    counts: dict[str, int] = {}
    for a in j.route:
        if a in md["rework_activities"]:
            counts[a] = counts.get(a, 0) + 1
    rework = [f"{a} ×{n}" if n > 1 else a for a, n in counts.items()]
    return {
        "order": oid, "part": j.part, "quantity": j.qty, "due": str(p4.to_date(j.due_h)),
        "already_overdue": j.due_h <= 0, "today": str(p4.today()),
        "expected_finish": str(p4.to_date(statistics.mean(base[oid]))),
        "chance_of_being_late": round(_late(base[oid], j.due_h), 2),
        "next_step": j.route[0], "steps_left": len(j.route), "remaining_route": list(j.route),
        "rework_steps_left": rework,
        "bottlenecks_on_route": [b for b in md["bottlenecks"] if b in j.route],
        "orders_waiting_at_next_step": now_at.get(j.route[0], 0),
    }
