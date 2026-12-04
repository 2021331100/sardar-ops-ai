// Owner: Sagor. Dev server :5173, /api proxied to nginx :8080 (CONTRACTS.md §1).
// Before nginx is installed: VITE_API_TARGET=http://localhost:8001 npm run dev
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: process.env.VITE_API_TARGET ?? "http://localhost:8080", changeOrigin: true } },
  },
});
