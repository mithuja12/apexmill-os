"""Generate the simulated factory history (Person B).

    python data/generate_history.py            # 300 orders, seed 2026

Writes data/orders.csv and data/event_log.csv (columns from contracts.py).
Due dates are what the sales team would naively promise: the sum of average stage
times plus a fixed buffer, with no idea of queues, rework or the planted problems.
That gap is what the demo exposes.
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from contracts import EVENT_LOG_COLUMNS, EVENT_LOG_CSV, ORDER_COLUMNS, ORDERS_CSV  # noqa: E402
from factory.sim import (SIZE_DEPENDENT_STAGES, SimOrder, hours_to_datetime,  # noqa: E402
                         load_config, run_factory)

CUSTOMERS = ["Northwind Aero", "Helix Robotics", "Vantage Medical", "Orbital Pumps", "Kestrel Motors",
             "Brightline Energy", "Summit Hydraulics", "Atlas Rail", "Cobalt Marine", "Pinecrest Tools"]
PARTS = ["Electrical enclosure", "Control panel", "Mounting bracket", "Equipment cover", "Cable tray",
         "Kiosk frame", "Drip tray", "Machine guard", "Instrument chassis", "Hygienic hopper"]
MATERIAL_WEIGHTS = {"SS 304": 0.55, "SS 316": 0.30, "SS 430": 0.15}
THICKNESS_WEIGHTS = {0.8: 0.08, 1.0: 0.12, 1.2: 0.12, 1.5: 0.13, 2.0: 0.25, 3.0: 0.2, 4.0: 0.1}  # ~45% thin
KG_PER_PART = 1.5
MEAN_GAP_H = 8.0           # average working hours between new orders (press brake ~85% busy)
PROMISE_BUFFER = 1.9       # naive quote = 1.9 x sum of average stage times
RUSH_PROMISE = 1.5         # rush orders are promised faster


def naive_lead_time_h(cfg: dict, material: str, quantity: int, is_rush: bool,
                      route: list[str] | None = None) -> float:
    """What a salesperson would quote: average times only, no queues, no rework, no planted problems."""
    factor = cfg["materials"][material]["time_factor"] * (0.5 + quantity / 100)
    stages = [s for s in cfg["stages"] if route is None or s["name"] in route]
    total = sum(s["mean_h"] * (factor if s["name"] in SIZE_DEPENDENT_STAGES else 1) for s in stages)
    return total * (RUSH_PROMISE if is_rush else PROMISE_BUFFER)


# --------------------------------------------------------------------------- routes and deviations
# Real shops don't run every part through every stage, and the floor doesn't always follow the
# documented procedure. Both are what process mining is for: discovery finds the real routes,
# conformance checking finds the deviations. The history gets:
#   - a route per part family (welded or not, hardware inserts or not),
#   - repeat orders (same customer + part seen before) usually skipping Engineering Review,
#   - a few shop-floor deviations from the documented procedure (DEVIATIONS).
# The Promise Check backlog (factory/promise.py) still uses make_orders alone, so it is unchanged.

PART_FAMILY = {
    "Electrical enclosure": (True, True), "Control panel": (True, True), "Instrument chassis": (True, True),
    "Kiosk frame": (True, False), "Machine guard": (True, False), "Hygienic hopper": (True, False),
    "Drip tray": (True, False),
    "Mounting bracket": (False, True),
    "Cable tray": (False, False), "Equipment cover": (False, False),
}  # part -> (welded, hardware inserts)
REPEAT_SKIPS_REVIEW = 0.8          # repeat orders reuse the approved drawing
DEVIATIONS = {
    "bend_before_deburr": 0.06,         # CNC Bending done before Deburring
    "rush_skips_inspection": 0.30,      # share of RUSH orders shipped without Quality Inspection
    "polish_after_passivation": 0.04,   # Grinding and Polishing redone after Passivation
}
ROUTE_SEED_OFFSET = 1              # routes use their own random stream, so make_orders draws are unchanged


def part_route(part_name: str, cfg: dict) -> list[str]:
    """The documented route for a part family."""
    welded, hardware = PART_FAMILY.get(part_name, (True, True))
    return [s["name"] for s in cfg["stages"]
            if (welded or s["name"] != "TIG Welding") and (hardware or s["name"] != "Hardware Insertion")]


def assign_routes(orders: list[SimOrder], cfg: dict, rng: random.Random) -> list[SimOrder]:
    """Give each order its part-family route, repeat-order shortcut and occasional deviations,
    and re-quote its due date for that route. Returns the same list."""
    seen: set[tuple[str, str]] = set()
    for o in orders:
        route = part_route(o.part_name, cfg)
        key = (o.customer, o.part_name)
        if key in seen and rng.random() < REPEAT_SKIPS_REVIEW:
            route.remove("Engineering Review")
        seen.add(key)
        if rng.random() < DEVIATIONS["bend_before_deburr"]:
            i, j = route.index("Deburring"), route.index("CNC Bending")
            route[i], route[j] = route[j], route[i]
        if o.is_rush and rng.random() < DEVIATIONS["rush_skips_inspection"]:
            route.remove("Quality Inspection")
        elif rng.random() < DEVIATIONS["polish_after_passivation"]:
            route.insert(route.index("Passivation") + 1, "Grinding and Polishing")
        o.route = route
        o.due_h = o.release_h + naive_lead_time_h(cfg, o.material, o.quantity, o.is_rush, route)
    return orders


def history_orders(n: int = 300, seed: int = 2026, cfg: dict | None = None) -> list[SimOrder]:
    """The orders of the simulated history (also replayed by factory/impact.py)."""
    cfg = cfg or load_config()
    orders = make_orders(n, cfg, random.Random(seed))
    return assign_routes(orders, cfg, random.Random(seed + ROUTE_SEED_OFFSET))


def make_orders(n: int, cfg: dict, rng: random.Random, start_h: float = 0.0,
                prefix: str = "ORD", first_id: int = 1) -> list[SimOrder]:
    rush_share = cfg["planted_problems"]["rush_orders_jump_queue"]["rush_share"]
    mats, weights = list(MATERIAL_WEIGHTS), list(MATERIAL_WEIGHTS.values())
    orders, t = [], start_h
    for k in range(n):
        t += rng.expovariate(1 / MEAN_GAP_H)
        material = rng.choices(mats, weights)[0]
        qty = rng.randint(10, 120)
        rush = rng.random() < rush_share
        thickness = rng.choices(list(THICKNESS_WEIGHTS), list(THICKNESS_WEIGHTS.values()))[0]
        orders.append(SimOrder(
            order_id=f"{prefix}-{first_id + k:04d}", material=material, quantity=qty,
            release_h=t, due_h=t + naive_lead_time_h(cfg, material, qty, rush),
            customer=rng.choice(CUSTOMERS), part_name=rng.choice(PARTS), is_rush=rush,
            thickness_mm=thickness,
        ))
    return orders


def build_tables(orders: list[SimOrder], out, cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    ev = pd.DataFrame(out.events)
    cost_per_h = {s["name"]: s["cost_per_h"] for s in cfg["stages"]}
    ev["cost"] = (ev["end_h"] - ev["start_h"]) * ev["activity"].map(cost_per_h)
    process_cost = ev.groupby("case_id")["cost"].sum()

    rows = []
    for o in orders:
        done = out.completion_h.get(o.order_id)
        material_cost = o.quantity * KG_PER_PART * cfg["materials"][o.material]["cost_per_kg"]
        rows.append({
            "order_id": o.order_id, "customer": o.customer, "part_name": o.part_name,
            "material": o.material, "quantity": o.quantity,
            "release_date": hours_to_datetime(o.release_h, cfg).isoformat(timespec="minutes"),
            "due_date": hours_to_datetime(o.due_h, cfg).isoformat(timespec="minutes"),
            "completion_date": hours_to_datetime(done, cfg).isoformat(timespec="minutes") if done else "",
            "on_time": bool(done is not None and done <= o.due_h),
            "rework_count": out.rework_count.get(o.order_id, 0), "is_rush": o.is_rush,
            "total_cost": round(process_cost.get(o.order_id, 0.0) + material_cost, 2),
            "thickness_mm": o.thickness_mm,
        })
    orders_df = pd.DataFrame(rows, columns=ORDER_COLUMNS)

    ev["start_time"] = ev["start_h"].map(lambda h: hours_to_datetime(h, cfg).isoformat(timespec="minutes"))
    ev["end_time"] = ev["end_h"].map(lambda h: hours_to_datetime(h, cfg).isoformat(timespec="minutes"))
    log_df = ev.sort_values(["case_id", "start_h"])[EVENT_LOG_COLUMNS].reset_index(drop=True)
    return orders_df, log_df


def main(n: int = 300, seed: int = 2026) -> None:
    cfg = load_config()
    orders = history_orders(n, seed, cfg)
    out = run_factory(orders, cfg, seed=seed)
    orders_df, log_df = build_tables(orders, out, cfg)
    orders_df.to_csv(ROOT / ORDERS_CSV, index=False)
    log_df.to_csv(ROOT / EVENT_LOG_CSV, index=False)

    print(f"{len(orders_df)} orders, {len(log_df)} events -> {ORDERS_CSV}, {EVENT_LOG_CSV}")
    print(f"on time: {orders_df['on_time'].mean():.0%}   avg reworks: {orders_df['rework_count'].mean():.2f}")
    thin = orders_df["thickness_mm"] <= cfg["planted_problems"]["thin_sheet_weld_rework"]["max_thickness_mm"]
    print(orders_df.groupby(thin.rename("thin_sheet"))[["on_time", "rework_count"]].mean().round(2))
    print(orders_df.groupby("material")[["on_time", "rework_count"]].mean().round(2))
    print(orders_df.groupby("is_rush")["on_time"].mean().round(2).rename("on_time by rush"))
    variants = log_df.groupby("case_id")["activity"].apply(tuple).value_counts()
    print(f"trace variants: {len(variants)} (top one covers {variants.iloc[0] / len(orders_df):.0%} of orders)")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int, default=300)
    p.add_argument("--seed", type=int, default=2026)
    a = p.parse_args()
    main(a.n, a.seed)
