import { chromium } from "@playwright/test";

const env = process.env;
if (!env.SYNTH_PASS || !env.FIX_AP || env.FIN_POLICY_SMOKE !== "1")
  throw Error("Use the isolated Finance runner");
const origin = "http://127.0.0.1:18764";
const browser = await chromium.launch({ channel: "chrome", headless: true });
const errors = [];
let page;
const click = (name, parent = page) =>
  parent.getByRole("button", { name, exact: true }).click();
const see = (text) => page.getByText(text).first().waitFor();
const field = (name, parent = page) => parent.locator("[name=" + name + "]");
const show = async (user, section) => {
  page = users[user];
  await click(section);
};
const users = [];
try {
  for (let i = 0; i < 4; i++) {
    const p = await browser.newPage();
    users.push(p);
    page = p;
    p.setDefaultTimeout(12000);
    await p.route("**/*", (r) =>
      r
        .request()
        .url()
        .startsWith(origin + "/")
        ? r.continue()
        : r.abort(),
    );
    p.on("dialog", (d) =>
      d.accept(d.type() === "prompt" ? "Synthetic review" : undefined),
    );
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("response", (r) => {
      const path = new URL(r.url()).pathname;
      if (
        r.status() >= 400 &&
        !(r.status() === 401 && path === "/api/v1/auth/me/")
      )
        errors.push(path + " " + r.status());
      if (r.request().method() === "POST" || r.request().method() === "PATCH")
        console.log(path, r.status());
    });
    await p.goto(origin + "/login");
    await p.getByLabel("Email or username").fill(env["SYNTH" + i]);
    await p.getByLabel("Password", { exact: true }).fill(env.SYNTH_PASS);
    await p.getByRole("button", { name: /^Login/i }).click();
    await p.waitForURL("**/portal/finance**");
    await p.getByText("Accounting", { exact: true }).first().click();
  }

  await show(0, "Finance Policies");
  const { rules, ...terms } = JSON.parse(env.FIX_TERMS);
  for (const [key, value] of Object.entries({
    ...terms,
    name: "Chrome policy",
    owner_reference: "Test",
    effective_from: env.FIX_DATE,
    rules: JSON.stringify(rules),
  }))
    await field(key).fill(value);
  await click("Submit inactive proposal");
  await see(/Inactive version 1/);
  for (const [i, label, status] of [
    [0, "Submit policy", "SUBMITTED"],
    [1, "Review policy", "UNDER_REVIEW"],
    [2, "Tax/legal approval", "UNDER_REVIEW"],
    [3, "Owner approval", "APPROVED"],
    [1, "Activate policy", "ACTIVE"],
  ]) {
    if (i > 0 && label !== "Activate policy") await show(i, "Finance Policies");
    if (label === "Activate policy") {
      page = users[i];
      await click("Reload");
    }
    await page.getByRole("button", { name: label, exact: true }).waitFor();
    await page.getByLabel("Decision reason").fill("Test " + label);
    const result = page.waitForResponse((r) => r.url().endsWith("/decisions/"));
    await click(label);
    if ((await result).status() !== 200) throw Error(label);
    await see(new RegExp("Version 1 · " + status));
  }
  await show(0, "Tax Reporting");
  for (const code of [201, 200]) {
    await page.getByLabel("Source UUID").fill(env.FIX_AP);
    const result = page.waitForResponse(
      (r) =>
        r.url().endsWith("/tax-register/") && r.request().method() === "POST",
    );
    await click("Calculate from approved source");
    if ((await result).status() !== code) throw Error("Tax register");
    await see(/GST 7.00 · Withholding 2.00/);
    await see(/MATCH \/ UNPOSTED/);
  }
  if (errors.length) throw Error(errors.join(", "));
} catch (e) {
  console.error(
    errors,
    (await page.locator("body").innerText()).slice(-850),
    e.message.slice(0, 480),
  );
  process.exitCode = 1;
} finally {
  await browser.close();
}
