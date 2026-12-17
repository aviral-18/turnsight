"""Config-driven value scenarios. Every output is a SCENARIO OUTPUT computed from simulator results and the
`business` group of config/assumptions.yaml (all engineering estimates); none of it is an IndiGo figure.

Three translations of simulator minutes into money:

A. Turn time -> aircraft time. If scheduled ground time is set at the P95 TAT (a reliability buffer), a P95 cut of
   d min frees d min per turn. Freed minutes/year = d * turns/day * fleet * days. Only a share can be consolidated into
   extra flying: sectors/year = share * freed / (block + baseline P50 turn). Value = sectors * contribution.
B. Bank dispatch -> delay minutes. Delay minutes avoided per station-year = saved/bank * banks/day * days;
   value = minutes * cost per delay minute.
C. Sizing -> break-even. Delay minutes avoided by one more belt loader per station-year, and the cost per delay minute
   at which the extra loader pays for itself (no cost-per-minute assumption needed for the break-even itself).
"""
from __future__ import annotations

from typing import Any

from .config import load_assumptions

BIZ = ["biz_fleet_size", "biz_turns_per_day", "biz_sector_block_min", "biz_contribution_per_sector_inr",
       "biz_realisable_share", "biz_banks_per_station_day", "biz_cost_per_delay_min_inr", "biz_belt_loader_annual_cost_inr"]
LABEL = "Scenario output from config/assumptions.yaml (business group, engineering estimates); not an IndiGo figure."


def biz_values(overrides: dict[str, float] | None = None) -> dict[str, float]:
    A = load_assumptions()
    v = {k: float(A.v(k)) for k in BIZ + ["biz_operating_days"]}
    v.update(overrides or {})
    return v


def turn_time_value(p95_saved: float, baseline_p50: float, b: dict[str, float]) -> dict[str, float]:
    freed = p95_saved * b["biz_turns_per_day"] * b["biz_fleet_size"] * b["biz_operating_days"]
    sectors = b["biz_realisable_share"] * freed / (b["biz_sector_block_min"] + baseline_p50)
    return {"freed_aircraft_min_per_year": freed, "extra_sectors_per_year": sectors,
            "value_inr_per_year": sectors * b["biz_contribution_per_sector_inr"]}


def bank_value(saved_per_bank: float, b: dict[str, float]) -> dict[str, float]:
    mins = saved_per_bank * b["biz_banks_per_station_day"] * b["biz_operating_days"]
    return {"delay_min_avoided_per_station_year": mins, "value_inr_per_station_year": mins * b["biz_cost_per_delay_min_inr"]}


def loader_breakeven(delay_min_avoided_per_bank: float, b: dict[str, float]) -> dict[str, float | None]:
    mins = delay_min_avoided_per_bank * b["biz_banks_per_station_day"] * b["biz_operating_days"]
    be = b["biz_belt_loader_annual_cost_inr"] / mins if mins > 0 else None
    return {"delay_min_avoided_per_station_year": mins, "breakeven_cost_per_delay_min_inr": be,
            "net_value_inr_per_station_year": mins * b["biz_cost_per_delay_min_inr"] - b["biz_belt_loader_annual_cost_inr"]}


def tornado(fn, keys: list[str], out_key: str) -> list[dict[str, Any]]:
    """One-at-a-time swing of `out_key` over each business input's low/high bound."""
    A = load_assumptions()
    base = fn(biz_values())[out_key]
    rows = []
    for k in keys:
        lo, hi = A[k].bounds()
        a, c = fn(biz_values({k: lo}))[out_key], fn(biz_values({k: hi}))[out_key]
        rows.append({"param": k, "low_value": lo, "high_value": hi, "out_low": a, "out_high": c, "swing": abs(c - a), "base": base})
    return sorted(rows, key=lambda r: -r["swing"])


def value_scenarios(m: dict[str, Any]) -> dict[str, Any]:
    """Compute all value scenarios from metrics.json content."""
    b = biz_values()
    p50 = m["mc"]["baseline"]["p50"]
    comps = m["mc"]["comparisons"]
    A: dict[str, Any] = {}
    for name in list(m["mc"]["top3_single_changes_by_p95"]) + ["all_combined"]:
        c = comps[name]
        lo, hi = c["p95_saved_ci95"]
        A[name] = {"p95_saved_min": c["p95_saved"], "p95_saved_ci95": [lo, hi], **turn_time_value(c["p95_saved"], p50, b),
                   "value_inr_per_year_at_ci": [turn_time_value(lo, p50, b)["value_inr_per_year"], turn_time_value(hi, p50, b)["value_inr_per_year"]]}
    top = m["mc"]["top3_single_changes_by_p95"][0]
    A_tornado = tornado(lambda bb: turn_time_value(comps[top]["p95_saved"], p50, bb),
                        ["biz_fleet_size", "biz_turns_per_day", "biz_sector_block_min", "biz_contribution_per_sector_inr", "biz_realisable_share"],
                        "value_inr_per_year")

    bank = m["optimizer"]["bank"]
    pol = bank["chosen_policy"]
    cmpb = bank["comparison_vs_fcfs"][pol]["total_delay"]
    B = {"policy": pol, "saved_per_bank_min": cmpb["saved"], "saved_ci95": cmpb["saved_ci95"], **bank_value(cmpb["saved"], b),
         "value_inr_per_station_year_at_ci": [bank_value(x, b)["value_inr_per_station_year"] for x in cmpb["saved_ci95"]]}
    B_tornado = tornado(lambda bb: bank_value(cmpb["saved"], bb), ["biz_banks_per_station_day", "biz_cost_per_delay_min_inr"],
                        "value_inr_per_station_year")

    pts = {p["units"]: p for p in m["optimizer"]["sizing"]["belt_loader"]["points"]}
    cur = bank["pools"]["belt_loader"]
    C: dict[str, Any] = {"current_units": cur, "knee_units": m["optimizer"]["sizing"]["belt_loader"]["knee_units"], "steps": []}
    for u in sorted(pts):
        if u + 1 in pts and u >= cur - 1:
            d = pts[u]["fcfs_delay"] - pts[u + 1]["fcfs_delay"]
            C["steps"].append({"from_units": u, "to_units": u + 1, "fcfs_delay_min_avoided_per_bank": d, **loader_breakeven(d, b)})
    return {"label": LABEL, "inputs": b, "turn_time": A, "turn_time_tornado_top_change": {"change": top, "rows": A_tornado},
            "bank_dispatch": B, "bank_dispatch_tornado": B_tornado, "belt_loader_sizing": C}
