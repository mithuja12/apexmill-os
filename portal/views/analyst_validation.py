"""Validation and backtest (analysts' section, Person A). Reads the saved results in benchmark_results/:
the discovered simulation against real lead times, and the backtest of delivery promises on real March orders."""
import json
from pathlib import Path

import pandas as pd
import streamlit as st

from portal import auth, ui

auth.require_role("factory_manager")
ui.header("Validation and backtest", "How far the factory model can be trusted, tested on real orders it never saw.",
          "For analysts")
OUT = Path(__file__).resolve().parents[2] / "benchmark_results"


def _json(name):
    p = OUT / name
    return json.loads(p.read_text()) if p.exists() else None


v, bt = _json("4tu_sim_validation.json"), _json("4tu_backtest.json")

st.subheader("1. Simulated vs real lead times")
if v:
    ui.kpis([("Test orders (March)", v["test_cases"]),
             ("Median lead time", f"{v['sim_median_h']:.0f} h vs {v['real_median_h']:.0f} h", "Simulated vs real."),
             ("Rank correlation", f"{v['spearman_rank']:.2f}", "Spearman: does the model order orders correctly?"),
             ("Delay factor", f"{v['delay_factor']:g}", "The one calibrated parameter, fitted on Jan–Feb.")])
    per = OUT / "4tu_sim_validation.csv"
    if per.exists():
        st.dataframe(pd.read_csv(per).head(8), hide_index=True, width="stretch")
    st.caption("The model (routes, machine counts, work and waiting times) is discovered from the Jan–Feb log and "
               "tested on March orders. Good enough to rank risk and compare options, not to promise an exact day.")
else:
    st.info("Run `python -m process_mining.discover_sim` to create the validation results.")

st.subheader("2. Backtest: would the promises have been kept?")
if bt:
    t = pd.DataFrame({
        "Promise method": ["Usual (standard lead time)", "ApexMill (85%-safe date)", "Simple cautious rule (P85)"],
        "Broken promises": [bt["usual_late"], bt["apexmill_late"], bt["static_p85_late"]],
        "Kept (fully finished orders)": [f"{1 - bt['usual_late_observed'] / bt['fully_observed']:.0%}",
                                         f"{bt['apexmill_kept_rate_observed']:.0%}",
                                         f"{1 - bt['static_p85_late_observed'] / bt['fully_observed']:.0%}"],
        "Quoted later than usual (median days)": ["0", f"{bt['median_extra_days_quoted']:g}",
                                                  f"{bt['static_p85_median_extra_days']:g}"]})
    st.dataframe(t, hide_index=True, width="stretch")
    st.caption(f"{bt['orders']} real March orders; {bt['maybe_unfinished']} may not have finished when the log "
               "ends and count as late only when certainly late. Quoting at 85% confidence cuts broken promises; "
               "a simple percentile rule does as well, so the model's extra value is seeing today's workload, the "
               "orders a new one would delay, and testing fixes.")
else:
    st.info("Run `python -m factory.backtest_4tu` to create the backtest results.")
