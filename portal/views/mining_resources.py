"""Process Mining · Resources & Root Cause: who does the work, how it is handed over, and what makes orders late."""
import altair as alt
import pandas as pd
import streamlit as st

from portal import auth, ui
from process_mining import lab
from process_mining import mining as m

auth.require_role("factory_manager")
source, f, ev, cases = lab.filter_panel()

ui.header("Resources & Root Cause", "Organisational mining (machines, suppliers, people) and root-cause "
          "analysis: which order attributes and deviations go with late deliveries.", "Process mining · 5 of 5")
lab.empty_guard(ev)
pm = ui.MiningPage("cause")

ui.explain("Organisational mining and root-cause analysis", """
- **Resource perspective**: the log's resource column (here machine ids such as `CNC Bending#1`, plus
  `Supplier` and `Vendor` for outside work; in the live log, project managers) shows workload and utilisation.
- **Handover-of-work network** (a *social network* metric): an arrow A → B each time A finishes a step of an
  order and B does the next one. Thick arrows show where work queues up and depends on someone else.
- **Root-cause analysis** links process behaviour to the **outcome** (late or on time). For each attribute
  value we compare its late rate with the overall rate. **Lift** = group late rate ÷ overall late rate, so a
  lift of 1.3 means 30% more likely to be late. Commercial tools (Celonis, Signavio) use the same idea, often
  adding decision trees on top.
""")

tab_res, tab_net, tab_heat, tab_rc = st.tabs(
    ["🛠️ Resources", "🔗 Handover network", "🌡️ Workload over time", "🎯 Root cause of lateness"])

rs = m.resource_stats(ev)

# --------------------------------------------------------------------------- resources
with tab_res:
    internal = rs[~rs["external"]]
    if len(internal) and internal["utilisation"].notna().any():
        top = internal["utilisation"].idxmax()
        ui.kpis([("Resources", len(rs), None),
                 ("Busiest machine", top, f"{internal.at[top, 'utilisation']:.0%} busy over the log span"),
                 ("Its utilisation", f"{internal.at[top, 'utilisation']:.0%}", "Above ~85% queues grow very fast."),
                 ("Avg wait before it", f"{internal.at[top, 'avg_wait_before_h']:.1f} h", None)])
    st.altair_chart(alt.Chart(rs.reset_index().dropna(subset=["utilisation"])).mark_bar().encode(
        y=alt.Y("resource:N", sort="-x", title=None),
        x=alt.X("utilisation:Q", axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1]), title="Utilisation"),
        color=alt.Color("utilisation:Q", scale=alt.Scale(scheme="orangered", domain=[0, 1]), legend=None),
        tooltip=["resource", "activity", alt.Tooltip("utilisation:Q", format=".0%"), "events"]).properties(height=360),
        width="stretch")
    st.caption("Queueing theory: waiting time rises sharply as utilisation approaches 100%, so one machine at "
               "85%+ can delay the whole factory. Supplier and Vendor are outside companies, so they have no "
               "utilisation.")
    st.dataframe(rs, width="stretch", column_config={
        "busy_h": st.column_config.NumberColumn("Busy (h)", format="%.0f"),
        "avg_wait_before_h": st.column_config.NumberColumn("Avg wait before (h)", format="%.1f"),
        "utilisation": st.column_config.ProgressColumn("Utilisation", min_value=0, max_value=1, format="percent")})

# --------------------------------------------------------------------------- handover network
with tab_net:
    c1, c2 = st.columns(2)
    min_count = c1.slider("Hide handovers seen fewer than", 1, 50, 5, key="sna_min")
    hide_ext = c2.toggle("Hide Supplier and Vendor", value=False, key="sna_ext")
    h = m.handover_network(ev, min_count)
    if hide_ext:
        h = h[~h["from"].isin(m.EXTERNAL) & ~h["to"].isin(m.EXTERNAL)]
    if h.empty:
        st.info("No handovers at this threshold.")
    else:
        st.graphviz_chart(m.handover_to_dot(h, rs), width="stretch")
        st.caption("Boxes = our machines (colour = utilisation), ellipses = outside companies. Arrow label = how "
                   "many times work passed from one resource to the next within an order.")
        st.dataframe(h.head(20), width="stretch", hide_index=True)

# --------------------------------------------------------------------------- heatmap
with tab_heat:
    d = ev[~ev["resource"].isin(m.EXTERNAL)].assign(
        week=lambda x: x["start_time"].dt.to_period("W").dt.start_time)
    hm = d.groupby(["resource", "week"])["process_h"].sum().reset_index()
    st.altair_chart(alt.Chart(hm).mark_rect().encode(
        x=alt.X("week:T", title="Week"), y=alt.Y("resource:N", title=None),
        color=alt.Color("process_h:Q", title="Busy hours", scale=alt.Scale(scheme="orangered")),
        tooltip=["resource", alt.Tooltip("week:T"), alt.Tooltip("process_h:Q", format=".0f")]).properties(height=380),
        width="stretch")
    st.caption("Busy hours per machine per week. A row that is dark almost all the time is a constraint. "
               "In a 16-hour, 7-day week one machine can give at most 112 hours.")

# --------------------------------------------------------------------------- root cause
with tab_rc:
    min_cases = st.slider("Ignore groups smaller than", 3, 50, 10, key="rc_min",
                          help="Small groups give unreliable rates.")
    rc = m.root_causes(cases, min_cases)
    overall = 1 - cases["on_time"].mean()
    if rc.empty:
        st.info("Not enough cases for root-cause analysis with these filters.")
        pm.finding("Not enough cases for root-cause analysis with these filters", short="Too few cases")
    else:
        _top = rc.iloc[0]
        _who = (f"Orders flagged <b>“{_top['attribute']}”</b>" if _top["value"] == "yes" else
                f"Orders <b>not</b> flagged “{_top['attribute']}”" if _top["value"] == "no" else
                f"Orders with <b>{_top['attribute']} = {_top['value']}</b>")
        pm.finding(f"{_who} are late {_top['lift']:.1f}× as often as average",
                   f"{_top['late_rate']:.0%} of them are late, against {overall:.0%} overall "
                   f"({_top['cases']} orders). A correlation to confirm with the what-if simulations.",
                   short=f"{_top['attribute']}: {_top['lift']:.1f}× late", icon="🎯")
        ui.kpis([("Overall late rate", f"{overall:.0%}", None),
                 ("Strongest driver", f"{rc.iloc[0]['attribute']}: {rc.iloc[0]['value']}", None),
                 ("Its late rate", f"{rc.iloc[0]['late_rate']:.0%}", f"Lift {rc.iloc[0]['lift']:.2f}")])
        show = rc.head(15).assign(label=lambda x: x["attribute"] + " = " + x["value"])
        bars = alt.Chart(show).mark_bar().encode(
            y=alt.Y("label:N", sort=None, title=None, axis=alt.Axis(labelLimit=360)),
            x=alt.X("late_rate:Q", axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1]), title="Late rate"),
            color=alt.Color("lift:Q", scale=alt.Scale(scheme="redyellowgreen", reverse=True, domainMid=1),
                            legend=alt.Legend(title="Lift")),
            tooltip=["attribute", "value", "cases", alt.Tooltip("late_rate:Q", format=".0%"),
                     alt.Tooltip("lift:Q", format=".2f")])
        rule = alt.Chart(pd.DataFrame({"x": [overall]})).mark_rule(color="#333", strokeDash=[4, 4]).encode(x="x:Q")
        st.altair_chart((bars + rule).properties(height=420), width="stretch")
        st.caption("Dashed line = overall late rate. Bars to the right of it are groups that are late more often.")
        st.dataframe(rc, width="stretch", hide_index=True, column_config={
            "late_rate": st.column_config.ProgressColumn("Late rate", min_value=0, max_value=1, format="percent"),
            "lift": st.column_config.NumberColumn("Lift", format="%.2f"),
            "avg_lead_days": st.column_config.NumberColumn("Lead (d)", format="%.1f")})
        drivers = rc[rc["lift"] > 1.1].head(3)
        if len(drivers):
            st.success("**Likely root causes:** " + "; ".join(
                f"{r.attribute} = {r.value} ({r.late_rate:.0%} late, ×{r.lift:.2f})" for r in drivers.itertuples())
                + ". These are correlations; confirm them with the what-if simulations on Process and Optimisation.")
