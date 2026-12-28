"""Person A's slots on the shared Promise Check page: the decision card and the explanation.

The decision is a fixed rule on Person B's simulation numbers; Gemini only words the facts.
"""
from __future__ import annotations

from datetime import date

import streamlit as st

from contracts import OrderSpec, SimResult
from portal import ui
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


def _day(d) -> str:
    return f"{d.day} {d:%b}"


def render_verdict(spec: OrderSpec, result: SimResult) -> str:
    from factory.promise import earliest_safe_date, probability_by
    p = probability_by(result, spec.requested_due_date)
    safe = earliest_safe_date(result, ACCEPT_P)
    verdict, reason = decide(p, safe, len(result.delayed_orders))
    want, late = _day(spec.requested_due_date), len(result.delayed_orders)
    if verdict == "Accept":
        ui.answer("Yes, you can accept this order", reason, "green")
    elif verdict == "Reject":
        ui.answer("No, do not accept this order", reason, "red")
    elif p >= ACCEPT_P:
        ui.answer(f"You can make {want}, but other orders would be late", reason, "amber")
    else:
        text = f"There is only a {p:.0%} chance of finishing by {want}. By {_day(safe)} we are at least {ACCEPT_P:.0%} sure."
        if late:
            text += f" It would also delay {late} current order(s)."
        ui.answer(f"Not by {want}. Offer {_day(safe)} instead", text, "amber")
    ui.figures([(f"{p:.0%}", f"chance of finishing by {want}"),
                (_day(result.p50_completion), "most likely finish"),
                (_day(safe) if safe else "None soon", "safe date to promise"),
                (late, "current orders delayed", "red" if late else "")])
    return verdict


def render_explanation() -> None:
    facts = st.session_state.get("promise_facts", {})
    text, source = explain_promise(facts)
    if text:
        st.write(text)
        if source == "gemini":
            st.caption("Written by AI from the results above.")
