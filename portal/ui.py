"""Shared look and feel for every page: CSS and the building blocks.

Manager pages use `header`, `answer` (the main answer in plain words), `figures` (key numbers in one row) and
`bars` (labelled bars). The pieces below serve the analysts' process-mining pages, which are not in the menu:

- `journey(step)`: the 5-step process-mining rail at the top of every mining page. Each page records its
  headline result with `finding(...)`, and the rail shows those results, so the analysis builds up as you go.
- `finding(...)`: a "What the data says" callout, one computed sentence per page.
- `factory_line(...)`: the shop floor drawn as a production line, with live work-in-progress per stage.
"""
from __future__ import annotations

import html

import streamlit as st

TEAL = "#1F5F99"   # name kept for callers; the blue action colour
AMBER = "#C77700"
RED = "#B3261E"
SLATE = "#1B2B3A"
BORDER = "#C3D3E0"
MONO = "'IBM Plex Mono', monospace"

_CSS = """
<style>
.block-container {padding-top: 2rem; padding-bottom: 4rem; max-width: 1440px;}
h1, h2, h3 {letter-spacing: -0.01em;}
h3 {margin-top: 0.6rem !important;}

/* ---------- page header: title and one line of context ---------- */
.am-header {margin-bottom: 1.4rem;}
.am-header h1 {font-size: 1.9rem; font-weight: 600; margin: 0; padding: 0; line-height: 1.2;}
.am-header p {margin: 0.35rem 0 0 0; color: #44586A; font-size: 1.05rem; max-width: 44rem;}
[data-testid="stMain"] h3 {font-size: 1.3rem; font-weight: 600;}
[data-testid="stCaptionContainer"] p {font-size: 0.92rem; color: #44586A;}
[data-testid="stCaptionContainer"] {opacity: 1; color: #44586A;}

/* ---------- metrics ---------- */
div[data-testid="stMetricLabel"] p {font-size: 0.95rem; color: #44586A; white-space: normal; line-height: 1.3;}
div[data-testid="stMetricValue"] {font-variant-numeric: tabular-nums;}

/* ---------- sidebar: large, easy targets; the open page is white with a blue edge ---------- */
[data-testid="stSidebarHeader"] img {height: 2.4rem; max-width: 100%;}
[data-testid="stSidebarNavLink"] {min-height: 2.6rem; padding-left: 0.7rem; border-left: 4px solid transparent;}
[data-testid="stSidebarNavLink"] span {font-size: 1rem;}
[data-testid="stSidebarNavLink"]:hover {background: #C7DEF0;}
[data-testid="stSidebarNavLink"][aria-current="page"] {background: #FFFFFF; border-left-color: #1F5F99;}
[data-testid="stNavSectionHeader"] {font-size: 0.92rem; color: #3B566F;}
.am-user {font-weight: 600; font-size: 0.98rem;}
.am-user span {display: block; font-weight: 400; font-size: 0.9rem; color: #3B566F;}

/* ---------- keyboard focus is always visible ---------- */
a:focus-visible, button:focus-visible {outline: 3px solid #1F5F99 !important; outline-offset: 2px;}

/* ---------- the main answer on a page: one sentence, then the facts ---------- */
.am-answer {border-left: 6px solid #5B7083; background: #F2F7FB; padding: 1.1rem 1.4rem; margin-bottom: 1.2rem;}
.am-answer h2 {font-size: 1.55rem; font-weight: 600; margin: 0; padding: 0; line-height: 1.25;}
.am-answer p {font-size: 1.08rem; margin: 0.45rem 0 0; line-height: 1.5; max-width: 48rem;}
.am-answer.amber {border-left-color: #C77700; background: #FFF6E5;}
.am-answer.red {border-left-color: #B3261E; background: #FDF0EF;}
.am-answer.green {border-left-color: #2E7D4F; background: #EEF7F1;}

/* ---------- key figures in one row ---------- */
.am-figs {display: flex; flex-wrap: wrap; gap: 0.9rem 3rem; margin: 0 0 1.4rem;}
.am-figs div {font-size: 1rem; color: #44586A;}
.am-figs b {display: block; font-size: 1.9rem; font-weight: 600; line-height: 1.2; color: #1B2B3A;
  font-variant-numeric: tabular-nums;}
.am-figs b.red {color: #B3261E;}

/* ---------- labelled bars: name, bar, value ---------- */
.am-bars {display: grid; grid-template-columns: minmax(7rem, 13rem) 1fr auto; gap: 0.6rem 0.9rem; align-items: center;
  margin: 0.4rem 0 0.8rem; font-size: 1rem;}
.am-bars .t {background: #E8F0F6; height: 1.15rem;}
.am-bars .t i {display: block; height: 100%; background: #6FA3CC;}
.am-bars .v {font-variant-numeric: tabular-nums; white-space: nowrap;}
.am-bars .hi {font-weight: 600;} .am-bars .t.hi i {background: #C77700;}

/* ---------- "What the data says" ---------- */
.am-finding {display: flex; gap: 0.9rem; align-items: flex-start; padding: 0.85rem 1.1rem; border-radius: 4px;
  margin: 0.2rem 0 1rem 0; border: 1px solid #F59E0B; background: #FFFBEB;}
.am-finding .ic {font-size: 1.35rem; line-height: 1.2;}
.am-finding .lbl {font-size: 0.68rem; font-weight: 700; letter-spacing: 0.09em; text-transform: uppercase;
  color: #92400E;}
.am-finding .hl {font-family: "IBM Plex Sans", sans-serif; font-size: 1.12rem; font-weight: 600; line-height: 1.3;}
.am-finding .dt {font-size: 0.86rem; opacity: 0.78; margin-top: 0.15rem;}

/* ---------- process-mining journey rail ---------- */
.st-key-am_journey {margin-bottom: 0.4rem;}
.st-key-am_journey [data-testid="stHorizontalBlock"] {gap: 0.55rem;}
[class*="st-key-am_jstep_"] {position: relative; border-radius: 4px; padding: 0.55rem 0.7rem 0.6rem;
  border: 1px solid #C3D3E0; background: #FFFFFF; height: 100%;
  transition: border-color .15s ease, background .15s ease;}
[class*="st-key-am_jstep_"]:hover {border-color: #1F5F99;}
[class*="st-key-am_jstep_"][class*="_on"] {border: 1.5px solid #1F5F99; background: #EFF6FF;}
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
.am-st.busy .dot {background: #1F5F99;}
.am-st.hot .dot {background: #d97706;}
.am-st.neck .dot {background: #c2410c; box-shadow: 0 0 0 0 rgba(194,65,12,0.55); animation: am-pulse 1.8s infinite;}
.am-st.neck .n {color: #c2410c;}
.am-st .flag {display: inline-block; margin-top: 0.15rem; font-size: 0.6rem; font-weight: 700; letter-spacing: .06em;
  text-transform: uppercase; color: #fff; background: #c2410c; padding: 0.05rem 0.35rem; border-radius: 5px;}
@keyframes am-pulse {0% {box-shadow: 0 0 0 0 rgba(194,65,12,0.55);} 70% {box-shadow: 0 0 0 10px rgba(194,65,12,0);}
  100% {box-shadow: 0 0 0 0 rgba(194,65,12,0);}}

/* ---------- navigation cards ---------- */
[class*="st-key-am_card_"] {border-radius: 4px; padding: 0.8rem 0.95rem; height: 100%;
  border: 1px solid #C3D3E0; background: #FFFFFF;}
[class*="st-key-am_card_"]:hover {border-color: #1F5F99;}
[class*="st-key-am_card_"] [data-testid="stPageLink"] p {font-weight: 700;}
.am-cd {font-size: 0.82rem; opacity: 0.72; margin-top: -0.2rem;}

/* ---------- panel title inside a bordered container ---------- */
.am-ph {font-size: 1.3rem; font-weight: 600; margin: 0 0 0.3rem;}

/* ---------- Overview: help a late order ---------- */
.am-brief .hl {font-size: 1.12rem; font-weight: 600; margin: 0.15rem 0 0.4rem;}
.am-brief ul {margin: 0.2rem 0 0.6rem; padding-left: 1.2rem; font-size: 1rem; line-height: 1.55;}
.am-fix {border: 1px solid #C3D3E0; border-radius: 4px; padding: 0.7rem 0.9rem; margin-bottom: 0.6rem; font-size: 1rem;}
.am-fix.best {border: 2px solid #2E7D4F;}
.am-fix b {display: block;}
.am-fix .s {font-size: 0.95rem; color: #44586A; margin-top: 0.15rem;}

@media (max-width: 640px) {.block-container {padding-top: 4.2rem;} .am-header h1 {font-size: 1.6rem;}
  .am-bars {grid-template-columns: minmax(6rem, 9rem) 1fr auto;} .am-st {flex-basis: 25%; min-width: 0;}}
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


def user_chip(full_name: str, role: str) -> None:
    second = f"<span>{html.escape(role)}</span>" if role.lower() not in full_name.lower() else ""
    st.markdown(f'<div class="am-user">{html.escape(full_name)}{second}</div>', unsafe_allow_html=True)


def header(title: str, subtitle: str = "", badge: str = "") -> None:
    """Page title and one line of context. `badge` is accepted for older callers and not shown."""
    s = f"<p>{subtitle}</p>" if subtitle else ""
    st.markdown(f'<div class="am-header"><h1>{title}</h1>{s}</div>', unsafe_allow_html=True)


def answer(headline: str, text: str = "", tone: str = "") -> None:
    """The page's main answer in plain words. tone: '', 'amber', 'red' or 'green'."""
    p = f"<p>{html.escape(text)}</p>" if text else ""
    st.markdown(f'<div class="am-answer {tone}"><h2>{html.escape(headline)}</h2>{p}</div>', unsafe_allow_html=True)


def figures(items: list[tuple]) -> None:
    """Key figures in one row: (value, what it means) or (value, what it means, 'red')."""
    st.markdown('<div class="am-figs">' + "".join(
        f'<div><b class="{rest[0] if rest else ""}">{html.escape(str(v))}</b>{html.escape(label)}</div>'
        for v, label, *rest in items) + "</div>", unsafe_allow_html=True)


def bars(values, fmt="{:.1f}", highlight: str | None = None) -> None:
    """Horizontal bars with full names and written values (no axis to read). values: a Series or dict."""
    items = list(values.items())
    top = max((float(v) for _, v in items), default=0) or 1
    out = []
    for name, v in items:
        hi = " hi" if name == highlight else ""
        out.append(f'<div class="n{hi}">{html.escape(str(name))}</div>'
                   f'<div class="t{hi}"><i style="width:{100 * float(v) / top:.1f}%"></i></div>'
                   f'<div class="v{hi}">{html.escape(fmt.format(v))}</div>')
    st.markdown(f'<div class="am-bars">{"".join(out)}</div>', unsafe_allow_html=True)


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
