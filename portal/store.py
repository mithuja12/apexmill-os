"""Portal data: users (3 roles), projects, work updates and customer notifications (Person A).

Same SQLite file as the product catalogue. Roles:
  factory_manager  - sees every project, the process mining, Promise Check and recommendations
  project_manager  - updates the work on the projects assigned to them
  customer         - sees only their own orders, progress, delivery dates and notifications

Expected delivery dates are recalculated in Python after every update. If the date moves past the
promised date, or the promised date is changed, the customer and the factory manager are notified.
"""
from __future__ import annotations

import hashlib
import hmac
import math
import os
import re
import secrets
import sqlite3
import time
from datetime import date, datetime, timedelta

import pandas as pd

from costing import catalog, mode
from costing.factory_config import load_factory, stages_by_name
from rfq import clock

ROLES = {"factory_manager": "Factory Manager", "project_manager": "Project Manager", "customer": "Customer"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY, full_name TEXT, role TEXT, customer_name TEXT,
    salt TEXT, password_hash TEXT, created_at TEXT, must_change INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS login_attempts (username TEXT PRIMARY KEY, fails INTEGER, locked_until REAL);
CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY, customer_name TEXT, product_code TEXT, part_name TEXT, grade TEXT,
    thickness_mm REAL, quantity INTEGER, unit_price REAL, total_price REAL,
    promised_date TEXT, expected_date TEXT, status TEXT, current_stage TEXT,
    project_manager TEXT, route TEXT, quote_id INTEGER, is_rush INTEGER, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS stage_updates (
    update_id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, stage TEXT, action TEXT,
    delay_days REAL, note_internal TEXT, note_customer TEXT, updated_by TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS notifications (
    notification_id INTEGER PRIMARY KEY AUTOINCREMENT, recipient_role TEXT, recipient TEXT,
    project_id TEXT, title TEXT, message TEXT, created_at TEXT, is_read INTEGER DEFAULT 0);
"""

ACTIONS = ["Started", "Completed", "Rework needed", "Delayed", "On hold"]

# Planning hours for stainless sheet-metal stages, used when a stage is not (yet) in factory.yaml.
FALLBACK_STAGE_HOURS = {
    "Order Entry": 2, "Engineering Review": 4, "Material Procurement": 24, "Laser Cutting": 4, "Deburring": 2,
    "CNC Bending": 6, "Hardware Insertion": 2, "TIG Welding": 8, "Grinding and Polishing": 4,
    "Passivation": 6, "Quality Inspection": 2, "Packing and Shipping": 3,
}
QUEUE_FACTOR = 2.5      # ASSUMPTION: jobs wait ~1.5x their working time between stages (replace with mined value)
WORK_DAYS_PER_WEEK = 6
DEFAULT_ROUTE = list(FALLBACK_STAGE_HOURS)

# Customers see plain phases, not internal stages.
CUSTOMER_PHASE = {
    "Order Entry": "Order confirmed", "Engineering Review": "Engineering", "Material Procurement": "Material sourcing",
    "Laser Cutting": "In production", "Deburring": "In production", "CNC Bending": "In production",
    "Hardware Insertion": "In production", "TIG Welding": "In production", "Grinding and Polishing": "Finishing",
    "Passivation": "Finishing", "Quality Inspection": "Quality check", "Packing and Shipping": "Dispatch",
}


# ---------------- connection and passwords ----------------
def connect(path=None) -> sqlite3.Connection:
    con = catalog.connect(path)
    con.executescript(SCHEMA)
    if "must_change" not in {r["name"] for r in con.execute("PRAGMA table_info(users)")}:   # database from before 28 Dec
        con.execute("ALTER TABLE users ADD COLUMN must_change INTEGER DEFAULT 0")
        con.commit()
    return con


MIN_PASSWORD = 10
MAX_FAILS, LOCK_SECONDS = 5, 5 * 60
_ROUNDS = 600_000


def _hash(password: str, salt: str, rounds: int = _ROUNDS) -> str:
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), rounds).hex()
    return f"{rounds}${digest}"


def _matches(password: str, salt: str, saved: str) -> bool:
    if "$" in saved:
        return hmac.compare_digest(saved, _hash(password, salt, int(saved.split("$")[0])))
    return hmac.compare_digest(saved, _hash(password, salt, 120_000).split("$")[1])   # saved before 28 Dec


def _clean(username: str | None) -> str:
    return (username or "").strip().lower()


def add_user(con, username: str, password: str, full_name: str, role: str, customer_name: str | None = None,
             must_change: bool = False) -> None:
    if role not in ROLES:
        raise ValueError(f"Unknown role {role}")
    if user(con, username):
        raise ValueError("That username already exists.")
    salt = os.urandom(16).hex()
    con.execute("INSERT INTO users (username, full_name, role, customer_name, salt, password_hash, created_at, "
                "must_change) VALUES (?,?,?,?,?,?,?,?)",
                (_clean(username), full_name, role, customer_name, salt, _hash(password, salt), _now(),
                 int(must_change)))
    con.commit()


def user(con, username: str) -> dict | None:
    """One login. `stamp` changes with the password, so sessions opened with the old password can be ended."""
    r = con.execute("SELECT * FROM users WHERE username = ?", (_clean(username),)).fetchone()
    return {**{k: r[k] for k in ("username", "full_name", "role", "customer_name")},
            "must_change": bool(r["must_change"]), "stamp": r["salt"]} if r else None


def authenticate(con, username: str, password: str) -> dict | None:
    row = con.execute("SELECT * FROM users WHERE username = ?", (_clean(username),)).fetchone()
    if row is None:
        _hash(password or "", "00" * 16)      # take as long as for a real username
        return None
    return user(con, username) if _matches(password or "", row["salt"], row["password_hash"]) else None


def locked_minutes(con, name: str) -> int:
    r = con.execute("SELECT locked_until FROM login_attempts WHERE username = ?", (_clean(name),)).fetchone()
    return max(0, math.ceil(((r["locked_until"] or 0) - time.time()) / 60)) if r else 0


def note_attempt(con, name: str, ok: bool) -> None:
    """Count wrong attempts; after MAX_FAILS in a row the name is locked for a few minutes."""
    name = _clean(name)[:60]
    if ok:
        con.execute("DELETE FROM login_attempts WHERE username = ?", (name,))
    else:
        con.execute("INSERT INTO login_attempts VALUES (?, 1, 0) ON CONFLICT(username) DO UPDATE SET fails = fails + 1",
                    (name,))
        con.execute("UPDATE login_attempts SET fails = 0, locked_until = ? WHERE username = ? AND fails >= ?",
                    (time.time() + LOCK_SECONDS, name, MAX_FAILS))
    con.commit()


def sign_in(con, username: str, password: str) -> tuple[dict | None, str]:
    """(user, "") or (None, what to tell them)."""
    wait = locked_minutes(con, username)
    if wait:
        return None, f"Too many wrong attempts. Try again in {wait} minute{'s' if wait > 1 else ''}."
    u = authenticate(con, username, password)
    note_attempt(con, username, u is not None)
    return u, "" if u else "Wrong username or password."


def password_problem(password: str, username: str = "") -> str | None:
    """What is wrong with a new password, in plain words, or None."""
    p = (password or "").lower()
    if len(p) < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters."
    if len(set(p)) < 5 or p in ("password123", "1234567890", "qwertyuiop", "password1234"):
        return "That password is too easy to guess."
    if _clean(username) and _clean(username) in p:
        return "Don't use the username in the password."
    return None


def username_problem(username: str) -> str | None:
    if not re.fullmatch(r"[a-z0-9._-]{3,30}", _clean(username)):
        return "Use 3 to 30 letters, numbers, dots or dashes for the username, without spaces."
    return None


def temporary_password() -> str:
    """A random one-time password that is easy to read out, e.g. k7mf-9xqa-tw3e."""
    letters = "abcdefghjkmnpqrstuvwxyz23456789"
    return "-".join("".join(secrets.choice(letters) for _ in range(4)) for _ in range(3))


def set_password(con, username: str, password: str, must_change: bool = False) -> None:
    salt = os.urandom(16).hex()
    con.execute("UPDATE users SET salt = ?, password_hash = ?, must_change = ? WHERE username = ?",
                (salt, _hash(password, salt), int(must_change), _clean(username)))
    con.commit()
    note_attempt(con, username, True)      # a new password also unlocks the login


def delete_user(con, username: str) -> None:
    u = user(con, username)
    if u and u["role"] == "factory_manager" and len(users(con, "factory_manager")) == 1:
        raise ValueError("This is the only factory manager. Add another one first.")
    con.execute("DELETE FROM users WHERE username = ?", (_clean(username),))
    con.commit()


def users(con, role: str | None = None) -> list[dict]:
    sql = "SELECT username, full_name, role, customer_name FROM users"
    rows = con.execute(sql + (" WHERE role = ?" if role else "") + " ORDER BY role, username", (role,) if role else ())
    return [dict(r) for r in rows]


def _now() -> str:
    return clock.now().isoformat(timespec="seconds")


# ---------------- planning ----------------
def route_of(project: dict) -> list[str]:
    return project["route"].split("|") if project.get("route") else DEFAULT_ROUTE


def stage_hours(stage: str) -> float:
    s = stages_by_name().get(stage)
    return float(s["mean_h"]) if s else float(FALLBACK_STAGE_HOURS.get(stage, 4))


def shift_hours() -> float:
    return float(load_factory().get("shift_hours_per_day", 16))


def rework_target(stage: str, route: list[str]) -> str:
    """Stage a failed part goes back to: factory.yaml rework_to if it is on this route, else TIG Welding,
    else the stage just before the failing one."""
    rw = stages_by_name().get(stage, {}).get("rework_to")
    if rw in route:
        return rw
    if "TIG Welding" in route and route.index("TIG Welding") < route.index(stage):
        return "TIG Welding"
    i = route.index(stage) if stage in route else 0
    return route[max(i - 1, 0)]


def completed_stages(con, project_id: str, route: list[str] | None = None) -> list[str]:
    """Stages whose latest action is Completed. 'Rework needed' at a stage re-opens every stage from its
    rework target up to and including itself."""
    if route is None:
        p = project(con, project_id)
        route = route_of(p) if p else DEFAULT_ROUTE
    latest: dict[str, str] = {}
    for r in con.execute("SELECT stage, action FROM stage_updates WHERE project_id = ? ORDER BY update_id",
                         (project_id,)):
        latest[r["stage"]] = r["action"]
        if r["action"] == "Rework needed" and r["stage"] in route:
            start = route.index(rework_target(r["stage"], route))
            for s in route[start:route.index(r["stage"]) + 1]:
                latest[s] = "Reopened"
    return [s for s, a in latest.items() if a == "Completed"]


def remaining_days(stages: list[str]) -> int:
    hours = sum(stage_hours(s) for s in stages) * QUEUE_FACTOR
    work_days = hours / shift_hours()
    return math.ceil(work_days * 7 / WORK_DAYS_PER_WEEK) if stages else 0


def progress(con, project: dict) -> float:
    route = route_of(project)
    done = set(completed_stages(con, project["project_id"], route))
    return len([s for s in route if s in done]) / max(len(route), 1)


def initial_expected(route: list[str], start: date | None = None) -> date:
    return (start or clock.today()) + timedelta(days=remaining_days(route))


# ---------------- notifications ----------------
def notify(con, recipient_role: str, recipient: str, project_id: str, title: str, message: str) -> None:
    con.execute("INSERT INTO notifications (recipient_role, recipient, project_id, title, message, created_at)"
                " VALUES (?,?,?,?,?,?)", (recipient_role, recipient, project_id, title, message, _now()))


def notifications_for(con, user: dict, unread_only: bool = False) -> list[dict]:
    if user["role"] == "customer":
        sql, args = "recipient_role = 'customer' AND recipient = ?", [user["customer_name"]]
    elif user["role"] == "factory_manager":
        sql, args = "recipient_role = 'factory_manager'", []
    else:
        sql, args = "recipient_role = 'project_manager' AND recipient = ?", [user["username"]]
    if unread_only:
        sql += " AND is_read = 0"
    return [dict(r) for r in con.execute(f"SELECT * FROM notifications WHERE {sql} ORDER BY notification_id DESC",
                                         args)]


def mark_read(con, ids: list[int]) -> None:
    con.executemany("UPDATE notifications SET is_read = 1 WHERE notification_id = ?", [(i,) for i in ids])
    con.commit()


# ---------------- projects ----------------
def project(con, project_id: str) -> dict | None:
    r = con.execute("SELECT * FROM projects WHERE project_id = ?", (project_id,)).fetchone()
    return dict(r) if r else None


def projects_for(con, user: dict) -> list[dict]:
    if user["role"] == "factory_manager":
        rows = con.execute("SELECT * FROM projects ORDER BY promised_date")
    elif user["role"] == "project_manager":
        rows = con.execute("SELECT * FROM projects WHERE project_manager = ? ORDER BY promised_date",
                           (user["username"],))
    else:
        rows = con.execute("SELECT * FROM projects WHERE customer_name = ? ORDER BY promised_date",
                           (user["customer_name"],))
    return [dict(r) for r in rows]


def _next_project_id(con) -> str:
    n = con.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
    return f"P-{1001 + n}"


def create_project(con, customer_name: str, product_code: str | None, part_name: str, features: dict,
                   quantity: int, unit_price: float, promised: date, project_manager: str,
                   route: str, quote_id: int | None = None, is_rush: bool = False, created_by: str = "fm",
                   today: date | None = None) -> str:
    pid = _next_project_id(con)
    stages = route.split("|") if route else DEFAULT_ROUTE
    expected = initial_expected(stages, today)
    con.execute("INSERT INTO projects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, customer_name, product_code, part_name, features.get("grade"), features.get("thickness_mm"),
                 quantity, round(unit_price, 2), round(unit_price * quantity, 2), promised.isoformat(),
                 expected.isoformat(), "Not started", stages[0], project_manager, "|".join(stages), quote_id,
                 int(is_rush), _now(), _now()))
    notify(con, "customer", customer_name, pid, "Order confirmed",
           f"Your order {pid} ({quantity} x {part_name}) is confirmed. Promised delivery: {promised:%d %b %Y}.")
    notify(con, "project_manager", project_manager, pid, "New project assigned",
           f"{pid}: {quantity} x {part_name} for {customer_name}, due {promised:%d %b %Y}.")
    if expected > promised:
        notify(con, "factory_manager", "all", pid, "Promise at risk on creation",
               f"{pid} plans to finish {expected:%d %b} but was promised {promised:%d %b}.")
    con.commit()
    return pid


def record_update(con, project_id: str, stage: str, action: str, by: str, delay_days: float = 0.0,
                  note_internal: str = "", note_customer: str = "", notify_customer: bool = False,
                  today: date | None = None, at: datetime | None = None) -> dict:
    """Save a project manager's update, recalculate the expected date and send notifications.
    Returns {'expected': date, 'old_expected': date, 'status': str, 'customer_notified': bool}."""
    if action not in ACTIONS:
        raise ValueError(f"Unknown action {action}")
    today = today or clock.today()
    p = project(con, project_id)
    if p is None:
        raise ValueError(f"No project {project_id}")
    con.execute("INSERT INTO stage_updates (project_id, stage, action, delay_days, note_internal, note_customer,"
                " updated_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (project_id, stage, action, float(delay_days or 0), note_internal, note_customer, by,
                 (at or clock.now()).isoformat(timespec="seconds")))

    route = route_of(p)
    done = set(completed_stages(con, project_id, route))
    remaining = [s for s in route if s not in done]
    current = remaining[0] if remaining else route[-1]

    old_expected = date.fromisoformat(p["expected_date"])
    extra = float(delay_days or 0)
    new_expected = today + timedelta(days=remaining_days(remaining) + math.ceil(extra))
    if not remaining:
        new_expected = today
    promised = date.fromisoformat(p["promised_date"])

    if not remaining:
        status = "Completed"
    elif action == "On hold":
        status = "On hold"
    elif new_expected > promised:
        status = "At risk"
    else:
        status = "In progress"

    con.execute("UPDATE projects SET expected_date = ?, status = ?, current_stage = ?, updated_at = ? "
                "WHERE project_id = ?", (new_expected.isoformat(), status, current, _now(), project_id))

    customer_notified = False
    cust, part = p["customer_name"], f"{p['quantity']} x {p['part_name']}"
    if status == "Completed":
        notify(con, "customer", cust, project_id, "Order dispatched", f"Your order {project_id} ({part}) has been dispatched.")
        customer_notified = True
    elif new_expected != old_expected and (new_expected > promised or old_expected > promised):
        if new_expected > promised:
            msg = (f"Expected delivery for {project_id} is now {new_expected:%d %b %Y} "
                   f"(promised {promised:%d %b %Y}).")
        else:
            msg = f"Good news: {project_id} is back on track for {promised:%d %b %Y}."
        if note_customer:
            msg += f" {note_customer}"
        notify(con, "customer", cust, project_id, "Delivery date update", msg)
        customer_notified = True
    elif notify_customer and note_customer:
        notify(con, "customer", cust, project_id, f"Update: {CUSTOMER_PHASE.get(stage, stage)}", note_customer)
        customer_notified = True

    if status == "At risk" and p["status"] != "At risk" or action in ("Rework needed", "Delayed", "On hold"):
        notify(con, "factory_manager", "all", project_id, f"{action}: {project_id} at {stage}",
               f"{p['project_manager']}: {note_internal or action}. Expected {new_expected:%d %b}, "
               f"promised {promised:%d %b}. Check Promise Check for impact on other projects.")
    con.commit()
    return {"expected": new_expected, "old_expected": old_expected, "status": status,
            "customer_notified": customer_notified}


def revise_promised_date(con, project_id: str, new_date: date, reason_customer: str, by: str) -> None:
    """Deadline renegotiated: the promised date resets and the customer is told."""
    p = project(con, project_id)
    old = date.fromisoformat(p["promised_date"])
    expected = date.fromisoformat(p["expected_date"])
    status = p["status"] if p["status"] in ("Completed", "On hold") else (
        "At risk" if expected > new_date else "In progress" if p["status"] != "Not started" else "Not started")
    con.execute("UPDATE projects SET promised_date = ?, status = ?, updated_at = ? WHERE project_id = ?",
                (new_date.isoformat(), status, _now(), project_id))
    con.execute("INSERT INTO stage_updates (project_id, stage, action, delay_days, note_internal, note_customer,"
                " updated_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (project_id, p["current_stage"], "Deadline revised", (new_date - old).days,
                 f"Promised date {old} -> {new_date}", reason_customer, by, _now()))
    notify(con, "customer", p["customer_name"], project_id, "Delivery date changed",
           f"The delivery date for {project_id} has changed from {old:%d %b %Y} to {new_date:%d %b %Y}. "
           f"{reason_customer}".strip())
    notify(con, "factory_manager", "all", project_id, f"Deadline revised: {project_id}",
           f"{by} moved the promised date from {old:%d %b} to {new_date:%d %b}.")
    con.commit()


def updates(con, project_id: str, customer_view: bool = False) -> list[dict]:
    rows = [dict(r) for r in con.execute("SELECT * FROM stage_updates WHERE project_id = ? ORDER BY update_id DESC",
                                          (project_id,))]
    if not customer_view:
        return rows
    out, seen = [], set()
    for r in rows:  # customers see phases and customer notes only, never internal notes or rework detail
        if r["action"] == "Completed" or r["note_customer"]:
            phase = CUSTOMER_PHASE.get(r["stage"], r["stage"])
            text = r["note_customer"] or f"{phase}: step completed"
            if (phase, text) in seen:
                continue
            seen.add((phase, text))
            out.append({"when": r["created_at"][:16].replace("T", " "), "phase": phase, "update": text})
    return out


def stage_load(con) -> pd.DataFrame:
    """How many open projects are sitting at each stage right now (live bottleneck view)."""
    df = pd.read_sql_query("SELECT current_stage AS stage, COUNT(*) AS projects FROM projects "
                           "WHERE status != 'Completed' GROUP BY current_stage", con)
    return df.sort_values("projects", ascending=False)


def event_log(con) -> pd.DataFrame:
    """Live work updates as an event log in the contracts.EVENT_LOG_COLUMNS format, for process mining."""
    rows = con.execute("SELECT project_id, stage, action, updated_by, created_at FROM stage_updates "
                       "WHERE action IN ('Started','Completed','Rework needed') ORDER BY update_id").fetchall()
    open_start: dict[tuple, str] = {}
    rework_seen: set[tuple] = set()
    out = []
    for r in rows:
        key = (r["project_id"], r["stage"])
        if r["action"] == "Started":
            open_start[key] = r["created_at"]
        elif r["action"] == "Rework needed":
            p = project(con, r["project_id"])
            rework_seen.add((r["project_id"], rework_target(r["stage"], route_of(p))))
        else:
            out.append({"case_id": r["project_id"], "activity": r["stage"],
                        "start_time": open_start.pop(key, r["created_at"]), "end_time": r["created_at"],
                        "resource": r["updated_by"], "is_rework": key in rework_seen})
    return pd.DataFrame(out, columns=["case_id", "activity", "start_time", "end_time", "resource", "is_rework"])


# ---------------- demo seed ----------------
DEMO_USERS = [
    ("fm", "fm@2026", "Factory Manager", "factory_manager", None),
    ("pm.arun", "arun@2026", "Arun K (Project Manager)", "project_manager", None),
    ("pm.kavya", "kavya@2026", "Kavya R (Project Manager)", "project_manager", None),
    ("nilgiri", "nilgiri@2026", "Nilgiri Switchgear Works", "customer", "Nilgiri Switchgear Works"),
    ("deccan", "deccan@2026", "Deccan Conveyors", "customer", "Deccan Conveyors"),
    ("bhavani", "bhavani@2026", "Bhavani Food Machinery", "customer", "Bhavani Food Machinery"),
]

# customer, product, qty, PM, lead time in days from order start, stages completed, extra event, rush
DEMO_PROJECTS = [
    ("Nilgiri Switchgear Works", "ENC-300", 50, "pm.arun", 15, 4, None, False),
    ("Deccan Conveyors", "BRK-L50", 500, "pm.kavya", 10, 6, None, False),
    ("Bhavani Food Machinery", "PNL-FOOD", 80, "pm.arun", 12, 9, "rework", True),
    ("Nilgiri Switchgear Works", "JB-150", 200, "pm.kavya", 25, 1, None, False),
]


def seed_demo(con, today: date | None = None) -> bool:
    """Create demo users and projects once. Returns True if it seeded. Never touches a real factory's database."""
    if not mode.DEMO:
        file = con.execute("PRAGMA database_list").fetchone()["file"]
        if file and os.path.realpath(file) == os.path.realpath(catalog.DB_PATH):
            return False
    have = {u["username"] for u in users(con)}
    if have:
        for u in DEMO_USERS:         # a demo database from before the customer accounts
            if mode.DEMO and u[0] not in have:
                add_user(con, *u)
        return False
    today = today or clock.today()
    for u in DEMO_USERS:
        add_user(con, *u)
    pending_extra = []
    for cust, code, qty, pm, due_days, n_done, extra, rush in DEMO_PROJECTS:
        base = catalog.product(con, code)
        feats = catalog.merge_features(base, {})
        price = catalog.price(con, feats, qty, 20.0, base["route"])
        start = datetime.combine(today - timedelta(days=n_done + 1), datetime.min.time()).replace(hour=9)
        pid = create_project(con, cust, code, base["name"], feats, qty, price.unit_price,
                             start.date() + timedelta(days=due_days), pm, base["route"], is_rush=rush,
                             today=start.date())
        stages = base["route"].split("|")
        t = start
        for s in stages[:n_done]:
            record_update(con, pid, s, "Started", pm, today=t.date(), at=t)
            t += timedelta(hours=max(stage_hours(s) * QUEUE_FACTOR, 6))
            record_update(con, pid, s, "Completed", pm, today=t.date(), at=t)
        if extra == "rework":
            record_update(con, pid, "Quality Inspection", "Started", pm, today=today, at=t)
            pending_extra.append((pid, pm, t))
        elif n_done < len(stages):
            record_update(con, pid, stages[n_done], "Started", pm, today=today, at=t)
    # Replaying history creates noisy alerts; keep only the confirmations, then add the live event.
    con.execute("DELETE FROM notifications")
    for p in projects_for(con, {"role": "factory_manager"}):
        promised = date.fromisoformat(p["promised_date"])
        notify(con, "customer", p["customer_name"], p["project_id"], "Order confirmed",
               f"Your order {p['project_id']} ({p['quantity']} x {p['part_name']}) is confirmed. "
               f"Promised delivery: {promised:%d %b %Y}.")
        notify(con, "project_manager", p["project_manager"], p["project_id"], "New project assigned",
               f"{p['project_id']}: {p['quantity']} x {p['part_name']} for {p['customer_name']}, due {promised:%d %b %Y}.")
    con.execute("UPDATE projects SET status = 'In progress' WHERE status = 'At risk'")
    for pid, pm, t in pending_extra:
        record_update(con, pid, "Quality Inspection", "Rework needed", pm, delay_days=2,
                      note_internal="Weld distortion on 1.2 mm panels, 14 of 80 out of flatness",
                      note_customer="Extra quality checks are being done on your panels.",
                      today=today, at=t + timedelta(hours=3))
    con.commit()
    return True
