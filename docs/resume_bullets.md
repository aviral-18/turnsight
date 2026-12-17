<!-- GENERATED from docs/templates/resume_bullets.md.tmpl by scripts/render_docs.py; every number is from reports/metrics.json. -->
# Resume bullets — TurnSight

**TurnSight: aircraft turnaround simulator and optimiser** (personal project; Python, OR-Tools, FastAPI, React/D3, LangGraph)

- Built a discrete-event and vectorised Monte Carlo simulator of the A321neo ground turnaround from Airbus planning data. It reproduces the manufacturer's servicing charts to within 0.47 min (52.47 vs 52 min) and runs 373,417 turns per second.
- Quantified turn-time risk with paired Monte Carlo and Sobol sensitivity analysis: baseline P95 55.6 min; dual-door boarding cuts it by 2.1 min (95% CI 1.8–2.3), and four combined changes by 11.3 min.
- Modelled ground-equipment dispatch for a 12-flight bank as a CP-SAT routing problem. It cut bank delay by 7.1% and flights 15+ minutes late by 32%. Sizing analysis showed one extra belt loader cuts delay by 20%.
- Shipped a FastAPI + React decision tool with an LLM copilot whose answers are machine-checked: every number must trace to a cited simulator output (0 unsupported numbers across a 53-question development eval).

*Value figures are deliberately left out of the bullets: they depend on labelled scenario assumptions (see the leadership memo).*
