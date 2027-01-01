import { useEffect, useState } from "react";
import { extractApiErrorMessage } from "@/features/administration/api";
import { apiRequest, apiRequestLive } from "@/lib/api/client";
import { Decisions, TaxPanel } from "./FinanceGovernance";

const bindingFields = {
  billing: "Invoice ID / contract, debtor_id, number, currency, amount, due_date, gross_with_separate_settlements. Automatic intake additionally requires automatic, grant and schedule.",
  billing_journals: "Event ID / digest, date, kind, currency and components keyed by mapping name.",
  limits: "Finance user ID / approval policy ID / exact policy terms, from, until, maximum and optional delegated_by.",
  settlements: "Expense ID / contract, lookup, provider_reference and journal_id. Provider verification is separate.",
  corrections: "Return movement ID / reference, advance and amount. Or petty cash journal ID / reference, source, amount, date and reason. Provider returns require external evidence.",
  tax_inputs: "ar, ap or credit / source ID / contract and tax register inputs. Invoice sources require system, reference, invoice and line or classification details. Independent legal review required.",
  reporting: "Use cash_codes, cash_scope_verified, department_allocations and statements.",
  routing: "financial_adjustment / reference and ordered steps with after_seconds and principals.",
};

type RegisterItem = {code:string; label:string; authority:string; latest:string; version:number|null; active:number|null};
const terms = {
  register: ["document_reference", "document_sha256", "change_reason", "evidence_reference"],
  binding: ["category", "revision", "digest"],
  tax: ["jurisdiction", "category", "basis", "calculation_reference"],
  approval: [
    "stage",
    "role_reference",
    "limit_reference",
    "delegation",
    "escalation",
  ],
  cash_flow: ["source_reference", "classification"],
  mapping: ["source_system","component","debit_code","credit_code"],
  numbering: ["voucher_type","prefix","first","width"],
};
const paths = {
  "Expense Settlements": "expense-settlements",
  "Year Reviews": "year-reviews",
  "Bank Corrections": "bank-corrections",
  "Account Reconciliation": "reports/account-reconciliation",
  "Expense Reconciliation": "reports/expense-reconciliation",
  "Voucher Reconciliation": "reports/voucher-reconciliation",
  "Reconciliation Exceptions": "reports/reconciliation-exceptions",
  "Finance Policies": "policy-proposals",
  "Expense Authorities": "expense-authority-requests",
  "Period Reviews": "reopen-requests",
  "Tax Reporting": "reports/tax",
};
type Section = keyof typeof paths;
type Row = Record<string, string | boolean | number | null>;
type PolicyRevision = {
  id: string;
  name: string;
  kind: keyof typeof terms;
  owner_reference: string;
  effective_from: string;
  effective_until: string | null;
  terms: Record<string, unknown>;
};
type Props = {
  section: string;
  allowed: (resource: string, action: string) => boolean;
};

export function FinanceReviewWorkspace({ section, allowed }: Props) {
  const [rows, setRows] = useState<Row[]>([]);
  const [revision, reload] = useState(0);
  const [catalog, setCatalog] = useState<Row[] | null>(null);
  const [kind, setKind] = useState<keyof typeof terms>("tax");
  const [replacement, setReplacement] = useState<PolicyRevision | null>(null);
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState(false);
  const [dates, setDates] = useState("");
  const authority = section === "Expense Authorities";
  const policy = section === "Finance Policies";
  const integrations = section === "Reconciliation Exceptions" && allowed("journal_entry", "view");
  const [registerRows, setRegisterRows] = useState<RegisterItem[]>([]);
  const [reportFilter, setReportFilter] = useState("All");
  useEffect(() => {
    if (!policy) return;
    let live = true;
    setRegisterRows([]);
    apiRequestLive<RegisterItem[]>("/finance/policy-register/").then(({data}) => {
      if (live) setRegisterRows(data);
    }).catch(() => { if (live) setError("Policy register unavailable."); });
    return () => { live = false; };
  }, [policy, revision]);
  const request = policy || integrations ? apiRequestLive : apiRequest;
  const tax = section === "Tax Reporting";
  const correction = section === "Year Reviews" ? "year_reopen" : section === "Bank Corrections" ? "bank_correction" : "";
  const accounts = section === "Account Reconciliation";
  const register = tax && allowed("tax_register", "view");
  const path = register
    ? "/finance/tax-register/" + dates
    : "/finance/" + paths[section as Section] + "/" + (accounts ? dates : integrations ? "?integrations=1&full=1" : "");
  const review = authority ? "expense_authority_review" : "period_reopen";
  useEffect(() => {
    let current = true;
    setLoading(true);
    setError("");
    request<Row[] | Row>(path)
      .then(({ data }) => {
        if (current) setRows(Array.isArray(data) ? data : [data]);
      })
      .catch(() => {
        if (current) {
          setRows([]);
          setError("Could not load records. Check your access and retry.");
        }
      })
      .finally(() => {
        if (current) setLoading(false);
      });
    return () => {
      current = false;
    };
  }, [path, request, revision]);

  async function send(url: string, data: object, method = "POST") {
    if (busy) return;
    setBusy(true);
    setNotice("");
    setError("");
    try {
      const response = await request<{status?: string}>(url, { method, body: JSON.stringify(data) });
      setNotice(response.data?.status === "dead" ? "Retry failed. The event remains quarantined." :
        response.data?.status === "pending" ? "Posting remains pending. Review the source or mappings." :
        "Saved. Review the updated history below.");
      setPage(0);
      reload((v) => v + 1);
    } catch (error) {
      setError(extractApiErrorMessage(error));
    } finally {
      setBusy(false);
    }
  }
  const filtered = rows.filter(
    (row) =>
      (!integrations || reportFilter === "All" || row.classification === reportFilter ||
        (reportFilter === "History" && Array.isArray(row.reviews) && row.reviews.length > 0) ||
        (Array.isArray(row.categories) && row.categories.includes(reportFilter))) &&
      (!policy ||
        !pending ||
        ["SUBMITTED", "UNDER_REVIEW", "APPROVED"].includes(
          String(row.lifecycle),
        )) &&
      JSON.stringify(row).toLowerCase().includes(query.toLowerCase()),
  );
  const input = (key: string, type = "text", required = true) => (
    <label key={key} className="text-sm capitalize">
      {key.replaceAll("_", " ")}
      <input
        name={key}
        type={type}
        required={required}
        defaultValue={String(
          replacement?.terms[key] ??
          (key === "name" ? replacement?.name :
            key === "effective_from" ? replacement?.effective_from :
            key === "effective_until" ? replacement?.effective_until : undefined) ??
          "",
        )}
        className="block w-full rounded border p-2"
        step={type === "number" ? "0.01" : undefined}
        min={type === "number" ? "0.01" : undefined}
      />
    </label>
  );
  const button = "rounded bg-teal-800 px-3 py-2 text-white disabled:opacity-50";
  return (
    <section className="space-y-4 rounded border p-4">
      <h3 className="font-semibold">{section}</h3>
      {section==="Expense Settlements" && allowed("expense_payout","release") && allowed("journal_entry","view") && (
        <form className="flex flex-wrap items-end gap-3" onSubmit={e=>{
          e.preventDefault();
          void send(path,{expense_id:new FormData(e.currentTarget).get("expense_id")});
        }}>
          {input("expense_id")}
          <button disabled={busy} className={button}>Import verified settlement</button>
          <p>This checks provider evidence against the posted expense journal. No payment is sent.</p>
        </form>
      )}
      {accounts && (
        <form className="flex flex-wrap items-end gap-3" onSubmit={e => {
          e.preventDefault();
          const params = new URLSearchParams();
          new FormData(e.currentTarget).forEach((value,key)=>{if(value) params.set(key,String(value))});
          setDates("?"+params.toString());
          setPage(0);
        }}>
          {input("from","date",false)}{input("to","date",false)}
          <button className={button}>Reconcile posted balances</button>
          <p>Amounts use debit minus credit. Opening journal counts do not establish owner sign-off.</p>
        </form>
      )}
      {correction && <p>{correction==="year_reopen"
        ? "Reopening a year leaves all periods closed. Each period needs a separate review."
        : "A note preserves the match. An approved release returns the line to unmatched for a new review. Neither action changes the ledger."}</p>}
      {correction && allowed(correction,"submit") && (
        <form className="flex flex-wrap items-end gap-3" onSubmit={e=>{
          e.preventDefault();
          void send(path,{action:"submit",...Object.fromEntries(new FormData(e.currentTarget))});
        }}>
          <label>{correction==="year_reopen"?"Closed fiscal year UUID":"Reconciled statement line UUID"}
            <input name="id" className="block rounded border p-2" required />
          </label>
          {correction==="bank_correction" && <label>Correction
            <select name="operation" className="block rounded border p-2">
              <option value="note">Record note only</option>
              {allowed("bank_statement","approve") && <option value="release">Release match</option>}
            </select>
          </label>}
          {input("reason")}
          <button className={button} disabled={busy}>Request review</button>
        </form>
      )}
      {section === "Expense Reconciliation" && (
        <p>
          Compares the latest expense approvals, cost centre, date and amount
          with the accounting journal. Bank payment confirmation is separate.
        </p>
      )}
      {section === "Voucher Reconciliation" && (
        <p>
          Compares posted vouchers with their journal, account totals and
          approval history. Search for Review to see discrepancies and
          reversals.
        </p>
      )}
      {section === "Reconciliation Exceptions" && (
        <p>
          Checks approved invoices for missing posting mappings. Compares posted
          AR/AP invoices with journal lines, source references and reversals.
          {integrations && " Includes Billing acknowledgements, allocation differences, Payroll and payer settlements. Retry only after resolving the reported issue."}
        </p>
      )}
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{error}</p>}
      {policy && (
        <p>
          Correct a proposal by creating a new version with the same name and
          type. Only independently approved and released policies can take
          effect.
          <label className="block">
            <input
              type="checkbox"
              checked={pending}
              onChange={(e) => {
                setPending(e.target.checked);
                setPage(0);
              }}
            />{" "}
            Pending review and release
          </label>
        </p>
      )}
      {policy && <div className="space-y-2">
        <h4>Hospital policy register</h4>
        <p>Document decisions are tracked separately from operational configuration. A signed register entry alone cannot authorize a posting.</p>
        {registerRows.length > 0 && <strong>{registerRows.filter(r => r.active).length} / {registerRows.length} active</strong>}
        {registerRows.map(r => <div key={r.code} className="border-b py-2">
          <button type="button" className="underline" onClick={() => {setQuery(r.code); setPending(false); setPage(0);}}>
            {r.code} {r.label}
          </button> / {r.authority} / {r.latest} {r.version && "v" + r.version}
          {r.active && <span> / active v{r.active}</span>}
        </div>)}
      </div>}
      {integrations && <label>Reconciliation report
        <select className="ml-2 rounded border p-2" value={reportFilter}
          onChange={e => {setReportFilter(e.target.value); setPage(0);}}>
          {["All", "Matched", "Pending", "Failed", "Exception", "Orphan", "Missing posting", "Duplicate",
            "Amount review", "Account review", "Reversal", "Unacknowledged", "History"].map(label =>
            <option key={label}>{label}</option>)}
        </select>
      </label>}
      {policy && allowed("finance_policy", "configure") && (
        <form
          key={replacement?.id ?? "new-policy"}
          className="grid gap-3 sm:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            const values = new FormData(e.currentTarget);
            const raw = String(values.get("rules") ?? "").trim();
            let extra = {};
            const operational = String(values.get("operational") ?? "").trim();
            if (kind === "binding" && operational) {
              try {
                extra = { values: JSON.parse(operational) };
              } catch {
                setError("Enter valid operational configuration JSON.");
                return;
              }
            }
            if (kind === "tax" && raw) {
              try {
                extra = { rules: JSON.parse(raw) };
              } catch {
                setError("Enter valid tax rules JSON.");
                return;
              }
            }
            void send(path, {
              kind,
              name: values.get(kind === "binding" ? "category" : "name"),
              owner_reference: values.get("owner_reference"),
              ...(kind === "register" ? {} : {change_reason: values.get("change_reason"),
                evidence_reference: values.get("evidence_reference")}),
              effective_from: values.get("effective_from"),
              effective_until: values.get("effective_until") || null,
              terms: {
                ...extra,
                ...Object.fromEntries(
                  terms[kind].map((k) => [k, values.get(k)]),
                ),
              },
            });
          }}
        >
          <label>
            Proposal type
            <select
              className="block w-full rounded border p-2"
              value={kind}
              onChange={(e) => {
                setReplacement(null);
                setKind(e.target.value as keyof typeof terms);
              }}
            >
              <option value="register">Policy register decision</option>
              <option value="binding">Configuration release</option>
              <option value="tax">Tax</option>
              <option value="approval">Approval</option>
              <option value="cash_flow">Cash flow</option>
              <option value="mapping">Account mapping</option>
              <option value="numbering">Voucher numbering</option>
            </select>
          </label>
          {kind === "binding" && <div className="col-span-full space-y-2">
            <p>Choose an operational category and supply the documented owner reference.
              For external releases copy the exact revision and digest. For inline revisions enter the full configuration below.</p>
            <button type="button" className={button} disabled={busy} onClick={async () => {
              setCatalog(null);
              setError("");
              try {
                const result = await apiRequestLive<Row[]>("/finance/release-catalog/");
                setCatalog(result.data);
              } catch (error) {
                setError(extractApiErrorMessage(error));
              }
            }}>Load available revisions</button>
            {catalog?.length === 0 && <p>No external revisions available.</p>}
            {catalog?.map(item => <p key={String(item.id)} className="break-all">
              Category {String(item.name)} · revision {String(item.revision)} · reference {String(item.reason)}
              {" "}· {String(item.records)} records · digest <code>{String(item.digest)}</code>
            </p>)}
          </div>}
          {kind === "register" ? <label>Policy identifier
            <select name="name" className="block w-full rounded border p-2" required defaultValue={replacement?.name ?? ""}>
              <option value="">Choose a register entry</option>
              {registerRows.map(r => <option key={r.code} value={r.code}>{r.code} {r.label}</option>)}
            </select>
          </label> : kind !== "binding" && input("name")}
          {replacement && (
            <button type="button" onClick={() => setReplacement(null)}>
              Start a blank proposal
            </button>
          )}
          {input("owner_reference")}
          {kind !== "register" && <>{input("change_reason")}{input("evidence_reference")}</>}
          {input("effective_from", "date")}
          {input("effective_until", "date", false)}
          {terms[kind].map((k) => k === "category" && kind === "binding" ? (
            <label key={k} className="text-sm">Configuration category
              <select name="category" required className="block w-full rounded border p-2"
                defaultValue={String(replacement?.terms.category ?? "")}>
                <option value="">Select a category</option>
                {Object.keys(bindingFields).map(key => <option key={key}>{key}</option>)}
              </select>
            </label>
          ) : input(k, "text", k !== "digest"))}
          {kind === "binding" && <details className="col-span-full text-sm">
            <summary>Configuration fields and record keys</summary>
            {Object.entries(bindingFields).map(([key, description]) =>
              <p key={key}><strong>{key}</strong> - {description}</p>)}
            Use canonical IDs, decimal strings and ISO dates. Omit approval flags and verification results.
          </details>}
          {kind === "binding" && <label className="col-span-full text-sm">
            Complete inline revision (JSON, optional)
            <textarea name="operational" rows={6} className="block w-full rounded border p-2 font-mono"
              defaultValue={replacement?.terms.values ? JSON.stringify(replacement.terms.values, null, 2) : ""} />
            Enter the complete revision. The server derives the digest for inline values.
            Leave blank for a deployment-managed revision. Never enter credentials.
          </label>}
          {kind==="approval" && <small>For adjustments use financial_adjustment. For custody limits use petty_cash_issue. An approved actor and limit binding is required separately.</small>}
          {kind === "cash_flow" && <small>Enter source system/reference exactly as recorded on the journal. Use operating, investing or financing only with documented approval.</small>}
          {kind === "tax" && (
            <label className="sm:col-span-2">
              Tax rules JSON
              <textarea
                className="block w-full rounded border p-2 font-mono"
                name="rules"
                rows={4}
                defaultValue={replacement?.terms.rules
                  ? JSON.stringify(replacement.terms.rules, null, 2)
                  : ""}
              />
              <small>
                Use inclusive or exclusive basis. Supply source (ap or ar),
                contract, currency, treatment, components (decimal strings),
                rounding (half_up, half_even or down) and withholding (null or
                kind, base, threshold and rate). Required before review.
              </small>
            </label>
          )}
          <button className={button} disabled={busy}>
            Submit inactive proposal
          </button>
        </form>
      )}
      {authority && (
        <p>
          Approval records a decision. Applying a change requires a separate
          owner authorization and effective window.
        </p>
      )}
      {authority && allowed("expense_approval_authority", "configure") && (
        <form
          className="grid gap-3 sm:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            const values = new FormData(e.currentTarget);
            const department_id = values.get("department_id");
            void send("/finance/expense-approval-authorities/", {
              approver_id: values.get("approver_id"),
              maximum_amount: values.get("maximum_amount"),
              department_id: department_id || null,
              stage: values.get("stage"),
            });
          }}
        >
          {input("approver_id")}
          {input("maximum_amount", "number")}
          <label>
            Stage
            <select className="block rounded border p-2" name="stage">
              <option value="department">Department</option>
              <option value="finance">Hospital finance</option>
            </select>
          </label>
          {input("department_id", "text", false)}
          <button disabled={busy} className={button}>
            Nominate approver
          </button>
        </form>
      )}
      {authority && allowed("expense_approval_authority", "configure") && (
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            const values = new FormData(e.currentTarget);
            const action = values.get("action");
            void send(
              "/finance/expense-approval-authorities/" +
                encodeURIComponent(String(values.get("authority_id"))) +
                "/",
              action === "limit"
                ? { maximum_amount: values.get("maximum_amount") }
                : { is_active: action === "reactivate" },
              "PATCH",
            );
          }}
        >
          {input("authority_id")}
          <label>
            Change
            <select name="action">
              <option value="revoke">Revoke</option>
              <option value="reactivate">Reactivate</option>
              <option value="limit">Change limit</option>
            </select>
          </label>
          {input("maximum_amount", "number", false)}
          <button className={button} disabled={busy}>
            Request change
          </button>
        </form>
      )}
      <div className="flex gap-2">
        {!tax && (
          <input
            className="min-w-0 rounded border p-2"
            placeholder="Search history"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setPage(0);
            }}
          />
        )}
        <button onClick={() => reload((v) => v + 1)}>Reload</button>
      </div>
      {loading ? (
        <p>Loading…</p>
      ) : register ? (
        <TaxPanel
          value={rows[0]}
          allowed={allowed}
          filter={setDates}
          busy={busy}
          send={send}
        />
      ) : tax ? (
        <p>{rows[0]?.reason}</p>
      ) : !filtered.length && !error ? (
        <p>No matching records.</p>
      ) : (
        filtered.slice(page * 10, page * 10 + 10).map((row) => (
          <article key={String(row.source_key ?? row.id)} className="space-y-2 border-t py-3">
            <strong>
              {String(row.period_name ?? row.name ?? row.action)} ·{" "}
              {String(
                row.decision ??
                  row.status ??
                  (row.lifecycle === "ACTIVE"
                    ? "Active version "
                    : "Inactive version ") + row.version,
              )}
            </strong>
            {section === "Expense Settlements" && row.can_refresh === true &&
              allowed("expense_payout","release") && allowed("journal_entry","view") &&
              <button type="button" disabled={busy} className={button}
                onClick={() => void send(path, {expense_id:row.expense_id, previous_attempt:row.id})}>
                {row.status === "failed" ? "Check for a later verified attempt" : "Refresh bank evidence"}
              </button>}
            {integrations && <p>{String(row.classification)} / {String(row.source ?? "")} / {String(row.categories ?? "")}</p>}
            {integrations && allowed("journal_entry", "release") && !!row.revision && row.classification !== "Matched" &&
              <form className="flex flex-wrap gap-2" onSubmit={event => {
                event.preventDefault();
                const fields = new FormData(event.currentTarget);
                void send(path, {revision: row.revision, reason: fields.get("reason"), evidence: fields.get("evidence")});
              }}>
                <input required name="reason" placeholder="Review reason" maxLength={300} />
                <input required name="evidence" placeholder="Supporting evidence reference" maxLength={300} />
                <button className={button} disabled={busy}>Record review without clearing</button>
              </form>}
            {integrations && allowed("journal_entry", "release") && row.retry === "payroll" &&
              <button className={button} type="button" disabled={busy}
                onClick={() => void send("/finance/payroll-batches/" + row.id + "/post/", {})}>
                Post ready payroll batch
              </button>}
            {integrations && allowed("journal_entry", "release") &&
              (row.retry === "FR-INS" || row.retry === "FR-GOV") &&
              <button className={button} type="button" disabled={busy}
                onClick={() => void send("/finance/settlement-retry/", {source: row.retry, id: row.id})}>
                Retry settlement posting
              </button>}
            {correction && Boolean(row.target) && <p className="break-all">Record {String(row.target)}</p>}
            {correction && row.status==="Awaiting review" && ["approve","reject"].some(a=>allowed(correction,a)) && (
              <form className="flex flex-wrap items-end gap-2" onSubmit={e=>{
                e.preventDefault();
                const action=(e.nativeEvent as SubmitEvent).submitter?.getAttribute("value");
                if(action) void send(path,{action,id:row.id,operation:row.operation,reason:new FormData(e.currentTarget).get("reason")});
              }}>
                {row.operation==="release" && <strong>Release this bank match for rematching</strong>}
                {input("reason")}
                {["approve","reject"].map(action=>allowed(correction,action) &&
                  <button key={action} className={button} disabled={busy} value={action}>{action}</button>)}
              </form>
            )}
            {policy && (
              <>
              {allowed("finance_policy", "configure") && (
                <button type="button" onClick={() => {
                  const proposal = row as unknown as PolicyRevision;
                  setKind(proposal.kind);
                  setReplacement(proposal);
                }}>Prepare replacement version</button>
              )}
              <Decisions
                item={row}
                items={rows}
                allowed={allowed}
                busy={busy}
                send={send}
              />
              </>
            )}
            <p>
              {String(row.reason ?? row.owner_reference ?? row.approver ?? "")}
            </p>
            <details>
              <summary>Details and review history</summary>
              <dl>
                {Object.entries(row).map(([k, v]) => (
                  <div className="break-words text-sm" key={k}>
                    <dt className="font-medium capitalize">
                      {k.replaceAll("_", " ")}
                    </dt>
                    <dd>
                      {typeof v === "object" && v
                        ? JSON.stringify(v)
                        : String(v ?? "—")}
                    </dd>
                  </div>
                ))}
              </dl>
            </details>
            {(row.decision ?? row.status) === "pending" &&
              ["approve", "reject"].map(
                (action) =>
                  allowed(review, action) && (
                    <button
                      className={button + " mr-2 capitalize"}
                      key={action}
                      disabled={busy}
                      onClick={() => {
                        const reason = window
                          .prompt(
                            "Enter a reason to " + action + " this request",
                          )
                          ?.trim();
                        if (
                          reason &&
                          window.confirm(
                            "Confirm " + action + " for this request?",
                          )
                        )
                          void send(path + row.id + "/" + action + "/", {
                            reason,
                          });
                      }}
                    >
                      {action}
                    </button>
                  ),
              )}
            {authority &&
              row.status === "approved" &&
              !row.applied &&
              allowed("expense_authority", "release") && (
                <button
                  className={button}
                  disabled={busy}
                  onClick={() => {
                    if (window.confirm("Apply the authorized change now?"))
                      void send(path + row.id + "/apply/", {});
                  }}
                >
                  Apply approved change
                </button>
              )}
          </article>
        ))
      )}
      {page > 0 && <button onClick={() => setPage(page - 1)}>Previous</button>}
      {(page + 1) * 10 < filtered.length && (
        <button onClick={() => setPage(page + 1)}>Next</button>
      )}
    </section>
  );
}
