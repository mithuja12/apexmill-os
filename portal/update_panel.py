"""'Update a work order' panel (Person A): a project manager or the factory manager enters what happened on the
shop floor; every forecast recomputes, and a short 'what changed' summary is written from the before/after
numbers (Gemini words it when a key is set, else a template; numbers always come from the simulation).
Used on My Work Orders (project managers) and Work orders (factory manager)."""
from __future__ import annotations

import json
import statistics

import pandas as pd
import streamlit as st

from factory import fixes_4tu
from factory import promise_4tu as p4
from factory import updates_4tu
from factory.promise_4tu_view import open_orders
from rfq import llm

KNOCK_ON_POINTS = 10       # another order counts as affected when its late risk moves this much (paired runs)


def _d(x) -> str:
    return f"{x.day} {x:%b}"


def _paired() -> dict[str, tuple[float, float]]:
    """Expected finish (hours) and late risk per open order, from paired runs (one random stream per order),
    so a change in another order is the update's effect, not simulation noise."""
    runs, jobs = fixes_4tu._runs(None, (), p4.N_RUNS), {j.oid: j for j in p4.backlog()}
    return {oid: (statistics.mean(t), sum(h > jobs[oid].due_h for h in t) / len(t)) for oid, t in runs.items()}


def _facts(oid: str, label: str, before: pd.DataFrame, after: pd.DataFrame, pb: dict, pa: dict) -> dict:
    b = before.set_index("Work order")
    a = after.set_index("Work order")
    f: dict = {"order": oid, "part": b.at[oid, "Part"], "update": label,
               "late_risk_before": int(b.at[oid, "Late risk"]),
               "expected_finish_before": _d(b.at[oid, "Expected finish"]), "due": _d(b.at[oid, "Due date"])}
    if oid in a.index:
        f.update({"late_risk_after": int(a.at[oid, "Late risk"]),
                  "expected_finish_after": _d(a.at[oid, "Expected finish"]),
                  "next_step_now": a.at[oid, "Now at"], "steps_left_now": int(a.at[oid, "Steps left"])})
    else:
        f["order_done"] = True
    others = []
    for o in sorted(set(pb) & set(pa) - {oid}):
        dr = round(100 * (pa[o][1] - pb[o][1]))
        if abs(dr) >= KNOCK_ON_POINTS:
            others.append({"order": o, "late_risk_change_points": dr,
                           "finish_change_days": round((pa[o][0] - pb[o][0]) / 24, 1)})
    f["other_orders_affected"] = sorted(others, key=lambda x: -abs(x["late_risk_change_points"]))[:3]
    f["open_orders_at_risk_before"] = int((before["Late risk"] >= 50).sum())
    f["open_orders_at_risk_after"] = int((after["Late risk"] >= 50).sum())
    return f


def _low(s: str) -> str:
    return s[:1].lower() + s[1:]


def _template(f: dict) -> str:
    if f.get("order_done"):
        s = f"{f['order']} ({f['part']}): {_low(f['update'])}, and it has no steps left: it leaves the factory."
    else:
        s = (f"{f['order']} ({f['part']}): {_low(f['update'])}. Late risk {f['late_risk_before']}% → "
             f"{f['late_risk_after']}%, expected finish {f['expected_finish_before']} → "
             f"{f['expected_finish_after']} (due {f['due']}). Next step: {f['next_step_now'].rstrip('.')}.")
    if f["other_orders_affected"]:
        s += " Also affected: " + ", ".join(
            f"{o['order']} ({o['late_risk_change_points']:+d} points)" for o in f["other_orders_affected"]) + "."
    else:
        s += " No other order is affected."
    s += f" Orders at risk: {f['open_orders_at_risk_before']} → {f['open_orders_at_risk_after']}."
    return s


def _summary(f: dict) -> tuple[str, str]:
    if llm.demo_mode():
        return _template(f), "template"
    prompt = ("A project manager just updated a work order in a factory. Tell the factory manager what changed, "
              "in at most two short sentences of plain English. Use ONLY these numbers; do not add or change any. "
              "Say which order changed, how its late risk and expected finish moved, and whether other orders "
              f"were affected.\nFacts: {json.dumps(f, default=str)}")
    try:
        return llm.generate_text(prompt), "gemini"
    except (llm.GeminiError, AttributeError):
        return _template(f), "template"


def render(orders: pd.DataFrame, user: dict, key: str = "upd") -> None:
    with st.container(border=True):
        st.markdown('<div class="am-ph">Update a work order</div>', unsafe_allow_html=True)
        st.caption("Enter what happened on the shop floor. Every forecast is recalculated from it; the original "
                   "factory log is not changed.")
        if st.session_state.get(f"{key}_flash"):
            text, src = st.session_state.pop(f"{key}_flash")
            st.success(text)
            st.caption("Summary written by AI from the recalculated numbers." if src == "gemini"
                       else "Summary from a template (no AI key set); the numbers are the same.")
        if orders.empty:
            st.info("No open work orders to update.")
            return
        by_id = orders.set_index("Work order")
        c1, c2 = st.columns(2)
        oid = c1.selectbox("Work order", list(by_id.index), key=f"{key}_order",
                           format_func=lambda x: f"{x} · {by_id.at[x, 'Part']}")
        kind = c2.selectbox("What happened", list(updates_4tu.KINDS), key=f"{key}_kind",
                            format_func=updates_4tu.KINDS.get)
        step, days = None, 0.0
        if kind == "finished":
            st.caption(f"Marks **{by_id.at[oid, 'Now at']}** (its next step) as done for {oid}.")
        elif kind == "rework":
            acts = p4.model()["rework_activities"] or [updates_4tu.rework_step()]
            default = updates_4tu.rework_step()
            step = st.selectbox("Rework step", acts, index=acts.index(default) if default in acts else 0,
                                key=f"{key}_step")
        else:
            days = st.number_input("On hold for (days)", min_value=1, max_value=30, value=2, key=f"{key}_days")
        note = st.text_input("Note (optional)", key=f"{key}_note")
        if st.button("Save update", type="primary", key=f"{key}_save"):
            with st.spinner("Saving and recalculating every open order..."):
                before, pb = open_orders(), _paired()
                label = updates_4tu.KINDS[kind] + (f" ({by_id.at[oid, 'Now at']})" if kind == "finished" else
                                                   f" ({step})" if kind == "rework" else f" ({int(days)} days)")
                uid = updates_4tu.record(oid, kind, user["username"], step=step, days=days, note=note)
                after, pa = open_orders(), _paired()
                text, src = _summary(_facts(oid, label, before, after, pb, pa))
                updates_4tu.set_summary(uid, text)
            st.session_state[f"{key}_flash"] = (text, src)
            st.rerun()

        rows = updates_4tu.updates()
        with st.expander(f"Updates entered ({len(rows)})"):
            if rows:
                st.dataframe(pd.DataFrame([{
                    "When": r["at"].replace("T", " ")[:16], "Work order": r["case_id"],
                    "What happened": updates_4tu.KINDS[r["kind"]] + (f" ({r['step']})" if r["step"] else "")
                    + (f" ({int(r['days'])} days)" if r["kind"] == "delay" else ""),
                    "By": r["by_user"], "What changed": r["summary"] or "", "Note": r["note"] or ""}
                    for r in reversed(rows)]), hide_index=True, width="stretch")
                if st.button("Undo all updates (demo reset)", key=f"{key}_clear"):
                    updates_4tu.clear()
                    st.rerun()
            else:
                st.caption("None yet. Forecasts use the factory log alone.")
