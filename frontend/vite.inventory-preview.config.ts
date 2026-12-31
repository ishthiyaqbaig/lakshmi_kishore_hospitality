import path from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: [
    { find: /^@\/lib\/api\/client$/, replacement: path.resolve(__dirname, "dev/inventory-preview/fixtureClient.ts") },
    { find: "@", replacement: path.resolve(__dirname, "src") },
  ] },
  server: { host: "127.0.0.1", port: 5188, strictPort: true },
});
