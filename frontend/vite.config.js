import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development, requests to /api are forwarded to the FastAPI server,
// so the browser sees one origin and CORS never gets in the way.
export default defineConfig({
  plugins: [react()],
  // The chart library is loaded on demand (only when a chart is shown), so it is expected to be a large separate file.
  build: { chunkSizeWarningLimit: 1600 },
  server: {
    port: 5173,
    proxy: {
      "/api": { target: "http://localhost:8000", changeOrigin: true },
    },
  },
});
