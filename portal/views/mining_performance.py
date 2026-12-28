"""Process Mining · Variants & Performance: which routes orders take, and where the time goes."""
import altair as alt
import pandas as pd
import streamlit as st

from portal import auth, ui
from process_mining import lab
from process_mining import mining as m

auth.require_role("factory_manager")
source, f, ev, cases = lab.filter_panel()

ui.header("Variants & Performance", "Enhancement: put frequencies and times on top of the process to see "
          "which routes are common, which are slow, and where orders wait.", "Process mining · 4 of 5")
lab.empty_guard(ev)
pm = ui.MiningPage("perform")

ui.explain("Variants, lead time and flow efficiency", """
- A **variant** is one distinct sequence of activities. Real processes follow a *long tail*: a few variants
  cover most cases, and many rare ones hold the exceptions, rework and mistakes. A **Pareto chart** of
  variants is usually the first thing an analyst looks at.
- **Lead time** (throughput time) = waiting + working. Each step's **waiting time** is measured from the end
  of the previous step to the start of this one. The **performance DFG** puts the average wait on each arrow.
- **Flow efficiency** = in-house working time ÷ lead time (supplier and vendor turnaround counts as waiting,
  because it adds no value in our shop). In job shops it is often under 25%: orders spend most of their life
  waiting. That is why the bottleneck queue, not machine speed, sets the delivery date.
""")

vt = m.variants_table(cases)
acts = m.activity_stats(ev)
top5 = vt["share"].head(5).sum() if len(vt) else 0
_waits = acts["avg_wait_h"].dropna()
_fe = cases["flow_efficiency"].mean()
if len(_waits):
    _slow = _waits.idxmax()
    pm.finding(f"Orders are worked on only {_fe:.0%} of the time; the rest is waiting",
               f"The longest queue is before <b>{_slow}</b> (avg {_waits.max():.0f} h wait). "
               f"The top 5 of {len(vt)} routes cover {top5:.0%} of orders.",
               short=f"Flow eff. {_fe:.0%} · wait at {_slow}", icon="⏳")
ui.kpis([
    ("Variants", len(vt), None),
    ("Top variant", f"{vt['share'].iloc[0]:.0%}" if len(vt) else "–", "Share of cases on the most common route."),
    ("Top 5 variants cover", f"{top5:.0%}", None),
    ("Flow efficiency", f"{cases['flow_efficiency'].mean():.0%}",
     "Average in-house work ÷ (work + wait) per case. Supplier and vendor turnaround counts as waiting."),
    ("Wait / case", f"{cases['wait_h'].mean():.0f} h",
     "Working hours per case spent waiting in queues or at the supplier and vendor."),
])

tab_var, tab_map, tab_stage, tab_between = st.tabs(
    ["🧬 Variants", "🗺️ Performance map", "🏭 Waiting vs working", "⏳ Time between two steps"])

# --------------------------------------------------------------------------- variants
with tab_var:
    vtab = vt.reset_index()
    vtab["vs_sop"] = vtab["variant"].map(lambda v: m.variant_diff(v, m.REFERENCE_ROUTE))
    c1, c2 = st.columns([3, 2])
    with c1:
        st.markdown("**Pareto: cases per variant**")
        base = alt.Chart(vtab.head(30)).encode(x=alt.X("id:N", sort=None, title="Variant"))
        bars = base.mark_bar(color="#0e7490").encode(y=alt.Y("cases:Q", title="Cases"),
                                                    tooltip=["id", "cases", "vs_sop"])
        line = base.mark_line(color="#e65100", point=True).encode(
            y=alt.Y("cumulative:Q", title="Cumulative share", axis=alt.Axis(format="%"),
                    scale=alt.Scale(domain=[0, 1])))
        st.altair_chart(alt.layer(bars, line).resolve_scale(y="independent").properties(height=300),
                        width="stretch")
    with c2:
        st.markdown("**On-time rate by variant (top 10)**")
        st.altair_chart(alt.Chart(vtab.head(10)).mark_bar().encode(
            y=alt.Y("id:N", sort=None, title=None), x=alt.X("on_time:Q", axis=alt.Axis(format="%"),
                                                            scale=alt.Scale(domain=[0, 1]), title="On time"),
            color=alt.Color("on_time:Q", scale=alt.Scale(scheme="redyellowgreen", domain=[0, 1]), legend=None),
            tooltip=["id", "cases", alt.Tooltip("on_time:Q", format=".0%"), "vs_sop"]).properties(height=300),
            width="stretch")
    st.dataframe(vtab[["id", "cases", "share", "cumulative", "steps", "on_time", "avg_lead_days", "rework",
                       "flow_efficiency", "vs_sop", "variant"]],
                 width="stretch", hide_index=True, height=320, column_config={
                     "id": "Variant", "share": st.column_config.NumberColumn("Share", format="percent"),
                     "cumulative": st.column_config.NumberColumn("Cumulative", format="percent"),
                     "on_time": st.column_config.ProgressColumn("On time", min_value=0, max_value=1,
                                                                format="percent"),
                     "avg_lead_days": st.column_config.NumberColumn("Lead (d)", format="%.1f"),
                     "rework": st.column_config.NumberColumn("Rework", format="percent"),
                     "flow_efficiency": st.column_config.NumberColumn("Flow eff.", format="percent"),
                     "vs_sop": "Compared with the full route", "variant": "Sequence"})
    pick = st.selectbox("Look at one variant", vtab["id"], key="var_pick",
                        format_func=lambda i: f"{i} · {vtab.set_index('id').at[i, 'cases']} cases · "
                                              f"{vtab.set_index('id').at[i, 'vs_sop']}")
    row = vtab.set_index("id").loc[pick]
    st.markdown(" → ".join(f"`{s}`" for s in row["variant"].split(" → ")))
    members = cases[cases["variant"] == row["variant"]]
    st.caption(f"Part families: {', '.join(members['part_family'].value_counts().index[:3])} · "
               f"rush share {members['is_rush'].mean():.0%} · avg lead {members['lead_days'].mean():.1f} d")

# --------------------------------------------------------------------------- performance map
with tab_map:
    edges = m.performance_edges(ev)
    c1, c2 = st.columns([1, 1])
    metric = c1.segmented_control("Decorate with", ["Performance", "Frequency"], default="Performance",
                                  key="perf_metric")
    keep = c2.slider("Paths shown (most frequent)", 0.1, 1.0, 1.0, 0.05, key="perf_paths",
                     help="Hide rare arrows to declutter the map.")
    if keep < 1.0 and len(edges):
        edges = edges.head(max(1, int(round(len(edges) * keep))))
    starts = ev.sort_values("start_time").groupby("case_id")["activity"].first().value_counts().to_dict()
    ends = ev.sort_values("start_time").groupby("case_id")["activity"].last().value_counts().to_dict()
    st.graphviz_chart(m.dfg_to_dot(edges, acts, "performance" if metric == "Performance" else "frequency",
                                   starts, ends), width="stretch")
    st.caption("Node colour = average wait before the step (performance) or visits (frequency). Red arrows = "
               "long average waits. Dashed orange = rework going backwards.")
    st.dataframe(m.performance_edges(ev), width="stretch", hide_index=True, height=260,
                 column_config={k: st.column_config.NumberColumn(k.replace("_", " "), format="%.1f")
                                for k in ["mean_wait_h", "median_wait_h", "p90_wait_h"]})

# --------------------------------------------------------------------------- waiting vs working
with tab_stage:
    d = acts.reset_index().melt("activity", ["avg_wait_h", "avg_work_h"], "kind", "hours")
    d["kind"] = d["kind"].map({"avg_wait_h": "Waiting", "avg_work_h": "Working"})
    st.altair_chart(alt.Chart(d).mark_bar().encode(
        y=alt.Y("activity:N", sort=m.REFERENCE_ROUTE, title=None, axis=alt.Axis(labelLimit=240)),
        x=alt.X("hours:Q", title="Average hours per visit"),
        color=alt.Color("kind:N", scale=alt.Scale(domain=["Waiting", "Working"], range=["#c62828", "#0e7490"]),
                        legend=alt.Legend(orient="bottom", title=None)),
        tooltip=["activity", "kind", alt.Tooltip("hours:Q", format=".1f")]).properties(height=360),
        width="stretch")
    internal = acts.drop(index=[a for a in ["Material Procurement", "Passivation"] if a in acts.index])
    b = internal["avg_wait_h"].idxmax()
    st.warning(f"**Bottleneck: {b}.** Orders wait on average {internal.at[b, 'avg_wait_h']:.1f} h before it "
               f"(P90 {internal.at[b, 'p90_wait_h']:.0f} h), compared with {internal.at[b, 'avg_work_h']:.1f} h of "
               "actual work. Supplier and vendor steps are excluded: their time is turnaround, not a queue.")
    st.dataframe(acts, width="stretch", column_config={
        "avg_wait_h": st.column_config.NumberColumn("Avg wait (h)", format="%.1f"),
        "p90_wait_h": st.column_config.NumberColumn("P90 wait (h)", format="%.1f"),
        "avg_work_h": st.column_config.NumberColumn("Avg work (h)", format="%.1f"),
        "rework_share": st.column_config.ProgressColumn("Rework visits", min_value=0, max_value=1,
                                                        format="percent")})

# --------------------------------------------------------------------------- between two steps
with tab_between:
    present = [a for a in m.REFERENCE_ROUTE if a in set(ev["activity"])]
    c1, c2 = st.columns(2)
    a = c1.selectbox("From (end of)", present, index=0, key="btw_a")
    b = c2.selectbox("To (end of)", present, index=len(present) - 1, key="btw_b")
    first_a = ev[ev["activity"] == a].groupby("case_id")["end_time"].min()
    last_b = ev[ev["activity"] == b].groupby("case_id")["end_time"].max()
    d = pd.concat([first_a.rename("a"), last_b.rename("b")], axis=1).dropna()
    d = d[d["b"] >= d["a"]]
    if d.empty:
        st.info("No case has both steps in this order.")
    else:
        d["days"] = (d["b"] - d["a"]).dt.total_seconds() / 86400
        d = d.join(cases.set_index("case_id")[["outcome", "is_rush"]])
        ui.kpis([("Cases", len(d)), ("Median", f"{d['days'].median():.1f} d"),
                 ("P90", f"{d['days'].quantile(0.9):.1f} d"), ("Max", f"{d['days'].max():.1f} d")])
        st.altair_chart(alt.Chart(d.reset_index()).mark_bar().encode(
            x=alt.X("days:Q", bin=alt.Bin(maxbins=30), title=f"Days from {a} to {b}"),
            y=alt.Y("count():Q", title="Cases"),
            color=alt.Color("outcome:N", scale=alt.Scale(domain=["On time", "Late"], range=["#2e7d32", "#c62828"]))
        ).properties(height=280), width="stretch")
