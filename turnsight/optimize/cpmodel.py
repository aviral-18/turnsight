"""CP-SAT scheduling model shared by the single-turn RCPSP and the station-bank problem.

Decision: start time of every phase node of every turn, the equipment unit that serves each shared job,
and the order of jobs on each unit (sequence-dependent travel between positions / stands).

    variables   S_n            start of phase node n (0.1-min ticks), E_n = S_n + d_n
                x_{j,u}        job j served by unit u (bool)
                a_{i,j,u}      unit u goes directly from job i to job j (circuit arc literal)
    constraints S_n >= E_p                       for every precedence p -> n
                sum_u x_{j,u} = 1                for every shared job j
                AddCircuit over {depot} U jobs per unit, self-loop literal = not x_{j,u}
                a_{i,j,u} => S_setup(j) >= E_teardown(i) + travel(i, j)
                S_ON_BLOCKS(k) = on-blocks time of turn k
    objective   min  sum_k delay_k + W * sum_k late_k     (bank)
                min  OFF_BLOCKS                          (single turn)
                delay_k >= E_OFF(k) - STD_k,  delay_k >= 0,  late_k => delay_k >= 1 tick, !late_k => delay_k = 0
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from ortools.sat.python import cp_model

from ..network import Network

TICK = 10  # ticks per minute (0.1 min resolution)


@dataclass
class TurnInput:
    net: Network  # deterministic network, sop=False
    on_blocks: float
    std: float | None
    stand: int


@dataclass
class CPResult:
    status: str
    objective: float
    best_bound: float
    solve_s: float
    plan: dict[str, dict[str, list[tuple[int, str]]]]  # resource -> unit -> [(turn, task)]
    off_blocks: list[float]
    delays: list[float]
    node_starts: list[dict[str, float]]


def _t(x: float) -> int:
    return int(round(x * TICK))


def solve(turns: list[TurnInput], pools: dict[str, int], travel, objective: str = "delay",
          time_limit: float = 4.0, workers: int = 8, late_weight_min: float = 5.0, det_time: float | None = None,
          hint_plan: dict | None = None) -> CPResult:
    """hint_plan: resource -> unit id -> [(turn, task)] (e.g. the FCFS dispatch). A feasible schedule is
    derived from it in tick arithmetic and passed as a complete solution hint (warm start)."""
    """pools: resource -> number of shared units. travel(res, (turn, loc), (turn, loc)) -> minutes."""
    m = cp_model.CpModel()
    horizon = _t(max(t.on_blocks for t in turns) + 240)
    S, E = {}, {}
    for k, ti in enumerate(turns):
        net = ti.net
        for i, n in enumerate(net.nodes):
            d = _t(float(n.dur[0]))
            S[k, i] = m.NewIntVar(0, horizon, f"s{k}_{i}")
            E[k, i] = S[k, i] + d
        for i, n in enumerate(net.nodes):
            for p in n.preds:
                m.Add(S[k, i] >= E[k, p])
        on = net.tasks["ON_BLOCKS"].nodes["milestone"]
        m.Add(S[k, on] == _t(ti.on_blocks))
        # non-milestone root phases cannot start before on-blocks
        for i, n in enumerate(net.nodes):
            m.Add(S[k, i] >= _t(ti.on_blocks))

    # shared jobs
    jobs: dict[str, list[tuple[int, str, int, int, str]]] = {r: [] for r in pools}
    for k, ti in enumerate(turns):
        for tid, info in ti.net.tasks.items():
            if info.resource in pools:
                jobs[info.resource].append((k, tid, info.first, info.last, info.location))
    plan_lits = {}
    for res, jl in jobs.items():
        U = pools[res]
        n = len(jl)
        arcs = []
        out_depot = []
        for j, (k, tid, f, l, loc) in enumerate(jl):
            a_in, a_out = m.NewBoolVar(""), m.NewBoolVar("")
            arcs += [(0, j + 1, a_in), (j + 1, 0, a_out)]
            out_depot.append(a_in)
            plan_lits[res, "start", j] = a_in
        for i_, (ki, ti_, fi, li, loci) in enumerate(jl):
            for j, (kj, tj, fj, lj, locj) in enumerate(jl):
                if i_ == j:
                    continue
                tr = _t(travel(res, (ki, loci), (kj, locj)))
                # prune arcs that can never be used: j would have to start long before i is even on blocks
                if _t(turns[kj].on_blocks) + 4 * 60 * TICK < _t(turns[ki].on_blocks):
                    continue
                a = m.NewBoolVar("")
                arcs.append((i_ + 1, j + 1, a))
                m.Add(S[kj, fj] >= E[ki, li] + tr).OnlyEnforceIf(a)
                plan_lits[res, "arc", i_, j] = a
        m.AddMultipleCircuit(arcs)  # depot 0 may be visited many times: one route per equipment unit
        m.Add(sum(out_depot) <= U)
        # redundant cumulative: at most U jobs of this pool in progress at any time (tightens the bound)
        ivs = []
        for j, (k, tid, f, l, loc) in enumerate(jl):
            size = m.NewIntVar(0, horizon, "")
            ivs.append(m.NewIntervalVar(S[k, f], size, E[k, l], ""))
        m.AddCumulative(ivs, [1] * n, U)
        plan_lits[res, "jobs"] = jl

    offs, delays, lates = [], [], []
    for k, ti in enumerate(turns):
        off = E[k, ti.net.off_index]
        offs.append(off)
        if ti.std is not None:
            dly = m.NewIntVar(0, horizon, f"d{k}")
            m.Add(dly >= off - _t(ti.std))
            late = m.NewBoolVar(f"late{k}")
            m.Add(dly >= 1).OnlyEnforceIf(late)
            m.Add(dly == 0).OnlyEnforceIf(late.Not())
            delays.append(dly)
            lates.append(late)
    if objective == "makespan":
        mk = m.NewIntVar(0, horizon, "mk")
        m.AddMaxEquality(mk, offs)
        m.Minimize(mk)
    else:
        m.Minimize(sum(delays) + _t(late_weight_min) * sum(lates))

    if hint_plan:
        _apply_hint(m, turns, pools, travel, hint_plan, S, plan_lits)

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = workers
    solver.parameters.random_seed = 1
    if det_time is not None:
        # Reproducible mode: deterministic work budget + interleaved (deterministic) parallel search.
        # Wall-clock limit is only a safety cap.
        solver.parameters.interleave_search = True
        solver.parameters.max_deterministic_time = det_time
        solver.parameters.max_time_in_seconds = max(time_limit, 600.0)
    else:
        solver.parameters.max_time_in_seconds = time_limit
    t0 = time.perf_counter()
    st = solver.Solve(m)
    dt = time.perf_counter() - t0
    name = solver.StatusName(st)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return CPResult(name, float("nan"), float("nan"), dt, {}, [], [], [])

    plan: dict[str, dict[str, list[tuple[int, str]]]] = {}
    for res, jl in jobs.items():
        succ = {}
        for key, lit in plan_lits.items():
            if key[0] == res and key[1] == "arc" and solver.Value(lit):
                succ[key[2]] = key[3]
        starts = [j for j in range(len(jl)) if solver.Value(plan_lits[res, "start", j])]
        starts.sort(key=lambda j: solver.Value(S[jl[j][0], jl[j][2]]))
        plan[res] = {}
        for u, j in enumerate(starts):
            seq = [j]
            while seq[-1] in succ:
                seq.append(succ[seq[-1]])
            plan[res][f"{res}#{u + 1}"] = [(jl[x][0], jl[x][1]) for x in seq]
    off_v = [solver.Value(o) / TICK for o in offs]
    dly_v = [solver.Value(d) / TICK for d in delays]
    starts = [{n.id: solver.Value(S[k, i]) / TICK for i, n in enumerate(ti.net.nodes)} for k, ti in enumerate(turns)]
    return CPResult(name, solver.ObjectiveValue() / TICK, solver.BestObjectiveBound() / TICK, dt, plan, off_v, dly_v, starts)


def plan_schedule(turns: list[TurnInput], pools: dict[str, int], travel, plan: dict) -> dict[tuple[int, int], int]:
    """Earliest start (ticks) of every node given a fixed assignment + order: longest path over precedence
    edges plus unit-sequence edges. Exactly feasible for the CP model."""
    import numpy as np  # local

    preds: dict[tuple[int, int], list[tuple[tuple[int, int], int]]] = {}
    for k, ti in enumerate(turns):
        for i, n in enumerate(ti.net.nodes):
            preds[k, i] = [((k, p), 0) for p in n.preds]
    for res, units in plan.items():
        if res not in pools:
            continue
        for uid, seq in units.items():
            for (k1, t1), (k2, t2) in zip(seq, seq[1:]):
                a, b = turns[k1].net.tasks[t1], turns[k2].net.tasks[t2]
                preds[k2, b.first].append(((k1, a.last), _t(travel(res, (k1, a.location), (k2, b.location)))))
    start: dict[tuple[int, int], int] = {}
    dur = {(k, i): _t(float(n.dur[0])) for k, ti in enumerate(turns) for i, n in enumerate(ti.net.nodes)}
    done = set()
    pending = list(preds)
    while pending:
        nxt = []
        for key in pending:
            ps = preds[key]
            if all(p in done for p, _ in ps):
                k = key[0]
                lo = _t(turns[k].on_blocks)
                start[key] = max([lo] + [start[p] + dur[p] + w for p, w in ps])
                done.add(key)
            else:
                nxt.append(key)
        if len(nxt) == len(pending):
            raise ValueError("hint plan has a cycle")
        pending = nxt
    return start


def _apply_hint(m, turns, pools, travel, plan, S, lits) -> None:
    st = plan_schedule(turns, pools, travel, plan)
    for key, v in st.items():
        m.AddHint(S[key], v)
    for res, units in plan.items():
        if res not in pools:
            continue
        jl = lits[res, "jobs"]
        index = {(k, tid): j for j, (k, tid, *_r) in enumerate(jl)}
        succ, first = set(), set()
        for seq in units.values():
            js = [index[x] for x in seq if x in index]
            if js:
                first.add(js[0])
            succ |= set(zip(js, js[1:]))
        for j in range(len(jl)):
            m.AddHint(lits[res, "start", j], 1 if j in first else 0)
        for key, lit in lits.items():
            if key[0] == res and key[1] == "arc":
                m.AddHint(lit, 1 if (key[2], key[3]) in succ else 0)
