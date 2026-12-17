"""reports/metrics.json is the single store for every reported number."""
from __future__ import annotations

import json
from typing import Any

from .config import REPORTS

PATH = REPORTS / "metrics.json"


def load_metrics() -> dict[str, Any]:
    if PATH.exists():
        return json.loads(PATH.read_text(encoding="utf-8"))
    return {}


def update_metrics(patch: dict[str, Any]) -> dict[str, Any]:
    m = load_metrics()
    m.update(patch)
    REPORTS.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(m, indent=2, default=float), encoding="utf-8")
    return m
