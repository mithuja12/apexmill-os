"""Factory manager: Gemini API key and model (admin panel, Person A).

The key is saved in the local DB (rfq/settings.py), never in a file in the repo, and is used by every
Gemini call in the app (Promise Check "why", late-order explanations, the Find-a-fix agent) for whichever
model is chosen here. The System check at the bottom tests the real 4TU data and everything built on it.
Only the factory manager can open this page.
"""
import streamlit as st

from portal import auth, ui
from rfq import llm, settings

user = auth.require_role("factory_manager")

ui.header("Settings", "Your Gemini API key and model, and a check that the real 4TU data and every feature work.",
          "Admin")
st.caption("One key is used for every Gemini call in the app: explanations and the Find-a-fix agent. "
           "Gemini only words results; every number comes from the simulation and process mining.")
if "settings_flash" in st.session_state:  # message from the action before the rerun
    st.success(st.session_state.pop("settings_flash"))

# ---------------- current state ----------------
st.subheader("Gemini API key")
source = llm.key_source()
if source == "admin panel":
    meta = settings.info(settings.API_KEY) or {}
    st.success(f"Key in use: `{settings.mask(llm.api_key())}`, saved here on {meta.get('updated_at', '?')}"
               f" by {meta.get('updated_by') or '?'}.")
elif source == "environment":
    st.info(f"Key in use: `{settings.mask(llm.api_key())}` from the server's GEMINI_API_KEY environment "
            "variable. Save a key below to manage it here instead.")
else:
    st.warning("No API key yet. Everything works, but explanations and the agent's recommendation use fixed "
               "templates instead of Gemini.")

# ---------------- save / replace the key ----------------
with st.form("api_key_form", clear_on_submit=True):
    new_key = st.text_input("New API key", type="password",
                            help="Create one in Google AI Studio (aistudio.google.com → Get API key).")
    test_first = st.checkbox("Test the key with Gemini before saving", value=True)
    save = st.form_submit_button("Save key", type="primary")

if save:
    key = new_key.strip()
    if not key:
        st.error("Paste a key first.")
    else:
        ok, msg = (True, "Saved without testing.")
        if test_first:
            with st.spinner("Checking the key with Gemini..."):
                ok, msg = llm.check_key(key, llm.model_name())
        if ok:
            settings.put(settings.API_KEY, key, user["username"])
            st.session_state.pop("gemini_models", None)
            st.session_state["settings_flash"] = f"Key saved. {msg} Every page now uses it."
            st.rerun()
        else:
            st.error(f"Key not saved. {msg}")

if source == "admin panel":
    with st.expander("Remove the saved key"):
        st.write("The app falls back to demo mode (or to the server's environment variable, if one is set).")
        if st.button("Remove key"):
            settings.delete(settings.API_KEY)
            st.session_state.pop("gemini_models", None)
            st.session_state["settings_flash"] = "Saved key removed."
            st.rerun()

# ---------------- model ----------------
st.subheader("Model")
current = llm.model_name()
st.write(f"Model in use: `{current}`")

key = llm.api_key()
if key and st.button("Load the models this key can use"):
    with st.spinner("Asking Gemini for the model list..."):
        st.session_state["gemini_models"] = llm.available_models(key)
    if not st.session_state["gemini_models"]:
        st.warning("Could not list models for this key. You can still type a model name below.")

models = st.session_state.get("gemini_models") or []
options = sorted(set(models) | {current, llm.DEFAULT_MODEL})
with st.form("model_form"):
    picked = st.selectbox("Choose a model", options, index=options.index(current))
    typed = st.text_input("Or type a model name", placeholder="e.g. gemini-3.5-flash")
    save_model = st.form_submit_button("Use this model")

if save_model:
    model = typed.strip() or picked
    ok, msg = (True, "")
    if key:
        with st.spinner(f"Checking {model} with the saved key..."):
            ok, msg = llm.check_key(key, model)
    if ok:
        if model == llm.DEFAULT_MODEL:
            settings.delete(settings.MODEL)
        else:
            settings.put(settings.MODEL, model, user["username"])
        st.session_state["settings_flash"] = f"Every Gemini call now uses {model}. {msg}"
        st.rerun()
    else:
        st.error(f"Model not changed. {msg}")

# ---------------- system check ----------------
st.divider()
st.subheader("System check")
st.caption("Tests the real 4TU data file, process mining, the simulation, the saved results, the Find-a-fix "
           "agent and Gemini. Takes about 10 seconds.")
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
