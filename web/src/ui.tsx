import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { Scenario } from "./api";

// ---------------------------------------------------------------- app context
export type ScreenId = "studio" | "boarding" | "risk" | "compare" | "bank" | "assumptions";
export interface AppCtxT {
  scenario: Scenario | null;
  setScenario: (s: Scenario) => void;
  baseline: Scenario | null;
  screen: ScreenId;
  go: (s: ScreenId) => void;
  highlight: string | null; // task id highlighted from the copilot / other screens
  setHighlight: (t: string | null) => void;
}
export const AppCtx = createContext<AppCtxT>(null as unknown as AppCtxT);
export const useApp = () => useContext(AppCtx);

// ---------------------------------------------------------------- hooks
export function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null);
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver((e) => setW(Math.floor(e[0].contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

/** Global key handler that ignores typing in inputs. */
export function useKey(handler: (e: KeyboardEvent) => void, deps: unknown[]) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
      handler(e);
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
}

/** Animation clock: returns [t, playing, setPlaying, setT]. */
export function usePlayhead(max: number, speed = 1.5): [number, boolean, (p: boolean) => void, (t: number) => void] {
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    if (!playing) return;
    let raf = 0;
    let last = performance.now();
    const step = (now: number) => {
      const dt = (now - last) / 1000;
      last = now;
      setT((v) => {
        const nv = v + dt * speed;
        if (nv >= max) { setPlaying(false); return max; }
        return nv;
      });
      raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [playing, max, speed]);
  return [t, playing, (p) => { if (p && t >= max) setT(0); setPlaying(p); }, setT];
}

// ---------------------------------------------------------------- layout pieces
export function Panel(p: { title: ReactNode; sub?: ReactNode; right?: ReactNode; foot?: ReactNode; children: ReactNode; pad?: boolean }) {
  return (
    <section className="panel">
      <header>
        <h2>{p.title}</h2>
        {p.sub && <span className="chart-sub">{p.sub}</span>}
        {p.right && <div className="right">{p.right}</div>}
      </header>
      <div className={p.pad === false ? "" : "content"}>{p.children}</div>
      {p.foot && <div className="foot">{p.foot}</div>}
    </section>
  );
}

export function Stats({ items }: { items: { l: string; v: ReactNode; unit?: string; title?: string }[] }) {
  return (
    <div className="stats">
      {items.map((s) => (
        <div className="stat" key={s.l} title={s.title}>
          <div className="v num">{s.v}{s.unit && <small>{s.unit}</small>}</div>
          <div className="l">{s.l}</div>
        </div>
      ))}
    </div>
  );
}

export function Seg<T extends string | number>({ value, options, onChange, label }:
  { value: T; options: { v: T; l: string }[]; onChange: (v: T) => void; label?: string }) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={String(o.v)} aria-pressed={o.v === value} onClick={() => onChange(o.v)}>{o.l}</button>
      ))}
    </div>
  );
}

export function Stepper({ value, min, max, onChange, label }: { value: number; min: number; max: number; onChange: (v: number) => void; label: string }) {
  return (
    <div className="stepper" aria-label={label}>
      <button aria-label={`fewer ${label}`} disabled={value <= min} onClick={() => onChange(Math.max(min, value - 1))}>−</button>
      <span>{value}</span>
      <button aria-label={`more ${label}`} disabled={value >= max} onClick={() => onChange(Math.min(max, value + 1))}>+</button>
    </div>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return <div className="field"><span className="lab">{label}</span>{children}</div>;
}

// ---------------------------------------------------------------- states
export function Loading({ label, progress }: { label: string; progress?: number }) {
  return (
    <div className="state" role="status">
      <span className="cap">{label}{progress !== undefined && <span className="num"> — {Math.round(progress * 100)}%</span>}</span>
      {progress !== undefined ? <div className="progress"><i style={{ width: `${progress * 100}%` }} /></div> :
        <div className="skeleton" style={{ width: 320 }}><i style={{ width: "90%" }} /><i style={{ width: "70%" }} /><i style={{ width: "80%" }} /></div>}
    </div>
  );
}
export function ErrorState({ error, retry }: { error: string; retry?: () => void }) {
  return (
    <div className="state error" role="alert">
      <span className="title">Could not load</span>
      <span className="mono">{error}</span>
      {retry && <button className="btn" onClick={retry}>Retry</button>}
    </div>
  );
}
export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="state"><span className="title">{title}</span>{children}</div>;
}

/** Fetch helper with loading/error state. */
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[]): { data: T | null; error: string | null; loading: boolean; reload: () => void } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [n, setN] = useState(0);
  useEffect(() => {
    let live = true;
    setLoading(true);
    setError(null);
    fn().then((d) => { if (live) { setData(d); setLoading(false); } })
      .catch((e: Error) => { if (live) { setError(e.message); setLoading(false); } });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, n]);
  return { data, error, loading, reload: () => setN((x) => x + 1) };
}
