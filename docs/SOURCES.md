# Sources

Every parameter's own source is recorded in `config/assumptions.yaml` and listed in
[assumptions_register.md](assumptions_register.md). This file lists the documents those entries cite.

## Primary source (not redistributed)

**Airbus, *A321 Aircraft Characteristics — Airport and Maintenance Planning* (AC), Revision Jul 01/26**
(file `aca32101-jul-2026.pdf`). It is available from Airbus's public Aircraft Characteristics pages. The PDF carries an
Airbus copyright notice, so it is **not included** in this repository or the project zip. Sections used:

| AC reference | Used for |
|---|---|
| §2-2-0 Fig 2-2-0-991-005-A01 | fuselage length, wingspan (apron diagram, geometry) |
| §2-4-1 Fig 2-4-1-991-004-A01 | single-class 220-seat layout, seat pitch, rows (boarding model cabin) |
| §2-7-0 Fig 2-7-0-991-004-A01 | door and cargo-door stations (apron diagram, loader travel) |
| §5-1-2 | ground service connection positions (apron diagram) |
| §5-2-0 para 2 and Fig 5-2-0-991-007-A01 | full-servicing turnaround chart, TRT 52 min; deplaning/boarding rates, door and equipment allowances, refuel rate. Task bars were extracted from the PDF vector drawing with PyMuPDF, not read by eye. |
| §5-2-0 para 5 | bulk cargo loading and unloading rates, forward/aft item split |
| §5-3-0 Fig 5-3-0-991-004-A01 | outstation turnaround chart, TRT 23 min (second validation case) |

## Literature

- Steffen, J. H. and Hotchkiss, J. (2012). Experimental test of airplane boarding methods. *Journal of Air Transport
  Management* 18(1), 64–67. Ranking used to check the boarding model's strategy order.
- Steffen, J. H. (2008). Optimal boarding method for airline passengers. *Journal of Air Transport Management* 14(3),
  146–150. The Steffen boarding order and seat-shuffle mechanics.
- Schultz, M. (2018). Stochastic aircraft boarding modelling, *Aerospace* 5(1), 27. Order of magnitude for stochastic
  boarding parameters (as cited in the register; check the exact title before quoting it).
- Cook, A. and Tanner, G. (2015). *European airline delay cost reference values — updated and extended values*.
  University of Westminster for EUROCONTROL. Used only to bound the order of magnitude of the illustrative
  cost-per-delay-minute input. The project does not use any airline's own cost figure.
- Saltelli, A. (2002). Making best use of model evaluations to compute sensitivity indices. *Computer Physics
  Communications* 145(2), 280–297. Sobol index estimation, as implemented in SALib.
- Sobol', I. M. (2001). Global sensitivity indices for nonlinear mathematical models and their Monte Carlo estimates.
  *Mathematics and Computers in Simulation* 55(1–3), 271–280.

## Software

- Google OR-Tools CP-SAT (interval variables, `AddMultipleCircuit`, cumulative constraints)
- SimPy (discrete-event simulation), NumPy, SciPy, pandas, SALib, matplotlib
- FastAPI, Pydantic, sse-starlette, Uvicorn; LangGraph / langchain-core
- Official LLM SDKs: `anthropic`, `openai`, `google-genai`
- React, Vite, TypeScript, D3; IBM Plex Sans and Mono (SIL Open Font License) via `@fontsource`
- Playwright (screenshots and UI smoke test)

## What is not sourced

Engineering estimates are labelled `engineering_estimate` in the register; uncertain ones are swept in the sensitivity
analysis. The business scenario inputs (fleet, sector contribution, cost per delay minute, banks per day) are
illustrative and are **not** IndiGo figures. The station-bank flight schedule is synthetic.
