import { Fragment, useEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { api, sse, type Scenario } from "../api";
import { short } from "../format";
import { useApp, type ScreenId } from "../ui";

interface TraceItem { id: string; tool: string; args: Record<string, unknown>; ok: boolean; ms: number; result?: unknown; error?: string }
interface Turn {
  q: string; answer: string; trace: TraceItem[]; calls: { name: string; args: unknown }[];
  status: "running" | "done" | "error"; final?: { status: string; refusal: string | null; provider: string; model: string;
    faithfulness: { ok: boolean; numbers_checked: number; unsupported: string[]; uncited: string[] } | null; timings: { total_ms: number } };
  error?: string;
}

const SUGGEST = [
  "What's the single cheapest change to cut P95 TAT?",
  "Why is boarding critical?",
  "If catering is 10 min late and we board through both doors at a remote stand, can we still make a 30-minute turn?",
  "Which assumptions drive the P95 the most?",
  "How many belt loaders do we need for the bank?",
  "Where does the bags per passenger assumption come from?",
];

const TARGET: Record<string, { screen: ScreenId; label: string }> = {
  run_scenario: { screen: "risk", label: "Open in Risk" }, get_critical_path: { screen: "studio", label: "Open in Turn Studio" },
  compare_scenarios: { screen: "compare", label: "Open in Compare" }, sensitivity: { screen: "risk", label: "Open tornado in Risk" },
  optimize_bank: { screen: "bank", label: "Open Station Bank" }, size_resources: { screen: "bank", label: "Open sizing curves" },
  explain_assumption: { screen: "assumptions", label: "Open Assumptions" },
};

/** Rebuild the UI scenario from a tool's `changes` argument (mirrors ScenarioChanges.to_scenario on the server). */
function applyChanges(base: Scenario, presets: Record<string, Scenario>, ch: Record<string, unknown> | undefined): Scenario {
  if (!ch) return base;
  const s: Scenario = { ...(ch.improvement && presets[ch.improvement as string] ? presets[ch.improvement as string] : base) };
  const rec = s as unknown as Record<string, unknown>;
  for (const k of ["stand", "doors", "boarding_strategy", "catering_trucks", "cleaning_crew_size", "belt_loaders", "fuel", "fuel_with_pax", "pax", "disruptions"])
    if (ch[k] !== undefined && ch[k] !== null) rec[k] = ch[k];
  const fd = { ...s.forced_delays };
  for (const k of ["catering", "bowser", "loadsheet", "bags"]) if (ch[`${k}_late_min`]) fd[k] = Number(ch[`${k}_late_min`]);
  s.forced_delays = fd;
  s.label = "COPILOT: " + Object.entries(ch).map(([k, v]) => `${k}=${v}`).join(", ");
  return s;
}

/** Answer text with [T#] citations as buttons and numbers in tabular mono. */
function Answer({ text, onCite }: { text: string; onCite: (id: string) => void }) {
  const parts = text.split(/(\[T\d+\])/g);
  return (
    <div className="msg-a">
      {parts.map((p, i) => {
        const m = p.match(/^\[(T\d+)\]$/);
        if (m) return <button key={i} className="cite" onClick={() => onCite(m[1])} title="Show the tool output this number came from">{m[1]}</button>;
        const bits = p.split(/(\d+(?:\.\d+)?%?)/g);
        return <Fragment key={i}>{bits.map((b, j) => (j % 2 ? <span key={j} className="n">{b}</span> : b))}</Fragment>;
      })}
    </div>
  );
}

export function Copilot({ open, onClose, inputRef }: { open: boolean; onClose: () => void; inputRef: RefObject<HTMLTextAreaElement | null> }) {
  const { baseline, setScenario, go, setHighlight } = useApp();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [hl, setHl] = useState<{ turn: number; id: string } | null>(null);
  const [presets, setPresets] = useState<Record<string, Scenario>>({});
  const abort = useRef<AbortController | null>(null);
  const logRef = useRef<HTMLDivElement>(null);
  const busy = turns.some((t) => t.status === "running");

  useEffect(() => {
    api.get<{ improvements: Record<string, { scenario: Scenario }> }>("/scenarios")
      .then((r) => setPresets(Object.fromEntries(Object.entries(r.improvements).map(([k, v]) => [k, v.scenario])))).catch(() => {});
  }, []);
  useEffect(() => { logRef.current?.scrollTo({ top: logRef.current.scrollHeight }); }, [turns]);

  const update = (i: number, f: (t: Turn) => Turn) => setTurns((ts) => ts.map((t, j) => (j === i ? f(t) : t)));

  const ask = async (q: string) => {
    if (!q.trim() || busy) return;
    const i = turns.length;
    setTurns((ts) => [...ts, { q, answer: "", trace: [], calls: [], status: "running" }]);
    setText("");
    abort.current = new AbortController();
    try {
      await sse("/copilot/chat", { message: q }, (ev, data) => {
        const d = JSON.parse(data);
        if (ev === "tool_call") update(i, (t) => ({ ...t, calls: [...t.calls, d] }));
        else if (ev === "tool_result") update(i, (t) => ({ ...t, trace: [...t.trace, d] }));
        else if (ev === "answer_delta") update(i, (t) => ({ ...t, answer: t.answer + d }));
        else if (ev === "done") update(i, (t) => ({ ...t, status: "done", final: d, trace: d.trace ?? t.trace }));
        else if (ev === "error") update(i, (t) => ({ ...t, status: "error", error: d.detail }));
      }, abort.current.signal);
      update(i, (t) => (t.status === "running" ? { ...t, status: "done" } : t));
    } catch (e) {
      update(i, (t) => ({ ...t, status: "error", error: (e as Error).name === "AbortError" ? "Stopped." : (e as Error).message }));
    }
  };

  const openIn = (item: TraceItem) => {
    const tgt = TARGET[item.tool];
    if (!tgt) return;
    const args = item.args as Record<string, unknown>;
    if (baseline && (item.tool === "run_scenario" || item.tool === "get_critical_path" || item.tool === "sensitivity"))
      setScenario(applyChanges(baseline, presets, args.changes as Record<string, unknown> | undefined));
    if (item.tool === "get_critical_path" && typeof args.task === "string") setHighlight(args.task);
    go(tgt.screen);
  };

  return (
    <aside className={`dock${open ? "" : " closed"}`} aria-label="Copilot" aria-hidden={!open}>
      <header>
        <h2>Copilot</h2>
        <span className="faint" style={{ fontSize: 11, whiteSpace: "nowrap" }}>tool-grounded</span>
        <span style={{ marginLeft: "auto", display: "flex", gap: 6, alignItems: "center" }}>
          {turns.length > 0 && <button className="btn" style={{ height: 22 }} onClick={() => setTurns([])} disabled={busy}>Clear</button>}
          <button className="btn" style={{ height: 22, whiteSpace: "nowrap" }} onClick={onClose} title="Close (c)">Close <kbd>c</kbd></button>
        </span>
      </header>
      <div className="log" ref={logRef}>
        {turns.length === 0 && (
          <div style={{ display: "grid", gap: 8 }}>
            <p className="muted" style={{ margin: 0, fontSize: 12 }}>
              Ask about the turn, a change, the bank or an assumption. Every number in an answer is checked against a cited tool output
              (<span className="mono">[T1]</span>) before it is shown; if the check fails the copilot falls back to a template built from the tool output.
            </p>
            <span className="cap">Try</span>
            <div className="suggest">{SUGGEST.map((s) => <button key={s} onClick={() => ask(s)}>{s}</button>)}</div>
          </div>
        )}
        {turns.map((t, i) => (
          <div key={i} style={{ display: "grid", gap: 6 }}>
            <div className="msg-q">{t.q}</div>
            {t.status === "running" && !t.answer && (
              <div className="faint mono" style={{ fontSize: 11 }} role="status">
                {t.calls.length ? `calling ${t.calls.map((c) => c.name).join(", ")}…` : "checking the question…"}
              </div>
            )}
            {t.answer && <Answer text={t.answer} onCite={(id) => setHl({ turn: i, id })} />}
            {t.status === "error" && <div className="state error" style={{ padding: 0 }}><span className="title">Copilot error</span><span className="mono">{t.error}</span></div>}
            {t.final && (
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                {t.final.refusal ? <span className="chip neutral">REFUSED · {t.final.refusal.replace("_", " ").toUpperCase()}</span>
                  : t.final.faithfulness?.ok ? <span className="chip ok" title="every number matches a cited tool output">VERIFIED · {t.final.faithfulness.numbers_checked} NUMBERS</span>
                  : <span className="chip risk">TEMPLATE FALLBACK</span>}
                {t.final.status === "fallback" && !t.final.refusal && <span className="chip risk">FALLBACK</span>}
                <span className="faint mono" style={{ fontSize: 10.5 }}>{t.final.provider}{t.final.model ? `/${t.final.model}` : ""} · {Math.round(t.final.timings?.total_ms ?? 0)} ms</span>
              </div>
            )}
            {t.trace.length > 0 && (
              <details className="trace" open={hl?.turn === i}>
                <summary><span className="cap" style={{ fontSize: 10 }}>Tool trace</span><span className="mono">{t.trace.map((x) => x.id).join(" ")}</span></summary>
                {t.trace.map((x) => (
                  <div key={x.id} className={`item${hl?.turn === i && hl.id === x.id ? " hl" : ""}`}>
                    <div style={{ display: "flex", gap: 6, alignItems: "baseline" }}>
                      <b className="mono">{x.id}</b><span className="mono">{x.tool}</span>
                      {!x.ok && <span className="chip late">ERROR</span>}
                      <span className="faint mono">{Math.round(x.ms)} ms</span>
                      {x.ok && TARGET[x.tool] && <button className="btn" style={{ height: 20, marginLeft: "auto", fontSize: 11 }} onClick={() => openIn(x)}>{TARGET[x.tool].label}</button>}
                    </div>
                    <pre>{argsLine(x.args)}</pre>
                    <pre>{JSON.stringify(x.ok ? x.result : x.error, null, 1)?.slice(0, 1800)}</pre>
                  </div>
                ))}
              </details>
            )}
          </div>
        ))}
      </div>
      <div className="composer">
        <textarea ref={inputRef} value={text} placeholder="Ask about the turnaround…  (Enter to send, / to focus)" aria-label="Ask the copilot"
                  onChange={(e) => setText(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(text); }
                    if (e.key === "Escape") (e.target as HTMLTextAreaElement).blur();
                  }} />
        <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
          <span className="faint" style={{ fontSize: 11 }}>Scenario outputs, not operational records.</span>
          <span style={{ marginLeft: "auto" }} />
          {busy ? <button className="btn" onClick={() => abort.current?.abort()}>Stop</button>
                : <button className="btn primary" disabled={!text.trim()} onClick={() => ask(text)}>Ask</button>}
        </div>
      </div>
    </aside>
  );
}

function argsLine(a: Record<string, unknown>): ReactNode {
  const s = JSON.stringify(a);
  return s === "{}" ? "(no arguments)" : s.replace(/"task":"(\w+)"/, (_m, t) => `"task":"${t}" (${short(t)})`);
}
