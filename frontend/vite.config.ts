import path from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const currentDir = path.dirname(fileURLToPath(import.meta.url));
const proxyTarget = process.env.VITE_DEV_PROXY_TARGET || "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  cacheDir: process.env.VITE_CACHE_DIR || path.resolve(currentDir, "../.vite-cache"),
  resolve: {
    alias: {
      "@": path.resolve(currentDir, "./src"),
    },
  },
  server: {
    host: "127.0.0.1",
    port: 5173,
    // Lets a temporary review tunnel reach the local Vite development server.
    allowedHosts: true,
    proxy: {
      "/api": {
        target: proxyTarget,
        changeOrigin: true,
      },
      "/ws": {
        target: proxyTarget.replace(/^http/, "ws"),
        ws: true,
        changeOrigin: true,
      },
    },
  },
  preview: {
    host: "0.0.0.0",
    // Lets a temporary review tunnel reach `vite preview`; production traffic is not served by Vite.
    allowedHosts: true,
  },
  test: {
    environment: "jsdom",
    setupFiles: "./src/app/testSetup.ts",
    globals: true,
    fileParallelism: false,
    maxWorkers: 1,
    exclude: ["e2e/**", "node_modules/**", "dist/**", ".git/**"],
  },
});
