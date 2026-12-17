"""P5 — optimiser: single-turn RCPSP, station bank (FCFS vs CP plan vs CP-priority), resource sizing curve."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from turnsight import plotstyle as ps  # noqa: E402
from turnsight.metrics import update_metrics  # noqa: E402
from turnsight.optimize import bank as B  # noqa: E402
from turnsight.optimize.rcpsp import solve_turn  # noqa: E402
from turnsight.scenario import baseline  # noqa: E402

RES_LABEL = {"belt_loader": "BELT LOADERS", "catering_truck": "CATERING TRUCKS", "fuel_bowser": "FUEL BOWSERS",
             "cleaning_crew": "CLEANING CREWS"}


def strip(d: dict) -> dict:
    return {k: v for k, v in d.items() if k not in ("example_log", "example_units")}


def stats(x: dict) -> dict:
    return {"total_delay_mean": float(x["total_delay"].mean()), "total_delay_p90": float(np.percentile(x["total_delay"], 90)),
            "delayed_mean": float(x["delayed"].mean()), "delayed15_mean": float(x["delayed15"].mean()),
            "per_turn_delay_mean": x["per_turn_delay_mean"], "per_turn_p_late": x["per_turn_p_late"],
            "utilisation": x["utilisation"]}


SIZING_REPS = 150


def main() -> None:
    t_all = time.time()
    # ---------------------------------------------------------------- 1. single-turn RCPSP
    rc = {}
    for name, scn in (("baseline_1_loader_1_truck", baseline()),
                      ("2_loaders_1_truck", baseline().with_overrides(belt_loaders=2, label="2 LOADERS")),
                      ("1_loader_2_trucks", baseline().with_overrides(catering_trucks=2, label="2 CATERING TRUCKS"))):
        r = solve_turn(scn)
        rc[name] = {k: v for k, v in r.items() if k not in ("opt_starts",)}
        print(f"RCPSP {name}: SOP {r['sop_tat']:.1f}  optimal {r['optimal_tat']:.1f} ({r['status']}, {r['solve_s']:.2f}s)  "
              f"DES check {r['des_check_sop']:.2f}/{r['des_check_opt']:.2f}")

    # ---------------------------------------------------------------- 2. station bank
    st = B.bank_settings()
    sch = B.make_schedule()
    pools = st["pools"]
    cp = B.optimise(sch, pools)
    sel = B.select_policy(sch, pools, cp)
    chosen = sel["policy"]
    det = sel["deterministic"]
    sto = {"fcfs": B.simulate(sch, pools, "fcfs"),
           "plan": B.simulate(sch, pools, "plan", cp.plan),
           "priority": B.simulate(sch, pools, "priority", priority=sel["priority"])}
    cmp_ = {p: {"total_delay": B.paired(sto["fcfs"]["total_delay"], sto[p]["total_delay"]),
                "delayed": B.paired(sto["fcfs"]["delayed"].astype(float), sto[p]["delayed"].astype(float)),
                "delayed15": B.paired(sto["fcfs"]["delayed15"].astype(float), sto[p]["delayed15"].astype(float))}
            for p in ("plan", "priority")}
    print(f"bank CP {cp.status} obj {cp.objective:.1f} bound {cp.best_bound:.1f} in {cp.solve_s:.2f}s; "
          f"det total delay FCFS {det['fcfs']['total_delay'][0]:.1f} plan {det['plan']['total_delay'][0]:.1f} "
          f"priority {det['priority']['total_delay'][0]:.1f} -> chosen policy: {chosen}")
    for p in ("plan", "priority"):
        c = cmp_[p]["total_delay"]
        print(f"  stochastic {p}: saves {c['saved']:.1f} min/bank [{c['saved_ci95'][0]:.1f},{c['saved_ci95'][1]:.1f}] ({c['pct']:.1f}%)")

    # ---------------------------------------------------------------- 3. resource sizing curves (common random numbers across unit counts)
    sizing = {}
    solve_times = [cp.solve_s]
    for res, (lo, hi) in st["sizing_range"].items():
        pts = []
        for n in range(lo, hi + 1):
            pl = {**pools, res: n}
            c2 = B.optimise(sch, pl, det_time=st["sizing_det_time"])
            solve_times.append(c2.solve_s)
            s2 = B.select_policy(sch, pl, c2)
            f = B.simulate(sch, pl, "fcfs", reps=SIZING_REPS)
            q = f if s2["policy"] == "fcfs" else B.run_policy(sch, pl, s2, reps=SIZING_REPS)
            pts.append({"units": n, "fcfs_delay": float(f["total_delay"].mean()), "opt_delay": float(q["total_delay"].mean()),
                        "fcfs_delayed15": float(f["delayed15"].mean()), "opt_delayed15": float(q["delayed15"].mean()),
                        "opt_policy": s2["policy"], "cp_status": c2.status, "cp_solve_s": c2.solve_s})
        for a, b in zip(pts, pts[1:]):
            b["marginal_saving_fcfs"] = a["fcfs_delay"] - b["fcfs_delay"]
            b["marginal_saving_opt"] = a["opt_delay"] - b["opt_delay"]
        # knee: first unit count after which adding one more saves < 10% of the delay still left at that count
        knee = pts[-1]["units"]
        for a, b in zip(pts, pts[1:]):
            if a["fcfs_delay"] > 0 and (a["fcfs_delay"] - b["fcfs_delay"]) < 0.10 * a["fcfs_delay"]:
                knee = a["units"]
                break
        sizing[res] = {"points": pts, "knee_units": knee}
        print(f"  sizing {res}: " + "  ".join(f"{p['units']}:{p['fcfs_delay']:.0f}/{p['opt_delay']:.0f}" for p in pts) + f"  knee={knee}")

    update_metrics({"optimizer": {
        "rcpsp": rc,
        "bank": {"schedule": sch, "pools": pools, "cp_status": cp.status, "cp_objective": cp.objective,
                 "cp_best_bound": cp.best_bound, "cp_solve_s": cp.solve_s, "cp_det_time": st["cp_det_time"], "sizing_det_time": st["sizing_det_time"], "replications": st["replications"], "sizing_reps": SIZING_REPS,
                 "chosen_policy": chosen, "selection_rule": "lowest nominal (deterministic) DES total delay among CP plan, CP-priority, FCFS",
                 "deterministic": {p: {"total_delay": float(v["total_delay"][0]), "delayed": int(v["delayed"][0])} for p, v in det.items()},
                 "stochastic": {p: stats(v) for p, v in sto.items()}, "comparison_vs_fcfs": cmp_,
                 "cp_plan": cp.plan},
        "sizing": sizing,
        "solve_time_s": {"max": float(max(solve_times)), "mean": float(np.mean(solve_times)), "n_solves": len(solve_times)},
        "runtime_s": round(time.time() - t_all, 1),
    }})
    # bank logs for the UI (deterministic, one per policy)
    (ROOT / "reports" / "bank.json").write_text(json.dumps({
        "schedule": sch, "pools": pools,
        "logs": {p: v["example_log"] for p, v in det.items()},
        "units": {p: v["example_units"] for p, v in det.items()},
        "per_turn": {p: {"delay_mean": sto[p]["per_turn_delay_mean"], "p_late": sto[p]["per_turn_p_late"]} for p in sto},
        "sizing": sizing}, default=float), encoding="utf-8")
    charts(sch, det, sto, cmp_, sizing, pools, chosen)
    print(f"P5 done in {time.time() - t_all:.0f}s; max CP solve {max(solve_times):.2f}s")


def charts(sch, det, sto, cmp_, sizing, pools, chosen) -> None:
    ps.setup()
    # per-turn delay, FCFS vs CP-priority (stochastic means)
    fig, ax = ps.plt.subplots(figsize=(7.6, 3.0))
    order = sorted(range(len(sch)), key=lambda k: sch[k]["sta"])
    x = np.arange(len(order))
    f = [sto["fcfs"]["per_turn_delay_mean"][k] for k in order]
    q = [sto[chosen]["per_turn_delay_mean"][k] for k in order]
    ax.bar(x - 0.2, f, width=0.38, color=ps.CONTEXT, label="FCFS dispatch")
    ax.bar(x + 0.2, q, width=0.38, color=ps.ACCENT, label={"plan": "CP-SAT plan dispatch", "priority": "CP-SAT priority dispatch",
                                                           "fcfs": "FCFS (optimiser did not beat it)"}[chosen])
    ax.set_xticks(x)
    ax.set_xticklabels([f"{sch[k]['flight']}\nSTA {int(sch[k]['sta']):02d}" for k in order], fontsize=6.5, fontdict=ps.MONO)
    ax.set_ylabel("mean departure delay, min")
    ax.legend(loc="upper left", fontsize=7)
    ax.grid(axis="x", visible=False)
    c = cmp_[chosen]["total_delay"] if chosen != "fcfs" else {"saved": 0.0, "pct": 0.0}
    gain = [a - b for a, b in zip(f, q)]
    kmax, kmin = int(np.argmax(gain)), int(np.argmin(gain))
    title = f"Optimised dispatch cuts total bank delay by {c['saved']:.1f} min ({c['pct']:.0f}%)"
    if gain[kmin] < -0.5:
        title += (f" but redistributes it: {sch[order[kmax]]['flight']} −{gain[kmax]:.1f} min, "
                  f"{sch[order[kmin]]['flight']} +{-gain[kmin]:.1f} min")
    ax.set_title(title, fontsize=9.5)
    ps.footnote(fig, f"SAMPLE schedule (synthetic, {len(sch)} turns in 60 min, STD = STA + 50 min); shared pools {pools}. "
                     f"{B.bank_settings()['replications']} stochastic replications per policy, common random numbers.")
    fig.tight_layout()
    ps.save(fig, "bank_delay_by_turn")

    # sizing small multiples
    fig, axes = ps.plt.subplots(1, 4, figsize=(10.4, 2.7), sharey=True)
    for ax, (res, d) in zip(axes, sizing.items()):
        u = [p["units"] for p in d["points"]]
        ax.plot(u, [p["fcfs_delay"] for p in d["points"]], "o-", color=ps.CONTEXT, lw=1.6, ms=4, label="FCFS")
        ax.plot(u, [p["opt_delay"] for p in d["points"]], "o-", color=ps.ACCENT, lw=1.6, ms=4, label="optimised")
        ax.axvline(d["knee_units"], color=ps.INK2, lw=0.8)
        ax.text(d["knee_units"] + 0.08, ax.get_ylim()[1] * 0.9 if ax.get_ylim()[1] > 0 else 1, "knee", fontsize=7, color=ps.INK2)
        ax.axvline(pools[res], color=ps.HAIR, lw=3, zorder=0)
        ax.set_title(RES_LABEL[res], fontsize=8.5, color=ps.INK2)
        ax.set_xlabel("units at station")
        ax.set_xticks(u)
    axes[0].set_ylabel("total delay per bank, min")
    axes[0].legend(fontsize=7)
    bl = sizing["belt_loader"]
    kp = next(p for p in bl["points"] if p["units"] == bl["knee_units"])
    nxt = next((p for p in bl["points"] if p["units"] == bl["knee_units"] + 1), None)
    fig.suptitle(f"Belt loaders: the knee is at {bl['knee_units']} units"
                 + (f" — one more saves only {nxt['marginal_saving_fcfs']:.0f} min per bank" if nxt else ""),
                 x=0.01, ha="left", fontsize=10.5, fontweight="semibold")
    ps.footnote(fig, "Each point: 150 stochastic bank replications; optimised = CP-SAT plan or priority dispatch, picked by a nominal DES check. Other pools at base (wide grey line). "
                     "Knee: first count after which one more unit removes <10% of the remaining delay.")
    fig.tight_layout()
    ps.save(fig, "resource_sizing")


def charts_from_metrics() -> None:
    """Re-draw the P5 figures from metrics.json without re-solving."""
    from turnsight.metrics import load_metrics
    o = load_metrics()["optimizer"]
    b = o["bank"]
    sto = {p: v for p, v in b["stochastic"].items()}
    charts(b["schedule"], b["deterministic"], sto, b["comparison_vs_fcfs"], o["sizing"], b["pools"], b["chosen_policy"])


if __name__ == "__main__":
    if "--charts-only" in sys.argv:
        charts_from_metrics()
    else:
        main()
