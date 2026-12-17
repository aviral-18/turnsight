"""Request/response schemas (Pydantic v2). The turn itself is the domain `Scenario` model (extra fields forbidden)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..scenario import Scenario, Strategy, baseline


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SimulateRequest(_Strict):
    scenario: Scenario = Field(default_factory=baseline)
    deterministic: bool = Field(True, description="Nominal durations, no disruptions; false = one sampled run")
    seed: int = Field(0, ge=0, le=2**31 - 1)


class MonteCarloRequest(_Strict):
    scenario: Scenario = Field(default_factory=baseline)
    runs: int = Field(10_000, ge=100, le=200_000)
    seed: int = Field(2026, ge=0, le=2**31 - 1)
    targets: list[float] = Field(default_factory=lambda: [35, 40, 45, 50], max_length=10)


class JobInfo(BaseModel):
    job_id: str
    status: Literal["queued", "running", "done", "error"]
    cached: bool = False
    progress: float = 0.0
    result: dict[str, Any] | None = None
    error: str | None = None
    wall_seconds: float | None = None
    runs_per_s: float | None = None


class CompareRequest(_Strict):
    baseline: Scenario = Field(default_factory=baseline)
    alternatives: list[Scenario] = Field(..., min_length=1, max_length=6)
    runs: int = Field(10_000, ge=500, le=50_000)
    seed: int = Field(2026, ge=0, le=2**31 - 1)


class SensitivityRequest(_Strict):
    scenario: Scenario = Field(default_factory=baseline)
    method: Literal["tornado", "rank", "sobol"] = "tornado"
    n: int = Field(4000, ge=256, le=20_000, description="Runs per tornado arm / rank-correlation runs / Sobol base N")


class TurnOptRequest(_Strict):
    scenario: Scenario = Field(default_factory=baseline)


class BankRequest(_Strict):
    pools: dict[Literal["belt_loader", "catering_truck", "fuel_bowser", "cleaning_crew"], int] | None = None
    det_time: float = Field(5.0, ge=0.5, le=20.0, description="CP-SAT deterministic work budget")
    replications: int = Field(100, ge=10, le=300)


class BoardingRequest(_Strict):
    strategy: Strategy = "back_to_front"
    doors: Literal[1, 2] = 1
    pax: int = Field(198, ge=1, le=220)
    seed: int = Field(1, ge=0, le=2**31 - 1)


class ChatRequest(_Strict):
    message: str = Field(..., min_length=1, max_length=2000)
    provider: Literal["mock", "anthropic", "openai", "gemini"] | None = None
