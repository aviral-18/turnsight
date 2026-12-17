"""Load the assumptions register and precedence graph; sample parameters reproducibly."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"
REPORTS = ROOT / "reports"

# Which parameter groups feed which sensitivity study.
SCOPE_BY_GROUP = {
    "aircraft": "tat", "passenger": "tat", "catering": "tat", "cleaning": "tat", "fuel": "tat",
    "water_waste": "tat", "cargo": "tat", "dispatch": "tat", "disruption": "tat", "general": "tat",
    "boarding_model": "boarding", "bank": "bank", "business": "business", "geometry": "none",
}
# Parameters that are scenario levers or variant-only; covered by scenario comparisons rather than TAT sensitivity.
LEVERS = {"cleaning_crew_size", "seats_a320neo", "fste_1r_full", "fste_4r_full",
          "cleaning_validation_min", "cleaning_validation_outstation_min", "uld_min_per_container",
          "uld_containers_per_hold", "boarding_rate_airbus", "ab_door_headway_s", "ab_dual_door_split_row",
          "seats_a321neo", "seat_rows_a321neo"}


@dataclass
class Param:
    name: str
    value: Any
    distribution: dict
    unit: str
    source: str
    confidence: str
    group: str
    description: str
    spread: str | None = None

    @property
    def dist_type(self) -> str:
        return self.distribution.get("type", "fixed")

    @property
    def scope(self) -> str:
        return SCOPE_BY_GROUP.get(self.group, "none")

    @property
    def in_sensitivity(self) -> bool:
        if self.name in LEVERS and self.dist_type == "fixed":
            return self.scope in ("bank", "business")
        if self.scope == "none":
            return False
        return self.confidence == "engineering_estimate" or self.dist_type != "fixed"

    @property
    def value_str(self) -> str:
        return str(self.value)

    def bounds(self) -> tuple[float, float]:
        """Low/high used by OAT tornado and Sobol: P5/P95 of the distribution, or ±25 % for fixed estimates."""
        d = self.distribution
        t = self.dist_type
        if t == "triangular":
            return float(d["low"]), float(d["high"])
        if t == "lognormal":
            mu, s = _ln_params(d["mean"], d["cv"])
            return float(math.exp(mu - 1.645 * s)), float(math.exp(mu + 1.645 * s))
        if t == "bernoulli":
            return 0.0, min(1.0, 2.0 * float(d["p"]))
        v = float(self.value)
        return 0.75 * v, 1.25 * v

    def sample(self, n: int, rng: np.random.Generator) -> np.ndarray:
        d = self.distribution
        t = self.dist_type
        if t == "fixed":
            return np.full(n, float(self.value) if not isinstance(self.value, list) else np.nan)
        if t == "lognormal":
            mu, s = _ln_params(d["mean"], d["cv"])
            return rng.lognormal(mu, s, n)
        if t == "triangular":
            if d["low"] == d["high"]:
                return np.full(n, float(d["mode"]))
            return rng.triangular(d["low"], d["mode"], d["high"], n)
        if t == "bernoulli":
            return (rng.random(n) < d["p"]).astype(float)
        raise ValueError(f"unknown distribution {t} for {self.name}")

    def nominal(self) -> float:
        """Deterministic value: `value` for continuous params, 0 for disruption occurrence (no disruption)."""
        if self.dist_type == "bernoulli":
            return 0.0
        return float(self.value)

    def to_dict(self) -> dict:
        return {
            "name": self.name, "value": self.value, "distribution": self.distribution, "unit": self.unit,
            "source": self.source, "confidence": self.confidence, "group": self.group,
            "description": self.description, "spread": self.spread, "in_sensitivity": self.in_sensitivity,
            "sensitivity_scope": self.scope if self.in_sensitivity else None,
        }


def _ln_params(mean: float, cv: float) -> tuple[float, float]:
    s = math.sqrt(math.log(1.0 + cv * cv))
    return math.log(mean) - 0.5 * s * s, s


@dataclass
class Assumptions:
    params: dict[str, Param]
    meta: dict = field(default_factory=dict)

    def __getitem__(self, k: str) -> Param:
        return self.params[k]

    def v(self, k: str) -> Any:
        return self.params[k].value

    def tat_sensitivity_params(self) -> list[str]:
        return [n for n, p in self.params.items() if p.in_sensitivity and p.scope == "tat"]


@lru_cache(maxsize=1)
def load_assumptions() -> Assumptions:
    raw = yaml.safe_load((CONFIG / "assumptions.yaml").read_text(encoding="utf-8"))
    params = {}
    for name, d in raw["parameters"].items():
        for req in ("value", "distribution", "unit", "source", "confidence"):
            if req not in d:
                raise ValueError(f"assumption {name} missing '{req}'")
        if d["confidence"] not in ("sourced", "derived", "engineering_estimate"):
            raise ValueError(f"assumption {name}: bad confidence {d['confidence']}")
        params[name] = Param(name=name, value=d["value"], distribution=d["distribution"], unit=d["unit"],
                             source=d["source"], confidence=d["confidence"], group=d.get("group", "general"),
                             description=d.get("description", ""), spread=d.get("spread"))
    return Assumptions(params=params, meta=raw.get("meta", {}))


@lru_cache(maxsize=1)
def load_precedence() -> dict:
    return yaml.safe_load((CONFIG / "precedence.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_scenarios() -> dict:
    return yaml.safe_load((CONFIG / "scenarios.yaml").read_text(encoding="utf-8"))
