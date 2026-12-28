"""Streamlit UI for the simulation half of Promise Check (Person B).

Used by the shared page pages/3_Promise_Check.py. Every number shown comes from
factory/promise.py (SimPy Monte Carlo); nothing here calls Gemini.

Hand-off with Person A: the RFQ / Quote page stores the extracted order as
    st.session_state["order_spec"] = OrderSpec(...)
If it isn't there, `order_spec_input()` shows a small manual form so the page still works.
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import date, timedelta

import altair as alt
import pandas as pd
import streamlit as st

from contracts import OrderSpec, SimResult
from factory.promise import (UnknownMaterialError, _from_key, _live_key, earliest_safe_date,
                             explanation_facts, live_order, probability_by, run_promise_check, today)
from factory.sim import load_config

SESSION_KEY = "order_spec"
FACTS_KEY = "promise_facts"     # Person A's Gemini explainer reads this dict
SAFE_CONFIDENCE = 0.85
N_RUNS = 200


def portal_live_orders(con=None) -> list:
    """Open portal projects (Person A's portal.store, read only) as live orders for the simulation:
    each enters today at the first stage it has not completed. Empty if the portal isn't available."""
    try:
        from portal import store
        con = con or store.connect()
        projects = store.projects_for(con, {"role": "factory_manager"})
        live = []
        for p in projects:
            if p.get("status") == "Completed":
                continue
            route = store.route_of(p)
            done = set(store.completed_stages(con, p["project_id"], route))
            remaining = [s for s in route if s not in done]
            if remaining:
                live.append(live_order(
                    p["project_id"], p["customer_name"], p["part_name"], p["grade"], p["quantity"],
                    date.fromisoformat(p["promised_date"]), remaining, p.get("thickness_mm"), p.get("is_rush")))
        return live
    except Exception:  # noqa: BLE001  portal missing, empty DB or unknown grade: simulate the background only
        return []


@st.cache_data(show_spinner=False)
def _cached_check(spec_dict: dict, improvements: tuple[str, ...], live_key: tuple) -> tuple[SimResult, dict]:
    details: dict = {}
    result = run_promise_check(OrderSpec(**spec_dict), n_runs=N_RUNS, improvements=list(improvements) or None,
                               details=details, live_orders=_from_key(live_key))
    return result, details


def _run(spec: OrderSpec, improvements: list[str] | None) -> tuple[SimResult, dict]:
    return _cached_check(asdict(spec), tuple(improvements or ()), _live_key(portal_live_orders()))


def check(spec: OrderSpec, improvements: list[str] | None = None) -> SimResult:
    return _run(spec, improvements)[0]


def facts_for(spec: OrderSpec, improvements: list[str] | None = None) -> dict:
    result, details = _run(spec, improvements)
    return explanation_facts(spec, result, details, SAFE_CONFIDENCE)


IMPROVEMENT_NAMES = {"add_press_brake": "Add a 2nd press brake",
                     "weld_fixture_thin_sheet": "Weld fixture for thin sheets",
                     "in_house_passivation": "Passivation in-house",
                     "cap_rush_orders": "Cap rush orders"}
SCENARIO_COLORS = {"Current factory": "#9e9e9e", "With improvements": "#2ca02c"}


def improvement_labels() -> dict[str, str]:
    """factory.yaml improvement key -> short name (falls back to the key for new ones)."""
    return {k: IMPROVEMENT_NAMES.get(k, k) for k in load_config()["improvements"]}


# --------------------------------------------------------------------------- input

def order_spec_input() -> OrderSpec:
    """The order to check: from Person A's RFQ page if available, otherwise a manual form."""
    if isinstance(st.session_state.get(SESSION_KEY), OrderSpec):
        spec = st.session_state[SESSION_KEY]
        st.success(f"Checking **{spec.quantity} × {spec.part_name}** ({spec.material}) "
                   f"for {spec.customer}, requested by {spec.requested_due_date:%d %b %Y}.")
        return spec

    st.caption("No order from the RFQ / Quote page yet. Enter one here.")
    cfg = load_config()
    c1, c2, c3 = st.columns(3)
    part = c1.text_input("Part", "Electrical enclosure")
    material = c2.selectbox("Material", list(cfg["materials"]), index=1)
    qty = c3.number_input("Quantity", 1, 500, 80)
    c4, c5, c6 = st.columns(3)
    thickness = c4.number_input("Sheet thickness (mm)", 0.5, 10.0, 1.2, step=0.1)
    due = c5.date_input("Requested delivery", today() + timedelta(days=7), min_value=today())
    rush = c6.checkbox("Rush order")
    return OrderSpec(part_name=part, material=material, quantity=int(qty), requested_due_date=due,
                     thickness_mm=float(thickness), is_rush=rush)


# --------------------------------------------------------------------------- results

def _curve_df(result: SimResult, label: str) -> pd.DataFrame:
    return pd.DataFrame({"date": pd.to_datetime(list(result.on_time_probability)),
                         "probability": list(result.on_time_probability.values()),
                         "scenario": label})


def probability_chart(curves: pd.DataFrame, requested: date) -> alt.Chart:
    line = alt.Chart(curves).mark_line(point=True).encode(
        x=alt.X("date:T", title="Delivery date", axis=alt.Axis(format="%d %b", tickCount="day")),
        y=alt.Y("probability:Q", title="Chance delivered by this date", axis=alt.Axis(format="%"),
                scale=alt.Scale(domain=[0, 1])),
        color=alt.Color("scenario:N", title=None, legend=alt.Legend(orient="bottom"),
                        scale=alt.Scale(domain=[s for s in SCENARIO_COLORS if s in set(curves["scenario"])],
                                        range=[c for s, c in SCENARIO_COLORS.items()
                                               if s in set(curves["scenario"])])),
        tooltip=[alt.Tooltip("date:T"), alt.Tooltip("probability:Q", format=".0%"), "scenario:N"],
    )
    req = alt.Chart(pd.DataFrame({"date": [pd.Timestamp(requested)]})).mark_rule(
        strokeDash=[4, 4], color="gray").encode(x="date:T")
    safe = alt.Chart(pd.DataFrame({"p": [SAFE_CONFIDENCE]})).mark_rule(
        strokeDash=[2, 2], color="green").encode(y="p:Q")
    return (line + req + safe).properties(height=320)


def render_promise_check(spec: OrderSpec) -> SimResult:
    """Verdict, probability curve and the existing orders the new one would push late."""
    try:
        with st.spinner(f"Running {N_RUNS} factory simulations…"):
            result = check(spec)
    except UnknownMaterialError as e:
        st.error(f"{e} Correct the material on the RFQ / Quote page.")
        st.stop()
    st.session_state[FACTS_KEY] = facts_for(spec)
    live = portal_live_orders()

    p = probability_by(result, spec.requested_due_date)
    safe = earliest_safe_date(result, SAFE_CONFIDENCE)
    if p >= SAFE_CONFIDENCE:
        st.success(f"**Safe to promise.** {p:.0%} chance of delivery by {spec.requested_due_date:%d %b}.")
    elif p >= 0.5:
        st.warning(f"**Risky.** Only {p:.0%} chance of delivery by {spec.requested_due_date:%d %b}.")
    else:
        st.error(f"**Don't promise this date.** Only {p:.0%} chance of delivery by {spec.requested_due_date:%d %b}.")

    c1, c2, c3, c4 = st.columns(4)
    c1.metric(f"P(on time by {spec.requested_due_date:%d %b})", f"{p:.0%}")
    c2.metric(f"Safe date ({SAFE_CONFIDENCE:.0%} sure)", f"{safe:%d %b}" if safe else "beyond range")
    c3.metric("Typical finish (P50)", f"{result.p50_completion:%d %b}")
    c4.metric("Expected rework passes", result.expected_rework_passes)
    st.caption(f"Today in the simulated factory: {today():%d %b %Y}. "
               f"The order waits longest at **{result.bottleneck_stage}**. "
               f"Workload simulated: {len(live)} open portal projects "
               f"({', '.join(o.order_id for o in live) or 'none'}) plus the background order book.")

    st.altair_chart(probability_chart(_curve_df(result, "Current factory"), spec.requested_due_date),
                    width="stretch")

    st.subheader("Existing orders this would delay")
    if result.delayed_orders:
        st.dataframe(pd.DataFrame([asdict(d) for d in result.delayed_orders]).rename(columns={
            "order_id": "Order", "customer": "Customer", "due_date": "Due",
            "expected_completion": "Expected finish", "delay_days": "Pushed back (days)"}),
            hide_index=True, width="stretch")
    else:
        st.write("None. Accepting this order doesn't put any existing order at risk.")

    risk = _run(spec, None)[1].get("live_order_risk", [])
    if risk:
        st.subheader("Open portal projects")
        st.caption("Chance each project misses its promised date, without and with this new order.")
        df = pd.DataFrame(risk)
        df[["p_late_without_new", "p_late_with_new"]] *= 100
        st.dataframe(df, hide_index=True, width="stretch", column_config={
            "order_id": "Project", "customer": "Customer", "promised": "Promised",
            "p_late_without_new": st.column_config.NumberColumn("Late risk now", format="%.0f%%"),
            "p_late_with_new": st.column_config.NumberColumn("Late risk if accepted", format="%.0f%%"),
            "expected_finish_with_new": "Expected finish if accepted"})
    return result


def render_what_if(spec: OrderSpec, baseline: SimResult) -> None:
    """Compare factory improvements from factory.yaml against the current factory."""
    labels = improvement_labels()
    chosen = st.multiselect("Fix these problems", list(labels), format_func=labels.get,
                            default=["add_press_brake"])
    if not chosen:
        return
    with st.spinner("Simulating the improved factory…"):
        better = check(spec, chosen)

    p0 = probability_by(baseline, spec.requested_due_date)
    p1 = probability_by(better, spec.requested_due_date)
    s0, s1 = earliest_safe_date(baseline, SAFE_CONFIDENCE), earliest_safe_date(better, SAFE_CONFIDENCE)
    c1, c2, c3 = st.columns(3)
    c1.metric(f"P(on time by {spec.requested_due_date:%d %b})", f"{p1:.0%}", f"{(p1 - p0) * 100:+.0f} pts")
    c2.metric("Safe date", f"{s1:%d %b}" if s1 else "beyond range",
              f"{(s1 - s0).days:+d} days" if s0 and s1 else None, delta_color="inverse")
    c3.metric("Orders delayed", len(better.delayed_orders),
              len(better.delayed_orders) - len(baseline.delayed_orders), delta_color="inverse")

    curves = pd.concat([_curve_df(baseline, "Current factory"), _curve_df(better, "With improvements")])
    st.altair_chart(probability_chart(curves, spec.requested_due_date), width="stretch")

    if st.checkbox("Compare each improvement on its own"):
        rows = []
        with st.spinner("Simulating each improvement…"):
            for k in labels:
                r = check(spec, [k])
                rows.append({"Improvement": labels[k],
                             "P(on time)": probability_by(r, spec.requested_due_date) * 100,
                             "Safe date": earliest_safe_date(r, SAFE_CONFIDENCE),
                             "Orders delayed": len(r.delayed_orders)})
        st.dataframe(pd.DataFrame(rows).sort_values("P(on time)", ascending=False), hide_index=True,
                     width="stretch",
                     column_config={"P(on time)": st.column_config.ProgressColumn(
                         f"P(on time by {spec.requested_due_date:%d %b})", format="%.0f%%",
                         min_value=0, max_value=100)})
