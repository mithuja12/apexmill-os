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


_HERO = """
<style>
.am-hero {padding: 2.2rem 0.5rem 1rem 0;}
.am-hero .kick {font-size: .74rem; font-weight: 700; letter-spacing: .12em; text-transform: uppercase; color: #1D4ED8;}
.am-hero h1 {font-family: "IBM Plex Sans", sans-serif; font-weight: 600; color: #0F172A; font-size: 2.9rem; line-height: 1.05; margin: .4rem 0 .6rem;
  letter-spacing: -0.02em;}
.am-hero h1 span {color: #1D4ED8;}
.am-hero .lead {font-size: 1.05rem; opacity: .78; max-width: 34rem;}
.am-flow {position: relative; margin: 2.1rem 0 1.4rem; height: 92px; max-width: 36rem;}
.am-flow .rail {position: absolute; left: 4%; right: 4%; top: 22px; height: 3px; border-radius: 3px;
  background: #94A3B8;}
.am-flow .stn {position: absolute; top: 10px; transform: translateX(-50%); text-align: center; width: 84px;}
.am-flow .stn i {display: block; width: 26px; height: 26px; margin: 0 auto; border-radius: 8px;
  background: #FFFFFF; border: 2px solid #334155;}
.am-flow .stn.slow i {border-color: #D97706; background: #FFFBEB;}
.am-flow .stn b {display: block; font-size: .72rem; font-weight: 600; margin-top: .45rem; opacity: .8;}
.am-flow .tok {position: absolute; top: 18px; width: 10px; height: 10px; border-radius: 50%; background: #1D4ED8;
  animation: am-run 7s linear infinite; opacity: 0;}
@media (prefers-reduced-motion: reduce) {.am-flow .tok {animation: none; display: none;}}
.am-flow .tok.t2 {animation-delay: 1.75s;} .am-flow .tok.t3 {animation-delay: 3.5s; background: #D97706;} .am-flow .tok.t4 {animation-delay: 5.25s;}
@keyframes am-run {0% {left: 4%; opacity: 0;} 5% {opacity: 1;} 45% {left: 52%;} 62% {left: 55%;}
  95% {opacity: 1;} 100% {left: 94%; opacity: 0;}}
.am-props {display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: .7rem; max-width: 36rem;}
.am-props div {padding: .7rem .8rem; border-radius: 6px; border: 1px solid #CBD5E1;
  background: #FFFFFF; font-size: .82rem;}
.am-props b {display: block; font-family: "IBM Plex Sans", sans-serif; font-size: 1rem; margin-bottom: .15rem;}
.st-key-am_login {border-radius: 6px; padding: 1.4rem 1.4rem 1rem; margin-top: 2.2rem;
  border: 1px solid #CBD5E1; background: #FFFFFF;}
.st-key-am_login h3 {margin-top: 0 !important;}
@media (max-width: 640px) {.am-hero h1 {font-size: 2.1rem;} .am-props {grid-template-columns: 1fr;}}
</style>
<div class="am-hero">
  <div class="kick">Precision machining · real factory data (4TU)</div>
  <h1>Know before<br>you <span>promise.</span></h1>
  <div class="lead">ApexMill OS mines how your shop floor really works, then checks a new order against it,
  so you promise a delivery date you can keep.</div>
  <div class="am-flow">
    <div class="rail"></div>
    <div class="stn" style="left:4%"><i></i><b>Turning</b></div>
    <div class="stn" style="left:22%"><i></i><b>Milling Q.C.</b></div>
    <div class="stn slow" style="left:52%"><i></i><b>Lapping</b></div>
    <div class="stn" style="left:74%"><i></i><b>Grinding</b></div>
    <div class="stn" style="left:94%"><i></i><b>Packing</b></div>
    <div class="tok"></div><div class="tok t2"></div><div class="tok t3"></div><div class="tok t4"></div>
  </div>
  <div class="am-props">
    <div><b>Mine</b>Discover the real process and its bottlenecks from the event log.</div>
    <div><b>Check</b>Find where orders skip steps or go back for rework.</div>
    <div><b>Promise</b>Know if a new order can be delivered on time before you accept it.</div>
  </div>
</div>
"""

_QUICK = [("fm", ":material/factory:", "Factory manager · overview, delivery check, process mining"),
          ("pm.arun", ":material/engineering:", "Project manager · my work orders")]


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
        st.markdown(_HERO, unsafe_allow_html=True)
    with right, st.container(key="am_login"):
        st.markdown("### Sign in")
        st.caption("Demo: jump straight in as one of the roles.")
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
        with st.expander("All demo accounts (hackathon only)"):
            st.markdown(
                "| Role | Username | Password |\n|---|---|---|\n"
                + "\n".join(f"| {store.ROLES[r]} | `{u}` | `{p}` |" for u, p, _, r, _ in store.DEMO_USERS))


def sidebar(user: dict) -> None:
    from portal import ui
    with st.sidebar:
        unread = len(store.notifications_for(get_con(), user, unread_only=True))
        ui.user_chip(user["full_name"], store.ROLES[user["role"]], unread)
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
