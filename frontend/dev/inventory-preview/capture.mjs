import { chromium } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import assert from "node:assert/strict";

const output = process.argv[2];
if (!output) throw new Error("Pass an output directory for screenshots.");
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  for (const [name, width, height] of [["desktop", 1440, 900], ["tablet", 900, 1100], ["mobile", 390, 844]]) {
    const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 1 });
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.goto("http://127.0.0.1:5188/dev/inventory-preview/", { waitUntil: "networkidle" });
    await page.getByText("Stock movement trend", { exact: true }).waitFor();
    await page.getByText("Stock valuation by store", { exact: true }).waitFor();
    for (const theme of ["light", "dark"]) {
      if (theme === "dark") await page.getByRole("button", { name: "Dark mode" }).click();
      await page.waitForTimeout(2000);
      await page.screenshot({ path: `${output}/${name}-${theme}.png`, fullPage: true });
    }
    if (name === "desktop") {
      await page.getByLabel("Store", { exact: true }).selectOption({ label: "SYN-OT — Theatre store" });
      await page.getByLabel("Category", { exact: true }).selectOption({ label: "SYN-C2 — Surgical supplies" });
      await page.getByLabel("Period", { exact: true }).selectOption("7d");
      await page.getByRole("button", { name: "Apply", exact: true }).click();
      await page.getByText("Applied scope: Theatre store · Surgical supplies · Period 7d · Asia/Kolkata").waitFor();
      await page.getByText("Stock movement trend", { exact: true }).waitFor();
      await page.getByRole("button", { name: /Low-stock items.*View reorder alerts/ }).click();
      await page.getByText("matching records").waitFor();
      await page.getByRole("button", { name: "Close details" }).click();
      await page.getByLabel("Preview state").selectOption("empty");
      await page.getByText("No recent stock movements in this authorized scope.").waitFor();
      await page.getByLabel("Preview state").selectOption("error");
      await page.getByRole("alert").first().waitFor();
      await page.getByLabel("Preview state").selectOption("loading");
      await page.getByRole("status").first().waitFor();
      await page.getByLabel("Preview state").selectOption("populated");
      await page.getByText("Stock movement trend", { exact: true }).waitFor();
    }
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    assert.equal(overflow, false, name + " horizontal page overflow");
    assert.deepEqual(errors, [], name + " browser errors");
    console.log(name + ": rendered both themes; no page overflow or browser errors");
    await page.close();
  }
} finally { await browser.close(); }
