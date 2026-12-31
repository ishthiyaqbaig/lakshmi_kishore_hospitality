import { chromium } from "@playwright/test";
import { readFile } from "node:fs/promises";
if (!process.env.SYNTH_PASS || !process.env.FIX_SUPPLIER)
  throw Error("Run via finance_chrome_smoke.py");
(async () => {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  const sessions = [];
  try {
    for (let i = 0; i < 4; i++) {
      const p = await browser.newPage();
      p.setDefaultTimeout(25000);
      await p.route("**/*", (r) =>
        r.request().url().startsWith("http://127.0.0.1:18764/")
          ? r.continue()
          : r.abort(),
      );
      p.on("response", (r) => {
        if (
          r.url().includes("/api/") &&
          (r.status() >= 400 || r.request().method() === "POST")
        )
          console.log(new URL(r.url()).pathname, r.status());
      });
      const errors = [];
      sessions.push({p, errors});
      p.on("pageerror", (e) => errors.push(e.message));
      p.on("response", (r) => {
        const path = new URL(r.url()).pathname;
        if (
          r.status() >= 400 &&
          !(r.status() === 401 && path === "/api/v1/auth/me/")
        )
          {
            errors.push(path + " " + r.status());
            if (r.status() === 400) void r.text().then(body => console.error(path, body.slice(0, 400)));
          }
      });
      try {
        await p.goto("http://127.0.0.1:18764/login");
        await p.getByLabel("Email or username").fill(process.env["SYNTH" + i]);
        await p
          .getByLabel("Password", { exact: true })
          .fill(process.env.SYNTH_PASS);
        await p.getByRole("button", { name: /^Login/i }).click();
        await p.waitForURL("**/portal/finance**");
        await p.getByText("Accounting", { exact: true }).first().click();
        const click = (name) =>
          p.getByRole("button", { name, exact: true }).click();
        const fillFields = async (values) => {
          for (const [name, value] of Object.entries(values))
            await p.locator('input[name="' + name + '"]').fill(value);
        };
        await click("Petty Cash Movements");
        if (!i) {
          await p
            .locator("select[name=movement_type]")
            .selectOption("settlement");
          await fillFields({
            fund_id: process.env.FIX_FUND,
            period_id: process.env.FIX_PERIOD,
            transaction_date: "2026-12-02",
            amount: "1.00",
            counterpart_account_id: process.env.FIX_EXPENSE,
            description: "Synthetic settlement",
            custodian_assignment_id: process.env.FIX_CUSTODIAN,
            source_reference: "TEST-SETTLE",
          });
          await click("Save draft");
        }
        await click(
          ["Submit", "Department approve", "Finance approve", "Post"][i],
        );
        await p
          .getByText(
            new RegExp(
              "settlement .* " +
                ["submitted", "department_approved", "approved", "posted"][i] +
                " .* Synthetic settlement",
            ),
          )
          .waitFor();
        console.log("PASS petty cash", i);
        if (i < 3) {
          await click("Adjustment Approvals");
          if (!i) {
            await fillFields({
              original_journal_id: process.env.FIX_ORIGINAL,
              entry_number: "FIX-ADJ",
              period_id: process.env.FIX_PERIOD,
              entry_date: "2026-12-04",
              reason: "Synthetic adjustment",
              adjustment_amount: "2.00",
            });
            await p
              .locator("select[name=debit]")
              .selectOption({ label: "FIX-E · Synthetic expense" });
            await p
              .locator("select[name=credit]")
              .selectOption({ label: "FIX-A · Synthetic asset" });
            await click("Create adjustment draft");
          }
          await click(["Submit", "Approve", "Post"][i]);
          await p
            .getByText(
              new RegExp(
                ["submitted", "approved", "posted"][i] +
                  " .* Synthetic adjustment",
              ),
            )
            .waitFor();
          console.log("PASS adjustment", i);
        }
        if (!i) {
          for (const kind of ["receipt", "payment", "contra"]) {
            await click(kind[0].toUpperCase() + kind.slice(1) + " Vouchers");
            const form = p.locator("form").filter({ hasText: "Save draft" });
            const field = (name) => form.locator("[name=" + name + "]");
            await field("amount").fill("3.25");
            await field("reference_number").fill("WEB-" + kind);
            await field("narration").fill("Synthetic browser " + kind);
            if (kind === "contra") {
              await field("transfer_date").fill("2026-12-10");
              await field("source_bank_account_id").selectOption(process.env.FIX_SOURCE);
              await field("destination_bank_account_id").selectOption(process.env.FIX_DESTINATION);
            } else if (kind === "receipt") {
              await field("received_on").fill("2026-12-10");
              await field("received_from").fill("Synthetic payer");
              await field("payment_mode").fill("bank_transfer");
            } else {
              await field("payment_date").fill("2026-12-10");
              await field("payee_name").fill("Synthetic payee");
              await field("payment_mode").selectOption("bank_transfer");
            }
            await click("Save draft");
            await fillFields({ period_id: process.env.FIX_PERIOD });
            if (kind !== "contra") await fillFields({
              debit_account_id: kind === "receipt" ? process.env.FIX_CASH : process.env.FIX_EXPENSE,
              credit_account_id: kind === "receipt" ? process.env.FIX_REV : process.env.FIX_CASH,
            });
            await click("Submit for approval");
            await p.getByText(/Approval workflow .*submitted/).waitFor();
            console.log("PASS submit", kind);
          }
        }
        if (i >= 2) {
          if (i === 2) {
            await click("Finance Audit History");
            await p.getByLabel("Exact audit action").fill("finance.adjustment.posted");
            await click("Filter audit history");
            await p.getByRole("row").filter({hasText:"finance.adjustment.posted"}).getByText(/FinanceFinancialAdjustment/).waitFor();
            console.log("PASS adjustment posting audit");
          }
          await click("Voucher Approvals");
          for (const kind of ["receipt", "payment", "contra"]) {
            const row = p.locator("span").filter({hasText: new RegExp(kind + " · .*3[.]25")}).locator("..");
            await row.getByRole("button", {name: i === 2 ? "Approve" : "Post", exact: true}).click();
            await row.getByText(i === 2 ? /· approved ·/ : /· posted ·/).waitFor();
            if (i === 3) {
              const [preview] = await Promise.all([
                p.waitForEvent("popup"),
                row.getByRole("button", {name: "Print voucher"}).click(),
              ]);
              await preview.getByText("Reference: WEB-" + kind).waitFor();
              await preview.getByText("Status: posted").waitFor();
              await preview.close();
            }
            console.log("PASS voucher", kind, i);
          }
          await p.waitForLoadState("networkidle");
          if (errors.length) throw Error(errors.join(", "));
          continue;
        }
        await p
          .getByRole("button", { name: "Tax Reporting", exact: true })
          .click();
        await p.getByText(/Tax reporting requires an approved/).waitFor();
        const policies = p.getByRole("button", {
          name: "Finance Policies",
          exact: true,
        });
        if (i === 0) {
          await policies.click();
          for (const name of [
            "name",
            "owner_reference",
            "change_reason",
            "evidence_reference",
            "jurisdiction",
            "category",
            "basis",
            "calculation_reference",
          ])
            await p
              .locator("input[name=" + name + "]")
              .first()
              .fill("Synthetic");
          await p.locator("input[name=basis]").fill("exclusive");
          await p.locator("input[name=effective_from]").fill("2026-01-01");
          await p.getByText("Submit inactive proposal").click();
          await p.getByText(/Inactive version 1/).waitFor();
        } else if (await policies.count())
          throw Error("unexpected policy permission");
        p.on("dialog", (dialog) =>
          dialog.accept(
            dialog.type() === "prompt"
              ? "Synthetic browser verification"
              : undefined,
          ),
        );
        if (i === 0) {
          await p
            .getByRole("button", {
              name: "Fiscal Years & Periods",
              exact: true,
            })
            .click();
          await p.getByRole("button", { name: "Request reopening" }).click();
          await p.getByText(/Reopening requested/).waitFor();
        } else {
          await p.getByRole("button", { name: "Period Reviews" }).click();
          await p.getByRole("button", { name: "approve", exact: true }).click();
          await p.getByText(/Synthetic browser closure · approved/).waitFor();
        }
        await click("Chart of Accounts");
        const accountRow = p.getByRole("row").filter({ hasText: "FIX-CHILD" });
        if (!i) {
          await p.locator("input[name=code]").fill("FIX-CHILD");
          await p.locator("input[name=name]").fill("Synthetic child");
          await p
            .locator("select[name=parent]")
            .selectOption({ label: "FIX-A · Synthetic asset" });
          await click("Create account");
          await accountRow
            .getByRole("button", { name: "Deactivate", exact: true })
            .click();
          await accountRow
            .getByRole("button", { name: "Activate", exact: true })
            .click();
        }
        await accountRow.getByText("Active", { exact: true }).waitFor();
        await click("Cost Centres");
        if (!i) {
          await p.locator("input[name=code]").fill("FIX-CC");
          await p.locator("input[name=name]").fill("Synthetic centre");
          await p
            .locator("input[name=department]")
            .fill(process.env.FIX_DEPARTMENT);
          await click("Create cost centre");
        }
        await p
          .getByText(/FIX-CC · Synthetic centre/)
          .first()
          .waitFor();
        await click("Journals");
        const journal = p
          .getByRole("row")
          .filter({ hasText: "Chrome journal" });
        if (!i) {
          await p.locator("[name=entry_date]").fill("2026-12-01");
          await p.locator("[name=description]").fill("Chrome journal");
          await p
            .locator("[name=debit_account]")
            .selectOption({ label: "FIX-A · Synthetic asset" });
          await p
            .locator("[name=credit_account]")
            .selectOption({ label: "FIX-R · Synthetic income" });
          await p.locator("[name=credit_centre]").selectOption({ index: 1 });
          await p.locator("[name=amount]").fill("15.00");
          await click("Save draft");
          await journal
            .getByRole("button", { name: "Submit", exact: true })
            .click();
          await journal.getByText("submitted", { exact: true }).waitFor();
        } else {
          await journal
            .getByRole("button", { name: "Approve", exact: true })
            .click();
          await journal
            .getByRole("button", { name: "Post", exact: true })
            .click();
          await journal.getByText("posted", { exact: true }).waitFor();
        }
        console.log("PASS journal", i);
        await click("Accounts Payable");
        if (!i) {
          await p
            .getByLabel("Customer or supplier", { exact: true })
            .selectOption({ value: process.env.FIX_SUPPLIER });
          for (const [name, value] of Object.entries({
            "Invoice number": "FIX-AP",
            "Invoice date": "2026-12-01",
            "Due date": "2026-12-03",
            "Planned payment date": "2026-12-20",
            "Evidence reference": "DOC-X",
            "Line 1 description": "Fixture",
            "Line 1 quantity": "0.5",
            "Line 1 unit price": "0.01",
            Description: "Browser fixture",
          }))
            await p.getByLabel(name, { exact: true }).fill(value);
          await click("Register supplier invoice");
          await p.getByText("Planned 2026-12-20").waitFor();
          await p.getByRole("row").filter({hasText:"FIX-AP"}).getByText("Payment plan / evidence").click();
          await p.getByLabel("New payment date").fill("2026-12-21");
          await p
            .getByLabel("Schedule reason")
            .fill("Synthetic date correction");
          await click("Save schedule");
          await p.getByText("Planned 2026-12-21").waitFor();
          await p.getByLabel("Supplier invoice file").setInputFiles({
            name: "example.pdf",
            mimeType: "application/pdf",
            buffer: Buffer.from("%PDF-Synthetic"),
          });
          await click("Upload evidence");
          await p.getByText("Download evidence").waitFor();
          await click("Submit for approval");
          await p
            .getByRole("cell", { name: "submitted", exact: true })
            .waitFor();
        } else {
          await p.getByText("Planned 2026-12-15").waitFor();
          await p.getByRole("row").filter({hasText:"FIX-AP"}).getByText("Payment plan / evidence").click();
          await p.getByText(/Revision 1 · 2026-12-21/).waitFor();
          const [invoiceDownload] = await Promise.all([
            p.waitForEvent("download"),
            p.getByText("Download evidence").click(),
          ]);
          if (
            (await readFile(await invoiceDownload.path(), "utf8")) !==
            "%PDF-Synthetic"
          )
            throw Error("Invoice evidence changed");
          if (await p.getByText("Save schedule").count())
            throw Error("Unexpected scheduling permission");
          await click("Approve");
          await p
            .getByRole("cell", { name: "approved", exact: true })
            .waitFor();
          await click("Post");
          await p.getByRole("cell", { name: /^(posted|overdue)$/ }).waitFor();
        }
        console.log("PASS AP", i);
        const allocate = async () => {
          await p
            .getByLabel("Finance report", { exact: true })
            .selectOption("unallocated");
          await p.getByLabel("Report as of date").fill("2026-12-31");
          await click("Run report");
          await click("Use voucher");
          await p.getByLabel("Invoice to allocate").selectOption({ index: 1 });
          await p.getByLabel("Allocation amount").fill("0.01");
          await click("Allocate");
          await p.getByRole("cell", { name: "paid", exact: true }).waitFor();
        };
        if (i) {
          await allocate();
          await p.getByLabel("Finance report", { exact: true }).selectOption("allocation-history");
          await click("Run report");
          await click("Reverse allocation");
          await p.getByRole("cell", { name: /^(posted|overdue)$/ }).waitFor();
          await allocate();
          console.log("PASS supplier allocation reversal and reallocation");
        }
        await click("Accounts Receivable");
        if (!i) {
          await p.getByLabel("New debtor code").fill("FIX-D");
          await p.getByLabel("New debtor name").fill("Synthetic customer");
          await click("Create debtor account");
          await p
            .getByLabel("Customer or supplier", { exact: true })
            .selectOption({ index: 1 });
          for (const [label, value] of Object.entries({
            "Invoice number": "FIX-AR1",
            "Invoice date": "2026-12-01",
            "Due date": "2026-12-03",
            "Line 1 description": "Synthetic service",
            "Line 1 quantity": "1",
            "Line 1 unit price": "0.01",
            Description: "Test",
          }))
            await p.getByLabel(label, { exact: true }).fill(value);
          await click("Create receivable");
          await p.getByRole("cell", { name: "draft", exact: true }).waitFor();
        } else {
          await click("Approve");
          await click("Post");
          await p.getByRole("cell", { name: /^(posted|overdue)$/ }).waitFor();
          await allocate();
          await p
            .getByLabel("Finance report", { exact: true })
            .selectOption("allocation-history");
          await click("Run report");
          await click("Reverse allocation");
          await p.getByRole("cell", { name: /^(posted|overdue)$/ }).waitFor();
          await allocate();
        }
        console.log("PASS AR", i);
        for (const report of [
          "Profit and Loss",
          "Balance Sheet",
          "Cash Flow",
        ]) {
          await click(report);
          await p
            .getByText(
              report === "Profit and Loss"
                ? /Revenue [\d.]+ · Expenses .*Net result/
                : report === "Balance Sheet"
                  ? /Assets .*Difference/
                  : /Net movement in configured cash and bank accounts/,
            )
            .first()
            .waitFor();
          if (report === "Balance Sheet") await p.getByText(/Unexplained ledger difference 0\.00/).waitFor();
          if (report === "Cash Flow") await p.getByText(/Closing posted net .*Ledger difference 0\.00/).waitFor();
        }
        console.log("PASS reports", i);
        await click("Trial Balance");
        await click("Load trial balance");
        await click("FIX-A");
        await p.getByText("FIX-J2", { exact: true }).first().waitFor();
        const row = p.getByRole("row").filter({ hasText: "V-TEST-payment" });
        await row.locator("summary").click();
        await row.getByText(/Journal totals/).waitFor();
        if (!i) await row.getByText(/Voucher TEST-payment/).waitFor();
        else if (await row.getByText(/Voucher TEST-payment/).count())
          throw Error("Unauthorized voucher detail");
        if (!i) {
          const [dl] = await Promise.all([
            p.waitForEvent("download"),
            p.getByText("Export all matching entries").click(),
          ]);
          const data = await readFile(await dl.path(), "utf8");
          if (!data.includes("FIX-J1") || !data.includes("FIX-J2"))
            throw Error("Incomplete export");
        } else if (await p.getByText("Export all matching entries").count())
          throw Error("Unauthorized export");
        console.log("PASS ledger", i);
        if (!i) {
          await click("Voucher Reconciliation");
          await p.getByText("TEST-payment · Matched").waitFor();
        } else if (await p.getByRole("button", { name: "Voucher Reconciliation" }).count()) {
          throw Error("Unauthorized voucher report");
        }
        await click("Reconciliation Exceptions");
        // Both fixture journals deliberately lack upstream references.
        for (const number of ["FIX-J1", "FIX-J2"]) {
          await p.getByText(number + " · Unlinked", {exact: true}).waitFor();
        }
        await p.getByText(/Exception \/ manual \/ Orphan/).first().waitFor();
        await click("Bank & Reconciliation");
        if (!i) {
          await p
            .locator("input[type=file]")
            .first()
            .setInputFiles({
              name: "map.csv",
              mimeType: "text/csv",
              buffer: Buffer.from(
                [
                  "Booked;reference;description;debit;credit",
                  "01/12/2026;R123;Example;20.00;0",
                  "",
                ].join(String.fromCharCode(10)),
              ),
            });
          await p.getByLabel("Statement separator").selectOption("semicolon");
          await p.getByLabel("Statement date format").selectOption("dmy");
          await p.getByText("Map custom CSV headers").click();
          await p.locator("input[name=column_date]").fill("Booked");
          await click("Validate and import");
          const match = p.getByLabel("Journal match for R123");
          await match.selectOption({ index: 1 });
          await click("Match");
          await p.getByLabel("Replacement journal").selectOption({ index: 1 });
          await p
            .getByPlaceholder("Correction reason")
            .fill("Synthetic correction");
          await Promise.all([
            p.waitForResponse(
              (r) => r.url().includes("/match/") && r.status() === 200,
            ),
            click("Correct match"),
          ]);
        } else {
          await p
            .getByLabel("Reconciliation reason for R123")
            .fill("Synthetic verification");
          await click("Reconcile");
          await p
            .getByRole("cell", { name: "reconciled", exact: true })
            .waitFor();
        }
        if (!i) {
          await click("Accounts Payable");
          await click("Import AP draft");
          const imported = p.getByRole("row").filter({hasText: "WEB-IMPORT"});
          await imported.getByText("Payment plan / evidence").click();
          await p.getByLabel("New payment date").fill("2026-12-15");
          await p.getByLabel("Schedule reason").fill("Synthetic imported schedule");
          await click("Save schedule");
          await imported.getByText("Planned 2026-12-15").waitFor();
          console.log("PASS Procurement import and schedule");
        }
        await p.waitForLoadState("networkidle");
        if (errors.length) throw Error(errors.join(", "));
        console.log("PASS role", i);
      } catch (e) {
        console.error("Finance smoke failure for role", i, errors, (await p.locator("body").innerText()).slice(-550));
        throw e;
      }
    }
    // Revisit the original two authenticated sessions after the independent poster
    // has released the transfer. Match each bank leg to the same contra journal.
    for (const [i, {p, errors}] of sessions.slice(0, 2).entries()) {
      await p.getByRole("button", { name:"Bank & Reconciliation", exact:true }).click();
      await p.getByRole("button", { name:"Refresh", exact:true }).first().click();
      await p.waitForLoadState("networkidle");
      for (const [account, ref, amounts] of [
        [process.env.FIX_SOURCE, "WEB-OUT", "0,3.25"],
        [process.env.FIX_DESTINATION, "WEB-IN", "3.25,0"],
      ]) {
        await p.getByRole("combobox", {name:/^Bank account/i}).selectOption(account);
        await p.waitForLoadState("networkidle");
        const row = p.getByRole("row").filter({hasText:ref});
        if (!i) {
          await p.locator('input[name="file"]').setInputFiles({
            name:ref+".csv", mimeType:"text/csv",
            buffer:Buffer.from("date,reference,description,debit,credit\n2026-12-10,"+ref+",Synthetic transfer,"+amounts+"\n"),
          });
          await p.locator("[name=delimiter]").selectOption("comma");
          await p.locator("[name=date_format]").selectOption("iso");
          const dateColumn = p.locator("[name=column_date]");
          if (await dateColumn.inputValue()) {
            if (!await dateColumn.isVisible()) await p.getByText("Map custom CSV headers").click();
            await dateColumn.fill("");
          }
          await p.getByRole("button", { name:"Validate and import" }).click();
          const match = p.getByLabel("Journal match for "+ref);
          const option = match.locator("option").filter({ hasText:"V-CON-" });
          await match.selectOption(await option.getAttribute("value"));
          await row.getByRole("button", {name:"Match",exact:true}).click();
          await row.getByText("matched", {exact:true}).waitFor();
        } else {
          await p.getByLabel("Reconciliation reason for "+ref).fill("Synthetic contra confirmation");
          await row.getByRole("button", {name:"Reconcile",exact:true}).click();
          await row.getByText("reconciled",{exact:true}).waitFor();
        }
        console.log("PASS contra leg", ref, i);
      }
      if (errors.length) throw Error(errors.join(", "));
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e.message.slice(0, 400));
  process.exitCode = 1;
});
