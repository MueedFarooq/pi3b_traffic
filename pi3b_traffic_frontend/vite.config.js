import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev only: forward API/stream traffic to the Pi (the built app is served by the Pi itself).
const target = process.env.VITE_PROXY_TARGET || "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      "/api": target,
      "/health": target,
      "/config": target,
      "/video_feed": target,
      "/ws": { target, ws: true },
    },
  },
});
