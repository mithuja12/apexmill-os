"""Shared data contracts between Person A (RFQ / costing) and Person B (simulation / process mining).

Rules:
- Change this file only by agreement between both people.
- Only ADD fields (with defaults). Never rename or remove a field.
- Gemini fills OrderSpec (extraction) and words LateOrderFacts (explanation).
  Every number here comes from Python / SimPy / PM4Py, never from Gemini.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

# Column names of the CSV files Person B generates in data/.
ORDERS_CSV = "data/orders.csv"
EVENT_LOG_CSV = "data/event_log.csv"

ORDER_COLUMNS = [
    "order_id", "customer", "part_name", "material", "quantity",
    "release_date", "due_date", "completion_date", "on_time",
    "rework_count", "is_rush", "total_cost",
    "thickness_mm",   # added with OrderSpec.thickness_mm
]
EVENT_LOG_COLUMNS = [
    "case_id",      # order_id
    "activity",     # stage name from factory.yaml
    "start_time",   # ISO datetime
    "end_time",     # ISO datetime
    "resource",     # machine id, e.g. "CNC Milling#1"
    "is_rework",    # bool: this visit is a rework pass
]


@dataclass
class OrderSpec:
    """A new order request. Produced by Person A (RFQ form / Gemini extraction), consumed by Person B."""
    part_name: str
    material: str                     # a key of factory.yaml materials, e.g. "SS 304", "SS 316", "SS 430"
    quantity: int
    requested_due_date: date
    customer: str = "New customer"
    operations: list[str] = field(default_factory=list)  # stage names from factory.yaml; empty = standard route
    tolerance_mm: float | None = None
    surface_finish: str | None = None
    is_rush: bool = False
    notes: str = ""
    thickness_mm: float | None = None   # sheet thickness; <= 1.5 mm triggers the thin-sheet weld problem


@dataclass
class DelayedOrder:
    """An existing order that gets pushed late if the new order is accepted."""
    order_id: str
    customer: str
    due_date: date
    expected_completion: date
    delay_days: float


@dataclass
class SimResult:
    """Output of Person B's Promise Check (Monte Carlo over the SimPy factory)."""
    n_runs: int
    on_time_probability: dict[date, float]   # candidate delivery date -> P(finish by that date)
    p50_completion: date
    p90_completion: date
    delayed_orders: list[DelayedOrder] = field(default_factory=list)
    bottleneck_stage: str = ""
    expected_rework_passes: float = 0.0
    scenario: str = "baseline"


@dataclass
class LateOrderFacts:
    """Facts about one late order, computed in Python, handed to Gemini to write the explanation."""
    order_id: str
    days_late: float
    slowest_stage: str
    wait_hours_by_stage: dict[str, float]
    rework_stages: list[str]
    queue_ahead_at_bottleneck: int
    planted_problems_hit: list[str] = field(default_factory=list)
