// Run only from backend/intern3_chrome_smoke.py against the ephemeral WSGI server.
import { chromium, expect } from "@playwright/test";

const {KIND, PORT, COOKIE, NEXTCARE_TEST_MODE} = process.env;
if (NEXTCARE_TEST_MODE !== "isolated" || !COOKIE || !/^\d+$/.test(PORT)) {
  throw Error("Use the isolated Django browser runner");
}
const origin = `http://127.0.0.1:${PORT}`;
const views = {
  hr: [["hrms?tab=Employees", "hr/employees/"]],
  att: [["hrms?tab=Attendance", "attendance/records/", "attendance/reports/monthly/"]],
  hrms: [["hrms?tab=Payroll", "payroll/profiles/", "payroll/accounting-batches/"]],
  insurance: [["insurance", "insurance/claims/", "insurance/reports/claims/"]],
  quality: [["quality", "quality/indicators/"]],
  management: [["management/modules/RPT", "reports/appointments/", "reports/bed-occupancy/"]],
  gov: [["insurance/modules/GOV", "government-schemes/schemes/"]],
  billing: [["billing?tab=Payments", "payments/"], ["billing?tab=Refunds", "payments/refunds/"]],
};
const browser = await chromium.launch({channel: "chrome", headless: true});
try {
  const ctx = await browser.newContext({serviceWorkers: "block"});
  await ctx.route("**/*", route => route.request().url().startsWith(origin + "/")
    ? route.continue() : route.abort());
  await ctx.addCookies(JSON.parse(COOKIE).map(([name, value]) => ({name, value, url: origin})));
  for (const [route, ...expected] of views[KIND]) {
    const page = await ctx.newPage();
    const failures = [];
    const received = new Set();
    page.on("pageerror", err => failures.push(err.name));
    page.on("response", response => {
      const path = new URL(response.url()).pathname;
      if (response.status() >= 500) failures.push(path);
      if (response.status() === 200) received.add(path);
    });
    await page.goto(origin + "/portal/" + route);
    if (KIND === "gov") await page.getByText("Filter schemes", {exact: true}).first().click();
    if (KIND === "insurance") {
      await page.getByLabel("From", {exact: true}).fill("2026-01-01");
      await page.getByLabel("Through", {exact: true}).fill("2026-12-31");
      await page.getByText("Run hospital claims report").click();
      await expect(page.getByText("Policy expiries by date and status")).toBeVisible();
    }
    for (const path of expected) {
      await expect.poll(() => received.has("/api/v1/" + path), {timeout: 15000, message: path}).toBe(true);
    }
    await expect(page.locator("h1").first()).toBeVisible();
    expect(new URL(page.url()).pathname).toBe("/portal/" + route.split("?")[0]);
    expect(failures).toEqual([]);
    console.log("Verified", route, expected);
    await page.close();
  }
} finally {
  await browser.close();
}
