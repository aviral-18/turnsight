"""P3: boarding agent model."""
import numpy as np

from turnsight.boarding import BoardingParams, Cabin, boarding_order, replicate, simulate
from turnsight.network import boarding_fit, build_network
from turnsight.scenario import baseline


def test_cabin_matches_airbus_seat_count():
    assert len(Cabin.a321neo().seats) == 220  # AC Fig 2-4-1-991-004-A01


def test_seed_determinism():
    a = replicate("random", 1, 20, seed=3, n_pax=150)
    b = replicate("random", 1, 20, seed=3, n_pax=150)
    assert np.array_equal(a, b)


def test_literature_ranking_single_door():
    m = {s: replicate(s, 1, 150, seed=7, n_pax=198).mean() for s in ("steffen", "outside_in", "random", "back_to_front")}
    assert m["steffen"] < m["outside_in"] < m["random"] < m["back_to_front"]


def test_dual_door_faster():
    assert replicate("random", 2, 100, seed=1, n_pax=198).mean() < replicate("random", 1, 100, seed=1, n_pax=198).mean()


def test_door_headway_lower_bound_and_all_seated():
    p = BoardingParams.from_config()
    r = simulate("random", 1, 198, np.random.default_rng(0), record=True)
    assert r["pax"] == 198 and len(r["traces"]["1L"]) == 198
    assert r["minutes"] * 60 >= (198 - 1) * p.headway_s - 1e-6


def test_no_overtaking_and_single_occupancy():
    r = simulate("outside_in", 1, 120, np.random.default_rng(5), record=True)
    tr = r["traces"]["1L"]
    occupancy: dict[int, list[tuple[float, float]]] = {}
    for p in tr:
        cells = p["cells"]
        assert all(b >= a for a, b in zip(cells, cells[1:]))
        for c, t_in in enumerate(cells, start=1):
            t_out = cells[c] if c < len(cells) else p["seated"]
            occupancy.setdefault(c, []).append((t_in, t_out))
    for spans in occupancy.values():
        spans.sort()
        for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
            assert b0 >= a1 - 1e-9  # a cell holds one passenger at a time


def test_steffen_order_structure():
    seats = [(r, c) for r in range(1, 7) for c in "ABCDEF"]
    order = boarding_order("steffen", seats, np.random.default_rng(0), lambda r: r - 1)
    assert [s[1] in "AF" for s in order[:12]] == [True] * 12  # windows first
    assert order[0][0] == 6  # farthest row first


def test_network_uses_fitted_boarding():
    assert boarding_fit().get("fits"), "run scripts/run_boarding.py first"
    net = build_network(baseline(), deterministic=True)
    fit = boarding_fit()["fits"]["back_to_front|1"]
    assert abs(net.quantities["board"][0] - net.quantities["pax"][0] * fit["mean_min_per_pax"]) < 1e-9
