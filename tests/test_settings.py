"""The Gemini key and model come from the app's own setup (secrets.toml / environment), never from the DB or a page."""
import pytest

from rfq import llm, settings


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DB_PATH", tmp_path / "settings.db")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("DEMO_MODE", raising=False)


def test_no_key_means_demo_mode():
    assert llm.api_key() is None and llm.demo_mode()
    assert llm.model_name() == llm.DEFAULT_MODEL


def test_key_and_model_come_from_the_app_setup(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", " app-key-value-123456 ")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-other")
    assert llm.api_key() == "app-key-value-123456" and not llm.demo_mode()
    assert llm.model_name() == "gemini-other"


def test_a_key_left_in_the_db_is_ignored(monkeypatch):
    settings.put("gemini_api_key", "old-panel-key-123456", "fm")
    settings.put("gemini_model", "old-model", "fm")
    assert llm.api_key() is None and llm.model_name() == llm.DEFAULT_MODEL
    monkeypatch.setenv("GEMINI_API_KEY", "app-key-value-123456")
    assert llm.api_key() == "app-key-value-123456"


def test_settings_store_replaces_and_deletes():
    settings.put("x", "1", "fm")
    settings.put("x", "2", "fm")
    assert settings.get("x") == "2"
    settings.delete("x")
    assert settings.get("x") is None


def test_the_key_file_is_git_ignored():
    assert ".streamlit/secrets.toml" in open(".gitignore", encoding="utf-8").read().splitlines()


def test_there_is_no_settings_page():
    assert "fm_settings" not in open("app.py", encoding="utf-8").read()


def test_a_silent_gemini_does_not_hang_the_app(monkeypatch):
    import socket
    import time
    server = socket.create_server(("127.0.0.1", 0))         # accepts the call and never answers
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", f"http://127.0.0.1:{server.getsockname()[1]}")
    monkeypatch.setenv("GEMINI_API_KEY", "app-key-value-123456")
    monkeypatch.setattr(llm, "TIMEOUT_S", 1)
    start = time.perf_counter()
    with pytest.raises(llm.GeminiError):
        llm.generate_text("hello")
    server.close()
    assert time.perf_counter() - start < 10
