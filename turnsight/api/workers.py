"""CPU-bound jobs executed in the API's process pool. Top-level functions only (picklable on Windows spawn)."""
from __future__ import annotations

import time

import numpy as np

from ..montecarlo import compare as mc_compare
from ..montecarlo import histogram, quantile_ci
from ..montecarlo import run as mc_run
from ..montecarlo import utilisation
from ..scenario import Scenario


def mc_chunk(scn: dict, n: int, seed: int) -> dict:
    """One Monte Carlo chunk: TAT samples, per-task criticality flags, utilisation."""
    s = Scenario(**scn)
    mc = mc_run(s, n=n, seed=seed)
    keys = [k for k, ti in mc.net.tasks.items() if ti.kind != "milestone"]
    return {"tat": mc.tat.astype(np.float64), "keys": keys, "labels": {k: mc.net.tasks[k].label for k in keys},
            "crit": np.stack([mc.crit[k] for k in keys], axis=1), "util": utilisation(mc), "seconds": mc.seconds, "n": n}


def mc_aggregate(chunks: list[dict], targets: list[float]) -> dict:
    t = np.concatenate([c["tat"] for c in chunks])
    M = np.concatenate([c["crit"] for c in chunks], axis=0)
    keys, labels = chunks[0]["keys"], chunks[0]["labels"]
    n = len(t)
    se = t.std(ddof=1) / np.sqrt(n)
    codes, counts = np.unique(M, axis=0, return_counts=True)
    j = int(np.argmax(counts))
    util: dict = {}
    for c in chunks:
        for r, u in c["util"].items():
            d = util.setdefault(r, {"units": u["units"], "busy_min": 0.0, "positioned_idle_min": 0.0, "utilisation": 0.0})
            w = c["n"] / n
            for k in ("busy_min", "positioned_idle_min", "utilisation"):
                d[k] += w * u[k]
    compute_s = sum(c["seconds"] for c in chunks)
    crit = {k: float(M[:, i].mean()) for i, k in enumerate(keys)}
    return {
        "runs": n, "compute_seconds": compute_s, "runs_per_s_per_worker": round(n / compute_s) if compute_s else None,
        "mean": float(t.mean()), "mean_ci95": [float(t.mean() - 1.96 * se), float(t.mean() + 1.96 * se)],
        "std": float(t.std(ddof=1)), "p50": float(np.percentile(t, 50)), "p80": float(np.percentile(t, 80)),
        "p95": float(np.percentile(t, 95)), "p95_ci95": list(quantile_ci(t, 0.95)), "min": float(t.min()), "max": float(t.max()),
        "p_on_time": {str(k): float((t <= k).mean()) for k in targets},
        "criticality": dict(sorted(crit.items(), key=lambda kv: -kv[1])), "labels": labels,
        "critical_path_modal": {"tasks": [k for k, on in zip(keys, codes[j]) if on], "share": float(counts[j] / n)},
        "utilisation": util, "histogram": histogram(t),
    }


def compare_job(base: dict, alts: list[dict], runs: int, seed: int) -> dict:
    t0 = time.perf_counter()
    b = mc_run(Scenario(**base), n=runs, seed=seed)
    out = {"baseline": {"label": b.scenario.label, "p50": float(np.percentile(b.tat, 50)), "p95": float(np.percentile(b.tat, 95)),
                        "cdf": histogram(b.tat)}, "alternatives": []}
    for a in alts:
        m = mc_run(Scenario(**a), n=runs, seed=seed)
        c = mc_compare(b, m)
        c["cdf"] = histogram(m.tat)
        c["p50"] = float(np.percentile(m.tat, 50))
        c["p95"] = float(np.percentile(m.tat, 95))
        out["alternatives"].append(c)
    out["seconds"] = time.perf_counter() - t0
    out["runs"] = runs
    return out


def sensitivity_job(scn: dict, method: str, n: int) -> dict:
    from ..sensitivity import rank_correlation, sobol, tornado
    s = Scenario(**scn)
    t0 = time.perf_counter()
    if method == "tornado":
        res = {"tornado": tornado(s, n=n)}
    elif method == "rank":
        res = {"rank_correlation": rank_correlation(s, n=n)}
    else:
        res = {"sobol": sobol(s, n=n)}
    res["seconds"] = time.perf_counter() - t0
    return res


def turn_opt_job(scn: dict) -> dict:
    from ..optimize.rcpsp import solve_turn
    r = solve_turn(Scenario(**scn))
    return {k: v for k, v in r.items() if k != "opt_starts"}


def bank_job(pools: dict, det_time: float, reps: int) -> dict:
    from ..optimize import bank as B
    t0 = time.perf_counter()
    sch = B.make_schedule()
    cp = B.optimise(sch, pools, det_time=det_time)
    sel = B.select_policy(sch, pools, cp)
    f = B.simulate(sch, pools, "fcfs", reps=reps)
    q = f if sel["policy"] == "fcfs" else B.run_policy(sch, pools, sel, reps=reps)
    det = sel["deterministic"]
    return {
        "schedule": sch, "pools": pools, "cp_status": cp.status, "cp_objective": cp.objective, "cp_solve_s": cp.solve_s,
        "policy": sel["policy"], "nominal_total_delay": sel["det_total_delay"],
        "logs": {"fcfs": det["fcfs"]["example_log"], "optimised": det[sel["policy"]]["example_log"]},
        "stochastic": {"replications": reps, "fcfs_total_delay_mean": float(f["total_delay"].mean()),
                       "optimised_total_delay_mean": float(q["total_delay"].mean()),
                       "comparison": B.paired(f["total_delay"], q["total_delay"]),
                       "per_turn": {"fcfs": f["per_turn_delay_mean"], "optimised": q["per_turn_delay_mean"]},
                       "delayed15": {"fcfs": float(f["delayed15"].mean()), "optimised": float(q["delayed15"].mean())}},
        "seconds": time.perf_counter() - t0,
    }
