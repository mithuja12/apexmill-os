"""Read-only access to the shared factory.yaml (Person A's modules use this; never writes the file)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
FACTORY_YAML = ROOT / "factory.yaml"


@lru_cache(maxsize=1)
def load_factory() -> dict:
    with open(FACTORY_YAML, encoding="utf-8") as f:
        return yaml.safe_load(f)


def stage_names() -> list[str]:
    return [s["name"] for s in load_factory()["stages"]]


def stages_by_name() -> dict[str, dict]:
    return {s["name"]: s for s in load_factory()["stages"]}


def material_names() -> list[str]:
    return list(load_factory()["materials"].keys())
