"""Gemini key and model set in the admin panel: stored in the DB, used by rfq.llm, env vars only a fallback."""
import pytest

from rfq import llm, settings


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DB_PATH", tmp_path / "settings.db")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("DEMO_MODE", raising=False)


def test_no_key_means_demo_mode():
    assert llm.api_key() is None and llm.key_source() is None and llm.demo_mode()
    assert llm.model_name() == llm.DEFAULT_MODEL


def test_saved_key_is_used_and_overrides_env(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "env-key-value-123456")
    assert llm.key_source() == "environment"
    settings.put(settings.API_KEY, "panel-key-value-123456", "fm")
    assert llm.api_key() == "panel-key-value-123456"
    assert llm.key_source() == "admin panel" and not llm.demo_mode()
    assert settings.info(settings.API_KEY)["updated_by"] == "fm"
    settings.delete(settings.API_KEY)
    assert llm.api_key() == "env-key-value-123456"


def test_saved_model_is_used_for_every_call():
    settings.put(settings.MODEL, "gemini-other", "fm")
    assert llm.model_name() == "gemini-other"
    settings.put(settings.MODEL, "gemini-third", "fm")  # replace, not duplicate
    assert llm.model_name() == "gemini-third"


def test_mask_never_shows_the_whole_key():
    key = "AQ.abcdefghijklmnopqrstuvwxyz0123456789"
    shown = settings.mask(key)
    assert key not in shown and len(shown) < 12
    assert settings.mask("short") == "…" and settings.mask(None) == ""


def test_settings_page_is_factory_manager_only():
    src = open("app.py", encoding="utf-8").read()
    fm_block = src.split('elif user["role"] == "project_manager"')[0]
    assert "portal/views/fm_settings.py" in fm_block
    assert src.count("fm_settings.py") == 1
