"""make sim — deterministic validation replicas + one stochastic baseline turn with full event log."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from turnsight.engine import simulate_turn  # noqa: E402
from turnsight.metrics import update_metrics  # noqa: E402
from turnsight.network import build_network  # noqa: E402
from turnsight.scenario import baseline, validation  # noqa: E402


def mmss(m: float) -> str:
    return f"{int(m):02d}:{int(round((m % 1) * 60)) % 60:02d}"


def main() -> None:
    out = {}
    for name in ("airbus_full_servicing", "airbus_outstation"):
        scn = validation(name)
        rec = simulate_turn(build_network(scn, deterministic=True))
        out[name] = {"tat_min": rec["tat_min"], "airbus_trt_min": scn.airbus_trt_min,
                     "gap_min": round(rec["tat_min"] - scn.airbus_trt_min, 2), "critical_path": rec["critical_path"]}
        print(f"{scn.label}\n  model {rec['tat_min']:.2f} min vs AC {scn.airbus_trt_min} min  CP: {' > '.join(rec['critical_path'])}")
    det = simulate_turn(build_network(baseline(), deterministic=True))
    one = simulate_turn(build_network(baseline(), R=1, seed=2026))
    out["baseline_deterministic"] = {
        "tat_min": det["tat_min"], "critical_path": det["critical_path"],
        # work-phase timeline of the nominal turn (used for the hand-computed critical path in the study guide)
        "timeline": [{"task": e["task"], "start": round(e["start"], 3), "end": round(e["end"], 3), "unit": e["unit"]}
                     for e in det["events"] if e["phase"] == "work"]}
    (ROOT / "reports" / "sim_baseline_run.json").write_text(json.dumps(one, indent=1), encoding="utf-8")
    print(f"LCC baseline deterministic TAT {det['tat_min']:.2f} min  CP: {' > '.join(det['critical_path'])}")
    print(f"LCC baseline stochastic run (seed 2026): TAT {mmss(one['tat_min'])}  ({len(one['events'])} events)")
    for e in [e for e in one["events"] if e["phase"] in ("work", "milestone")]:
        print(f"  {mmss(e['start'])}-{mmss(e['end'])}  {e['task']:<14} {e['unit'] or ''}")
    update_metrics({"validation": out})


if __name__ == "__main__":
    main()
