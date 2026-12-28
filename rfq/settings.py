"""App settings kept in the local SQLite DB (Person A). Holds the Gemini API key and model the factory
manager sets on the Settings page, so no .env file is needed.

The DB file (costing/db/apexmill.db) is git-ignored, so the key never reaches the repo.
Every Gemini call goes through rfq/llm.py, which reads the key from here on each call, so a key saved
in the admin panel is used at once by every page and every model, with no restart.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from costing.catalog import DB_PATH as _DEFAULT_DB

# Tests point this at a temporary file.
DB_PATH: Path = _DEFAULT_DB

API_KEY = "gemini_api_key"
MODEL = "gemini_model"

_SCHEMA = """CREATE TABLE IF NOT EXISTS app_settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT
)"""


def _con() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute(_SCHEMA)
    return con


def get(name: str) -> str | None:
    con = _con()
    try:
        row = con.execute("SELECT value FROM app_settings WHERE name = ?", (name,)).fetchone()
    finally:
        con.close()
    return row[0] if row and row[0] else None


def info(name: str) -> dict | None:
    """When and by whom a setting was last changed (never returns the value)."""
    con = _con()
    try:
        row = con.execute("SELECT updated_at, updated_by FROM app_settings WHERE name = ?", (name,)).fetchone()
    finally:
        con.close()
    return {"updated_at": row[0], "updated_by": row[1]} if row else None


def put(name: str, value: str, user: str | None = None) -> None:
    con = _con()
    try:
        con.execute(
            "INSERT INTO app_settings (name, value, updated_at, updated_by) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at, "
            "updated_by = excluded.updated_by",
            (name, value, datetime.now().strftime("%Y-%m-%d %H:%M"), user),
        )
        con.commit()
    finally:
        con.close()


def delete(name: str) -> None:
    con = _con()
    try:
        con.execute("DELETE FROM app_settings WHERE name = ?", (name,))
        con.commit()
    finally:
        con.close()


def mask(key: str | None) -> str:
    """Show only enough of a key to recognise it."""
    if not key:
        return ""
    return f"{key[:4]}…{key[-4:]}" if len(key) > 12 else "…"
