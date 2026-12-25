import { defineConfig, devices } from "@playwright/test";

const localPort = process.env.NEXTCARE_E2E_PORT ?? "5174";
const baseURL = process.env.NEXTCARE_E2E_BASE_URL ?? `http://127.0.0.1:${localPort}`;
const executablePath = process.env.NEXTCARE_E2E_BROWSER_PATH;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"], ["html", { outputFolder: "playwright-report", open: "never" }]],
  outputDir: "test-results",
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions: executablePath ? { executablePath } : undefined,
    ...devices["Desktop Chrome"],
  },
  webServer: process.env.NEXTCARE_E2E_BASE_URL
    ? undefined
    : {
        command: `npm run dev -- --host 127.0.0.1 --port ${localPort} --strictPort`,
        url: baseURL,
        reuseExistingServer: !process.env.CI,
        timeout: 120_000,
        env: { VITE_DEV_PROXY_TARGET: process.env.NEXTCARE_E2E_API_PROXY ?? "http://127.0.0.1:8000" },
      },
});
