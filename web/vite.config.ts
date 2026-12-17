import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// /api -> FastAPI (uvicorn turnsight.api.app:app --port 8000). Production: set VITE_API_URL.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": { target: "http://127.0.0.1:8000", rewrite: (p) => p.replace(/^\/api/, "") } } },
  preview: { port: 4173, proxy: { "/api": { target: "http://127.0.0.1:8000", rewrite: (p) => p.replace(/^\/api/, "") } } },
});
