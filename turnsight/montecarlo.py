"""Monte Carlo analytics on the vectorised network: distributions, criticality, utilisation, comparisons, convergence."""
from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

from .config import load_precedence, load_scenarios
from .network import Network, Result, build_network, critical_tasks, forward
from .scenario import Scenario


def settings() -> dict:
    return load_scenarios()["analysis"]


@dataclass
class MCRun:
    scenario: Scenario
    net: Network
    res: Result
    crit: dict[str, np.ndarray]
    seconds: float

    @property
    def tat(self) -> np.ndarray:
        return self.res.tat


def run(scn: Scenario, n: int | None = None, seed: int | None = None,
        fixed_samples: dict[str, np.ndarray] | None = None) -> MCRun:
    st = settings()
    n = n or st["mc_runs"]
    seed = st["seed"] if seed is None else seed
    t0 = time.perf_counter()
    net = build_network(scn, R=n, seed=seed, fixed_samples=fixed_samples)
    res = forward(net)
    crit = critical_tasks(net, res)
    return MCRun(scn, net, res, crit, time.perf_counter() - t0)


def quantile_ci(x: np.ndarray, q: float, z: float = 1.96) -> tuple[float, float]:
    """Distribution-free CI for a quantile from binomial order statistics."""
    n = len(x)
    xs = np.sort(x)
    lo = int(np.floor(n * q - z * np.sqrt(n * q * (1 - q))))
    hi = int(np.ceil(n * q + z * np.sqrt(n * q * (1 - q))))
    return float(xs[max(lo, 0)]), float(xs[min(hi, n - 1)])


def summary(mc: MCRun, targets: list[float] | None = None) -> dict:
    t = mc.tat
    n = len(t)
    targets = targets or settings()["targets_min"]
    se = t.std(ddof=1) / np.sqrt(n)
    out = {
        "scenario": mc.scenario.label, "scenario_key": mc.scenario.key(), "runs": n,
        "runs_per_s": round(n / mc.seconds) if mc.seconds > 0 else None,
        "mean": float(t.mean()), "mean_ci95": [float(t.mean() - 1.96 * se), float(t.mean() + 1.96 * se)],
        "std": float(t.std(ddof=1)),
        "p50": float(np.percentile(t, 50)), "p80": float(np.percentile(t, 80)), "p95": float(np.percentile(t, 95)),
        "p95_ci95": list(quantile_ci(t, 0.95)), "min": float(t.min()), "max": float(t.max()),
        "p_on_time": {str(k): float((t <= k).mean()) for k in targets},
        "criticality": {k: float(v.mean()) for k, v in sorted(mc.crit.items(), key=lambda kv: -kv[1].mean())
                        if mc.net.tasks[k].kind not in ("milestone",)},
        "utilisation": utilisation(mc),
        "critical_path_modal": modal_path(mc),
    }
    return out


def histogram(t: np.ndarray, bins: int = 60) -> dict:
    lo, hi = float(np.floor(t.min())), float(np.ceil(np.percentile(t, 99.9)))
    h, edges = np.histogram(np.clip(t, lo, hi), bins=bins, range=(lo, hi))
    xs = np.sort(t)
    grid = np.linspace(lo, hi, 121)
    cdf = np.searchsorted(xs, grid, side="right") / len(xs)
    return {"edges": edges.round(3).tolist(), "counts": h.tolist(), "cdf_x": grid.round(3).tolist(),
            "cdf_y": cdf.round(5).tolist()}


def utilisation(mc: MCRun) -> dict:
    """Per resource type: mean busy minutes (travel+setup+work+teardown), mean positioned-idle minutes, busy share of TAT."""
    prec = load_precedence()
    net, res = mc.net, mc.res
    out = {}
    for rtype in prec["resources"]:
        busy = np.zeros(net.R)
        idle = np.zeros(net.R)
        for ti in net.tasks.values():
            if ti.resource != rtype:
                continue
            for ph, i in ti.nodes.items():
                busy += net.nodes[i].dur
            if "setup" in ti.nodes and "work" in ti.nodes:
                idle += res.start[ti.nodes["work"]] - res.end[ti.nodes["setup"]]
        units = {"belt_loader": mc.scenario.belt_loaders, "catering_truck": mc.scenario.catering_trucks}.get(rtype, 1)
        if not busy.any():
            continue
        out[rtype] = {"units": units, "busy_min": float(busy.mean()), "positioned_idle_min": float(idle.mean()),
                      "utilisation": float((busy / (units * mc.tat)).mean())}
    return out


def modal_path(mc: MCRun) -> dict:
    """Most frequent critical task set and how often it occurs."""
    keys = [k for k, ti in mc.net.tasks.items() if ti.kind != "milestone"]
    M = np.stack([mc.crit[k] for k in keys], axis=1)
    codes, counts = np.unique(M, axis=0, return_counts=True)
    j = int(np.argmax(counts))
    return {"tasks": [k for k, on in zip(keys, codes[j]) if on], "share": float(counts[j] / mc.net.R)}


def compare(base: MCRun, alt: MCRun, n_boot: int | None = None, seed: int = 7) -> dict:
    """Paired comparison with common random numbers (same seed => same draws for shared inputs)."""
    n_boot = n_boot or settings()["bootstrap"]
    a, b = base.tat, alt.tat
    d = a - b
    se = d.std(ddof=1) / np.sqrt(len(d))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(a), size=(n_boot, len(a)))
    p95_diff = np.percentile(a[idx], 95, axis=1) - np.percentile(b[idx], 95, axis=1)
    p50_diff = np.percentile(a[idx], 50, axis=1) - np.percentile(b[idx], 50, axis=1)
    cb = {k: float(v.mean()) for k, v in base.crit.items()}
    ca = {k: float(v.mean()) for k, v in alt.crit.items()}
    crit_diff = {k: round(ca.get(k, 0.0) - cb.get(k, 0.0), 4) for k in sorted(set(cb) | set(ca))
                 if abs(ca.get(k, 0.0) - cb.get(k, 0.0)) >= 0.005 and k not in ("ON_BLOCKS", "OFF_BLOCKS")}
    tg = settings()["targets_min"]
    return {
        "baseline": base.scenario.label, "scenario": alt.scenario.label,
        "mean_saved": float(d.mean()), "mean_saved_ci95": [float(d.mean() - 1.96 * se), float(d.mean() + 1.96 * se)],
        "p50_saved": float(np.percentile(a, 50) - np.percentile(b, 50)),
        "p50_saved_ci95": [float(np.percentile(p50_diff, 2.5)), float(np.percentile(p50_diff, 97.5))],
        "p95_saved": float(np.percentile(a, 95) - np.percentile(b, 95)),
        "p95_saved_ci95": [float(np.percentile(p95_diff, 2.5)), float(np.percentile(p95_diff, 97.5))],
        "share_runs_faster": float((d > 1e-9).mean()),
        "p_on_time_baseline": {str(k): float((a <= k).mean()) for k in tg},
        "p_on_time_scenario": {str(k): float((b <= k).mean()) for k in tg},
        "criticality_change": crit_diff,
    }


def convergence(scn: Scenario, sizes=(100, 200, 500, 1000, 2000, 5000, 10000, 20000), seed: int = 11) -> list[dict]:
    big = run(scn, n=max(sizes), seed=seed).tat
    out = []
    for n in sizes:
        x = big[:n]
        se = x.std(ddof=1) / np.sqrt(n)
        lo, hi = quantile_ci(x, 0.95)
        out.append({"n": n, "mean": float(x.mean()), "mean_ci_halfwidth": float(1.96 * se),
                    "p95": float(np.percentile(x, 95)), "p95_ci_width": float(hi - lo)})
    return out
