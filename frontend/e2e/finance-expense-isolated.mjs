import { chromium } from "@playwright/test";

const env = process.env;
if (!env.SYNTH_PASS || !env.FIX_CENTRE || env.FIN_EXPENSE_SMOKE !== "1")
  throw Error("Use the isolated Finance runner");
const origin = "http://127.0.0.1:18764";
const browser = await chromium.launch({ channel: "chrome", headless: true });
const errors = [];
let page;
const click = (name, parent = page) =>
  parent.getByRole("button", {name, exact:true}).click();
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
    await p.route("**/*", r => r.request().url().startsWith(origin + "/") ? r.continue() : r.abort());
    p.on("dialog", d => d.accept(d.type()==="prompt" ? "Synthetic review" : undefined));
    p.on("pageerror", e => errors.push(e.message));
    p.on("response", r => {
      const path = new URL(r.url()).pathname;
      if (r.status() >= 400 && !(r.status() === 401 && path === "/api/v1/auth/me/"))
        errors.push(path + " " + r.status());
      if (r.request().method() === "POST" || r.request().method() === "PATCH")
        console.log(path, r.status());
    });
    await p.goto(origin + "/login");
    await p.getByLabel("Email or username").fill(env["SYNTH"+i]);
    await p.getByLabel("Password", {exact:true}).fill(env.SYNTH_PASS);
    await p.getByRole("button",{name:/^Login/i}).click();
    await p.waitForURL("**/portal/finance**");
    await p.getByText("Accounting",{exact:true}).first().click();
  }
  await show(2,"Expense Authorities");
  await page.getByRole("button",{name:/^approve$/i}).click();
  await see(/Saved. Review/);
  await show(3,"Expense Authorities");
  await click("Apply approved change");
  await see(/Saved. Review/);
  console.log("PASS synthetic authority release");
  await show(0,"Expense Drafts");
  const form = page.locator("form").filter({hasText:"Save expense draft"});
  for (const [name, value] of Object.entries({
    expense_type:"vendor_expense", category_id:env.FIX_CATEGORY, subcategory_id:env.FIX_SUBCATEGORY,
    cost_centre_id:env.FIX_CENTRE, settlement_method:"bank_transfer",
  })) await field(name,form).selectOption(value);
  for (const [name,value] of Object.entries({
    expense_date:"2026-12-10", payee_name:"Web supplier", amount:"17.25",
    reference_number:"WEB-EXP", description:"Synthetic supplies",
  })) await field(name,form).fill(value);
  await click("Save expense draft");
  await field("evidence_type").selectOption("supplier_invoice_bill");
  await field("document_reference").fill("WEB-BILL");
  await field("file").setInputFiles({
    name:"bill.pdf", mimeType:"application/pdf", buffer:Buffer.from("%PDF-Synthetic-invoice"),
  });
  await click("Upload evidence");
  await see(/bill.pdf .*safe/);
  await click("Submit expense");
  await see(/Submitted · Department/);
  await show(1,"Expense Drafts");
  await click("Review expense");
  await page.getByLabel("Rejection reason").fill("Correct synthetic supplies detail");
  await click("Reject");
  await see(/Rejected ·/);
  const reopen = async () => {
    await show(0,"Journals");
    await show(0,"Expense Drafts");
    await click("View",page.getByRole("row").filter({hasText:"WEB-EXP"}));
  };
  await reopen();
  await click("Edit draft");
  await field("description",page.locator("form").filter({hasText:"Save changes"})).fill("Corrected supplies");
  await click("Save changes");
  await see(/Expense draft updated/);
  await click("Submit expense");
  await see(/Submitted · Department/);
  await show(1,"Journals");
  for (const i of [1,2]) {
    await show(i,"Expense Drafts");
    await click("Review expense");
    await click("Approve");
    await see(i===1 ? /Department approval recorded/ : /Finance approval recorded/);
  }
  await reopen();
  await page.getByLabel("Expense debit account").selectOption(env.FIX_EXPENSE);
  await page.getByLabel("Cash/bank settlement credit account").selectOption(env.FIX_CASH);
  await click("Submit payment journal");
  await see(/Accounting settlement: approval_pending/);
  for (const i of [1,3]) {
    await show(i,"Journals");
    const row = page.getByRole("row").filter({hasText:"Corrected supplies"});
    await click(i===1?"Approve":"Post",row);
    await row.getByText(i===1?"approved":"posted",{exact:true}).waitFor();
  }
  await reopen();
  await see(/Accounting settlement: posted/);
  if (await page.getByText("Submit payment journal").count()) throw Error("Duplicate settlement offered");
  await click("Expense Reconciliation");
  await see(/WEB-EXP · Matched/);
  if (errors.length) throw Error(errors.join(", "));
} catch (e) {
  console.error(errors, (await page.locator("body").innerText()).slice(-850), e.message.slice(0,480));
  process.exitCode = 1;
} finally {
  await browser.close();
}
