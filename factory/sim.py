"""12-stage SimPy factory model (Person B).

The same function, `run_factory`, is used for:
Stainless steel sheet-metal shop; stages and planted problems come from factory.yaml.

- generating the 300-order history (data/generate_history.py)
- every Monte Carlo run of Promise Check (factory/promise.py)

Clock unit: working hours since `sim_start_date`. One calendar day = `shift_hours_per_day`
working hours (see `hours_to_datetime`).
"""
from __future__ import annotations

import copy
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import simpy
import yaml

CONFIG_PATH = Path(__file__).resolve().parent.parent / "factory.yaml"

# Stages whose time grows with quantity and depends on the material (factory.yaml time_factor).
SIZE_DEPENDENT_STAGES = {"Laser Cutting", "Deburring", "CNC Bending", "TIG Welding", "Grinding and Polishing"}
# Supplier lead times: they delay the order but are not limited by our machines, so no queue.
EXTERNAL_STAGES = {"Material Procurement"}
INSPECTION_STAGE = "Quality Inspection"
WELD_STAGE = "TIG Welding"
MAX_REWORK_PASSES = 3
RUSH_PRIORITY, NORMAL_PRIORITY = 0, 1   # lower number is served first


# --------------------------------------------------------------------------- config

def load_config(path: str | Path = CONFIG_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def apply_improvements(config: dict, improvements: list[str] | None) -> dict:
    """Return a copy of the config with what-if improvements from factory.yaml applied."""
    cfg = copy.deepcopy(config)
    for name in improvements or []:
        imp = cfg["improvements"][name]
        if "machines_delta" in imp:
            for stage in cfg["stages"]:
                if stage["name"] == imp["stage"]:
                    stage["machines"] += imp["machines_delta"]
        if imp.get("fixes"):
            cfg["planted_problems"][imp["fixes"]]["enabled"] = False
    return cfg


def hours_to_datetime(hours: float, config: dict) -> datetime:
    start = datetime.fromisoformat(config["sim_start_date"])
    return start + timedelta(days=hours / config["shift_hours_per_day"])


def datetime_to_hours(dt: datetime, config: dict) -> float:
    start = datetime.fromisoformat(config["sim_start_date"])
    return (dt - start).total_seconds() / 86400 * config["shift_hours_per_day"]


# --------------------------------------------------------------------------- data

@dataclass
class SimOrder:
    order_id: str
    material: str
    quantity: int
    release_h: float                 # when the order enters the factory
    due_h: float                     # promised completion
    customer: str = ""
    part_name: str = ""
    is_rush: bool = False
    thickness_mm: float = 2.0        # sheet thickness; thin sheets trigger weld rework
    route: list[str] | None = None   # None = all 12 stages in yaml order


@dataclass
class SimOutput:
    events: list[dict] = field(default_factory=list)            # one row per stage visit
    completion_h: dict[str, float] = field(default_factory=dict)
    rework_count: dict[str, int] = field(default_factory=dict)


# --------------------------------------------------------------------------- model

class Factory:
    def __init__(self, config: dict, seed: int | None = None):
        self.cfg = config
        self.seed = seed
        self._rngs: dict[str, random.Random] = {}
        self.env = simpy.Environment()
        self.stages = {s["name"]: s for s in config["stages"]}
        self.stage_order = [s["name"] for s in config["stages"]]
        self.resources = {n: simpy.PriorityResource(self.env, capacity=s["machines"])
                          for n, s in self.stages.items()}
        # Free machine ids per stage, so the event log can name the machine used.
        self.free_machines = {n: [f"{n}#{i + 1}" for i in range(s["machines"])]
                              for n, s in self.stages.items()}
        self.problems = config["planted_problems"]
        self.out = SimOutput()

    def problem_on(self, key: str) -> bool:
        return bool(self.problems.get(key, {}).get("enabled"))

    def rng(self, order: SimOrder) -> random.Random:
        """Each order gets its own random stream (seed + order id). Adding one order to a run
        then leaves every other order's draws unchanged, so with/without comparisons are fair."""
        if order.order_id not in self._rngs:
            self._rngs[order.order_id] = random.Random(f"{self.seed}:{order.order_id}")
        return self._rngs[order.order_id]

    # ---- timing and quality rules

    def vendor_delay(self, stage: str, order: SimOrder) -> float:
        """Slow-vendor problems (e.g. slow_outsourced_passivation): extra turnaround time that
        delays the order but does not occupy one of our machines."""
        delay = 0.0
        for key, p in self.problems.items():
            if p.get("stage") == stage and "extra_mean_h" in p and self.problem_on(key):
                delay += max(0.0, self.rng(order).gauss(p["extra_mean_h"], p.get("extra_std_h", 0)))
        return delay

    def duration(self, stage: str, order: SimOrder) -> float:
        s = self.stages[stage]
        mean, std = s["mean_h"], s["std_h"]
        if stage in SIZE_DEPENDENT_STAGES:
            factor = self.cfg["materials"].get(order.material, {}).get("time_factor", 1.0)
            factor *= 0.5 + order.quantity / 100        # quantity 50 -> 1.0x
            mean, std = mean * factor, std * factor
        return max(0.1 * mean, self.rng(order).gauss(mean, std))

    def fails_inspection(self, order: SimOrder) -> bool:
        rate = self.stages[INSPECTION_STAGE]["fail_rate"]
        thin = self.problems["thin_sheet_weld_rework"]
        welded = WELD_STAGE in (order.route or self.stage_order)   # distortion comes from welding
        if self.problem_on("thin_sheet_weld_rework") and welded and order.thickness_mm <= thin["max_thickness_mm"]:
            rate = thin["fail_rate"]
        return self.rng(order).random() < rate

    def priority(self, order: SimOrder) -> int:
        if order.is_rush and self.problem_on("rush_orders_jump_queue"):
            return RUSH_PRIORITY
        return NORMAL_PRIORITY

    # ---- processes

    def outsourced(self, stage: str) -> bool:
        """A stage with an enabled slow-vendor problem is done by the vendor, not our machines."""
        return any(p.get("stage") == stage and "extra_mean_h" in p and self.problem_on(k)
                   for k, p in self.problems.items())

    def visit(self, stage: str, order: SimOrder, is_rework: bool):
        queued_at = self.env.now
        if stage in EXTERNAL_STAGES or self.outsourced(stage):
            yield self.env.timeout(self.duration(stage, order) + self.vendor_delay(stage, order))
            self.out.events.append({
                "case_id": order.order_id, "activity": stage,
                "resource": "Supplier" if stage in EXTERNAL_STAGES else "Vendor",
                "queued_h": queued_at, "start_h": queued_at, "end_h": self.env.now,
                "is_rework": is_rework,
            })
            return
        with self.resources[stage].request(priority=self.priority(order)) as req:
            yield req
            machine = self.free_machines[stage].pop()
            start = self.env.now
            yield self.env.timeout(self.duration(stage, order))
            self.free_machines[stage].append(machine)
        self.out.events.append({
            "case_id": order.order_id, "activity": stage, "resource": machine,
            "queued_h": queued_at, "start_h": start, "end_h": self.env.now,
            "is_rework": is_rework,
        })

    def job(self, order: SimOrder):
        yield self.env.timeout(max(0.0, order.release_h - self.env.now))
        route = order.route or self.stage_order
        reworks, i, rework_until = 0, 0, -1
        while i < len(route):
            stage = route[i]
            yield from self.visit(stage, order, is_rework=i <= rework_until)
            if (stage == INSPECTION_STAGE and i > 0 and reworks < MAX_REWORK_PASSES
                    and self.fails_inspection(order)):
                # Back to factory.yaml rework_to if this route has it before inspection, else the stage
                # just before inspection (same rule as Person A's portal.store.rework_target).
                target = self.stages[stage].get("rework_to")
                if target not in route[:i]:
                    target = route[i - 1]
                reworks += 1
                rework_until = i                 # redo stages from target up to inspection
                i = route[:i].index(target)
                continue
            i += 1
        self.out.completion_h[order.order_id] = self.env.now
        self.out.rework_count[order.order_id] = reworks

    def run(self, orders: list[SimOrder], until: float | None = None) -> SimOutput:
        for o in orders:
            self.env.process(self.job(o))
        self.env.run(until=until)
        return self.out


def run_factory(orders: list[SimOrder], config: dict | None = None, seed: int | None = None,
                improvements: list[str] | None = None, until: float | None = None) -> SimOutput:
    """Simulate `orders` through the factory once. Deterministic for a given seed."""
    cfg = apply_improvements(config or load_config(), improvements)
    return Factory(cfg, seed).run(orders, until)


# --------------------------------------------------------------------------- smoke test

if __name__ == "__main__":
    import statistics

    rng = random.Random(1)
    mats = ["SS 304", "SS 316", "SS 430"]
    orders, t = [], 0.0
    for k in range(60):
        t += rng.expovariate(1 / 8)
        orders.append(SimOrder(f"T{k:03d}", rng.choice(mats), rng.randint(10, 100), t, t + 160,
                               is_rush=rng.random() < 0.15, thickness_mm=rng.choice([1.0, 1.5, 2.0, 3.0])))

    cfg = load_config()
    for label, imps in [("baseline", None), ("add_press_brake", ["add_press_brake"]),
                        ("all fixes", list(cfg["improvements"]))]:
        out = run_factory(orders, cfg, seed=42, improvements=imps)
        lead = [out.completion_h[o.order_id] - o.release_h for o in orders]
        late = sum(out.completion_h[o.order_id] > o.due_h for o in orders)
        print(f"{label:16s} mean lead {statistics.mean(lead):6.1f} h  late {late}/{len(orders)}  "
              f"reworks {sum(out.rework_count.values())}  events {len(out.events)}")
