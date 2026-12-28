"""Person A's slots on the shared Promise Check page: the decision card and the explanation.

The decision is a fixed rule on Person B's simulation numbers; Gemini only words the facts.
"""
from __future__ import annotations

from datetime import date

import streamlit as st

from contracts import OrderSpec, SimResult
from rfq.explain import explain_promise

ACCEPT_P = 0.85        # on-time probability needed to accept as requested


def decide(p_requested: float, safe: date | None, n_pushed_late: int) -> tuple[str, str]:
    """(verdict, reason). Verdict is 'Accept', 'Renegotiate' or 'Reject'."""
    if p_requested >= ACCEPT_P and n_pushed_late == 0:
        return "Accept", f"{p_requested:.0%} chance of meeting the requested date, and no current order is pushed late."
    if p_requested >= ACCEPT_P:
        return "Renegotiate", (f"{p_requested:.0%} chance of being on time, but {n_pushed_late} current order(s) "
                               "would be pushed late. Agree a later date, or check those orders first.")
    if safe is not None:
        return "Renegotiate", (f"Offer {safe:%d %b} instead. There's only a {p_requested:.0%} chance of making the "
                               f"requested date; by {safe:%d %b} we're at least {ACCEPT_P:.0%} sure.")
    return "Reject", (f"Only a {p_requested:.0%} chance of making the requested date, and no date in the next few "
                      "weeks we could safely promise.")


def render_verdict(spec: OrderSpec, result: SimResult) -> str:
    from factory.promise import earliest_safe_date, probability_by
    p = probability_by(result, spec.requested_due_date)
    safe = earliest_safe_date(result, ACCEPT_P)
    verdict, reason = decide(p, safe, len(result.delayed_orders))
    box = {"Accept": st.success, "Renegotiate": st.warning, "Reject": st.error}[verdict]
    box(f"### {verdict}\n{reason}")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric(f"Chance by {spec.requested_due_date:%d %b}", f"{p:.0%}")
    c2.metric("Most likely finish", f"{result.p50_completion.day} {result.p50_completion:%b}")
    c3.metric("Safe date to promise", f"{safe.day} {safe:%b}" if safe else "none soon")
    c4.metric("Current orders delayed", len(result.delayed_orders))
    st.caption(f"Accept when we're at least {ACCEPT_P:.0%} sure and no current order is delayed; Renegotiate when a "
               "later safe date exists; otherwise Reject.")
    return verdict


def render_explanation() -> None:
    facts = st.session_state.get("promise_facts", {})
    text, source = explain_promise(facts)
    if text:
        st.write(text)
        st.caption("Written by AI from the results above." if source == "gemini"
                   else "Standard wording (no AI key set in Settings).")
