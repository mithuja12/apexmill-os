"""What would fixing each planted problem have done to the past 300 orders? (Person B)

Replays the exact same order history (same orders, same seeds) through the factory with
each improvement from factory.yaml, so the only difference is the fix itself.
"""
from __future__ import annotations

import statistics
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from data.generate_history import history_orders  # noqa: E402
from factory.sim import load_config, run_factory  # noqa: E402

HISTORY_N, HISTORY_SEED = 300, 2026   # must match data/generate_history.py defaults
REPLAY_SEEDS = 5                      # average a few seeds so one lucky run doesn't decide


def _summary(orders, improvements: list[str] | None, shift_h: float) -> dict:
    on_time, lead, rework = [], [], []
    cfg = load_config()
    for k in range(REPLAY_SEEDS):
        out = run_factory(orders, cfg, seed=HISTORY_SEED + k, improvements=improvements)
        on_time.append(sum(out.completion_h[o.order_id] <= o.due_h for o in orders) / len(orders))
        lead.append(statistics.mean(out.completion_h[o.order_id] - o.release_h for o in orders))
        rework.append(sum(v > 0 for v in out.rework_count.values()) / len(orders))
    return {"on_time": statistics.mean(on_time),
            "avg_lead_days": statistics.mean(lead) / shift_h,
            "orders_with_rework": statistics.mean(rework)}


@lru_cache(maxsize=1)
def improvement_impact() -> list[dict]:
    """One row per scenario: current factory, each improvement alone, and all together."""
    cfg = load_config()
    orders = history_orders(HISTORY_N, HISTORY_SEED, cfg)
    shift_h = cfg["shift_hours_per_day"]
    scenarios = [("Current factory", None)]
    scenarios += [(k, [k]) for k in cfg["improvements"]]
    scenarios += [("All improvements", list(cfg["improvements"]))]

    rows = []
    for name, imps in scenarios:
        s = _summary(orders, imps, shift_h)
        fixes = cfg["improvements"][name]["fixes"] if imps and len(imps) == 1 else ""
        rows.append({"scenario": name,
                     "fixes": cfg["planted_problems"][fixes]["description"] if fixes else "",
                     **s})
    base = rows[0]
    for r in rows:
        r["on_time_gain_pts"] = (r["on_time"] - base["on_time"]) * 100
        r["lead_days_saved"] = base["avg_lead_days"] - r["avg_lead_days"]
    return rows


if __name__ == "__main__":
    import time
    t = time.perf_counter()
    for r in improvement_impact():
        print(f"{r['scenario']:26s} on time {r['on_time']:5.0%} ({r['on_time_gain_pts']:+5.1f} pts)  "
              f"lead {r['avg_lead_days']:5.1f} d ({r['lead_days_saved']:+.1f})  rework {r['orders_with_rework']:.0%}")
    print(f"{time.perf_counter() - t:.1f}s")
