import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the API runs on :8800 and Vite proxies /api and /ws to it.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8800",
      "/orderflow-view": "http://127.0.0.1:8800",
      "/ws": { target: "ws://127.0.0.1:8800", ws: true },
    },
  },
  test: { environment: "node" },
});
