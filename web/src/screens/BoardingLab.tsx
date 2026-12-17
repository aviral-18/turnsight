import * as d3 from "d3";
import { useEffect, useMemo, useState } from "react";
import { api, type Strategy } from "../api";
import { STRATEGY_LABEL, f1, mmss } from "../format";
import { ErrorState, Field, Loading, Panel, Seg, useAsync, useKey, usePlayhead, useWidth } from "../ui";

interface Pax { row: number; seat: string; bags: number; cells: number[]; stow_end: number; seated: number }
interface BoardRun { strategy: string; doors: number; pax: number; minutes: number; rows: number; split_row: number | null; traces: Record<string, Pax[]> }
interface Dist { mean: number; p5: number; p25: number; p50: number; p75: number; p95: number }
interface BoardingResults { results: Record<string, Dist>; calibrated_headway_s: number; reps_per_strategy: number; dual_door_reduction_pct?: unknown }

const SEATS = ["A", "B", "C", "D", "E", "F"];
const STRATS = Object.keys(STRATEGY_LABEL) as Strategy[];

/** Seat map at time t (seconds). Rows run left (row 1, door 1L) to right; seats A-C below the aisle, D-F above. */
function SeatMap({ run, t, label }: { run: BoardRun; t: number; label: string }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const rows = run.rows;
  const cw = w > 0 ? Math.min(22, (w - 40) / rows) : 10;
  const ch = Math.min(12, cw * 0.62);
  const H = ch * 7 + 26;
  const xr = (r: number) => 30 + (r - 1) * cw;
  const yS = (s: string) => {
    const i = SEATS.indexOf(s);
    return i < 3 ? 14 + (6 - i) * ch : 14 + (5 - i) * ch; // A at bottom, F at top, aisle in the middle
  };
  const aisleY = 14 + 3 * ch;
  const state = useMemo(() => {
    const seated = new Set<string>();
    const aisle: { x: number; stowing: boolean }[] = [];
    let queue = 0;
    for (const [door, list] of Object.entries(run.traces)) {
      for (const p of list) {
        if (t >= p.seated) { seated.add(`${p.row}${p.seat}`); continue; }
        if (t < p.cells[0]) { queue++; continue; }
        let k = 0;
        while (k + 1 < p.cells.length && p.cells[k + 1] <= t) k++;
        const cell = k + 1;
        const row = door === "1L" ? cell : rows - cell + 1;
        aisle.push({ x: xr(row) + cw / 2, stowing: k === p.cells.length - 1 && t >= p.cells[k] });
      }
    }
    return { seated, aisle, queue };
  }, [run, t, rows, cw]);
  const total = run.pax;
  const done = t >= run.minutes * 60;
  return (
    <div ref={ref}>
      <div style={{ display: "flex", gap: 12, alignItems: "baseline", marginBottom: 4 }}>
        <span style={{ fontWeight: 600 }}>{label}</span>
        <span className="num muted">{state.seated.size}/{total} seated</span>
        <span className="num faint">{state.queue} at door</span>
        <span className="num" style={{ marginLeft: "auto", fontWeight: 600 }}>{done ? `finished ${mmss(run.minutes)}` : mmss(t / 60)}</span>
      </div>
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label={`${label} seat map`}>
          <text x={4} y={aisleY + ch / 2 + 3} style={{ fontSize: 9 }}>1L</text>
          {run.doors === 2 && <text x={xr(rows) + cw + 2} y={aisleY + ch / 2 + 3} style={{ fontSize: 9 }}>4L</text>}
          {Array.from({ length: rows }, (_, i) => i + 1).map((r) => (
            <g key={r}>
              {SEATS.filter((s) => !(r === rows && (s === "C" || s === "D"))).map((s) => {
                const on = state.seated.has(`${r}${s}`);
                return <rect key={s} x={xr(r) + 1} y={yS(s) + 1} width={cw - 2} height={ch - 2} rx={1}
                             fill={on ? "var(--ink-2)" : "none"} stroke="var(--hair-strong)" strokeWidth={0.75} />;
              })}
              {(r % 5 === 0 || r === 1) && <text x={xr(r) + cw / 2} y={H - 2} textAnchor="middle" className="num" style={{ fontSize: 8.5 }}>{r}</text>}
            </g>
          ))}
          {run.split_row && <line x1={xr(run.split_row + 1)} x2={xr(run.split_row + 1)} y1={8} y2={H - 12} stroke="var(--accent)" strokeDasharray="2 2" />}
          {state.aisle.map((a, i) => (
            <circle key={i} cx={a.x} cy={aisleY + ch / 2} r={Math.min(4, cw / 2.6)} fill={a.stowing ? "var(--crit)" : "var(--accent)"} />
          ))}
        </svg>
      )}
    </div>
  );
}

function DistChart({ data, a, b, doors }: { data: Record<string, Dist>; a: string; b: string; doors: number }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const rows = STRATS.map((s) => ({ s, d: data[`${s}|${doors}`] })).filter((r) => r.d).sort((p, q) => p.d.p50 - q.d.p50);
  const x = d3.scaleLinear().domain([d3.min(rows, (r) => r.d.p5)! - 0.5, d3.max(rows, (r) => r.d.p95)! + 0.5]).nice().range([150, Math.max(200, w - 16)]);
  const H = rows.length * 26 + 28;
  return (
    <div ref={ref}>
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label="Boarding time distribution by strategy">
          {x.ticks(6).map((v) => <g key={v}><line className="gridline" x1={x(v)} x2={x(v)} y1={0} y2={H - 18} />
            <text className="num" x={x(v)} y={H - 4} textAnchor="middle">{v}</text></g>)}
          {rows.map((r, i) => {
            const y = i * 26 + 14;
            const on = r.s === a || r.s === b;
            const c = on ? "var(--accent)" : "var(--context)";
            return (
              <g key={r.s}>
                <text x={0} y={y + 4} style={{ fontSize: 11, fill: on ? "var(--ink)" : "var(--ink-2)", fontWeight: on ? 600 : 400 }}>{STRATEGY_LABEL[r.s]}</text>
                <line x1={x(r.d.p5)} x2={x(r.d.p95)} y1={y} y2={y} stroke={c} strokeWidth={1.5} />
                <line x1={x(r.d.p25)} x2={x(r.d.p75)} y1={y} y2={y} stroke={c} strokeWidth={6} />
                <circle cx={x(r.d.p50)} cy={y} r={4.5} fill="var(--bg-raise)" stroke={c} strokeWidth={2} />
                <text x={x(r.d.p95) + 6} y={y + 4} className="num" style={{ fontSize: 10 }}>{f1(r.d.p50)}</text>
              </g>
            );
          })}
        </svg>
      )}
    </div>
  );
}

export function BoardingLab() {
  const [a, setA] = useState<Strategy>("back_to_front");
  const [b, setB] = useState<Strategy>("steffen");
  const [doors, setDoors] = useState<1 | 2>(1);
  const [seed, setSeed] = useState(1);
  const [speed, setSpeed] = useState(60);
  const pax = 198;
  const ra = useAsync(() => api.post<BoardRun>("/boarding/simulate", { strategy: a, doors, pax, seed }), [a, doors, seed]);
  const rb = useAsync(() => api.post<BoardRun>("/boarding/simulate", { strategy: b, doors, pax, seed }), [b, doors, seed]);
  const res = useAsync(() => api.get<BoardingResults>("/boarding/results"), []);
  const maxS = Math.max(ra.data?.minutes ?? 0, rb.data?.minutes ?? 0) * 60;
  const [t, playing, setPlaying, setT] = usePlayhead(maxS || 1, speed);
  useEffect(() => { setT(0); setPlaying(false); }, [ra.data, rb.data]); // eslint-disable-line react-hooks/exhaustive-deps
  useKey((e) => {
    if (e.code === "Space") { e.preventDefault(); setPlaying(!playing); }
    if (e.key === "ArrowRight") setT(Math.min(maxS, t + 30));
    if (e.key === "ArrowLeft") setT(Math.max(0, t - 30));
  }, [playing, t, maxS]);

  const d = res.data?.results;
  const fa = d?.[`${a}|${doors}`], fb = d?.[`${b}|${doors}`];
  const ranked = d ? STRATS.map((s) => [s, d[`${s}|${doors}`]?.p50] as const).filter((x) => x[1] !== undefined).sort((p, q) => p[1]! - q[1]!) : [];
  const winner = ra.data && rb.data ? (ra.data.minutes <= rb.data.minutes ? a : b) : null;

  return (
    <div className="screen">
      <div className="screen-head">
        <h1>Boarding Lab</h1>
        <p>Agent model of the 220-seat cabin: passengers walk the aisle without overtaking, stow bags, and wait for seat interference. Same passengers, same seed, two strategies.</p>
      </div>
      <div className="panel" style={{ display: "flex", gap: 16, alignItems: "end", padding: "8px 12px", flexWrap: "wrap" }}>
        <Field label="Strategy A"><select value={a} onChange={(e) => setA(e.target.value as Strategy)}>{STRATS.map((s) => <option key={s} value={s}>{STRATEGY_LABEL[s]}</option>)}</select></Field>
        <Field label="Strategy B"><select value={b} onChange={(e) => setB(e.target.value as Strategy)}>{STRATS.map((s) => <option key={s} value={s}>{STRATEGY_LABEL[s]}</option>)}</select></Field>
        <Field label="Doors"><Seg value={doors} options={[{ v: 1, l: "1L" }, { v: 2, l: "1L + 4L" }]} onChange={setDoors} /></Field>
        <Field label="Seed"><input type="number" value={seed} min={0} onChange={(e) => setSeed(Number(e.target.value))} /></Field>
        <Field label="Speed"><Seg value={speed} options={[{ v: 20, l: "×20" }, { v: 60, l: "×60" }, { v: 180, l: "×180" }]} onChange={setSpeed} /></Field>
        <button className="btn primary" onClick={() => setPlaying(!playing)}>{playing ? "Pause" : "Race"} <kbd>space</kbd></button>
        <span className="faint" style={{ fontSize: 11 }}>{pax} passengers (90% load) · blue = walking · orange = stowing bags</span>
      </div>
      <Panel title={ra.data && rb.data ? `${STRATEGY_LABEL[winner!]} finishes first in this run: ${mmss(Math.min(ra.data.minutes, rb.data.minutes))} vs ${mmss(Math.max(ra.data.minutes, rb.data.minutes))}` : "Race"}
             foot={`Source: turnsight/boarding.py, one replication (seed ${seed}); door headway ${res.data?.calibrated_headway_s ?? "…"} s calibrated so random boarding = Airbus AC 12 pax/min.`}>
        {(ra.loading || rb.loading) && <Loading label="Boarding" />}
        {(ra.error || rb.error) && <ErrorState error={(ra.error || rb.error)!} retry={() => { ra.reload(); rb.reload(); }} />}
        {ra.data && rb.data && (
          <div style={{ display: "grid", gap: 16 }}>
            <SeatMap run={ra.data} t={t} label={`A · ${STRATEGY_LABEL[a]}`} />
            <SeatMap run={rb.data} t={t} label={`B · ${STRATEGY_LABEL[b]}`} />
          </div>
        )}
      </Panel>
      <Panel title={ranked.length ? `${STRATEGY_LABEL[ranked[0][0]]} is fastest at ${doors === 1 ? "one door" : "two doors"}: median ${f1(ranked[0][1]!)} min vs ${f1(ranked[ranked.length - 1][1]!)} for ${STRATEGY_LABEL[ranked[ranked.length - 1][0]].toLowerCase()}` : "Boarding time distribution"}
             sub={fa && fb ? `A ${f1(fa.p50)} · B ${f1(fb.p50)} min median` : undefined}
             foot={`Dot = median, thick bar = P25–P75, line = P5–P95. ${res.data?.reps_per_strategy ?? "…"} replications per strategy, load factor sampled. Source: reports/metrics.json → boarding.`}>
        {res.loading && <Loading label="Loading distributions" />}
        {res.error && <ErrorState error={res.error} retry={res.reload} />}
        {d && <DistChart data={d} a={a} b={b} doors={doors} />}
      </Panel>
    </div>
  );
}
