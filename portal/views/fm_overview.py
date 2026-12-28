"""Factory manager Overview (landing page) on the REAL 4TU job shop, in plain words: the bottleneck, the orders
likely to be late, and Find a fix. No process-mining terms or diagrams here."""
import pandas as pd
import streamlit as st

from factory import promise_4tu as p4
from factory.promise_4tu_view import open_orders
from portal import auth, ui
from process_mining import benchmark as bm

auth.require_role("factory_manager")

# The usual order of the main stations.
ROUTE = ["Turning & Milling", "Turning & Milling Q.C.", "Laser Marking", "Lapping", "Round Grinding",
         "Final Inspection Q.C.", "Packing"]

if not p4.available():
    ui.header("Overview")
    st.warning("The factory's records are missing. Put Production_Data.csv in data/external/ (see its README).")
    st.stop()


@st.cache_data
def _stations() -> pd.DataFrame:
    return bm.stage_stats_generic(p4.log())


today = p4.today()
ui.header("Overview", f"What needs your attention today, {today.day} {today:%B %Y}.")

real = open_orders()
c = p4.cases()
finished = c[~c.index.isin(p4.open_ids())]          # every order closed by today
at_risk = real[real["Late risk"] >= 50]
overdue = int((pd.to_datetime(real["Due date"]) < pd.Timestamp(today)).sum())

ui.figures([
    (f"{len(at_risk)} of {len(real)}", "open orders likely to be late", "red" if len(at_risk) else ""),
    (overdue, "already past their due date", "red" if overdue else ""),
    (f"{finished['on_time'].mean():.0%}", "of finished orders were on time"),
])

# ---------------- the bottleneck ----------------
stats = _stations()
bn = bm.bottleneck(stats)
b = stats.loc[bn]
here = int((real["Now at"] == bn).sum())
ui.answer(f"{bn} is the bottleneck",
          f"Orders wait about {b['avg_wait_h'] / 24:.0f} days at this station for about {b['avg_work_h']:.0f} hours "
          f"of work. {here} open orders need it next.", "amber")
left, right = st.columns([3, 2], gap="large")
with left:
    st.markdown('<div class="am-ph">Average wait at each main station</div>', unsafe_allow_html=True)
    ui.bars(stats["avg_wait_h"].reindex([a for a in ROUTE if a in stats.index]) / 24, "{:.1f} days", bn)
with right:
    st.write("Waiting is measured in calendar days, so it includes nights and weekends.")
    try:
        st.page_link("pages/2_Process_Map.py", label=f"See the orders that need {bn} next", icon=":material/arrow_forward:")
    except st.errors.StreamlitAPIException:   # page run outside app.py
        pass


# ---------------- late orders ----------------
def _table(df: pd.DataFrame) -> pd.DataFrame:
    late = (pd.to_datetime(df["Expected finish"]) - pd.to_datetime(df["Due date"])).dt.days
    d = pd.DataFrame({"Order": df["Work order"], "Part": df["Part"], "Next station": df["Now at"],
                      "Due": df["Due date"], "Expected": df["Expected finish"], "Days late": late.clip(lower=0)})
    return d.assign(_l=late).sort_values("_l", ascending=False).drop(columns="_l")


cfg = {"Due": st.column_config.DateColumn("Due", format="D MMM", width=70),
       "Expected": st.column_config.DateColumn("Expected", format="D MMM", width=75),
       "Days late": st.column_config.NumberColumn("Days late", width=75)}
st.divider()
left, right = st.columns([3, 2], gap="large")
with left:
    st.markdown('<div class="am-ph">Orders likely to be late</div>', unsafe_allow_html=True)
    if at_risk.empty:
        st.success("No open order is likely to be late.")
    else:
        st.dataframe(_table(at_risk), hide_index=True, width="stretch", column_config=cfg,
                     height=38 + 35 * min(len(at_risk), 14))
    st.caption("Due dates are estimated from how long each part usually takes, because the factory's records don't "
               "include them. Expected dates are forecasts.")
    with st.expander(f"Show all {len(real)} open orders"):
        st.dataframe(_table(real), hide_index=True, width="stretch", column_config=cfg)
with right:
    from portal import fix_panel
    fix_panel.render(real)
