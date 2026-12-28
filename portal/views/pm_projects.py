"""Project manager: my work orders in the REAL 4TU machining job shop (Levy 2014), as they stand today
(1 Apr 2012, the day after the log ends), with the updates entered in the app applied. Every number comes from the event log or the simulation discovered from it
(factory/promise_4tu.py). The log has no project managers, so work orders are assigned by part type
(factory.promise_4tu_view.pm_of_part)."""
import pandas as pd
import streamlit as st

from factory import promise_4tu as p4
from factory import updates_4tu
from factory.promise_4tu_view import open_orders
from portal import auth, ui, update_panel

user = auth.require_role("project_manager", "factory_manager")

if not p4.available():
    ui.header("My Work Orders", "", "Project manager")
    st.warning("The 4TU event log is missing. Put Production_Data.csv in data/external/ (see its README).")
    st.stop()

orders = open_orders()
if user["role"] == "project_manager":
    orders = orders[orders["PM"] == user["username"]]

ui.header("My work orders",
          f"Your open orders on {p4.today().day} {p4.today():%B %Y}: what is done, what is next and which may be late.")
if orders.empty:
    st.info("No open work orders are assigned to you.")
    st.stop()

ui.figures([
    (len(orders), "open orders"),
    (int((orders["Late risk"] >= 50).sum()), "likely to be late", "red"),
    (int(orders["Steps left"].sum()), "steps left to do"),
    (f"{orders['Due date'].min().day} {orders['Due date'].min():%b}", "earliest due date"),
])

st.subheader("Open work orders, most at risk first")
st.dataframe((orders.drop(columns=["PM"]) if user["role"] == "project_manager" else orders)
             .rename(columns={"Now at": "Next station"}),
             hide_index=True, width="stretch", column_config={
                 **{k: st.column_config.DateColumn(k, format="D MMM YYYY")
                    for k in ("Released", "Due date", "Expected finish")},
                 "Late risk": st.column_config.ProgressColumn("Late risk", format="%d%%", min_value=0, max_value=100)})

update_panel.render(orders, user, key="pm_upd")

st.subheader("Look up one order")
wo = st.selectbox("Order to look up", orders["Work order"].tolist(),
                  format_func=lambda x: f"{x}: {orders.set_index('Work order').at[x, 'Part']}")
row = orders.set_index("Work order").loc[wo]
case = p4.cases().loc[wo]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Due date", f"{row['Due date']:%d %b}")
c2.metric("Expected finish", f"{row['Expected finish']:%d %b}",
          delta=f"{(row['Expected finish'] - row['Due date']).days:+d} days", delta_color="inverse")
c3.metric("Late risk", f"{row['Late risk']}%")
c4.metric("Rework visits so far", int(case["rework_visits"]))

ev = p4.log()
ev = ev[ev["case_id"] == wo].sort_values("start_time")
done = ev[ev["end_time"] <= p4.TODAY]
rest = [j for j in p4.backlog() if j.oid == wo][0].route

left, right = st.columns([3, 2])
with left:
    st.subheader("Work done")
    if done.empty:
        st.caption("No step finished yet.")
    else:
        st.dataframe(pd.DataFrame({
            "Step": done["activity"], "Machine": done["resource"], "Worker": done["worker"],
            "Start": done["start_time"].dt.strftime("%d %b %H:%M"), "End": done["end_time"].dt.strftime("%d %b %H:%M"),
            "Waited (h)": done["wait_h"].round(1), "Completed": done["qty_completed"], "Rejected": done["qty_rejected"],
            "Rework": done["is_rework"].map({True: "yes", False: ""}),
        }), hide_index=True, width="stretch")
with right:
    st.subheader("Still to do")
    st.dataframe(pd.DataFrame({"Step": rest, "State": ["Next"] + ["To do"] * (len(rest) - 1)}),
                 hide_index=True, width="stretch")
    st.caption("Expected steps, based on how earlier orders of this part went.")
    mine = updates_4tu.updates(wo)
    if mine:
        st.markdown("**Updates entered**")
        for u in mine:
            st.caption(f"{u['at'][:16].replace('T', ' ')} · {u['by_user']}: {u['summary'] or u['kind']}")
