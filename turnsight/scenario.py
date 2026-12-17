"""Scenario object: everything a planner can change about one turn. Validated with Pydantic v2."""
from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .config import load_assumptions, load_scenarios

Strategy = Literal["random", "back_to_front", "outside_in", "reverse_pyramid", "steffen"]
DISRUPTIONS = ("late_bowser", "late_catering", "prm", "no_show_offload", "late_loadsheet")
FORCED_DELAY_KEYS = ("catering", "bowser", "loadsheet", "bags")


class Scenario(BaseModel):
    """One turnaround configuration. Field ranges reject physically impossible scenarios."""

    model_config = ConfigDict(extra="forbid")

    label: str = "CUSTOM"
    aircraft: Literal["A321neo", "A320neo"] = "A321neo"
    pax: int | None = Field(None, ge=0, le=244, description="Fixed pax count; None = seats x sampled load factor")
    stand: Literal["contact", "remote"] = "contact"
    doors: Literal[1, 2] = 1
    boarding_strategy: Strategy = "back_to_front"
    boarding_source: Literal["agent_model", "airbus_rate"] = "agent_model"
    fste_1r: int | None = Field(None, ge=0, le=20, description="None = LCC estimate fste_1r_lcc")
    fste_4r: int | None = Field(None, ge=0, le=20, description="None = LCC estimate fste_4r_lcc")
    catering_trucks: int = Field(1, ge=1, le=2)
    cleaning_crew_size: int = Field(4, ge=1, le=10)
    cleaning_fixed_min: float | None = Field(None, ge=0, le=60)
    fuel: bool = True
    fuel_uplift_l: float | None = Field(None, ge=0, le=32_450)
    fuel_with_pax: bool = False
    water_lav: bool = True
    cargo_mode: Literal["bulk", "uld"] = "bulk"
    belt_loaders: int = Field(1, ge=1, le=4)
    chocks_gpu: bool = True
    disruptions: bool = True
    disruption_toggles: dict[str, bool] = Field(default_factory=dict)
    forced_delays: dict[str, float] = Field(default_factory=dict, description="Forced extra minutes, e.g. {'catering': 10}")
    param_overrides: dict[str, float] = Field(default_factory=dict)
    airbus_trt_min: float | None = None

    @model_validator(mode="after")
    def _check(self) -> "Scenario":
        A = load_assumptions()
        seats = A.v("seats_a321neo") if self.aircraft == "A321neo" else A.v("seats_a320neo")
        if self.pax is not None and self.pax > seats and self.boarding_source == "agent_model":
            raise ValueError(f"pax {self.pax} exceeds {seats} seats of the {self.aircraft}")
        for k in self.disruption_toggles:
            if k not in DISRUPTIONS:
                raise ValueError(f"unknown disruption '{k}'; valid: {DISRUPTIONS}")
        for k, v in self.forced_delays.items():
            if k not in FORCED_DELAY_KEYS:
                raise ValueError(f"unknown forced delay '{k}'; valid: {FORCED_DELAY_KEYS}")
            if not 0 <= v <= 120:
                raise ValueError(f"forced delay {k}={v} min outside 0-120")
        for k in self.param_overrides:
            if k not in A.params:
                raise ValueError(f"unknown parameter override '{k}'")
        if self.fste(1) == 0 and self.fste(4) == 0 and self.catering_trucks > 1:
            raise ValueError("no catering load but more than one catering truck")
        return self

    @property
    def seats(self) -> int:
        A = load_assumptions()
        return int(A.v("seats_a321neo") if self.aircraft == "A321neo" else A.v("seats_a320neo"))

    def fste(self, door: int) -> float:
        v = self.fste_1r if door == 1 else self.fste_4r
        if v is not None:
            return float(v)
        name = "fste_1r_lcc" if door == 1 else "fste_4r_lcc"
        return float(self.param_overrides.get(name, load_assumptions().v(name)))

    def disruption_on(self, name: str) -> bool:
        if name in self.disruption_toggles:
            return self.disruption_toggles[name]
        return self.disruptions

    def flags(self) -> dict:
        """Fields referenced by `when:` conditions in precedence.yaml."""
        return {"doors": self.doors, "fuel": self.fuel, "fuel_with_pax": self.fuel_with_pax,
                "water_lav": self.water_lav, "cat_1r": self.fste(1) > 0, "cat_4r": self.fste(4) > 0,
                "stand": self.stand}

    def key(self) -> str:
        """Stable hash for caching (label excluded)."""
        d = self.model_dump(exclude={"label"})
        return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:16]

    def with_overrides(self, **kw) -> "Scenario":
        d = self.model_dump()
        d.update(kw)
        return Scenario(**d)


def baseline() -> Scenario:
    S = load_scenarios()
    return Scenario(**S["baseline"])


def validation(name: str) -> Scenario:
    S = load_scenarios()
    return Scenario(**S["validation"][name])


def improvement(name: str) -> Scenario:
    S = load_scenarios()
    imp = S["improvements"][name]
    return baseline().with_overrides(label=imp["label"], **imp["overrides"])


def improvement_names() -> list[str]:
    return list(load_scenarios()["improvements"].keys())
