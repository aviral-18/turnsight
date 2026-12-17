import * as d3 from "d3";
import { useMemo } from "react";
import type { SimEvent } from "../api";
import { mmss, short } from "../format";
import { useWidth } from "../ui";

const GROUPS: { name: string; tasks: string[] }[] = [
  { name: "PASSENGERS", tasks: ["PAX_DOOR_1L", "PAX_DOOR_4L", "DEBOARD_1L", "DEBOARD_4L", "BOARD", "LPS_HEADCOUNT", "DOORS_CLOSED"] },
  { name: "CABIN", tasks: ["CLEAN", "CAT_1R", "CAT_4R"] },
  { name: "SERVICES", tasks: ["CHOCKS_GPU", "FUEL", "WATER", "LAV"] },
  { name: "HOLDS", tasks: ["UNLOAD_FWD", "UNLOAD_AFT", "LOAD_FWD", "LOAD_AFT"] },
  { name: "DISPATCH", tasks: ["BAGS_READY", "LOADSHEET"] },
];
const ROW = 18;
const LEFT = 112;

interface Props {
  events: SimEvent[];
  critical: Set<string>;
  tat: number;
  t: number;
  highlight: string | null;
  onHover: (task: string | null) => void;
  onSeek: (t: number) => void;
}

/** Turn Gantt: one row per task, phases drawn travel (hatched) / setup+teardown (light) / work (solid).
 *  Critical-path work is the only coloured mark; everything else is context grey. */
export function Gantt({ events, critical, tat, t, highlight, onHover, onSeek }: Props) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const present = useMemo(() => new Set(events.map((e) => e.task)), [events]);
  const rows = useMemo(() => {
    const out: { kind: "group" | "task"; id: string }[] = [];
    for (const g of GROUPS) {
      const ts = g.tasks.filter((x) => present.has(x));
      if (!ts.length) continue;
      out.push({ kind: "group", id: g.name });
      ts.forEach((x) => out.push({ kind: "task", id: x }));
    }
    return out;
  }, [present]);
  const H = rows.length * ROW + 26;
  const x = d3.scaleLinear().domain([0, Math.max(tat, 1) * 1.02]).range([LEFT, Math.max(LEFT + 100, w - 12)]);
  const yOf = new Map(rows.map((r, i) => [r.id, i * ROW]));
  const ticks = x.ticks(Math.max(4, Math.floor(w / 90)));

  return (
    <div ref={ref} style={{ width: "100%" }}>
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label="Turnaround Gantt chart"
             onClick={(e) => { const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect(); const v = x.invert(e.clientX - r.left); if (v >= 0) onSeek(Math.min(v, tat)); }}>
          <defs>
            <pattern id="hatch" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <line x1="0" y1="0" x2="0" y2="4" stroke="var(--context)" strokeWidth="1.2" />
            </pattern>
          </defs>
          {ticks.map((v) => (
            <g key={v}>
              <line className="gridline" x1={x(v)} x2={x(v)} y1={0} y2={H - 20} />
              <text className="num" x={x(v)} y={H - 6} textAnchor="middle">{mmss(v)}</text>
            </g>
          ))}
          {rows.map((r) => {
            const y = yOf.get(r.id)!;
            if (r.kind === "group") {
              return <text key={r.id} x={0} y={y + 13} style={{ fontSize: 9.5, letterSpacing: "0.08em", fontWeight: 600, fill: "var(--ink-3)" }}>{r.id}</text>;
            }
            const hl = highlight === r.id;
            return (
              <g key={r.id} onMouseEnter={() => onHover(r.id)} onMouseLeave={() => onHover(null)} style={{ cursor: "default" }}>
                <rect x={0} y={y} width={w} height={ROW} fill={hl ? "var(--accent-soft)" : "transparent"} />
                <text x={8} y={y + 12.5} style={{ fontSize: 10.5, fill: critical.has(r.id) ? "var(--ink)" : "var(--ink-2)", fontWeight: critical.has(r.id) ? 600 : 400 }}>
                  {short(r.id)}
                </text>
              </g>
            );
          })}
          {events.filter((e) => e.phase !== "milestone" && yOf.has(e.task) && e.end > e.start).map((e, i) => {
            const y = yOf.get(e.task)! + 4;
            const crit = critical.has(e.task);
            const active = t >= e.start && t < e.end;
            const fill = e.phase === "travel" ? "url(#hatch)" : e.phase === "work"
              ? (e.task === "BAGS_READY" ? "var(--hair)" : crit ? "var(--crit)" : "var(--context)")
              : (crit ? "var(--crit-soft)" : "var(--hair)");
            return (
              <rect key={i} x={x(e.start)} y={y} width={Math.max(1, x(e.end) - x(e.start))} height={ROW - 8} rx={1}
                    fill={fill} stroke={active ? "var(--ink)" : "none"} strokeWidth={active ? 1 : 0}>
                <title>{`${short(e.task)} · ${e.phase} · ${mmss(e.start)}–${mmss(e.end)}${e.unit ? " · " + e.unit : ""}`}</title>
              </rect>
            );
          })}
          <line x1={x(tat)} x2={x(tat)} y1={0} y2={H - 20} stroke="var(--ink)" strokeDasharray="2 2" />
          <line x1={x(t)} x2={x(t)} y1={0} y2={H - 20} stroke="var(--accent)" strokeWidth={1.5} />
          <text className="num" x={x(t) + 4} y={10} style={{ fill: "var(--accent)", fontWeight: 600 }}>{mmss(t)}</text>
        </svg>
      )}
    </div>
  );
}

/** Resource strip: one row per equipment unit, with the job it serves. */
export function ResourceStrip({ events, tat, t }: { events: SimEvent[]; tat: number; t: number }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const units = useMemo(() => Array.from(new Set(events.filter((e) => e.unit).map((e) => e.unit!))).sort(), [events]);
  const H = units.length * 16 + 4;
  const x = d3.scaleLinear().domain([0, Math.max(tat, 1) * 1.02]).range([LEFT, Math.max(LEFT + 100, w - 12)]);
  return (
    <div ref={ref} style={{ width: "100%" }}>
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label="Equipment utilisation strip">
          {units.map((u, i) => (
            <g key={u}>
              <text x={8} y={i * 16 + 11} className="num" style={{ fontSize: 9.5 }}>{u.replace("_", " ").toUpperCase()}</text>
              <line x1={LEFT} x2={w - 12} y1={i * 16 + 15.5} y2={i * 16 + 15.5} className="gridline" />
            </g>
          ))}
          {events.filter((e) => e.unit && e.end > e.start).map((e, k) => {
            const i = units.indexOf(e.unit!);
            const active = t >= e.start && t < e.end;
            return (
              <g key={k}>
                <rect x={x(e.start)} y={i * 16 + 3} width={Math.max(1, x(e.end) - x(e.start))} height={10} rx={1}
                      fill={e.phase === "travel" ? "url(#hatch)" : e.phase === "work" ? "var(--ink-2)" : "var(--hair-strong)"}
                      opacity={active ? 1 : 0.75} />
                {e.phase === "work" && x(e.end) - x(e.start) > 44 && (
                  <text x={x(e.start) + 3} y={i * 16 + 11.5} style={{ fontSize: 8.5, fill: "var(--bg)" }}>{short(e.task)}</text>
                )}
              </g>
            );
          })}
          <line x1={x(t)} x2={x(t)} y1={0} y2={H} stroke="var(--accent)" strokeWidth={1.5} />
        </svg>
      )}
    </div>
  );
}
