"""Is this copy of the app a demo, or a real factory's? Read once at startup.

DEMO_LOGINS = "on" (in .streamlit/secrets.toml or the environment) shows the demo accounts and uses the demo database.
Anything else, or nothing, means a real factory: no demo accounts, and a separate database that starts empty.
"""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def setting(name: str) -> str:
    """A setup value from the environment (Streamlit puts secrets.toml there), else from secrets.toml itself, so
    commands run outside Streamlit see the same setup."""
    if name in os.environ:
        return os.environ[name].strip()
    try:
        with open(ROOT / ".streamlit" / "secrets.toml", "rb") as f:
            return str(tomllib.load(f).get(name, "")).strip()
    except (OSError, tomllib.TOMLDecodeError):
        return ""


DEMO = setting("DEMO_LOGINS").lower() in ("on", "1", "true", "yes")
_DB = setting("APEXMILL_DB")        # optional: another place for the database, e.g. a host's permanent disk
DB_PATH = Path(_DB) if _DB else ROOT / "costing" / "db" / ("apexmill.db" if DEMO else "factory.db")
