"""P4: Monte Carlo statistics."""
import numpy as np

from turnsight import montecarlo as MC
from turnsight import sensitivity as SA
from turnsight.scenario import baseline, improvement


def test_quantile_ci_brackets_true_quantile():
    rng = np.random.default_rng(0)
    hits = 0
    for _ in range(200):
        x = rng.normal(size=2000)
        lo, hi = MC.quantile_ci(x, 0.95)
        hits += lo <= 1.6449 <= hi
    assert hits / 200 > 0.9


def test_summary_consistency():
    s = MC.summary(MC.run(baseline(), n=3000, seed=1))
    assert s["p50"] <= s["p80"] <= s["p95"] <= s["max"]
    assert s["mean_ci95"][0] < s["mean"] < s["mean_ci95"][1]
    probs = [s["p_on_time"][k] for k in sorted(s["p_on_time"], key=float)]
    assert probs == sorted(probs)
    assert abs(s["criticality"]["DOORS_CLOSED"] - 1.0) < 1e-12


def test_common_random_numbers_pairing():
    b = MC.run(baseline(), n=2000, seed=4)
    same = MC.compare(b, MC.run(baseline(), n=2000, seed=4))
    assert same["mean_saved"] == 0 and same["p95_saved"] == 0
    c = MC.compare(b, MC.run(improvement("plus_belt_loader"), n=2000, seed=4))
    assert c["mean_saved"] >= 0 and c["share_runs_faster"] > 0


def test_convergence_shrinks():
    conv = MC.convergence(baseline(), sizes=(200, 2000, 20000))
    w = [c["mean_ci_halfwidth"] for c in conv]
    assert w[0] > w[1] > w[2]


def test_every_estimate_in_sensitivity_scope():
    from turnsight.config import load_assumptions
    A = load_assumptions()
    for name, p in A.params.items():
        if p.confidence == "engineering_estimate" and p.group not in ("geometry",):
            assert p.in_sensitivity or name in ("seats_a320neo", "cleaning_crew_size"), name
    rel = SA.relevant_params(baseline())
    assert "load_factor" in rel and "bags_per_pax" in rel
