"""ApexMill OS entry point: sign-in and role-based routing.

Factory Manager : Today (Overview, Can we deliver?), Improve (Find the bottleneck, Why orders are late),
                  Records (Work orders, Settings). The process-mining pages are for analysts and not registered.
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

password_page = st.Page("portal/views/my_password.py", title="My password", icon=":material/key:",
                        url_path="my-password")
if user["must_change"]:      # signed in with a one-time password: nothing else opens until they choose their own
    st.navigation([password_page]).run()
    st.stop()
account = {} if auth.is_demo_account(user["username"]) else {"Account": [password_page]}

if user["role"] == "factory_manager":
    pages = {
        "Today": [
            st.Page("portal/views/fm_overview.py", title="Overview", icon=":material/dashboard:", default=True),
            st.Page("pages/3_Promise_Check.py", title="Can we deliver?", icon=":material/event_available:"),
        ],
        "Improve": [
            st.Page("pages/2_Process_Map.py", title="Find the bottleneck", icon=":material/hourglass_top:",
                    url_path="bottleneck"),
            st.Page("portal/views/fm_why_late.py", title="Why orders are late", icon=":material/report:",
                    url_path="why-late"),
        ],
        "Records": [
            st.Page("portal/views/fm_projects.py", title="Work orders", icon=":material/folder_shared:"),
            st.Page("portal/views/fm_settings.py", title="Settings", icon=":material/settings:",
                    url_path="settings"),
        ],
        **account,
    }
elif user["role"] == "project_manager":
    pages = {"Today": [st.Page("portal/views/pm_projects.py", title="My work orders", icon=":material/construction:",
                               default=True)], **account}
else:   # no customer dashboard: the real 4TU log has no customer records
    st.error("This account has no dashboard. Sign in as the factory manager or a project manager.")
    st.stop()

st.navigation(pages).run()
