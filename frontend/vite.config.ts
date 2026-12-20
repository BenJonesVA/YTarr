import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev, the API runs on :8484 (uv run ytarr) and Vite proxies to it.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://localhost:8484", changeOrigin: false } },
  },
  build: { outDir: "dist", sourcemap: false, chunkSizeWarningLimit: 1500 },
});
