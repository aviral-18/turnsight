import { useMemo } from "react";
import type { SimEvent } from "../api";
import { short } from "../format";
import { useWidth } from "../ui";

/** Top-down A321neo on the stand, nose left. Geometry from the Airbus AC (fuselage 44.51 m, span 35.80 m,
 *  door/cargo-door stations from /layout). Equipment positions follow AC Fig 5-1-2 (open apron, bulk loading).
 *  The aircraft's left side (L doors, passenger side) faces the bottom of the drawing. */
interface Geo { fuselage_length_m: number; wingspan_m: number; door1_station_m: number; door4_station_m: number;
  fwd_cargo_door_station_m: number; aft_cargo_door_station_m: number; bulk_cargo_door_station_m: number }

const EQUIP: Record<string, { label: string; dx: number; side: -1 | 1; w: number; h: number }> = {
  // dx = metres along the fuselage from the nose; side -1 = left (bottom), +1 = right (top)
  "1L": { label: "PBB", dx: 0, side: -1, w: 3.2, h: 6 },
  "4L": { label: "STAIRS", dx: 0, side: -1, w: 2.6, h: 5 },
  "1R": { label: "CAT", dx: 0, side: 1, w: 3.0, h: 6.5 },
  "4R": { label: "CAT", dx: 0, side: 1, w: 3.0, h: 6.5 },
  fwd_hold: { label: "BL", dx: 0, side: 1, w: 2.0, h: 6.5 },
  aft_hold: { label: "BL", dx: 0, side: 1, w: 2.0, h: 6.5 },
  wing_R: { label: "FUEL", dx: 0, side: 1, w: 3.2, h: 7.5 },
  aft_L: { label: "WATER", dx: 0, side: -1, w: 2.6, h: 5.5 },
  tail: { label: "LAV", dx: 0, side: -1, w: 2.6, h: 5.5 },
  cabin: { label: "CLEAN", dx: 0, side: 0 as unknown as 1, w: 0, h: 0 },
};

export function Apron({ geo, events, t, stand, doors, highlight, onHover }:
  { geo: Geo | null; events: SimEvent[]; t: number; stand: string; doors: number; highlight: string | null; onHover: (t: string | null) => void }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const L = geo?.fuselage_length_m ?? 44.51;
  const S = geo?.wingspan_m ?? 35.8;
  const st: Record<string, number> = useMemo(() => ({
    "1L": geo?.door1_station_m ?? 5.02, "1R": geo?.door1_station_m ?? 5.02,
    "4L": geo?.door4_station_m ?? 36.58, "4R": geo?.door4_station_m ?? 36.58,
    fwd_hold: geo?.fwd_cargo_door_station_m ?? 8.16, aft_hold: geo?.aft_cargo_door_station_m ?? 29.62,
    wing_R: 17.5, aft_L: 34.0, tail: L - 2.5, cabin: 20,
  }), [geo, L]);
  const margin = 6;
  const sc = w > 0 ? (w - 2 * margin) / (L + 16) : 1; // px per metre
  const H = (S + 8) * sc;
  const cx = (m: number) => margin + (m + 8) * sc; // along fuselage
  const cy = (m: number) => H / 2 - m * sc; // lateral (+ = right side = up)
  const R = 1.98; // fuselage half-width (3.95 m)

  // what is happening at time t at each location
  const active = useMemo(() => {
    const m = new Map<string, SimEvent>();
    for (const e of events) {
      if (!e.location || e.phase === "milestone") continue;
      if (t >= e.start && t < e.end) m.set(e.location, e);
    }
    return m;
  }, [events, t]);
  const doorOpen = (loc: string) => events.some((e) => (e.task === "PAX_DOOR_1L" || e.task === "PAX_DOOR_4L") && e.location === loc && t >= e.start)
    && !events.some((e) => e.task === "DOORS_CLOSED" && t >= e.end);
  const board = events.find((e) => e.task === "BOARD" || e.task === "DEBOARD_1L");
  void board;

  return (
    <div ref={ref} style={{ width: "100%" }}>
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label="Top-down apron diagram synced to the Gantt playhead">
          {/* stand centreline */}
          <line x1={cx(-6)} x2={cx(L + 6)} y1={cy(0)} y2={cy(0)} stroke="var(--hair-strong)" strokeDasharray="6 4" />
          {/* wings */}
          <polygon fill="var(--bg-sunk)" stroke="var(--hair-strong)"
                   points={[[15, R], [22, S / 2], [24.6, S / 2], [24, R], [24, -R], [24.6, -S / 2], [22, -S / 2], [15, -R]].map(([a, b]) => `${cx(a)},${cy(b)}`).join(" ")} />
          {/* tailplane */}
          <polygon fill="var(--bg-sunk)" stroke="var(--hair-strong)"
                   points={[[L - 6.5, R * 0.6], [L - 3.5, 6.4], [L - 2.2, 6.4], [L - 2.6, 0], [L - 2.2, -6.4], [L - 3.5, -6.4], [L - 6.5, -R * 0.6]].map(([a, b]) => `${cx(a)},${cy(b)}`).join(" ")} />
          {/* fuselage */}
          <path fill="var(--bg-raise)" stroke="var(--ink-2)" strokeWidth={1}
                d={`M ${cx(0)} ${cy(0)} Q ${cx(0)} ${cy(R)} ${cx(4)} ${cy(R)} L ${cx(L - 7)} ${cy(R)} Q ${cx(L - 1)} ${cy(R * 0.5)} ${cx(L)} ${cy(0)}
                    Q ${cx(L - 1)} ${cy(-R * 0.5)} ${cx(L - 7)} ${cy(-R)} L ${cx(4)} ${cy(-R)} Q ${cx(0)} ${cy(-R)} ${cx(0)} ${cy(0)} Z`} />
          {/* engines */}
          {[-1, 1].map((s) => <rect key={s} x={cx(14)} y={cy(s * 6.4 + 1)} width={4.2 * sc} height={2 * sc} fill="var(--bg-sunk)" stroke="var(--hair-strong)" rx={sc} />)}
          {/* doors */}
          {(["1L", "4L", "1R", "4R"] as const).map((d) => {
            const side = d.endsWith("L") ? -1 : 1;
            const open = d.endsWith("L") ? doorOpen(d) : active.has(d);
            const used = d.endsWith("L") ? (d === "1L" || doors === 2) : true;
            return <rect key={d} x={cx(st[d]) - 0.5 * sc} y={side > 0 ? cy(R) - 1.5 : cy(-R) - 1.5} width={1.0 * sc} height={3}
                         fill={open ? "var(--accent)" : used ? "var(--ink-2)" : "var(--hair-strong)"} />;
          })}
          {/* cargo doors (right side) */}
          {(["fwd_hold", "aft_hold"] as const).map((d) => (
            <rect key={d} x={cx(st[d]) - 0.9 * sc} y={cy(R) - 1.5} width={1.8 * sc} height={3} fill={active.has(d) ? "var(--accent)" : "var(--hair-strong)"} />
          ))}
          {/* equipment at its station when engaged */}
          {Object.entries(EQUIP).filter(([loc]) => loc !== "cabin").map(([loc, eq]) => {
            const e = active.get(loc);
            if (!e) return null;
            const isPax = loc === "1L" || loc === "4L";
            const label = isPax && stand === "remote" ? "STAIRS" : eq.label;
            const along = st[loc];
            const yEdge = eq.side > 0 ? R + 0.6 : -R - 0.6;
            const off = loc === "wing_R" ? 4.5 : loc === "tail" ? 0 : 0;
            const x0 = cx(along) - (eq.w * sc) / 2;
            const y0 = eq.side > 0 ? cy(yEdge + eq.h + off) : cy(yEdge - off);
            const dashed = e.phase === "travel";
            const hl = highlight === e.task;
            return (
              <g key={loc} onMouseEnter={() => onHover(e.task)} onMouseLeave={() => onHover(null)}>
                <rect x={x0} y={y0} width={eq.w * sc} height={eq.h * sc} rx={2}
                      fill={e.phase === "work" ? "var(--ink-2)" : "var(--bg-raise)"} stroke={hl ? "var(--accent)" : "var(--ink-2)"}
                      strokeWidth={hl ? 2 : 1} strokeDasharray={dashed ? "3 2" : undefined} opacity={dashed ? 0.6 : 1} />
                <text x={x0 + (eq.w * sc) / 2} y={eq.side > 0 ? y0 - 4 : y0 + eq.h * sc + 11} textAnchor="middle"
                      style={{ fontSize: 9, fontWeight: 600, fill: "var(--ink)", letterSpacing: "0.04em" }}>{label}</text>
                <text x={x0 + (eq.w * sc) / 2} y={eq.side > 0 ? y0 - 14 : y0 + eq.h * sc + 21} textAnchor="middle"
                      style={{ fontSize: 8.5, fill: "var(--ink-3)" }}>{e.phase.toUpperCase()}</text>
              </g>
            );
          })}
          {/* cabin activity */}
          {(() => {
            const cab = events.filter((e) => (e.task === "CLEAN" || e.task.startsWith("DEBOARD") || e.task === "BOARD") && e.phase === "work" && t >= e.start && t < e.end);
            if (!cab.length) return null;
            return <text x={cx(L / 2 - 2)} y={cy(0) + 3} textAnchor="middle" style={{ fontSize: 9.5, fontWeight: 600, fill: "var(--accent)", letterSpacing: "0.06em" }}>
              {cab.map((e) => short(e.task)).join(" + ")}
            </text>;
          })()}
          <text x={cx(-7)} y={cy(-S / 2 - 2)} style={{ fontSize: 9, fill: "var(--ink-3)" }}>PASSENGER SIDE (L)</text>
          <text x={cx(-7)} y={cy(S / 2 + 1)} style={{ fontSize: 9, fill: "var(--ink-3)" }}>SERVICE SIDE (R)</text>
          <text x={cx(-7)} y={cy(0) + 3} style={{ fontSize: 9, fill: "var(--ink-3)" }}>NOSE</text>
          {/* scale bar */}
          <line x1={cx(L - 6)} x2={cx(L + 4)} y1={cy(-S / 2 - 2.5)} y2={cy(-S / 2 - 2.5)} stroke="var(--ink-2)" />
          <text x={cx(L - 1)} y={cy(-S / 2 - 2.5) - 3} textAnchor="middle" className="num" style={{ fontSize: 9 }}>10 m</text>
        </svg>
      )}
    </div>
  );
}
