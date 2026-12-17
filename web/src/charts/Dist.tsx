import * as d3 from "d3";
import { useState } from "react";
import type { Hist } from "../api";
import { f1, pct } from "../format";
import { useWidth } from "../ui";

const M = { l: 44, r: 16, t: 20, b: 28 };

export function Histogram({ h, p50, p95, target, height = 200 }: { h: Hist; p50: number; p95: number; target: number; height?: number }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const x = d3.scaleLinear().domain([h.edges[0], h.edges[h.edges.length - 1]]).range([M.l, Math.max(M.l + 50, w - M.r)]);
  const total = d3.sum(h.counts);
  const y = d3.scaleLinear().domain([0, d3.max(h.counts)! / total]).nice().range([height - M.b, M.t]);
  return (
    <div ref={ref} style={{ position: "relative" }}>
      {w > 0 && (
        <svg width={w} height={height} role="img" aria-label="TAT histogram">
          {y.ticks(4).map((v) => <g key={v}><line className="gridline" x1={M.l} x2={w - M.r} y1={y(v)} y2={y(v)} />
            <text className="num" x={M.l - 6} y={y(v) + 3} textAnchor="end">{pct(v, 1)}</text></g>)}
          {h.counts.map((c, i) => {
            const x0 = x(h.edges[i]), x1 = x(h.edges[i + 1]);
            const late = h.edges[i] >= target;
            return <rect key={i} x={x0 + 1} y={y(c / total)} width={Math.max(0.5, x1 - x0 - 2)} height={y(0) - y(c / total)} rx={1}
                         fill={hover === i ? "var(--accent)" : late ? "var(--context)" : "var(--ink-2)"} opacity={late ? 0.7 : 1}
                         onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} />;
          })}
          {x.ticks(8).map((v) => <text key={v} className="num" x={x(v)} y={height - M.b + 14} textAnchor="middle">{v}</text>)}
          <text x={w - M.r} y={height - 2} textAnchor="end" style={{ fontSize: 10 }}>TAT, min</text>
          {[[p50, "P50"], [p95, "P95"]].map(([v, l]) => (
            <g key={l as string}>
              <line x1={x(v as number)} x2={x(v as number)} y1={M.t} y2={height - M.b} stroke="var(--ink)" strokeWidth={1} />
              <text x={x(v as number) + 3} y={M.t - 6} className="num" style={{ fill: "var(--ink)", fontWeight: 600 }}>{l} {f1(v as number)}</text>
            </g>
          ))}
          <line x1={x(target)} x2={x(target)} y1={M.t} y2={height - M.b} stroke="var(--accent)" strokeDasharray="3 2" />
          <text x={x(target) - 3} y={M.t - 6} textAnchor="end" className="num" style={{ fill: "var(--accent)" }}>target {target}</text>
        </svg>
      )}
      {hover !== null && (
        <div className="mono" style={{ position: "absolute", top: 0, right: 16, fontSize: 11, background: "var(--bg-raise)", border: "1px solid var(--hair)", padding: "2px 6px" }}>
          {f1(h.edges[hover])}–{f1(h.edges[hover + 1])} min: {pct(h.counts[hover] / total, 1)} of runs
        </div>
      )}
    </div>
  );
}

export interface CdfSeries { id: string; label: string; x: number[]; y: number[]; emphasis: "base" | "focus" | "context" }

/** Overlaid CDFs: baseline ink, focused series accent, the rest context grey; lines labelled at their P50. */
export function Cdf({ series, target, height = 240, onFocus }: { series: CdfSeries[]; target: number; height?: number; onFocus?: (id: string) => void }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const xs = series.flatMap((s) => s.x);
  const x = d3.scaleLinear().domain([d3.min(xs)!, d3.max(xs)!]).range([M.l, Math.max(M.l + 50, w - M.r - 120)]);
  const y = d3.scaleLinear().domain([0, 1]).range([height - M.b, M.t]);
  const line = d3.line<[number, number]>().x((d) => x(d[0])).y((d) => y(d[1]));
  const order = [...series].sort((a, b) => (a.emphasis === "focus" ? 1 : 0) - (b.emphasis === "focus" ? 1 : 0));
  const colour = (e: CdfSeries["emphasis"]) => e === "base" ? "var(--ink)" : e === "focus" ? "var(--accent)" : "var(--context)";
  return (
    <div ref={ref}>
      {w > 0 && (
        <svg width={w} height={height} role="img" aria-label="Cumulative distribution of TAT">
          {[0, 0.25, 0.5, 0.75, 0.95, 1].map((v) => <g key={v}><line className="gridline" x1={M.l} x2={x.range()[1]} y1={y(v)} y2={y(v)} />
            {v !== 0.95 && <text className="num" x={M.l - 6} y={y(v) + 3} textAnchor="end">{pct(v)}</text>}</g>)}
          {x.ticks(8).map((v) => <text key={v} className="num" x={x(v)} y={height - M.b + 14} textAnchor="middle">{v}</text>)}
          <line x1={x(target)} x2={x(target)} y1={M.t} y2={height - M.b} stroke="var(--accent)" strokeDasharray="3 2" opacity={0.6} />
          {order.map((s) => {
            const pts = s.x.map((v, i) => [v, s.y[i]] as [number, number]);
            const i50 = s.y.findIndex((v) => v >= 0.5);
            return (
              <g key={s.id} style={{ cursor: onFocus ? "pointer" : "default" }} onClick={() => onFocus?.(s.id)}>
                <path d={line(pts)!} fill="none" stroke={colour(s.emphasis)} strokeWidth={s.emphasis === "context" ? 1.25 : 2} />
                <path d={line(pts)!} fill="none" stroke="transparent" strokeWidth={10} />
                {i50 >= 0 && s.emphasis !== "context" && (
                  <text x={x.range()[1] + 6} y={y(0.5) + (s.emphasis === "base" ? -4 : 10)} style={{ fontSize: 10.5, fill: colour(s.emphasis), fontWeight: 600 }}>{s.label.slice(0, 22)}</text>
                )}
              </g>
            );
          })}
          <text x={x.range()[1]} y={height - 2} textAnchor="end" style={{ fontSize: 10 }}>TAT, min</text>
        </svg>
      )}
    </div>
  );
}

/** Horizontal bars; `mark` set gets the critical colour (meaning: on the modal critical path). */
export function HBars({ data, mark, fmt = (v: number) => pct(v), height }: { data: { k: string; label: string; v: number }[]; mark?: Set<string>; fmt?: (v: number) => string; height?: number }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const H = height ?? data.length * 18 + 8;
  const x = d3.scaleLinear().domain([0, Math.max(d3.max(data, (d) => d.v) ?? 1, 1e-9)]).range([120, Math.max(160, w - 56)]);
  return (
    <div ref={ref}>
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label="Bar chart">
          {data.map((d, i) => (
            <g key={d.k}>
              <text x={0} y={i * 18 + 13} style={{ fontSize: 10.5, fill: mark?.has(d.k) ? "var(--ink)" : "var(--ink-2)" }}>{d.label}</text>
              <rect x={x(0)} y={i * 18 + 4} width={Math.max(1, x(d.v) - x(0))} height={11} rx={1} fill={mark?.has(d.k) ? "var(--crit)" : "var(--context)"} />
              <text x={x(d.v) + 4} y={i * 18 + 13} className="num">{fmt(d.v)}</text>
            </g>
          ))}
        </svg>
      )}
    </div>
  );
}

export interface TornadoRow { param: string; confidence: string; low_value: number; high_value: number; p95_low: number; p95_high: number; base_p95: number; swing_p95: number }

/** Tornado of P95 TAT: bar from P95 at the input's low bound to P95 at its high bound. */
export function Tornado({ rows }: { rows: TornadoRow[] }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const H = rows.length * 20 + 40; const T = 16;
  const base = rows[0]?.base_p95 ?? 0;
  const lo = d3.min(rows, (r) => Math.min(r.p95_low, r.p95_high))!, hi = d3.max(rows, (r) => Math.max(r.p95_low, r.p95_high))!;
  const x = d3.scaleLinear().domain([lo - 0.3, hi + 0.3]).range([190, Math.max(240, w - 40)]);
  return (
    <div ref={ref}>
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label="Tornado chart of P95 TAT">
          {x.ticks(6).map((v) => <g key={v}><line className="gridline" x1={x(v)} x2={x(v)} y1={T} y2={H - 18} />
            <text className="num" x={x(v)} y={H - 4} textAnchor="middle">{v}</text></g>)}
          <line x1={x(base)} x2={x(base)} y1={T - 4} y2={H - 18} stroke="var(--ink)" />
          {rows.map((r, i) => {
            const a = Math.min(r.p95_low, r.p95_high), b = Math.max(r.p95_low, r.p95_high);
            const est = r.confidence === "engineering_estimate";
            return (
              <g key={r.param} transform={`translate(0,${T})`}>
                <text x={0} y={i * 20 + 14} style={{ fontSize: 10.5, fill: "var(--ink)" }} className="num">{r.param}</text>
                {est && <text x={182} y={i * 20 + 14} textAnchor="end" style={{ fontSize: 8.5, fill: "var(--risk)", fontWeight: 600 }}>EST</text>}
                <rect x={x(a)} y={i * 20 + 5} width={Math.max(1, x(b) - x(a))} height={12} rx={1} fill={est ? "var(--ink-2)" : "var(--context)"} />
                <text x={x(b) + 4} y={i * 20 + 14} className="num" style={{ fontSize: 9.5 }}>{f1(r.swing_p95)}</text>
              </g>
            );
          })}
          <text x={x(base) + 3} y={10} className="num" style={{ fontSize: 9.5, fill: "var(--ink)" }}>base P95 {f1(base)}</text>
        </svg>
      )}
    </div>
  );
}
