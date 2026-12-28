"""Why orders are late (factory manager, Person A): four findings from the real 4TU records, in plain words.

Each finding is one sentence and one small chart. Sources: the event log (factory.promise_4tu), and the
conformance results the benchmark saved (benchmark_results/4tu_deviations.csv). No algorithm names here; the
analysts' pages hold the methods.
"""
from pathlib import Path

import pandas as pd
import streamlit as st

from factory import promise_4tu as p4
from portal import auth, ui
from process_mining import benchmark as bm

auth.require_role("factory_manager")
ui.header("Why orders are late", "What makes orders miss their date in this factory.", "Improve")

if not p4.available():
    st.error("The factory's records are missing. Open Settings and run the System check for help.")
    st.stop()

ROOT = Path(__file__).resolve().parents[2]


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
    dev_path = ROOT / "benchmark_results" / "4tu_deviations.csv"
    skipped = None
    if dev_path.exists():
        d = pd.read_csv(dev_path)
        d = d[d["type"].str.startswith("Skipped")].head(5)
        skipped = pd.Series((d["share"] * 100).round(0).values, index=d["activity"].values)
    return rework, waits, waiting, parts, 1 - c["on_time"].mean(), skipped, int(rw.sum()), len(c)


rework, waits, waiting, parts, overall_late, skipped, n_rework, n = findings()


def finding(title: str, line: str, chart: pd.Series, unit: str) -> None:
    with st.container(border=True):
        left, right = st.columns([2, 3])
        left.markdown(f"#### {title}")
        left.write(line)
        right.bar_chart(chart.rename(unit), horizontal=True, height=max(140, 42 * len(chart)), x_label="",
                        y_label="", sort=False)
        right.caption(unit[0].upper() + unit[1:])


ratio = rework["With rework"] / max(rework["Without rework"], 1)
finding(f"Orders that need rework are late {ratio:.0f}× as often",
        f"{rework['With rework']:.0f}% of the {n_rework} orders sent back for rework were late, against "
        f"{rework['Without rework']:.0f}% of the rest. Getting rework done faster is the biggest lever.",
        rework.round(0), "% late")
finding("Most of an order's time is spent waiting",
        f"Only {1 - waiting:.0%} of the time is actual work; {waiting:.0%} is waiting between stations. "
        f"The longest waits are before {waits.index[0]} and {waits.index[1]}.",
        waits, "days of waiting (average)")
finding(f"{parts.index[0]} and {parts.index[1]} orders are late most often",
        f"{parts.iloc[0]:.0f}% of {parts.index[0]} orders and {parts.iloc[1]:.0f}% of {parts.index[1]} orders were "
        f"late, against {overall_late:.0%} for all {n} orders.",
        parts, "% late")
if skipped is not None and not skipped.empty:
    finding("Steps are often skipped",
            f"Compared with the factory's usual process, {skipped.index[0].lower()} is skipped in "
            f"{skipped.iloc[0]:.0f}% of orders. Either the process really varies, or the step isn't being "
            "recorded: both are worth checking on the floor.",
            skipped, "% of orders")

st.caption("Due date = the usual delivery time for that part (the data has no due dates). To act on a late order, "
           "use Find a fix on the Overview.")
