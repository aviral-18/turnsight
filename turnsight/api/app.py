"""TurnSight API (FastAPI). Run:  uvicorn turnsight.api.app:app --port 8000

CPU-heavy work (Monte Carlo chunks, comparisons, sensitivity, CP-SAT) runs in a process pool so the event loop
stays responsive. Monte Carlo is an async job: POST returns a job id (= scenario/run/seed hash, so identical
requests hit the cache), progress streams over SSE.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import sys
import time
import uuid
from concurrent.futures import ProcessPoolExecutor
from contextlib import asynccontextmanager
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sse_starlette.sse import EventSourceResponse
from starlette.concurrency import iterate_in_threadpool, run_in_threadpool

from ..boarding import BoardingParams, Cabin, simulate as board_sim
from ..config import REPORTS, load_assumptions, load_scenarios
from ..engine import simulate_turn
from ..metrics import load_metrics
from ..network import build_network
from ..scenario import Scenario, baseline, improvement, improvement_names, validation
from . import workers
from .schemas import (BankRequest, BoardingRequest, ChatRequest, CompareRequest, JobInfo, MonteCarloRequest,
                      SensitivityRequest, SimulateRequest, TurnOptRequest)

VERSION = "1.0.0"


# ----------------------------------------------------------------------------- structured logging
class JsonFormatter(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        d = {"ts": round(r.created, 3), "level": r.levelname, "logger": r.name, "msg": r.getMessage()}
        d.update(getattr(r, "extra_fields", {}))
        return json.dumps(d)


log = logging.getLogger("turnsight.api")
if not log.handlers:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    log.addHandler(h)
    log.setLevel(logging.INFO)
    log.propagate = False


def _jsonable(x: Any) -> Any:
    if isinstance(x, dict):
        return {str(k) if not isinstance(k, str) else k: _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    if isinstance(x, np.ndarray):
        return x.tolist()
    if isinstance(x, (np.floating,)):
        return float(x)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x


# ----------------------------------------------------------------------------- app state
class State:
    pool: ProcessPoolExecutor | None = None
    jobs: dict[str, dict] = {}
    started = time.time()


S = State()


@asynccontextmanager
async def lifespan(app: FastAPI):
    workers_n = int(os.getenv("TURNSIGHT_WORKERS", max(1, (os.cpu_count() or 2) - 1)))
    S.pool = ProcessPoolExecutor(max_workers=workers_n)
    # warm the pool (imports numpy/simpy/ortools once per worker)
    await asyncio.gather(*[asyncio.get_running_loop().run_in_executor(S.pool, workers.mc_chunk, baseline().model_dump(), 100, 1)
                           for _ in range(workers_n)])
    log.info("startup", extra={"extra_fields": {"workers": workers_n, "version": VERSION}})
    yield
    S.pool.shutdown(cancel_futures=True)


app = FastAPI(title="TurnSight API", version=VERSION, lifespan=lifespan,
              description="Aircraft turnaround simulator & optimiser. All results are model outputs.")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("TURNSIGHT_CORS", "*").split(","), allow_methods=["*"],
                   allow_headers=["*"], expose_headers=["X-Request-ID", "X-Response-Time-ms"])


@app.middleware("http")
async def timing(request: Request, call_next):
    rid = request.headers.get("x-request-id", uuid.uuid4().hex[:12])
    t0 = time.perf_counter()
    try:
        resp = await call_next(request)
    except Exception as e:  # noqa: BLE001
        log.exception("unhandled", extra={"extra_fields": {"rid": rid, "path": request.url.path}})
        resp = JSONResponse({"detail": f"internal error: {type(e).__name__}"}, status_code=500)
    ms = (time.perf_counter() - t0) * 1000
    resp.headers["X-Request-ID"] = rid
    resp.headers["X-Response-Time-ms"] = f"{ms:.1f}"
    log.info("request", extra={"extra_fields": {"rid": rid, "method": request.method, "path": request.url.path,
                                                "status": resp.status_code, "ms": round(ms, 1)}})
    return resp


async def in_pool(fn, *args):
    return await asyncio.get_running_loop().run_in_executor(S.pool, fn, *args)


# ----------------------------------------------------------------------------- basic
@app.get("/health")
async def health():
    return {"status": "ok", "version": VERSION, "uptime_s": round(time.time() - S.started, 1),
            "workers": S.pool._max_workers if S.pool else 0, "jobs": len(S.jobs)}  # noqa: SLF001


@app.get("/metrics")
async def metrics():
    return load_metrics()


@app.get("/scenarios")
async def scenarios():
    sc = load_scenarios()
    return {"baseline": baseline().model_dump(),
            "improvements": {n: {"label": sc["improvements"][n]["label"], "cost_class": sc["improvements"][n].get("cost_class"),
                                 "scenario": improvement(n).model_dump()} for n in improvement_names()},
            "validation": {n: validation(n).model_dump() for n in sc["validation"]}}


@app.get("/assumptions")
async def assumptions(group: str | None = None, confidence: str | None = None, q: str | None = None):
    A = load_assumptions()
    mc = load_metrics().get("mc", {})
    tor = {t["param"]: i + 1 for i, t in enumerate(sorted(mc.get("tornado", []), key=lambda t: -t["swing_p95"]))}
    swing = {t["param"]: t["swing_p95"] for t in mc.get("tornado", [])}
    sob = {s["param"]: s["ST"] for s in mc.get("sobol", {}).get("indices", [])}
    rows = []
    for name, p in A.params.items():
        d = p.to_dict()
        d.update({"tornado_rank": tor.get(name), "tornado_swing_p95_min": swing.get(name), "sobol_ST": sob.get(name)})
        if group and p.group != group:
            continue
        if confidence and p.confidence != confidence:
            continue
        if q and q.lower() not in f"{name} {p.description} {p.source}".lower():
            continue
        rows.append(d)
    counts: dict[str, int] = {}
    for p in A.params.values():
        counts[p.confidence] = counts.get(p.confidence, 0) + 1
    return {"count": len(rows), "totals_by_confidence": counts, "groups": sorted({p.group for p in A.params.values()}),
            "assumptions": _jsonable(rows)}


@app.get("/layout")
async def layout():
    A = load_assumptions()
    return {k: A.v(k) for k, p in A.params.items() if p.group in ("geometry", "aircraft")}


# ----------------------------------------------------------------------------- simulation
@app.post("/simulate")
async def simulate(req: SimulateRequest):
    def run():
        net = build_network(req.scenario, R=1, seed=req.seed, deterministic=req.deterministic)
        return simulate_turn(net)
    out = await run_in_threadpool(run)
    return _jsonable(out)


def _mc_key(req: MonteCarloRequest) -> str:
    raw = json.dumps({"s": req.scenario.key(), "n": req.runs, "seed": req.seed, "t": sorted(req.targets)})
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


async def _run_mc(job_id: str, req: MonteCarloRequest) -> None:
    job = S.jobs[job_id]
    job["status"] = "running"
    t0 = time.perf_counter()
    n_chunks = max(1, min(16, req.runs // 2000))
    sizes = [req.runs // n_chunks + (1 if i < req.runs % n_chunks else 0) for i in range(n_chunks)]
    scn = req.scenario.model_dump()
    try:
        futs = [asyncio.ensure_future(in_pool(workers.mc_chunk, scn, n, req.seed + 7919 * i)) for i, n in enumerate(sizes)]
        chunks = [None] * n_chunks
        done = 0
        for i, f in enumerate(futs):
            chunks[i] = await f
            done += 1
            job["progress"] = done / n_chunks
            job["event"].set()
        res = await run_in_threadpool(workers.mc_aggregate, chunks, req.targets)
        wall = time.perf_counter() - t0
        res.update({"scenario": req.scenario.label, "scenario_key": req.scenario.key(), "seed": req.seed, "chunks": n_chunks})
        job.update(status="done", result=_jsonable(res), wall_seconds=round(wall, 3), runs_per_s=round(req.runs / wall))
        log.info("mc_done", extra={"extra_fields": {"job": job_id, "runs": req.runs, "wall_s": round(wall, 3),
                                                    "runs_per_s": round(req.runs / wall)}})
    except Exception as e:  # noqa: BLE001
        job.update(status="error", error=str(e))
    job["event"].set()


@app.post("/montecarlo", response_model=JobInfo)
async def montecarlo(req: MonteCarloRequest):
    key = _mc_key(req)
    job = S.jobs.get(key)
    if job and job["status"] in ("queued", "running", "done"):
        return _job_info(key, cached=job["status"] == "done")
    S.jobs[key] = {"status": "queued", "progress": 0.0, "event": asyncio.Event(), "created": time.time()}
    asyncio.create_task(_run_mc(key, req))
    return _job_info(key)


def _job_info(key: str, cached: bool = False) -> JobInfo:
    j = S.jobs[key]
    return JobInfo(job_id=key, status=j["status"], cached=cached, progress=j.get("progress", 0.0),
                   result=j.get("result"), error=j.get("error"), wall_seconds=j.get("wall_seconds"),
                   runs_per_s=j.get("runs_per_s"))


@app.get("/montecarlo/{job_id}", response_model=JobInfo)
async def montecarlo_get(job_id: str):
    if job_id not in S.jobs:
        raise HTTPException(404, "unknown job id")
    return _job_info(job_id)


@app.get("/montecarlo/{job_id}/events")
async def montecarlo_events(job_id: str):
    if job_id not in S.jobs:
        raise HTTPException(404, "unknown job id")

    async def gen():
        while True:
            j = S.jobs[job_id]
            if j["status"] in ("done", "error"):
                yield {"event": j["status"], "data": json.dumps({"progress": 1.0, "wall_seconds": j.get("wall_seconds"),
                                                                 "runs_per_s": j.get("runs_per_s"), "error": j.get("error")})}
                return
            yield {"event": "progress", "data": json.dumps({"progress": j.get("progress", 0.0)})}
            j["event"].clear()
            try:
                await asyncio.wait_for(j["event"].wait(), timeout=10)
            except asyncio.TimeoutError:
                pass
    return EventSourceResponse(gen())


@app.post("/compare")
async def compare(req: CompareRequest):
    out = await in_pool(workers.compare_job, req.baseline.model_dump(), [a.model_dump() for a in req.alternatives],
                        req.runs, req.seed)
    return _jsonable(out)


@app.post("/sensitivity")
async def sensitivity(req: SensitivityRequest):
    return _jsonable(await in_pool(workers.sensitivity_job, req.scenario.model_dump(), req.method, req.n))


# ----------------------------------------------------------------------------- optimisation
@app.post("/optimize/turn")
async def optimize_turn(req: TurnOptRequest):
    return _jsonable(await in_pool(workers.turn_opt_job, req.scenario.model_dump()))


@app.post("/optimize/bank")
async def optimize_bank(req: BankRequest):
    from ..optimize.bank import bank_settings
    pools = {**bank_settings()["pools"], **(req.pools or {})}
    for k, v in pools.items():
        if not 1 <= v <= 12:
            raise HTTPException(422, f"pool size {k}={v} outside 1-12")
    return _jsonable(await in_pool(workers.bank_job, pools, req.det_time, req.replications))


@app.get("/bank")
async def bank_precomputed():
    p = REPORTS / "bank.json"
    if not p.exists():
        raise HTTPException(404, "run scripts/run_optimize.py first")
    b = json.loads(p.read_text(encoding="utf-8"))
    o = load_metrics().get("optimizer", {}).get("bank", {})
    b["summary"] = {k: o.get(k) for k in ("cp_status", "cp_objective", "cp_best_bound", "chosen_policy", "selection_rule",
                                          "deterministic", "comparison_vs_fcfs", "replications")}
    b["summary"]["stochastic"] = {p: {k: v for k, v in s.items() if k != "utilisation"} for p, s in o.get("stochastic", {}).items()}
    return b


@app.get("/resources/sizing")
async def sizing(resource: str | None = None):
    o = load_metrics().get("optimizer", {})
    s = o.get("sizing", {})
    if resource:
        if resource not in s:
            raise HTTPException(404, f"unknown resource; valid: {sorted(s)}")
        s = {resource: s[resource]}
    return {"current_pools": o.get("bank", {}).get("pools"), "sizing": s,
            "knee_rule": "first unit count after which one more unit removes < 10% of the remaining FCFS delay",
            "source": "scripts/run_optimize.py"}


# ----------------------------------------------------------------------------- boarding lab
@app.post("/boarding/simulate")
async def boarding_simulate(req: BoardingRequest):
    def run():
        rng = np.random.default_rng(req.seed)
        return board_sim(req.strategy, req.doors, req.pax, rng, Cabin.a321neo(), BoardingParams.from_config(), record=True)
    return _jsonable(await run_in_threadpool(run))


@app.get("/boarding/results")
async def boarding_results():
    return load_metrics().get("boarding", {})


# ----------------------------------------------------------------------------- copilot
@app.post("/copilot/chat")
async def copilot_chat(req: ChatRequest):
    from ..copilot.graph import stream as copilot_stream

    def gen():
        for ev in copilot_stream(req.message, provider=req.provider):
            yield {"event": ev["event"], "data": json.dumps(_jsonable(ev.get("data")), default=str)}

    async def agen():
        try:
            async for ev in iterate_in_threadpool(gen()):
                yield ev
        except Exception as e:  # noqa: BLE001 - provider/network errors surface to the UI as an event
            log.exception("copilot_error")
            yield {"event": "error", "data": json.dumps({"detail": f"{type(e).__name__}: {e}"})}
    return EventSourceResponse(agen())
