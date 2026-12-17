import { useMemo, useState } from "react";
import { api, type SimEvent } from "../api";
import { BankGantt, KneeCurve, type Flight } from "../charts/BankGantt";
import { f1, hhmm, pct, RES_LABEL } from "../format";
import { ErrorState, Loading, Panel, Seg, Stats, Stepper, useAsync } from "../ui";

type Res = "belt_loader" | "catering_truck" | "fuel_bowser" | "cleaning_crew";
const RES: Res[] = ["belt_loader", "catering_truck", "fuel_bowser", "cleaning_crew"];
interface Cmp { mean_a: number; mean_b: number; saved: number; saved_ci95: [number, number]; pct: number }
interface Bank {
  schedule: Flight[]; pools: Record<Res, number>;
  logs: Record<string, SimEvent[]>;
  per_turn: Record<string, { delay_mean: number[]; p_late: number[] }>;
  sizing: Record<Res, { points: { units: number; fcfs_delay: number; opt_delay: number; fcfs_delayed15: number; opt_delayed15: number; opt_policy: string }[]; knee_units: number }>;
  summary: { chosen_policy: string; cp_status: string; cp_objective: number; replications: number; selection_rule: string;
    deterministic: Record<string, { total_delay: number; delayed: number }>;
    comparison_vs_fcfs: Record<string, { total_delay: Cmp; delayed15: Cmp }> };
}
interface Custom {
  pools: Record<Res, number>; policy: string; schedule: Flight[]; nominal_total_delay: Record<string, number>; cp_solve_s: number; seconds: number;
  logs: { fcfs: SimEvent[]; optimised: SimEvent[] };
  stochastic: { replications: number; fcfs_total_delay_mean: number; optimised_total_delay_mean: number; comparison: Cmp;
    per_turn: { fcfs: number[]; optimised: number[] }; delayed15: { fcfs: number; optimised: number } };
}

const POLICY: Record<string, string> = { plan: "CP-SAT plan", priority: "CP-SAT priority", fcfs: "FCFS" };
const status = (d: number) => d < 5 ? <span className="chip ok">ON TIME</span> : d < 15 ? <span className="chip risk">AT RISK</span> : <span className="chip late">LATE 15+</span>;

export function StationBank() {
  const bank = useAsync(() => api.get<Bank>("/bank"), []);
  const [mode, setMode] = useState<"fcfs" | "opt">("opt");
  const [hl, setHl] = useState<number | null>(null);
  const [pools, setPools] = useState<Record<Res, number> | null>(null);
  const [custom, setCustom] = useState<Custom | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const b = bank.data;
  const P = pools ?? b?.pools ?? null;
  const dirty = !!(b && P && RES.some((r) => P[r] !== (custom?.pools ?? b.pools)[r]));

  const view = useMemo(() => {
    if (!b) return null;
    if (custom) {
      const s = custom.stochastic;
      return { schedule: custom.schedule, policy: custom.policy, log: mode === "fcfs" ? custom.logs.fcfs : custom.logs.optimised,
        fcfsMean: s.fcfs_total_delay_mean, optMean: s.optimised_total_delay_mean, cmp: s.comparison, reps: s.replications,
        perF: s.per_turn.fcfs, perO: s.per_turn.optimised, d15: s.delayed15, label: "re-optimised" };
    }
    const pol = b.summary.chosen_policy, c = b.summary.comparison_vs_fcfs[pol];
    return { schedule: b.schedule, policy: pol, log: b.logs[mode === "fcfs" ? "fcfs" : pol],
      fcfsMean: c.total_delay.mean_a, optMean: c.total_delay.mean_b, cmp: c.total_delay, reps: b.summary.replications,
      perF: b.per_turn.fcfs.delay_mean, perO: b.per_turn[pol].delay_mean, d15: { fcfs: c.delayed15.mean_a, optimised: c.delayed15.mean_b }, label: "precomputed" };
  }, [b, custom, mode]);

  const rerun = async () => {
    if (!P) return;
    setBusy(true); setErr(null);
    try { setCustom(await api.post<Custom>("/optimize/bank", { pools: P, det_time: 5, replications: 100 })); } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };

  if (bank.loading) return <div className="screen"><Loading label="Loading station bank" /></div>;
  if (bank.error || !b || !view || !P) return <div className="screen"><ErrorState error={bank.error ?? "no data"} retry={bank.reload} /></div>;

  const nomDelay = (log: SimEvent[]) => view.schedule.map((f, i) => Math.max(0, (log.find((e) => e.turn === i && e.task === "OFF_BLOCKS")?.end ?? f.std) - f.std));
  const nom = nomDelay(view.log);
  const diffs = view.schedule.map((f, i) => ({ f: f.flight, d: view.perO[i] - view.perF[i] }));
  const best = diffs.reduce((a, c) => (c.d < a.d ? c : a)), worst = diffs.reduce((a, c) => (c.d > a.d ? c : a));
  const sig = view.cmp.saved_ci95[0] > 0;

  return (
    <div className="screen">
      <div className="screen-head">
        <h1>Station bank</h1>
        <p>12 A321neo turns arriving inside {f1(b.schedule[b.schedule.length - 1].sta - b.schedule[0].sta)} min, sharing one pool of belt loaders, catering trucks, bowsers and cleaning crews. Clock is illustrative (bank starts 06:00).</p>
      </div>
      <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "stretch" }}>
        <Stats items={[
          { l: "FCFS delay / bank", v: f1(view.fcfsMean), unit: "min" },
          { l: `${POLICY[view.policy]} delay`, v: f1(view.optMean), unit: "min" },
          { l: "Saved (95% CI)", v: <>{f1(view.cmp.saved)}<small>{f1(view.cmp.saved_ci95[0])}–{f1(view.cmp.saved_ci95[1])}</small></>, unit: "" },
          { l: "Flights 15+ late", v: <>{f1(view.d15.fcfs)}→{f1(view.d15.optimised)}</> },
        ]} />
        <div className="panel" style={{ padding: "6px 12px", display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
          {RES.map((r) => (
            <div key={r} className="field"><span className="lab">{RES_LABEL[r]}</span>
              <Stepper label={RES_LABEL[r]} value={P[r]} min={1} max={r === "belt_loader" ? 9 : 6} onChange={(v) => setPools({ ...P, [r]: v })} /></div>
          ))}
          <button className="btn primary" disabled={busy || !dirty} onClick={rerun}>{busy ? "Optimising…" : "Re-optimise"}</button>
          {custom && <button className="btn" onClick={() => { setCustom(null); setPools(null); }}>Reset</button>}
        </div>
      </div>
      {busy && <Panel title="Re-optimising the bank"><Loading label="CP-SAT (deterministic budget 5) + 100 stochastic replications, ~15 s" /></Panel>}
      {err && <Panel title="Optimisation failed"><ErrorState error={err} retry={rerun} /></Panel>}
      <Panel title={`Optimised dispatch ${sig ? "cuts" : "does not reliably cut"} total bank delay by ${f1(view.cmp.saved)} min (${f1(view.cmp.pct)}%) but redistributes it: ${best.f} ${best.d < 0 ? "−" : "+"}${f1(Math.abs(best.d))} min, ${worst.f} ${worst.d > 0 ? "+" : "−"}${f1(Math.abs(worst.d))} min`}
             sub={`${view.label}; nominal run shown`}
             right={<Seg value={mode} options={[{ v: "fcfs", l: "FCFS" }, { v: "opt", l: POLICY[view.policy] }]} onChange={setMode} />}
             foot={`Nominal (all durations at their mode) dispatch for the selected policy. Flight rows: outline = STA–STD slot, grey = on-blocks to off-blocks, magenta = delay past STD. Unit rows: hatched = travel between stands, light = setup/teardown, dark = work. Hover a bar to trace a flight. Policy chosen by: ${b.summary.selection_rule}.`}>
        <BankGantt schedule={view.schedule} events={view.log} highlight={hl} onFlight={setHl} />
      </Panel>
      <div className="grid2">
        <Panel title={`${view.schedule.filter((_, i) => view.perO[i] >= 15).length} of 12 flights still average 15+ min late after optimisation`} pad={false}
               foot={`Mean delay past STD over ${view.reps} stochastic replications (arrival jitter + task durations). Status uses the optimised mean: on time < 5 min, at risk 5–15, late ≥ 15 (the IATA delay-code threshold used in the KPIs).`}>
          <div style={{ overflowX: "auto" }}>
            <table className="t">
              <thead><tr><th>Flight</th><th className="r">STA</th><th className="r">STD</th><th className="r">Nominal delay</th><th className="r">FCFS mean</th><th className="r">Opt. mean</th><th className="r">Δ</th><th>Status</th></tr></thead>
              <tbody>
                {view.schedule.map((f, i) => (
                  <tr key={f.flight} onMouseEnter={() => setHl(i)} onMouseLeave={() => setHl(null)} style={{ background: hl === i ? "var(--bg-sunk)" : undefined }}>
                    <td className="num">{f.flight}</td><td className="r num">{hhmm(f.sta)}</td><td className="r num">{hhmm(f.std)}</td>
                    <td className="r num">{f1(nom[i])}</td><td className="r num">{f1(view.perF[i])}</td><td className="r num">{f1(view.perO[i])}</td>
                    <td className="r num" style={{ color: view.perO[i] - view.perF[i] > 0.5 ? "var(--late)" : undefined }}>{view.perO[i] - view.perF[i] > 0 ? "+" : "−"}{f1(Math.abs(view.perO[i] - view.perF[i]))}</td>
                    <td>{status(view.perO[i])}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
        <Panel title={`Belt loaders are the binding pool: the knee is ${b.sizing.belt_loader.knee_units}, the station runs ${b.pools.belt_loader}`}
               foot={`Mean total bank delay per extra unit (others held at the station pool), from scripts/run_optimize.py. Knee = first count after which one more unit removes < 10% of the remaining FCFS delay. Grey = FCFS, blue = optimised; boxed = current pool. Where blue sits above grey, the optimised plan did not beat FCFS under uncertainty at that size.`}>
          <div className="grid2" style={{ gap: 8 }}>
            {RES.map((r) => <KneeCurve key={r} title={RES_LABEL[r]} points={b.sizing[r].points} knee={b.sizing[r].knee_units} current={b.pools[r]} />)}
          </div>
          <table className="t" style={{ marginTop: 8 }}>
            <thead><tr><th>Pool</th><th className="r">Station</th><th className="r">Knee</th><th className="r">Delay at knee, FCFS</th></tr></thead>
            <tbody>{RES.map((r) => {
              const k = b.sizing[r].points.find((p) => p.units === b.sizing[r].knee_units);
              return <tr key={r}><td>{RES_LABEL[r]}</td><td className="r num">{b.pools[r]}</td><td className="r num">{b.sizing[r].knee_units}</td><td className="r num">{k ? f1(k.fcfs_delay) : "—"}</td></tr>;
            })}</tbody>
          </table>
        </Panel>
      </div>
      <span className="faint" style={{ fontSize: 11 }}>Nominal total delay — FCFS {f1(b.summary.deterministic.fcfs.total_delay)}, CP plan {f1(b.summary.deterministic.plan.total_delay)}, CP priority {f1(b.summary.deterministic.priority.total_delay)} min. Share of value from the plan: {pct(view.cmp.saved / Math.max(1e-9, view.fcfsMean), 1)} of FCFS delay.</span>
    </div>
  );
}
