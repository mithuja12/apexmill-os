"""Which customer company each work order belongs to.

The 4TU log has no customers. In the demo, its orders are shared out between three example companies. In a real
factory's copy an order belongs to nobody until the factory manager gives it to a company, so a customer never sees
an order by accident. Choices are kept in rfq.settings (key customer_orders), never in the log.
"""
from __future__ import annotations

import json

import pandas as pd

from costing import mode
from factory import promise_4tu as p4
from portal import store
from rfq import settings

KEY = "customer_orders"      # JSON {work order: company, or "" for no customer}
DEMO_COMPANIES = tuple(u[4] for u in store.DEMO_USERS if u[3] == "customer")


def _chosen() -> dict[str, str]:
    return json.loads(settings.get(KEY) or "{}")


def owners() -> dict[str, str]:
    """{work order: company} for every order that has a customer."""
    out = {}
    if mode.DEMO:
        out = {oid: DEMO_COMPANIES[i % len(DEMO_COMPANIES)] for i, oid in enumerate(sorted(p4.cases().index))}
    return {oid: name for oid, name in {**out, **_chosen()}.items() if name}


def orders_of(company: str | None) -> set[str]:
    return {oid for oid, name in owners().items() if company and name == company}


def give(orders: list[str], company: str, by: str) -> None:
    """These orders now belong to this company ("" = no customer)."""
    settings.put(KEY, json.dumps({**_chosen(), **{oid: company for oid in orders}}), by)


def companies(con) -> list[str]:
    """Companies with at least one login."""
    return sorted({u["customer_name"] for u in store.users(con, "customer") if u["customer_name"]})


def same_company(con, name: str) -> str:
    """The spelling already in use for this company, so 'deccan conveyors' does not become a second company."""
    name = " ".join(name.split())
    return next((c for c in companies(con) if c.lower() == name.lower()), name)


def phase(station: str) -> str:
    """A station in words a customer needs. Rework is not singled out."""
    s = station.lower()
    if "packing" in s:
        return "Packing"
    if "final inspection" in s:
        return "Final checks"
    return "Quality check" if "q.c." in s else "In production"


def split(company: str | None, open_orders: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(open, finished) orders of one company, with only the columns a customer may see."""
    mine, cases, log = orders_of(company), p4.cases(), p4.log()
    done = log[log["end_time"] <= p4.TODAY].groupby("case_id").size()
    from factory import updates_4tu
    now_open = []
    for r in open_orders[open_orders["Work order"].isin(mine)].to_dict("records"):
        oid = r["Work order"]
        n = int(done.get(oid, 0)) + sum(u["kind"] == "finished" for u in updates_4tu.updates(oid))
        late = (r["Expected finish"] - r["Due date"]).days
        now_open.append({"Order": oid, "Part": r["Part"], "Now": phase(r["Now at"]),
                         "Progress": round(100 * n / (n + r["Steps left"])), "Due date": r["Due date"],
                         "Expected ready": r["Expected finish"], "Days late": max(late, 0),
                         "Status": f"About {late} day{'s' if late > 1 else ''} late" if late > 0 else "On track"})
    still_open, in_log = set(open_orders["Work order"]), set(p4.open_ids())
    finished = []
    for oid in sorted(mine - still_open):
        if oid not in cases.index or (oid not in in_log and cases.at[oid, "finish"] > p4.TODAY):
            continue
        c = cases.loc[oid]
        finished.append({"Order": oid, "Part": f"{int(c['qty'])} x {c['part']}", "Due date": c["due"].date(),
                         "Finished": p4.today() if oid in in_log else c["finish"].date()})
    a = pd.DataFrame(now_open, columns=["Order", "Part", "Now", "Progress", "Due date", "Expected ready", "Days late",
                                        "Status"]).sort_values(["Days late", "Due date"], ascending=[False, True])
    b = pd.DataFrame(finished, columns=["Order", "Part", "Due date", "Finished"]).sort_values("Finished", ascending=False)
    return a, b
