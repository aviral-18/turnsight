"""Sensitivity: one-at-a-time tornado, Spearman rank correlation, and Sobol indices (SALib)."""
from __future__ import annotations

import numpy as np
from SALib.analyze import sobol as sobol_analyze
from SALib.sample import sobol as sobol_sample
from scipy import stats

from .config import load_assumptions
from .montecarlo import run, settings
from .network import boarding_fit
from .scenario import Scenario


def relevant_params(scn: Scenario) -> list[str]:
    """TAT-scope sensitivity parameters that actually enter this scenario's network."""
    A = load_assumptions()
    names = A.tat_sensitivity_params()
    if scn.boarding_source != "agent_model":
        names = [n for n in names if not n.startswith("ab_")]
    if scn.cargo_mode != "bulk":
        names = [n for n in names if n not in ("bulk_unload_rate", "bulk_load_rate", "bags_per_pax")]
    if not scn.fuel_with_pax:
        names = [n for n in names if n != "fuel_with_pax_setup_min"]
    if scn.stand != "remote":
        names = [n for n in names if n not in ("remote_stand_extra_min", "deboard_rate_stairs")]
    if scn.stand == "remote" and scn.doors == 2:
        names = [n for n in names if n != "deboard_rate_pbb"]
    if scn.cleaning_crew_size <= 4:
        names = [n for n in names if n != "cleaning_crew_efficiency_large"]
    if scn.fste_1r is not None:
        names = [n for n in names if n != "fste_1r_lcc"]
    if scn.fste_4r is not None:
        names = [n for n in names if n != "fste_4r_lcc"]
    if not scn.disruptions:
        names = [n for n in names if A[n].group != "disruption"]
    return names


def tornado(scn: Scenario, n: int = 4000, seed: int = 21) -> list[dict]:
    """OAT: each parameter pinned at its low / high bound (P5/P95, or 0 / 2p for disruption probabilities),
    everything else stochastic with common random numbers. Effect on mean and P95 TAT."""
    A = load_assumptions()
    base = run(scn, n=n, seed=seed).tat
    out = []
    for name in relevant_params(scn):
        lo, hi = A[name].bounds()
        r = {}
        for tag, v in (("low", lo), ("high", hi)):
            fixed = None
            over = dict(scn.param_overrides)
            if A[name].dist_type == "bernoulli":
                # probability changed -> occurrence redrawn with the same uniforms (CRN)
                u = np.random.default_rng(seed + 991).random(n)
                fixed = {name: (u < v).astype(float)}
            else:
                over[name] = v
            t = run(scn.with_overrides(param_overrides=over), n=n, seed=seed, fixed_samples=fixed).tat
            r[tag] = (float(t.mean()), float(np.percentile(t, 95)))
        out.append({"param": name, "low_value": lo, "high_value": hi, "confidence": A[name].confidence,
                    "mean_low": r["low"][0], "mean_high": r["high"][0], "p95_low": r["low"][1], "p95_high": r["high"][1],
                    "swing_mean": abs(r["high"][0] - r["low"][0]), "swing_p95": abs(r["high"][1] - r["low"][1])})
    base_mean, base_p95 = float(base.mean()), float(np.percentile(base, 95))
    for o in out:
        o["base_mean"], o["base_p95"] = base_mean, base_p95
    return sorted(out, key=lambda o: -o["swing_mean"])


def rank_correlation(scn: Scenario, n: int = 10000, seed: int = 2026) -> list[dict]:
    mc = run(scn, n=n, seed=seed)
    t = mc.tat
    out = []
    for name in relevant_params(scn):
        x = mc.net.samples[name]
        if np.ptp(x) == 0:
            continue
        rho = stats.spearmanr(x, t).statistic
        out.append({"param": name, "spearman": float(rho)})
    return sorted(out, key=lambda o: -abs(o["spearman"]))


def _ppf(name: str, u: np.ndarray) -> np.ndarray:
    A = load_assumptions()
    p = A[name]
    d = p.distribution
    if p.dist_type == "lognormal":
        s = np.sqrt(np.log(1 + d["cv"] ** 2))
        return np.exp(np.log(d["mean"]) - s * s / 2 + s * stats.norm.ppf(u))
    if p.dist_type == "triangular":
        lo, mo, hi = d["low"], d["mode"], d["high"]
        return stats.triang.ppf(u, (mo - lo) / (hi - lo), loc=lo, scale=hi - lo)
    if p.dist_type == "bernoulli":
        return (u < d["p"]).astype(float)
    lo, hi = p.bounds()  # fixed engineering estimate: uniform over ±25 %
    return lo + (hi - lo) * u


def sobol(scn: Scenario, n: int | None = None, seed: int = 5) -> dict:
    """First-order (S1) and total (ST) Sobol indices of TAT w.r.t. every uncertain input, sampled through
    each input's own distribution (inverse CDF of uniform Saltelli/Sobol' sequences)."""
    n = n or settings()["sobol_n"]
    names = relevant_params(scn)
    use_board = scn.boarding_source == "agent_model" and bool(boarding_fit().get("fits"))
    inputs = names + (["board_u"] if use_board else [])
    problem = {"num_vars": len(inputs), "names": inputs, "bounds": [[1e-6, 1 - 1e-6]] * len(inputs)}
    U = sobol_sample.sample(problem, n, calc_second_order=False, seed=seed)
    fixed = {nm: _ppf(nm, U[:, k]) for k, nm in enumerate(names)}
    if use_board:
        fixed["board_u"] = U[:, -1]
    mc = run(scn, n=U.shape[0], seed=seed, fixed_samples=fixed)
    Si = sobol_analyze.analyze(problem, mc.tat, calc_second_order=False, seed=seed)
    rows = [{"param": nm if nm != "board_u" else "boarding_time_variability", "S1": float(Si["S1"][k]),
             "S1_conf": float(Si["S1_conf"][k]), "ST": float(Si["ST"][k]), "ST_conf": float(Si["ST_conf"][k])}
            for k, nm in enumerate(inputs)]
    rows.sort(key=lambda r: -r["ST"])
    return {"n_base": n, "evaluations": int(U.shape[0]), "seconds": mc.seconds, "indices": rows,
            "sum_S1": float(sum(r["S1"] for r in rows))}
