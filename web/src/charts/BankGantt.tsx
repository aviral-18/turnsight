import * as d3 from "d3";
import { useState } from "react";
import type { SimEvent } from "../api";
import { f1, hhmm, RES_LABEL, short } from "../format";
import { useWidth } from "../ui";

export interface Flight { flight: string; sta: number; std: number; stand: number; pax: number }

const ROW = 14, GAP = 4, LEFT = 112;
const SHARED = ["belt_loader", "catering_truck", "fuel_bowser", "cleaning_crew"];

/** Station bank: one row per flight (scheduled window vs actual on/off blocks) and one row per shared ground unit. */
export function BankGantt({ schedule, events, highlight, onFlight }: { schedule: Flight[]; events: SimEvent[]; highlight: number | null; onFlight: (i: number | null) => void }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<{ x: number; y: number; text: string } | null>(null);
  const units = Array.from(new Set(events.filter((e) => e.unit && SHARED.includes(e.unit.split("#")[0])).map((e) => e.unit!)))
    .sort((a, b) => SHARED.indexOf(a.split("#")[0]) - SHARED.indexOf(b.split("#")[0]) || a.localeCompare(b, undefined, { numeric: true }));
  const off = new Map(events.filter((e) => e.task === "OFF_BLOCKS").map((e) => [e.turn, e.end]));
  const on = new Map(events.filter((e) => e.task === "ON_BLOCKS").map((e) => [e.turn, e.start]));
  const t1 = Math.max(d3.max(events, (e) => e.end) ?? 100, d3.max(schedule, (f) => f.std) ?? 100);
  const x = d3.scaleLinear().domain([0, Math.ceil(t1 / 10) * 10]).range([LEFT, Math.max(LEFT + 100, w - 8)]);
  const fTop = 18, uTop = fTop + schedule.length * (ROW + GAP) + 22;
  const H = uTop + units.length * (ROW + GAP) + 24;
  const ticks = d3.range(0, x.domain()[1] + 1, 10);
  let lastRes = "";

  return (
    <div ref={ref} style={{ position: "relative" }}>
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label="Station bank Gantt" onMouseLeave={() => { setHover(null); onFlight(null); }}>
          <defs>
            <pattern id="bhatch" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <line x1="0" y1="0" x2="0" y2="4" stroke="var(--ink-3)" strokeWidth="1" />
            </pattern>
          </defs>
          {ticks.map((v) => <g key={v}><line className="gridline" x1={x(v)} x2={x(v)} y1={12} y2={H - 18} />
            <text className="num" x={x(v)} y={H - 4} textAnchor={v === ticks[ticks.length - 1] ? "end" : "middle"}>{hhmm(v)}</text></g>)}
          <text className="cap" x={0} y={12} style={{ fontSize: 9.5, letterSpacing: "0.06em" }}>FLIGHTS</text>
          {schedule.map((f, i) => {
            const y = fTop + i * (ROW + GAP), ob = off.get(i) ?? f.std, a = on.get(i) ?? f.sta;
            const late = ob - f.std, dim = highlight !== null && highlight !== i;
            return (
              <g key={f.flight} opacity={dim ? 0.35 : 1} onMouseEnter={() => onFlight(i)}>
                <text x={0} y={y + 11} className="num" style={{ fontSize: 10.5, fill: "var(--ink)" }}>{f.flight}</text>
                <text x={44} y={y + 11} className="num" style={{ fontSize: 9.5 }}>S{f.stand} · {f.pax}</text>
                <rect x={x(f.sta)} y={y + 1} width={x(f.std) - x(f.sta)} height={ROW - 2} fill="none" stroke="var(--hair-strong)" rx={1} />
                <rect x={x(a)} y={y + 4} width={Math.max(1, x(Math.min(ob, f.std)) - x(a))} height={ROW - 8} fill="var(--ink-2)" rx={1} />
                {late > 0.05 && <rect x={x(f.std)} y={y + 2} width={x(ob) - x(f.std)} height={ROW - 4} fill="var(--late)" rx={1} />}
                <line x1={x(f.std)} x2={x(f.std)} y1={y - 1} y2={y + ROW + 1} stroke="var(--ink)" />
                {late > 0.05 && <text x={x(ob) + 4} y={y + 11} className="num" style={{ fontSize: 9.5, fill: "var(--late)", fontWeight: 600 }}>+{f1(late)}</text>}
              </g>
            );
          })}
          <text className="cap" x={0} y={uTop - 6} style={{ fontSize: 9.5, letterSpacing: "0.06em" }}>SHARED UNITS</text>
          {units.map((u, j) => {
            const y = uTop + j * (ROW + GAP), res = u.split("#")[0];
            const head = res !== lastRes; lastRes = res;
            return (
              <g key={u}>
                {head && j > 0 && <line x1={0} x2={w} y1={y - GAP / 2} y2={y - GAP / 2} stroke="var(--hair-strong)" />}
                <text x={0} y={y + 11} style={{ fontSize: 10 }}>{RES_LABEL[res] ?? res} {u.split("#")[1]}</text>
                {events.filter((e) => e.unit === u && e.end > e.start).map((e, k) => {
                  const dim = highlight !== null && highlight !== e.turn;
                  const fill = e.phase === "travel" ? "url(#bhatch)" : e.phase === "work" ? (highlight === e.turn ? "var(--accent)" : "var(--ink-2)") : "var(--context)";
                  return <rect key={k} x={x(e.start)} y={y + (e.phase === "work" ? 1 : 4)} width={Math.max(0.8, x(e.end) - x(e.start))}
                               height={e.phase === "work" ? ROW - 2 : ROW - 8} fill={fill} opacity={dim ? 0.3 : 1}
                               onMouseEnter={(ev) => { onFlight(e.turn); setHover({ x: ev.nativeEvent.offsetX, y, text: `${schedule[e.turn]?.flight} ${short(e.task)} ${e.phase} ${hhmm(e.start)}–${hhmm(e.end)}` }); }} />;
                })}
              </g>
            );
          })}
        </svg>
      )}
      {hover && <div className="mono" style={{ position: "absolute", left: Math.min(hover.x + 8, w - 260), top: hover.y - 22, fontSize: 11, background: "var(--bg-raise)", border: "1px solid var(--hair-strong)", padding: "1px 6px", pointerEvents: "none", whiteSpace: "nowrap" }}>{hover.text}</div>}
    </div>
  );
}

/** Small-multiple knee curve: mean bank delay vs unit count, FCFS (ink) and optimised (accent). */
export function KneeCurve({ title, points, knee, current }: { title: string; points: { units: number; fcfs_delay: number; opt_delay: number }[]; knee: number; current: number }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const H = 150, M = { l: 40, r: 10, t: 22, b: 24 };
  const x = d3.scaleLinear().domain(d3.extent(points, (p) => p.units) as [number, number]).range([M.l, Math.max(M.l + 60, w - M.r)]);
  const y = d3.scaleLinear().domain([0, d3.max(points, (p) => Math.max(p.fcfs_delay, p.opt_delay))!]).nice().range([H - M.b, M.t]);
  const ln = (k: "fcfs_delay" | "opt_delay") => d3.line<typeof points[0]>().x((p) => x(p.units)).y((p) => y(p[k]))(points) ?? "";
  return (
    <div ref={ref}>
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label={`${title} sizing curve`}>
          <text x={0} y={11} style={{ fontSize: 10.5, fill: "var(--ink)", fontWeight: 600, letterSpacing: "0.04em" }}>{title}</text>
          {y.ticks(3).map((v) => <g key={v}><line className="gridline" x1={M.l} x2={w - M.r} y1={y(v)} y2={y(v)} />
            <text className="num" x={M.l - 4} y={y(v) + 3} textAnchor="end">{v}</text></g>)}
          {points.map((p) => <text key={p.units} className="num" x={x(p.units)} y={H - 8} textAnchor="middle" style={{ fontWeight: p.units === current ? 600 : 400, fill: p.units === current ? "var(--ink)" : undefined }}>{p.units}</text>)}
          <line x1={x(knee)} x2={x(knee)} y1={M.t} y2={H - M.b} stroke="var(--ink)" strokeDasharray="2 2" />
          <text x={x(knee) + 3} y={M.t + 8} className="num" style={{ fontSize: 9.5, fill: "var(--ink)" }}>knee {knee}</text>
          <path d={ln("fcfs_delay")} fill="none" stroke="var(--ink-2)" strokeWidth={2} />
          <path d={ln("opt_delay")} fill="none" stroke="var(--accent)" strokeWidth={2} />
          {points.map((p) => <g key={p.units}>
            <circle cx={x(p.units)} cy={y(p.fcfs_delay)} r={2.5} fill="var(--ink-2)"><title>{p.units} units, FCFS {f1(p.fcfs_delay)} min</title></circle>
            <circle cx={x(p.units)} cy={y(p.opt_delay)} r={2.5} fill="var(--accent)"><title>{p.units} units, optimised {f1(p.opt_delay)} min</title></circle>
          </g>)}
          {current >= x.domain()[0] && current <= x.domain()[1] && <rect x={x(current) - 6} y={H - 19} width={12} height={14} fill="none" stroke="var(--ink)" rx={1} />}
        </svg>
      )}
    </div>
  );
}
