"""Factory manager: process mining, optimisation and recommendations in one place (Person A's page,
built on Person B's process_mining.analysis and factory.promise). Every number comes from PM4Py / SimPy;
the recommendation text is assembled in Python from those numbers."""
from datetime import date

import pandas as pd
import streamlit as st

from contracts import OrderSpec
from portal import auth, store, ui
from rfq import clock

user = auth.require_role("factory_manager")
con = auth.get_con()

try:
    from factory import promise
    from factory.sim import load_config
    from process_mining import analysis as pm
except ImportError as exc:  # Person B's modules not merged yet
    ui.header("Process and Optimisation", "What-if improvements tested in simulation, and recommendations built from the process-mining results.", "Factory manager")
    st.info(f"Needs Person B's simulation and process-mining modules ({exc}).")
    st.stop()

ui.header("Process and Optimisation", "What-if improvements tested in simulation, and recommendations built from the process-mining results.", "Factory manager")
st.caption(f"Simulation date: {clock.today():%d %b %Y}. History = 300 simulated orders; "
           "what-ifs = 200-run Monte Carlo on the current factory workload.")

cfg = load_config()
IMPROVEMENTS = list(cfg.get("improvements", {}))
COMBINED = "+".join(i for i in ["add_press_brake", "weld_fixture_thin_sheet", "in_house_passivation"]
                    if i in IMPROVEMENTS)
LABELS = {"baseline": "Today's factory", "add_press_brake": "Add a 2nd press brake",
          "weld_fixture_thin_sheet": "Weld fixtures for thin sheet", "in_house_passivation": "Passivate in-house",
          "cap_rush_orders": "Cap rush orders", COMBINED: "All three fixes"}


@st.cache_data(show_spinner="Mining the event log...")
def mined():
    ev = pm.load_event_log()
    orders = pm.load_orders()
    stats = pm.stage_stats(ev)
    bottleneck = pm.find_bottleneck(stats)
    dfg, _, _ = pm.discover_dfg(ev)
    return ev, orders, stats, bottleneck, dfg, pm.late_vs_on_time(ev, orders)


@st.cache_data(show_spinner="Running what-if simulations...")
def scenario_table(spec_key: tuple, n_runs: int) -> tuple[pd.DataFrame, dict]:
    part, material, qty, due, rush, thickness, ops = spec_key
    spec = OrderSpec(part_name=part, material=material, quantity=qty, requested_due_date=date.fromisoformat(due),
                     is_rush=rush, thickness_mm=thickness, operations=list(ops))
    rows, curves = [], {}
    for sc in ["baseline"] + IMPROVEMENTS + ([COMBINED] if COMBINED else []):
        imps = [] if sc == "baseline" else sc.split("+")
        r = promise.run_promise_check(spec, n_runs=n_runs, improvements=imps)
        safe = promise.earliest_safe_date(r, 0.85)
        rows.append({"scenario": sc, "Scenario": LABELS.get(sc, sc),
                     "On time by promised date": promise.probability_by(r, spec.requested_due_date),
                     "P90 finish": r.p90_completion, "Earliest 85% date": safe,
                     "Existing orders pushed late": len(r.delayed_orders),
                     "Expected rework passes": r.expected_rework_passes})
        curves[LABELS.get(sc, sc)] = {d.isoformat(): p for d, p in r.on_time_probability.items()}
    return pd.DataFrame(rows), curves


ev, orders, stats, bottleneck, dfg, late = mined()
tab_proc, tab_opt, tab_rec = st.tabs(["Process", "Optimisation", "Recommendations"])

# ------------------------------------------------------------------ process
with tab_proc:
    lead = (pd.to_datetime(orders["completion_date"]) - pd.to_datetime(orders["release_date"])).dt.days
    on_time = orders["on_time"].astype(str).str.lower().isin(["true", "1"])
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Orders analysed", len(orders))
    c2.metric("Delivered on time", f"{on_time.mean():.0%}")
    c3.metric("Average lead time", f"{lead.mean():.1f} days")
    c4.metric("Bottleneck", bottleneck)

    st.subheader("How work really flows")
    dot = pm.dfg_to_dot(dfg, stats, bottleneck, min_count=3).replace("rankdir=LR", "rankdir=TB")
    st.graphviz_chart(dot, width="stretch")
    st.caption("PM4Py directly-follows graph. Red = longest average wait; dashed orange = rework loops.")

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Waiting vs working, per stage")
        ww = stats[["avg_wait_h", "avg_process_h"]].rename(columns={"avg_wait_h": "Waiting (h)",
                                                                      "avg_process_h": "Working (h)"})
        st.bar_chart(ww, horizontal=True, stack=True, sort=False)
    with c2:
        st.subheader("Machine utilisation")
        util = stats["utilisation"].dropna().astype(float) * 100
        st.bar_chart(util.rename("Utilisation (%)"), horizontal=True, sort=False)
    st.subheader("Where late orders lose time")
    st.bar_chart(late["extra_h_when_late"].rename("Extra hours when late").head(8), horizontal=True, sort=False)

# ------------------------------------------------------------------ optimisation
open_projects = [p for p in store.projects_for(con, user) if p["status"] != "Completed"]
with tab_opt:
    if not open_projects:
        st.info("No open projects to optimise.")
    else:
        risky_first = sorted(open_projects, key=lambda p: (p["status"] != "At risk", p["promised_date"]))
        pid = st.selectbox("Project", [p["project_id"] for p in risky_first],
                           format_func=lambda x: (lambda p: f"{x}: {p['quantity']} x {p['part_name']} "
                                                            f"({p['status']}, due {p['promised_date']})")(store.project(con, x)))
        n_runs = st.select_slider("Simulation runs per scenario", [50, 100, 200], value=200,
                                  help="More runs = steadier numbers; 200 takes about 20 seconds the first time.")
        p = store.project(con, pid)
        route = store.route_of(p)
        done = set(store.completed_stages(con, pid, route))
        remaining = tuple(s for s in route if s not in done)
        key = (p["part_name"], p["grade"], int(p["quantity"]), p["promised_date"], bool(p["is_rush"]),
               float(p["thickness_mm"] or 2.0), remaining)
        table, curves = scenario_table(key, n_runs)
        st.session_state["fm_scenarios"] = (pid, table)

        st.caption(f"Simulates the {len(remaining)} remaining stages of {pid} on top of the current workload.")
        c1, c2 = st.columns(2)
        with c1:
            st.subheader("On-time chance by promised date")
            st.bar_chart((table.set_index("Scenario")["On time by promised date"] * 100).rename("On time (%)"),
                         horizontal=True, sort=False)
        with c2:
            st.subheader("Existing orders pushed late")
            st.bar_chart(table.set_index("Scenario")["Existing orders pushed late"], horizontal=True, sort=False)
        st.subheader("Delivery probability over time")
        best = table.sort_values("On time by promised date", ascending=False).iloc[0]["Scenario"]
        show = {k: v for k, v in curves.items() if k in ("Today's factory", best)}
        st.line_chart(pd.DataFrame(show).sort_index())
        st.dataframe(table.drop(columns=["scenario"]), hide_index=True, width="stretch",
                     column_config={"On time by promised date": st.column_config.ProgressColumn(
                         min_value=0, max_value=1, format="percent")})

# ------------------------------------------------------------------ recommendations
with tab_rec:
    st.subheader("What to do next")
    recs = []
    b = stats.loc[bottleneck]
    recs.append({"Priority": 1, "Finding": f"Orders wait {b['avg_wait_h']:.0f} h on average at {bottleneck}"
                 + (f" ({b['utilisation']:.0%} busy)." if pd.notna(b["utilisation"]) else "."),
                 "Action": "Add capacity at the bottleneck (2nd press brake or a second bending shift)."})
    if "Quality Inspection" in stats.index and stats.loc["Quality Inspection", "rework_share"] > 0:
        recs.append({"Priority": 2, "Finding": f"{stats.loc['Quality Inspection', 'rework_share']:.0%} of inspection "
                     "visits are re-inspections after rework.",
                     "Action": "Use weld fixtures / skip-welding sequences for sheet of 1.5 mm or less."})
    vendor_action = {"Passivation": "Bring passivation in-house or agree a fixed vendor turnaround.",
                     "Material Procurement": "Keep safety stock of the common SS 304 / 316 sheet sizes."}
    for stage, row in stats[stats["external"]].iterrows():  # vendor time is recorded as processing time
        recs.append({"Priority": 3, "Finding": f"{stage} is done by a vendor and takes {row['avg_process_h']:.0f} "
                     "working hours on average.",
                     "Action": vendor_action.get(stage, "Agree a fixed vendor turnaround.")})
    scen = st.session_state.get("fm_scenarios")
    if scen:
        pid, table = scen
        base = table[table["scenario"] == "baseline"].iloc[0]
        for _, r in table[table["scenario"] != "baseline"].iterrows():
            gain = r["On time by promised date"] - base["On time by promised date"]
            fewer = base["Existing orders pushed late"] - r["Existing orders pushed late"]
            if gain > 0.01 or fewer > 0:
                recs.append({"Priority": 4, "Finding": f"For {pid}: {r['Scenario']} raises the on-time chance "
                             f"from {base['On time by promised date']:.0%} to {r['On time by promised date']:.0%}"
                             + (f" and protects {int(fewer)} other order(s)." if fewer > 0 else "."),
                             "Action": r["Scenario"]})
        if base["On time by promised date"] < 0.85:
            safe = base["Earliest 85% date"]
            recs.append({"Priority": 5, "Finding": f"{pid} has only a {base['On time by promised date']:.0%} chance "
                         "of meeting its promised date as things stand.",
                         "Action": f"Renegotiate to {safe:%d %b %Y} (85% confidence) or apply the best fix above."
                         if safe else "Renegotiate the date."})
    else:
        st.caption("Open the Optimisation tab once to add project-specific recommendations.")
    for proj in open_projects:
        if proj["status"] == "At risk":
            recs.append({"Priority": 5, "Finding": f"{proj['project_id']} ({proj['customer_name']}) is at risk: expected "
                         f"{proj['expected_date']} vs promised {proj['promised_date']}.",
                         "Action": "Prioritise its remaining stages or agree a new date with the customer."})
    st.dataframe(pd.DataFrame(recs).sort_values("Priority"), hide_index=True, width="stretch")
    st.caption("Findings come from PM4Py and SimPy numbers; no AI writes or changes them.")
