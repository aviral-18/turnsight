import { useEffect, useRef, useState } from "react";
import { api, type Scenario } from "./api";
import { Copilot } from "./copilot/Copilot";
import { Assumptions } from "./screens/Assumptions";
import { BoardingLab } from "./screens/BoardingLab";
import { Compare } from "./screens/Compare";
import { Risk } from "./screens/Risk";
import { StationBank } from "./screens/StationBank";
import { TurnStudio } from "./screens/TurnStudio";
import { AppCtx, ErrorState, Loading, useKey, type ScreenId } from "./ui";

const SCREENS: { id: ScreenId; label: string }[] = [
  { id: "studio", label: "Turn Studio" }, { id: "boarding", label: "Boarding Lab" }, { id: "risk", label: "Risk" },
  { id: "compare", label: "Compare" }, { id: "bank", label: "Station Bank" }, { id: "assumptions", label: "Assumptions" },
];

function initialScreen(): ScreenId {
  const h = window.location.hash.slice(1) as ScreenId;
  return SCREENS.some((s) => s.id === h) ? h : "studio";
}

export function App() {
  const [screen, setScreen] = useState<ScreenId>(initialScreen);
  const [scenario, setScenario] = useState<Scenario | null>(null);
  const [baseline, setBaseline] = useState<Scenario | null>(null);
  const [geo, setGeo] = useState<Record<string, number> | null>(null);
  const [highlight, setHighlight] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [health, setHealth] = useState<{ version: string } | null>(null);
  const [dock, setDock] = useState(() => localStorage.getItem("ts-dock") !== "0" && !new URLSearchParams(location.search).has("nodock"));
  const [theme, setTheme] = useState<"light" | "dark">(() => (new URLSearchParams(location.search).get("theme") as "light" | "dark")
    ?? (localStorage.getItem("ts-theme") as "light" | "dark") ?? (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  const load = () => {
    setErr(null);
    Promise.all([api.get<{ baseline: Scenario }>("/scenarios"), api.get<Record<string, number>>("/layout"), api.get<{ version: string }>("/health")])
      .then(([s, l, h]) => { setBaseline(s.baseline); setScenario((cur) => cur ?? s.baseline); setGeo(l); setHealth(h); })
      .catch((e: Error) => setErr(e.message));
  };
  useEffect(load, []);
  useEffect(() => { document.documentElement.dataset.theme = theme; localStorage.setItem("ts-theme", theme); }, [theme]);
  useEffect(() => { localStorage.setItem("ts-dock", dock ? "1" : "0"); }, [dock]);
  useEffect(() => { history.replaceState(null, "", `${location.pathname}${location.search}#${screen}`); }, [screen]);
  useEffect(() => {
    const h = () => setScreen(initialScreen());
    window.addEventListener("hashchange", h);
    return () => window.removeEventListener("hashchange", h);
  }, []);

  useKey((e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "c") setDock((d) => !d);
    else if (e.key === "/") { e.preventDefault(); setDock(true); setTimeout(() => inputRef.current?.focus(), 0); }
    else if (e.key === "t") setTheme((t) => (t === "light" ? "dark" : "light"));
    else if (/^[1-6]$/.test(e.key)) setScreen(SCREENS[Number(e.key) - 1].id);
  }, []);

  const ctx = { scenario, setScenario, baseline, screen, go: setScreen, highlight, setHighlight };
  return (
    <AppCtx.Provider value={ctx}>
      <div className="shell">
        <nav className="topbar" aria-label="Screens">
          <div className="brand"><b>TURNSIGHT</b><span>A321neo turnaround</span></div>
          <div className="tabs" role="tablist">
            {SCREENS.map((s, i) => (
              <button key={s.id} className="tab" role="tab" aria-selected={screen === s.id} onClick={() => setScreen(s.id)}>
                {s.label}<kbd>{i + 1}</kbd>
              </button>
            ))}
          </div>
          <div className="spacer" />
          <div className="tools">
            {scenario && baseline && scenario.label !== baseline.label && (
              <span className="chip accent" title={scenario.label} style={{ maxWidth: 260, overflow: "hidden" }}>
                {scenario.label.length > 34 ? scenario.label.slice(0, 33) + "…" : scenario.label}
              </span>
            )}
            {scenario && baseline && scenario.label !== baseline.label && <button className="btn" style={{ height: 22 }} onClick={() => { setScenario(baseline); setHighlight(null); }}>Reset</button>}
            {err ? <span className="chip late">API OFFLINE</span> : health ? <span className="chip ok" title={`API ${health.version}`}>API</span> : <span className="chip neutral">API…</span>}
            <button className="btn" style={{ height: 24 }} onClick={() => setTheme(theme === "light" ? "dark" : "light")} aria-label="Toggle theme">
              {theme === "light" ? "Dark" : "Light"} <kbd>t</kbd>
            </button>
            <button className="btn" style={{ height: 24 }} aria-pressed={dock} onClick={() => setDock(!dock)}>Copilot <kbd>c</kbd></button>
          </div>
        </nav>
        <div className="body">
          <main className="main">
            {err ? (
              <div className="screen"><ErrorState error={err} retry={load} /></div>
            ) : !scenario ? (
              <div className="screen"><Loading label="Connecting to the TurnSight API" /></div>
            ) : (
              <>
                {screen === "studio" && <TurnStudio geo={geo} />}
                {screen === "boarding" && <BoardingLab />}
                {screen === "risk" && <Risk />}
                {screen === "compare" && <Compare />}
                {screen === "bank" && <StationBank />}
                {screen === "assumptions" && <Assumptions />}
              </>
            )}
          </main>
          <Copilot open={dock} onClose={() => setDock(false)} inputRef={inputRef} />
        </div>
      </div>
    </AppCtx.Provider>
  );
}
