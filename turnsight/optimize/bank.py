"""Station bank: N turns in one busy hour sharing belt loaders, catering trucks, bowsers and cleaning crews.

The arrival schedule is a SAMPLE generated from config (synthetic flights 'TS1xx'); it is not an airline schedule.
Policies compared in the stochastic DES with common random numbers:
  * FCFS  — oldest request gets the nearest free unit (typical radio dispatch)
  * PLAN  — CP-SAT assignment + sequence computed on expected durations, executed as a fixed plan
"""
from __future__ import annotations

import numpy as np

from ..config import load_assumptions, load_scenarios
from ..engine import TurnDES, TurnSpec
from ..network import build_network
from ..scenario import Scenario, baseline
from .cpmodel import CPResult, TurnInput, solve

SHARED = ("belt_loader", "catering_truck", "fuel_bowser", "cleaning_crew")


def bank_settings() -> dict:
    return load_scenarios()["analysis"]["bank"]


def make_schedule(seed: int | None = None, n: int | None = None) -> list[dict]:
    A = load_assumptions()
    seed = bank_settings()["seed"] if seed is None else seed
    rng = np.random.default_rng(seed)
    n = n or int(A.v("bank_n_turns"))
    win = float(A.v("bank_window_min"))
    sgt = float(A.v("bank_scheduled_ground_time_min"))
    sta = np.sort(np.round(rng.uniform(0, win, n)))
    stands = rng.permutation(n) + 1
    lf = A["load_factor"].sample(n, rng)
    seats = int(A.v("seats_a321neo"))
    return [{"flight": f"TS{101 + k}", "sta": float(sta[k]), "std": float(sta[k] + sgt), "stand": int(stands[k]),
             "pax": int(round(seats * lf[k]))} for k in range(n)]


def stand_travel(a: int, b: int) -> float:
    A = load_assumptions()
    return float(A.v("gse_stand_change_min") + abs(a - b) * A.v("stand_spacing_m") / A.v("gse_speed_m_per_min"))


def _turn_scn(f: dict, template: Scenario) -> Scenario:
    return template.with_overrides(pax=f["pax"], label=f["flight"])


def cp_travel_factory(schedule: list[dict]):
    A = load_assumptions()
    rep = {"catering_truck": A.v("catering_drive_between_doors_min"), "belt_loader": A.v("loader_reposition_min")}

    def travel(res: str, frm: tuple, to: tuple) -> float:
        if frm[0] == to[0]:
            return 0.0 if frm[1] == to[1] else float(rep.get(res, 0.0))
        return stand_travel(schedule[frm[0]]["stand"], schedule[to[0]]["stand"])
    return travel


def fcfs_plan(schedule: list[dict], pools: dict[str, int], template: Scenario | None = None) -> dict:
    """Assignment + order produced by FCFS dispatch on expected durations (used as the CP warm start)."""
    out = simulate(schedule, pools, "fcfs", deterministic=True, template=template)
    plan: dict[str, dict[str, list[tuple[int, str]]]] = {r: {} for r in pools}
    for uid, jobs in out["example_units"]:
        res = uid.split("#")[0]
        if res in plan:
            plan[res][uid] = [(int(j.split(":")[0][1:]), j.split(":")[1]) for j in jobs]
    return plan


def optimise(schedule: list[dict], pools: dict[str, int], template: Scenario | None = None,
             det_time: float | None = None, warm_start: bool = True) -> CPResult:
    """CP-SAT bank dispatch. `det_time` = deterministic work budget (reproducible); default from scenarios.yaml."""
    template = template or baseline()
    turns = [TurnInput(build_network(_turn_scn(f, template), deterministic=True, sop=False), f["sta"], f["std"], f["stand"])
             for f in schedule]
    hint = fcfs_plan(schedule, pools, template) if warm_start else None
    return solve(turns, pools, cp_travel_factory(schedule), objective="delay",
                 det_time=det_time or bank_settings()["cp_det_time"], hint_plan=hint)


def simulate(schedule: list[dict], pools: dict[str, int], policy: str, plan: dict | None = None,
             reps: int | None = None, seed: int | None = None, template: Scenario | None = None,
             deterministic: bool = False, priority: dict | None = None) -> dict:
    """Replicate the bank in the DES. Same seed => same sampled turns and arrival jitter for every policy (CRN)."""
    template = template or baseline()
    reps = 1 if deterministic else (reps or bank_settings()["replications"])
    seed = bank_settings()["seed"] if seed is None else seed
    A = load_assumptions()
    nets = [build_network(_turn_scn(f, template), R=reps, seed=seed * 100 + k, deterministic=deterministic, sop=False)
            for k, f in enumerate(schedule)]
    jit = np.zeros((reps, len(schedule))) if deterministic else \
        A["bank_arrival_jitter_min"].sample(reps * len(schedule), np.random.default_rng(seed + 5)).reshape(reps, -1)
    counts = {**{"water_truck": 1, "lav_truck": 1}, **pools}
    total_delay, n_late, n_late15, per_turn, util = [], [], [], [], []
    last_log = None
    for r in range(reps):
        specs = [TurnSpec(nets[k], r, offset=max(0.0, f["sta"] + jit[r, k]), stand=f["stand"]) for k, f in enumerate(schedule)]
        des = TurnDES(specs, counts, policy=policy, plan=plan if policy == "plan" else None, shared=set(SHARED),
                      stand_travel=stand_travel, priority=priority)
        out = des.run()
        d = np.maximum(0.0, np.array(out.off_blocks) - np.array([f["std"] for f in schedule]))
        total_delay.append(d.sum())
        n_late.append(int((d > 1e-6).sum()))
        n_late15.append(int((d > 15).sum()))
        per_turn.append(d)
        span = max(out.off_blocks) - min(s.offset for s in specs)
        util.append({u.id: u.busy_time / span for u in out.units if u.resource in SHARED})
        last_log = out
    per_turn = np.array(per_turn)
    return {"policy": policy, "reps": reps, "total_delay": np.array(total_delay), "delayed": np.array(n_late),
            "delayed15": np.array(n_late15), "per_turn_delay_mean": per_turn.mean(axis=0).tolist(),
            "per_turn_p_late": (per_turn > 1e-6).mean(axis=0).tolist(),
            "utilisation": {k: float(np.mean([u[k] for u in util])) for k in util[0]},
            "example_log": last_log.log if last_log else [], "example_units": [(u.id, u.jobs) for u in last_log.units]}


def priorities(cp: CPResult, schedule: list[dict], template: Scenario | None = None) -> dict[tuple[int, str], float]:
    """Planned setup start of every shared job -> dispatch priority (earlier = served first)."""
    template = template or baseline()
    out = {}
    for k, f in enumerate(schedule):
        net = build_network(_turn_scn(f, template), deterministic=True, sop=False)
        for tid, info in net.tasks.items():
            if info.resource in SHARED:
                out[(k, tid)] = cp.node_starts[k][net.nodes[info.first].id]
    return out


def paired(a: np.ndarray, b: np.ndarray) -> dict:
    d = a - b
    se = d.std(ddof=1) / np.sqrt(len(d)) if len(d) > 1 else 0.0
    return {"mean_a": float(a.mean()), "mean_b": float(b.mean()), "saved": float(d.mean()),
            "saved_ci95": [float(d.mean() - 1.96 * se), float(d.mean() + 1.96 * se)],
            "pct": float(100 * d.mean() / a.mean()) if a.mean() > 0 else 0.0}


def select_policy(schedule: list[dict], pools: dict[str, int], cp: CPResult,
                  template: Scenario | None = None) -> dict:
    """Choose how to execute an optimised solution, by a nominal (deterministic) DES check only:
    the CP plan (fixed unit sequences), CP-priority (dynamic dispatch ordered by planned start), or FCFS when
    neither beats it. No stochastic draws are used, so the stochastic evaluation that follows is not biased
    by the choice."""
    pr = priorities(cp, schedule, template)
    det = {"fcfs": simulate(schedule, pools, "fcfs", deterministic=True, template=template),
           "plan": simulate(schedule, pools, "plan", cp.plan, deterministic=True, template=template),
           "priority": simulate(schedule, pools, "priority", deterministic=True, template=template, priority=pr)}
    tot = {p: float(v["total_delay"][0]) for p, v in det.items()}
    best = min(("plan", "priority"), key=lambda p: tot[p])
    chosen = best if tot[best] < tot["fcfs"] - 1e-6 else "fcfs"
    return {"policy": chosen, "priority": pr, "plan": cp.plan, "deterministic": det, "det_total_delay": tot}


def run_policy(schedule: list[dict], pools: dict[str, int], sel: dict, reps: int | None = None,
               template: Scenario | None = None) -> dict:
    p = sel["policy"]
    return simulate(schedule, pools, p, sel["plan"] if p == "plan" else None, reps=reps, template=template,
                    priority=sel["priority"] if p == "priority" else None)
