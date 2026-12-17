"""Build the phase-level activity network for one turn and evaluate it (vectorised over runs).

The network is a DAG of phase nodes (TASK.travel / TASK.setup / TASK.work / TASK.teardown / milestones).
Resource sequencing for a single turn follows the standard operating sequence (SOP lanes in precedence.yaml):
consecutive tasks of one equipment unit are joined by a travel node. With the dispatch order fixed this way,
earliest-start scheduling of the DAG is exactly what the SimPy discrete-event engine produces for the same
sampled durations (verified in tests/test_engine.py), so Monte Carlo can use this numpy fast path.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

from .config import REPORTS, load_assumptions, load_precedence
from .scenario import Scenario

PHASES = ("travel", "setup", "work", "teardown")


@dataclass
class Node:
    id: str
    task: str
    phase: str
    preds: list[int]
    dur: np.ndarray


@dataclass
class TaskInfo:
    id: str
    label: str
    resource: str | None
    location: str | None
    kind: str
    nodes: dict[str, int] = field(default_factory=dict)  # phase -> node index

    @property
    def first(self) -> int:
        for ph in PHASES[1:]:
            if ph in self.nodes:
                return self.nodes[ph]
        return self.nodes["milestone"]

    @property
    def work(self) -> int:
        return self.nodes.get("work", self.nodes.get("milestone"))  # type: ignore[return-value]

    @property
    def last(self) -> int:
        for ph in ("teardown", "work", "milestone"):
            if ph in self.nodes:
                return self.nodes[ph]
        raise KeyError(self.id)


@dataclass
class Network:
    scenario: Scenario
    R: int
    nodes: list[Node]
    tasks: dict[str, TaskInfo]
    lanes: dict[str, list[list[str]]]
    samples: dict[str, np.ndarray]
    quantities: dict[str, np.ndarray]
    reposition: dict[str, np.ndarray]
    off_index: int
    order: list[int]

    def node_index(self, nid: str) -> int:
        for i, n in enumerate(self.nodes):
            if n.id == nid:
                return i
        raise KeyError(nid)


@dataclass
class Result:
    start: np.ndarray  # (N, R)
    end: np.ndarray
    argpred: np.ndarray  # (N, R) index of binding predecessor, -1 if none

    @property
    def tat(self) -> np.ndarray:
        return self._tat

    def set_tat(self, t: np.ndarray) -> None:
        self._tat = t


# ----------------------------------------------------------------------------- boarding fit (from P3)
@lru_cache(maxsize=1)
def boarding_fit() -> dict:
    p = REPORTS / "boarding_fit.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {}


def _when_ok(cond: dict | None, flags: dict) -> bool:
    if not cond:
        return True
    return all(flags.get(k) == v for k, v in cond.items())


def _sample_params(scn: Scenario, R: int, rng: np.random.Generator | None, deterministic: bool,
                   fixed: dict[str, np.ndarray] | None) -> dict[str, np.ndarray]:
    A = load_assumptions()
    out: dict[str, np.ndarray] = {}
    for name in sorted(A.params):
        p = A.params[name]
        if isinstance(p.value, list):
            continue
        if deterministic or rng is None:
            out[name] = np.full(R, p.nominal())
        else:
            out[name] = p.sample(R, rng)
    for k, v in scn.param_overrides.items():
        out[k] = np.full(R, float(v))
    if fixed:
        for k, v in fixed.items():
            out[k] = np.asarray(v, dtype=float)
    return out


def _quantities(scn: Scenario, s: dict[str, np.ndarray], R: int, rng: np.random.Generator | None,
                deterministic: bool) -> dict[str, np.ndarray]:
    """Compute '@' durations from scenario + sampled parameters."""
    q: dict[str, np.ndarray] = {}
    def dis(name: str) -> bool:
        return scn.disruption_on(name) and not deterministic

    def occur(pname: str) -> np.ndarray:  # 0/1 occurrence draw of a bernoulli disruption parameter
        return s[pname]

    seats = scn.seats
    pax = np.full(R, float(scn.pax)) if scn.pax is not None else np.round(seats * np.clip(s["load_factor"], 0, 1))
    q["pax"] = pax
    q["chocks_gpu"] = s["chocks_gpu_min"] if scn.chocks_gpu else np.zeros(R)

    # deplaning
    rate_1l = s["deboard_rate_pbb"] if scn.stand == "contact" else s["deboard_rate_stairs"]
    prm = occur("p_prm") if dis("prm") else np.zeros(R)
    if scn.doors == 1:
        q["deboard_1L"] = pax / rate_1l
        q["deboard_4L"] = np.zeros(R)
    else:
        q["deboard_1L"] = (pax / 2) / rate_1l
        q["deboard_4L"] = (pax / 2) / s["deboard_rate_stairs"]
    q["deboard_1L"] = q["deboard_1L"] + prm * s["prm_deboard_extra_min"]

    fd = scn.forced_delays
    q["bags_ready"] = s["outbound_bags_ready_min"] + fd.get("bags", 0.0)

    # cleaning
    if scn.cleaning_fixed_min is not None:
        q["clean"] = np.full(R, scn.cleaning_fixed_min)
    else:
        n = scn.cleaning_crew_size
        eff_crew = min(n, 4) + max(0, n - 4) * s["cleaning_crew_efficiency_large"]
        seat_scale = seats / load_assumptions().v("seats_a321neo")
        q["clean"] = s["cleaning_workload_person_min"] * seat_scale / eff_crew

    # catering
    late_cat = (occur("p_late_catering") * s["late_catering_delay_min"]) if dis("late_catering") else np.zeros(R)
    q["cat_setup"] = s["catering_pos_open_min"].copy()
    q["cat_setup_first"] = s["catering_pos_open_min"] + late_cat + fd.get("catering", 0.0)
    f1 = np.full(R, float(scn.fste_1r)) if scn.fste_1r is not None else s["fste_1r_lcc"]
    f4 = np.full(R, float(scn.fste_4r)) if scn.fste_4r is not None else s["fste_4r_lcc"]
    q["cat_1r"] = f1 * s["trolley_exchange_min_per_fste"]
    q["cat_4r"] = f4 * s["trolley_exchange_min_per_fste"]

    # fuel
    late_b = (occur("p_late_bowser") * s["late_bowser_delay_min"]) if dis("late_bowser") else np.zeros(R)
    q["fuel_setup"] = s["fuel_pos_connect_min"] + late_b + fd.get("bowser", 0.0) + \
        (s["fuel_with_pax_setup_min"] if scn.fuel_with_pax else 0.0)
    uplift = np.full(R, scn.fuel_uplift_l) if scn.fuel_uplift_l is not None else s["fuel_uplift_l"]
    q["fuel"] = uplift / s["fuel_flow_lpm"]

    # cargo
    if scn.cargo_mode == "uld":
        per_hold = s["uld_containers_per_hold"] * s["uld_min_per_container"]
        q["unload_fwd"] = per_hold.copy()
        q["unload_aft"] = per_hold.copy()
        q["load_fwd"] = per_hold.copy()
        q["load_aft"] = per_hold.copy()
    else:
        bags = pax * s["bags_per_pax"]
        sh = s["fwd_hold_share"]
        q["unload_fwd"] = bags * sh / s["bulk_unload_rate"]
        q["unload_aft"] = bags * (1 - sh) / s["bulk_unload_rate"]
        q["load_fwd"] = bags * sh / s["bulk_load_rate"]
        q["load_aft"] = bags * (1 - sh) / s["bulk_load_rate"]
    if dis("no_show_offload"):
        q["load_aft"] = q["load_aft"] + occur("p_no_show_offload") * s["offload_min"]

    # boarding
    if scn.boarding_source == "airbus_rate":
        q["board"] = pax / scn.doors / s["boarding_rate_airbus"]
    else:
        q["board"] = _boarding_minutes(scn, pax, R, rng, deterministic, s)
    if scn.stand == "remote":
        q["board"] = q["board"] + s["remote_stand_extra_min"]
    if dis("prm"):
        q["board"] = q["board"] + prm * s["prm_board_extra_min"]

    late_ls = (occur("p_late_loadsheet") * s["late_loadsheet_delay_min"]) if dis("late_loadsheet") else np.zeros(R)
    q["loadsheet"] = s["loadsheet_min"] + late_ls + fd.get("loadsheet", 0.0)
    return q


def _boarding_minutes(scn: Scenario, pax: np.ndarray, R: int, rng, deterministic: bool,
                      s: dict[str, np.ndarray]) -> np.ndarray:
    """Boarding time from the agent-model fit: lognormal minutes-per-passenger for (strategy, doors)."""
    fit = boarding_fit().get("fits", {}).get(f"{scn.boarding_strategy}|{scn.doors}")
    if fit is None:  # P3 not run yet -> Airbus planning rate
        return pax / scn.doors / s["boarding_rate_airbus"]
    if "board_u" in s:  # explicit uniform input (Sobol): inverse-CDF of the fitted lognormal
        from scipy.stats import norm
        per = np.exp(fit["mu"] + fit["sigma"] * norm.ppf(np.clip(s["board_u"], 1e-9, 1 - 1e-9)))
    elif deterministic or rng is None:
        per = np.full(R, fit["mean_min_per_pax"])
    else:
        per = rng.lognormal(fit["mu"], fit["sigma"], R)
    return pax * per


def build_network(scn: Scenario, R: int = 1, seed: int | None = 0, deterministic: bool = False,
                  fixed_samples: dict[str, np.ndarray] | None = None, sop: bool = True) -> Network:
    """sop=False: no SOP lanes (station bank: equipment dispatched by FCFS or an optimiser plan)."""
    prec = load_precedence()
    flags = scn.flags()
    rng = None if deterministic else np.random.default_rng(seed)
    s = _sample_params(scn, R, rng, deterministic, fixed_samples)
    q = _quantities(scn, s, R, rng, deterministic)

    def dur(key: str | None) -> np.ndarray:
        if key is None:
            return np.zeros(R)
        if key.startswith("@"):
            return np.asarray(q[key[1:]], dtype=float)
        return np.asarray(s[key], dtype=float)

    nodes: list[Node] = []
    tasks: dict[str, TaskInfo] = {}
    tdefs = [t for t in prec["tasks"] if _when_ok(t.get("when"), flags)]

    # 1) create nodes
    for t in tdefs:
        ti = TaskInfo(id=t["id"], label=t["label"], resource=t.get("resource"), location=t.get("location"),
                      kind=t.get("kind", "task"))
        if ti.kind == "milestone":
            ti.nodes["milestone"] = len(nodes)
            nodes.append(Node(t["id"], t["id"], "milestone", [], np.zeros(R)))
        else:
            if "setup" in t:
                ti.nodes["setup"] = len(nodes)
                nodes.append(Node(f"{t['id']}.setup", t["id"], "setup", [], dur(t["setup"]).copy()))
            ti.nodes["work"] = len(nodes)
            nodes.append(Node(f"{t['id']}.work", t["id"], "work", [], dur(t.get("work")).copy()))
            if "teardown" in t:
                ti.nodes["teardown"] = len(nodes)
                nodes.append(Node(f"{t['id']}.teardown", t["id"], "teardown", [], dur(t["teardown"]).copy()))
        tasks[ti.id] = ti

    def ref_index(ref) -> int | None:
        if isinstance(ref, str):
            ref = {"task": ref}
        if not _when_ok(ref.get("when"), flags) or ref["task"] not in tasks:
            return None
        ti = tasks[ref["task"]]
        return ti.last if ref.get("end") else ti.work

    # 2) intra-task + precedence edges
    for t in tdefs:
        ti = tasks[t["id"]]
        if "setup" in ti.nodes:
            nodes[ti.nodes["work"]].preds.append(ti.nodes["setup"])
        if "teardown" in ti.nodes:
            nodes[ti.nodes["teardown"]].preds.append(ti.nodes["work"])
        for ref in t.get("setup_after", []) + ([] if sop else t.get("bank_setup_after", [])):
            j = ref_index(ref)
            if j is not None:
                nodes[ti.first].preds.append(j)
        for ref in t.get("after", []):
            j = ref_index(ref)
            if j is not None:
                nodes[ti.work].preds.append(j)

    # 3) SOP lanes for equipment -> travel nodes
    counts = {"belt_loader": scn.belt_loaders, "catering_truck": scn.catering_trucks}
    lanes: dict[str, list[list[str]]] = {}
    repos: dict[str, np.ndarray] = {}
    for res, rdef in prec["resources"].items():
        key = rdef.get("reposition")
        repos[res] = s[key] if key else np.zeros(R)
        by_count = prec["sop_lanes"].get(res, {})
        if not by_count:
            continue
        if not sop:
            if res == "catering_truck" and "CAT_1R" in tasks and "setup" in tasks["CAT_1R"].nodes:
                nodes[tasks["CAT_1R"].nodes["setup"]].dur = q["cat_setup_first"].copy()
            continue
        n = counts.get(res, 1)
        k = n if n in by_count else max(c for c in by_count if c <= n)
        lane_set = [[x for x in lane if x in tasks] for lane in by_count[k]]
        lane_set = [ln for ln in lane_set if ln]
        lanes[res] = lane_set
        for lane in lane_set:
            # late-arrival disruption applies to the first job of each catering lane only
            first = tasks[lane[0]]
            if res == "catering_truck" and "setup" in first.nodes:
                nodes[first.nodes["setup"]].dur = q["cat_setup_first"].copy()
            for a, b in zip(lane, lane[1:]):
                ta, tb = tasks[a], tasks[b]
                same_spot = ta.location == tb.location
                if same_spot:  # equipment stays positioned (AC Fig 5-2-0-991-007: loaders idle in place between unload and load)
                    if "teardown" in ta.nodes:
                        nodes[ta.nodes["teardown"]].dur = np.zeros(R)
                    if "setup" in tb.nodes:
                        nodes[tb.nodes["setup"]].dur = np.zeros(R)
                tr = np.zeros(R) if same_spot else repos[res]
                tb.nodes["travel"] = len(nodes)
                nodes.append(Node(f"{b}.travel", b, "travel", [ta.last], tr.copy()))
                nodes[tb.first].preds.append(tb.nodes["travel"])

    # 4) OFF-BLOCKS waits for every equipment removal
    off = tasks["OFF_BLOCKS"].nodes["milestone"]
    for ti in tasks.values():
        if ti.resource and ti.last not in nodes[off].preds:
            nodes[off].preds.append(ti.last)

    order = _topo(nodes)
    return Network(scenario=scn, R=R, nodes=nodes, tasks=tasks, lanes=lanes, samples=s, quantities=q,
                   reposition=repos, off_index=off, order=order)


def _topo(nodes: list[Node]) -> list[int]:
    indeg = [len(set(n.preds)) for n in nodes]
    succ: dict[int, list[int]] = {i: [] for i in range(len(nodes))}
    for i, n in enumerate(nodes):
        for p in set(n.preds):
            succ[p].append(i)
    ready = [i for i, d in enumerate(indeg) if d == 0]
    out = []
    while ready:
        i = ready.pop(0)
        out.append(i)
        for j in succ[i]:
            indeg[j] -= 1
            if indeg[j] == 0:
                ready.append(j)
    if len(out) != len(nodes):
        raise ValueError("precedence graph has a cycle")
    return out


def forward(net: Network) -> Result:
    """Earliest-start schedule for all runs at once."""
    N, R = len(net.nodes), net.R
    start = np.zeros((N, R))
    end = np.zeros((N, R))
    argp = np.full((N, R), -1, dtype=np.int32)
    for i in net.order:
        n = net.nodes[i]
        if n.preds:
            pe = end[n.preds]  # (P, R)
            k = np.argmax(pe, axis=0)
            start[i] = pe[k, np.arange(R)]
            argp[i] = np.asarray(n.preds, dtype=np.int32)[k]
        end[i] = start[i] + n.dur
    res = Result(start=start, end=end, argpred=argp)
    res.set_tat(end[net.off_index].copy())
    return res


def critical_nodes(net: Network, res: Result) -> np.ndarray:
    """Boolean (N, R): node lies on the binding (critical) chain ending at OFF-BLOCKS."""
    N, R = res.start.shape
    crit = np.zeros((N, R), dtype=bool)
    cur = np.full(R, net.off_index, dtype=np.int64)
    alive = np.ones(R, dtype=bool)
    cols = np.arange(R)
    for _ in range(N + 1):
        crit[cur[alive], cols[alive]] = True
        nxt = res.argpred[cur, cols]
        alive = alive & (nxt >= 0)
        if not alive.any():
            break
        cur = np.where(alive, nxt, cur)
    return crit


def critical_tasks(net: Network, res: Result, crit_nodes: np.ndarray | None = None) -> dict[str, np.ndarray]:
    """Task -> bool (R,) on critical path. A zero-length phase only counts if the task also has positive time on it."""
    cn = critical_nodes(net, res) if crit_nodes is None else crit_nodes
    out = {}
    for tid, ti in net.tasks.items():
        idx = list(ti.nodes.values())
        on = np.zeros(net.R, dtype=bool)
        for i in idx:
            on |= cn[i] & (net.nodes[i].dur > 1e-9)
        out[tid] = on
    return out
