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

ui.header("My Work Orders",
          f"Your open work orders on {p4.today():%d %b %Y}: "
          "what has been done, what is next and which ones will be late.", "Project manager")
if orders.empty:
    st.info("No open work orders are assigned to you.")
    st.stop()

ui.kpis([
    ("My open work orders", len(orders)),
    ("Likely late", int((orders["Late risk"] >= 50).sum()), "Open orders with a 50% or higher risk of missing their due date."),
    ("Steps left", int(orders["Steps left"].sum()), "Real remaining steps of these work orders, from the log."),
    ("Next due", f"{orders['Due date'].min():%d %b}",
     "Due date = the usual delivery time for that part (the data has no due dates)."),
])

st.subheader("Open work orders, most at risk first")
st.dataframe(orders.drop(columns=["PM"]) if user["role"] == "project_manager" else orders,
             hide_index=True, width="stretch", column_config={
                 "Late risk": st.column_config.ProgressColumn("Late risk", format="%d%%", min_value=0, max_value=100)})

update_panel.render(orders, user, key="pm_upd")

wo = st.selectbox("Work order", orders["Work order"].tolist(),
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
    st.subheader("Work done (from the log)")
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
    st.caption("The remaining steps, predicted from how earlier orders of this part continued (updates entered "
               "in the app applied). Expected finish and late risk come from a model of the factory built from its "
               "real records, with every open order competing for the machines.")
    mine = updates_4tu.updates(wo)
    if mine:
        st.markdown("**Updates entered**")
        for u in mine:
            st.caption(f"{u['at'][:16].replace('T', ' ')} · {u['by_user']}: {u['summary'] or u['kind']}")
