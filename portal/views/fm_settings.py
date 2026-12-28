"""Factory manager: Settings. A check that the factory data and everything built on it work (Person A).

The Gemini key is part of the app's own setup (.streamlit/secrets.toml, see rfq/llm.py), not of this page.
"""
import streamlit as st

from portal import auth, ui

auth.require_role("factory_manager")

ui.header("Settings", "Check that everything in the app is working.")
st.subheader("System check")
st.caption("Checks the factory data, the bottleneck, the delivery check, Find a fix and the AI explanations. "
           "Takes about 10 seconds.")
if st.button("Run system check", type="primary"):
    from portal import syscheck
    with st.spinner("Checking..."):
        st.session_state["syscheck"] = syscheck.run_all()
for name, ok, detail in st.session_state.get("syscheck", []):
    from portal import syscheck
    if ok:
        st.success(f"**{name}**: {detail}")
    elif name in syscheck.OPTIONAL:
        st.info(f"**{name}** (optional): {detail}")
    else:
        st.error(f"**{name}**: {detail}")
