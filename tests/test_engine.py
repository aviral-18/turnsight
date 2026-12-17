"""P2: simulation engine — determinism, precedence logic, Airbus validation, DES == vectorised."""
import numpy as np
import pytest
from pydantic import ValidationError

from turnsight.engine import TurnDES, TurnSpec, simulate_turn, unit_counts_for
from turnsight.network import build_network, critical_nodes, forward
from turnsight.scenario import Scenario, baseline, improvement, improvement_names, validation


def test_seed_determinism():
    a = forward(build_network(baseline(), R=500, seed=42)).tat
    b = forward(build_network(baseline(), R=500, seed=42)).tat
    c = forward(build_network(baseline(), R=500, seed=43)).tat
    assert np.array_equal(a, b)
    assert not np.array_equal(a, c)


@pytest.mark.parametrize("name", ["airbus_full_servicing", "airbus_outstation"])
def test_airbus_chart_replica(name):
    scn = validation(name)
    tat = float(forward(build_network(scn, deterministic=True)).tat[0])
    assert abs(tat - scn.airbus_trt_min) <= 1.0, f"{name}: {tat} vs AC {scn.airbus_trt_min}"


def test_full_servicing_critical_path_matches_chart():
    net = build_network(validation("airbus_full_servicing"), deterministic=True)
    out = simulate_turn(net)
    for t in ["DEBOARD_1L", "CAT_1R", "CAT_4R", "BOARD", "LPS_HEADCOUNT", "DOORS_CLOSED"]:
        assert t in out["critical_path"]
    assert "CLEAN" not in out["critical_path"] and "FUEL" not in out["critical_path"]


@pytest.mark.parametrize("scn", [baseline()] + [improvement(n) for n in improvement_names()], ids=lambda s: s.label[:20])
def test_precedence_respected(scn):
    net = build_network(scn, R=300, seed=1)
    res = forward(net)
    for i, n in enumerate(net.nodes):
        for p in n.preds:
            assert np.all(res.start[i] >= res.end[p] - 1e-9), f"{n.id} starts before {net.nodes[p].id}"
    T = net.tasks
    board = res.start[T["BOARD"].work]
    assert np.all(board >= res.end[T["CLEAN"].work] - 1e-9)
    fuel_end = res.end[T["FUEL"].work]
    if scn.fuel_with_pax:
        assert np.all(res.start[T["DOORS_CLOSED"].work] >= res.end[T["FUEL"].last] - 1e-9)
    else:
        assert np.all(board >= fuel_end - 1e-9)
        assert np.all(res.start[T["FUEL"].work] >= res.end[T["DEBOARD_DONE"].work] - 1e-9)


def test_fuel_with_pax_relaxes_precedence():
    a = build_network(baseline().with_overrides(fuel_with_pax=False), deterministic=True)
    b = build_network(baseline().with_overrides(fuel_with_pax=True), deterministic=True)
    da = {net.nodes[p].task for p in net.nodes[net.tasks["BOARD"].work].preds} if (net := a) else set()
    db = {net.nodes[p].task for p in net.nodes[net.tasks["BOARD"].work].preds} if (net := b) else set()
    assert "FUEL" in da and "FUEL" not in db


@pytest.mark.parametrize("scn", [baseline(), validation("airbus_full_servicing"), improvement("dual_door"),
                                 improvement("plus_belt_loader"), improvement("all_combined")], ids=lambda s: s.label[:20])
def test_des_equals_vectorised(scn):
    net = build_network(scn, R=60, seed=5)
    res = forward(net)
    for r in range(net.R):
        out = TurnDES([TurnSpec(net, r)], unit_counts_for(scn)).run()
        assert abs(out.tat[0] - res.tat[r]) < 1e-9


def test_critical_path_is_binding_chain():
    net = build_network(baseline(), R=200, seed=3)
    res = forward(net)
    cn = critical_nodes(net, res)
    assert cn[net.off_index].all()
    for r in range(net.R):
        on = np.where(cn[:, r])[0]
        for i in on:
            p = res.argpred[i, r]
            if p >= 0:
                assert cn[p, r] and abs(res.end[p, r] - res.start[i, r]) < 1e-9


def test_event_log_and_resources():
    out = simulate_turn(build_network(baseline(), R=1, seed=9))
    phases = {(e["task"], e["phase"]) for e in out["events"]}
    assert ("OFF_BLOCKS", "milestone") in phases and ("BOARD", "work") in phases
    assert out["tat_min"] == pytest.approx(max(e["end"] for e in out["events"]), abs=1e-3)
    assert all(0 <= r["utilisation"] <= 1 for r in out["resources"])


@pytest.mark.parametrize("bad", [
    {"pax": 400},
    {"doors": 3},
    {"belt_loaders": 0},
    {"disruption_toggles": {"meteor": True}},
    {"forced_delays": {"catering": -5}},
    {"param_overrides": {"not_a_param": 1}},
])
def test_impossible_scenarios_rejected(bad):
    with pytest.raises(ValidationError):
        Scenario(**bad)
