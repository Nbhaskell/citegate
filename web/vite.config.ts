/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The web UI runs on 127.0.0.1:5178 and talks to the API on 127.0.0.1:8500 through a proxy,
// so the browser sees one origin and the API needs no CORS settings.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5178,
    strictPort: true,
    // The object form keeps the browser's Host header, so a later Origin check on admin writes
    // sees the same host as the Origin header (as in CiteFlow).
    proxy: { "/api": { target: "http://127.0.0.1:8500", changeOrigin: false } },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/setupTests.ts"],
  },
});
