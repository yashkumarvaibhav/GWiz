import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const backendOrigin = env.VITE_BACKEND_ORIGIN || "http://localhost:8000";

  // Explicit allowlist with subdomain wildcards. Vite 5.x tightened the
  // semantics of `allowedHosts: true` (CVE-2025-24010); the safest portable
  // form is a string array. A leading "." enables subdomain matching.
  const allowedHosts = [
    "localhost",
    ".localhost",
    ".trycloudflare.com",
    "gwiz.yashkumarvaibhav.me",
    "trygwiz.live",
    ".ngrok-free.app",
    ".ngrok.io",
    ".loca.lt",
  ];

  return {
    plugins: [react()],
    server: {
      allowedHosts,
      host: "0.0.0.0",
      port: 5173,
      proxy: {
        // Auth + chat surface (yours)
        "/auth": {
          target: backendOrigin,
          changeOrigin: true,
          xfwd: true,
        },
        "/invite": backendOrigin,
        "/operator": backendOrigin,
        "/actions": backendOrigin,
        "/health": backendOrigin,
        "/privacy": backendOrigin,
        "/terms": backendOrigin,
        "/legal.css": backendOrigin,
        "/sessions": backendOrigin,
        "/confirmations": backendOrigin,
        "/panels": backendOrigin,
        "/preferences": backendOrigin,
        "/memory": backendOrigin,
        // Partner-ported endpoints (phase 5a–5g)
        "/system": backendOrigin,
        "/telemetry": backendOrigin,
        "/evaluation": backendOrigin,
        "/agent": backendOrigin,
        "/parse": backendOrigin,
        "/plan": backendOrigin,
        "/documents": backendOrigin,
        "/inbox": backendOrigin,
      },
    },
    preview: {
      allowedHosts,
      host: "0.0.0.0",
      port: 5173,
    },
  };
});
