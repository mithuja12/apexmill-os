"""Process Mining · Event Log: what process mining needs as input, and what this log contains."""
import altair as alt
import pandas as pd
import streamlit as st

from portal import auth, ui
from process_mining import lab
from process_mining import mining as m

auth.require_role("factory_manager")
source, f, ev, cases = lab.filter_panel()

ui.header("Event Log", "The raw material of process mining: one row per step of every order, with "
          "timestamps. Everything on the next pages is computed from this table.", "Process mining · 1 of 5")
pm = ui.MiningPage("log")

ui.explain("How process mining works", """
Process mining turns the **event data** that systems already record (ERP, MES, ticketing, our portal) into
a picture of how the process **really** runs, instead of how the procedure says it should run.

An event log needs at least three columns:

| Column | Here | XES standard key |
|---|---|---|
| **Case ID**: which order the step belongs to | `case_id` (ORD-0001, P-1001) | `case:concept:name` |
| **Activity**: what was done | `activity` (CNC Bending ...) | `concept:name` |
| **Timestamp**: when | `start_time`, `end_time` | `time:timestamp` |

Optional columns make richer analysis possible: the **resource** (machine, supplier, person) enables social
network and workload analysis, and **case attributes** (material, thickness, rush) enable root-cause analysis.

There are three kinds of process mining, and the next pages cover all three:
1. **Discovery**: build a process model from the log, with no model given in advance.
2. **Conformance checking**: compare the log with the documented procedure (SOP) and find deviations.
3. **Enhancement**: add performance, resources and outcomes to the model, to find bottlenecks and root causes.
""")

lab.empty_guard(ev, 1)
s = m.log_summary(ev, cases)
pm.finding(f"{s['cases']} orders took {s['variants']} different routes through {s['activities']} steps",
           f"{s['rework_cases']} orders ({s['rework_cases'] / max(s['cases'], 1):.0%}) went through rework"
           + (f" · average lead time {s['avg_lead_days']:.1f} days" if s["avg_lead_days"] else "")
           + ". Each variant is a distinct sequence of steps; the next pages explain why they differ.",
           short=f"{s['cases']} cases · {s['variants']} variants", icon="📋")
ui.kpis([
    ("Cases", f"{s['cases']}", "Orders (process instances) in the log after filters."),
    ("Events", f"{s['events']:,}", "Stage visits, including rework passes."),
    ("Activities", s["activities"], "Distinct process steps."),
    ("Variants", s["variants"], "Distinct sequences of activities. 1 variant = everyone follows the same route."),
    ("Resources", s["resources"], "Machines, suppliers, vendors or people that performed steps."),
    ("Avg lead time", f"{s['avg_lead_days']:.1f} d" if s["avg_lead_days"] else "–",
     "First step start to last step end, calendar days."),
], columns=6)
st.caption(f"Time span: {s['start']:%d %b %Y} → {s['end']:%d %b %Y} · "
           f"{s['rework_cases']} cases with rework · source: {lab.SOURCES[source]}")
if source == "live":
    st.info("The live log comes from project managers' Started/Completed updates in the portal. "
            "Its cases are still running, so traces are incomplete: that's normal for live process mining.")

tab_table, tab_dotted, tab_dist, tab_quality = st.tabs(
    ["📋 Events", "🟦 Dotted chart", "📊 Distributions", "🧪 Data quality"])

with tab_table:
    st.caption("The event log as process-mining tools receive it. Wait = time between finishing the previous "
               "step and starting this one; work = time on this step (working hours).")
    show = ev[["case_id", "activity", "start_time", "end_time", "resource", "is_rework", "wait_h", "process_h"]]
    st.dataframe(show, width="stretch", hide_index=True, height=380, column_config={
        "case_id": "Case ID", "activity": "Activity", "start_time": st.column_config.DatetimeColumn("Start"),
        "end_time": st.column_config.DatetimeColumn("End"), "resource": "Resource",
        "is_rework": st.column_config.CheckboxColumn("Rework"),
        "wait_h": st.column_config.NumberColumn("Wait (h)", format="%.1f"),
        "process_h": st.column_config.NumberColumn("Work (h)", format="%.1f")})
    st.caption("Case attributes (one row per case), used for filtering and root-cause analysis:")
    st.dataframe(cases[["case_id", "customer", "part_name", "part_family", "material", "thickness_mm", "is_rush",
                        "outcome", "rework_count", "lead_days"]],
                 width="stretch", hide_index=True, height=240,
                 column_config={"lead_days": st.column_config.NumberColumn("Lead (days)", format="%.1f")})
    st.download_button("Download event log (CSV)", ev[["case_id", "activity", "start_time", "end_time",
                                                     "resource", "is_rework"]].to_csv(index=False),
                       "apexmill_event_log.csv", "text/csv")

with tab_dotted:
    st.caption("Each row is a case, each dot an event, coloured by activity. Gaps show waiting; "
               "steeper bands mean more orders arriving. A classic first look at any log.")
    n = st.slider("Cases shown", 20, int(ev["case_id"].nunique()), min(120, int(ev["case_id"].nunique())), 10) \
        if ev["case_id"].nunique() > 20 else ev["case_id"].nunique()
    first = ev.groupby("case_id")["start_time"].min().sort_values()
    keep = first.index[:n]
    d = ev[ev["case_id"].isin(keep)].copy()
    d["order"] = d["case_id"].map({c: i for i, c in enumerate(keep)})
    chart = alt.Chart(d).mark_circle(size=28, opacity=0.85).encode(
        x=alt.X("start_time:T", title="Time"),
        y=alt.Y("order:O", title="Case (by start)", axis=None),
        color=alt.Color("activity:N", sort=m.REFERENCE_ROUTE, legend=alt.Legend(title="Activity", orient="right")),
        tooltip=["case_id", "activity", "resource", alt.Tooltip("start_time:T"), alt.Tooltip("wait_h:Q", format=".1f")],
    ).properties(height=480)
    st.altair_chart(chart, width="stretch")

with tab_dist:
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Lead time per case**")
        st.altair_chart(alt.Chart(cases.dropna(subset=["lead_days"])).mark_bar().encode(
            x=alt.X("lead_days:Q", bin=alt.Bin(maxbins=30), title="Lead time (days)"),
            y=alt.Y("count():Q", title="Cases"),
            color=alt.Color("outcome:N", scale=alt.Scale(domain=["On time", "Late"], range=["#2e7d32", "#c62828"]))
        ).properties(height=260), width="stretch")
    with c2:
        st.markdown("**Cases started per week**")
        wk = cases.dropna(subset=["first"]).assign(week=lambda x: x["first"].dt.to_period("W").dt.start_time)
        st.altair_chart(alt.Chart(wk).mark_bar().encode(
            x=alt.X("week:T", title="Week"), y=alt.Y("count():Q", title="Cases"),
            color=alt.Color("is_rush:N", title="Rush")).properties(height=260), width="stretch")
    c3, c4 = st.columns(2)
    with c3:
        st.markdown("**Events per activity**")
        st.altair_chart(alt.Chart(ev).mark_bar().encode(
            y=alt.Y("activity:N", sort=m.REFERENCE_ROUTE, title=None), x=alt.X("count():Q", title="Events"),
            color=alt.Color("is_rework:N", title="Rework",
                            scale=alt.Scale(domain=[False, True], range=["#0e7490", "#e65100"]))
        ).properties(height=300), width="stretch")
    with c4:
        st.markdown("**Flow efficiency per case**")
        st.caption("Work time ÷ (work + wait). Typical manufacturing is 5–25%: most of the lead time is waiting.")
        st.altair_chart(alt.Chart(cases.dropna(subset=["flow_efficiency"])).mark_bar().encode(
            x=alt.X("flow_efficiency:Q", bin=alt.Bin(maxbins=25), title="Flow efficiency",
                    axis=alt.Axis(format="%")),
            y=alt.Y("count():Q", title="Cases")).properties(height=300), width="stretch")

with tab_quality:
    st.caption("Process mining is only as good as its data. These checks catch the usual problems in real logs.")
    checks = [
        ("Every event has a case, activity and timestamps",
         int(ev[["case_id", "activity", "start_time", "end_time"]].isna().any(axis=1).sum()) == 0),
        ("No event ends before it starts", int((ev["end_time"] < ev["start_time"]).sum()) == 0),
        ("Activity names are consistent (match the factory's 12 stages)",
         set(ev["activity"]) <= set(m.REFERENCE_ROUTE)),
        ("Every case starts with Order Entry",
         bool((ev.sort_values("start_time").groupby("case_id")["activity"].first() == "Order Entry").all())),
        ("Resource recorded for every event", int(ev["resource"].isna().sum()) == 0),
    ]
    complete = ev.sort_values("start_time").groupby("case_id")["activity"].last().eq("Packing and Shipping")
    for label, ok in checks:
        st.write(("✅ " if ok else "⚠️ ") + label)
    st.write(f"{'✅' if complete.all() else 'ℹ️'} Complete cases (ended with Packing and Shipping): "
             f"{complete.mean():.0%}" + ("" if complete.all() else " (running cases are normal in a live log)"))
