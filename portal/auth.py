"""Login, logout and role checks for the Streamlit app (Person A)."""
from __future__ import annotations

import streamlit as st

from portal import store


def get_con():
    """A fresh SQLite connection per script run (sqlite connections are not shared across threads)."""
    con = store.connect()
    store.seed_demo(con)
    return con


def current_user() -> dict | None:
    return st.session_state.get("user")


_INTRO = """
<style>
.am-intro {padding: 2.2rem 1rem 1rem 0;}
.am-intro h1 {font-size: 2.3rem; font-weight: 600; margin: 0 0 .6rem; padding: 0;}
.am-intro p {font-size: 1.15rem; line-height: 1.55; max-width: 32rem; margin: 0 0 1.2rem;}
.am-intro li {font-size: 1.08rem; line-height: 1.5; margin-bottom: .5rem;}
.st-key-am_login {border-radius: 4px; padding: 1.4rem; margin-top: 2.2rem; border: 1px solid #C3D3E0;}
.st-key-am_login h3 {margin-top: 0 !important;}
</style>
<div class="am-intro">
  <h1>ApexMill OS</h1>
  <p>Keep factory orders on time. Sign in to see:</p>
  <ul>
    <li>which orders are likely to be late</li>
    <li>which station is holding up the work</li>
    <li>whether you can deliver a new order on time</li>
  </ul>
</div>
"""

_QUICK = [("fm", ":material/factory:", "Factory manager"),
          ("pm.arun", ":material/engineering:", "Project manager")]


def _sign_in(username: str, password: str) -> None:
    user = store.authenticate(get_con(), username, password)
    if user is None:
        st.error("Wrong username or password.")
    else:
        st.session_state["user"] = user
        st.rerun()


def login_page() -> None:
    left, right = st.columns([1.35, 1], gap="large")
    with left:
        st.markdown(_INTRO, unsafe_allow_html=True)
    with right, st.container(key="am_login"):
        st.markdown("### Sign in")
        st.caption("Demo: choose a role to go straight in.")
        demo = {u: p for u, p, *_ in store.DEMO_USERS}
        for u, icon, label in _QUICK:
            if st.button(label, icon=icon, key=f"quick_{u}", width="stretch",
                         type="primary" if u == "fm" else "secondary"):
                _sign_in(u, demo[u])
        st.divider()
        with st.form("login", border=False):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            ok = st.form_submit_button("Sign in", width="stretch")
        if ok:
            _sign_in(username, password)
        with st.expander("All demo accounts"):
            st.markdown(
                "| Role | Username | Password |\n|---|---|---|\n"
                + "\n".join(f"| {store.ROLES[r]} | `{u}` | `{p}` |" for u, p, _, r, _ in store.DEMO_USERS))


def sidebar(user: dict) -> None:
    from portal import ui
    with st.sidebar:
        ui.user_chip(user["full_name"], store.ROLES[user["role"]])
        if st.button("Sign out", icon=":material/logout:", type="tertiary"):
            for k in list(st.session_state.keys()):
                del st.session_state[k]
            st.rerun()


def require_role(*roles: str) -> dict:
    """Stop the page unless the signed-in user has one of the roles."""
    user = current_user()
    if user is None or user["role"] not in roles:
        st.error("You do not have access to this page.")
        st.stop()
    return user
