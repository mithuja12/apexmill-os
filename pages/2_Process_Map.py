"""Process Map page (Person B): how orders really flow, where they wait, and why they're late."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from factory.impact import improvement_impact  # noqa: E402
from process_mining.analysis import (dfg_to_dot, discover_dfg, find_bottleneck,  # noqa: E402
                                     late_order_facts, late_vs_on_time, load_event_log,
                                     load_orders, stage_stats)

from portal import ui  # noqa: E402

st.set_page_config(page_title="Where we lose time · ApexMill OS", layout="wide")
from factory import promise_4tu as p4  # noqa: E402
from process_mining import benchmark as bm  # noqa: E402

REAL = "Real factory (4TU, Levy 2014)"
SHOP = "Simulated shop (ground truth)"
# The manager sees the real factory only; the simulated shop is on the analysts' pages (fallback if the data is missing).
world = REAL if p4.available() else SHOP

if world == REAL:
    ui.header("Where we lose time", "How 225 real orders moved through the factory, and where they waited.",
              "Improve")

    @st.cache_data
    def load_real():
        ev = p4.log()
        st_ = bm.stage_stats_generic(ev)
        pos = ev.assign(i=ev.groupby("case_id").cumcount()).groupby("activity")["i"].median()
        st_ = st_.loc[pos.sort_values().index.intersection(st_.index)]
        st_ = st_.rename(columns={"avg_work_h": "avg_process_h"})
        dfg, _, _ = discover_dfg(ev)
        return ev, st_, dfg

    ev, stats, dfg = load_real()
    c = p4.cases()
    bneck = bm.bottleneck(stats)
    b = stats.loc[bneck]
    waiting = ev["wait_h"].sum() / (ev["wait_h"].sum() + ev["busy_h"].sum())
    ui.kpis([("Bottleneck", bneck, "The station where orders wait longest."),
             ("Wait at the bottleneck", f"{b['avg_wait_h'] / 24:.0f} days",
              f"Average wait before {bneck}, for about {b['avg_process_h']:.0f} hours of work."),
             ("Time spent waiting", f"{waiting:.0%}", "Share of all order time spent waiting, not being worked on."),
             ("Different routes", f"{c['trace'].nunique()}",
              f"Distinct routes taken by {len(c)} orders: there is no single standard route.")])

    st.subheader("How work flows")
    view = st.segmented_control("Show", ["Main routes", "All routes"], default="Main routes",
                                label_visibility="collapsed") or "Main routes"
    min_n = 20 if view == "Main routes" else 5
    keep = {a for (x, y), n in dfg.items() if n >= min_n for a in (x, y)}
    st.graphviz_chart(dfg_to_dot(dfg, stats.loc[[a for a in stats.index if a in keep]], bneck,
                                 min_count=min_n, rankdir="LR"), width="stretch")
    st.caption("Each box is a station: average wait before it and work time. Each arrow shows how many orders "
               "went from one station straight to the next. Red = bottleneck; dashed orange = work sent back. "
               + ("Main routes = paths taken 20 or more times." if view == "Main routes"
                  else "All routes = paths taken 5 or more times."))

    left, right = st.columns(2)
    with left:
        st.subheader("Where late orders lose time")
        orders = c.reset_index().rename(columns={"case_id": "order_id"})[["order_id", "on_time"]]
        lv = late_vs_on_time(ev, orders)[["on_time_h", "late_h"]].head(6) / 24
        lv.columns = ["On-time orders", "Late orders"]
        st.bar_chart(lv, stack=False, horizontal=True, height=300, x_label="", y_label="", sort=False)
        st.caption("Average days per order spent at each station (waiting and work), late orders against "
                   "on-time ones.")
    with right:
        st.subheader("Longest waits")
        t = stats[stats["visits"] >= 20].sort_values("avg_wait_h", ascending=False).head(8)
        table = pd.DataFrame({"Station": t.index, "Orders": t["visits"].astype(int),
                              "Wait (days)": (t["avg_wait_h"] / 24).round(1),
                              "Work (hours)": t["avg_process_h"].round(0).astype(int),
                              "Sent back": (t["rework_share"] * 100).round(0).astype(int).astype(str) + "%"})
        st.dataframe(table, hide_index=True, width="stretch")
        st.caption("Stations visited 20 or more times, longest average wait first.")
    st.stop()

ui.header("Process Map", "The one-page summary: how 300 orders really flowed, where they waited and why "
          "they were late. Discovered with PM4Py; times are working hours.", "Process mining · overview")
st.caption("Go deeper, one question at a time. Each step records what it found here.")
ui.journey("")


@st.cache_data
def load():
    ev, orders = load_event_log(), load_orders()
    stats = stage_stats(ev)
    dfg, _, _ = discover_dfg(ev)
    return ev, orders, stats, dfg


ev, orders, stats, dfg = load()
bottleneck = find_bottleneck(stats)
b = stats.loc[bottleneck]

n_variants = ev.groupby("case_id")["activity"].apply(tuple).nunique()
ui.kpis([("Orders on time", f"{orders['on_time'].mean():.0%}"), ("Bottleneck", bottleneck),
         ("Avg wait at bottleneck", f"{b['avg_wait_h']:.0f} h"),
         ("Orders with rework", f"{(orders['rework_count'] > 0).mean():.0%}"),
         ("Process variants", n_variants, "Distinct routes through the factory. See Variants & Performance.")])

left, right = st.columns([2, 3])
with left:
    st.subheader("How work flows")
    st.caption("Red = bottleneck; darker = longer average wait. "
               "Dashed orange arrows are rework loops after a failed inspection.")
    st.graphviz_chart(dfg_to_dot(dfg, stats, bottleneck, rankdir="TB"), width="stretch")
with right:
    st.subheader("Where late orders lose time")
    st.caption("Average hours per stage (wait + work), late vs on-time orders.")
    st.bar_chart(late_vs_on_time(ev, orders)[["on_time_h", "late_h"]].head(6), stack=False,
                 x_label="", y_label="hours")
    st.subheader("Stage statistics")
    table = stats[["avg_wait_h", "p90_wait_h", "avg_process_h", "utilisation", "rework_share"]].copy()
    table[["utilisation", "rework_share"]] *= 100
    st.dataframe(
        table, width="stretch",
        column_config={
            "avg_wait_h": st.column_config.NumberColumn("Avg wait (h)", format="%.1f"),
            "p90_wait_h": st.column_config.NumberColumn("P90 wait (h)", format="%.1f"),
            "avg_process_h": st.column_config.NumberColumn("Avg work (h)", format="%.1f"),
            "utilisation": st.column_config.ProgressColumn("Busy", format="%.0f%%", min_value=0, max_value=100),
            "rework_share": st.column_config.NumberColumn("Rework visits", format="%.0f%%"),
        },
    )

SCENARIO_NAMES = {"Current factory": "Current factory", "add_press_brake": "Add a 2nd press brake",
                  "weld_fixture_thin_sheet": "Weld fixture for thin sheets",
                  "in_house_passivation": "Passivation in-house", "cap_rush_orders": "Cap rush orders",
                  "All improvements": "All improvements"}
st.subheader("What if we had fixed the problems?")
st.caption("The same 300 orders replayed through the factory with each improvement (average of 5 simulations).")
impact = pd.DataFrame(improvement_impact())
impact["scenario"] = impact["scenario"].map(lambda s: SCENARIO_NAMES.get(s, s))
impact[["on_time", "orders_with_rework"]] *= 100
st.dataframe(
    impact.set_index("scenario")[["on_time", "on_time_gain_pts", "avg_lead_days", "lead_days_saved",
                                  "orders_with_rework"]],
    width="stretch",
    column_config={
        "on_time": st.column_config.ProgressColumn("On time", format="%.0f%%", min_value=0, max_value=100),
        "on_time_gain_pts": st.column_config.NumberColumn("On-time change (pts)", format="%+.0f"),
        "avg_lead_days": st.column_config.NumberColumn("Avg lead time (days)", format="%.1f"),
        "lead_days_saved": st.column_config.NumberColumn("Days saved", format="%+.1f"),
        "orders_with_rework": st.column_config.NumberColumn("Orders with rework", format="%.0f%%"),
    },
)

st.subheader("Why was this order late?")
late = orders.loc[~orders["on_time"]].sort_values("completion_date", ascending=False)
oid = st.selectbox("Late order", late["order_id"], format_func=lambda i: (
    f"{i} · {late.set_index('order_id').at[i, 'customer']} · {late.set_index('order_id').at[i, 'part_name']}"))
facts = late_order_facts(oid, ev, orders, stats)
f1, f2, f3 = st.columns(3)
f1.metric("Days late", facts.days_late)
f2.metric("Slowest stage", facts.slowest_stage)
f3.metric(f"Orders ahead at {bottleneck}", facts.queue_ahead_at_bottleneck)
st.write("**Planted problems hit:** " + (", ".join(facts.planted_problems_hit) or "none"))
st.write("**Waiting hours by stage:**", facts.wait_hours_by_stage)
st.caption("Person A's Gemini explainer turns these facts into a plain-English explanation.")
