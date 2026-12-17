"""Single-turn RCPSP: minimise off-blocks given the precedence graph and equipment counts (CP-SAT),
compared with the standard operating sequence (SOP lanes) evaluated under the same rules."""
from __future__ import annotations

from ..config import load_assumptions
from ..engine import TurnDES, TurnSpec
from ..network import build_network
from ..scenario import Scenario
from .cpmodel import TICK, TurnInput, plan_schedule, solve

SHARED = ("belt_loader", "catering_truck", "fuel_bowser", "cleaning_crew")


def _pools(scn: Scenario) -> dict[str, int]:
    return {"belt_loader": scn.belt_loaders, "catering_truck": scn.catering_trucks, "fuel_bowser": 1, "cleaning_crew": 1}


def _travel():
    A = load_assumptions()
    rep = {"catering_truck": A.v("catering_drive_between_doors_min"), "belt_loader": A.v("loader_reposition_min")}
    return lambda res, a, b: 0.0 if a[1] == b[1] else float(rep.get(res, 0.0))


def sop_plan(scn: Scenario) -> dict:
    net = build_network(scn, deterministic=True)  # SOP lanes
    plan = {}
    for res in SHARED:
        lanes = net.lanes.get(res, [])
        plan[res] = {f"{res}#{u + 1}": [(0, t) for t in lane] for u, lane in enumerate(lanes)}
    return plan


def solve_turn(scn: Scenario, time_limit: float = 4.0) -> dict:
    net = build_network(scn, deterministic=True, sop=False)
    turns = [TurnInput(net, 0.0, None, 0)]
    pools = _pools(scn)
    sop = sop_plan(scn)
    sop_ticks = plan_schedule(turns, pools, _travel(), sop)
    sop_tat = (sop_ticks[0, net.off_index] + 0) / TICK
    cp = solve(turns, pools, _travel(), objective="makespan", time_limit=time_limit, hint_plan=sop)

    def des(plan):
        d = TurnDES([TurnSpec(net, 0)], {**pools, "water_truck": 1, "lav_truck": 1}, policy="plan", plan=plan,
                    shared=set(SHARED))
        return d.run().tat[0]

    return {"scenario": scn.label, "pools": pools, "status": cp.status, "solve_s": cp.solve_s,
            "sop_tat": sop_tat, "optimal_tat": cp.off_blocks[0], "saved": sop_tat - cp.off_blocks[0],
            "best_bound": cp.best_bound, "des_check_sop": des(sop), "des_check_opt": des(cp.plan),
            "sop_plan": sop, "opt_plan": cp.plan, "opt_starts": cp.node_starts[0]}
