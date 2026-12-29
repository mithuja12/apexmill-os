"""The demo fetches the 4TU log by itself, but never keeps a file that is not the published one."""
import io
import zipfile

from process_mining import get_data


def _zip(tmp_path, text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Production_Data.csv", text)
    f = tmp_path / "data.zip"
    f.write_bytes(buf.getvalue())
    return f


def test_a_wrong_or_missing_download_is_refused(tmp_path):
    out = tmp_path / "x" / "log.csv"
    assert not get_data.fetch(out, _zip(tmp_path, "tampered").as_uri())
    assert not get_data.fetch(out, (tmp_path / "nothing.zip").as_uri())
    assert not out.exists()


def test_a_right_download_is_kept_and_an_existing_file_is_left_alone(tmp_path, monkeypatch):
    import hashlib
    z, out = _zip(tmp_path, "good"), tmp_path / "x" / "log.csv"
    monkeypatch.setattr(get_data, "MD5", hashlib.md5(z.read_bytes()).hexdigest())
    assert get_data.fetch(out, z.as_uri()) and out.read_text() == "good"
    assert get_data.fetch(out, "file:///nowhere") and out.read_text() == "good"


def test_demo_buttons_work_even_when_a_login_is_locked(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    from costing import catalog
    from portal import store
    monkeypatch.setattr(catalog, "DB_PATH", tmp_path / "app.db")
    monkeypatch.setattr(store._hash, "__defaults__", (1000,))
    con = store.connect()
    store.seed_demo(con)
    for _ in range(store.MAX_FAILS):
        store.sign_in(con, "deccan", "wrong")
    assert store.locked_minutes(con, "deccan")
    at = AppTest.from_file("../app.py", default_timeout=90).run()
    next(b for b in at.button if b.label == "Customer").click().run()
    assert at.session_state["user"]["username"] == "deccan" and not at.exception
