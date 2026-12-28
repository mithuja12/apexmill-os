"""Updates to open 4TU work orders (factory/updates_4tu.py): applied on top of the 1 Apr backlog, and every
forecast cache follows them. Uses an in-memory database, so the app's own data is never touched."""
import sqlite3

import pytest

from factory import promise_4tu as p4
from factory import updates_4tu as up

pytestmark = pytest.mark.skipif(not p4.available(), reason="4TU CSV not in data/external/")


@pytest.fixture()
def mem_db(monkeypatch):
    con = sqlite3.connect(":memory:")
    con.executescript(up.SCHEMA)
    monkeypatch.setattr(up, "_con", lambda: con)
    up._invalidate()
    yield con
    up._invalidate()


def _job(oid):
    return {j.oid: j for j in p4.backlog()}[oid]


def test_backlog_is_open_orders_on_1_april_with_predicted_steps(mem_db):
    jobs = p4.backlog()
    assert 20 <= len(jobs) <= 60
    assert all(j.route and j.route[0] not in () for j in jobs)
    assert all(oid in p4.cases().index for oid in p4.open_ids())


def test_finished_rework_and_delay_are_applied(mem_db):
    j0 = p4.backlog()[0]
    up.record(j0.oid, "finished", "test")
    assert _job(j0.oid).route == j0.route[1:] or j0.oid not in {j.oid for j in p4.backlog()}
    j1 = p4.backlog()[1]
    up.record(j1.oid, "rework", "test", step="Grinding Rework")
    assert _job(j1.oid).route == ("Grinding Rework",) + j1.route
    up.record(j1.oid, "delay", "test", days=3)
    assert _job(j1.oid).start_h == j1.start_h + 72


def test_order_with_every_step_finished_leaves_the_factory(mem_db):
    j = min(p4.backlog(), key=lambda x: len(x.route))
    for _ in j.route:
        up.record(j.oid, "finished", "test")
    assert j.oid not in {x.oid for x in p4.backlog()}


def test_version_changes_and_clear_resets(mem_db):
    v0 = up.version()
    up.record(p4.backlog()[0].oid, "delay", "test", days=5)
    assert up.version() != v0
    up.clear()
    assert up.updates() == [] and len(p4.backlog()) == len(p4._base_backlog())


def test_unknown_kind_is_refused(mem_db):
    with pytest.raises(ValueError):
        up.record("Case 1", "teleport", "test")
