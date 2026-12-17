<!-- GENERATED from docs/templates/README.md.tmpl by scripts/render_docs.py. Every result below is read from reports/metrics.json. Edit the template, not this file. -->
# TurnSight — Aircraft Turnaround Simulator & Optimizer

A simulation, optimisation and decision-support tool for the ground turnaround of an A321neo in a low-cost-carrier
operation. Task timings come from the Airbus *A321 Aircraft Characteristics — Airport and Maintenance Planning* (AC,
`Rev Jul 01/26`); everything else is a stated, sourced or flagged assumption.

> Portfolio project. Not affiliated with or endorsed by Airbus or IndiGo. All business-value numbers are **scenario
> outputs** from labelled assumptions, not airline facts.

![Turn Studio](docs/screenshots/01_turn_studio_light.png)

## What it does

| Layer | What is built | Evidence |
|---|---|---|
| **Engineering** | Phase-level task network (travel / set-up / work / teardown) from the AC servicing charts; vectorised NumPy engine and SimPy discrete-event engine on the same network; agent-based boarding model; CP-SAT schedulers for one turn and a 12-turn station bank | Airbus validation: full servicing 52.47 min vs AC 52; outstation 23.18 min vs AC 23 |
| **Analytics** | Monte Carlo with common random numbers, paired bootstrap CIs, tornado, Spearman and Sobol sensitivity; GSE pool sizing knee curves | 10,000-run baseline, P95 55.6 min (95% CI 55.4–55.9) |
| **Digital** | FastAPI service (process-pool Monte Carlo jobs, SSE progress, caching), React + D3 front end (seven views), LangGraph copilot whose answers may only contain numbers from cited tool outputs | 145,688 runs/s end to end through the API; copilot eval 53/53 on the mock provider (see caveat below) |

## Results

All numbers are generated from `reports/metrics.json` by `scripts/render_docs.py`; `make check-docs` fails if this
file is stale.

### Validation against the Airbus AC

| Case | Simulated (deterministic) | Airbus AC | Gap |
|---|---|---|---|
| Full servicing, Fig 5-2-0-991-007-A01 | 52.47 min | 52 min | 0.47 min |
| Outstation, Fig 5-3-0-991-004-A01 | 23.18 min | 23 min | 0.18 min |

The critical path of the full-servicing replica matches the AC chart task for task.

### LCC baseline turn (A321neo, single-class, contact stand, one door, back-to-front boarding)

| Metric | Value |
|---|---|
| Deterministic (all inputs nominal, no disruptions) | 43.75 min |
| Monte Carlo mean / P50 / P95 (10,000 runs) | 47.9 / 47.1 / 55.6 min |
| P95 95% CI | 55.44–55.90 min |
| Probability of a turn within 45 min | 28% |
| Most critical task (share of runs on the critical path) | boarding, 61% |
| Largest P95 driver (tornado) | `load_factor`, 6.7 min swing |
| Largest variance driver (Sobol total order) | `p_prm`, ST = 0.33 |

### Single changes vs the baseline (paired, common random numbers)

| Change | Cost class | P95 saved | 95% CI | P50 saved |
|---|---|---|---|---|
| ALL FOUR: DUAL-DOOR, FUEL W/ PAX, 2 LOADERS, CREW 6 | mixed | 11.28 min | 11.06–11.55 | 11.35 min |
| DUAL-DOOR (remote stand, stairs 1L + 4L) | stand policy | 2.05 min | 1.83–2.34 | 2.66 min |
| DUAL-DOOR + FUEL WITH PAX | mixed | 2.05 min | 1.83–2.34 | 2.67 min |
| +1 BELT LOADER (1 -> 2) | equipment | 1.54 min | 1.34–1.81 | 1.67 min |
| +1 CATERING TRUCK (1 -> 2) | equipment | 0.84 min | 0.70–1.02 | 0.99 min |
| OUTSIDE-IN BOARDING (WilMA) | procedure | 0.82 min | 0.70–0.98 | 0.87 min |
| CLEANING CREW 4 -> 6 | labour | 0.06 min | 0.01–0.10 | 0.06 min |
| FUELLING WITH PAX ON BOARD | procedure | 0.02 min | 0.00–0.05 | 0.01 min |

Cost classes are qualitative (procedure < stand policy < labour < equipment), not cost estimates.

### Optimisation

| Question | Result |
|---|---|
| Single turn: can a better task order beat the standard sequence? | No. CP-SAT proves the standard sequence optimal in all three resource cases (45.9, 45.8, 45.9 min, status OPTIMAL). Gains must come from resources and process, not re-sequencing. |
| 12-turn bank, shared pool (6 belt loaders, 3 catering trucks, 2 bowsers, 3 cleaning crews): CP-SAT dispatch vs first-come-first-served | Nominal total delay 85.0 → 54.7 min. Under uncertainty (300 replications): saves 10.41 min per bank (95% CI 8.04–12.78, 7.1%); flights 15+ min late per bank 4.95 → 3.35 |
| How many units does the bank need? (knee: one more unit removes < 10% of the remaining delay) | Belt loaders 7 (station has 6), catering trucks 3, bowsers 3, cleaning crews 2 (station has 3) |
| Solver | Deterministic CP-SAT (fixed work budget, reproducible); longest solve 43.0 s |

### Copilot and service

| Metric | Value |
|---|---|
| Copilot eval, mock provider | 53/53 cases; 0 unsupported numbers in final answers |
| Copilot eval, LLM providers | not measured (no API key in the build environment); run `make eval PROVIDER=anthropic` |
| API: 145,688 runs/s Monte Carlo end to end | 50k runs in 349 ms; repeat request served from cache in 2.1 ms |
| Engines | vectorised 373,417 turns/s, SimPy DES 1,214 turns/s on one core; identical results on the standard sequence |

The mock eval score measures the tool pipeline, guard rails and faithfulness check with a deterministic rule-based
planner. The questions were written by the same author as the planner, so it is a development-set score, not a
held-out measure of language understanding.

### Value scenario (labelled)

Scenario output from config/assumptions.yaml (business group, engineering estimates); not an IndiGo figure. With scheduled ground time set at the P95 TAT and 25% of freed minutes
convertible into extra flying across a 100-aircraft fleet, the dual-door change is worth
₹11.5 cr a year
(₹4.6 cr–₹22.9 cr across the realisable-share range).
Optimised bank dispatch avoids 22,796 delay minutes per station-year.
See [docs/leadership_memo.md](docs/leadership_memo.md).

## Architecture

```mermaid
flowchart LR
  subgraph Config
    A[assumptions.yaml<br/>value, distribution, unit,<br/>source, confidence]
    P[precedence.yaml<br/>task graph + SOP lanes]
    S[scenarios.yaml]
  end
  subgraph Core[turnsight]
    N[network.py<br/>phase DAG, vectorised pass]
    E[engine.py<br/>SimPy DES]
    B[boarding.py<br/>agent model]
    MC[montecarlo.py<br/>sensitivity.py]
    O[optimize/<br/>CP-SAT turn + bank]
    V[value.py]
  end
  subgraph Copilot
    G[LangGraph<br/>guard → agent ⇄ tools → verify]
    T[7 typed tools]
  end
  R[(reports/metrics.json)]
  API[FastAPI<br/>process pool, SSE, cache]
  UI[React + D3<br/>7 views]
  D[README, memo, study guide<br/>render_docs.py]
  A & P & S --> N --> E
  B -->|fitted lognormal| N
  N --> MC --> R
  E --> O --> R
  R --> V --> R
  T --> N & MC & O
  G --> T
  API --> N & MC & O & G
  UI --> API
  R --> D
```

## Assumptions

`config/assumptions.yaml` holds every parameter (86): value, distribution, unit, source and confidence.
28 are **sourced** (Airbus AC or a cited reference),
14 **derived** from sourced values, and
44 are **engineering estimates**;
42 of those are swept in
the sensitivity analysis (the other 2 are a
scenario lever and a variant-only seat count). The full register is [docs/assumptions_register.md](docs/assumptions_register.md)
(generated) and the Assumptions view in the UI. The estimates that matter most, by P95 swing:

| Parameter | Confidence | P95 swing (tornado) |
|---|---|---|
| `load_factor` | engineering estimate | 6.7 min |
| `bags_per_pax` | engineering estimate | 6.1 min |
| `bulk_load_rate` | sourced | 3.5 min |
| `p_prm` | engineering estimate | 2.9 min |
| `deboard_rate_pbb` | sourced | 2.8 min |
| `prm_deboard_extra_min` | engineering estimate | 2.8 min |

## How to run

Requirements: Python 3.12, Node 20+. On Windows use Git Bash or WSL for `make`, or run the commands in the Makefile by hand.

```bash
pip install -r requirements.txt
make test        # pytest
make all         # sim -> boarding -> mc -> optimize -> value -> eval -> smoke -> docs (regenerates reports/metrics.json)
make api         # FastAPI on http://127.0.0.1:8000  (docs at /docs)
make web         # React dev server on http://127.0.0.1:5173 (proxies /api to :8000)
```

Individual stages: `make sim`, `make boarding`, `make mc`, `make optimize`, `make value`, `make eval`, `make smoke`,
`make docs`, `make check-docs`, `make screenshots` (needs `make api` and `make web-preview` running).

**Copilot with a real model.** The copilot uses a deterministic mock unless a provider is configured:

```bash
export TURNSIGHT_LLM=anthropic   # or openai / gemini / auto
export ANTHROPIC_API_KEY=...     # or OPENAI_API_KEY / GEMINI_API_KEY
make eval PROVIDER=anthropic     # writes reports/copilot_eval_anthropic.json and metrics.json
```

Default models: Anthropic `claude-opus-5-5` (adaptive thinking, server-side refusal fallback), OpenAI `gpt-5`, Gemini
`gemini-2.5-flash`; override with `TURNSIGHT_MODEL`.

**Docker / deploy.** `docker compose up --build` serves the API on `:8000` and the UI on `:8080`. Render, EC2 and Vercel
notes are in [docs/DEPLOY.md](docs/DEPLOY.md).

## Repository map

| Path | Contents |
|---|---|
| `config/` | assumptions, task graph, scenarios |
| `turnsight/` | network, engines, boarding, Monte Carlo, sensitivity, optimiser, value, copilot, API |
| `scripts/` | one script per pipeline stage, smoke test, screenshots, doc renderer |
| `eval/` | copilot eval set (ground truth computed by the tools) and runner |
| `tests/` | pytest suite |
| `web/` | React + Vite + TypeScript front end ([DESIGN.md](DESIGN.md)) |
| `reports/` | `metrics.json` (single source of reported numbers), figures, bank and boarding outputs |
| `docs/` | memo, resume bullets, demo script, assumptions register, sources, deploy, screenshots |
| `study/STUDY_GUIDE.html` | self-contained study guide and interview prep |

## Limitations and simplifications

- **No operational data.** Distributions and disruption rates beyond the AC are engineering estimates; the model is
  validated against the AC charts (a planning standard), not against real turns. See the validation plan in the memo.
- Ground staff are modelled as crews bound to their equipment; there is no separate ramp-agent pool.
- Remote-stand buses are assumed staged on time (one small lag parameter).
- Late catering or bowser arrival is modelled as extra positioning time of the first job.
- Cargo is bulk-loaded for the LCC baseline; containerised loading is used only for the Airbus validation cases.
- In bank and optimiser mode, shared trucks are called once the cabin is empty instead of waiting positioned during
  deplaning, so a single turn under optimiser rules takes 45.9 min
  instead of 43.75; comparisons are always like for like.
- The boarding model ranks strategies like the published experiment (Spearman 1.0) but overstates the spread between them.
- Station-bank sizing points are means over replications without confidence intervals; the knee rule is a heuristic.
- Copilot LLM-provider accuracy is not measured here (no key); only the mock pipeline score is reported.

Sources: [docs/SOURCES.md](docs/SOURCES.md). The Airbus AC PDF is not redistributed in this repository.
