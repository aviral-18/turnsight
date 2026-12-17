import { useCallback, useEffect, useMemo, useState } from "react";
import { api, runMonteCarlo, type Job, type Scenario } from "../api";
import { Cdf, HBars, Histogram, Tornado, type TornadoRow } from "../charts/Dist";
import { f1, f2, pct, short, thousands } from "../format";
import { ErrorState, Loading, Panel, Seg, Stats, useApp, useAsync } from "../ui";

interface SobolRow { param: string; S1: number; S1_conf: number; ST: number; ST_conf: number }
interface Metrics { mc: { tornado: TornadoRow[]; sobol: { indices: SobolRow[]; n_base: number; sum_S1: number }; baseline: { scenario_key: string } } }
interface AssumptionRow { name: string; confidence: string }

export function Risk() {
  const { scenario, baseline } = useApp();
  const [runs, setRuns] = useState(20000);
  const [target, setTarget] = useState(45);
  const [view, setView] = useState<"hist" | "cdf">("hist");
  const [job, setJob] = useState<Job | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const metrics = useAsync(() => api.get<Metrics>("/metrics"), []);
  const conf = useAsync(() => api.get<{ assumptions: AssumptionRow[] }>("/assumptions"), []);
  const [sens, setSens] = useState<{ tornado: TornadoRow[] } | null>(null);
  const [sensBusy, setSensBusy] = useState(false);

  const isBaseline = scenario && baseline && JSON.stringify({ ...scenario, label: "" }) === JSON.stringify({ ...baseline, label: "" });

  const go = useCallback(async (s: Scenario, n: number) => {
    setError(null); setProgress(0); setJob(null);
    try { setJob(await runMonteCarlo(s, n, setProgress)); } catch (e) { setError((e as Error).message); }
    setProgress(null);
  }, []);
  useEffect(() => { if (scenario) go(scenario, runs); }, [scenario, runs, go]);
  useEffect(() => { setSens(null); }, [scenario]);

  const r = job?.result;
  const modal = useMemo(() => new Set(r?.critical_path_modal.tasks ?? []), [r]);
  const crit = r ? Object.entries(r.criticality).filter(([, v]) => v > 0.005).slice(0, 14).map(([k, v]) => ({ k, label: short(k), v })) : [];
  const tornado = (sens?.tornado ?? metrics.data?.mc.tornado ?? []).slice().sort((a, b) => b.swing_p95 - a.swing_p95).slice(0, 10);
  const confOf = new Map((conf.data?.assumptions ?? []).map((a) => [a.name, a.confidence]));
  const pOn = r ? (r.p_on_time[String(target)] ?? r.p_on_time[target.toFixed(1)] ?? null) : null;
  const topTask = r ? Object.entries(r.criticality).find(([k]) => k !== "DOORS_CLOSED" && k !== "OFF_BLOCKS") : undefined;

  return (
    <div className="screen">
      <div className="screen-head">
        <h1>Risk</h1>
        <p>Monte Carlo of the current Turn Studio scenario: how long the turn takes, how often it makes the target, and which inputs drive the spread.</p>
      </div>
      <div style={{ display: "flex", gap: 12, alignItems: "stretch", flexWrap: "wrap" }}>
        <Stats items={[
          { l: "P50", v: r ? f1(r.p50) : "—", unit: "min" }, { l: "P80", v: r ? f1(r.p80) : "—", unit: "min" },
          { l: "P95", v: r ? f1(r.p95) : "—", unit: "min", title: r ? `95% CI ${f1(r.p95_ci95[0])}–${f1(r.p95_ci95[1])}` : "" },
          { l: `On time ≤ ${target} min`, v: pOn !== null ? pct(pOn) : "—" },
          { l: "Runs / s", v: job?.runs_per_s ? thousands(Math.round(job.runs_per_s)) : "—", title: "end-to-end, process pool" },
        ]} />
        <div className="panel" style={{ display: "flex", alignItems: "center", gap: 8, padding: "0 12px" }}>
          <span className="cap">runs</span>
          <Seg value={runs} options={[{ v: 5000, l: "5k" }, { v: 20000, l: "20k" }, { v: 100000, l: "100k" }]} onChange={setRuns} />
          <span className="cap">target</span>
          <Seg value={target} options={[35, 40, 45, 50].map((v) => ({ v, l: String(v) }))} onChange={setTarget} />
          {job?.cached && <span className="chip neutral">CACHED</span>}
        </div>
      </div>
      <div className="grid2">
        <Panel title={r ? `${pct(pOn ?? 0)} of turns finish within ${target} min; P95 is ${f1(r.p95)} min` : "TAT distribution"}
               right={<Seg value={view} options={[{ v: "hist", l: "Histogram" }, { v: "cdf", l: "CDF" }]} onChange={setView} />}
               foot={r ? `${thousands(r.runs)} runs, seed ${r.seed}; P95 95% CI ${f1(r.p95_ci95[0])}–${f1(r.p95_ci95[1])} (binomial order statistics). Scenario: ${r.scenario}.` : ""}>
          {progress !== null && <Loading label={`Running ${thousands(runs)} turns`} progress={progress} />}
          {error && <ErrorState error={error} retry={() => scenario && go(scenario, runs)} />}
          {r && progress === null && (view === "hist"
            ? <Histogram h={r.histogram} p50={r.p50} p95={r.p95} target={target} />
            : <Cdf series={[{ id: "s", label: "this scenario", x: r.histogram.cdf_x, y: r.histogram.cdf_y, emphasis: "base" }]} target={target} height={200} />)}
        </Panel>
        <Panel title={r && topTask ? `${short(topTask[0])} is critical in ${pct(topTask[1])} of runs; the most common critical chain occurs in ${pct(r.critical_path_modal.share)}` : "Criticality index"}
               foot="Share of runs in which each task lies on the critical path. Orange = on the most frequent critical chain.">
          {r && <HBars data={crit} mark={modal} />}
        </Panel>
      </div>
      <div className="grid2">
        <Panel title={tornado.length ? `${tornado[0].param} moves P95 the most: ${f1(tornado[0].swing_p95)} min across its range` : "Tornado"}
               sub={sens ? "computed for this scenario" : "baseline (precomputed)"}
               right={!isBaseline && <button className="btn" disabled={sensBusy} onClick={async () => {
                 setSensBusy(true);
                 try { setSens(await api.post<{ tornado: TornadoRow[] }>("/sensitivity", { scenario, method: "tornado", n: 2000 })); } catch (e) { setError((e as Error).message); }
                 setSensBusy(false);
               }}>{sensBusy ? "Computing…" : "Recompute for this scenario"}</button>}
               foot="One-at-a-time: each input moved to its P5 and P95 (or range ends) with the others nominal, common random numbers. Dark bars marked EST are engineering estimates: collect data for these first. Vertical line = baseline P95.">
          {metrics.loading && <Loading label="Loading" />}
          {tornado.length > 0 && <Tornado rows={tornado.map((t) => ({ ...t, confidence: t.confidence ?? confOf.get(t.param) ?? "" }))} />}
        </Panel>
        <Panel title={metrics.data ? `Sobol: ${metrics.data.mc.sobol.indices[0].param} explains ${pct(metrics.data.mc.sobol.indices[0].ST)} of TAT variance (total order)` : "Sobol indices"}
               sub="baseline" foot={metrics.data ? `Saltelli N = ${metrics.data.mc.sobol.n_base}; sum of first-order S1 = ${f2(metrics.data.mc.sobol.sum_S1)} (the rest is interaction). ± = 95% bootstrap CI.` : ""}>
          {metrics.data && (
            <div style={{ maxHeight: 280, overflow: "auto" }}>
              <table className="t">
                <thead><tr><th>Input</th><th>Confidence</th><th className="r">S1</th><th className="r">ST</th></tr></thead>
                <tbody>
                  {metrics.data.mc.sobol.indices.slice().sort((a, b) => b.ST - a.ST).slice(0, 12).map((s) => (
                    <tr key={s.param}>
                      <td className="mono">{s.param}</td>
                      <td>{confOf.get(s.param) === "engineering_estimate" ? <span className="chip risk">ESTIMATE</span> : <span className="chip neutral">{(confOf.get(s.param) ?? "").toUpperCase()}</span>}</td>
                      <td className="r num">{f2(s.S1)} <span className="faint">±{f2(s.S1_conf)}</span></td>
                      <td className="r num">{f2(s.ST)} <span className="faint">±{f2(s.ST_conf)}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>
    </div>
  );
}
