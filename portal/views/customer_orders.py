"""Customer: their own orders only. No machines, workers, internal notes, late-risk figures or other companies'
orders (portal/customers.py chooses the columns)."""
import streamlit as st

from costing import mode
from factory import promise_4tu as p4
from factory.promise_4tu_view import open_orders
from portal import auth, customers, ui

user = auth.require_role("customer")


def _day(d) -> str:
    return f"{d.day} {d:%B}"


ui.header("My orders", f"Where your orders are on {_day(p4.today())} {p4.today().year}, and when they should be ready.")
if not p4.available():
    st.warning("Your orders can't be shown right now. Please contact the factory.")
    st.stop()

now, finished = customers.split(user["customer_name"], open_orders())
if now.empty and finished.empty:
    st.info("There are no orders here yet. The factory adds them to your account.")
    st.stop()

late = now[now["Days late"] > 0]
if now.empty:
    ui.answer("All your orders are finished", tone="green")
elif late.empty:
    ui.answer("All your open orders are on track", "Each one should be ready by its due date.", "green")
else:
    first = late.iloc[0]
    ui.answer(f"{len(late)} of your {len(now)} open orders {'is' if len(late) == 1 else 'are'} running late",
              f"The longest delay is {first['Order']} ({first['Part']}): it was due on {_day(first['Due date'])} and "
              f"should be ready around {_day(first['Expected ready'])}.", "amber")

figures = [(len(now), "open orders"), (len(late), "running late", "red" if len(late) else ""),
           (len(finished), "finished orders")]
if not now.empty:
    d = now["Expected ready"].min()
    figures.insert(2, (f"{d.day} {d:%b}", "next order ready"))
ui.figures(figures)

dates = {k: st.column_config.DateColumn(k, format="D MMM YYYY") for k in ("Due date", "Expected ready", "Finished")}
if not now.empty:
    st.subheader("Open orders")
    st.dataframe(now.drop(columns="Days late"), hide_index=True, width="stretch",
                 height=38 + 35 * min(len(now), 15), column_config={
        **dates, "Progress": st.column_config.ProgressColumn("Progress", format="%d%%", min_value=0, max_value=100)})
    st.caption("“Expected ready” is when the order should leave the factory. It is an estimate and can change as work "
               "goes on.")
if not finished.empty:
    st.subheader("Finished orders")
    st.dataframe(finished, hide_index=True, width="stretch", column_config=dates)
if mode.DEMO:
    st.caption("Demo: the orders come from a real factory's records, but those records don't name customers. "
               "The company names are examples.")
