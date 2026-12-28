"""Updates to open 4TU work orders, entered in the app by a project manager or the factory manager (Person A).

The original log (data/external/Production_Data.csv) is never changed. Updates are kept in the portal database
(table order_updates_4tu) and applied on top of the open orders in factory.promise_4tu.backlog():
- "finished": the next step is done (removed from the order's remaining steps; no steps left = order done);
- "rework":   the order is sent back: a rework step is added before its next step;
- "delay":    the order is on hold for N days (it starts its next step N days later).
Every cached forecast is keyed on version(), so a new update makes all of them recompute.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

KINDS = {"finished": "Step finished", "rework": "Sent back for rework", "delay": "On hold / delayed"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS order_updates_4tu (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    step TEXT,
    days REAL DEFAULT 0,
    note TEXT,
    summary TEXT,
    by_user TEXT,
    at TEXT
);
"""

_cache: dict = {"version": None, "rows": []}


def _con() -> sqlite3.Connection:
    from portal import store
    con = store.connect()
    con.executescript(SCHEMA)
    return con


def _load() -> list[dict]:
    if _cache["version"] is None:
        try:
            con = _con()
            con.row_factory = sqlite3.Row
            _cache["rows"] = [dict(r) for r in con.execute("SELECT * FROM order_updates_4tu ORDER BY id")]
        except Exception:      # no database (e.g. a bare test run): no updates
            _cache["rows"] = []
        _cache["version"] = (len(_cache["rows"]), _cache["rows"][-1]["id"] if _cache["rows"] else 0)
    return _cache["rows"]


def version() -> tuple:
    """Changes whenever an update is added or the updates are cleared (part of every forecast cache key)."""
    _load()
    return _cache["version"]


def updates(case_id: str | None = None) -> list[dict]:
    rows = _load()
    return [r for r in rows if case_id is None or r["case_id"] == case_id]


def _invalidate() -> None:
    _cache["version"] = None


def record(case_id: str, kind: str, by: str, step: str | None = None, days: float = 0.0,
           note: str = "") -> int:
    if kind not in KINDS:
        raise ValueError(f"unknown update kind {kind!r}")
    con = _con()
    cur = con.execute("INSERT INTO order_updates_4tu (case_id, kind, step, days, note, by_user, at) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (case_id, kind, step, float(days), note, by, datetime.now().isoformat(timespec="seconds")))
    con.commit()
    _invalidate()
    return int(cur.lastrowid)


def set_summary(update_id: int, summary: str) -> None:
    con = _con()
    con.execute("UPDATE order_updates_4tu SET summary = ? WHERE id = ?", (summary, update_id))
    con.commit()
    _invalidate()


def clear() -> None:
    """Remove every update (demo reset): the forecasts go back to the log alone."""
    con = _con()
    con.execute("DELETE FROM order_updates_4tu")
    con.commit()
    _invalidate()


def apply(jobs: tuple) -> tuple:
    """The open orders with every update applied, in the order they were entered."""
    rows = _load()
    if not rows:
        return jobs
    from factory import promise_4tu as p4
    out = {j.oid: p4._Job(j.oid, j.part, j.qty, tuple(j.route), j.start_h, j.due_h, j.rush) for j in jobs}
    for u in rows:
        j = out.get(u["case_id"])
        if j is None:
            continue
        if u["kind"] == "finished":
            j.route = j.route[1:]
        elif u["kind"] == "rework":
            j.route = (u["step"] or rework_step(),) + j.route
        elif u["kind"] == "delay":
            j.start_h += 24.0 * float(u["days"] or 0)
        if not j.route:            # every step done: the order has left the factory
            del out[j.oid]
    return tuple(out.values())


def rework_step() -> str:
    """The rework step used when none is chosen: the factory's most visited rework activity."""
    from factory import promise_4tu as p4
    acts = p4.model()["rework_activities"]
    return "Grinding Rework" if "Grinding Rework" in acts else (acts[0] if acts else "Rework")
