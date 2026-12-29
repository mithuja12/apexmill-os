"""Factory manager: every work order of the REAL 4TU machining job shop (Levy 2014), project-manager workload and
assignment, and logins. Numbers come from the event log and the simulation discovered from it
(factory/promise_4tu.py). The log names no customers: portal/customers.py keeps which company an order belongs to."""
import pandas as pd
import streamlit as st

from factory import promise_4tu as p4
from factory.promise_4tu_view import forget_pm, open_orders, pm_of_part, set_pm_for_part
from portal import auth, customers, store, ui, update_panel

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
pm_names = [u["username"] for u in store.users(con, "project_manager")]
owner, in_log = customers.owners(), set(p4.open_ids())
rows = []
for oid, r in c.iterrows():
    is_open = oid in opn.index
    finish, on_time = r["finish"].date(), r["on_time"]
    if oid in in_log and not is_open:      # still open in the log, finished by an update in the app
        finish = p4.today()
        on_time = finish <= r["due"].date()
    status = ("Open" if is_open else "Finished" if r["finish"] <= cut else "Not started")
    rows.append({"Work order": oid, "Part type": r["part"], "Qty": int(r["qty"]), "Status": status,
                 "Due date": r["due"].date(),
                 "Finished / expected": (opn.at[oid, "Expected finish"] if is_open else finish),
                 "Late risk": int(opn.at[oid, "Late risk"]) if is_open else None,
                 "On time": ("" if status != "Finished" else "Yes" if on_time else "No"),
                 "PM": pm.get(r["part"], "-"), "Customer": owner.get(oid, ""), "Released": r["release"].date(),
                 "Steps": len(r["trace"]), "Rework visits": int(r["rework_visits"])})
wo = pd.DataFrame(rows)
fin = wo[wo["Status"] == "Finished"]

ui.figures([
    (int((wo["Status"] == "Open").sum()), "open orders"),
    (int((opn["Late risk"] >= 50).sum()), "open orders likely to be late", "red"),
    (len(fin), "finished orders"),
    (f"{(fin['On time'] == 'Yes').mean():.0%}", "of finished orders were on time"),
])
tab_all, tab_update, tab_pm, tab_cust, tab_logins = st.tabs(["All orders", "Update an order", "Project managers", "Customers",
                                                             "Logins"])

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

    if not pm_names:
        st.info("No project managers yet. Add one in the Logins tab, and orders are shared out automatically.")
    with st.form("reassign"):
        a, b = st.columns(2)
        part = a.selectbox("Part type", parts.sort_values("Open work orders", ascending=False)["Part type"])
        new_pm = b.selectbox("Project manager", pm_names, format_func=lambda u: full.get(u, u))
        if st.form_submit_button("Move part type", disabled=not pm_names):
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

with tab_cust:
    st.caption("A customer sees only the orders you give them: progress, due date and expected date. They don't see "
               "machines, workers, notes or other customers.")
    names = customers.companies(con)
    if not names:
        st.info("No customers yet. Add a customer in the Logins tab, then give them their orders here.")
    else:
        st.dataframe(pd.DataFrame([{"Customer": n, "Open orders": int(((wo["Customer"] == n) & (wo["Status"] == "Open")).sum()),
                                    "Finished orders": int(((wo["Customer"] == n) & (wo["Status"] == "Finished")).sum())}
                                   for n in names]), hide_index=True, width="stretch")
        with st.form("give_orders", clear_on_submit=True):
            st.markdown("**Give orders to a customer**")
            about = {r["Work order"]: f"{r['Work order']}: {r['Qty']} x {r['Part type']} ({r['Customer'] or 'no customer'})"
                     for r in wo.sort_values(["Status", "Work order"], ascending=[False, True]).to_dict("records")}
            chosen = st.multiselect("Orders", list(about), format_func=about.get)
            to = st.selectbox("Customer", [*names, ""], format_func=lambda n: n or "No customer")
            if st.form_submit_button("Save", type="primary"):
                if not chosen:
                    st.error("Choose at least one order.")
                else:
                    customers.give(chosen, to, user["username"])
                    n = f"{len(chosen)} order{'s' if len(chosen) > 1 else ''}"
                    st.session_state["wo_flash"] = f"{n} given to {to}." if to else f"{n} no longer shown to a customer."
                    st.rerun()

with tab_logins:
    logins = store.users(con)
    st.dataframe(pd.DataFrame([{"Name": u["full_name"], "Username": u["username"], "Role": store.ROLES[u["role"]],
                                "Company": u["customer_name"] or ""} for u in logins]), hide_index=True, width="stretch")
    if st.session_state.get("login_flash"):
        text, one_time = st.session_state.pop("login_flash")
        st.success(text)
        if one_time:
            st.code(one_time, language=None)
            st.caption("Write this one-time password down now. It is shown only once. They choose their own password "
                       "when they first sign in.")
    left, right = st.columns(2, gap="large")
    with left, st.form(f"new_user_{len(logins)}"):   # a new form, so empty, after each added login
        st.markdown("**Add a login**")
        name = st.text_input("Full name")
        username = st.text_input("Username")
        role = st.selectbox("Role", ["project_manager", "factory_manager", "customer"], format_func=lambda r: store.ROLES[r])
        company = st.text_input("Company (only for a customer)")
        if st.form_submit_button("Add login", type="primary"):
            company = customers.same_company(con, company) if role == "customer" else None
            problem = ("Enter their full name." if not name.strip() else
                       "Enter the customer's company." if company == "" else store.username_problem(username)
                       or ("That username already exists." if store.user(con, username) else None))
            if problem:
                st.error(problem)
            else:
                pw = store.temporary_password()
                store.add_user(con, username, pw, name.strip(), role, company, must_change=True)
                st.session_state["login_flash"] = (f"Login added for {name.strip()}. Username: "
                                                   f"{username.strip().lower()}. One-time password:", pw)
                st.rerun()
    with right, st.container(border=True):
        st.markdown("**Change a login**")
        others = [u["username"] for u in logins if u["username"] != user["username"]
                  and not auth.is_demo_account(u["username"])]
        if not others:
            st.caption("There are no other logins to change. The demo logins are fixed." if auth.is_demo_account("fm")
                       else "There are no other logins yet.")
        else:
            who = st.selectbox("Login", others, format_func=lambda u: f"{full.get(u, u)} ({u})")
            if st.button("Give a new one-time password"):
                pw = store.temporary_password()
                store.set_password(con, who, pw, must_change=True)
                st.session_state["login_flash"] = (f"New one-time password for {full.get(who, who)}:", pw)
                st.rerun()
            sure = st.checkbox(f"Yes, remove {full.get(who, who)}", key=f"sure_{who}")
            if st.button("Remove login", disabled=not sure):
                try:
                    store.delete_user(con, who)
                    forget_pm(who, user["username"])
                    st.session_state["login_flash"] = (f"{full.get(who, who)} can no longer sign in.", None)
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
