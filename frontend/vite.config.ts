import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const backendOrigin = env.VITE_BACKEND_ORIGIN || "http://localhost:8000";

  return {
    plugins: [react()],
    server: {
      allowedHosts: true,
      host: "0.0.0.0",
      port: 5173,
      proxy: {
        "/auth": {
          target: backendOrigin,
          changeOrigin: true,
          xfwd: true,
        },
        "/health": backendOrigin,
        "/sessions": backendOrigin,
        "/confirmations": backendOrigin,
        "/panels": backendOrigin,
        "/preferences": backendOrigin,
        "/memory": backendOrigin,
      },
    },
  };
});
