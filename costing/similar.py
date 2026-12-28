"""Similar past jobs from Person B's data/orders.csv (Person A). Deterministic pandas; no AI."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from contracts import ORDERS_CSV, OrderSpec
from costing.factory_config import ROOT


@dataclass
class SimilarSummary:
    n: int
    late_pct: float
    rework_pct: float
    avg_lead_days: float | None
    table: pd.DataFrame


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z]+", str(text).lower()) if len(t) > 2}


def load_history(path: Path | None = None) -> pd.DataFrame | None:
    p = path or (ROOT / ORDERS_CSV)
    if not p.exists():
        return None
    return pd.read_csv(p)


def find_similar(spec: OrderSpec, history: pd.DataFrame, k: int = 10) -> SimilarSummary | None:
    if history is None or history.empty:
        return None
    df = history.copy()
    want = _tokens(spec.part_name)
    df["_name"] = df["part_name"].map(lambda n: len(want & _tokens(n)) / max(len(want), 1))
    df["_mat"] = (df["material"] == spec.material).astype(float)
    df["_qty"] = df["quantity"].map(lambda q: 1 / (1 + abs(math.log(max(q, 1) / max(spec.quantity, 1)))))
    df["similarity"] = 0.5 * df["_mat"] + 0.3 * df["_name"] + 0.2 * df["_qty"]
    top = df.sort_values("similarity", ascending=False).head(k)

    lead = None
    if {"release_date", "completion_date"} <= set(top.columns):
        d = (pd.to_datetime(top["completion_date"], errors="coerce")
             - pd.to_datetime(top["release_date"], errors="coerce")).dt.days
        lead = float(d.mean()) if d.notna().any() else None
    on_time = top["on_time"].astype(str).str.lower().isin(["true", "1", "yes"])
    cols = [c for c in ["order_id", "customer", "part_name", "material", "quantity", "on_time", "rework_count",
                        "similarity"] if c in top.columns]
    return SimilarSummary(
        n=len(top),
        late_pct=float((~on_time).mean() * 100),
        rework_pct=float((top["rework_count"] > 0).mean() * 100),
        avg_lead_days=lead,
        table=top[cols].round({"similarity": 2}).reset_index(drop=True),
    )
