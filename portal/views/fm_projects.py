"""Factory manager: every work order of the REAL 4TU machining job shop (Levy 2014), project-manager workload and
assignment, and logins. Numbers come from the event log and the simulation discovered from it
(factory/promise_4tu.py). Quotes and customer accounts are gone: the 4TU log has neither."""
import pandas as pd
import streamlit as st

from factory import promise_4tu as p4
from factory.promise_4tu_view import PROJECT_MANAGERS, open_orders, pm_of_part, set_pm_for_part
from portal import auth, store, ui, update_panel

user = auth.require_role("factory_manager")
con = auth.get_con()

ui.header("Work Orders and Accounts",
          "Every work order in the real 4TU machining job shop, who manages it, and the logins.", "Factory manager")
if not p4.available():
    st.warning("The 4TU event log is missing. Put Production_Data.csv in data/external/ (see its README).")
    st.stop()
if st.session_state.get("wo_flash"):
    st.success(st.session_state.pop("wo_flash"))

c, cut = p4.cases(), p4.TODAY
opn = open_orders().set_index("Work order")
pm = pm_of_part()
pm_names = [u["username"] for u in store.users(con, "project_manager")] or list(PROJECT_MANAGERS)
rows = []
for oid, r in c.iterrows():
    is_open = oid in opn.index
    status = ("Open" if is_open else "Finished" if r["finish"] <= cut else "Not started")
    rows.append({"Work order": oid, "Part type": r["part"], "Qty": int(r["qty"]), "PM": pm.get(r["part"], "-"),
                 "Status": status, "Released": r["release"].date(), "Due date": r["due"].date(),
                 "Finished / expected": (opn.at[oid, "Expected finish"] if is_open else r["finish"].date()),
                 "On time": ("" if status != "Finished" else "yes" if r["on_time"] else "no"),
                 "Late risk": int(opn.at[oid, "Late risk"]) if is_open else None,
                 "Steps": len(r["trace"]), "Rework visits": int(r["rework_visits"])})
wo = pd.DataFrame(rows)
fin = wo[wo["Status"] == "Finished"]

ui.kpis([
    ("Work orders", len(wo), f"All cases in the 4TU log, {c['release'].min():%d %b} – {c['finish'].max():%d %b %Y}."),
    ("Finished", len(fin), f"Finished on or before today ({cut:%d %b %Y})."),
    ("On time (finished)", f"{(fin['On time'] == 'yes').mean():.0%}",
     "Due date = the usual delivery time for that part (the data has no due dates)."),
    ("Open", int((wo["Status"] == "Open").sum())),
    ("Likely late (open)", int((opn["Late risk"] >= 50).sum()), "Open orders with a 50% or higher risk of missing their due date."),
])

update_panel.render(open_orders(), user, key="fm_upd")

st.subheader("All work orders")
f1, f2, f3 = st.columns(3)
st_sel = f1.multiselect("Status", ["Open", "Finished", "Not started"], default=["Open", "Finished"])
pt_sel = f2.multiselect("Part type", sorted(wo["Part type"].unique()))
pm_sel = f3.multiselect("Project manager", pm_names)
view = wo[wo["Status"].isin(st_sel or wo["Status"].unique())]
if pt_sel:
    view = view[view["Part type"].isin(pt_sel)]
if pm_sel:
    view = view[view["PM"].isin(pm_sel)]
st.dataframe(view.sort_values(["Status", "Late risk", "Released"], ascending=[False, False, True]),
             hide_index=True, width="stretch", column_config={
                 "Late risk": st.column_config.ProgressColumn("Late risk", format="%d%%", min_value=0, max_value=100)})
st.caption(f"{len(view)} of {len(wo)} work orders, as of today ({p4.today():%d %b %Y}, the day after the log ends). "
           "Expected finish and late risk for open orders come from the factory model built from the real records.")

st.subheader("Project manager workload")
st.caption("The log has no project managers: work orders are assigned by part type. Reassign a part type below.")
load = opn.groupby("PM").agg(**{"Open work orders": ("Late risk", "size"),
                                "Likely late": ("Late risk", lambda s: int((s >= 50).sum())),
                                "Steps left": ("Steps left", "sum")}).reset_index()
parts = pd.DataFrame({"Part type": list(pm), "PM": list(pm.values())})
parts["Open work orders"] = parts["Part type"].map(wo[wo["Status"] == "Open"]["Part type"].value_counts()).fillna(0).astype(int)
l, r = st.columns([2, 3])
l.dataframe(load, hide_index=True, width="stretch")
r.dataframe(parts.sort_values("Open work orders", ascending=False), hide_index=True, width="stretch", height=240)

with st.form("reassign"):
    a, b = st.columns(2)
    part = a.selectbox("Part type", parts.sort_values("Open work orders", ascending=False)["Part type"])
    new_pm = b.selectbox("Project manager", pm_names)
    if st.form_submit_button("Reassign part type"):
        if pm.get(part) == new_pm:
            st.warning(f"{part} is already with {new_pm}.")
        else:
            set_pm_for_part(part, new_pm, user["username"])
            n = int(parts.set_index("Part type").at[part, "Open work orders"])
            store.notify(con, "project_manager", new_pm, part, "Work orders assigned to you",
                         f"{n} open {part} work order(s) are now yours.")
            con.commit()
            st.session_state["wo_flash"] = f"{part} ({n} open work orders) reassigned to {new_pm}."
            st.rerun()

st.subheader("Logins")
users = pd.DataFrame([u for u in store.users(con) if u["role"] != "customer"]).drop(columns=["customer_name"])
st.dataframe(users, hide_index=True, width="stretch")
with st.form("new_user", clear_on_submit=True):
    c1, c2, c3, c4 = st.columns(4)
    username = c1.text_input("Username")
    password = c2.text_input("Password", type="password")
    role = c3.selectbox("Role", ["project_manager", "factory_manager"], format_func=lambda r: store.ROLES[r])
    name = c4.text_input("Full name")
    if st.form_submit_button("Create login"):
        if not username or len(password) < 6:
            st.error("Username and a password of at least 6 characters are required.")
        elif con.execute("SELECT 1 FROM users WHERE username = ?", (username.strip().lower(),)).fetchone():
            st.error("That username already exists.")
        else:
            store.add_user(con, username, password, name or username, role)
            st.success(f"Login created for {username}. A new project manager gets work orders once a part type "
                       "is reassigned to them above.")
