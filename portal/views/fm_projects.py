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

ui.header("Work orders", "Every order, who manages it, and who can sign in.")
if not p4.available():
    st.warning("The factory's records are missing. Put Production_Data.csv in data/external/ (see its README).")
    st.stop()
if st.session_state.get("wo_flash"):
    st.success(st.session_state.pop("wo_flash"))

c, cut = p4.cases(), p4.TODAY
opn = open_orders().set_index("Work order")
pm = pm_of_part()
full = {u["username"]: u["full_name"].replace(" (Project Manager)", "") for u in store.users(con)}
pm_names = [u["username"] for u in store.users(con, "project_manager")] or list(PROJECT_MANAGERS)
rows = []
for oid, r in c.iterrows():
    is_open = oid in opn.index
    status = ("Open" if is_open else "Finished" if r["finish"] <= cut else "Not started")
    rows.append({"Work order": oid, "Part type": r["part"], "Qty": int(r["qty"]), "Status": status,
                 "Due date": r["due"].date(),
                 "Finished / expected": (opn.at[oid, "Expected finish"] if is_open else r["finish"].date()),
                 "Late risk": int(opn.at[oid, "Late risk"]) if is_open else None,
                 "On time": ("" if status != "Finished" else "Yes" if r["on_time"] else "No"),
                 "PM": pm.get(r["part"], "-"), "Released": r["release"].date(),
                 "Steps": len(r["trace"]), "Rework visits": int(r["rework_visits"])})
wo = pd.DataFrame(rows)
fin = wo[wo["Status"] == "Finished"]

ui.figures([
    (int((wo["Status"] == "Open").sum()), "open orders"),
    (int((opn["Late risk"] >= 50).sum()), "open orders likely to be late", "red"),
    (len(fin), "finished orders"),
    (f"{(fin['On time'] == 'Yes').mean():.0%}", "of finished orders were on time"),
])
tab_all, tab_update, tab_pm, tab_logins = st.tabs(["All orders", "Update an order", "Project managers", "Logins"])

with tab_update:
    update_panel.render(open_orders(), user, key="fm_upd")

with tab_all:
    f1, f2, f3 = st.columns(3)
    st_sel = f1.multiselect("Status", ["Open", "Finished", "Not started"], default=["Open", "Finished"])
    pt_sel = f2.multiselect("Part type", sorted(wo["Part type"].unique()))
    pm_sel = f3.multiselect("Project manager", pm_names, format_func=lambda u: full.get(u, u))
    view = wo[wo["Status"].isin(st_sel or wo["Status"].unique())]
    if pt_sel:
        view = view[view["Part type"].isin(pt_sel)]
    if pm_sel:
        view = view[view["PM"].isin(pm_sel)]
    view = view.sort_values(["Status", "Late risk", "Released"], ascending=[False, False, True])
    st.dataframe(view.assign(PM=view["PM"].map(lambda u: full.get(u, u))).rename(columns={"PM": "Project manager"}),
                 hide_index=True, width="stretch", height=560, column_config={
                     **{k: st.column_config.DateColumn(k, format="D MMM YYYY")
                        for k in ("Due date", "Finished / expected", "Released")},
                     "Late risk": st.column_config.ProgressColumn("Late risk", format="%d%%", min_value=0, max_value=100)})
    st.caption(f"Showing {len(view)} of {len(wo)} orders. Late risk is the chance of missing the due date. Due dates are "
               "estimated from how long each part usually takes.")

with tab_pm:
    st.caption("Each part type belongs to one project manager. Use the form below to move a part type to someone else.")
    load = opn.groupby("PM").agg(**{"Open work orders": ("Late risk", "size"),
                                    "Likely late": ("Late risk", lambda s: int((s >= 50).sum())),
                                    "Steps left": ("Steps left", "sum")}).reset_index()
    parts = pd.DataFrame({"Part type": list(pm), "PM": list(pm.values())})
    parts["Open work orders"] = parts["Part type"].map(wo[wo["Status"] == "Open"]["Part type"].value_counts()).fillna(0).astype(int)
    l, r = st.columns(2)
    l.dataframe(load.assign(PM=load["PM"].map(lambda u: full.get(u, u))).rename(columns={"PM": "Project manager"}), hide_index=True, width="stretch")
    r.dataframe(parts.assign(PM=parts["PM"].map(lambda u: full.get(u, u))).rename(columns={"PM": "Project manager"})
                .sort_values("Open work orders", ascending=False), hide_index=True, width="stretch", height=240)

    with st.form("reassign"):
        a, b = st.columns(2)
        part = a.selectbox("Part type", parts.sort_values("Open work orders", ascending=False)["Part type"])
        new_pm = b.selectbox("Project manager", pm_names, format_func=lambda u: full.get(u, u))
        if st.form_submit_button("Move part type"):
            if pm.get(part) == new_pm:
                st.warning(f"{part} is already with {full.get(new_pm, new_pm)}.")
            else:
                set_pm_for_part(part, new_pm, user["username"])
                n = int(parts.set_index("Part type").at[part, "Open work orders"])
                store.notify(con, "project_manager", new_pm, part, "Work orders assigned to you",
                             f"{n} open {part} work order(s) are now yours.")
                con.commit()
                st.session_state["wo_flash"] = f"{part} ({n} open work orders) moved to {full.get(new_pm, new_pm)}."
                st.rerun()

with tab_logins:
    users = pd.DataFrame([u for u in store.users(con) if u["role"] != "customer"]).drop(columns=["customer_name"])
    users["role"] = users["role"].map(store.ROLES)
    st.dataframe(users.rename(columns={"username": "Username", "full_name": "Name", "role": "Role"}), hide_index=True, width="stretch")
    with st.form("new_user", clear_on_submit=True):
        st.markdown("**Add a login**")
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
