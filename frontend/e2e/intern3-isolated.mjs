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
  hrms: [["hrms?tab=Payroll", ...["overview", "periods", "runs", "components", "structures",
    "statutory-configs", "profiles", "compensations", "deductions", "accounting-batches"].map(key => `payroll/${key}/`)]],
  insurance: [["insurance", "insurance/claims/", "insurance/reports/claims/"]],
  quality: [["quality", "quality/indicators/"]],
  management: [["management/modules/RPT", "reports/appointments/", "reports/bed-occupancy/"]],
  gov: [["insurance/modules/GOV", "government-schemes/schemes/"]],
  replacement: [["billing?tab=Invoices", "billing/invoices/"]],
  split: [["billing?tab=Invoices", "billing/invoices/"]],
  adjustments: [["billing?tab=Invoices", "billing/invoices/"]],
  billing: [["billing?tab=Invoices", "payments/counters/", "billing/daybook/"], ["billing?tab=Payments", "payments/"], ["billing?tab=Refunds", "payments/refunds/"]],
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
    if (KIND === "replacement") {
      await page.getByRole("button", {name: process.env.TEST_INVOICE, exact: true}).click({timeout: 15000});
      await expect(page.getByText("Replacement package new / Actual charges 900.00 / Package price 750.00 / Difference 150.00")).toBeVisible({timeout: 10000});
    } else if (KIND === "split") {
      const invoices = JSON.parse(process.env.TEST_INVOICE);
      for (const [index, ref, price] of [[0, "one", "700.00"], [1, "two", "800.00"]]) {
        await page.getByRole("button", {name: invoices[index], exact: true}).click({timeout: 15000});
        await expect(page.getByText(`Package share ${ref} / Actual charges 900.00 / Package price ${price}`)).toBeVisible({timeout: 10000});
      }
    } else if (KIND === "adjustments") {
      await page.getByRole("button", {name: process.env.TEST_INVOICE, exact: true}).click({timeout: 15000});
      await expect(page.getByText(/Package enr .*Package price 800/)).toBeVisible({timeout: 10000});
      await page.getByRole("button", {name: "Advances and credit/debit notes"}).click();
      for (const kind of ["credit", "debit"]) {
        await expect(page.getByText(`${kind} / ${kind} / 20.00 / approved`, {exact: true})).toBeVisible();
      }
      await expect(page.getByRole("link", {name: "Download note PDF"})).toHaveCount(2);
    } else if (route === "billing?tab=Invoices") {
      await page.getByRole("button", {name: "Cash counter and variance reviews"}).click();
      await expect(page.getByRole("button", {name: "Close counter"})).toBeVisible({timeout: 15000});
      const day = new Intl.DateTimeFormat("sv-SE", {timeZone: "Asia/Kolkata"}).format(new Date());
      await page.getByLabel("Reconciliation date").fill(day);
      await page.getByRole("button", {name: "Reconcile daily activity"}).click();
      await expect(page.getByText(/^Receipts 500\.00 /)).toBeVisible({timeout: 15000});
      await expect(page.getByText(/^Reversed receipts 0\.00 /)).toBeVisible();
    }
    if (KIND === "hrms") {
      for (const [tab, heading] of [
        ["Payroll Runs & Payslips", /^Payroll Runs$/],
        ["Profiles & Revisions", /^Employee Payroll Profiles$/],
        ["Structures & Statutory", /^Statutory Rules/],
        ["Advances & Finance GL", /Finance GL Integration Batches/],
      ]) {
        await page.getByRole("button", {name: tab, exact: true}).click({timeout: 15000});
        await expect(page.getByRole("heading", {name: heading})).toBeVisible({timeout: 10000});
      }
    }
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
