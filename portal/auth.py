"""Login, logout and role checks for the Streamlit app."""
from __future__ import annotations

import base64
import hmac
from pathlib import Path

import streamlit as st

from costing import mode
from portal import store


def get_con():
    """A fresh SQLite connection per script run (sqlite connections are not shared across threads)."""
    con = store.connect()
    if mode.DEMO:
        store.seed_demo(con)
    return con


def remember(user: dict) -> None:
    st.session_state["user"] = user


def current_user() -> dict | None:
    """The signed-in user, checked against the database on every page: a removed login or a changed password ends
    the session at once."""
    kept = st.session_state.get("user")
    if kept is None:
        return None
    now = store.user(get_con(), kept["username"])
    if now is None or now["stamp"] != kept.get("stamp"):
        st.session_state.clear()
        return None
    remember(now)
    return now


def is_demo_account(username: str) -> bool:
    """Demo accounts keep their published password, so the demo buttons always work."""
    return mode.DEMO and username in {u for u, *_ in store.DEMO_USERS}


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
          ("pm.arun", ":material/engineering:", "Project manager"),
          ("deccan", ":material/package_2:", "Customer")]


def _sign_in(username: str, password: str) -> None:
    user, message = store.sign_in(get_con(), username, password)
    if user is None:
        st.error(message)
    else:
        remember(user)
        st.rerun()


def _first_setup() -> None:
    """A real factory's first start: whoever holds the setup code creates the first factory manager."""
    st.markdown('<div class="am-login"><h2>Set up your factory</h2><p>Create the first factory manager. You can add '
                'project managers after that.</p></div>', unsafe_allow_html=True)
    code = mode.setting("SETUP_CODE")
    if len(code) < 8:
        st.warning("This app is not set up yet. Add a SETUP_CODE of at least 8 characters to its private settings "
                   "file (secrets.toml), restart it, and open this page again.")
        return
    with st.form("setup", border=False):
        given = st.text_input("Setup code", type="password", help="From the person who installed the app.")
        name = st.text_input("Your full name", autocomplete="name")
        username = st.text_input("Choose a username", autocomplete="username")
        password = st.text_input("Choose a password", type="password", autocomplete="new-password",
                                 help=f"At least {store.MIN_PASSWORD} characters. A few unrelated words work well.")
        again = st.text_input("Password again", type="password", autocomplete="new-password")
        ok = st.form_submit_button("Create factory manager", width="stretch", type="primary")
    if not ok:
        return
    con = get_con()
    wait = store.locked_minutes(con, "(setup)")
    if wait:
        st.error(f"Too many wrong attempts. Try again in {wait} minutes.")
        return
    right = hmac.compare_digest(given.strip().encode(), code.encode())
    store.note_attempt(con, "(setup)", right)
    problem = ("The setup code is not right." if not right else "Enter your full name." if not name.strip() else
               store.username_problem(username) or store.password_problem(password, username)
               or ("The two passwords are not the same." if password != again else None))
    if problem:
        st.error(problem)
    elif store.users(con):
        st.error("The first factory manager already exists. Reload the page to sign in.")
    else:
        store.add_user(con, username, password, name.strip(), "factory_manager")
        remember(store.user(con, username))
        st.rerun()


def login_page() -> None:
    st.markdown(_STYLE, unsafe_allow_html=True)
    with st.container(key="am_signin"):
        left, right = st.columns([1.35, 1], gap=None)
    with left:
        st.markdown(_intro(), unsafe_allow_html=True)
    with right, st.container(key="am_login"):
        if not store.users(get_con()):
            _first_setup()
            return
        st.markdown('<div class="am-login"><h2>Sign in</h2><p>Enter your username and password.</p></div>',
                    unsafe_allow_html=True)
        with st.form("login", border=False):
            username = st.text_input("Username", autocomplete="username")
            password = st.text_input("Password", type="password", autocomplete="current-password")
            ok = st.form_submit_button("Sign in", width="stretch", type="primary")
        if ok:
            _sign_in(username, password)
        if not mode.DEMO:
            st.markdown('<div class="am-demo">Accounts are created by the factory manager. Forgot your password? '
                        'Ask them for a new one.</div>',
                        unsafe_allow_html=True)
            return
        st.markdown('<div class="am-demo">Accounts are created by the factory manager. To look around, use a demo '
                    'account below.</div>', unsafe_allow_html=True)
        for u, icon, label in _QUICK:
            if st.button(label, icon=icon, key=f"quick_{u}", width="stretch"):
                remember(store.user(get_con(), u))      # no password: these are public, and must work even if locked
                st.rerun()
        with st.expander("All demo accounts"):
            st.markdown(
                "| Role | Username | Password |\n|---|---|---|\n"
                + "\n".join(f"| {store.ROLES[r]} | `{u}` | `{p}` |" for u, p, _, r, _ in store.DEMO_USERS))
        st.caption("Demo data: Levy, D. (2014), Production Analysis with Process Mining Technology, 4TU.ResearchData, "
                   "[doi.org/10.4121/uuid:68726926-5ac5-4fab-b873-ee76ea412399]"
                   "(https://doi.org/10.4121/uuid:68726926-5ac5-4fab-b873-ee76ea412399). Non-commercial use only.")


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
