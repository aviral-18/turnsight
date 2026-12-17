"""Compute the labelled value scenarios from metrics.json + config and store them in metrics['value'].

    python scripts/run_value.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from turnsight.metrics import load_metrics, update_metrics  # noqa: E402
from turnsight.value import value_scenarios  # noqa: E402


def main() -> None:
    v = value_scenarios(load_metrics())
    update_metrics({"value": v})
    cr = 1e7
    print(v["label"])
    for k, a in v["turn_time"].items():
        print(f"A {k:22s} P95 -{a['p95_saved_min']:.2f} min -> {a['extra_sectors_per_year']:.0f} sectors/yr, "
              f"INR {a['value_inr_per_year'] / cr:.1f} cr/yr (CI {a['value_inr_per_year_at_ci'][0] / cr:.1f}-{a['value_inr_per_year_at_ci'][1] / cr:.1f})")
    b = v["bank_dispatch"]
    print(f"B bank ({b['policy']}): {b['delay_min_avoided_per_station_year']:.0f} delay-min/station-yr, INR {b['value_inr_per_station_year'] / cr:.2f} cr")
    for s in v["belt_loader_sizing"]["steps"]:
        be = s["breakeven_cost_per_delay_min_inr"]
        print(f"C loader {s['from_units']}->{s['to_units']}: {s['delay_min_avoided_per_station_year']:.0f} min/yr, break-even "
              f"{'n/a' if be is None else f'INR {be:.0f}/min'}")
    print(json.dumps(v["turn_time_tornado_top_change"]["rows"][:2], indent=1))


if __name__ == "__main__":
    main()
