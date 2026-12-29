"""Why orders are late (factory manager, Person A): three findings from the real 4TU records, in plain words.

Each finding is one sentence and one small chart, from the event log (factory.promise_4tu).
"""
import pandas as pd
import streamlit as st

from factory import promise_4tu as p4
from portal import auth, ui
from process_mining import benchmark as bm

auth.require_role("factory_manager")
ui.header("Why orders are late", "What makes orders miss their date in this factory.", "Improve")

if not p4.available():
    st.error("The factory's records are missing. Ask the person who installed the app to add them.")
    st.stop()


@st.cache_data
def findings():
    ev, c = p4.log(), p4.cases()
    rw = c["rework_visits"] > 0
    rework = pd.Series({"With rework": 1 - c.loc[rw, "on_time"].mean(),
                        "Without rework": 1 - c.loc[~rw, "on_time"].mean()}) * 100
    stats = bm.stage_stats_generic(ev)
    waits = (stats[stats["visits"] >= 20]["avg_wait_h"].sort_values(ascending=False).head(6) / 24).round(1)
    waiting = ev["wait_h"].sum() / (ev["wait_h"].sum() + ev["busy_h"].sum())
    g = c.groupby("part").agg(n=("on_time", "size"), late=("on_time", lambda s: 1 - s.mean()))
    parts = (g[g["n"] >= 8]["late"].sort_values(ascending=False).head(5) * 100).round(0)
    neck = bm.bottleneck(stats)
    return rework, waits, waiting, parts, 1 - c["on_time"].mean(), int(rw.sum()), len(c), neck


rework, waits, waiting, parts, overall_late, n_rework, n, neck = findings()


def finding(title: str, line: str, values: pd.Series, fmt: str, what: str,
            highlight: str | None = None) -> None:
    with st.container(border=True):
        left, right = st.columns(2, gap="large")
        left.subheader(title)
        left.write(line)
        with right:
            st.markdown(f"**{what}**")
            ui.bars(values, fmt, highlight)


ratio = rework["With rework"] / max(rework["Without rework"], 1)
finding(f"Orders that need rework are late {ratio:.0f} times as often",
        f"{rework['With rework']:.0f}% of the {n_rework} orders sent back for rework were late, against "
        f"{rework['Without rework']:.0f}% of the rest. Finishing rework faster is a good place to start.",
        rework, "{:.0f}%", "Share of orders that were late")
finding("Most of an order's time is spent waiting",
        f"Only {1 - waiting:.0%} of the time is actual work; {waiting:.0%} is waiting between stations. "
        f"The longest waits are before {waits.index[0]} and {waits.index[1]}.",
        waits, "{:.1f} days", "Average wait at each station (amber = the bottleneck)", neck)
finding(f"{parts.index[0]} and {parts.index[1]} orders are late most often",
        f"{parts.iloc[0]:.0f}% of {parts.index[0]} orders and {parts.iloc[1]:.0f}% of {parts.index[1]} orders were "
        f"late, against {overall_late:.0%} for all {n} orders.",
        parts, "{:.0f}%", "Share of orders that were late")

st.caption("Due dates are estimated from how long each part usually takes, because the factory's records don't "
           "include them. To act on a late order, use “Help a late order” on the Overview.")
