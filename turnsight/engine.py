"""SimPy discrete-event turnaround engine.

Executes the phase network of one or more turns against equipment pools. Each equipment unit is a token
with a location; travel time depends on where the unit was last used. Dispatch policies:

  * ``plan``  – every unit has an ordered job list (single-turn SOP lanes, or an optimiser plan)
  * ``fcfs``  – first-come-first-served: the oldest waiting request gets the nearest free unit

For a single turn with SOP lanes this reproduces ``network.forward`` exactly (tests/test_engine.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import simpy

from .config import load_assumptions, load_precedence
from .network import Network, critical_tasks, forward

EPS = 1e-9


@dataclass
class Unit:
    id: str
    resource: str
    location: tuple[int, str] | None = None  # (turn/stand index, position)
    busy: bool = False
    busy_time: float = 0.0
    travel_time: float = 0.0
    held_idle: float = 0.0  # positioned at aircraft, waiting for predecessors
    jobs: list[str] = field(default_factory=list)


@dataclass
class Job:
    turn: int
    task: str
    resource: str
    location: str
    event: simpy.Event
    requested_at: float
    unit: Unit | None = None


class Pool:
    """Equipment pool for one resource type."""

    def __init__(self, env: simpy.Environment, resource: str, units: list[Unit], policy: str,
                 plan: dict[str, list[tuple[int, str]]] | None, travel: Callable[[str, tuple | None, tuple, int], float]):
        self.env, self.resource, self.units, self.policy = env, resource, units, policy
        self.plan = plan or {}
        self.ptr = {u.id: 0 for u in units}
        self.queue: list[Job] = []
        self.travel = travel
        self.priority: dict[tuple[int, str], float] = {}

    def request(self, turn: int, task: str, location: str) -> Job:
        job = Job(turn, task, self.resource, location, self.env.event(), self.env.now)
        self.queue.append(job)
        self._dispatch()
        return job

    def release(self, unit: Unit) -> None:
        unit.busy = False
        if self.policy == "plan":
            self.ptr[unit.id] += 1
        self._dispatch()

    def _dispatch(self) -> None:
        if self.policy == "plan":
            for job in list(self.queue):
                for u in self.units:
                    seq = self.plan.get(u.id, [])
                    p = self.ptr[u.id]
                    if not u.busy and p < len(seq) and seq[p] == (job.turn, job.task):
                        self._grant(job, u)
                        break
        else:  # fcfs: oldest request first / priority: earliest planned start first; nearest free unit
            progressed = True
            while progressed and self.queue:
                progressed = False
                free = [u for u in self.units if not u.busy]
                if not free:
                    return
                if self.policy == "priority":
                    job = min(self.queue, key=lambda j: (self.priority.get((j.turn, j.task), 1e9), j.requested_at))
                else:
                    job = self.queue[0]
                u = min(free, key=lambda x: (self.travel(self.resource, x.location, (job.turn, job.location), job.turn), x.id))
                self._grant(job, u)
                progressed = True

    def _grant(self, job: Job, u: Unit) -> None:
        u.busy = True
        job.unit = u
        self.queue.remove(job)
        job.event.succeed(u)


@dataclass
class TurnSpec:
    net: Network
    r: int  # which sampled run of the network to use
    offset: float = 0.0  # on-blocks time (bank)
    stand: int = 0


@dataclass
class DESResult:
    log: list[dict]
    tat: list[float]
    off_blocks: list[float]
    units: list[Unit]
    waits: list[dict]


class TurnDES:
    def __init__(self, turns: list[TurnSpec], unit_counts: dict[str, int], policy: str = "plan",
                 plan: dict[str, dict[str, list[tuple[int, str]]]] | None = None,
                 shared: set[str] | None = None, stand_travel: Callable[[int, int], float] | None = None,
                 priority: dict[tuple[int, str], float] | None = None):
        """unit_counts: units per resource type. Non-shared resources get one pool per turn."""
        self.env = simpy.Environment()
        self.turns = turns
        self.log: list[dict] = []
        self.waits: list[dict] = []
        self.policy = policy
        self.stand_travel = stand_travel or (lambda a, b: 0.0)
        prec = load_precedence()
        self.shared = shared if shared is not None else set()
        self.pools: dict[tuple[str, int], Pool] = {}
        self.all_units: list[Unit] = []
        for res in prec["resources"]:
            if res in self.shared:
                units = [Unit(f"{res}#{k + 1}", res) for k in range(unit_counts.get(res, 1))]
                self.all_units += units
                self.pools[(res, -1)] = Pool(self.env, res, units, policy, (plan or {}).get(res), self._travel)
                self.pools[(res, -1)].priority = priority or {}
            else:
                for ti, ts in enumerate(turns):
                    n = unit_counts.get(res, 1)
                    units = [Unit(f"{res}#{k + 1}" + (f"@T{ti}" if len(turns) > 1 else ""), res) for k in range(n)]
                    self.all_units += units
                    pl = (plan or {}).get(res)
                    if pl is None and policy == "plan":
                        pl = _sop_plan(ts.net, res, ti, units)
                    self.pools[(res, ti)] = Pool(self.env, res, units, "fcfs" if pl is None else "plan", pl, self._travel)

    # travel between positions: same aircraft -> resource reposition sample; other stand -> apron drive
    def _travel(self, res: str, frm: tuple | None, to: tuple, turn: int) -> float:
        if frm is None:
            return 0.0
        if frm == to:
            return 0.0
        if frm[0] == to[0]:
            return float(self.turns[to[0]].net.reposition[res][self.turns[to[0]].r])
        return float(self.stand_travel(self.turns[frm[0]].stand, self.turns[to[0]].stand))

    def _pool(self, res: str, turn: int) -> Pool:
        return self.pools.get((res, -1)) or self.pools[(res, turn)]

    def run(self) -> DESResult:
        for ti, ts in enumerate(self.turns):
            net = ts.net
            ev = {i: self.env.event() for i in range(len(net.nodes))}
            for tid, info in net.tasks.items():
                self.env.process(self._task(ti, ts, tid, info, ev))
        self.env.run()
        tat, offb = [], []
        for ti, ts in enumerate(self.turns):
            t_off = next(e["end"] for e in self.log if e["turn"] == ti and e["task"] == "OFF_BLOCKS")
            offb.append(t_off)
            tat.append(t_off - ts.offset)
        return DESResult(self.log, tat, offb, self.all_units, self.waits)

    def _rec(self, ti, task, phase, start, end, unit=None, loc=None):
        self.log.append({"turn": ti, "task": task, "phase": phase, "start": start, "end": end,
                         "unit": unit, "location": loc})

    def _task(self, ti: int, ts: TurnSpec, tid: str, info, ev: dict):
        env, net, r, off = self.env, ts.net, ts.r, ts.offset
        nodes = net.nodes
        if info.kind == "milestone" or (not info.resource and "milestone" in info.nodes):
            i = info.nodes["milestone"]
            if nodes[i].preds:
                yield simpy.AllOf(env, [ev[p] for p in nodes[i].preds])
            else:
                yield env.timeout(off)
            self._rec(ti, tid, "milestone", env.now, env.now)
            ev[i].succeed()
            return

        first = info.first
        travel_node = info.nodes.get("travel")
        pre_first = [p for p in nodes[first].preds if p != travel_node]
        unit = None
        pool = self._pool(info.resource, ti) if info.resource else None

        def acquire():
            # equipment drives to this job as soon as it is granted; travel depends on where it was last used
            ready = env.now
            job = pool.request(ti, tid, info.location)
            u = yield job.event
            self.waits.append({"turn": ti, "task": tid, "resource": info.resource, "wait": env.now - ready})
            tr = self._travel(info.resource, u.location, (ti, info.location), ti)
            t0 = env.now
            if tr > EPS:
                yield env.timeout(tr)
            u.travel_time += tr
            if tr > EPS or travel_node is not None:
                self._rec(ti, tid, "travel", t0, env.now, u.id, info.location)
            if travel_node is not None:
                ev[travel_node].succeed()
            return u

        if pool is not None and pool.policy == "plan":
            yield env.timeout(off)
            unit = yield env.process(acquire())
            t_wait = env.now
            if pre_first:
                yield simpy.AllOf(env, [ev[p] for p in pre_first])
            unit.held_idle += env.now - t_wait
        else:
            if pre_first:
                yield simpy.AllOf(env, [ev[p] for p in pre_first])
            else:
                yield env.timeout(off)
            if pool is not None:
                unit = yield env.process(acquire())
        for ph in ("setup", "work", "teardown"):
            if ph not in info.nodes:
                continue
            i = info.nodes[ph]
            if ph == "work":
                others = [p for p in nodes[i].preds if p != info.nodes.get("setup")]
                if others:
                    t_wait = env.now
                    yield simpy.AllOf(env, [ev[p] for p in others])
                    if unit is not None:
                        unit.held_idle += env.now - t_wait
            d = float(nodes[i].dur[r])
            t0 = env.now
            if d > EPS:
                yield env.timeout(d)
            if unit is not None:
                unit.busy_time += env.now - t0
            self._rec(ti, tid, ph, t0, env.now, unit.id if unit else None, info.location)
            ev[i].succeed()
        if unit is not None:
            unit.location = (ti, info.location)
            unit.jobs.append(f"T{ti}:{tid}")
            self._pool(info.resource, ti).release(unit)


def _sop_plan(net: Network, res: str, ti: int, units: list[Unit]) -> dict[str, list[tuple[int, str]]] | None:
    lanes = net.lanes.get(res)
    if not lanes:
        return None
    return {units[k].id: [(ti, t) for t in lane] for k, lane in enumerate(lanes) if k < len(units)}


def unit_counts_for(scn) -> dict[str, int]:
    return {"belt_loader": scn.belt_loaders, "catering_truck": scn.catering_trucks, "fuel_bowser": 1,
            "cleaning_crew": 1, "water_truck": 1, "lav_truck": 1}


def simulate_turn(net: Network, r: int = 0) -> dict:
    """Run one turn through the DES and return the full record used by the API/UI."""
    des = TurnDES([TurnSpec(net, r)], unit_counts_for(net.scenario), policy="plan")
    out = des.run()
    res = forward(net)  # same durations -> identical schedule; reuse its binding-predecessor graph for the CP
    crit = critical_tasks(net, res)
    A = load_assumptions()
    tat = out.tat[0]
    horizon = tat
    resources = []
    for u in out.units:
        if not u.jobs:
            continue
        resources.append({"unit": u.id, "resource": u.resource, "busy_min": round(u.busy_time, 3),
                          "travel_min": round(u.travel_time, 3), "held_idle_min": round(u.held_idle, 3),
                          "utilisation": round(u.busy_time / horizon, 4) if horizon > 0 else 0.0, "jobs": u.jobs})
    return {
        "scenario": net.scenario.model_dump(),
        "tat_min": round(tat, 3),
        "pax": int(net.quantities["pax"][r]),
        "critical_path": [t for t, v in crit.items() if v[r]],
        "events": sorted(out.log, key=lambda e: (e["start"], e["end"])),
        "waits": out.waits,
        "resources": resources,
        "assumptions_used": _assumptions_for_tasks(A),
    }


def _assumptions_for_tasks(A) -> dict[str, list[str]]:
    """Task -> assumption names behind its durations (for UI hover)."""
    m = {
        "CHOCKS_GPU": ["chocks_gpu_min"],
        "PAX_DOOR_1L": ["pax_door_open_min"], "PAX_DOOR_4L": ["pax_door_open_min"],
        "DEBOARD_1L": ["load_factor", "deboard_rate_pbb", "deboard_rate_stairs", "p_prm", "prm_deboard_extra_min"],
        "DEBOARD_4L": ["load_factor", "deboard_rate_stairs"],
        "BAGS_READY": ["outbound_bags_ready_min"],
        "CLEAN": ["cleaning_workload_person_min", "cleaning_crew_size", "cleaning_crew_efficiency_large"],
        "CAT_1R": ["catering_pos_open_min", "trolley_exchange_min_per_fste", "fste_1r_lcc", "catering_close_remove_min", "p_late_catering"],
        "CAT_4R": ["catering_pos_open_min", "trolley_exchange_min_per_fste", "fste_4r_lcc", "catering_close_remove_min", "catering_drive_between_doors_min"],
        "FUEL": ["fuel_pos_connect_min", "fuel_uplift_l", "fuel_flow_lpm", "p_late_bowser", "fuel_with_pax_setup_min"],
        "WATER": ["water_pos_min", "water_service_min", "water_remove_min"],
        "LAV": ["lav_pos_min", "lav_service_min", "lav_remove_min"],
        "UNLOAD_FWD": ["hold_open_pos_min", "bags_per_pax", "fwd_hold_share", "bulk_unload_rate"],
        "UNLOAD_AFT": ["hold_open_pos_min", "bags_per_pax", "fwd_hold_share", "bulk_unload_rate", "loader_reposition_min"],
        "LOAD_FWD": ["bags_per_pax", "bulk_load_rate", "outbound_bags_ready_min", "hold_close_remove_min"],
        "LOAD_AFT": ["bags_per_pax", "bulk_load_rate", "outbound_bags_ready_min", "p_no_show_offload", "offload_min"],
        "BOARD": ["load_factor", "ab_walk_s_per_row", "ab_stow_s_per_bag", "ab_seat_interference_s", "boarding_rate_airbus", "remote_stand_extra_min", "prm_board_extra_min"],
        "LPS_HEADCOUNT": ["lps_headcount_min"],
        "LOADSHEET": ["loadsheet_min", "p_late_loadsheet", "late_loadsheet_delay_min"],
        "DOORS_CLOSED": ["pax_door_close_min"],
    }
    return {k: [n for n in v if n in A.params] for k, v in m.items()}
