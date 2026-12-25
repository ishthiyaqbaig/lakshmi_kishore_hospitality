import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";

type Permission = {
  module_code: string;
  resource_code: string;
  action: string;
};
type Account = {
  id: string;
  code: string;
  name: string;
  is_active: boolean;
  is_postable: boolean;
};
type Period = {
  id: string;
  name: string;
  starts_on: string;
  ends_on: string;
  status: string;
};
type Adjustment = {
  id: string;
  entry_number: string;
  entry_date: string;
  description: string;
  status: string;
  total_debit: string;
  total_credit: string;
  created_by_id: string | null;
  submitted_by_id: string | null;
  approved_by_id: string | null;
  posted_by_id: string | null;
  period: string;
  rejection_reason: string;
  adjustment_original_entry: string | null;
  lines: Array<{ account: string; cost_centre?: string | null; debit: string; credit: string; description: string }>;
};
type RevisionLine = { account: string; cost_centre: string | null; debit: string; credit: string; description: string };

function allowed(
  permissions: readonly Permission[],
  resource: string,
  action: string,
) {
  return permissions.some(
    (permission) =>
      permission.module_code === "FR-FIN" &&
      permission.resource_code === resource &&
      permission.action === action,
  );
}

function rows<T>(data: unknown): T[] {
  if (Array.isArray(data)) return data as T[];
  if (
    data &&
    typeof data === "object" &&
    "results" in data &&
    Array.isArray((data as { results?: unknown }).results)
  )
    return (data as { results: T[] }).results;
  return [];
}

export function FinanceAdjustmentWorkspace({
  permissions,
  userId,
}: {
  permissions: readonly Permission[];
  userId: string | null;
}) {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [periods, setPeriods] = useState<Period[]>([]);
  const [adjustments, setAdjustments] = useState<Adjustment[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [rejectReason, setRejectReason] = useState("");
  const [revising, setRevising] = useState<Adjustment | null>(null);
  const [revisionLines, setRevisionLines] = useState<RevisionLine[]>([]);
  const canView = allowed(permissions, "adjustment", "view");
  const canCreate = allowed(permissions, "adjustment", "create");
  const canUpdate = allowed(permissions, "adjustment", "update");
  const canSubmit = allowed(permissions, "adjustment", "submit");
  const canApprove = allowed(permissions, "adjustment", "approve");
  const canReject = allowed(permissions, "adjustment", "reject");
  const canPost = allowed(permissions, "adjustment", "release");
  const canConfigureAccounts = allowed(permissions, "account", "view");
  const canConfigurePeriods = allowed(permissions, "period", "view");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [adjustmentResponse, accountResponse, periodResponse] =
        await Promise.all([
          canView
            ? apiRequest<unknown>("/finance/adjustments/?page_size=100")
            : Promise.resolve({ data: [] }),
          canConfigureAccounts
            ? apiRequest<unknown>(
                "/finance/accounts/?page_size=100&is_active=true",
              )
            : Promise.resolve({ data: [] }),
          canConfigurePeriods
            ? apiRequest<unknown>("/finance/periods/?page_size=100&status=open")
            : Promise.resolve({ data: [] }),
        ]);
      setAdjustments(rows<Adjustment>(adjustmentResponse.data));
      setAccounts(
        rows<Account>(accountResponse.data).filter(
          (account) => account.is_active && account.is_postable,
        ),
      );
      setPeriods(
        rows<Period>(periodResponse.data).filter(
          (period) => period.status === "open",
        ),
      );
    } catch {
      setError("Adjustment records or Finance setup could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [canConfigureAccounts, canConfigurePeriods, canView]);

  useEffect(() => {
    void load();
  }, [load]);

  async function createAdjustment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form).entries());
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest<Adjustment>("/finance/adjustments/", {
        method: "POST",
        body: JSON.stringify({
          entry_number: values.entry_number,
          period_id: values.period_id,
          entry_date: values.entry_date,
          description: values.description,
          source_reference: values.source_reference,
          adjustment_reason: values.adjustment_reason,
          original_entry_id: values.original_entry_id || null,
          lines: [
            {
              account_id: values.debit_account,
              debit: values.amount,
              credit: "0.00",
            },
            {
              account_id: values.credit_account,
              debit: "0.00",
              credit: values.amount,
            },
          ],
        }),
      });
      setNotice(
        "Adjustment draft created. It is not posted and does not reopen a closed period.",
      );
      form.reset();
      await load();
    } catch {
      setError(
        "Adjustment draft was rejected. Check its reason, reference, open period, accounts, and permissions.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function transition(
    adjustment: Adjustment,
    action: "submit" | "approve" | "reject" | "post",
  ) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest<Adjustment>(
        `/finance/adjustments/${adjustment.id}/${action}/`,
        {
          method: "POST",
          ...(action === "reject"
            ? { body: JSON.stringify({ reason: rejectReason }) }
            : {}),
        },
      );
      setRejectReason("");
      setNotice(
        `Adjustment ${action} recorded. Posting remains separate from approval.`,
      );
      await load();
    } catch {
      setError(
        `Adjustment ${action} failed the server-side permission, separation, balance, or period checks.`,
      );
    } finally {
      setBusy(false);
    }
  }

  async function reviseAdjustment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!revising) return;
    const values = Object.fromEntries(new FormData(event.currentTarget).entries());
    setBusy(true);
    setError("");
    try {
      await apiRequest<Adjustment>(`/finance/adjustments/${revising.id}/`, {
        method: "PATCH",
        body: JSON.stringify({
          entry_date: values.entry_date,
          period_id: values.period_id,
          description: values.description,
          lines: revisionLines.map((line) => ({
            account_id: line.account,
            cost_centre_id: line.cost_centre,
            description: line.description,
            debit: line.debit || "0.00",
            credit: line.credit || "0.00",
          })),
        }),
      });
      setRevising(null);
      setRevisionLines([]);
      setNotice("Rejected adjustment revised as a draft. Submit it again for independent review.");
      await load();
    } catch {
      setError("Adjustment revision failed. Check the open period, accounts, balanced amount, and permissions.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      {canCreate && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Create financial adjustment</h3>
          <p className="text-sm text-muted">
            Closed-period corrections must use a currently open period and
            reference the original posted journal. The original period remains
            closed.
          </p>
          {!accounts.length || !periods.length ? (
            <p className="text-sm text-amber-800">
              Configure active postable accounts and one open period before
              creating an adjustment.
            </p>
          ) : (
            <form
              className="grid gap-3 md:grid-cols-3"
              onSubmit={(event) => void createAdjustment(event)}
            >
              <label className="text-sm">
                Adjustment number
                <input
                  className="mt-1 w-full rounded border p-2"
                  name="entry_number"
                  maxLength={80}
                  required
                />
              </label>
              <label className="text-sm">
                Unique adjustment reference
                <input
                  className="mt-1 w-full rounded border p-2"
                  name="source_reference"
                  maxLength={80}
                  required
                />
              </label>
              <label className="text-sm">
                Open period
                <select
                  className="mt-1 w-full rounded border p-2"
                  name="period_id"
                  required
                >
                  {periods.map((period) => (
                    <option key={period.id} value={period.id}>
                      {period.name} · {period.starts_on} – {period.ends_on}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-sm">
                Adjustment date
                <input
                  className="mt-1 w-full rounded border p-2"
                  name="entry_date"
                  type="date"
                  required
                />
              </label>
              <label className="text-sm">
                Original posted journal ID (optional)
                <input
                  className="mt-1 w-full rounded border p-2"
                  name="original_entry_id"
                />
              </label>
              <label className="text-sm">
                Reason
                <input
                  className="mt-1 w-full rounded border p-2"
                  name="adjustment_reason"
                  maxLength={200}
                  required
                />
              </label>
              <label className="text-sm">
                Description
                <input
                  className="mt-1 w-full rounded border p-2"
                  name="description"
                  maxLength={150}
                  required
                />
              </label>
              <label className="text-sm">
                Debit account
                <select
                  className="mt-1 w-full rounded border p-2"
                  name="debit_account"
                  required
                >
                  {accounts.map((account) => (
                    <option key={account.id} value={account.id}>
                      {account.code} · {account.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-sm">
                Credit account
                <select
                  className="mt-1 w-full rounded border p-2"
                  name="credit_account"
                  required
                >
                  {accounts.map((account) => (
                    <option key={account.id} value={account.id}>
                      {account.code} · {account.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-sm">
                Amount (INR)
                <input
                  className="mt-1 w-full rounded border p-2"
                  name="amount"
                  type="number"
                  min="0.01"
                  step="0.01"
                  required
                />
              </label>
              <Button disabled={busy}>Save adjustment draft</Button>
            </form>
          )}
        </Card>
      )}
      {error && (
        <p
          role="alert"
          className="rounded border border-red-300 p-3 text-sm text-red-800"
        >
          {error}
        </p>
      )}
      {notice && (
        <p
          role="status"
          className="rounded border border-green-300 p-3 text-sm text-green-900"
        >
          {notice}
        </p>
      )}
      <Card className="space-y-3">
        <h3 className="font-semibold">Adjustment review and posting</h3>
        {loading ? (
          <p className="text-sm text-muted">Loading adjustment records…</p>
        ) : !canView ? (
          <p className="text-sm text-muted">
            Adjustment view permission is required.
          </p>
        ) : !adjustments.length ? (
          <p className="text-sm text-muted">
            No financial adjustments have been created.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] text-left text-sm">
              <thead>
                <tr>
                  {[
                    "Number",
                    "Date",
                    "Status",
                    "Debit",
                    "Credit",
                    "Actions",
                  ].map((label) => (
                    <th className="p-2" key={label}>
                      {label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {adjustments.map((adjustment) => {
                  const independentApprover =
                    userId !== adjustment.created_by_id &&
                    userId !== adjustment.submitted_by_id;
                  const independentPoster =
                    userId !== adjustment.created_by_id &&
                    userId !== adjustment.submitted_by_id &&
                    userId !== adjustment.approved_by_id;
                  return (
                    <tr className="border-t" key={adjustment.id}>
                      <td className="p-2">
                        <strong>{adjustment.entry_number}</strong>
                        <div className="max-w-sm text-xs text-muted">
                          {adjustment.description}
                        </div>
                        {adjustment.adjustment_original_entry && <div className="text-xs text-muted">Original posted journal: {adjustment.adjustment_original_entry}</div>}
                      </td>
                      <td className="p-2">{adjustment.entry_date}</td>
                      <td className="p-2">{adjustment.status}</td>
                      <td className="p-2">{adjustment.total_debit}</td>
                      <td className="p-2">{adjustment.total_credit}</td>
                      <td className="p-2">
                        <div className="flex flex-wrap gap-2">
                          {adjustment.status === "draft" && canSubmit && (
                            <Button
                              type="button"
                              disabled={busy}
                              onClick={() =>
                                void transition(adjustment, "submit")
                              }
                            >
                              Submit
                            </Button>
                          )}
                          {adjustment.status === "rejected" && canUpdate && (
                            <Button type="button" disabled={busy} onClick={() => { setRevising(adjustment); setRevisionLines(adjustment.lines.map((line) => ({ account: line.account, cost_centre: line.cost_centre ?? null, debit: line.debit, credit: line.credit, description: line.description }))); }}>
                              Revise rejected adjustment
                            </Button>
                          )}
                          {adjustment.status === "submitted" &&
                            canApprove &&
                            independentApprover && (
                              <Button
                                type="button"
                                disabled={busy}
                                onClick={() =>
                                  void transition(adjustment, "approve")
                                }
                              >
                                Approve
                              </Button>
                            )}
                          {adjustment.status === "submitted" &&
                            canReject &&
                            independentApprover && (
                              <>
                                <input
                                  aria-label={`Rejection reason ${adjustment.entry_number}`}
                                  className="rounded border p-2"
                                  value={rejectReason}
                                  onChange={(event) =>
                                    setRejectReason(event.target.value)
                                  }
                                  placeholder="Rejection reason"
                                />
                                <Button
                                  type="button"
                                  variant="danger"
                                  disabled={busy || !rejectReason.trim()}
                                  onClick={() =>
                                    void transition(adjustment, "reject")
                                  }
                                >
                                  Reject
                                </Button>
                              </>
                            )}
                          {adjustment.status === "approved" &&
                            canPost &&
                            independentPoster && (
                              <Button
                                type="button"
                                disabled={busy}
                                onClick={() =>
                                  void transition(adjustment, "post")
                                }
                              >
                                Post
                              </Button>
                            )}
                          {!canSubmit && adjustment.status === "draft" && (
                            <span className="text-xs text-muted">
                              Submit permission required
                            </span>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {revising && (
        <Card className="space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold">Revise adjustment · {revising.entry_number}</h3>
            <Button type="button" onClick={() => setRevising(null)}>Cancel</Button>
          </div>
          <p className="text-sm text-muted">Rejection: {revising.rejection_reason || "See audit history"}</p>
          <form onSubmit={reviseAdjustment} className="grid gap-3 sm:grid-cols-2">
            <label>Open period<select name="period_id" required defaultValue={revising.period} className="mt-1 w-full rounded border p-2">{periods.map((period) => <option key={period.id} value={period.id}>{period.name} · {period.starts_on} to {period.ends_on}</option>)}</select></label>
            <label>Adjustment date<input name="entry_date" type="date" required defaultValue={revising.entry_date} className="mt-1 w-full rounded border p-2" /></label>
            <label className="sm:col-span-2">Description<input name="description" required maxLength={500} defaultValue={revising.description} className="mt-1 w-full rounded border p-2" /></label>
            <div className="space-y-2 sm:col-span-2"><h4 className="font-semibold">Adjustment lines</h4>{revisionLines.map((line, index) => <div key={index} className="grid gap-2 border-t pt-2 sm:grid-cols-5"><label className="sm:col-span-2">Account<select required value={line.account} onChange={(event) => setRevisionLines((current) => current.map((item, row) => row === index ? { ...item, account: event.target.value } : item))} className="mt-1 w-full rounded border p-2">{accounts.map((account) => <option key={account.id} value={account.id}>{account.code} · {account.name}</option>)}</select></label><label>Debit<input type="number" min="0" step="0.01" value={line.debit} onChange={(event) => setRevisionLines((current) => current.map((item, row) => row === index ? { ...item, debit: event.target.value } : item))} className="mt-1 w-full rounded border p-2" /></label><label>Credit<input type="number" min="0" step="0.01" value={line.credit} onChange={(event) => setRevisionLines((current) => current.map((item, row) => row === index ? { ...item, credit: event.target.value } : item))} className="mt-1 w-full rounded border p-2" /></label><label>Description<input value={line.description} onChange={(event) => setRevisionLines((current) => current.map((item, row) => row === index ? { ...item, description: event.target.value } : item))} className="mt-1 w-full rounded border p-2" /></label><Button type="button" variant="danger" disabled={revisionLines.length <= 2} onClick={() => setRevisionLines((current) => current.filter((_, row) => row !== index))}>Remove line</Button></div>)}<Button type="button" onClick={() => setRevisionLines((current) => [...current, { account: accounts[0]?.id ?? "", cost_centre: null, debit: "0.00", credit: "0.00", description: "" }])}>Add line</Button></div>
            <Button type="submit" disabled={busy}>Save revised draft</Button>
          </form>
        </Card>
      )}
    </div>
  );
}
