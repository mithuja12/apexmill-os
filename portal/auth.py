"""Login, logout and role checks for the Streamlit app (Person A)."""
from __future__ import annotations

import base64
from pathlib import Path

import streamlit as st

from portal import store


def get_con():
    """A fresh SQLite connection per script run (sqlite connections are not shared across threads)."""
    con = store.connect()
    store.seed_demo(con)
    return con


def current_user() -> dict | None:
    return st.session_state.get("user")


_STYLE = """
<style>
/* Sign-in page only: a light blue panel on the left, the form on white on the right, both full height. */
[data-testid="stHeader"] {background: transparent;}
.block-container {padding: 0 !important; max-width: none !important;}
.block-container [data-testid="stVerticalBlock"]:has(> .st-key-am_signin), .block-container [data-testid="stVerticalBlock"]:has(> div > .st-key-am_signin) {gap: 0;}
[data-testid="stColumn"]:has(.am-intro) {background: #DCEBF7; min-height: 100vh; padding: 2.6rem 3.5rem;}
[data-testid="stColumn"]:has(.st-key-am_login) {min-height: 100vh; padding: 2.6rem 2rem; display: flex;
  flex-direction: column; justify-content: center;}
[data-testid="stColumn"]:has(.am-intro) {display: flex; flex-direction: column; justify-content: center;}
[data-testid="stColumn"]:has(.am-intro) > div, [data-testid="stColumn"]:has(.st-key-am_login) > div {flex: 0 0 auto;
  height: auto;}
.st-key-am_login {max-width: 25rem; margin: 0 auto;}
.am-intro {max-width: 42rem; margin: 0 auto; color: #17324D;}
.am-intro .logo {height: 2.6rem; display: block;}
.am-intro h1 {font-size: 2.5rem; font-weight: 600; line-height: 1.18; margin: 2.6rem 0 .7rem; padding: 0; color: #17324D;}
.am-intro p {font-size: 1.15rem; line-height: 1.55; max-width: 34rem; margin: 0;}
.am-intro .art {width: 100%; display: block; margin: 2.2rem 0 1.8rem;}
.am-intro dl {display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1.6rem; margin: 0;}
.am-intro dt {font-size: 1.05rem; font-weight: 600;}
.am-intro dd {font-size: .98rem; line-height: 1.45; margin: .2rem 0 0; color: #2F4A63;}
.am-login h2 {font-size: 1.8rem; font-weight: 600; margin: 0; padding: 0;}
.am-login p {font-size: 1.02rem; color: #44586A; margin: .3rem 0 .4rem;}
.am-demo {border-top: 1px solid #C3D3E0; padding-top: 1.1rem; margin: .6rem 0 .5rem; color: #44586A;}
@media (max-width: 1000px) {.am-intro dl {grid-template-columns: 1fr; gap: .8rem;}}
@media (max-width: 640px) {
  [data-testid="stColumn"]:has(.am-intro) {min-height: 0; padding: 1.6rem 1.2rem;}
  [data-testid="stColumn"]:has(.st-key-am_login) {min-height: 0; padding: 1.8rem 1.2rem 3rem;}
  .am-intro h1 {font-size: 1.7rem; margin-top: 1.4rem;} .am-intro .art {margin: 1.2rem 0 0;} .am-intro dl {display: none;}}
</style>
"""


def _img(name: str) -> str:
    """An SVG from portal/assets as a data URI (Streamlit strips inline SVG)."""
    raw = (Path(__file__).resolve().parent / "assets" / name).read_bytes()
    return "data:image/svg+xml;base64," + base64.b64encode(raw).decode()


def _intro() -> str:
    return f"""<div class="am-intro">
<img class="logo" src="{_img('logo.svg')}" alt="ApexMill OS">
<h1>See what is holding up your factory</h1>
<p>Find the station where work piles up, and deal with late orders before your customer calls.</p>
<img class="art" src="{_img('signin.svg')}" alt="Work piling up in front of one slow machine on a factory line">
<dl><div><dt>Late orders</dt><dd>Which orders are likely to miss their date.</dd></div>
<div><dt>Bottleneck</dt><dd>Which station makes the others wait.</dd></div>
<div><dt>New orders</dt><dd>Whether you can deliver before you say yes.</dd></div></dl>
</div>"""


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
    st.markdown(_STYLE, unsafe_allow_html=True)
    with st.container(key="am_signin"):
        left, right = st.columns([1.35, 1], gap=None)
    with left:
        st.markdown(_intro(), unsafe_allow_html=True)
    with right, st.container(key="am_login"):
        st.markdown('<div class="am-login"><h2>Sign in</h2><p>Enter your username and password.</p></div>',
                    unsafe_allow_html=True)
        with st.form("login", border=False):
            username = st.text_input("Username", autocomplete="username")
            password = st.text_input("Password", type="password", autocomplete="current-password")
            ok = st.form_submit_button("Sign in", width="stretch", type="primary")
        if ok:
            _sign_in(username, password)
        st.markdown('<div class="am-demo">Just looking? Open the demo as:</div>', unsafe_allow_html=True)
        demo = {u: p for u, p, *_ in store.DEMO_USERS}
        for col, (u, icon, label) in zip(st.columns(2), _QUICK):
            if col.button(label, icon=icon, key=f"quick_{u}", width="stretch"):
                _sign_in(u, demo[u])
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
