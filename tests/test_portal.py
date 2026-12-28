"""Portal tests: logins, role filtering, date recalculation and customer notifications."""
from datetime import date, timedelta

import pytest

from costing import catalog
from portal import store

TODAY = date(2026, 12, 16)


@pytest.fixture
def con(tmp_path):
    c = store.connect(tmp_path / "portal.db")
    store.seed_demo(c, TODAY)
    return c


def _customer(name):
    return {"role": "customer", "customer_name": name, "username": "x"}


def test_logins_are_separate_and_hashed(con):
    assert store.authenticate(con, "fm", "fm@2026")["role"] == "factory_manager"
    assert store.authenticate(con, "pm.arun", "arun@2026")["role"] == "project_manager"
    assert store.authenticate(con, "pm.arun", "fm@2026") is None
    assert store.authenticate(con, "deccan", "deccan@2026") is None   # customer logins removed (no 4TU customer data)
    row = con.execute("SELECT password_hash FROM users WHERE username='fm'").fetchone()
    assert "fm@2026" not in row["password_hash"]


def test_each_role_sees_only_its_projects(con):
    assert len(store.projects_for(con, {"role": "factory_manager"})) == 4
    arun = store.projects_for(con, {"role": "project_manager", "username": "pm.arun"})
    assert {p["project_manager"] for p in arun} == {"pm.arun"}
    nil = store.projects_for(con, _customer("Nilgiri Switchgear Works"))
    assert len(nil) == 2 and {p["customer_name"] for p in nil} == {"Nilgiri Switchgear Works"}


def test_seeded_rework_makes_project_at_risk_and_notifies_customer(con):
    p = store.project(con, "P-1003")
    assert p["status"] == "At risk" and p["current_stage"] == "TIG Welding"
    titles = [n["title"] for n in store.notifications_for(con, _customer("Bhavani Food Machinery"))]
    assert "Delivery date update" in titles


def test_delay_moves_date_and_notifies_customer(con):
    before = len(store.notifications_for(con, _customer("Nilgiri Switchgear Works")))
    res = store.record_update(con, "P-1001", "Deburring", "Delayed", "pm.arun", delay_days=10,
                              note_internal="Laser down", note_customer="A machine breakdown delayed us.",
                              today=TODAY)
    assert res["status"] == "At risk" and res["expected"] > res["old_expected"] and res["customer_notified"]
    notes = store.notifications_for(con, _customer("Nilgiri Switchgear Works"))
    assert len(notes) == before + 1 and "machine breakdown" in notes[0]["message"]
    assert any("Delayed" in n["title"] for n in store.notifications_for(con, {"role": "factory_manager"}))


def test_customer_never_sees_internal_notes(con):
    for u in store.updates(con, "P-1003", customer_view=True):
        assert "distortion" not in u["update"].lower()
        assert set(u) == {"when", "phase", "update"}


def test_rework_reopens_stages(con):
    route = store.route_of(store.project(con, "P-1003"))
    done = store.completed_stages(con, "P-1003", route)
    assert "TIG Welding" not in done and "Grinding and Polishing" not in done and "Laser Cutting" in done


def test_revised_deadline_resets_and_notifies(con):
    new = TODAY + timedelta(days=30)
    store.revise_promised_date(con, "P-1003", new, "Agreed with your buyer.", "pm.arun")
    p = store.project(con, "P-1003")
    assert p["promised_date"] == new.isoformat() and p["status"] == "In progress"
    assert store.notifications_for(con, _customer("Bhavani Food Machinery"))[0]["title"] == "Delivery date changed"


def test_completing_all_stages_dispatches(con):
    p = store.project(con, "P-1002")
    for s in store.route_of(p):
        res = store.record_update(con, "P-1002", s, "Completed", "pm.kavya", today=TODAY)
    assert res["status"] == "Completed"
    assert store.notifications_for(con, _customer("Deccan Conveyors"))[0]["title"] == "Order dispatched"


def test_create_project_from_catalogue(con):
    base = catalog.product(con, "GUARD-P")
    f = catalog.merge_features(base, {})
    pid = store.create_project(con, "Deccan Conveyors", "GUARD-P", base["name"], f, 40, 900.0,
                               TODAY + timedelta(days=20), "pm.kavya", base["route"], today=TODAY)
    assert store.project(con, pid)["status"] == "Not started"
    assert store.notifications_for(con, _customer("Deccan Conveyors"))[0]["title"] == "Order confirmed"


def test_event_log_matches_contract_columns(con):
    from contracts import EVENT_LOG_COLUMNS
    log = store.event_log(con)
    assert list(log.columns) == EVENT_LOG_COLUMNS and len(log) > 10


def test_open_4tu_work_orders_are_split_between_project_managers():
    import pytest
    from factory import promise_4tu as p4
    if not p4.available():
        pytest.skip("4TU log not downloaded")
    from factory.promise_4tu_view import PROJECT_MANAGERS, pm_of_part
    pm = pm_of_part()
    assert set(pm.values()) == set(PROJECT_MANAGERS)
    assert all(j.part in pm for j in p4.backlog())


def test_part_type_reassignment_moves_open_work_orders(monkeypatch):
    import pytest
    from factory import promise_4tu as p4
    if not p4.available():
        pytest.skip("4TU log not downloaded")
    from factory import promise_4tu_view as v
    store_ = {}
    monkeypatch.setattr(v, "pm_overrides", lambda: store_)
    part = p4.backlog()[0].part
    other = [p for p in v.PROJECT_MANAGERS if p != v.pm_of_part()[part]][0]
    store_[part] = other
    assert v.pm_of_part()[part] == other
