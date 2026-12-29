"""Customers see their own orders only, and only the columns meant for them."""
import pytest
from streamlit.testing.v1 import AppTest

from costing import catalog, mode
from factory import promise_4tu as p4
from portal import customers, store
from rfq import settings

pytestmark = pytest.mark.skipif(not p4.available(), reason="data/external/Production_Data.csv not present")


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DB_PATH", tmp_path / "app.db")
    monkeypatch.setattr(catalog, "DB_PATH", tmp_path / "app.db")
    monkeypatch.setattr(store._hash, "__defaults__", (1000,))      # quick password hashing, in these tests only


def _orders():
    from factory.promise_4tu_view import open_orders
    return open_orders()


def test_demo_companies_share_all_orders_without_overlap():
    sets = [customers.orders_of(c) for c in customers.DEMO_COMPANIES]
    assert sum(map(len, sets)) == len(set().union(*sets)) == len(p4.cases())
    assert all(s & set(p4.open_ids()) for s in sets)


def test_in_a_real_factory_an_order_has_no_customer_until_it_is_given(monkeypatch):
    monkeypatch.setattr(mode, "DEMO", False)
    assert customers.owners() == {}
    customers.give(["Case 83"], "Acme", "fm")
    assert customers.orders_of("Acme") == {"Case 83"}
    customers.give(["Case 83"], "", "fm")
    assert customers.orders_of("Acme") == set()
    assert customers.orders_of("") == customers.orders_of(None) == set()     # no company never means every order


def test_giving_an_order_moves_it_from_the_old_customer():
    a, b, _ = customers.DEMO_COMPANIES
    oid = sorted(customers.orders_of(a))[0]
    customers.give([oid], b, "fm")
    assert oid in customers.orders_of(b) and oid not in customers.orders_of(a)


def test_a_customer_gets_only_safe_columns_and_dates_that_agree_with_the_status():
    now, finished = customers.split("Deccan Conveyors", _orders())
    assert list(now) == ["Order", "Part", "Now", "Progress", "Due date", "Expected ready", "Days late", "Status"]
    assert list(finished) == ["Order", "Part", "Due date", "Finished"]
    assert set(now["Order"]) | set(finished["Order"]) == customers.orders_of("Deccan Conveyors")
    assert set(now["Now"]) <= {"In production", "Quality check", "Final checks", "Packing"}
    assert ((now["Status"] == "On track") == (now["Expected ready"] <= now["Due date"])).all()


def test_company_names_are_not_duplicated_by_spelling(tmp_path):
    con = store.connect(tmp_path / "c.db")
    store.add_user(con, "acme", "some-long-word", "Ana", "customer", "Acme Pumps")
    assert customers.same_company(con, "  acme   PUMPS ") == "Acme Pumps"
    assert customers.same_company(con, "New Co") == "New Co"


def test_an_older_demo_database_gets_the_customer_accounts(tmp_path):
    con = store.connect(tmp_path / "old.db")
    store.add_user(con, "fm", "fm@2026", "Factory Manager", "factory_manager")
    store.seed_demo(con)
    assert store.user(con, "deccan")["role"] == "customer"


def _open_as(username):
    at = AppTest.from_file("../app.py", default_timeout=90)
    at.session_state["user"] = store.user(_seeded(), username)
    return at.run()


def _seeded():
    con = store.connect()
    store.seed_demo(con)
    return con


def test_customer_page_shows_no_other_companys_orders():
    at = _open_as("deccan")
    assert not at.exception and at.markdown
    shown = {o for d in at.dataframe for o in d.value["Order"]}
    assert shown == customers.orders_of("Deccan Conveyors")


@pytest.mark.parametrize("page", ["portal/views/fm_overview.py", "portal/views/fm_projects.py",
                                  "portal/views/pm_projects.py", "pages/2_Process_Map.py", "pages/3_Promise_Check.py"])
def test_a_customer_cannot_open_factory_pages(page):
    at = AppTest.from_file(f"../{page}", default_timeout=90)
    at.session_state["user"] = store.user(_seeded(), "deccan")
    at.run()
    assert [e.value for e in at.error] == ["You do not have access to this page."] and not at.dataframe


@pytest.mark.parametrize("role", list(store.ROLES))
def test_every_role_can_replace_a_one_time_password(role):
    con = _seeded()
    store.add_user(con, "newbie", "one-time-1234", "New", role, "Acme" if role == "customer" else None, must_change=True)
    at = _open_as("newbie")
    assert not at.error
    for box, value in zip(at.text_input, ["one-time-1234", "green-spindle-42", "green-spindle-42"]):
        box.set_value(value)
    next(b for b in at.button if b.label == "Save new password").click().run()
    assert not at.error and not at.exception
    assert not store.authenticate(con, "newbie", "green-spindle-42")["must_change"]
