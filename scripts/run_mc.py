"""P4 — Monte Carlo analytics. Writes reports/metrics.json['mc'] and charts in reports/figures/."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from turnsight import montecarlo as MC  # noqa: E402
from turnsight import plotstyle as ps  # noqa: E402
from turnsight import sensitivity as SA  # noqa: E402
from turnsight.boarding import BoardingParams, replicate  # noqa: E402
from turnsight.config import load_assumptions  # noqa: E402
from turnsight.engine import TurnDES, TurnSpec, unit_counts_for  # noqa: E402
from turnsight.metrics import update_metrics  # noqa: E402
from turnsight.network import build_network, forward  # noqa: E402
from turnsight.scenario import baseline, improvement, improvement_names, validation  # noqa: E402

TASK_LABEL = {"CHOCKS_GPU": "CHOCKS / GPU", "PAX_DOOR_1L": "DOOR 1L OPEN", "PAX_DOOR_4L": "DOOR 4L OPEN",
              "DEBOARD_1L": "DEBOARDING 1L", "DEBOARD_4L": "DEBOARDING 4L", "BAGS_READY": "OUTBOUND BAGS READY",
              "CLEAN": "CABIN CLEANING", "CAT_1R": "CATERING 1R", "CAT_4R": "CATERING 4R", "FUEL": "REFUELLING",
              "WATER": "POTABLE WATER", "LAV": "TOILET SERVICE", "UNLOAD_FWD": "UNLOAD FWD", "UNLOAD_AFT": "UNLOAD AFT",
              "LOAD_FWD": "LOAD FWD", "LOAD_AFT": "LOAD AFT", "BOARD": "BOARDING", "LPS_HEADCOUNT": "LPS + HEADCOUNT",
              "LOADSHEET": "LOAD SHEET", "DOORS_CLOSED": "DOORS CLOSED"}
SRC = "Source: TurnSight Monte Carlo, assumptions register (config/assumptions.yaml)."


def main() -> None:
    t_all = time.time()
    st = MC.settings()
    A = load_assumptions()
    base = baseline()
    mc_b = MC.run(base)
    s_b = MC.summary(mc_b)
    hist_b = MC.histogram(mc_b.tat)
    print(f"baseline: mean {s_b['mean']:.2f}  P50 {s_b['p50']:.2f}  P80 {s_b['p80']:.2f}  P95 {s_b['p95']:.2f}  "
          f"({s_b['runs_per_s']} runs/s)")

    # DES throughput for reference
    net = build_network(base, R=500, seed=1)
    t0 = time.perf_counter()
    for r in range(500):
        TurnDES([TurnSpec(net, r)], unit_counts_for(base)).run()
    des_rps = 500 / (time.perf_counter() - t0)
    t0 = time.perf_counter()
    forward(build_network(base, R=100_000, seed=1))
    vec_rps = 100_000 / (time.perf_counter() - t0)

    # validation / sanity
    val = {}
    for name in ("airbus_full_servicing", "airbus_outstation"):
        sc = validation(name)
        det = float(forward(build_network(sc, deterministic=True)).tat[0])
        mcv = MC.run(sc, n=10000, seed=3).tat
        val[name] = {"airbus_trt": sc.airbus_trt_min, "deterministic": det, "mc_median": float(np.median(mcv)),
                     "mc_p95": float(np.percentile(mcv, 95)), "gap_deterministic": det - sc.airbus_trt_min,
                     "gap_median": float(np.median(mcv)) - sc.airbus_trt_min}
    det_b = float(forward(build_network(base, deterministic=True)).tat[0])
    val["lcc_baseline"] = {"deterministic": det_b, "mc_median": s_b["p50"], "mc_mean": s_b["mean"],
                           "median_minus_deterministic": s_b["p50"] - det_b}

    # scenario comparison (common random numbers)
    comps, sums = {}, {"baseline": s_b}
    mcs = {}
    for name in improvement_names():
        sc = improvement(name)
        m = MC.run(sc)
        mcs[name] = m
        sums[name] = MC.summary(m)
        comps[name] = MC.compare(mc_b, m)
        c = comps[name]
        print(f"  {sc.label[:48]:48s} mean -{c['mean_saved']:.2f}  P95 -{c['p95_saved']:.2f} "
              f"[{c['p95_saved_ci95'][0]:.2f},{c['p95_saved_ci95'][1]:.2f}]")
    single = [n for n in improvement_names() if n not in ("dual_door_fuel_pax", "all_combined")]
    top3 = sorted(single, key=lambda n: -comps[n]["p95_saved"])[:3]

    # convergence
    conv = MC.convergence(base)

    # sensitivity
    torn = SA.tornado(base)
    rank = SA.rank_correlation(base)
    sob = SA.sobol(base)
    print("tornado top:", [(t["param"], round(t["swing_mean"], 2)) for t in torn[:6]])
    print("sobol top:", [(r["param"], round(r["ST"], 3)) for r in sob["indices"][:6]], "sumS1", round(sob["sum_S1"], 3))

    # boarding-model parameter sensitivity (agent model, baseline strategy)
    bsens = []
    npx = int(round(220 * A.v("load_factor")))
    b0 = replicate(base.boarding_strategy, 1, 200, seed=5, n_pax=npx).mean()
    for pname, field in (("ab_walk_s_per_row", "walk_s"), ("ab_stow_s_per_bag", "stow_s"), ("ab_seat_interference_s", "interf_s")):
        lo, hi = A[pname].bounds()
        vals = {}
        for tag, v in (("low", lo), ("high", hi)):
            vals[tag] = replicate(base.boarding_strategy, 1, 200, seed=5, n_pax=npx,
                                  params=BoardingParams.from_config(**{field: v})).mean()
        bsens.append({"param": pname, "low_value": lo, "high_value": hi, "board_low": vals["low"],
                      "board_high": vals["high"], "board_base": float(b0), "swing_board_min": abs(vals["high"] - vals["low"])})

    update_metrics({"mc": {
        "settings": st, "baseline": s_b, "baseline_hist": hist_b, "scenarios": sums, "comparisons": comps,
        "top3_single_changes_by_p95": top3, "convergence": conv, "validation": val,
        "throughput": {"vectorised_runs_per_s": round(vec_rps), "des_runs_per_s": round(des_rps)},
        "tornado": torn, "rank_correlation": rank, "sobol": sob, "boarding_param_sensitivity": bsens,
        "runtime_s": round(time.time() - t_all, 1),
    }})
    (ROOT / "reports" / "mc_hist.json").write_text(json.dumps(
        {k: MC.histogram(v.tat) for k, v in {"baseline": mc_b, **mcs}.items()}), encoding="utf-8")

    charts(s_b, mc_b, mcs, comps, conv, torn, sob, top3)
    print(f"P4 done in {time.time() - t_all:.0f}s; vectorised {vec_rps:,.0f} runs/s, DES {des_rps:,.0f} runs/s")


def charts(s_b, mc_b, mcs, comps, conv, torn, sob, top3) -> None:
    ps.setup()
    t = mc_b.tat
    tg = MC.settings()["targets_min"]

    # 1 distribution + CDF
    fig, (a1, a2) = ps.plt.subplots(1, 2, figsize=(9.4, 3.1))
    a1.hist(t, bins=70, color=ps.ACCENT, alpha=0.85, edgecolor=ps.SURFACE, linewidth=0.4)
    for q, lab in ((s_b["p50"], "P50"), (s_b["p95"], "P95")):
        a1.axvline(q, color=ps.INK, lw=0.9)
        a1.text(q + 0.3, a1.get_ylim()[1] * 0.92, f"{lab} {q:.1f}", fontsize=7.5, fontdict=ps.MONO)
    a1.set_xlabel("TAT, min (on-blocks → off-blocks)")
    a1.set_ylabel("runs")
    a1.set_title("Distribution", fontsize=8.5, color=ps.INK2)
    xs = np.sort(t)
    a2.plot(xs, np.arange(1, len(xs) + 1) / len(xs), color=ps.ACCENT, lw=2)
    zero = []
    for k in tg:
        p = (t <= k).mean()
        a2.axvline(k, color=ps.HAIR, lw=0.9)
        a2.plot([k], [p], "o", ms=5, color=ps.INK)
        if p < 0.02:
            zero.append(f"≤{k}")
            continue
        a2.text(k + 0.4, p - 0.07, f"≤{k}: {100 * p:.0f}%", fontsize=7.5, fontdict=ps.MONO)
    if zero:
        a2.text(tg[0], 0.12, f"{', '.join(zero)} min: <2%", fontsize=7.5, fontdict=ps.MONO, color=ps.INK2)
    a2.set_xlabel("TAT, min")
    a2.set_ylabel("P(TAT ≤ x)")
    a2.set_title("Cumulative — P(on-time) at targets", fontsize=8.5, color=ps.INK2)
    fig.suptitle(f"Baseline turn: median {s_b['p50']:.1f} min, P95 {s_b['p95']:.1f} min — "
                 f"{100 * s_b['p_on_time']['45']:.0f}% of turns finish within 45 min", x=0.01, ha="left",
                 fontsize=10.5, fontweight="semibold")
    ps.footnote(fig, f"LCC baseline (A321neo 220Y, contact stand, 1 door, zone boarding, 1 belt loader, disruptions on); "
                     f"{len(t):,} runs, seed {MC.settings()['seed']}. {SRC}")
    fig.tight_layout()
    ps.save(fig, "tat_distribution")

    # 2 criticality
    crit = {k: v for k, v in s_b["criticality"].items() if v >= 0.01 and k in TASK_LABEL}
    ks = sorted(crit, key=lambda k: crit[k])
    fig, ax = ps.plt.subplots(figsize=(6.4, 3.6))
    ax.barh(range(len(ks)), [100 * crit[k] for k in ks], color=[ps.CRITICAL if crit[k] >= 0.5 else ps.CONTEXT for k in ks],
            height=0.62)
    for i, k in enumerate(ks):
        ax.text(100 * crit[k] + 1, i, f"{100 * crit[k]:.0f}%", va="center", fontsize=7.5, fontdict=ps.MONO)
    ax.set_yticks(range(len(ks)))
    ax.set_yticklabels([TASK_LABEL[k] for k in ks], fontsize=7.5)
    ax.set_xlim(0, 110)
    ax.set_xlabel("criticality index: % of runs where the task is on the critical path")
    ax.grid(axis="y", visible=False)
    top = [k for k in sorted(crit, key=lambda k: -crit[k]) if k not in ("DOORS_CLOSED",)][:2]
    ax.set_title(f"{TASK_LABEL[top[0]].title()} and {TASK_LABEL[top[1]].title().lower()} drive the turn most often")
    ps.footnote(fig, f"Baseline, {len(t):,} runs. Highlighted: critical in ≥50% of runs. {SRC}")
    fig.tight_layout()
    ps.save(fig, "criticality")

    # 3 tornado
    tt = torn[:12][::-1]
    base_m = tt[0]["base_mean"]
    fig, ax = ps.plt.subplots(figsize=(7.4, 3.9))
    for i, r in enumerate(tt):
        lo, hi = r["mean_low"] - base_m, r["mean_high"] - base_m
        ax.barh(i, lo, color=ps.CONTEXT, height=0.62)
        ax.barh(i, hi, color=ps.ACCENT, height=0.62)
        ax.text(max(lo, hi, 0) + 0.05, i, f"{r['swing_mean']:.2f}", va="center", fontsize=7.5, fontdict=ps.MONO)
    ax.axvline(0, color=ps.INK, lw=0.8)
    ax.set_yticks(range(len(tt)))
    ax.set_yticklabels([f"{r['param']}  [{'E' if r['confidence'] == 'engineering_estimate' else r['confidence'][0].upper()}]"
                        for r in tt], fontsize=7, fontdict=ps.MONO)
    ax.set_xlabel(f"change in mean TAT vs baseline {base_m:.1f} min (grey = parameter at low bound, blue = high bound)")
    ax.grid(axis="y", visible=False)
    ax.set_title(f"{tt[-1]['param']} moves mean TAT most ({tt[-1]['swing_mean']:.1f} min swing, low→high)")
    ps.footnote(fig, "One-at-a-time: each parameter pinned at P5/P95 (triangular: min/max; disruption p: 0 / 2p), others stochastic, "
                     "4,000 runs each with common random numbers. [E] engineering estimate, [S] sourced value + estimated spread, [D] derived.")
    fig.tight_layout()
    ps.save(fig, "tornado")

    # 4 sobol
    rows = [r for r in sob["indices"] if r["ST"] >= 0.005][:12][::-1]
    fig, ax = ps.plt.subplots(figsize=(6.8, 3.6))
    y = np.arange(len(rows))
    ax.barh(y, [r["ST"] for r in rows], color=ps.CONTEXT, height=0.62, label="total effect ST")
    ax.barh(y, [max(r["S1"], 0) for r in rows], color=ps.ACCENT, height=0.32, label="first order S1")
    for i, r in enumerate(rows):
        ax.text(r["ST"] + 0.005, i, f"{r['ST']:.2f}", va="center", fontsize=7.5, fontdict=ps.MONO)
    ax.set_yticks(y)
    ax.set_yticklabels([r["param"] for r in rows], fontsize=7, fontdict=ps.MONO)
    ax.set_xlabel("share of TAT variance")
    ax.legend(loc="lower right")
    ax.grid(axis="y", visible=False)
    ax.set_title(f"{rows[-1]['param']} explains the largest share of TAT variance (ST {rows[-1]['ST']:.2f})")
    ps.footnote(fig, f"Sobol indices (SALib, Saltelli scheme, N={sob['n_base']}, {sob['evaluations']:,} evaluations); inputs sampled through "
                     "their own distributions. ST−S1 = interaction share (max() logic of the critical path).")
    fig.tight_layout()
    ps.save(fig, "sobol")

    # 5 convergence
    fig, (a1, a2) = ps.plt.subplots(1, 2, figsize=(9.0, 2.8))
    n = [c["n"] for c in conv]
    a1.plot(n, [c["mean_ci_halfwidth"] for c in conv], "o-", color=ps.ACCENT, lw=1.6, ms=4)
    a2.plot(n, [c["p95_ci_width"] for c in conv], "o-", color=ps.ACCENT, lw=1.6, ms=4)
    for a, lab in ((a1, "±95% CI half-width of mean TAT, min"), (a2, "95% CI width of P95 TAT, min")):
        a.set_xscale("log")
        a.set_xlabel("Monte Carlo runs")
        a.set_ylabel(lab)
    c10 = next(c for c in conv if c["n"] == 10000)
    fig.suptitle(f"At 10,000 runs the mean is known to ±{c10['mean_ci_halfwidth']:.2f} min and P95 to a {c10['p95_ci_width']:.2f} min band",
                 x=0.01, ha="left", fontsize=10.5, fontweight="semibold")
    ps.footnote(fig, "Nested prefixes of one 20,000-run baseline sample; mean CI: normal; P95 CI: binomial order statistics.")
    fig.tight_layout()
    ps.save(fig, "convergence")

    # 6 minutes saved
    names = sorted(comps, key=lambda k: comps[k]["p95_saved"])
    fig, ax = ps.plt.subplots(figsize=(7.6, 3.6))
    for i, k in enumerate(names):
        c = comps[k]
        ax.errorbar(c["p95_saved"], i + 0.13, xerr=[[c["p95_saved"] - c["p95_saved_ci95"][0]], [c["p95_saved_ci95"][1] - c["p95_saved"]]],
                    fmt="o", color=ps.ACCENT, ms=5, capsize=0, lw=1.4, label="P95 TAT saved" if i == 0 else None)
        ax.errorbar(c["mean_saved"], i - 0.13, xerr=[[c["mean_saved"] - c["mean_saved_ci95"][0]], [c["mean_saved_ci95"][1] - c["mean_saved"]]],
                    fmt="s", color=ps.INK2, ms=4, capsize=0, lw=1.2, label="mean TAT saved" if i == 0 else None)
        ax.text(max(c["p95_saved_ci95"][1], c["mean_saved_ci95"][1]) + 0.2, i, f"{c['p95_saved']:.1f}", va="center",
                fontsize=7.5, fontdict=ps.MONO)
    ax.axvline(0, color=ps.INK, lw=0.8)
    ax.set_yticks(range(len(names)))
    ax.set_yticklabels([comps[k]["scenario"] for k in names], fontsize=7)
    ax.set_xlabel("minutes saved vs baseline (95% CI; paired, common random numbers)")
    ax.legend(loc="lower right")
    ax.grid(axis="y", visible=False)
    best = names[-1]
    ax.set_title(f"Biggest single lever: {comps[top3[0]]['scenario'].split('(')[0].strip().title()} "
                 f"(−{comps[top3[0]]['p95_saved']:.1f} min P95)")
    ps.footnote(fig, f"{MC.settings()['mc_runs']:,} runs per scenario; P95 CI by paired bootstrap ({MC.settings()['bootstrap']} resamples). {SRC}")
    fig.tight_layout()
    ps.save(fig, "minutes_saved")

    # 7 CDF overlay baseline vs best combination
    fig, ax = ps.plt.subplots(figsize=(6.4, 2.9))
    xs = np.sort(t)
    ax.plot(xs, np.arange(1, len(xs) + 1) / len(xs), color=ps.CONTEXT, lw=2, label="baseline")
    xb = np.sort(mcs[best].tat)
    ax.plot(xb, np.arange(1, len(xb) + 1) / len(xb), color=ps.ACCENT, lw=2, label=comps[best]["scenario"][:40])
    ax.set_xlabel("TAT, min")
    ax.set_ylabel("P(TAT ≤ x)")
    ax.legend(loc="lower right", fontsize=7)
    ax.set_title(f"Combined changes shift the whole distribution left by {comps[best]['p50_saved']:.1f} min at the median")
    ps.footnote(fig, SRC)
    fig.tight_layout()
    ps.save(fig, "cdf_compare")


if __name__ == "__main__":
    main()
