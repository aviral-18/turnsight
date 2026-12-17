"""API: validation, simulate, Monte Carlo job + cache, copilot SSE (in-process TestClient with the real process pool)."""
from __future__ import annotations

import json
import os
import time

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("TURNSIGHT_WORKERS", "2")
os.environ["TURNSIGHT_LLM"] = "mock"

from turnsight.api.app import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert "X-Response-Time-ms" in r.headers and "X-Request-ID" in r.headers


def test_simulate_matches_engine(client):
    r = client.post("/simulate", json={})
    assert r.status_code == 200
    d = r.json()
    assert d["tat_min"] == pytest.approx(43.75, abs=0.01)  # deterministic LCC baseline (see metrics.json validation)
    assert d["critical_path"][0] == "PAX_DOOR_1L" and d["critical_path"][-1] == "DOORS_CLOSED"


@pytest.mark.parametrize("bad", [{"scenario": {"doors": 3}}, {"scenario": {"pax": 999}}, {"scenario": {"warp": 1}},
                                 {"scenario": {"forced_delays": {"catering": 500}}}])
def test_simulate_rejects_invalid(client, bad):
    assert client.post("/simulate", json=bad).status_code == 422


def test_montecarlo_job_and_cache(client):
    body = {"runs": 4000, "seed": 9}
    j = client.post("/montecarlo", json=body).json()
    for _ in range(200):
        s = client.get(f"/montecarlo/{j['job_id']}").json()
        if s["status"] == "done":
            break
        time.sleep(0.05)
    assert s["status"] == "done" and s["result"]["runs"] == 4000 and s["runs_per_s"] > 0
    again = client.post("/montecarlo", json=body).json()
    assert again["cached"] and again["job_id"] == j["job_id"]


def test_assumptions_filter(client):
    d = client.get("/assumptions", params={"confidence": "engineering_estimate"}).json()
    assert d["count"] > 0 and all(a["confidence"] == "engineering_estimate" for a in d["assumptions"])


def test_copilot_sse(client):
    with client.stream("POST", "/copilot/chat", json={"message": "What's the P95 for the baseline turn?", "provider": "mock"}) as r:
        events = [line.split(":", 1)[1].strip() for line in r.iter_lines() if line.startswith("event:")]
        assert r.status_code == 200
    assert events[0] == "guard" and "tool_result" in events and events[-1] == "done"


def test_copilot_rejects_empty(client):
    assert client.post("/copilot/chat", json={"message": ""}).status_code == 422
