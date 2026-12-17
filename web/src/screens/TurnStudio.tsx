import { useEffect, useMemo, useState } from "react";
import { api, type Scenario, type SimResult, type Strategy } from "../api";
import { Apron } from "../charts/Apron";
import { Gantt, ResourceStrip } from "../charts/Gantt";
import { STRATEGY_LABEL, f1, mmss, short } from "../format";
import { Empty, ErrorState, Field, Loading, Panel, Seg, Stats, Stepper, useApp, useAsync, useKey, usePlayhead } from "../ui";

interface Presets { baseline: Scenario; improvements: Record<string, { label: string; scenario: Scenario }>; validation: Record<string, Scenario> }

export function ScenarioControls({ s, set }: { s: Scenario; set: (s: Scenario) => void }) {
  const u = (k: Partial<Scenario>) => set({ ...s, ...k, label: "CUSTOM" });
  const fd = (key: string, v: number) => {
    const forced = { ...s.forced_delays };
    if (v > 0) forced[key] = v; else delete forced[key];
    u({ forced_delays: forced });
  };
  return (
    <div className="controls">
      <Field label="Stand"><Seg value={s.stand} options={[{ v: "contact", l: "Contact (PBB)" }, { v: "remote", l: "Remote" }]} onChange={(v) => u({ stand: v })} /></Field>
      <Field label="Pax doors"><Seg value={s.doors} options={[{ v: 1, l: "1L" }, { v: 2, l: "1L + 4L" }]} onChange={(v) => u({ doors: v })} /></Field>
      <Field label="Boarding strategy">
        <select value={s.boarding_strategy} onChange={(e) => u({ boarding_strategy: e.target.value as Strategy })}>
          {Object.entries(STRATEGY_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </Field>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
        <Field label="Belt loaders"><Stepper value={s.belt_loaders} min={1} max={4} onChange={(v) => u({ belt_loaders: v })} label="belt loaders" /></Field>
        <Field label="Catering trucks"><Stepper value={s.catering_trucks} min={1} max={2} onChange={(v) => u({ catering_trucks: v })} label="catering trucks" /></Field>
        <Field label="Cleaning crew"><Stepper value={s.cleaning_crew_size} min={1} max={10} onChange={(v) => u({ cleaning_crew_size: v })} label="cleaners" /></Field>
      </div>
      <label className="check"><input type="checkbox" checked={s.fuel_with_pax} disabled={!s.fuel} onChange={(e) => u({ fuel_with_pax: e.target.checked })} /> Fuel with passengers on board</label>
      <label className="check"><input type="checkbox" checked={s.disruptions} onChange={(e) => u({ disruptions: e.target.checked })} /> Random disruptions (Monte Carlo)</label>
      <Field label="Forced late arrival, min">
        <div style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "4px 8px", alignItems: "center" }}>
          {["catering", "bowser", "loadsheet", "bags"].map((k) => (
            <label key={k} style={{ display: "contents" }}>
              <span className="muted" style={{ fontSize: 12 }}>{k === "bags" ? "Outbound bags" : k[0].toUpperCase() + k.slice(1)}</span>
              <input type="number" min={0} max={120} step={1} value={s.forced_delays[k] ?? 0} onChange={(e) => fd(k, Number(e.target.value))} />
            </label>
          ))}
        </div>
      </Field>
    </div>
  );
}

export function TurnStudio({ geo }: { geo: Record<string, number> | null }) {
  const { scenario, setScenario, highlight, setHighlight } = useApp();
  const presets = useAsync(() => api.get<Presets>("/scenarios"), []);
  const [mode, setMode] = useState<"nominal" | "sampled">("nominal");
  const [seed, setSeed] = useState(1);
  const [hover, setHover] = useState<string | null>(null);
  const sim = useAsync(() => scenario ? api.post<SimResult>("/simulate", { scenario, deterministic: mode === "nominal", seed }) : Promise.resolve(null),
    [JSON.stringify(scenario), mode, seed]);
  const tat = sim.data?.tat_min ?? 45;
  const [t, playing, setPlaying, setT] = usePlayhead(tat, 2.0);
  useEffect(() => { setT(0); }, [sim.data, setT]);
  useKey((e) => {
    if (e.code === "Space") { e.preventDefault(); setPlaying(!playing); }
    if (e.key === "ArrowRight") setT(Math.min(tat, t + (e.shiftKey ? 5 : 0.5)));
    if (e.key === "ArrowLeft") setT(Math.max(0, t - (e.shiftKey ? 5 : 0.5)));
  }, [playing, t, tat]);

  const critical = useMemo(() => new Set(sim.data?.critical_path ?? []), [sim.data]);
  const focus = hover ?? highlight;
  const chain = sim.data?.critical_path.map(short).join(" → ");
  const activeNow = (sim.data?.events ?? []).filter((e) => e.phase === "work" && t >= e.start && t < e.end && e.task !== "BAGS_READY");

  if (!scenario) return <Loading label="Loading scenario" />;
  return (
    <div className="screen" style={{ gridTemplateColumns: "248px 1fr" }}>
      <div className="screen-head" style={{ gridColumn: "1 / -1" }}>
        <h1>Turn Studio</h1>
        <p>One A321neo turn, minute by minute. Change the set-up on the left; the Gantt, equipment strip and apron view stay in sync.</p>
      </div>
      <Panel title="Scenario" right={presets.data && (
        <select aria-label="Preset" value="" style={{ maxWidth: 120 }} onChange={(e) => {
          const v = e.target.value;
          if (v === "baseline") setScenario(presets.data!.baseline);
          else if (v.startsWith("imp:")) setScenario(presets.data!.improvements[v.slice(4)].scenario);
          else if (v.startsWith("val:")) setScenario(presets.data!.validation[v.slice(4)]);
        }}>
          <option value="" disabled>Preset…</option>
          <option value="baseline">LCC baseline</option>
          <optgroup label="Improvements">{Object.entries(presets.data.improvements).map(([k, v]) => <option key={k} value={`imp:${k}`}>{v.label}</option>)}</optgroup>
          <optgroup label="Airbus validation">{Object.keys(presets.data.validation).map((k) => <option key={k} value={`val:${k}`}>{k.replace(/_/g, " ")}</option>)}</optgroup>
        </select>)}>
        <ScenarioControls s={scenario} set={setScenario} />
      </Panel>

      <div style={{ display: "grid", gap: 12, minWidth: 0 }}>
        <div style={{ display: "flex", gap: 12, alignItems: "stretch", flexWrap: "wrap" }}>
          <Stats items={[
            { l: mode === "nominal" ? "TAT, nominal" : `TAT, run seed ${seed}`, v: sim.data ? mmss(sim.data.tat_min) : "—" },
            { l: "Pax", v: sim.data?.pax ?? "—" },
            { l: "Critical tasks", v: sim.data?.critical_path.length ?? "—" },
            { l: "Playhead", v: mmss(t) },
          ]} />
          <div className="panel" style={{ display: "flex", alignItems: "center", gap: 8, padding: "0 12px" }}>
            <Seg value={mode} options={[{ v: "nominal", l: "Nominal" }, { v: "sampled", l: "Sampled run" }]} onChange={setMode} />
            {mode === "sampled" && <><span className="cap">seed</span><input type="number" value={seed} min={0} onChange={(e) => setSeed(Number(e.target.value))} /></>}
            <button className="btn primary" onClick={() => setPlaying(!playing)} aria-label="Play or pause">{playing ? "Pause" : "Play"} <kbd>space</kbd></button>
            <span className="faint" style={{ fontSize: 11 }}><kbd>←</kbd> <kbd>→</kbd> 30 s · shift 5 min</span>
          </div>
        </div>

        <Panel title={sim.data ? `Critical path sets ${mmss(sim.data.tat_min)}: ${chain}` : "Turn Gantt"}
               sub={focus ? `${short(focus)} — assumptions: ${(sim.data?.assumptions_used[focus] ?? []).join(", ") || "none"}` : "Hover a row for its assumptions"}
               right={highlight && <button className="btn" style={{ height: 22 }} onClick={() => setHighlight(null)}>Clear highlight: {short(highlight)}</button>}
               foot={`Source: SimPy DES on the phase network (config/precedence.yaml); durations ${mode === "nominal" ? "at nominal values, disruptions off" : "sampled once, seed " + seed}. Hatched = travel, light = set-up/teardown, solid = work; orange = critical path.`}>
          {sim.loading && <Loading label="Simulating" />}
          {sim.error && <ErrorState error={sim.error} retry={sim.reload} />}
          {sim.data && <Gantt events={sim.data.events} critical={critical} tat={sim.data.tat_min} t={t} highlight={focus} onHover={setHover} onSeek={setT} />}
        </Panel>

        <div className="grid2">
          <Panel title={activeNow.length ? `At ${mmss(t)}: ${activeNow.map((e) => short(e.task)).join(", ")}` : `At ${mmss(t)}: no task in work`}
                 sub={scenario.stand === "remote" ? "Remote stand, stairs" : "Contact stand, PBB at 1L"}
                 foot="Top-down A321neo, nose left; geometry and service positions from the Airbus AC (Fig 5-1-2). Filled = working, outline = set-up, dashed = driving.">
            {sim.data ? <Apron geo={geo as never} events={sim.data.events} t={t} stand={scenario.stand} doors={scenario.doors} highlight={focus} onHover={setHover} />
              : <Empty title="No simulation yet" />}
          </Panel>
          <Panel title={sim.data ? `Equipment: belt loader busy ${f1(sim.data.resources.find((r) => r.resource === "belt_loader")?.busy_min ?? 0)} of ${f1(sim.data.tat_min)} min` : "Equipment"}
                 foot="Each row is one unit of ground support equipment; blocks are drive, set-up, service and removal.">
            {sim.data && <ResourceStrip events={sim.data.events} tat={sim.data.tat_min} t={t} />}
          </Panel>
        </div>
      </div>
    </div>
  );
}
