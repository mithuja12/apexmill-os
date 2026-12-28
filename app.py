"""ApexMill OS entry point: sign-in and role-based routing.

Factory Manager : Today (Overview, Can we deliver?), Improve (Where we lose time, Why orders are late),
                  Records (Work orders, Settings), Process mining (Discovery, Conformance)
Project Manager : my work orders (real 4TU work orders open today, 1 Apr 2012)
The customer dashboard was removed: the 4TU log has no customer records.
Pages a role cannot see are not registered for it, so they cannot be opened by URL either.
"""
import streamlit as st

from portal import auth, ui

st.set_page_config(page_title="ApexMill OS", page_icon="⚙️", layout="wide")
ui.inject_css()

user = auth.current_user()
if user is None:
    # Register only the sign-in page, so no other page is listed or reachable by URL while signed out.
    st.navigation([st.Page(auth.login_page, title="Sign in", url_path="sign-in")]).run()
    st.stop()

ui.brand()
auth.sidebar(user)

if user["role"] == "factory_manager":
    pages = {
        "Today": [
            st.Page("portal/views/fm_overview.py", title="Overview", icon=":material/dashboard:", default=True),
            st.Page("pages/3_Promise_Check.py", title="Can we deliver?", icon=":material/event_available:"),
        ],
        "Improve": [
            st.Page("pages/2_Process_Map.py", title="Where we lose time", icon=":material/account_tree:"),
            st.Page("portal/views/fm_why_late.py", title="Why orders are late", icon=":material/report:",
                    url_path="why-late"),
        ],
        "Records": [
            st.Page("portal/views/fm_projects.py", title="Work orders", icon=":material/folder_shared:"),
            st.Page("portal/views/fm_settings.py", title="Settings", icon=":material/settings:",
                    url_path="settings"),
        ],
        # 18 Dec: Event log, Variants and performance, Resources and root cause, Validation and backtest and
        # Simulated shop moved to the slides (files kept, not in the sidebar).
        "Process mining": [
            st.Page("portal/views/mining_discovery.py", title="Discovery", icon=":material/explore:",
                    url_path="discovery"),
            st.Page("portal/views/mining_conformance.py", title="Conformance", icon=":material/rule:",
                    url_path="conformance"),
        ],
    }
elif user["role"] == "project_manager":
    pages = [st.Page("portal/views/pm_projects.py", title="My Work Orders", icon=":material/construction:",
                     default=True)]
else:   # no customer dashboard: the real 4TU log has no customer records
    st.error("This account has no dashboard. Sign in as the factory manager or a project manager.")
    st.stop()

st.navigation(pages).run()
