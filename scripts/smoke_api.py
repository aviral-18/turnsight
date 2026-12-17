"""P7 smoke test: start the API with uvicorn, call every endpoint, record latencies in metrics.json['api'].

    python scripts/smoke_api.py            (starts its own server on :8765)
    python scripts/smoke_api.py --url URL  (tests a running server, e.g. a deployment)
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from turnsight.metrics import update_metrics  # noqa: E402


def sse(client: httpx.Client, method: str, url: str, **kw) -> tuple[list[tuple[str, str]], float, float | None]:
    """Collect SSE events; returns (events, total ms, ms to first event)."""
    t0 = time.perf_counter()
    first = None
    events, ev = [], None
    with client.stream(method, url, timeout=300, **kw) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if line.startswith("event:"):
                ev = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                if first is None:
                    first = (time.perf_counter() - t0) * 1000
                events.append((ev or "message", line.split(":", 1)[1].strip()))
    return events, (time.perf_counter() - t0) * 1000, first


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None)
    a = ap.parse_args()
    proc = None
    url = a.url or "http://127.0.0.1:8765"
    if not a.url:
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "turnsight.api.app:app", "--port", "8765", "--log-level", "warning"],
                                cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
                                env={**__import__("os").environ, "TURNSIGHT_LLM": "mock"})
    results: dict[str, dict] = {}
    try:
        c = httpx.Client(base_url=url, timeout=300)
        t0 = time.perf_counter()
        while True:
            try:
                if c.get("/health").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.perf_counter() - t0 > 120:
                raise RuntimeError("server did not start")
            time.sleep(0.5)
        startup_s = time.perf_counter() - t0

        def call(name: str, method: str, path: str, expect: int = 200, **kw):
            t = time.perf_counter()
            r = c.request(method, path, **kw)
            ms = (time.perf_counter() - t) * 1000
            ok = r.status_code == expect
            results[name] = {"method": method, "path": path, "status": r.status_code, "ok": ok, "client_ms": round(ms, 1),
                             "server_ms": float(r.headers.get("X-Response-Time-ms", "nan"))}
            print(f"{'OK ' if ok else 'BAD'} {method:4s} {path:28s} {r.status_code}  {ms:8.1f} ms")
            return r.json() if r.headers.get("content-type", "").startswith("application/json") else None

        call("health", "GET", "/health")
        call("assumptions", "GET", "/assumptions")
        call("scenarios", "GET", "/scenarios")
        call("layout", "GET", "/layout")
        call("simulate", "POST", "/simulate", json={})
        call("simulate_dual_door", "POST", "/simulate", json={"scenario": {"stand": "remote", "doors": 2}, "deterministic": False, "seed": 3})
        call("simulate_invalid", "POST", "/simulate", expect=422, json={"scenario": {"doors": 3}})
        # Monte Carlo: async job + SSE progress, then cache hit
        body = {"runs": 50000, "seed": 2026}
        t = time.perf_counter()
        j = call("montecarlo_submit", "POST", "/montecarlo", json=body)
        evs, _, _ = sse(c, "GET", f"/montecarlo/{j['job_id']}/events")
        res = c.get(f"/montecarlo/{j['job_id']}").json()
        mc_ms = (time.perf_counter() - t) * 1000
        results["montecarlo_50k_end_to_end"] = {"ok": res["status"] == "done", "client_ms": round(mc_ms, 1),
                                                "progress_events": sum(e == "progress" for e, _ in evs),
                                                "runs_per_s": res["runs_per_s"], "p95": res["result"]["p95"]}
        print(f"     MC 50k end-to-end {mc_ms:.0f} ms, {res['runs_per_s']} runs/s, {len(evs)} SSE events")
        j2 = call("montecarlo_cached", "POST", "/montecarlo", json=body)
        results["montecarlo_cached"]["cached"] = j2["cached"]
        call("compare", "POST", "/compare", json={"alternatives": [{"stand": "remote", "doors": 2}], "runs": 10000})
        call("sensitivity_tornado", "POST", "/sensitivity", json={"method": "tornado", "n": 2000})
        call("sensitivity_sobol", "POST", "/sensitivity", json={"method": "sobol", "n": 1024})
        call("optimize_turn", "POST", "/optimize/turn", json={})
        call("optimize_bank", "POST", "/optimize/bank", json={"det_time": 2.0, "replications": 50})
        call("bank_precomputed", "GET", "/bank")
        call("resources_sizing", "GET", "/resources/sizing")
        call("boarding_simulate", "POST", "/boarding/simulate", json={"strategy": "steffen", "doors": 2})
        call("boarding_results", "GET", "/boarding/results")
        call("metrics", "GET", "/metrics")
        evs, ms, first = sse(c, "POST", "/copilot/chat", json={"message": "Why is cleaning on the critical path?", "provider": "mock"})
        done = json.loads(next(d for e, d in evs if e == "done"))
        results["copilot_chat_sse"] = {"ok": done["status"] == "ok", "client_ms": round(ms, 1), "first_event_ms": round(first or 0, 1),
                                       "events": len(evs), "tools": [t["tool"] for t in done["trace"]]}
        print(f"OK  POST /copilot/chat (SSE)          {ms:8.1f} ms, first event {first:.0f} ms, {len(evs)} events")
    finally:
        if proc:
            proc.terminate()
            proc.wait(timeout=30)
    ok = all(v.get("ok") for v in results.values())
    update_metrics({"api": {"all_ok": ok, "startup_s": round(startup_s, 1), "endpoints": results,
                            "note": "local smoke test, mock LLM, single machine; latencies include process-pool compute"}})
    print("ALL OK" if ok else "FAILURES: " + ", ".join(k for k, v in results.items() if not v.get("ok")))
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
