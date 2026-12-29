"""ApexMill OS entry point: sign-in and role-based routing.

Factory Manager : Today (Overview, Can we deliver?), Improve (Find the bottleneck, Why orders are late),
                  Records (Work orders). The process-mining pages are for analysts and not registered.
Project Manager : my work orders (real 4TU work orders open today, 1 Apr 2012)
Customer        : my orders (only the orders given to their company, portal/customers.py)
Pages a role cannot see are not registered for it, so they cannot be opened by URL either.
"""
import streamlit as st

st.secrets.load_if_toml_exists()      # a host's secrets become settings before costing.mode reads them

from costing import mode  # noqa: E402
from portal import auth, ui  # noqa: E402

st.set_page_config(page_title="ApexMill OS", page_icon="⚙️", layout="wide")
ui.inject_css()

if mode.DEMO:
    from process_mining import get_data
    if not get_data.FOURTU_CSV.exists():      # first start of an online demo
        with st.spinner("Getting the factory data ready..."):
            get_data.fetch()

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
        ],
        **account,
    }
elif user["role"] == "project_manager":
    pages = {"Today": [st.Page("portal/views/pm_projects.py", title="My work orders", icon=":material/construction:",
                               default=True)], **account}
elif user["role"] == "customer":
    pages = {"Today": [st.Page("portal/views/customer_orders.py", title="My orders", icon=":material/package_2:",
                               default=True)], **account}
else:
    st.error("This account has no pages. Ask the factory manager for help.")
    st.stop()

st.navigation(pages).run()
