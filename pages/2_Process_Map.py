"""Find the bottleneck (Person B): which station holds up the work, and which orders are stuck there.

Plain words only: the process graph and other process-mining detail stay on the analysts' pages."""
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

from portal import auth, ui  # noqa: E402

st.set_page_config(page_title="Find the bottleneck · ApexMill OS", layout="wide")
auth.require_role("factory_manager")
from factory import promise_4tu as p4  # noqa: E402
from process_mining import benchmark as bm  # noqa: E402

REAL = "Real factory (4TU, Levy 2014)"
SHOP = "Simulated shop (ground truth)"
# The manager sees the real factory only; the simulated shop is on the analysts' pages (fallback if the data is missing).
world = REAL if p4.available() else SHOP

if world == REAL:
    import altair as alt

    from factory.promise_4tu_view import open_orders

    ui.header("Find the bottleneck", "The station that holds up the most work, and the orders it affects.")

    @st.cache_data
    def load_real():
        ev = p4.log()
        orders = p4.cases().reset_index().rename(columns={"case_id": "order_id"})[["order_id", "on_time"]]
        return bm.stage_stats_generic(ev), late_vs_on_time(ev, orders)[["late_h", "on_time_h"]].head(6) / 24

    stats, lost = load_real()
    bneck = bm.bottleneck(stats)
    b = stats.loc[bneck]
    opn = open_orders()
    here = opn[opn["Now at"] == bneck]

    ui.answer(f"{bneck} is the bottleneck",
              f"An order waits about {b['avg_wait_h'] / 24:.0f} days at this station, but the work itself takes only "
              f"about {b['avg_work_h']:.0f} hours. No other regular station has a longer average wait.", "amber")

    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Average wait at each station")
        top = stats[stats["eligible"]].head(8)
        ui.bars(top["avg_wait_h"] / 24, "{:.1f} days", bneck)
        rw = stats[stats["rework_stage"] & (stats["avg_wait_h"] > b["avg_wait_h"]) & (stats["visits"] >= bm.MIN_VISITS)]
        if not rw.empty:
            r = rw.iloc[0]
            st.caption(f"{rw.index[0]} has a longer wait ({r['avg_wait_h'] / 24:.1f} days), but it only handles work "
                       "sent back for repair, so it is not counted as the bottleneck.")
    with right:
        st.subheader(f"Open orders that need {bneck} next ({len(here)})")
        if here.empty:
            st.success(f"No open order needs {bneck} next.")
        else:
            st.dataframe(here.sort_values("Due date")[["Work order", "Part", "Due date", "Expected finish"]],
                         hide_index=True, width="stretch", column_config={
                             "Due date": st.column_config.DateColumn("Due", format="D MMM"),
                             "Expected finish": st.column_config.DateColumn("Expected", format="D MMM")})
            st.caption("Earliest due date first. To speed one up, use “Help a late order” on the Overview.")

    st.subheader("Where late orders lose the most time")
    long = lost.rename(columns={"late_h": "Late orders", "on_time_h": "On-time orders"}).rename_axis(
        "Station").reset_index().melt("Station", var_name="Orders", value_name="Days").dropna()
    y = alt.Y("Station:N", sort=list(lost.index), title=None, axis=alt.Axis(labelLimit=320, labelFontSize=14, ticks=False, domain=False))
    off = alt.YOffset("Orders:N", sort=["Late orders", "On-time orders"])
    base = alt.Chart(long).encode(y=y, yOffset=off, x=alt.X("Days:Q", axis=None))
    marks = base.mark_bar().encode(
        color=alt.Color("Orders:N", sort=["Late orders", "On-time orders"],
                        scale=alt.Scale(domain=["Late orders", "On-time orders"], range=["#B3261E", "#9DB9CF"]),
                        legend=alt.Legend(title=None, orient="top", labelFontSize=14)),
        tooltip=["Station", "Orders", alt.Tooltip("Days:Q", format=".1f")])
    text = base.mark_text(align="left", dx=5, fontSize=13, color="#1B2B3A").encode(text=alt.Text("Days:Q", format=".1f"))
    st.altair_chart((marks + text).properties(height=52 * len(lost) + 40), width="stretch")
    st.caption("Average days an order spends at each station, waiting and being worked on.")

    with st.expander("All stations in numbers"):
        t = stats[stats["visits"] >= 20]
        st.dataframe(pd.DataFrame({"Station": t.index, "Times visited": t["visits"].astype(int),
                                   "Wait (days)": (t["avg_wait_h"] / 24).round(1),
                                   "Work (hours)": t["avg_work_h"].round(0).astype(int)}),
                     hide_index=True, width="stretch")
        st.caption("Stations visited 20 or more times. Waits include nights and weekends.")
    st.stop()

ui.header("Process Map", "The one-page summary: how 300 orders really flowed, where they waited and why "
          "they were late. Discovered with PM4Py; times are working hours.", "Process mining · overview")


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
         ("Process variants", n_variants, "Distinct routes through the factory.")])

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
