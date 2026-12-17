# Deploying TurnSight

Two pieces: the **API** (FastAPI + process pool, Python 3.12) and the **web app** (static Vite build).

## Local, one command
```bash
docker compose up --build          # API on :8000, web on :8080 (nginx proxies /api -> api:8000, SSE unbuffered)
```
Copilot provider: `TURNSIGHT_LLM=mock|anthropic|openai|gemini|auto` plus the matching key
(`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`). With no key the deterministic mock runs.

## API on Render
1. New **Web Service** from the repo, runtime **Docker** (uses `Dockerfile` at the root).
2. Env: `TURNSIGHT_LLM`, provider key, `TURNSIGHT_WORKERS=2` (free/starter instances have 1–2 vCPU), `TURNSIGHT_CORS=https://<your-vercel-domain>`.
3. Health check path: `/health`. Render sets `$PORT`; the container honours it.
4. Smoke test the deployment: `python scripts/smoke_api.py --url https://<service>.onrender.com`.

## API on EC2
```bash
sudo dnf install -y docker && sudo systemctl enable --now docker
docker build -t turnsight-api . && docker run -d --restart unless-stopped -p 80:8000 \
  -e TURNSIGHT_LLM=mock -e TURNSIGHT_WORKERS=$(nproc) turnsight-api
```
Put it behind an ALB or Caddy for TLS. SSE needs proxy buffering off (`X-Accel-Buffering: no` is sent by sse-starlette; nginx: `proxy_buffering off`).

## Web on Vercel
- Root directory `web`, framework **Vite**, build `npm run build`, output `dist`.
- Env `VITE_API_URL=https://<api-host>` (the app calls `${VITE_API_URL}` instead of `/api`).
- No server code runs on Vercel; all compute is in the API.

## Sizing notes
- Monte Carlo is CPU-bound and parallel: throughput scales with `TURNSIGHT_WORKERS` (one process per core).
- `POST /optimize/bank` runs CP-SAT with 8 threads for ~5–45 s depending on `det_time`; give it a dedicated instance or keep the default precomputed `GET /bank` for public demos.
- Jobs and the Monte Carlo cache are in-process memory: one API replica, or put a shared cache (Redis) in front before scaling out.
