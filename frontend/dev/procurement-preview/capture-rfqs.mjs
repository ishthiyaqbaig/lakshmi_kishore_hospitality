import { chromium } from "@playwright/test";
import { mkdir } from "node:fs/promises";
const output = process.argv[2];
if (!output || !process.env.PREVIEW_PASSWORD) throw new Error("Provide output and PREVIEW_PASSWORD");
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.goto("http://127.0.0.1:5210/login");
  await page.getByRole("textbox", { name: /email or username/i }).fill("admin.test");
  await page.getByRole("textbox", { name: /password/i }).fill(process.env.PREVIEW_PASSWORD);
  await page.getByRole("button", { name: /login|sign in/i }).click(); await page.waitForURL("**/portal/**");
  await page.goto("http://127.0.0.1:5210/portal/supply-chain?tab=Purchase+orders&procurement_view=RFQs");
  await page.getByText("Synthetic preview RFQ").waitFor();
  await page.screenshot({ path: output + "/desktop-light.png", fullPage: true });
  await page.getByRole("button", { name: "Details" }).first().click();
  await page.getByRole("region", { name: "RFQ details" }).waitFor();
  await page.screenshot({ path: output + "/desktop-details.png", fullPage: true });
  await page.getByRole("button", { name: "Close details" }).click();
  await page.getByRole("button", { name: "New RFQ" }).click();
  await page.getByRole("region", { name: "New RFQ" }).waitFor();
  await page.getByRole("checkbox", { name: /Synthetic Medical Supplies/ }).waitFor();
  await page.screenshot({ path: output + "/desktop-create.png", fullPage: true });
  await page.getByRole("region", { name: "New RFQ" }).getByRole("button", { name: "Cancel" }).click();
  await page.getByRole("button", { name: "Dark mode" }).click();
  await page.screenshot({ path: output + "/desktop-dark.png", fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: output + "/mobile-dark.png", fullPage: true });
} finally { await browser.close(); }
