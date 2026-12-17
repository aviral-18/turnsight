<!-- GENERATED from docs/templates/leadership_memo.md.tmpl by scripts/render_docs.py; numbers from reports/metrics.json. -->
# Memo: shorter, more reliable A321neo turns (simulation study)

**To:** Head of Airport Operations; Head of Digital & Data Science
**Re:** Where the turn loses time, what to change first, and how much ground equipment a bank needs
**Basis:** TurnSight simulator, calibrated to the Airbus A321 AC servicing charts (replicas within 0.5 min). All results are model outputs on stated assumptions, **not measured IndiGo data.**

## Bottom line

1. A 43.8-minute planned turn has a P95 of **55.6 min**; only 28% of turns finish inside 45 minutes. Boarding sits on the critical path in 61% of runs.
2. **Re-sequencing tasks does not help** (CP-SAT proves the standard sequence optimal). Time comes from doors, equipment and process.
3. For a 12-turn bank, **a 7th belt loader with ordinary first-come-first-served dispatch** cuts bank delay by 28.4 min per bank, 2.7× what optimised dispatch achieves with the current 6 (10.4 min).

## Top three P95 reductions (paired runs, 10,000 turns each)

| Change | P95 saved | 95% CI | On time ≤ 45 min | Cost class |
|---|---|---|---|---|
| DUAL-DOOR (remote stand, stairs 1L + 4L) | 2.1 min | 1.8–2.3 | 28% → 55% | stand policy |
| +1 BELT LOADER (1 -> 2) | 1.5 min | 1.3–1.8 | 28% → 45% | equipment |
| +1 CATERING TRUCK (1 -> 2) | 0.8 min | 0.7–1.0 | 28% → 40% | equipment |

The cheapest statistically reliable gain is outside-in boarding, a procedure change (0.8 min, CI 0.7–1.0). All four changes together save 11.3 min, against 3.7 min if their separate gains were added. The combination is worth more than its parts because once one bottleneck is gone, the next change acts on the new critical path.

## Ground equipment for a bank

- **Belt loaders: add one (to 7).** Mean bank delay 145.6 → 117.2 min. The extra loader pays for itself if a delay minute costs more than ₹40; the breakeven does not depend on the cost-per-minute assumption.
- **Cleaning crews: one of the 3 is spare** (knee 2; removing it adds 2.1 min per bank). Catering trucks (3) are at their knee. Fuel bowsers (2) are below their knee (3): one more saves 16.0 min per bank.
- **Optimised dispatch** saves 10.4 min per bank (CI 8.0–12.8) and cuts flights 15+ min late from 5.0 to 3.4 per bank, but it moves delay onto some flights (TS105 +31.7 min). Use it where equipment is tight, with a cap on per-flight delay, not as a substitute for the loader.

## Value (scenario estimate, not an IndiGo figure)

Scenario output from config/assumptions.yaml (business group, engineering estimates); not an IndiGo figure.
- Dual-door boarding, if scheduled ground time is set at P95 and 25% of freed minutes become extra flying on 100 aircraft: **₹11.5 cr/year** (₹4.6 cr to ₹22.9 cr across the realisable-share range).
- 7th loader at one hub station (6 banks/day): 62,237 delay minutes avoided per year.

## Limitations

The AC gives planning times, not distributions. 44 of 86 inputs are engineering estimates, and they dominate the risk: load factor, bags per passenger and the PRM rate move P95 most. The boarding model overstates the spread between strategies. The bank uses a synthetic schedule. The sizing figures are means of 150 paired replications, without CIs.

## Validation plan (8 weeks, one station)

1. **Data:** pull several hundred turns of milestone timestamps (on/off blocks, door times, GSE telematics, boarding scans).
2. **Calibrate** the ten highest-ranked estimates; re-run. Pass mark: predicted P50 and P95 within 2 min of actual, by turn type.
3. **Shadow trial:** run optimised dispatch alongside live operations for one bank a day for four weeks; compare delay minutes.
4. **Pilot:** dual-door boarding on remote stands, and a 7th loader at the station. Measure P95 before and after.

**Decision requested:** approve the data pull and the 4-week shadow trial.
