# TurnSight UI — design notes

The UI is a working tool for a ramp/turnaround analyst, not a landing page. It should read like an operations
console or an engineering report: dense, quiet, every mark explained. Screenshots of every screen in both themes are in
[docs/screenshots/](docs/screenshots/) (regenerate with `python scripts/screenshots.py`, which also fails on any browser
console error).

## Principles

1. **Numbers first, decoration never.** No hero, no illustrations, no gradients, glows or glass. A screen opens on
   the controls and the chart.
2. **Every chart title states the takeaway, computed from the data** ("Dual-door cuts P95 the most: 2.4 min (95% CI
   2.1–2.7)"), not a label ("P95 chart"). Every chart has a footnote that names its source, method and run count.
3. **Colour carries meaning only.** One neutral accent, one critical-path colour, three status colours; everything
   else is ink or grey.
4. **Uncertainty is always shown.** Point estimates carry CIs or ranges; estimates (unsourced inputs) are flagged as
   `ESTIMATE` wherever they appear.
5. **Keyboard first.** Every screen is reachable and playable without a mouse.

## Tokens (`web/src/styles.css`)

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | `#F6F4EF` warm off-white | `#1C1D1F` graphite | page |
| `--bg-raise` | `#FBFAF7` | `#222326` | panels, tables |
| `--ink` / `--ink-2` / `--ink-3` | `#1B1B1A` / `#5E5B55` / `#8A867E` | `#E8E6E1` / `#A9A6A0` / `#7C7973` | text, primary marks |
| `--hair` / `--hair-strong` | `#D9D5CC` / `#BFBAB0` | `#34363A` / `#4A4C51` | 1px rules, gridlines |
| `--context` | `#A8A49B` | `#6B6964` | de-emphasised data |
| `--accent` | `#2B6CA3` | `#5A93D4` | the one accent: focus, selection, "optimised" |
| `--crit` | `#D55E00` | `#E8772E` | critical path only |
| `--ok` / `--risk` / `--late` | `#1E7B4F` / `#B8860B` / `#A3214F` | `#4AA574` / `#C4962C` / `#D0607F` | status, always with a text label |

- **Colour-blind safety, checked by script** (OKLab ΔE×100, simulated protan/deutan/tritan; the dataviz palette
  validator): accent vs critical passes in both themes (worst CVD ΔE 20.4 light / 22.4 dark, contrast ≥ 3:1 on the
  panel surface); status ok/risk/late passes in light (worst CVD ΔE 10.6) and sits at 7.7 in dark (ok↔risk, protan),
  which is legal only with secondary encoding, so it gets one. Accent and critical are close to the Okabe–Ito
  blue/vermilion pair. Status colours never stand alone: every chip has a text label (`ON TIME`, `AT RISK`,
  `LATE 15+`, `ESTIMATE`) and a square glyph. Late bars on the bank Gantt are labelled with their minutes.
- **Dark theme** is a selected palette, not an inversion: the accent and critical colours are lifted in lightness
  so they keep contrast on graphite.
- **Type.** IBM Plex Sans 400/500/600 for UI at a 13px base (11–12px for secondary text, 10px caps labels); IBM
  Plex Mono with `tnum` for every number, time and identifier, so columns align. Fonts are bundled via
  `@fontsource` (no network fetch at runtime).
- **Shape.** 1px hairlines, 2px radius, 4px spacing grid (4/8/12/16). Panels are hairline boxes with no shadows.
  Section labels are uppercase with tracking.
- **Formats.** Durations `mm:ss` (turn playhead, TAT), bank clock `HH:MM`, minutes with one decimal, percentages
  rounded to whole numbers unless the difference needs more.

## Screens

| Screen | What it answers | Key elements |
|---|---|---|
| **Turn Studio** (1) | What happens minute by minute in one turn, and why it takes this long | Scenario controls (stand, doors, strategy, GSE counts, forced delays, presets incl. Airbus validation cases); animated phase Gantt (hatched travel, light set-up/teardown, solid work; critical path in orange); playhead synced to a top-down A321neo apron diagram drawn from AC geometry and to the equipment strip |
| **Boarding Lab** (2) | Which boarding strategy is fastest, and why | Two seat maps racing the same passengers and seed (blue = walking, orange = stowing); 600-replication distribution as dot (median), bar (P25–P75), line (P5–P95) |
| **Risk** (3) | How long the turn really takes, how often it makes the target, what drives the spread | Monte Carlo job with SSE progress; histogram/CDF toggle with P50/P95/target; criticality index bars (modal chain in orange); tornado (EST flags) with on-demand recompute; Sobol table with bootstrap CIs |
| **Compare** (4) | Which change is worth doing | Paired CRN comparison of up to six alternatives; P95-saved dot + 95% CI chart (interval crossing zero = not reliable), P50 tick; overlaid CDFs with focus; diverging criticality-change bars; full table incl. cost class and "NOT SIG." chip |
| **Station Bank** (5) | Does optimised GSE dispatch help a 12-turn bank, and how many units are enough | Multi-turn Gantt (flight rows: STA–STD slot, on/off blocks, delay in magenta with minutes; unit rows: travel/set-up/work), FCFS vs CP-SAT toggle, hover traces a flight across rows and table; delay table with status chips; knee-curve small multiples; pool steppers with live re-optimise |
| **Assumptions** (6) | Where every number comes from | Filter by text, group, confidence, "used in sensitivity"; sort by P95 swing; confidence chips; tornado rank and Sobol ST inline; row expands to description |
| **Copilot** (dock, `c`) | Natural-language questions answered only from simulator tools | Right-docked panel (not a floating bubble); streams the verified answer; `[T1]` citations are buttons that open and highlight the tool trace; each trace item has "Open in Risk/Compare/Turn Studio/Bank" which loads the tool's scenario into the app; status chip `VERIFIED · n NUMBERS`, `TEMPLATE FALLBACK` or `REFUSED`; provider/model and latency |

## Keyboard

| Key | Action |
|---|---|
| `1`–`6` | switch screen |
| `space` | play/pause (Turn Studio Gantt, Boarding race) |
| `←` / `→` | step the playhead (Turn Studio: 30 s, shift = 5 min; Boarding: 30 s) |
| `/` | open and focus the copilot input |
| `c` | toggle the copilot dock |
| `t` | toggle light/dark theme |
| `Enter` / `Shift+Enter` | send / newline in the copilot; `Esc` leaves the input |

Shortcuts are ignored while typing in an input. The theme and dock state persist in `localStorage`; `?theme=dark` and
`?nodock=1` override them (used by the screenshot script). The active screen is in the URL hash, so links are
shareable.

## States

- **Loading**: caps label plus a skeleton, or a determinate progress bar for Monte Carlo jobs (SSE progress from the
  process pool) and a time estimate for long jobs (bank re-optimisation ~15 s).
- **Empty**: plain sentence that says what to do ("Pick at least one alternative on the left.").
- **Error**: `Could not load` + the API's error detail in mono + Retry. If the API is down the top bar shows
  `API OFFLINE` and the error says how to start it.
- **Cached**: Monte Carlo results that hit the job cache show a `CACHED` chip.

## Charts

D3 (scales, shapes) rendered as React SVG. Rules applied everywhere:
- one y-axis per chart; gridlines are `--hair`, axes in mono 10px;
- marks are thin (2px lines, 11–14px bars, 2px gaps); data ends are square or 1px-rounded;
- direct labels on the few series that matter (CDF lines labelled at P50; bar values at the end); the rest are
  context grey;
- hover reveals exact values (histogram bin, bank unit job), and hit targets are larger than marks;
- no rainbow: categorical series are emphasis levels (base ink / focus accent / context grey), not hues.

## What was deliberately left out

- No marketing landing page, no logo art, no icons beyond text glyphs.
- No component library: all controls are ~150 lines of local CSS, so nothing looks like stock shadcn/Material.
- No 3D aircraft: the apron diagram is a schematic plan view at true scale from the AC, which is what a ramp
  planner uses.
