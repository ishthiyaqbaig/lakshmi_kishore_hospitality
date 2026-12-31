import { useState } from "react";

type Allow = (resource: string, action: string) => boolean;
type Policy = {
  id: string;
  name: string;
  kind: string;
  version: number;
  lifecycle: string;
  terms: Record<string, unknown>;
  history: { action: string }[];
  effective_from: string;
  effective_until: string | null;
  owner_reference: string;
};
type Entry = {
  id: string;
  source: string;
  source_id: string;
  date: string;
  policy: string;
  version: number | null;
  currency: string;
  result: {
    gross: string;
    gst: string;
    withheld: string;
    net: string;
    payable: string;
  };
  source_check: string;
  gl: string;
};
type Report = {
  billing_sources?: {number:string; date:string; invoice?:string; kind:string; currency:string; tax:string|null; state:string}[];
  technical: string;
  configured_policy: string;
  external_statutory: string;
  totals: Record<string, { gst: string; withheld: string; gross: string }>;
  register: Entry[];
  exceptions: { source_id: string; source_date: string; reason: string }[];
};
const actions: Record<string, string[]> = {
  DRAFT: ["submit", "withdraw"],
  SUBMITTED: ["review", "reject", "withdraw"],
UNDER_REVIEW: ["legal", "approve", "clarify", "reject", "withdraw"],
  ACTIVE: ["suspend", "retire", "revoke"],
  SUSPENDED: ["retire"],
  APPROVED: ["activate", "withdraw"],
  EXPIRED: ["expire"],
};
const resources: Record<string, string> = {
  review: "policy_review",
  reject: "policy_review",
  clarify: "policy_review",
  suspend: "policy_activation",
  retire: "policy_activation",
  revoke: "policy_activation",
  approve: "policy_owner",
  legal: "policy_legal",
  expire: "policy_activation",
  activate: "policy_activation",
};
const button = "rounded bg-teal-800 px-3 py-2 text-white disabled:opacity-50";
export function Decisions({
  item,
  items,
  allowed,
  busy,
  send,
}: {
  item: unknown;
  items: unknown[];
  allowed: Allow;
  busy: boolean;
  send: (url: string, body: object) => Promise<void>;
}) {
  const row = item as Policy;
  const active = (items as Policy[]).find(
    (p) =>
      p.kind === row.kind && p.name === row.name && p.lifecycle === "ACTIVE",
  );
  const [reason, setReason] = useState("");
  const [reviewerId, setReviewerId] = useState("");
  const legal =
    (row.kind === "tax" || (row.kind === "register" && row.name === "POL-009") || (row.kind === "binding" && row.terms.category === "tax_inputs")) && !row.history?.some((e) => e.action === "legal");
  const lifecycleLabels: Record<string, string> = {
    SUBMITTED: "Pending independent review",
    UNDER_REVIEW: legal ? "Pending tax/legal approval" : "Pending Finance owner approval",
    APPROVED: "Approved, pending activation",
    CLARIFICATION_REQUESTED: "Clarification requested",
  };
  const lifecycleLabel = lifecycleLabels[row.lifecycle] ?? row.lifecycle;
  const available = (actions[row.lifecycle] ?? []).filter((a) => {
    if (
      (a === "legal" && !legal) ||
      (a === "approve" && legal) ||
      row.history?.some((e) => e.action === a)
    )
      return false;
    const resource = resources[a];
    return resource
      ? allowed(
          resource,
          resource === "policy_activation" ? "release" : "approve",
        )
      : allowed("finance_policy", "configure");
  });
  return (
    <div className="space-y-2">
      {row.lifecycle && (
        <p>
          Version {row.version} · {lifecycleLabel} · {row.effective_from} –{" "}
          {row.effective_until || "Open end"}
        </p>
      )}
      {row.lifecycle !== "ACTIVE" && (
        <details>
          <summary>Compare current and proposed terms</summary>
          <div className="grid gap-4 sm:grid-cols-2">
            {[active, row].map((v, i) => (
              <div key={i}>
                <strong>{i ? "Proposed" : "Current"}</strong>
                <pre className="whitespace-pre-wrap break-words text-sm">
                  {v
                    ? JSON.stringify(
                        {
                          version: v.version,
                          reference: v.owner_reference,
                          from: v.effective_from,
                          until: v.effective_until,
                          ...v.terms,
                        },
                        null,
                        2,
                      )
                    : "No active version"}
                </pre>
              </div>
            ))}
          </div>
        </details>
      )}
      {(available.length > 0 || (row.lifecycle === "SUBMITTED" && allowed("finance_policy", "configure"))) && (
        <div className="flex flex-wrap gap-2">
          <input
            className="rounded border p-2"
            placeholder="Decision reason"
            aria-label="Decision reason"
            maxLength={1000}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          {row.lifecycle === "SUBMITTED" && allowed("finance_policy", "configure") && (
            <>
              <input className="rounded border p-2" aria-label="Reviewer user ID"
                placeholder="Reviewer user ID" value={reviewerId}
                onChange={(event) => setReviewerId(event.target.value)} />
              <button className={button} disabled={busy || !reason.trim() || !reviewerId.trim()}
                onClick={() => void send("/finance/policy-proposals/" + row.id + "/decisions/", {
                  action: "assign_review", reviewer_id: reviewerId.trim(), reason,
                })}>Assign reviewer</button>
            </>
          )}
          {available.map((a) => (
            <button
              className={button}
              key={a}
              disabled={busy || !reason.trim()}
              onClick={() =>
                void send(
                  "/finance/policy-proposals/" + row.id + "/decisions/",
                  { action: a, reason },
                )
              }
            >
              {a === "legal"
                ? "Tax/legal approval"
                : a === "approve"
                  ? "Owner approval"
                  : a[0].toUpperCase() + a.slice(1) + " policy"}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function TaxPanel({
  value,
  allowed,
  filter,
  busy,
  send,
}: {
  value: unknown;
  allowed: Allow;
  filter: (s: string) => void;
  busy: boolean;
  send: (url: string, body: object) => Promise<void>;
}) {
  const report = value as Report | undefined;
  return (
    <div className="space-y-4">
      {allowed("tax_register", "create") && (
        <form
          className="flex flex-wrap gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            void send(
              "/finance/tax-register/",
              Object.fromEntries(new FormData(e.currentTarget)),
            );
          }}
        >
          <select aria-label="Tax source" name="source_type">
            {allowed("ap_invoice", "view") && (
              <option value="ap">Supplier invoice</option>
            )}
            {allowed("ar_invoice", "view") && (
              <option value="ar">Receivable invoice</option>
            )}
            <option value="credit">Credit note</option>
          </select>
          <input
            required
            name="source_id"
            aria-label="Source UUID"
            placeholder="Source UUID"
            className="rounded border p-2"
          />
          <button disabled={busy} className={button}>
            Calculate from approved source
          </button>
        </form>
      )}
      <form
        className="flex flex-wrap gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          const q = new URLSearchParams();
          new FormData(e.currentTarget).forEach((v, k) => {
            if (v) q.set(k, String(v));
          });
          filter(q.size ? "?" + q.toString() : "");
        }}
      >
        <label>
          From <input name="from" type="date" />
        </label>
        <label>
          To <input name="to" type="date" />
        </label>
        <button>Apply dates</button>
      </form>
      {report && (
        <>
          <p>
            Calculation {report.technical} · Policy {report.configured_policy} ·
            External statutory validation {report.external_statutory}
          </p>
          {Object.entries(report.totals).map(([code, s]) => (
            <p key={code}>
              {code} gross {s.gross} · GST {s.gst} · Withholding {s.withheld}
            </p>
          ))}
          <h4>Tax register</h4>
          <details>
            <summary>Billing invoices and signed note taxes</summary>
            <p>Source reconciliation only. Imported AR may already appear in Finance totals.</p>
            {report.billing_sources?.map(row => <p key={row.kind + row.number}>
              {row.date} / {row.number} {row.invoice} / {row.kind} / {row.currency} {row.tax ?? "unresolved"} / {row.state}
            </p>)}
          </details>
          {report.register.map((r) => (
            <details key={r.id}>
              <summary>
                {r.date} · {r.source} {r.source_id} · {r.policy}{r.version != null && " v" + r.version} ·{" "}
                {r.currency} {r.result.gross} · {r.source_check} / {r.gl}
              </summary>
              <pre className="whitespace-pre-wrap">
                {JSON.stringify(r, null, 2)}
              </pre>
            </details>
          ))}
          <h4>Calculation exceptions</h4>
          {report.exceptions.map((e, i) => (
            <p key={i}>
              {e.source_date} · {e.source_id} · {e.reason}
            </p>
          ))}
        </>
      )}
    </div>
  );
}
