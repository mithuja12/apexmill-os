"""Logins for a real factory: no demo accounts, lockout, one-time passwords, removal, and separate databases."""
import os
import subprocess
import sys

import pytest

from costing import catalog, mode
from portal import store


@pytest.fixture
def con(tmp_path):
    c = store.connect(tmp_path / "factory.db")
    store.add_user(c, "Asha", "blue-lathe-river", "Asha M", "factory_manager")
    return c


def test_demo_is_off_unless_switched_on_and_uses_another_database():
    code = "from costing import mode; print(mode.DEMO, mode.DB_PATH.name)"
    for value, expect in [("", "False factory.db"), ("off", "False factory.db"), ("on", "True apexmill.db")]:
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                             env={**os.environ, "DEMO_LOGINS": value, "APEXMILL_DB": ""})
        assert out.stdout.strip() == expect


def test_demo_accounts_are_never_put_in_a_real_database(tmp_path, monkeypatch):
    path = tmp_path / "real.db"
    monkeypatch.setattr(mode, "DEMO", False)
    monkeypatch.setattr(catalog, "DB_PATH", path)
    c = store.connect()
    assert store.seed_demo(c) is False and store.users(c) == []


def test_five_wrong_attempts_lock_the_login_even_for_the_right_password(con, monkeypatch):
    for _ in range(store.MAX_FAILS):
        assert store.sign_in(con, "asha", "wrong")[1] == "Wrong username or password."
    user, message = store.sign_in(con, "asha", "blue-lathe-river")
    assert user is None and "Too many wrong attempts" in message
    now = store.time.time()
    monkeypatch.setattr(store.time, "time", lambda: now + store.LOCK_SECONDS + 1)
    assert store.sign_in(con, "asha", "blue-lathe-river")[0]["username"] == "asha"


def test_unknown_username_gets_the_same_answer(con):
    assert store.sign_in(con, "nobody", "x") == (None, "Wrong username or password.")


def test_one_time_password_then_own_password(con):
    pw = store.temporary_password()
    store.add_user(con, "ravi", pw, "Ravi P", "project_manager", must_change=True)
    before = store.authenticate(con, "ravi", pw)
    assert before["must_change"]
    store.set_password(con, "ravi", "green-spindle-42")
    after = store.authenticate(con, "ravi", "green-spindle-42")
    assert not after["must_change"] and after["stamp"] != before["stamp"]     # old sessions end
    assert store.authenticate(con, "ravi", pw) is None


def test_an_existing_login_cannot_be_overwritten(con):
    with pytest.raises(ValueError):
        store.add_user(con, " ASHA ", "another-password", "X", "project_manager")
    assert store.authenticate(con, "asha", "blue-lathe-river")


def test_the_only_factory_manager_cannot_be_removed(con):
    with pytest.raises(ValueError):
        store.delete_user(con, "asha")
    store.add_user(con, "second", "yellow-drill-press", "Second", "factory_manager")
    store.delete_user(con, "asha")
    assert store.user(con, "asha") is None


def test_weak_passwords_and_bad_usernames_are_refused():
    assert store.password_problem("short") and store.password_problem("aaaaaaaaaaaa")
    assert store.password_problem("asha-asha-1", "asha") and store.password_problem("1234567890")
    assert store.password_problem("blue-lathe-river", "asha") is None
    assert store.username_problem("a b") and store.username_problem("") and not store.username_problem("pm.asha")


def test_a_database_from_before_the_change_still_works(tmp_path):
    import hashlib
    c = catalog.connect(tmp_path / "old.db")
    c.execute("CREATE TABLE users (username TEXT PRIMARY KEY, full_name TEXT, role TEXT, customer_name TEXT, "
              "salt TEXT, password_hash TEXT, created_at TEXT)")
    salt = "ab" * 16
    old = hashlib.pbkdf2_hmac("sha256", b"old-password", bytes.fromhex(salt), 120_000).hex()
    c.execute("INSERT INTO users VALUES ('old','Old','factory_manager',NULL,?,?,'x')", (salt, old))
    c.commit()
    assert store.authenticate(store.connect(tmp_path / "old.db"), "old", "old-password")["must_change"] is False
