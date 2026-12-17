import * as d3 from "d3";
import { useEffect, useMemo, useState } from "react";
import { api, type Hist, type Scenario } from "../api";
import { Cdf, type CdfSeries } from "../charts/Dist";
import { f1, pct, short, thousands } from "../format";
import { ErrorState, Loading, Panel, Seg, useApp, useAsync, useWidth } from "../ui";

interface Improvement { label: string; cost_class: string | null; scenario: Scenario }
interface Alt {
  scenario: string; p50: number; p95: number; cdf: Hist;
  mean_saved: number; mean_saved_ci95: [number, number]; p50_saved: number; p50_saved_ci95: [number, number];
  p95_saved: number; p95_saved_ci95: [number, number]; share_runs_faster: number;
  p_on_time_baseline: Record<string, number>; p_on_time_scenario: Record<string, number>;
  criticality_change: Record<string, number>;
}
interface CompareOut { baseline: { label: string; p50: number; p95: number; cdf: Hist }; alternatives: Alt[]; seconds: number; runs: number }

const DEFAULT = ["dual_door", "plus_belt_loader", "plus_catering_truck", "outside_in"];
const COST_RANK: Record<string, number> = { procedure: 0, stand_policy: 1, labour: 2, equipment: 3, mixed: 4 };

/** Dot + 95% CI for minutes saved; zero line in ink. Sorted by the point estimate. */
function SavedChart({ rows, focus, onFocus }: { rows: { id: string; label: string; v: number; ci: [number, number]; v50: number }[]; focus: string | null; onFocus: (id: string) => void }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const H = rows.length * 26 + 26;
  const hi = d3.max(rows, (r) => r.ci[1]) ?? 1;
  const lo = Math.min(0, d3.min(rows, (r) => Math.min(r.ci[0], r.v50)) ?? 0);
  const x = d3.scaleLinear().domain([lo, hi]).nice().range([200, Math.max(260, w - 64)]);
  return (
    <div ref={ref}>
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label="Minutes saved at P95 with 95% confidence intervals">
          {x.ticks(6).map((v) => <g key={v}><line className="gridline" x1={x(v)} x2={x(v)} y1={0} y2={H - 18} />
            <text className="num" x={x(v)} y={H - 4} textAnchor="middle">{v}</text></g>)}
          <line x1={x(0)} x2={x(0)} y1={0} y2={H - 18} stroke="var(--ink)" />
          {rows.map((r, i) => {
            const y = i * 26 + 14, on = r.id === focus;
            return (
              <g key={r.id} onClick={() => onFocus(r.id)} style={{ cursor: "pointer" }}>
                <rect x={0} y={y - 12} width={w} height={24} fill="transparent" />
                <text x={0} y={y + 4} style={{ fontSize: 11, fill: on ? "var(--ink)" : "var(--ink-2)", fontWeight: on ? 600 : 400 }}>{r.label.length > 34 ? r.label.slice(0, 33) + "…" : r.label}</text>
                <line x1={x(r.ci[0])} x2={x(r.ci[1])} y1={y} y2={y} stroke={on ? "var(--accent)" : "var(--ink-2)"} strokeWidth={2} />
                <line x1={x(r.v50)} x2={x(r.v50)} y1={y - 5} y2={y + 5} stroke="var(--context)" strokeWidth={2}><title>P50 saved {f1(r.v50)} min</title></line>
                <circle cx={x(r.v)} cy={y} r={4.5} fill={on ? "var(--accent)" : "var(--ink)"} stroke="var(--bg-raise)" strokeWidth={2} />
                <text x={x(r.ci[1]) + 6} y={y + 4} className="num" style={{ fontSize: 10.5, fill: "var(--ink)" }}>{f1(r.v)}</text>
              </g>
            );
          })}
          <text x={w - 4} y={H - 4} textAnchor="end" style={{ fontSize: 10 }}>min saved vs baseline</text>
        </svg>
      )}
    </div>
  );
}

/** Diverging bars of criticality change. Left (accent) = task leaves the critical path more often; right (crit) = joins it. */
function CritDiff({ change }: { change: Record<string, number> }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const rows = Object.entries(change).filter(([, v]) => Math.abs(v) >= 0.01).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).slice(0, 10);
  const H = rows.length * 18 + 22;
  const x = d3.scaleLinear().domain([-1, 1]).range([120, Math.max(200, w - 40)]);
  if (!rows.length) return <div className="state">No task changes its criticality by 1 point or more.</div>;
  return (
    <div ref={ref}>
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label="Change in criticality index by task">
          {[-1, -0.5, 0, 0.5, 1].map((v) => <g key={v}><line className="gridline" x1={x(v)} x2={x(v)} y1={0} y2={H - 18} />
            <text className="num" x={x(v)} y={H - 4} textAnchor="middle">{v > 0 ? "+" : ""}{Math.round(v * 100)}</text></g>)}
          <line x1={x(0)} x2={x(0)} y1={0} y2={H - 18} stroke="var(--ink)" />
          {rows.map(([k, v], i) => (
            <g key={k}>
              <text x={0} y={i * 18 + 13} style={{ fontSize: 10.5, fill: "var(--ink)" }}>{short(k)}</text>
              <rect x={Math.min(x(0), x(v))} y={i * 18 + 4} width={Math.max(1, Math.abs(x(v) - x(0)))} height={11} rx={1}
                    fill={v > 0 ? "var(--crit)" : "var(--accent)"} />
              <text x={v > 0 ? x(v) + 4 : x(v) - 4} y={i * 18 + 13} textAnchor={v > 0 ? "start" : "end"} className="num" style={{ fontSize: 9.5 }}>
                {v > 0 ? "+" : "−"}{Math.abs(Math.round(v * 100))}
              </text>
            </g>
          ))}
        </svg>
      )}
    </div>
  );
}

export function Compare() {
  const { scenario, baseline } = useApp();
  const sc = useAsync(() => api.get<{ improvements: Record<string, Improvement> }>("/scenarios"), []);
  const [sel, setSel] = useState<string[]>(DEFAULT);
  const [useCurrent, setUseCurrent] = useState(false);
  const [runs, setRuns] = useState(10000);
  const [target, setTarget] = useState(45);
  const [out, setOut] = useState<CompareOut | null>(null);
  const [ids, setIds] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [focus, setFocus] = useState<string | null>(null);
  const imps = sc.data?.improvements;

  const run = async () => {
    if (!imps || !baseline) return;
    const chosen = sel.filter((k) => imps[k]);
    const alts = chosen.map((k) => imps[k].scenario);
    const keys = [...chosen];
    if (useCurrent && scenario) { alts.push(scenario); keys.push("current"); }
    if (!alts.length) { setOut(null); return; }
    setBusy(true); setError(null);
    try {
      const r = await api.post<CompareOut>("/compare", { baseline, alternatives: alts.slice(0, 6), runs });
      setOut(r); setIds(keys.slice(0, 6));
      if (!focus || !keys.includes(focus)) {
        const best = r.alternatives.reduce((b, a, i) => (a.p95_saved > r.alternatives[b].p95_saved ? i : b), 0);
        setFocus(keys[best]);
      }
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { run(); }, [imps, baseline, sel.join(","), useCurrent, runs]);

  const labelOf = (id: string) => id === "current" ? "Turn Studio scenario" : imps?.[id]?.label ?? id;
  const rows = useMemo(() => !out ? [] : out.alternatives.map((a, i) => ({ id: ids[i], a })).sort((p, q) => q.a.p95_saved - p.a.p95_saved), [out, ids]);
  const fa = rows.find((r) => r.id === focus)?.a ?? rows[0]?.a;
  const series: CdfSeries[] = out ? [
    { id: "base", label: "baseline", x: out.baseline.cdf.cdf_x, y: out.baseline.cdf.cdf_y, emphasis: "base" },
    ...rows.map((r) => ({ id: r.id, label: labelOf(r.id).split(" (")[0], x: r.a.cdf.cdf_x, y: r.a.cdf.cdf_y, emphasis: (r.id === focus ? "focus" : "context") as CdfSeries["emphasis"] })),
  ] : [];
  const sig = rows.filter((r) => r.a.p95_saved_ci95[0] > 0);
  const cheapest = sig.slice().sort((p, q) => (COST_RANK[imps?.[p.id]?.cost_class ?? "mixed"] ?? 9) - (COST_RANK[imps?.[q.id]?.cost_class ?? "mixed"] ?? 9))[0];

  return (
    <div className="screen" style={{ gridTemplateColumns: "240px 1fr" }}>
      <div className="screen-head" style={{ gridColumn: "1 / -1" }}>
        <h1>Compare</h1>
        <p>Each alternative is run against the baseline on common random numbers, so differences are paired and the confidence intervals are tight.</p>
      </div>
      <aside className="panel" style={{ alignSelf: "start" }}>
        <header><h2>Alternatives</h2><span className="chart-sub">up to 6</span></header>
        <div className="content controls">
          {sc.loading && <Loading label="Loading scenarios" />}
          {sc.error && <ErrorState error={sc.error} retry={sc.reload} />}
          {imps && Object.entries(imps).map(([k, v]) => (
            <label key={k} className="check" style={{ alignItems: "flex-start" }}>
              <input type="checkbox" checked={sel.includes(k)} disabled={!sel.includes(k) && sel.length + (useCurrent ? 1 : 0) >= 6}
                     onChange={(e) => setSel(e.target.checked ? [...sel, k] : sel.filter((x) => x !== k))} />
              <span>{v.label}<br /><span className="cap" style={{ fontSize: 9.5 }}>{(v.cost_class ?? "").replace("_", " ")}</span></span>
            </label>
          ))}
          <label className="check" style={{ borderTop: "1px solid var(--hair)", paddingTop: 8 }}>
            <input type="checkbox" checked={useCurrent} onChange={(e) => setUseCurrent(e.target.checked)} />
            <span>Current Turn Studio scenario</span>
          </label>
          <div className="field"><span className="lab">Runs per scenario</span>
            <Seg value={runs} options={[{ v: 2000, l: "2k" }, { v: 10000, l: "10k" }, { v: 50000, l: "50k" }]} onChange={setRuns} /></div>
          <div className="field"><span className="lab">On-time target, min</span>
            <Seg value={target} options={[40, 45, 50].map((v) => ({ v, l: String(v) }))} onChange={setTarget} /></div>
          {out && <span className="faint mono" style={{ fontSize: 11 }}>{thousands(out.runs)} runs × {out.alternatives.length + 1} in {f1(out.seconds)} s</span>}
        </div>
      </aside>
      <div style={{ display: "grid", gap: 12, minWidth: 0 }}>
        {busy && !out && <Panel title="Comparing"><Loading label={`Running ${thousands(runs)} turns per scenario`} /></Panel>}
        {error && <Panel title="Comparison failed"><ErrorState error={error} retry={run} /></Panel>}
        {!busy && !error && out === null && imps && <Panel title="Nothing selected"><div className="state">Pick at least one alternative on the left.</div></Panel>}
        {out && rows.length > 0 && (
          <>
            <Panel title={`${labelOf(rows[0].id).split(" (")[0]} cuts P95 the most: ${f1(rows[0].a.p95_saved)} min (95% CI ${f1(rows[0].a.p95_saved_ci95[0])}–${f1(rows[0].a.p95_saved_ci95[1])})`}
                   sub={busy ? "updating…" : cheapest ? `cheapest significant change: ${labelOf(cheapest.id).split(" (")[0]} (${imps?.[cheapest.id]?.cost_class?.replace("_", " ") ?? "—"})` : undefined}
                   foot="Dot = P95 minutes saved, line = 95% bootstrap CI on paired runs, tick = P50 saved. An interval that crosses zero is not a reliable gain. Click a row to focus it in the other charts.">
              <SavedChart rows={rows.map((r) => ({ id: r.id, label: labelOf(r.id), v: r.a.p95_saved, ci: r.a.p95_saved_ci95, v50: r.a.p50_saved }))} focus={focus} onFocus={setFocus} />
            </Panel>
            <div className="grid2">
              <Panel title={fa ? `${labelOf(focus ?? "").split(" (")[0]} lifts on-time ≤ ${target} min from ${pct(fa.p_on_time_baseline[String(target)] ?? 0)} to ${pct(fa.p_on_time_scenario[String(target)] ?? 0)}` : "CDF"}
                     foot={`Empirical CDFs, ${thousands(out.runs)} runs each. Ink = baseline, blue = focused alternative, grey = others. Lines labelled at P50.`}>
                <Cdf series={series} target={target} onFocus={(id) => id !== "base" && setFocus(id)} />
              </Panel>
              <Panel title={fa ? critTitle(fa.criticality_change) : "Critical-path change"}
                     foot="Change in criticality index (share of runs on the critical path), percentage points. Orange = more often critical, blue = less often.">
                {fa && <CritDiff change={fa.criticality_change} />}
              </Panel>
            </div>
            <Panel title="All alternatives" pad={false}>
              <table className="t">
                <thead><tr><th>Alternative</th><th>Cost class</th><th className="r">P50</th><th className="r">P95</th><th className="r">P95 saved</th><th className="r">95% CI</th><th className="r">Runs faster</th><th className="r">On time ≤ {target}</th></tr></thead>
                <tbody>
                  <tr><td className="muted">Baseline</td><td /><td className="r num">{f1(out.baseline.p50)}</td><td className="r num">{f1(out.baseline.p95)}</td><td className="r num">—</td><td /><td /><td className="r num">{pct(rows[0].a.p_on_time_baseline[String(target)] ?? 0)}</td></tr>
                  {rows.map(({ id, a }) => (
                    <tr key={id} onClick={() => setFocus(id)} style={{ cursor: "pointer", fontWeight: id === focus ? 600 : 400 }}>
                      <td>{labelOf(id)}</td>
                      <td><span className="cap">{(imps?.[id]?.cost_class ?? "—").replace("_", " ")}</span></td>
                      <td className="r num">{f1(a.p50)}</td><td className="r num">{f1(a.p95)}</td>
                      <td className="r num">{f1(a.p95_saved)}</td>
                      <td className="r num">{a.p95_saved_ci95[0] > 0 ? "" : <span className="chip risk" style={{ marginRight: 6 }}>NOT SIG.</span>}{f1(a.p95_saved_ci95[0])}–{f1(a.p95_saved_ci95[1])}</td>
                      <td className="r num">{pct(a.share_runs_faster)}</td>
                      <td className="r num">{pct(a.p_on_time_scenario[String(target)] ?? 0)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Panel>
          </>
        )}
      </div>
    </div>
  );
}

function critTitle(ch: Record<string, number>): string {
  const e = Object.entries(ch);
  if (!e.length) return "Critical path unchanged";
  const up = e.reduce((a, b) => (b[1] > a[1] ? b : a));
  const down = e.reduce((a, b) => (b[1] < a[1] ? b : a));
  if (up[1] < 0.01) return `${short(down[0])} drops off the critical path in ${Math.round(-down[1] * 100)} pts more runs`;
  return `Critical path moves from ${short(down[0])} (−${Math.round(-down[1] * 100)} pts) to ${short(up[0])} (+${Math.round(up[1] * 100)} pts)`;
}
