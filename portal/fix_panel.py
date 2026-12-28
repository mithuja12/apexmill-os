"""Overview "Rescue brief" for the action agent "Find a fix" (Person A). Numbers: factory.fixes_4tu; words: rfq.agent.

Layout (18 Dec design): which order, the evidence (all from the log and the simulation), then the tested fixes as
cards, best first. The full table and the agent's steps sit in an expander."""
from __future__ import annotations

import html
from datetime import date

import pandas as pd
import streamlit as st

from factory import fixes_4tu
from rfq import agent

KIND = {"free": "Free", "process": "Process change", "investment": "Investment"}


def _table(results: list[dict]) -> pd.DataFrame:
    rows = []
    for i, r in enumerate(results):
        rows.append({
            "": "Best" if i == 0 else "",
            "Fix": r["label"], "Kind": KIND[r["kind"]],
            "Finish": f"{r['finish_before']:%d %b} → {r['finish_after']:%d %b}",
            "Days sooner": r["days_sooner"] if abs(r["days_sooner"]) >= 0.5 else 0.0,
            "Other orders delayed": ", ".join(f"{h['order']} (+{h['days_later']} d)" for h in r["hurts"]) or "None",
            "Other orders helped": r["helps"],
        })
    return pd.DataFrame(rows)


def _d(x) -> str:
    x = x if isinstance(x, date) else date.fromisoformat(str(x))
    return f"{x.day} {x:%b}"


def _fix_card(r: dict, best: bool) -> str:
    days = r["days_sooner"] if abs(r["days_sooner"]) >= 0.5 else 0.0
    side = ("delays no other order" if not r["hurts"] else
            "delays " + ", ".join(f"{h['order']} (+{h['days_later']} d)" for h in r["hurts"]))
    tag = "Recommended · " if best else ""
    return (f'<div class="am-fix{" best" if best else ""}"><div class="r"><b>{html.escape(r["label"])}</b>'
            f'<span>{days:.1f} days sooner</span></div>'
            f'<div class="s">{tag}{KIND[r["kind"]]} · {html.escape(side)}</div></div>')


def render(orders: pd.DataFrame) -> None:
    with st.container(border=True):
        st.markdown('<div class="am-ph">Rescue brief</div>', unsafe_allow_html=True)
        st.caption("Fixes are tested on the factory model before you see them. The AI picks what to test and words "
                   "the result; every number comes from the test.")
        risky = (orders[orders["Late risk"] >= 50].sort_values("Steps left", ascending=False)  # most to gain first
                 .set_index("Work order"))
        if risky.empty:
            st.success("No open order is likely to be late.")
            return
        oid = st.selectbox("Late order", list(risky.index), key="fix_order",
                           format_func=lambda x: f"{x} · {risky.at[x, 'Part']}")
        row = risky.loc[oid]
        due, exp = row["Due date"], row["Expected finish"]
        late_by = (exp - due).days
        facts = fixes_4tu.order_facts(oid)
        head = (f"Expected {late_by} days after its due date" if late_by > 0
                else f"{row['Late risk']}% risk of missing its due date")
        ev = [f"Due <span class='am-mono'>{_d(due)}</span>, expected finish <span class='am-mono'>{_d(exp)}</span>",
              f"Now at {html.escape(str(row['Now at']))}, <span class='am-mono'>{row['Steps left']}</span> steps left"]
        if facts["rework_steps_left"]:
            ev.append("Rework still on its route: " + html.escape(", ".join(facts["rework_steps_left"])))
        if facts["bottlenecks_on_route"]:
            ev.append("Passes the bottleneck" + ("s " if len(facts["bottlenecks_on_route"]) > 1 else " ")
                      + html.escape(", ".join(facts["bottlenecks_on_route"])))
        st.markdown(f'<div class="am-brief"><div class="who">{html.escape(oid)} · {html.escape(str(row["Part"]))}'
                    f'</div><div class="hl">{head}</div><div class="cap">Evidence</div><ul>'
                    + "".join(f"<li>{e}</li>" for e in ev) + "</ul></div>", unsafe_allow_html=True)
        if st.button("Find a fix", type="primary", width="stretch"):
            with st.spinner("Proposing fixes and testing each one in the factory model..."):
                st.session_state["fix_result"] = agent.find_fix(oid)
        res = st.session_state.get("fix_result")
        if not res or res["facts"]["order"] != oid:
            return
        best = res["results"][0]
        good = best["days_sooner"] >= agent.MEANINGFUL_DAYS and not best["hurts"]
        st.markdown('<div class="am-brief"><div class="cap">Action</div></div>'
                    + "".join(_fix_card(r, i == 0 and good) for i, r in enumerate(res["results"][:3])),
                    unsafe_allow_html=True)
        st.markdown(res["recommendation"])
        st.caption("Recommendation written by AI from the tested results." if res["text_source"] == "gemini"
                   else "Recommendation from a template (no AI key set); the results are the same.")
        with st.expander("All tested fixes, and what the agent did"):
            st.dataframe(_table(res["results"]), hide_index=True, width="stretch")
            for i, step in enumerate(res["trace"], 1):
                st.write(f"{i}. {step}")
