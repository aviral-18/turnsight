"""P3 — boarding agent model: calibrate, replicate every strategy, validate vs literature, fit for the DES."""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

import numpy as np
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from turnsight import plotstyle as ps  # noqa: E402
from turnsight.boarding import (STRATEGIES, BoardingParams, Cabin, calibrate_headway,  # noqa: E402
                                fit_lognormal_per_pax, replicate, save_fit)
from turnsight.config import CONFIG, load_assumptions  # noqa: E402
from turnsight.metrics import update_metrics  # noqa: E402

REPS = 600
NAMES = {"random": "RANDOM", "back_to_front": "BACK-TO-FRONT (4 ZONES)", "outside_in": "OUTSIDE-IN (WilMA)",
         "reverse_pyramid": "REVERSE PYRAMID", "steffen": "STEFFEN"}
# Steffen & Hotchkiss (2012) J. Air Transport Management 18(1):64-67, Table 1 'official time', 72 pax, 12 rows x 6
LIT = {"steffen": 3 * 60 + 36, "outside_in": 4 * 60 + 13, "random": 4 * 60 + 44, "back_to_front": 6 * 60 + 54}
LIT_LABEL = {"back_to_front": "Blocks (4-row blocks)"}


def write_headway(h: float) -> None:
    p = CONFIG / "assumptions.yaml"
    s = p.read_text(encoding="utf-8")
    s2 = re.sub(r"(  ab_door_headway_s:\n    value: )[0-9.]+", rf"\g<1>{h}", s)
    p.write_text(s2, encoding="utf-8")
    load_assumptions.cache_clear()


def main() -> None:
    t0 = time.time()
    h = calibrate_headway()
    write_headway(h)
    A = load_assumptions()
    assert abs(A.v("ab_door_headway_s") - h) < 1e-9
    print(f"calibrated door headway {h} s/pax (random, 1 door -> ~12 pax/min, AC §5-2-0)")

    cabin = Cabin.a321neo()
    res, fits = {}, {}
    for doors in (1, 2):
        for k, st in enumerate(STRATEGIES):
            m = replicate(st, doors, REPS, seed=100 + 10 * doors + k, cabin=cabin)
            pax = replicate.last_pax  # type: ignore[attr-defined]
            fits[f"{st}|{doors}"] = fit_lognormal_per_pax(m, pax)
            res[f"{st}|{doors}"] = {"mean": float(m.mean()), "p5": float(np.percentile(m, 5)),
                                    "p25": float(np.percentile(m, 25)), "p50": float(np.median(m)),
                                    "p75": float(np.percentile(m, 75)), "p95": float(np.percentile(m, 95)),
                                    "rate_pax_per_min": float((pax / m).mean()),
                                    "ci95_mean": float(1.96 * m.std(ddof=1) / np.sqrt(len(m)))}
    runtime = time.time() - t0

    # --- literature validation on the experiment's own geometry (12 rows x 6, 72 pax, 32 in pitch)
    lit_params = BoardingParams.from_config(headway_s=1.0, walk_s=A.v("ab_walk_s_per_row") * 32 / 28.5)
    lit = {}
    for k, st in enumerate(LIT):
        m = replicate(st, 1, 1000, seed=900 + k, cabin=Cabin.generic(12), params=lit_params, n_pax=72)
        lit[st] = {"model_mean_s": float(m.mean() * 60), "experiment_s": LIT[st]}
    for st in lit:
        lit[st]["model_ratio_vs_random"] = lit[st]["model_mean_s"] / lit["random"]["model_mean_s"]
        lit[st]["experiment_ratio_vs_random"] = LIT[st] / LIT["random"]
    order_model = sorted(lit, key=lambda s: lit[s]["model_mean_s"])
    order_exp = sorted(lit, key=lambda s: LIT[s])
    rho = stats.spearmanr([lit[s]["model_mean_s"] for s in LIT], [LIT[s] for s in LIT]).statistic
    # ranking in the calibrated A321neo cabin
    rank_a321 = sorted(STRATEGIES, key=lambda s: res[f"{s}|1"]["mean"])

    save_fit(fits, {"reps_per_cell": REPS, "headway_s": h, "note": "lognormal of minutes-per-passenger; fitted on agent-model replications with load factor ~ triangular(0.80,0.90,1.00)"})
    dual_gain = {st: 1 - res[f"{st}|2"]["mean"] / res[f"{st}|1"]["mean"] for st in STRATEGIES}

    update_metrics({"boarding": {
        "calibrated_headway_s": h, "reps_per_strategy": REPS, "runtime_s": round(runtime, 1),
        "results": res, "ranking_a321neo_1door": rank_a321,
        "dual_door_reduction_pct": {k: round(100 * v, 1) for k, v in dual_gain.items()},
        "literature_validation": {"source": "Steffen & Hotchkiss 2012, J. Air Transport Management 18(1):64-67, Table 1",
                                  "per_strategy": lit, "model_rank": order_model, "experiment_rank": order_exp,
                                  "spearman_rho": float(rho), "setup": "12 rows x 6, 72 pax, pitch 32 in, headway 1.0 s (queued at door)"},
        "fit_ks_max": max(f["ks_stat"] for f in fits.values()),
    }})

    # ------------------------------------------------------------------ charts
    ps.setup()
    fig, axes = ps.plt.subplots(1, 2, figsize=(9.2, 3.0), sharey=True)
    for ax, doors in zip(axes, (1, 2)):
        for i, st in enumerate(rank_a321[::-1]):
            r = res[f"{st}|{doors}"]
            col = ps.ACCENT if st == rank_a321[0] else ps.INK2
            ax.plot([r["p5"], r["p95"]], [i, i], color=col, lw=1.0, solid_capstyle="butt")
            ax.plot([r["p25"], r["p75"]], [i, i], color=col, lw=5.0, solid_capstyle="butt")
            ax.plot([r["p50"]], [i], marker="|", ms=11, mew=2, color=ps.SURFACE)
            ax.text(r["p95"] + 0.25, i, f"{r['p50']:.1f}", va="center", fontsize=7.5, color=ps.INK, fontdict=ps.MONO)
        ax.set_yticks(range(len(rank_a321)))
        ax.set_yticklabels([NAMES[s] for s in rank_a321[::-1]], fontsize=7.5)
        ax.set_title("ONE DOOR (1L)" if doors == 1 else "DUAL DOOR (1L + 4L)", fontsize=8.5, color=ps.INK2)
        ax.set_xlabel("boarding time, min (P5–P95 line, IQR bar, median label)")
        ax.grid(axis="y", visible=False)
    best = rank_a321[0]
    fig.suptitle(f"{NAMES[best].title()} boards fastest; a second door cuts random boarding by "
                 f"{100 * dual_gain['random']:.0f}%", x=0.01, ha="left", fontsize=10.5, fontweight="semibold")
    ps.footnote(fig, f"A321neo 220Y, load factor ~ tri(0.80, 0.90, 1.00); {REPS} agent-model replications per cell. "
                     f"Door headway {h} s calibrated to AC §5-2-0 12 pax/min (random, 1 door). Walk/stow/interference: engineering estimates (assumptions register).")
    fig.tight_layout()
    ps.save(fig, "boarding_strategies")

    fig, ax = ps.plt.subplots(figsize=(6.4, 2.6))
    sts = order_exp
    for i, st in enumerate(sts):
        e, m = lit[st]["experiment_ratio_vs_random"], lit[st]["model_ratio_vs_random"]
        ax.plot([e, m], [i, i], color=ps.HAIR, lw=2)
        ax.plot(e, i, "o", ms=7, color=ps.INK2, label="Experiment (Steffen & Hotchkiss 2012)" if i == 0 else None)
        ax.plot(m, i, "o", ms=7, color=ps.ACCENT, label="TurnSight agent model" if i == 0 else None)
    ax.axvline(1.0, color=ps.INK2, lw=0.8)
    ax.set_yticks(range(len(sts)))
    ax.set_yticklabels([LIT_LABEL.get(s, NAMES[s]) for s in sts], fontsize=7.5)
    ax.set_xlabel("boarding time relative to random boarding (1.0 = random)")
    ax.legend(loc="lower right", fontsize=7)
    ax.set_title(f"Model reproduces the experimental ranking (Spearman ρ = {rho:.2f})")
    ps.footnote(fig, "Experiment: 72 pax, 12 rows x 6, single run per method (±~10%). Model: same geometry, 1000 replications per method, headway 1.0 s.")
    fig.tight_layout()
    ps.save(fig, "boarding_literature")

    print(f"done in {runtime:.0f}s")
    for st in rank_a321:
        print(f"  {NAMES[st]:<24} 1 door P50 {res[f'{st}|1']['p50']:5.2f}  2 doors P50 {res[f'{st}|2']['p50']:5.2f} min  "
              f"rate {res[f'{st}|1']['rate_pax_per_min']:.1f} pax/min")
    print("literature:", {s: (round(lit[s]['model_ratio_vs_random'], 2), round(lit[s]['experiment_ratio_vs_random'], 2)) for s in lit},
          "rho", round(rho, 2), "model rank", order_model, "exp rank", order_exp)


if __name__ == "__main__":
    main()
