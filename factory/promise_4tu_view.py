"""Streamlit UI for Promise Check on the real 4TU factory (Person B). Numbers from factory/promise_4tu.py."""
from __future__ import annotations

from dataclasses import asdict
from datetime import timedelta

import pandas as pd
import streamlit as st

from contracts import OrderSpec, SimResult
from factory import promise_4tu as p4
from factory import updates_4tu
from factory.promise import earliest_safe_date, probability_by
from factory.promise_view import FACTS_KEY, SAFE_CONFIDENCE, _curve_df, probability_chart


@st.cache_data(show_spinner=False, max_entries=64)
def _check(spec_tuple: tuple, improvements: tuple[str, ...], _v: tuple = ()) -> tuple[SimResult, dict]:
    spec = OrderSpec(*spec_tuple)
    details: dict = {}
    r = p4.run_promise_check(spec, improvements=list(improvements), details=details)
    return r, p4.explanation_facts(spec, r, details)


def _key(spec: OrderSpec) -> tuple:
    return (spec.part_name, spec.material, spec.quantity, spec.requested_due_date, spec.customer, (), None, None,
            spec.is_rush)


def check(spec: OrderSpec, improvements: list[str] | None = None) -> SimResult:
    return _check(_key(spec), tuple(sorted(improvements or ())), updates_4tu.version())[0]


def _facts(spec: OrderSpec, improvements: list[str] | None = None) -> dict:
    return _check(_key(spec), tuple(sorted(improvements or ())), updates_4tu.version())[1]


def order_spec_input() -> OrderSpec:
    c = p4.cases()
    parts = p4.part_types()
    c1, c2, c3 = st.columns(3)
    part = c1.selectbox("Part", parts, index=0, help="Parts this factory has made before.")
    med = int(c.loc[c["part"] == part, "qty"].median())
    qty = c2.number_input("Quantity", 1, 5000, med, help=f"Typical {part} order: {med} pieces.")
    typical = p4.due_date_rule(part, pd.Timestamp(p4.today())).date()
    due = c3.date_input("Customer wants it by", typical, min_value=p4.today() + timedelta(days=1),
                        help="Starts at the usual delivery time for this part.", format="DD/MM/YYYY")
    rush = st.checkbox("Rush order (goes first at every machine)")
    return OrderSpec(part_name=part, material="", quantity=int(qty), requested_due_date=due, is_rush=rush,
                     customer="New customer")


def run(spec: OrderSpec) -> SimResult:
    """Check the order on the factory model and keep the facts for the explanation."""
    with st.spinner("Checking the factory..."):
        result = check(spec)
    st.session_state[FACTS_KEY] = _facts(spec)
    return result


def render_delays(result: SimResult) -> None:
    if result.delayed_orders:
        st.dataframe(pd.DataFrame([asdict(d) for d in result.delayed_orders]).rename(columns={
            "order_id": "Work order", "customer": "Part", "due_date": "Due date",
            "expected_completion": "Expected finish", "delay_days": "Pushed back (days)"}),
            hide_index=True, width="stretch")
    else:
        st.success("None. Every current order keeps its date.")


def render_chart(spec: OrderSpec, result: SimResult, better: SimResult | None = None) -> None:
    df = _curve_df(result, "Current factory")
    if better is not None:
        df = pd.concat([df, _curve_df(better, "With improvements")])
    st.altair_chart(probability_chart(df, spec.requested_due_date), width="stretch")


def render_promise_check(spec: OrderSpec) -> SimResult:   # kept for older callers
    result = run(spec)
    render_delays(result)
    return result


def _fix_labels() -> dict[str, str]:
    b = p4.model()["bottlenecks"] + ["", ""]
    return {"add_bottleneck_machine": f"+1 {b[0]} machine (the bottleneck)",
            "add_second_bottleneck_machine": f"+1 {b[1]} machine",
            "faster_rework": "Faster rework (sent-back work handled at once)"}


def render_what_if(spec: OrderSpec, baseline: SimResult) -> SimResult | None:
    labels = _fix_labels()
    chosen = st.multiselect("Choose one or more changes to test", list(labels), format_func=labels.get,
                            placeholder="Choose a change")
    if not chosen:
        return None
    with st.spinner("Checking the factory with the fix..."):
        better = check(spec, chosen)
    p0, p1 = probability_by(baseline, spec.requested_due_date), probability_by(better, spec.requested_due_date)
    s0, s1 = earliest_safe_date(baseline, SAFE_CONFIDENCE), earliest_safe_date(better, SAFE_CONFIDENCE)
    c1, c2, c3 = st.columns(3)
    c1.metric(f"Chance by {spec.requested_due_date:%d %b}", f"{p0:.0%} → {p1:.0%}")
    c2.metric("Safe date to promise", f"{s0:%d %b} → {s1:%d %b}" if s0 and s1 else "beyond range",
              f"{(s1 - s0).days:+d} days" if s0 and s1 else None, delta_color="inverse")
    c3.metric("Current orders delayed", f"{len(baseline.delayed_orders)} → {len(better.delayed_orders)}")
    return better


# ------------------------------------------------------------------ open work orders (overview + project managers)
PROJECT_MANAGERS = ("pm.arun", "pm.kavya")   # demo PM logins (portal.store.DEMO_USERS)
NOBODY = "Not assigned"


def project_managers() -> tuple[str, ...]:
    """Who orders are shared between: the demo pair, or the project managers this factory has added."""
    from costing import mode
    if mode.DEMO:
        return PROJECT_MANAGERS
    from portal import store
    return tuple(u["username"] for u in store.users(store.connect(), "project_manager")) or (NOBODY,)


PM_OVERRIDES_KEY = "pm_part_overrides"   # rfq.settings: JSON {part type: PM username} set on Work Orders and Accounts


def pm_overrides() -> dict[str, str]:
    import json
    from rfq import settings
    try:
        return json.loads(settings.get(PM_OVERRIDES_KEY) or "{}")
    except Exception:   # no DB yet or bad value: use the default assignment
        return {}


def set_pm_for_part(part: str, pm: str, by: str | None = None) -> None:
    import json
    from rfq import settings
    o = pm_overrides()
    o[part] = pm
    settings.put(PM_OVERRIDES_KEY, json.dumps(o), by)


def forget_pm(pm: str, by: str | None = None) -> None:
    """A project manager's login was removed: their part types go back to the usual sharing."""
    import json
    from rfq import settings
    settings.put(PM_OVERRIDES_KEY, json.dumps({k: v for k, v in pm_overrides().items() if v != pm}), by)


def pm_of_part() -> dict[str, str]:
    """Work orders are assigned to project managers by part type (the log has no PM). Default: part types ranked
    by number of open orders, dealt out in turn; the factory manager can reassign a part type (pm_overrides)."""
    counts = pd.Series([j.part for j in p4.backlog()]).value_counts()
    parts = list(counts.index) + [p for p in p4.part_types() if p not in counts.index]
    pms = project_managers()
    default = {part: pms[i % len(pms)] for i, part in enumerate(parts)}
    return {**default, **{k: v for k, v in pm_overrides().items() if k in default}}


@st.cache_data(show_spinner="Working out finish dates for the open orders...", max_entries=8)
def _open_orders_sim(version: tuple = ()) -> pd.DataFrame:
    """Open 4TU work orders today (1 Apr 2012, updates applied) with their chance of finishing late (200 runs)."""
    # Paired runs (one random stream per order, factory/fixes_4tu.py): an update to one order changes only
    # what it really affects, not every other order's draws; the same numbers as Find a fix.
    from factory import fixes_4tu
    sims = fixes_4tu._runs(None, (), p4.N_RUNS)
    c = p4.cases()
    rows = []
    for j in p4.backlog():
        done = sims[j.oid]
        rows.append({"Work order": j.oid, "Part": f"{j.qty} x {j.part}", "part_type": j.part,
                     "Released": c.at[j.oid, "release"].date(), "Due date": p4.to_date(j.due_h),
                     "Now at": j.route[0], "Steps left": len(j.route),
                     "Expected finish": p4.to_date(sum(done) / len(done)),
                     "Late risk": round(100 * sum(h > j.due_h for h in done) / len(done))})
    return pd.DataFrame(rows).sort_values("Late risk", ascending=False)


def open_orders() -> pd.DataFrame:
    """Open work orders with their current project manager (assignment applied after the cached simulation)."""
    df = _open_orders_sim(updates_4tu.version()).copy()
    pm = pm_of_part()
    df.insert(2, "PM", df.pop("part_type").map(pm))
    return df
