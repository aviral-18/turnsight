"""P5: optimiser feasibility, solve time, and agreement with the simulator."""
import pytest

from turnsight.optimize import bank as B
from turnsight.optimize.cpmodel import TICK, TurnInput, plan_schedule
from turnsight.optimize.rcpsp import solve_turn
from turnsight.network import build_network
from turnsight.scenario import baseline


def test_rcpsp_optimal_not_worse_than_sop_and_matches_des():
    r = solve_turn(baseline(), time_limit=4.0)
    assert r["status"] == "OPTIMAL"
    assert r["optimal_tat"] <= r["sop_tat"] + 1e-9
    assert abs(r["des_check_opt"] - r["optimal_tat"]) < 0.2  # tick rounding (0.1 min)
    assert r["solve_s"] < 5.0


@pytest.fixture(scope="module")
def small_bank():
    sch = B.make_schedule(n=6, seed=3)
    pools = {"belt_loader": 3, "catering_truck": 2, "fuel_bowser": 1, "cleaning_crew": 2}
    return sch, pools, B.optimise(sch, pools, det_time=1.0)


def test_bank_solution_feasible(small_bank):
    sch, pools, cp = small_bank
    assert cp.status in ("OPTIMAL", "FEASIBLE") and cp.solve_s < 30.0
    # every shared job assigned exactly once
    for res, units in cp.plan.items():
        jobs = [j for seq in units.values() for j in seq]
        assert len(jobs) == len(set(jobs))
        assert len(units) <= pools[res]
    # precedence + unit sequencing respected: replaying the plan never starts a node earlier than the CP did
    turns = [TurnInput(build_network(baseline().with_overrides(pax=f["pax"]), deterministic=True, sop=False), f["sta"], f["std"], f["stand"])
             for f in sch]
    earliest = plan_schedule(turns, pools, B.cp_travel_factory(sch), cp.plan)
    for k, ti in enumerate(turns):
        for i, n in enumerate(ti.net.nodes):
            assert cp.node_starts[k][n.id] * TICK >= earliest[k, i] - 1


def test_bank_plan_replays_in_des(small_bank):
    sch, pools, cp = small_bank
    d = B.simulate(sch, pools, "plan", cp.plan, deterministic=True)
    assert d["total_delay"][0] <= sum(cp.delays) + 0.5  # DES runs the same order at earliest start


def test_fcfs_warm_start_never_worse(small_bank):
    sch, pools, cp = small_bank
    f = B.simulate(sch, pools, "fcfs", deterministic=True)
    late_w = 5.0
    fcfs_obj = f["total_delay"][0] + late_w * f["delayed"][0]
    assert cp.objective <= fcfs_obj + 0.5
