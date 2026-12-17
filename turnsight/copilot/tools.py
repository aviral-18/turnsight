"""Copilot tools: thin, validated wrappers around the simulator / optimiser.

Every tool returns plain JSON (numbers rounded to 2 dp). These outputs are the ONLY numeric evidence the copilot
may cite: the faithfulness check in `guard.py` compares every number in an answer against them.
"""
from __future__ import annotations

import json
import time
from functools import lru_cache
from typing import Any, Callable, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..config import REPORTS, load_assumptions, load_precedence, load_scenarios
from ..metrics import load_metrics
from ..montecarlo import compare as mc_compare
from ..montecarlo import modal_path, quantile_ci
from ..montecarlo import run as mc_run
from ..network import build_network, critical_tasks, forward
from ..scenario import Scenario, Strategy, baseline, improvement, improvement_names
from ..sensitivity import tornado

RUNS_DEFAULT = 4000
SEED = 2026
COST_ORDER = ["procedure", "stand_policy", "labour", "equipment", "mixed"]
SHARED_RES = ("belt_loader", "catering_truck", "fuel_bowser", "cleaning_crew")


class ToolError(Exception):
    """Raised for invalid tool input; the message is shown to the model/user."""


def r2(x: float) -> float:
    return float(round(float(x), 2))


def mmss(minutes: float) -> str:
    s = int(round(minutes * 60))
    return f"{s // 60:02d}:{s % 60:02d}"


# ----------------------------------------------------------------------------- argument models
class ScenarioChanges(BaseModel):
    """Changes relative to the LCC baseline turn (A321neo 220Y, contact stand, 1 door, back-to-front)."""

    model_config = ConfigDict(extra="forbid")

    improvement: str | None = Field(None, description="Start from a named improvement preset instead of the baseline")
    stand: Literal["contact", "remote"] | None = None
    doors: Literal[1, 2] | None = Field(None, description="Boarding/deboarding doors: 1 (1L) or 2 (1L+4L)")
    boarding_strategy: Strategy | None = None
    catering_trucks: int | None = Field(None, ge=1, le=2)
    cleaning_crew_size: int | None = Field(None, ge=1, le=10)
    belt_loaders: int | None = Field(None, ge=1, le=4)
    fuel: bool | None = None
    fuel_with_pax: bool | None = None
    pax: int | None = Field(None, ge=0, le=244)
    disruptions: bool | None = Field(None, description="Random disruptions (late catering/bowser, PRM, offload, late loadsheet)")
    catering_late_min: float | None = Field(None, ge=0, le=120, description="Catering truck arrives this many minutes late")
    bowser_late_min: float | None = Field(None, ge=0, le=120)
    loadsheet_late_min: float | None = Field(None, ge=0, le=120)
    bags_late_min: float | None = Field(None, ge=0, le=120, description="Outbound bags reach the aircraft this much later")

    def to_scenario(self) -> Scenario:
        if self.improvement is not None and self.improvement not in improvement_names():
            raise ToolError(f"unknown improvement '{self.improvement}'; valid: {improvement_names()}")
        base = improvement(self.improvement) if self.improvement else baseline()
        kw: dict[str, Any] = {}
        for f in ("stand", "doors", "boarding_strategy", "catering_trucks", "cleaning_crew_size", "belt_loaders",
                  "fuel", "fuel_with_pax", "pax", "disruptions"):
            v = getattr(self, f)
            if v is not None:
                kw[f] = v
        forced = dict(base.forced_delays)
        for key in ("catering", "bowser", "loadsheet", "bags"):
            v = getattr(self, f"{key}_late_min")
            if v:
                forced[key] = float(v)
        if forced:
            kw["forced_delays"] = forced
        if kw.get("fuel") is False and kw.get("fuel_with_pax"):
            raise ToolError("fuel_with_pax requires fuel=true")
        kw["label"] = self.label(base.label)
        try:
            return base.with_overrides(**kw)
        except ValidationError as e:
            raise ToolError(f"invalid scenario: {e.errors()[0]['msg']}") from e

    def label(self, base_label: str) -> str:
        d = self.model_dump(exclude_none=True)
        if not d:
            return "BASELINE"
        parts = []
        if "improvement" in d:
            parts.append(d.pop("improvement").upper())
        parts += [f"{k}={v}" for k, v in d.items()]
        return "BASELINE + " + ", ".join(parts)


class RunScenarioArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    changes: ScenarioChanges = Field(default_factory=ScenarioChanges)
    target_min: float | None = Field(None, ge=10, le=180, description="Turn target to test, minutes")
    runs: int = Field(RUNS_DEFAULT, ge=500, le=20000)


class Alternative(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(None, description="Improvement preset name")
    changes: ScenarioChanges | None = None


class CompareArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    baseline_changes: ScenarioChanges = Field(default_factory=ScenarioChanges)
    alternatives: list[Alternative] = Field(default_factory=list, max_length=8,
                                            description="Empty = all single-lever improvement presets")
    runs: int = Field(RUNS_DEFAULT, ge=500, le=20000)


class CriticalPathArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    changes: ScenarioChanges = Field(default_factory=ScenarioChanges)
    task: str | None = Field(None, description="Task id to explain, e.g. CLEAN, CAT_4R, BOARD")


class SensitivityArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    changes: ScenarioChanges | None = None
    method: Literal["tornado", "sobol", "both"] = "both"
    top_n: int = Field(6, ge=1, le=15)


class OptimizeBankArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pools: dict[str, int] | None = Field(None, description="Override shared GSE pool sizes, e.g. {'belt_loader': 5}")


class SizeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resource: Literal["belt_loader", "catering_truck", "fuel_bowser", "cleaning_crew"]


class ExplainArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(..., min_length=2, max_length=80, description="Parameter name or keyword")


# ----------------------------------------------------------------------------- helpers
def _task_labels(net) -> dict[str, str]:
    return {k: ti.label for k, ti in net.tasks.items()}


def _improvement_meta(name: str) -> dict:
    imp = load_scenarios()["improvements"][name]
    return {"cost_class": imp.get("cost_class", "mixed"), "cost_note": imp.get("cost_note", "")}


def _deterministic(scn: Scenario):
    net = build_network(scn, R=1, deterministic=True)
    res = forward(net)
    return net, res


def _float_by_task(net, res) -> dict[str, float]:
    """Total float (minutes) per task in the deterministic schedule, via a backward pass."""
    N = len(net.nodes)
    es = res.start[:, 0]
    ef = res.end[:, 0]
    tat = float(res.tat[0])
    succ: list[list[int]] = [[] for _ in range(N)]
    for i, n in enumerate(net.nodes):
        for p in n.preds:
            succ[p].append(i)
    lf = np.full(N, tat)
    ls = np.zeros(N)
    for i in reversed(net.order):
        if succ[i]:
            lf[i] = min(ls[j] for j in succ[i])
        ls[i] = lf[i] - net.nodes[i].dur[0]
    out = {}
    for tid, ti in net.tasks.items():
        idx = list(ti.nodes.values())
        out[tid] = float(min(ls[i] - es[i] for i in idx))
    del ef
    return out


# ----------------------------------------------------------------------------- tools
def run_scenario(args: RunScenarioArgs) -> dict:
    scn = args.changes.to_scenario()
    mc = mc_run(scn, n=args.runs, seed=SEED)
    t = mc.tat
    net, res = _deterministic(scn)
    labels = _task_labels(mc.net)
    crit = sorted(((k, float(v.mean())) for k, v in mc.crit.items() if mc.net.tasks[k].kind != "milestone"),
                  key=lambda kv: -kv[1])
    mp = modal_path(mc)
    out = {
        "scenario": scn.label, "runs": args.runs, "seed": SEED,
        "deterministic_tat_min": r2(res.tat[0]),
        "mean_min": r2(t.mean()), "p50_min": r2(np.percentile(t, 50)), "p80_min": r2(np.percentile(t, 80)),
        "p95_min": r2(np.percentile(t, 95)), "p95_ci95_min": [r2(x) for x in quantile_ci(t, 0.95)],
        "p_on_time_pct_by_target": {str(k): r2(100 * (t <= k).mean()) for k in (35, 40, 45, 50)},
        "modal_critical_path": mp["tasks"], "modal_path_share_pct": r2(100 * mp["share"]),
        "top_critical_tasks": [{"task": k, "label": labels[k], "criticality_pct": r2(100 * v)} for k, v in crit[:6]],
    }
    if args.target_min is not None:
        T = float(args.target_min)
        out["target_min"] = T
        out["p_on_time_pct"] = r2(100 * (t <= T).mean())
        out["p50_gap_to_target_min"] = r2(np.percentile(t, 50) - T)
        out["deterministic_meets_target"] = bool(res.tat[0] <= T + 1e-9)
    return out


def compare_scenarios(args: CompareArgs) -> dict:
    base_scn = args.baseline_changes.to_scenario()
    alts = args.alternatives or [Alternative(name=n) for n in improvement_names()
                                 if load_scenarios()["improvements"][n].get("cost_class") != "mixed"]
    base = mc_run(base_scn, n=args.runs, seed=SEED)
    rows = []
    for a in alts:
        if a.name is None and a.changes is None:
            raise ToolError("each alternative needs a preset name or changes")
        if a.name is not None:
            if a.name not in improvement_names():
                raise ToolError(f"unknown improvement '{a.name}'; valid: {improvement_names()}")
            imp = load_scenarios()["improvements"][a.name]
            ov = dict(imp["overrides"])
            if a.changes is not None:
                ov.update(a.changes.model_dump(exclude_none=True))
            ch = ScenarioChanges(**{**args.baseline_changes.model_dump(exclude_none=True), **ov})
            scn = ch.to_scenario().with_overrides(label=imp["label"])
            meta = _improvement_meta(a.name)
            name = a.name
        else:
            merged = {**args.baseline_changes.model_dump(exclude_none=True), **a.changes.model_dump(exclude_none=True)}
            scn = ScenarioChanges(**merged).to_scenario()
            meta = {"cost_class": "custom", "cost_note": ""}
            name = scn.label
        alt = mc_run(scn, n=args.runs, seed=SEED)
        c = mc_compare(base, alt)
        crit = sorted(c["criticality_change"].items(), key=lambda kv: -abs(kv[1]))[:4]
        rows.append({
            "name": name, "label": scn.label, **meta,
            "p50_min": r2(np.percentile(alt.tat, 50)), "p95_min": r2(np.percentile(alt.tat, 95)),
            "mean_saved_min": r2(c["mean_saved"]), "mean_saved_ci95": [r2(x) for x in c["mean_saved_ci95"]],
            "p95_saved_min": r2(c["p95_saved"]), "p95_saved_ci95": [r2(x) for x in c["p95_saved_ci95"]],
            "share_runs_faster_pct": r2(100 * c["share_runs_faster"]),
            "criticality_change_pp": {k: r2(100 * v) for k, v in crit},
        })
    rows.sort(key=lambda r: -r["p95_saved_min"])
    gain = [r for r in rows if r["p95_saved_ci95"][0] > 0]
    cheapest = None
    if gain:
        rank = {c: i for i, c in enumerate(COST_ORDER)}
        cheapest = min(gain, key=lambda r: (rank.get(r["cost_class"], 9), -r["p95_saved_min"]))["name"]
    return {"baseline": base_scn.label, "runs": args.runs, "seed": SEED,
            "baseline_p50_min": r2(np.percentile(base.tat, 50)), "baseline_p95_min": r2(np.percentile(base.tat, 95)),
            "results": rows, "ranked_by_p95_saved": [r["name"] for r in rows],
            "cheapest_with_significant_p95_gain": cheapest,
            "cost_basis": "qualitative cost_class from config/scenarios.yaml (procedure < stand_policy < labour < equipment)"}


def get_critical_path(args: CriticalPathArgs) -> dict:
    scn = args.changes.to_scenario()
    net, res = _deterministic(scn)
    crit = critical_tasks(net, res)
    labels = _task_labels(net)
    path = []
    for tid, ti in net.tasks.items():
        if ti.kind == "milestone" or not crit[tid][0]:
            continue
        s, e = float(res.start[ti.first, 0]), float(res.end[ti.last, 0])
        path.append({"task": tid, "label": labels[tid], "start_min": r2(s), "end_min": r2(e),
                     "start_mmss": mmss(s), "end_mmss": mmss(e)})
    path.sort(key=lambda p: (p["start_min"], p["end_min"]))
    mc = mc_run(scn, n=RUNS_DEFAULT, seed=SEED)
    ci = sorted(((k, float(v.mean())) for k, v in mc.crit.items() if mc.net.tasks[k].kind != "milestone"),
                key=lambda kv: -kv[1])
    out: dict[str, Any] = {
        "scenario": scn.label, "deterministic_tat_min": r2(res.tat[0]), "deterministic_path": path,
        "criticality_pct": {k: r2(100 * v) for k, v in ci[:10]}, "runs": RUNS_DEFAULT, "seed": SEED,
    }
    if args.task:
        tid = args.task.upper()
        if tid not in net.tasks:
            raise ToolError(f"unknown task '{args.task}'; valid: {sorted(net.tasks)}")
        ti = net.tasks[tid]
        flt = _float_by_task(net, res)
        on = mc.crit[tid]
        mti = mc.net.tasks[tid]
        dur = sum(mc.net.nodes[i].dur for i in mti.nodes.values())
        # who binds this task's start, and which tasks wait for it (deterministic)
        first = ti.first
        bp = int(res.argpred[first, 0])
        binder = net.nodes[bp].task if bp >= 0 else None
        waiters = sorted({net.nodes[j].task for j, n in enumerate(net.nodes)
                          if ti.last in n.preds and int(res.argpred[j, 0]) == ti.last and net.nodes[j].task != tid})
        focus = {"task": tid, "label": labels[tid], "criticality_pct": r2(100 * on.mean()),
                 "deterministic_float_min": r2(flt[tid]),
                 "deterministic_start_min": r2(res.start[first, 0]), "deterministic_end_min": r2(res.end[ti.last, 0]),
                 "start_bound_by": binder, "tasks_waiting_on_it": waiters,
                 "mean_duration_min": r2(dur.mean())}
        if on.any() and (~on).any():
            focus["mean_duration_when_critical_min"] = r2(dur[on].mean())
            focus["mean_duration_when_not_critical_min"] = r2(dur[~on].mean())
        out["focus"] = focus
    return out


def sensitivity(args: SensitivityArgs) -> dict:
    A = load_assumptions()
    out: dict[str, Any] = {"method": args.method}
    if args.changes is None or not args.changes.model_dump(exclude_none=True):
        mc = load_metrics()["mc"]
        out["scenario"] = "BASELINE"
        out["source"] = "precomputed by scripts/run_mc.py (tornado: 4000-run CRN, P5/P95 bounds; Sobol: N=2048 Saltelli)"
        tor = mc["tornado"]
        sob = mc["sobol"]["indices"]
    else:
        scn = args.changes.to_scenario()
        out["scenario"] = scn.label
        out["source"] = "computed now (tornado: 2000-run CRN, P5/P95 bounds); Sobol only precomputed for the baseline"
        tor = tornado(scn, n=2000)
        sob = None
    if args.method in ("tornado", "both"):
        out["tornado"] = [{"param": t["param"], "confidence": t["confidence"], "low_value": r2(t["low_value"]),
                           "high_value": r2(t["high_value"]), "swing_p95_min": r2(t["swing_p95"]),
                           "swing_mean_min": r2(t["swing_mean"]), "unit": A[t["param"]].unit}
                          for t in sorted(tor, key=lambda t: -t["swing_p95"])[:args.top_n]]
    if args.method in ("sobol", "both") and sob is not None:
        out["sobol"] = [{"param": s["param"], "ST": r2(s["ST"]), "S1": r2(s["S1"]),
                         "confidence": A[s["param"]].confidence}
                        for s in sorted(sob, key=lambda s: -s["ST"])[:args.top_n]]
    tops = {x["param"] for x in out.get("tornado", []) + out.get("sobol", [])}
    out["engineering_estimates_in_top"] = sorted(p for p in tops if A[p].confidence == "engineering_estimate")
    return out


POLICY_TEXT = ("CP-SAT solution executed as fixed plan or as dispatch priorities, whichever has the lower nominal "
               "DES delay (FCFS if neither beats it); evaluated in the stochastic DES with common random numbers")


@lru_cache(maxsize=1)
def _bank_cache() -> dict:
    return load_metrics()["optimizer"]


def optimize_bank(args: OptimizeBankArgs) -> dict:
    from ..optimize import bank as B
    o = _bank_cache()
    b = o["bank"]
    base_pools = dict(b["pools"])
    pools = dict(base_pools)
    if args.pools:
        for k, v in args.pools.items():
            if k not in SHARED_RES:
                raise ToolError(f"unknown pool '{k}'; valid: {list(SHARED_RES)}")
            if not 1 <= int(v) <= 12:
                raise ToolError(f"pool size {k}={v} outside 1-12")
            pools[k] = int(v)
    if pools == base_pools:
        pol = b.get("chosen_policy", "priority")
        sto = b["stochastic"]
        cmp_ = b["comparison_vs_fcfs"].get(pol) if pol != "fcfs" else None
        return {"source": "precomputed by scripts/run_optimize.py", "flights": len(b["schedule"]),
                "window_min": load_assumptions().v("bank_window_min"), "pools": pools,
                "replications": b["replications"], "cp_status": b["cp_status"], "dispatch_policy": pol,
                "fcfs_total_delay_min": r2(sto["fcfs"]["total_delay_mean"]),
                "optimized_total_delay_min": r2(sto[pol]["total_delay_mean"]),
                "saved_min": r2(cmp_["total_delay"]["saved"]) if cmp_ else 0.0,
                "saved_ci95": [r2(x) for x in cmp_["total_delay"]["saved_ci95"]] if cmp_ else [0.0, 0.0],
                "saved_pct": r2(cmp_["total_delay"]["pct"]) if cmp_ else 0.0,
                "fcfs_flights_delayed_15_plus": r2(sto["fcfs"]["delayed15_mean"]),
                "optimized_flights_delayed_15_plus": r2(sto[pol]["delayed15_mean"]),
                "nominal_total_delay_min": {k: r2(v["total_delay"]) for k, v in b["deterministic"].items()},
                "delay_threshold_min": 15, "policy": POLICY_TEXT}
    st = B.bank_settings()
    sch = B.make_schedule()
    reps = 100
    t0 = time.perf_counter()
    cp = B.optimise(sch, pools, det_time=st["sizing_det_time"])
    sel = B.select_policy(sch, pools, cp)
    f = B.simulate(sch, pools, "fcfs", reps=reps)
    q = f if sel["policy"] == "fcfs" else B.run_policy(sch, pools, sel, reps=reps)
    c = B.paired(f["total_delay"], q["total_delay"])
    return {"source": "computed now", "flights": len(sch), "window_min": load_assumptions().v("bank_window_min"), "pools": pools,
            "replications": reps, "cp_status": cp.status, "dispatch_policy": sel["policy"],
            "seconds": r2(time.perf_counter() - t0),
            "fcfs_total_delay_min": r2(f["total_delay"].mean()), "optimized_total_delay_min": r2(q["total_delay"].mean()),
            "saved_min": r2(c["saved"]), "saved_ci95": [r2(x) for x in c["saved_ci95"]], "saved_pct": r2(c["pct"]),
            "fcfs_flights_delayed_15_plus": r2(f["delayed15"].mean()),
            "optimized_flights_delayed_15_plus": r2(q["delayed15"].mean()),
            "nominal_total_delay_min": {k: r2(v) for k, v in sel["det_total_delay"].items()},
            "delay_threshold_min": 15, "policy": POLICY_TEXT}


def size_resources(args: SizeArgs) -> dict:
    o = _bank_cache()
    s = o["sizing"][args.resource]
    base = o["bank"]["pools"][args.resource]
    pts = [{"units": p["units"], "fcfs_delay_min": r2(p["fcfs_delay"]), "optimized_delay_min": r2(p["opt_delay"]),
            "fcfs_flights_delayed_15_plus": r2(p["fcfs_delayed15"])} for p in s["points"]]
    knee = s["knee_units"]
    at = {p["units"]: p for p in pts}
    out = {"resource": args.resource, "bank_flights": len(o["bank"]["schedule"]), "current_units": base,
           "knee_units": knee, "curve": pts, "source": "precomputed by scripts/run_optimize.py (150 replications per point)",
           "knee_rule": "first unit count after which one more unit saves < 10% of the delay still left at that count"}
    if base in at and knee in at:
        out["delay_at_current_min"] = at[base]["optimized_delay_min"]
        out["delay_at_knee_min"] = at[knee]["optimized_delay_min"]
    return out


def explain_assumption(args: ExplainArgs) -> dict:
    A = load_assumptions()
    mc = load_metrics().get("mc", {})
    tor = {t["param"]: t for t in mc.get("tornado", [])}
    sob = {s["param"]: s for s in mc.get("sobol", {}).get("indices", [])}
    q = args.query.lower().strip().replace(" ", "_")
    words = [w for w in args.query.lower().replace("_", " ").split() if len(w) > 2]
    scored = []
    for name, p in A.params.items():
        hay = f"{name} {p.description} {p.group}".lower()
        score = 10 if name == q else 5 if q in name else sum(w in hay for w in words)
        if score:
            scored.append((score, name))
    scored.sort(key=lambda s: (-s[0], s[1]))
    if not scored:
        raise ToolError(f"no assumption matches '{args.query}'")
    rows = []
    for _, name in scored[:3]:
        p = A[name]
        d = p.to_dict()
        row = {"param": name, "value": d.get("value"), "unit": p.unit, "distribution": d.get("distribution"),
               "source": p.source, "confidence": p.confidence, "description": p.description,
               "used_in_sensitivity": p.in_sensitivity}
        if name in tor:
            row["tornado_swing_p95_min"] = r2(tor[name]["swing_p95"])
        if name in sob:
            row["sobol_ST"] = r2(sob[name]["ST"])
        rows.append(row)
    return {"query": args.query, "matches": rows, "register": "docs/assumptions_register.md"}


# ----------------------------------------------------------------------------- registry
TOOLS: dict[str, tuple[type[BaseModel], Callable[[Any], dict], str]] = {
    "run_scenario": (RunScenarioArgs, run_scenario,
                     "Monte Carlo one turnaround scenario (changes vs the LCC baseline). Returns P50/P80/P95 TAT, "
                     "on-time probability for a target, deterministic TAT and the most critical tasks."),
    "compare_scenarios": (CompareArgs, compare_scenarios,
                          "Paired (common-random-number) comparison of alternatives against a baseline: minutes saved "
                          "(mean, P95) with 95% CIs, ranked; also the cheapest alternative with a significant P95 gain."),
    "get_critical_path": (CriticalPathArgs, get_critical_path,
                          "Deterministic critical path with mm:ss times plus Monte Carlo criticality index per task; "
                          "with `task`, explains why that task is or is not critical (float, binding predecessor)."),
    "sensitivity": (SensitivityArgs, sensitivity,
                    "Which uncertain inputs drive TAT: tornado (P95 swing) and Sobol total-order indices."),
    "optimize_bank": (OptimizeBankArgs, optimize_bank,
                      "Station bank of turns sharing GSE: FCFS dispatch vs CP-SAT optimised dispatch, total delay saved."),
    "size_resources": (SizeArgs, size_resources,
                       "Resource sizing curve for one shared GSE pool: bank delay vs unit count and the knee."),
    "explain_assumption": (ExplainArgs, explain_assumption,
                           "Look up a model assumption: value, distribution, unit, source, confidence, sensitivity rank."),
}


def _inline(schema: dict) -> dict:
    """Resolve local $refs so every provider gets a self-contained JSON Schema."""
    defs = schema.get("$defs", {})

    def walk(x):
        if isinstance(x, dict):
            if "$ref" in x:
                return walk(defs[x["$ref"].split("/")[-1]])
            return {k: walk(v) for k, v in x.items() if k not in ("$defs", "title")}
        if isinstance(x, list):
            return [walk(v) for v in x]
        return x
    return walk(schema)


def tool_schemas() -> list[dict]:
    """Provider-neutral tool specs (JSON Schema, refs inlined)."""
    return [{"name": n, "description": d, "parameters": _inline(m.model_json_schema())} for n, (m, _, d) in TOOLS.items()]


def execute(name: str, raw_args: dict | str | None) -> dict:
    """Validate and run one tool. Returns {'ok': bool, 'result'|'error': ..., 'ms': float}."""
    t0 = time.perf_counter()
    if name not in TOOLS:
        return {"ok": False, "error": f"unknown tool '{name}'", "ms": 0.0}
    model, fn, _ = TOOLS[name]
    try:
        args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
        parsed = model.model_validate(args)
        result = fn(parsed)
        return {"ok": True, "args": parsed.model_dump(exclude_none=True), "result": result,
                "ms": round(1000 * (time.perf_counter() - t0), 1)}
    except ValidationError as e:
        err = e.errors()[0]
        loc = ".".join(str(x) for x in err["loc"])
        return {"ok": False, "error": f"invalid argument {loc}: {err['msg']}", "ms": round(1000 * (time.perf_counter() - t0), 1)}
    except (ToolError, ValueError, json.JSONDecodeError) as e:
        return {"ok": False, "error": str(e), "ms": round(1000 * (time.perf_counter() - t0), 1)}


__all__ = ["TOOLS", "execute", "tool_schemas", "ScenarioChanges", "ToolError", "REPORTS", "load_precedence"]
