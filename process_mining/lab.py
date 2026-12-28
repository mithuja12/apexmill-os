"""Streamlit helpers shared by the Process Mining pages (Person B): cached data, the sidebar filter panel
(remembered across pages), and cached discovery / conformance results."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd
import streamlit as st

from process_mining import mining as m

SOURCES = {"4tu": "Real factory (4TU, Levy 2014)", "history": "Simulated shop (ground truth)",
           "live": "Live portal projects"}
DEFAULT_SOURCE = "4tu"


def real_available() -> bool:
    from factory import promise_4tu
    return promise_4tu.available()


# --------------------------------------------------------------------------- data

@st.cache_data(show_spinner="Loading the event log...")
def _history():
    return m.history_log()


@st.cache_data(show_spinner="Loading the real 4TU event log...")
def _real():
    return m.real_log()


@st.cache_data(ttl=30, show_spinner="Reading the portal's work updates...")
def _live():
    return m.live_log()


def source_data(source: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    if source == "4tu":
        return _real()
    return _live() if source == "live" else _history()


@st.cache_data(show_spinner=False)
def filtered(source: str, f: m.LogFilter) -> tuple[pd.DataFrame, pd.DataFrame]:
    ev, cases = source_data(source)
    return m.apply_filter(ev, cases, f)


# --------------------------------------------------------------------------- filter panel

def _wkey(name: str, default):
    """Widget key whose value survives switching pages.

    Streamlit treats the same key on another page as a new widget and resets it to the widget's own default
    (for a slider: its minimum). So the value lives in `_pm_store` (updated by on_change=_keep) and is
    written to the widget key on every run, before the widget is created, which Streamlit always honours."""
    store = st.session_state.setdefault("_pm_store", {})
    key = f"pmw_{name}"
    store.setdefault(name, default)
    st.session_state[key] = store[name]
    return key


def _keep(name: str) -> None:
    st.session_state["_pm_store"][name] = st.session_state[f"pmw_{name}"]


def filter_panel() -> tuple[str, m.LogFilter, pd.DataFrame, pd.DataFrame]:
    """Sidebar: event log source and filters. Returns (source, filter, events, cases) after filtering."""
    sb = st.sidebar
    sb.markdown("#### 🔎 Event log & filters")
    # 18 Dec: with the real 4TU log present, only it is offered (the simulated shop and live portal
    # projects are for the slides); without it, the simulated shop is the fallback.
    options = ["4tu"] if real_available() else [k for k in SOURCES if k != "4tu"]
    store = st.session_state.setdefault("_pm_store", {})
    if store.get("source") not in options:
        store["source"] = options[0]
    if len(options) == 1:
        source = options[0]
        sb.caption(f"Event log: {SOURCES[source]}")
    else:
        source = sb.radio("Event log", options, format_func=SOURCES.get, key=_wkey("source", options[0]),
                          on_change=_keep, args=("source",))
    if not real_available():
        sb.caption("Real 4TU log not found: see data/external/README.md.")
    real = source == "4tu"
    ev_all, cases_all = source_data(source)
    if cases_all.empty:
        return source, m.LogFilter(), ev_all, cases_all

    mats = sorted(cases_all["material"].dropna().unique())
    fams = sorted(cases_all["part_family"].dropna().unique())
    with sb.expander("Filters", expanded=False):
        materials, thickness, rush = [], "All", "All"
        if not real:     # the 4TU log has no material, sheet thickness or priority
            materials = st.multiselect("Material", mats, key=_wkey("materials", []), on_change=_keep,
                                       args=("materials",))
        families = st.multiselect("Part type" if real else "Part family", fams,
                                  key=_wkey("families_4tu" if real else "families", []), on_change=_keep,
                                  args=("families_4tu" if real else "families",))
        families = [x for x in families if x in fams]
        if not real:
            thickness = st.selectbox("Sheet thickness", ["All", "thin (<= 1.5 mm)", "thick (> 1.5 mm)"],
                                     key=_wkey("thickness", "All"), on_change=_keep, args=("thickness",))
            rush = st.selectbox("Priority", ["All", "Rush only", "Normal only"], key=_wkey("rush", "All"),
                                on_change=_keep, args=("rush",))
        outcome = st.selectbox("Outcome", ["All", "Late only", "On time only"], key=_wkey("outcome", "All"),
                               on_change=_keep, args=("outcome",))
        coverage = st.slider("Variant coverage", 0.1, 1.0, step=0.05, key=_wkey("coverage", 1.0),
                             on_change=_keep, args=("coverage",),
                             help="Keep only the most frequent variants that together cover this share of "
                                  "cases. Lower values remove rare behaviour (noise) before mining.")
        if st.button("Reset filters", width="stretch"):
            for k in ("materials", "families", "families_4tu", "thickness", "rush", "outcome", "coverage"):
                st.session_state.pop(f"pmw_{k}", None)
                st.session_state["_pm_store"].pop(k, None)
            st.rerun()
    if real:
        sb.caption("Outcome uses the due-date rule: release + P75 lead time of the part type (no due dates "
                   "in the 4TU data).")
    f = m.LogFilter(materials=tuple(materials), families=tuple(families), rush=rush, outcome=outcome,
                    thickness=thickness, variant_coverage=float(coverage))
    ev, cases = filtered(source, f)
    active = f != m.LogFilter()
    sb.caption(f"{'Filtered: ' if active else ''}**{ev['case_id'].nunique()}** of {len(cases_all)} cases · "
               f"{len(ev)} events")
    return source, f, ev, cases


def empty_guard(ev: pd.DataFrame, min_cases: int = 2) -> None:
    if ev.empty or ev["case_id"].nunique() < min_cases:
        st.warning("Not enough cases after filtering. Loosen the filters in the sidebar.")
        st.stop()


# --------------------------------------------------------------------------- cached mining

@st.cache_resource(show_spinner="Discovering the process model...", max_entries=64)
def model(source: str, f: m.LogFilter, algorithm: str, params: tuple) -> m.Model:
    ev, _ = filtered(source, f)
    return m.discover(ev, algorithm, dict(params))


@st.cache_data(show_spinner="Scoring the model (token-based replay)...", max_entries=64)
def quality(source: str, f: m.LogFilter, algorithm: str, params: tuple) -> dict:
    ev, _ = filtered(source, f)
    return m.quality(ev, model(source, f, algorithm, params))


@st.cache_data(show_spinner="Running every algorithm...")
def comparison(source: str, f: m.LogFilter) -> pd.DataFrame:
    ev, _ = filtered(source, f)
    return m.compare_algorithms(ev)


@st.cache_data(show_spinner="Sweeping the parameter...")
def sweep(source: str, f: m.LogFilter, algorithm: str) -> pd.DataFrame:
    ev, _ = filtered(source, f)
    return m.noise_sweep(ev) if algorithm == "inductive" else m.dependency_sweep(ev)


@st.cache_resource(show_spinner=False)
def reference() -> m.Model:
    return m.reference_model()


@st.cache_data(show_spinner="Aligning every case with the model (A* search)...", max_entries=32)
def alignments(source: str, f: m.LogFilter, against: str, params: tuple) -> pd.DataFrame:
    # Alignments on the full 4TU log take minutes, so the result is also kept on disk (git-ignored
    # .cache/): computed once, then instant after every restart. The key covers the source file's size and
    # date, the filter, the model and its parameters.
    path = _align_path(source, f, against, params)
    if path.exists():
        try:
            return pd.read_pickle(path)
        except Exception:      # unreadable cache file: compute again
            pass
    ev, _ = filtered(source, f)
    mod = reference() if against == "reference" else model(source, f, against, params)
    diag = m.alignment_diagnostics(ev, mod)
    if source != "live":       # live portal data changes, so it is never kept on disk
        try:
            _CACHE.mkdir(exist_ok=True)
            diag.to_pickle(path)
        except OSError:
            pass
    return diag


_CACHE = Path(__file__).resolve().parents[1] / ".cache"


def _align_path(source: str, f: m.LogFilter, against: str, params: tuple) -> Path:
    src = Path(__file__).resolve().parents[1] / "data" / "external" / "Production_Data.csv"
    stamp = f"{src.stat().st_size}-{int(src.stat().st_mtime)}" if source == "4tu" and src.exists() else ""
    key = hashlib.sha1(repr((source, stamp, f, against, params)).encode()).hexdigest()[:16]
    return _CACHE / f"alignments_{key}.pkl"


def alignments_saved(source: str, f: m.LogFilter, against: str, params: tuple) -> bool:
    """True when this alignment result is already on disk (so the page can show it instantly)."""
    return _align_path(source, f, against, params).exists()


@st.cache_data(show_spinner="Replaying tokens...", max_entries=32)
def token_replay(source: str, f: m.LogFilter, against: str, params: tuple) -> pd.DataFrame:
    ev, _ = filtered(source, f)
    mod = reference() if against == "reference" else model(source, f, against, params)
    return m.token_replay_diagnostics(ev, mod)


@st.cache_data(show_spinner="Learning the temporal profile...", max_entries=16)
def timing(source: str, f: m.LogFilter, zeta: float) -> pd.DataFrame:
    ev, _ = filtered(source, f)
    return m.timing_deviations(ev, zeta)


def params_tuple(d: dict) -> tuple:
    return tuple(sorted(d.items()))
