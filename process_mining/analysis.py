"""Process mining on the simulated event log (Person B).

- PM4Py discovers the directly-follows graph (how orders really flow, including rework loops).
- Pandas computes waiting time, processing time and rework per stage, and finds the bottleneck.
- `late_order_facts` builds the numbers Gemini needs to explain why one order was late.

All times are reported in WORKING hours (factory.yaml shift_hours_per_day), like factory.yaml.
The DFG is returned as Graphviz DOT text, which st.graphviz_chart renders in the browser,
so no Graphviz install is needed.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from contracts import EVENT_LOG_CSV, ORDERS_CSV, LateOrderFacts  # noqa: E402
from factory.sim import load_config  # noqa: E402


# --------------------------------------------------------------------------- loading

def load_event_log(path: str | Path = ROOT / EVENT_LOG_CSV, config: dict | None = None) -> pd.DataFrame:
    """Event log with arrival/wait/processing columns (working hours) added per stage visit."""
    return add_timing(pd.read_csv(path, parse_dates=["start_time", "end_time"]), config)


def add_timing(ev: pd.DataFrame, config: dict | None = None) -> pd.DataFrame:
    """Add arrival/wait/processing (working hours) and external flag to any EVENT_LOG_COLUMNS frame
    (the simulated history or the live portal log)."""
    cfg = config or load_config()
    to_working_h = cfg["shift_hours_per_day"] / 24
    ev = ev.copy()
    ev["start_time"] = pd.to_datetime(ev["start_time"])
    ev["end_time"] = pd.to_datetime(ev["end_time"])
    ev["is_rework"] = ev["is_rework"].astype(str).str.lower().eq("true")
    ev = ev.sort_values(["case_id", "start_time", "end_time"]).reset_index(drop=True)
    # An order arrives at a stage when it finished the previous one (first stage: when it starts).
    ev["arrival_time"] = ev.groupby("case_id")["end_time"].shift(1).fillna(ev["start_time"])
    ev["wait_h"] = (ev["start_time"] - ev["arrival_time"]).dt.total_seconds() / 3600 * to_working_h
    ev["process_h"] = (ev["end_time"] - ev["start_time"]).dt.total_seconds() / 3600 * to_working_h
    ev["external"] = ev["resource"].isin(["Supplier", "Vendor"])
    return ev


def load_orders(path: str | Path = ROOT / ORDERS_CSV) -> pd.DataFrame:
    return pd.read_csv(path, parse_dates=["release_date", "due_date", "completion_date"])


# --------------------------------------------------------------------------- PM4Py

def discover_dfg(ev: pd.DataFrame) -> tuple[dict, dict, dict]:
    """PM4Py directly-follows graph: ({(a, b): count}, start activities, end activities)."""
    import pm4py
    log = pm4py.format_dataframe(ev[["case_id", "activity", "start_time", "end_time"]].copy(),
                                 case_id="case_id", activity_key="activity",
                                 timestamp_key="end_time", start_timestamp_key="start_time")
    return pm4py.discover_dfg(log)


# --------------------------------------------------------------------------- stage statistics

def stage_stats(ev: pd.DataFrame, config: dict | None = None) -> pd.DataFrame:
    """One row per stage in factory order: visits, avg wait, avg processing, rework share, utilisation."""
    cfg = config or load_config()
    order = [s["name"] for s in cfg["stages"]]
    machines = {s["name"]: s["machines"] for s in cfg["stages"]}
    span_h = ((ev["end_time"].max() - ev["start_time"].min()).total_seconds() / 3600
              * cfg["shift_hours_per_day"] / 24)

    g = ev.groupby("activity")
    stats = pd.DataFrame({
        "visits": g.size(),
        "avg_wait_h": g["wait_h"].mean(),
        "p90_wait_h": g["wait_h"].quantile(0.9),
        "avg_process_h": g["process_h"].mean(),
        "rework_visits": g["is_rework"].sum(),
        "external": g["external"].any(),
    })
    stats["rework_share"] = stats["rework_visits"] / stats["visits"]
    busy_h = g["process_h"].sum()
    stats["utilisation"] = [
        None if stats.at[a, "external"] else busy_h[a] / (machines[a] * span_h) for a in stats.index
    ]
    stats = stats.reindex([a for a in order if a in stats.index])
    stats.index.name = "stage"
    return stats.round({"avg_wait_h": 1, "p90_wait_h": 1, "avg_process_h": 1,
                        "rework_share": 3, "utilisation": 2})


def find_bottleneck(stats: pd.DataFrame) -> str:
    """The in-house stage where orders wait longest on average."""
    internal = stats[~stats["external"]]
    return str(internal["avg_wait_h"].idxmax())


def late_vs_on_time(ev: pd.DataFrame, orders: pd.DataFrame) -> pd.DataFrame:
    """Average wait + processing per stage for late vs on-time orders: where late orders lose time."""
    flag = orders.set_index("order_id")["on_time"]
    d = ev.assign(on_time=ev["case_id"].map(flag), total_h=ev["wait_h"] + ev["process_h"])
    t = (d.groupby(["case_id", "activity", "on_time"])["total_h"].sum()   # include rework visits
         .groupby(["activity", "on_time"]).mean().unstack())
    t = t.rename(columns={True: "on_time_h", False: "late_h"})
    t["extra_h_when_late"] = t["late_h"] - t["on_time_h"]
    return t.sort_values("extra_h_when_late", ascending=False).round(1)


# --------------------------------------------------------------------------- process map

def dfg_to_dot(dfg: dict, stats: pd.DataFrame, bottleneck: str, min_count: int = 1,
               rankdir: str = "LR") -> str:
    """Graphviz DOT for the process map. Node colour = avg wait; rework loops dashed orange."""
    order = list(stats.index)
    max_wait = max(float(stats["avg_wait_h"].max()), 1.0)
    lines = ['digraph G {', f'rankdir={rankdir}; bgcolor="transparent"; nodesep=0.3; ranksep=0.25;',
             'node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=10];',
             'edge [fontname="Helvetica", fontsize=9];']
    for stage, row in stats.iterrows():
        heat = row["avg_wait_h"] / max_wait
        fill = "#d62728" if stage == bottleneck else f"#ff{int(255 - 120 * heat):02x}{int(255 - 200 * heat):02x}"
        font = "white" if stage == bottleneck else "black"
        tag = " (external)" if row["external"] else ""
        label = f"{stage}{tag}\\nwait {row['avg_wait_h']:.1f} h | work {row['avg_process_h']:.1f} h"
        lines.append(f'"{stage}" [label="{label}", fillcolor="{fill}", fontcolor="{font}"];')
    for (a, b), n in dfg.items():
        if n < min_count:
            continue
        backward = a in order and b in order and order.index(b) <= order.index(a)
        style = 'style=dashed, color="#ff7f0e", fontcolor="#ff7f0e", constraint=false' if backward else 'color="#888888", fontcolor="#888888"'
        lines.append(f'"{a}" -> "{b}" [label="{n}", {style}];')
    lines.append("}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- late order facts (for Gemini)

def late_order_facts(order_id: str, ev: pd.DataFrame, orders: pd.DataFrame,
                     stats: pd.DataFrame, config: dict | None = None) -> LateOrderFacts:
    """Numbers explaining one order's delay. Gemini only turns these into words."""
    cfg = config or load_config()
    problems = cfg["planted_problems"]
    o = orders.set_index("order_id").loc[order_id]
    mine = ev[ev["case_id"] == order_id]
    bottleneck = find_bottleneck(stats)

    days_late = 0.0
    if pd.notna(o["completion_date"]):
        days_late = max(0.0, (o["completion_date"] - o["due_date"]).total_seconds() / 86400)

    per_stage = mine.groupby("activity")[["wait_h", "process_h"]].sum()
    waits = per_stage["wait_h"].round(1)
    wait_by_stage = waits[waits > 0].sort_values(ascending=False).to_dict()
    slowest = str((per_stage["wait_h"] + per_stage["process_h"]).idxmax())
    rework_stages = sorted(mine.loc[mine["is_rework"], "activity"].unique().tolist())

    # How many orders were already queued or in work at the bottleneck when this order arrived there.
    queue_ahead = 0
    at_b = mine[mine["activity"] == bottleneck]
    if not at_b.empty:
        arrived = at_b["arrival_time"].iloc[0]
        others = ev[(ev["activity"] == bottleneck) & (ev["case_id"] != order_id)]
        queue_ahead = int(((others["arrival_time"] <= arrived) & (others["end_time"] > arrived)).sum())

    hit = []
    if problems["press_brake_bottleneck"]["enabled"] and \
            wait_by_stage.get(problems["press_brake_bottleneck"]["stage"], 0) > stats.loc[bottleneck, "avg_wait_h"]:
        hit.append("press_brake_bottleneck")
    if rework_stages and o["thickness_mm"] <= problems["thin_sheet_weld_rework"]["max_thickness_mm"]:
        hit.append("thin_sheet_weld_rework")
    pas = problems["slow_outsourced_passivation"]
    if pas["enabled"] and (mine.loc[mine["activity"] == pas["stage"], "resource"] == "Vendor").any():
        hit.append("slow_outsourced_passivation")
    if not o["is_rush"] and at_b.size:
        rush_ids = set(orders.loc[orders["is_rush"], "order_id"])
        arrived, started = at_b["arrival_time"].iloc[0], at_b["start_time"].iloc[0]
        others = ev[(ev["activity"] == bottleneck) & ev["case_id"].isin(rush_ids)]
        if ((others["arrival_time"] > arrived) & (others["start_time"] < started)).any():
            hit.append("rush_orders_jump_queue")

    return LateOrderFacts(order_id=order_id, days_late=round(days_late, 1), slowest_stage=slowest,
                          wait_hours_by_stage=wait_by_stage, rework_stages=rework_stages,
                          queue_ahead_at_bottleneck=queue_ahead, planted_problems_hit=hit)


# --------------------------------------------------------------------------- CLI check

if __name__ == "__main__":
    ev, orders = load_event_log(), load_orders()
    stats = stage_stats(ev)
    b = find_bottleneck(stats)
    print(stats.to_string())
    print(f"\nBottleneck: {b}")
    print("\nWhere late orders lose time:\n", late_vs_on_time(ev, orders).head(5).to_string())
    dfg, starts, ends = discover_dfg(ev)
    rework_edges = {k: v for k, v in dfg.items() if k[0] == "Quality Inspection" and k[1] != "Packing and Shipping"}
    print(f"\nDFG: {len(dfg)} edges, rework edges {rework_edges}")
    late_id = orders.loc[~orders["on_time"]].sort_values("completion_date").iloc[-1]["order_id"]
    print("\n", late_order_facts(late_id, ev, orders, stats))
