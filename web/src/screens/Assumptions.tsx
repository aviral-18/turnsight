import { Fragment, useMemo, useState } from "react";
import { api } from "../api";
import { f1, f2 } from "../format";
import { ErrorState, Loading, Panel, Seg, Stats, useAsync } from "../ui";

interface Dist { type: string; [k: string]: unknown }
interface Row {
  name: string; value: unknown; distribution: Dist; unit: string; source: string; confidence: string; group: string;
  description: string; in_sensitivity: boolean; sensitivity_scope: string | null;
  tornado_rank: number | null; tornado_swing_p95_min: number | null; sobol_ST: number | null;
}
interface Out { count: number; totals_by_confidence: Record<string, number>; groups: string[]; assumptions: Row[] }

const CONF: Record<string, { l: string; c: string }> = {
  sourced: { l: "SOURCED", c: "ok" }, derived: { l: "DERIVED", c: "accent" }, engineering_estimate: { l: "ESTIMATE", c: "risk" },
};

function fmtVal(v: unknown): string {
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : String(+v.toFixed(3));
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (Array.isArray(v)) return `[${v.map(fmtVal).join(", ")}]`;
  if (v && typeof v === "object") return Object.entries(v).map(([k, x]) => `${k}: ${fmtVal(x)}`).join(", ");
  return String(v);
}
function fmtDist(d: Dist): string {
  const { type, ...rest } = d;
  if (type === "fixed") return "fixed";
  const args = Object.entries(rest).map(([k, v]) => `${k}=${fmtVal(v)}`).join(" ");
  return `${type}${args ? " " + args : ""}`;
}

export function Assumptions() {
  const all = useAsync(() => api.get<Out>("/assumptions"), []);
  const [q, setQ] = useState("");
  const [conf, setConf] = useState("all");
  const [group, setGroup] = useState("all");
  const [sens, setSens] = useState(false);
  const [sort, setSort] = useState<"group" | "impact">("group");
  const [open, setOpen] = useState<string | null>(null);

  const rows = useMemo(() => {
    const d = all.data?.assumptions ?? [];
    const t = q.trim().toLowerCase();
    const r = d.filter((a) => (conf === "all" || a.confidence === conf) && (group === "all" || a.group === group) && (!sens || a.in_sensitivity)
      && (!t || `${a.name} ${a.description} ${a.source} ${a.unit}`.toLowerCase().includes(t)));
    return sort === "impact" ? r.slice().sort((a, b) => (b.tornado_swing_p95_min ?? -1) - (a.tornado_swing_p95_min ?? -1)) : r;
  }, [all.data, q, conf, group, sens, sort]);

  if (all.loading) return <div className="screen"><Loading label="Loading assumptions register" /></div>;
  if (all.error || !all.data) return <div className="screen"><ErrorState error={all.error ?? "no data"} retry={all.reload} /></div>;
  const tot = all.data.totals_by_confidence, n = all.data.count;
  const est = all.data.assumptions.filter((a) => a.confidence === "engineering_estimate");
  const estIn = est.filter((a) => a.in_sensitivity).length;
  const top = all.data.assumptions.filter((a) => a.tornado_rank).sort((a, b) => a.tornado_rank! - b.tornado_rank!)[0];

  return (
    <div className="screen">
      <div className="screen-head">
        <h1>Assumptions</h1>
        <p>Every parameter in the model, from config/assumptions.yaml. The same file generates docs/assumptions_register.md.</p>
      </div>
      <Stats items={[
        { l: "Parameters", v: n }, { l: "Sourced", v: tot.sourced ?? 0 }, { l: "Derived", v: tot.derived ?? 0 },
        { l: "Engineering estimate", v: tot.engineering_estimate ?? 0 },
        { l: "Estimates in sensitivity", v: `${estIn}/${est.length}`, title: "every engineering estimate that is uncertain is swept in the tornado/Sobol analysis" },
      ]} />
      <Panel title={top ? `${top.name} (${CONF[top.confidence]?.l.toLowerCase()}) moves P95 the most: ${f1(top.tornado_swing_p95_min ?? 0)} min across its range` : "Register"}
             sub={`${rows.length} of ${n} shown`}
             right={<>
               <input type="search" placeholder="Filter name, source, unit" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 200 }} aria-label="Filter assumptions" />
               <select value={group} onChange={(e) => setGroup(e.target.value)} aria-label="Group">
                 <option value="all">All groups</option>{all.data.groups.map((g) => <option key={g} value={g}>{g}</option>)}
               </select>
               <Seg value={conf} options={[{ v: "all", l: "All" }, { v: "sourced", l: "Sourced" }, { v: "derived", l: "Derived" }, { v: "engineering_estimate", l: "Estimate" }]} onChange={setConf} label="Confidence" />
               <label className="check"><input type="checkbox" checked={sens} onChange={(e) => setSens(e.target.checked)} />Used in sensitivity</label>
               <Seg value={sort} options={[{ v: "group", l: "By group" }, { v: "impact", l: "By P95 swing" }]} onChange={setSort} label="Sort" />
             </>}
             pad={false}
             foot="Confidence: SOURCED = read from the Airbus A321 Aircraft Characteristics (Rev Jul 01/26) or a cited reference; DERIVED = computed from sourced values; ESTIMATE = engineering estimate, swept in the sensitivity analysis. P95 swing = one-at-a-time tornado on the baseline; ST = Sobol total-order index. Click a row for the description.">
        {rows.length === 0 ? <div className="state"><span className="title">No parameters match</span>Clear the filters to see all {n}.</div> : (
          <div style={{ maxHeight: "calc(100vh - 260px)", overflow: "auto", borderBottom: "1px solid var(--hair-strong)" }}>
            <table className="t">
              <thead><tr><th>Parameter</th><th>Group</th><th className="r">Value</th><th>Unit</th><th>Distribution</th><th>Confidence</th><th>Used in sensitivity</th><th className="r">P95 swing</th><th className="r">Sobol ST</th><th>Source</th></tr></thead>
              <tbody>
                {rows.map((a) => (
                  <Fragment key={a.name}>
                    <tr onClick={() => setOpen(open === a.name ? null : a.name)} style={{ cursor: "pointer" }}>
                      <td className="mono" style={{ color: "var(--ink)" }}>{a.name}</td>
                      <td className="muted">{a.group}</td>
                      <td className="r num" style={{ maxWidth: 160, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={fmtVal(a.value)}>{fmtVal(a.value)}</td>
                      <td className="muted">{a.unit}</td>
                      <td className="mono" style={{ fontSize: 11, maxWidth: 220 }}>{fmtDist(a.distribution)}</td>
                      <td><span className={`chip ${CONF[a.confidence]?.c ?? "neutral"}`}>{CONF[a.confidence]?.l ?? a.confidence}</span></td>
                      <td>{a.in_sensitivity ? <span className="mono" style={{ fontSize: 11 }}>yes{a.tornado_rank ? ` · tornado #${a.tornado_rank}` : ""}</span> : <span className="faint">—</span>}</td>
                      <td className="r num">{a.tornado_swing_p95_min != null ? f1(a.tornado_swing_p95_min) : ""}</td>
                      <td className="r num">{a.sobol_ST != null ? f2(a.sobol_ST) : ""}</td>
                      <td className="muted" style={{ fontSize: 11, maxWidth: 360 }}>{a.source}</td>
                    </tr>
                    {open === a.name && (
                      <tr><td colSpan={10} style={{ background: "var(--bg-sunk)" }}>
                        <div style={{ display: "grid", gap: 2 }}><span>{a.description}</span>
                          {a.sensitivity_scope && <span className="faint">Sensitivity scope: {a.sensitivity_scope}</span>}</div>
                      </td></tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}
