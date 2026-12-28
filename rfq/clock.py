"""One 'today' for the whole app (Person A).

The simulation runs in its own calendar (factory.promise.today(), 2026-09-13 in the demo scenario).
Every date picker, lead-time calculation and project date uses this, so quotes, projects and
Promise Check all agree. Falls back to the real date if Person B's module is not available.
"""
from __future__ import annotations

from datetime import date, datetime


def today() -> date:
    try:
        from factory.promise import today as sim_today

        return sim_today()
    except Exception:  # B's module missing or failing: use the real clock
        return date.today()


def now() -> datetime:
    """Simulation date with the real time of day (for timestamps on updates and notifications)."""
    return datetime.combine(today(), datetime.now().time()).replace(microsecond=0)
