// Typed client for the TurnSight API. Dev: Vite proxies /api -> :8000. Prod: VITE_API_URL.
export const BASE: string = (import.meta.env.VITE_API_URL as string | undefined) ?? "/api";

export type Strategy = "random" | "back_to_front" | "outside_in" | "reverse_pyramid" | "steffen";

export interface Scenario {
  label: string;
  aircraft: "A321neo" | "A320neo";
  pax: number | null;
  stand: "contact" | "remote";
  doors: 1 | 2;
  boarding_strategy: Strategy;
  boarding_source: "agent_model" | "airbus_rate";
  fste_1r: number | null;
  fste_4r: number | null;
  catering_trucks: number;
  cleaning_crew_size: number;
  cleaning_fixed_min: number | null;
  fuel: boolean;
  fuel_uplift_l: number | null;
  fuel_with_pax: boolean;
  water_lav: boolean;
  cargo_mode: "bulk" | "uld";
  belt_loaders: number;
  chocks_gpu: boolean;
  disruptions: boolean;
  disruption_toggles: Record<string, boolean>;
  forced_delays: Record<string, number>;
  param_overrides: Record<string, number>;
  airbus_trt_min: number | null;
}

export interface SimEvent {
  turn: number; task: string; phase: "travel" | "setup" | "work" | "teardown" | "milestone";
  start: number; end: number; unit: string | null; location: string | null;
}
export interface SimResult {
  scenario: Scenario; tat_min: number; pax: number; critical_path: string[]; events: SimEvent[];
  resources: { unit: string; resource: string; busy_min: number; travel_min: number; held_idle_min: number; utilisation: number; jobs: string[] }[];
  assumptions_used: Record<string, string[]>;
}
export interface Hist { edges: number[]; counts: number[]; cdf_x: number[]; cdf_y: number[] }
export interface MCResult {
  runs: number; mean: number; mean_ci95: [number, number]; std: number; p50: number; p80: number; p95: number;
  p95_ci95: [number, number]; min: number; max: number; p_on_time: Record<string, number>;
  criticality: Record<string, number>; labels: Record<string, string>;
  critical_path_modal: { tasks: string[]; share: number }; histogram: Hist; runs_per_s_per_worker: number;
  scenario: string; seed: number;
}
export interface Job { job_id: string; status: "queued" | "running" | "done" | "error"; cached: boolean; progress: number;
  result: MCResult | null; error: string | null; wall_seconds: number | null; runs_per_s: number | null }

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(BASE + path, { method, headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined });
  } catch {
    throw new ApiError(0, `API unreachable at ${BASE}. Start it with: uvicorn turnsight.api.app:app --port 8000`);
  }
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try {
      const j = await r.json();
      msg = typeof j.detail === "string" ? j.detail : (j.detail?.[0]?.msg ? `${j.detail[0].loc?.slice(-1)[0]}: ${j.detail[0].msg}` : msg);
    } catch { /* not json */ }
    throw new ApiError(r.status, msg);
  }
  return r.json() as Promise<T>;
}

export const api = {
  get: <T,>(p: string) => req<T>("GET", p),
  post: <T,>(p: string, b: unknown) => req<T>("POST", p, b),
};

/** Server-sent events over fetch (works for POST). Calls onEvent(event, data) for each message. */
export async function sse(path: string, body: unknown | null, onEvent: (ev: string, data: string) => void,
                          signal?: AbortSignal): Promise<void> {
  const r = await fetch(BASE + path, {
    method: body ? "POST" : "GET", signal,
    headers: body ? { "Content-Type": "application/json", Accept: "text/event-stream" } : { Accept: "text/event-stream" },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok || !r.body) throw new ApiError(r.status, `stream failed: ${r.status}`);
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i: number;
    while ((i = buf.search(/\r?\n\r?\n/)) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i).replace(/^\r?\n\r?\n/, "");
      let ev = "message";
      const data: string[] = [];
      for (const line of block.split(/\r?\n/)) {
        if (line.startsWith("event:")) ev = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
      }
      if (data.length) onEvent(ev, data.join("\n"));
    }
  }
}

/** Submit a Monte Carlo job and follow its SSE progress until done. */
export async function runMonteCarlo(scenario: Scenario, runs: number, onProgress: (p: number) => void,
                                    targets: number[] = [35, 40, 45, 50]): Promise<Job> {
  const j = await api.post<Job>("/montecarlo", { scenario, runs, targets });
  if (j.status !== "done") {
    await sse(`/montecarlo/${j.job_id}/events`, null, (ev, data) => {
      if (ev === "progress") onProgress(JSON.parse(data).progress);
    });
  }
  onProgress(1);
  const done = await api.get<Job>(`/montecarlo/${j.job_id}`);
  if (done.status === "error") throw new ApiError(500, done.error ?? "Monte Carlo failed");
  return { ...done, cached: j.cached };
}
