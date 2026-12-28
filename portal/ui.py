"""Shared look and feel for every page: CSS, page headers, KPI rows, explainer boxes, and the three signature
pieces of the ApexMill UI:

- `journey(step)`: the 5-step process-mining rail at the top of every mining page. Each page records its
  headline result with `finding(...)`, and the rail shows those results, so the analysis builds up as you go.
- `finding(...)`: a "What the data says" callout, one computed sentence per page.
- `factory_line(...)`: the shop floor drawn as a production line, with live work-in-progress per stage.
"""
from __future__ import annotations

import html

import streamlit as st

TEAL = "#1D4ED8"   # name kept for callers; now the cobalt action colour
AMBER = "#D97706"
RED = "#DC2626"
SLATE = "#0F172A"
BORDER = "#CBD5E1"
MONO = "'IBM Plex Mono', monospace"

_CSS = """
<style>
.block-container {padding-top: 2rem; padding-bottom: 4rem; max-width: 1440px;}
h1, h2, h3 {letter-spacing: -0.01em;}
h3 {margin-top: 0.6rem !important;}

/* ---------- page header: flat title, section label, one line of context ---------- */
.am-header {padding: 0 0 0.9rem; margin-bottom: 1.1rem; border-bottom: 1px solid #CBD5E1;}
.am-header h1 {font-size: 1.65rem; font-weight: 600; margin: 0; padding: 0; line-height: 1.2;}
.am-header p {margin: 0.3rem 0 0 0; color: #475569; font-size: 0.95rem; max-width: 70rem;}
.am-badge {font-size: 0.72rem; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase;
  color: #475569; margin-bottom: 0.3rem;}
.am-mono {font-family: 'IBM Plex Mono', monospace; font-variant-numeric: tabular-nums;}

/* ---------- metric cards ---------- */
div[data-testid="stMetric"] {background: #FFFFFF; border-radius: 6px; padding: 0.8rem 1rem;}
div[data-testid="stMetricLabel"] p {font-size: 0.82rem; color: #475569; font-weight: 500; white-space: normal;
  line-height: 1.25;}
div[data-testid="stMetricLabel"] {min-height: 1.9em;}
[data-testid="stSidebarHeader"] img {height: 2.4rem; max-width: 100%;}
div[data-testid="stMetricValue"] {font-family: 'IBM Plex Mono', monospace; font-variant-numeric: tabular-nums;}

/* ---------- tabs ---------- */
button[data-baseweb="tab"] p {font-weight: 600;}

/* ---------- graphviz charts on a soft card ---------- */
div[data-testid="stGraphVizChart"] {background: #FFFFFF; border-radius: 6px; padding: 0.5rem;
  border: 1px solid #CBD5E1;}

/* ---------- sidebar user chip ---------- */
.am-user {display: flex; align-items: center; gap: 0.6rem; padding: 0.55rem 0.7rem; border-radius: 10px;
  background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.08);}
.am-user .av {width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center;
  background: #1D4ED8; color: #fff; font-weight: 600; font-size: 0.8rem;}
.am-user .who {font-weight: 600; font-size: 0.88rem; line-height: 1.15;}
.am-user .role {font-size: 0.72rem; opacity: 0.65;}
.am-pill {display: inline-block; font-size: 0.7rem; font-weight: 700; padding: 0.05rem 0.45rem;
  border-radius: 999px; background: #d97706; color: #fff; margin-left: 0.3rem;}

/* ---------- "What the data says" ---------- */
.am-finding {display: flex; gap: 0.9rem; align-items: flex-start; padding: 0.85rem 1.1rem; border-radius: 6px;
  margin: 0.2rem 0 1rem 0; border: 1px solid #F59E0B; background: #FFFBEB;}
.am-finding .ic {font-size: 1.35rem; line-height: 1.2;}
.am-finding .lbl {font-size: 0.68rem; font-weight: 700; letter-spacing: 0.09em; text-transform: uppercase;
  color: #92400E;}
.am-finding .hl {font-family: "IBM Plex Sans", sans-serif; font-size: 1.12rem; font-weight: 600; line-height: 1.3;}
.am-finding .dt {font-size: 0.86rem; opacity: 0.78; margin-top: 0.15rem;}

/* ---------- process-mining journey rail ---------- */
.st-key-am_journey {margin-bottom: 0.4rem;}
.st-key-am_journey [data-testid="stHorizontalBlock"] {gap: 0.55rem;}
[class*="st-key-am_jstep_"] {position: relative; border-radius: 6px; padding: 0.55rem 0.7rem 0.6rem;
  border: 1px solid #CBD5E1; background: #FFFFFF; height: 100%;
  transition: border-color .15s ease, background .15s ease;}
[class*="st-key-am_jstep_"]:hover {border-color: #1D4ED8;}
[class*="st-key-am_jstep_"][class*="_on"] {border: 1.5px solid #1D4ED8; background: #EFF6FF;}
[class*="st-key-am_jstep_"][class*="_done"] {border-color: #93C5FD;}
[class*="st-key-am_jstep_"] [data-testid="stPageLink"] a {padding: 0 !important; background: none !important;}
[class*="st-key-am_jstep_"] [data-testid="stPageLink"] p {font-weight: 700; font-size: 0.95rem;}
.am-jq {font-size: 0.76rem; opacity: 0.7; margin: -0.1rem 0 0.35rem 0;}
.am-jnum {position: absolute; top: 0.55rem; right: 0.7rem; font-family: "IBM Plex Mono", monospace;
  font-size: 0.7rem; opacity: 0.55;}
.am-jres {font-size: 0.78rem; font-weight: 600; padding: 0.2rem 0.5rem; border-radius: 7px; line-height: 1.3;
  background: #EFF6FF; color: #1E3A8A;}
.am-jres.empty {background: transparent; border: 1px dashed rgba(127,127,127,0.35); font-weight: 500; opacity: 0.6;}

/* ---------- factory line ---------- */
.am-line {display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); margin: 0.3rem 0 0.4rem 0;}
@media (max-width: 1100px) {.am-line {grid-template-columns: repeat(6, minmax(0, 1fr)); row-gap: 0.4rem;}}
.am-st {position: relative; min-width: 0; padding: 0.55rem 0.25rem 0.5rem; text-align: center;}
.am-st::before {content: ""; position: absolute; top: 1.35rem; left: 0; right: 0; height: 3px;
  background: rgba(127,127,127,0.25);}
.am-st:first-child::before {left: 50%;} .am-st:last-child::before {right: 50%;}
.am-st .dot {position: relative; z-index: 1; width: 1.65rem; height: 1.65rem; margin: 0 auto; border-radius: 50%;
  display: grid; place-items: center; font-size: 0.72rem; font-weight: 700; color: #fff;
  background: #64748b; border: 3px solid rgba(127,127,127,0.15);}
.am-st .nm {font-size: 0.72rem; margin-top: 0.35rem; line-height: 1.2; opacity: 0.85;}
.am-st .n {font-family: "IBM Plex Mono", monospace; font-size: 1.05rem; font-weight: 700; margin-top: 0.1rem;}
.am-st.idle .dot {background: rgba(127,127,127,0.35);} .am-st.idle .n {opacity: 0.35;}
.am-st.busy .dot {background: #1D4ED8;}
.am-st.hot .dot {background: #d97706;}
.am-st.neck .dot {background: #c2410c; box-shadow: 0 0 0 0 rgba(194,65,12,0.55); animation: am-pulse 1.8s infinite;}
.am-st.neck .n {color: #c2410c;}
.am-st .flag {display: inline-block; margin-top: 0.15rem; font-size: 0.6rem; font-weight: 700; letter-spacing: .06em;
  text-transform: uppercase; color: #fff; background: #c2410c; padding: 0.05rem 0.35rem; border-radius: 5px;}
@keyframes am-pulse {0% {box-shadow: 0 0 0 0 rgba(194,65,12,0.55);} 70% {box-shadow: 0 0 0 10px rgba(194,65,12,0);}
  100% {box-shadow: 0 0 0 0 rgba(194,65,12,0);}}

/* ---------- navigation cards ---------- */
[class*="st-key-am_card_"] {border-radius: 6px; padding: 0.8rem 0.95rem; height: 100%;
  border: 1px solid #CBD5E1; background: #FFFFFF;}
[class*="st-key-am_card_"]:hover {border-color: #1D4ED8;}
[class*="st-key-am_card_"] [data-testid="stPageLink"] p {font-weight: 700;}
.am-cd {font-size: 0.82rem; opacity: 0.72; margin-top: -0.2rem;}

/* ---------- Overview: stat cards ---------- */
.am-stats {display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 1rem; margin-bottom: 1.2rem;}
.am-stat {background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; padding: 1rem 1.2rem;}
.am-stat .l {font-size: 0.82rem; font-weight: 500; color: #475569;}
.am-stat .v {display: flex; align-items: baseline; gap: 0.5rem; margin-top: 0.45rem;}
.am-stat .v b {font-family: 'IBM Plex Mono', monospace; font-variant-numeric: tabular-nums; font-size: 2rem;
  font-weight: 600; line-height: 1.1;}
.am-stat .v b.word {font-family: 'IBM Plex Sans', sans-serif; font-size: 1.7rem;}
.am-stat .v span {font-size: 0.88rem; color: #475569;}
.am-stat .n {font-size: 0.76rem; color: #475569; margin-top: 0.4rem;}
.am-stat .red {color: #B91C1C;} .am-stat .amber {color: #B45309;}

/* ---------- Overview: process flow strip ---------- */
.am-panel {background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; margin-bottom: 1.2rem;}
.am-panel .hd {display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 0.5rem;
  padding: 0.85rem 1.2rem; border-bottom: 1px solid #E2E8F0;}
.am-panel .hd h3 {margin: 0 !important; padding: 0; font-size: 1rem; font-weight: 600;}
.am-legend {display: flex; gap: 0.9rem; font-size: 0.76rem; color: #475569;}
.am-legend i {display: inline-block; width: 11px; height: 11px; border-radius: 2px; margin-right: 0.35rem;
  vertical-align: -1px;}
.am-flowbody {padding: 1.4rem 1.2rem 1rem; overflow-x: auto; background-color: #FFFFFF;
  background-image: radial-gradient(#E2E8F0 1px, transparent 1px); background-size: 16px 16px;}
.am-route {display: flex; align-items: center; min-width: 940px;}
.am-node {flex: 1 1 0; min-width: 0; background: #FFFFFF; border: 1px solid #94A3B8; border-radius: 4px;
  padding: 0.55rem 0.65rem;}
.am-node b {display: block; font-size: 0.8rem; font-weight: 600; line-height: 1.2;}
.am-node .m {font-family: 'IBM Plex Mono', monospace; font-size: 0.72rem; color: #475569; margin-top: 0.3rem;
  line-height: 1.35;}
.am-node.neck {border: 2px solid #D97706; background: #FFFBEB;} .am-node.neck .m {color: #92400E;}
.am-node.rw {border: 2px solid #DC2626; background: #FEF2F2;} .am-node.rw .m {color: #991B1B;}
.am-edge {width: 46px; flex: 0 0 46px; text-align: center;}
.am-edge span {font-family: 'IBM Plex Mono', monospace; font-size: 0.7rem; color: #334155;}
.am-edge div {border-top-style: solid; border-top-color: #64748B;}
.am-loops {display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0.75rem; margin-top: 1.1rem;
  min-width: 940px;}
.am-loop {background: #FFFFFF; border: 1px dashed #B45309; border-radius: 4px; padding: 0.55rem 0.75rem;}
.am-loop b {font-family: 'IBM Plex Mono', monospace; font-size: 1.1rem; color: #92400E;}
.am-loop div {font-size: 0.76rem; color: #334155;}
.am-flownote {font-size: 0.76rem; color: #475569; margin-top: 0.9rem;}

/* ---------- panel title inside a bordered container ---------- */
.am-ph {font-size: 1rem; font-weight: 600; margin: 0 0 0.4rem;}

/* ---------- Overview: rescue brief ---------- */
.am-brief .who {font-family: 'IBM Plex Mono', monospace; font-size: 0.82rem; color: #475569;}
.am-brief .hl {font-size: 1.05rem; font-weight: 600; margin: 0.15rem 0 0.7rem;}
.am-brief .cap {font-size: 0.7rem; font-weight: 600; letter-spacing: .06em; text-transform: uppercase;
  color: #475569; margin-top: 0.6rem;}
.am-brief ul {margin: 0.35rem 0 0.4rem; padding-left: 1.1rem; font-size: 0.86rem; line-height: 1.55;}
.am-fix {border: 1px solid #CBD5E1; border-radius: 4px; padding: 0.6rem 0.8rem; margin-top: 0.5rem;}
.am-fix.best {border-color: #86EFAC; background: #F0FDF4;}
.am-fix .r {display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 0.2rem 0.5rem;}
.am-fix .r b {font-size: 0.9rem;} .am-fix .r span {font-family: 'IBM Plex Mono', monospace; font-size: 0.9rem;}
.am-fix.best .r span, .am-fix.best .s {color: #166534;}
.am-fix .s {font-size: 0.76rem; color: #475569; margin-top: 0.2rem;}

@media (max-width: 640px) {.am-header h1 {font-size: 1.4rem;} .am-st {flex-basis: 25%; min-width: 0;}}
</style>
"""


def inject_css() -> None:
    st.markdown(_CSS, unsafe_allow_html=True)


_ASSETS = __import__("pathlib").Path(__file__).resolve().parent / "assets"


def brand() -> None:
    """Logo at the top of the sidebar (above the page menu); the small mark shows when it is collapsed."""
    st.logo(str(_ASSETS / "logo.svg"), size="large", icon_image=str(_ASSETS / "mark.svg"))


def inr(x: float) -> str:
    """Compact Indian-style money: ₹4.2 L (lakh), ₹1.3 Cr (crore)."""
    if x >= 1e7:
        return f"₹{x / 1e7:.1f} Cr"
    if x >= 1e5:
        return f"₹{x / 1e5:.1f} L"
    return f"₹{x:,.0f}"


def user_chip(full_name: str, role: str, unread: int = 0) -> None:
    initials = "".join(w[0] for w in full_name.replace("(", " ").split()[:2]).upper()
    pill = f'<span class="am-pill">{unread}</span>' if unread else ""
    st.markdown(f'<div class="am-user"><div class="av">{html.escape(initials)}</div><div>'
                f'<div class="who">{html.escape(full_name)}{pill}</div><div class="role">{html.escape(role)}</div>'
                f'</div></div>', unsafe_allow_html=True)


def header(title: str, subtitle: str = "", badge: str = "") -> None:
    b = f'<div class="am-badge">{badge}</div>' if badge else ""
    s = f"<p>{subtitle}</p>" if subtitle else ""
    st.markdown(f'<div class="am-header">{b}<h1>{title}</h1>{s}</div>', unsafe_allow_html=True)


def kpis(items: list[tuple], columns: int | None = None) -> None:
    """items: (label, value) or (label, value, help) or (label, value, help, delta)."""
    n = columns or len(items)
    for i, item in enumerate(items):
        if i % n == 0:
            cols = st.columns(n)
        col = cols[i % n]
        label, value, *rest = item
        col.metric(label, value, help=rest[0] if rest else None, delta=rest[1] if len(rest) > 1 else None,
                   border=True)


def explain(title: str, body: str, expanded: bool = False) -> None:
    """A 'How it works' box for the process-mining concepts on a page."""
    with st.expander(f"📘 {title}", expanded=expanded):
        st.markdown(body)


def pct(x) -> str:
    return "–" if x is None else f"{x:.0%}"


# --------------------------------------------------------------------------- process-mining journey

JOURNEY = [
    # key, page, title, question, icon
    ("log", "portal/views/mining_log.py", "Event log", "What happened?", ":material/table_rows:"),
    ("discover", "portal/views/mining_discovery.py", "Discover", "What is the real process?", ":material/explore:"),
    ("conform", "portal/views/mining_conformance.py", "Conform", "Does it follow the SOP?", ":material/rule:"),
    ("perform", "portal/views/mining_performance.py", "Perform", "Where is the time lost?", ":material/speed:"),
    ("cause", "portal/views/mining_resources.py", "Root cause", "Who, and why late?", ":material/hub:"),
]


def _findings() -> dict:
    return st.session_state.setdefault("_am_findings", {})


# Steps shown in the app (18 Dec): Event log, Perform and Root cause moved to the slides; their pages
# are no longer in the sidebar, so the rail shows only the two that are.
RAIL_STEPS = ("discover", "conform")


def journey(current: str) -> None:
    """The step rail: where you are in the analysis, and what each step has found so far."""
    found = _findings()
    steps = [j for j in JOURNEY if j[0] in RAIL_STEPS or j[0] == current]
    with st.container(key="am_journey"):
        cols = st.columns(len(steps))
        for i, (col, (key, page, title, question, icon)) in enumerate(zip(cols, steps), start=1):
            state = "on" if key == current else ("done" if key in found else "todo")
            with col.container(key=f"am_jstep_{key}_{state}"):
                st.markdown(f'<div class="am-jnum">0{i}</div>', unsafe_allow_html=True)
                try:
                    st.page_link(page, label=title, icon=icon)
                except st.errors.StreamlitAPIException:   # page not registered (run outside app.py)
                    st.markdown(f"**{title}**")
                res = found.get(key)
                chip = (f'<div class="am-jres">{html.escape(res)}</div>' if res else
                        '<div class="am-jres empty">Not explored yet</div>')
                st.markdown(f'<div class="am-jq">{question}</div>{chip}', unsafe_allow_html=True)


def finding(step: str, headline: str, detail: str = "", short: str | None = None, icon: str = "💡") -> None:
    """Show the page's headline result and remember a short version of it for the journey rail."""
    _findings()[step] = short or headline
    d = f'<div class="dt">{detail}</div>' if detail else ""
    st.markdown(f'<div class="am-finding"><div class="ic">{icon}</div><div><div class="lbl">What the data says'
                f'</div><div class="hl">{headline}</div>{d}</div></div>', unsafe_allow_html=True)


class MiningPage:
    """Reserves the top of a mining page for the journey rail and the finding. The page computes its headline
    result further down and calls `finding(...)`, which fills both slots, so the rail already shows this
    page's own result."""

    def __init__(self, step: str):
        self.step = step
        self._rail = st.empty()
        self._finding = st.empty()

    def finding(self, headline: str, detail: str = "", short: str | None = None, icon: str = "💡") -> None:
        with self._finding.container():
            finding(self.step, headline, detail, short, icon)
        with self._rail.container():
            journey(self.step)


# --------------------------------------------------------------------------- factory line

def factory_line(stages: list[str], load: dict[str, int]) -> None:
    """Every stage in route order as a station on a line; the dot colour shows how much work is waiting."""
    peak = max(load.values(), default=0)
    parts = []
    for i, s in enumerate(stages, start=1):
        n = int(load.get(s, 0))
        cls = "idle" if n == 0 else ("neck" if n == peak and peak > 1 else ("hot" if n >= max(2, peak * 0.6)
                                                                           else "busy"))
        flag = '<div class="flag">Bottleneck</div>' if cls == "neck" else ""
        parts.append(f'<div class="am-st {cls}" title="{html.escape(s)}: {n} open project(s)">'
                     f'<div class="dot">{i}</div><div class="nm">{html.escape(s)}</div><div class="n">{n}</div>'
                     f'{flag}</div>')
    st.markdown(f'<div class="am-line">{"".join(parts)}</div>', unsafe_allow_html=True)


def nav_cards(cards: list[tuple[str, str, str, str]], columns: int = 4) -> None:
    """cards: (page path, title, one-line description, material icon)."""
    cols = st.columns(columns)
    for i, (page, title, desc, icon) in enumerate(cards):
        with cols[i % columns].container(key=f"am_card_{i}"):
            try:
                st.page_link(page, label=title, icon=icon)
            except st.errors.StreamlitAPIException:
                st.markdown(f"**{title}**")
            st.markdown(f'<div class="am-cd">{desc}</div>', unsafe_allow_html=True)
