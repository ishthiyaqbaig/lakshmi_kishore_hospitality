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
// API assertions use the same isolated browser cookies and never follow redirects.
async function checkApi(path, expected, data, session = page) {
  const csrf = (await session.context().cookies(origin)).find(c => c.name === "csrftoken");
  const response = await session.request.fetch(origin + "/api/v1/" + path, {
    method: data ? "POST" : "GET", maxRedirects: 0, data,
    headers: {"X-CSRFToken": csrf?.value || "", "Idempotency-Key": crypto.randomUUID(), Origin: origin},
  });
  const body = await response.json();
  if (response.status() !== expected)
    throw Error(path + " expected " + expected + " got " + response.status() + " " + JSON.stringify(body).slice(0,250));
  console.log("Chrome session", path, response.status());
  return body.data;
}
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

  page = await browser.newPage();
  page.setDefaultTimeout(12000);
  await page.route("**/*", r => r.request().url().startsWith(origin + "/") ? r.continue() : r.abort());
  await page.goto(origin + "/login");
  await page.getByLabel("Email or username").fill(env.BILL_USER);
  await page.getByLabel("Password", {exact:true}).fill(env.BILL_PASS);
  await page.getByRole("button", {name:/^Login/i}).click();
  await page.waitForURL("**/portal/billing**");
  await page.getByText("Invoices", {exact:true}).first().click();
  await click(env.BILL_NO);
  const invoicePath = "billing/invoices/" + env.BILL_ID + "/";
  const append = {charge_request_id:env.BILL_EXTRA, consolidation_reason:"Synthetic"};
  await checkApi(invoicePath + "items/", 403, append, users[0]);
  await click("View patient charges and eligibility");
  for (const add of [true, false]) {
    const select = field("charge");
    if (add) await select.selectOption(env.BILL_EXTRA);
    else {
      const option = select.locator("option").filter({hasText:/Release line 2 /});
      await select.selectOption(await option.getAttribute("value"));
    }
    await field("reason").fill("Synthetic consolidation correction");
    const saved = page.waitForResponse(r => r.request().method() === "POST" && /\/(items|draft-charges)\/$/.test(r.url()));
    await click("Apply draft change");
    const result = await saved;
    if (!result.ok()) throw Error("Draft change failed " + result.status());
    const current = await checkApi(invoicePath, 200);
    if (Number(current.net_amount) !== (add ? 1800 : 900)) throw Error("Incorrect draft total");
    if (add) await checkApi(invoicePath+"items/", 409, append);
    console.log("Chrome Billing draft", add ? "add" : "release", result.status());
  }
  const draft = await checkApi(invoicePath, 200);
  await checkApi(invoicePath+"finalize/", 200, {pricing_revision:draft.pricing.revision});
  await checkApi(invoicePath+"items/", 409, append);
  await show(0, "Reconciliation Exceptions");
  await see(/WEB-TAX/);
  await page.locator("article").filter({hasText:"WEB-TAX"}).getByText(/Missing posting/).first().waitFor();
  console.log("Chrome: missing AP posting visible");
  await see(/WEB-ORPHAN/);
  const recovery = page.getByRole("article").filter({hasText:"WEB-REC-"});
  const retry = page.waitForResponse(r => r.url().endsWith("/settlement-retry/"));
  await click("Retry settlement posting",recovery);
  const recovered = await retry;
  if (!recovered.ok() || (await recovered.json()).data.status !== "processed") throw Error("Recovery failed");
  await checkApi("finance/settlement-retry/",404,{source:"FR-INS",id:env.RECOVERY});
  await show(0, "Accounts Receivable");
  await see(/FIX-MIX/);
  const report = page.getByLabel("Finance report", {exact:true});
  await report.selectOption("unallocated");
  await page.getByLabel("Report as of date").fill("2026-12-31");
  await click("Run report");
  await click("Use voucher");
  await page.getByLabel("Invoice to allocate").selectOption({index:1});
  await page.getByLabel("Allocation amount").fill("30.00");
  const allocation = page.waitForResponse(r => r.url().endsWith("/ar/allocate/"));
  await click("Allocate");
  const original = await allocation;
  if (original.status() !== 201) throw Error("Expected new allocation");
  const replay = await checkApi("finance/subledger/ar/allocate/",200,{invoice_id:env.MIX_AR, voucher_id:env.MIX_RECEIPT,
    amount:"30.00",idempotency_key:crypto.randomUUID()});
  if (!replay.replayed || replay.id !== (await original.json()).data.id || replay.outstanding !== "30.00")
    throw Error("Duplicate recognition");
  await checkApi("finance/subledger/ar/allocate/",400,{invoice_id:env.MIX_AR, voucher_id:env.MIX_RECEIPT,
    amount:"29.00",idempotency_key:crypto.randomUUID()});
  await report.selectOption("allocation-history");
  await click("Run report");
  const reversed = page.waitForResponse(r => r.url().endsWith("/allocations/reverse/"));
  await click("Reverse allocation");
  if (!(await reversed).ok()) throw Error("Allocation not reversed");
  await show(0,"Reconciliation Exceptions");
  const history = page.getByRole("article").filter({hasText:env.MIX_NO}).filter({hasText:"WEB-REF-"});
  await history.getByText("Details and review history").click();
  await history.getByText(/WEB-REF-/).first().waitFor();
  await history.locator("div").filter({has:page.locator("dt",{hasText:"reversals"})})
    .locator("dd").filter({hasText:/[a-f0-9]{8}-/}).first().waitFor();
  console.log("Chrome: persisted refund and reversal history");
  await show(0, "Finance Policies");
  await see(/POL-001 Accounts receivable/);
  await see(/POL-010 Period closing/);
  await see(/0 \/ 10 active/);
  console.log("Chrome: ten pending register entries, no active decisions");
  const { rules, ...terms } = JSON.parse(env.FIX_TERMS);
  for (const [key, value] of Object.entries({
    ...terms,
    name: "Chrome policy",
    owner_reference: "Test", change_reason: "Synthetic verification", evidence_reference: "fixture",
    effective_from: env.FIX_DATE,
    rules: JSON.stringify(rules),
  }))
    await field(key).fill(value);
  const created = page.waitForResponse(r => r.url().endsWith("/policy-proposals/") && r.request().method()==="POST");
  await click("Submit inactive proposal");
  const initial = await created;
  const proposalId = (await initial.json()).data.id;
  const initialBody = initial.request().postDataJSON();
  await see(/Inactive version 1/);
  for (const [i, label, status] of [
    [0, "Submit policy", "Pending independent review"],
    [1, "Review policy", "Pending tax/legal approval"],
    [2, "Tax/legal approval", "Pending Finance owner approval"],
    [3, "Owner approval", "Approved, pending activation"],
    [1, "Activate policy", "ACTIVE"],
  ]) {
    if (i > 0 && label !== "Activate policy") await show(i, "Finance Policies");
    if (label === "Activate policy") {
      page = users[i];
      await click("Reload");
    }
    const proposal = page.getByRole("article").filter({hasText:"Chrome policy"});
    await proposal.getByRole("button", { name: label, exact: true }).waitFor();
    await proposal.getByLabel("Decision reason").fill("Test " + label);
    const result = page.waitForResponse((r) => r.url().endsWith("/decisions/"));
    await click(label, proposal);
    if ((await result).status() !== 200) throw Error(label);
    await proposal.getByText(new RegExp("Version 1 . " + status)).first().waitFor();
    if (i===0) await checkApi("finance/policy-proposals/"+proposalId+"/decisions/",403,
      {action:"approve",reason:"Synthetic self approval denial"});
    if (label==="Activate policy") {
      await proposal.getByText("Details and review history").click();
      await proposal.getByText(/Test Submit policy/).first().waitFor();
    }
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
  const revision = await checkApi("finance/policy-proposals/", 201, {
    ...initialBody,
    owner_reference:"Synthetic version two",
    change_reason:"Synthetic revision", evidence_reference:"fixture-2",
  });
  if (revision.version !== 2 || revision.lifecycle !== "DRAFT") throw Error("Unexpected revision state");
  await show(0,"Finance Policies");
  const next = page.getByRole("article").filter({hasText:"Chrome policy"}).filter({hasText:"Inactive version 2"});
  await next.getByText("Compare current and proposed terms").click();
  await next.locator("pre").filter({hasText:"Synthetic version two"}).waitFor();
  await next.locator("pre").filter({hasText:/"version": 1/}).waitFor();
  console.log("Chrome: active version 1 compared with inactive version 2");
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
