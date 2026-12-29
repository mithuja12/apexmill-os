"""Can we deliver? (Promise Check, shared page).

Person B: the factory model and its results (factory/promise_4tu.py, factory/promise_4tu_view.py).
Person A: the page order, the Accept / Renegotiate / Reject card and the explanation (rfq/promise_slots.py).
Decision first, in plain words.
"""
import sys
from pathlib import Path

import streamlit as st

from portal import auth, ui

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from factory import promise_4tu  # noqa: E402

st.set_page_config(page_title="Can we deliver? · ApexMill OS", layout="wide")
auth.require_role("factory_manager")
ui.header("Can we deliver?", "Enter a new order to see if it can be finished on time, before you accept it.", "Today")

if not promise_4tu.available():
    st.error("The factory's records are missing (data/external/Production_Data.csv). Ask the "
             "person who installed the app to add them.")
    st.stop()

from factory.promise_4tu_view import (order_spec_input, render_chart, render_delays,  # noqa: E402
                                      render_what_if, run)
from rfq.promise_slots import render_explanation, render_verdict  # noqa: E402

with st.container(border=True):
    spec = order_spec_input()
    if st.button("Check this order", type="primary"):
        st.session_state["promise_ran"] = True

if st.session_state.get("promise_ran"):
    result = run(spec)
    render_verdict(spec, result)

    left, right = st.columns(2)
    with left:
        st.subheader("Current orders this would delay")
        render_delays(result)
    with right:
        st.subheader("Why")
        render_explanation()

    st.subheader("Would a change in the factory help?")
    better = render_what_if(spec, result)

    with st.expander("Chance of delivery by date"):
        render_chart(spec, result, better)
