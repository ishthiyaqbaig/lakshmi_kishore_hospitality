import { useCallback, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";

type Row = {
  id: string;
  status?: string;
  voucher_number?: string;
  voucher_type?: string;
  movement_type?: string;
  amount?: string;
  description?: string;
  original_journal_id?: string;
  adjustment_status?: string;
  reason?: string;
};
type Permission = (resource: string, action: string) => boolean;

async function getRows(path: string): Promise<Row[]> {
  const response = await apiRequest<Row[] | { results: Row[] }>(path);
  return Array.isArray(response.data) ? response.data : response.data.results;
}

export function SpecializedVoucherSubmit({
  kind,
  id,
  allowed,
  onSubmitted,
}: {
  kind: "receipt" | "payment" | "contra";
  id: string;
  allowed: Permission;
  onSubmitted: () => void | Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (!allowed("voucher", "submit")) return null;
  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const values = Object.fromEntries(
      new FormData(event.currentTarget).entries(),
    );
    try {
      await apiRequest(`/finance/${kind}-vouchers/${id}/submit/`, {
        method: "POST",
        body: JSON.stringify(values),
      });
      await onSubmitted();
    } catch {
      setError(
        "Voucher could not enter the approval workflow. Verify its open period and account mappings.",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <form onSubmit={submit} className="space-y-2 rounded border p-3">
      <strong className="text-sm">Send draft to approval workflow</strong>
      <div className="grid gap-2 md:grid-cols-3">
        <label className="text-sm">
          Open period ID
          <input
            required
            name="period_id"
            className="mt-1 w-full rounded border p-2"
          />
        </label>
        {kind !== "contra" && (
          <>
            <label className="text-sm">
              Debit account ID
              <input
                required
                name="debit_account_id"
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Credit account ID
              <input
                required
                name="credit_account_id"
                className="mt-1 w-full rounded border p-2"
              />
            </label>
          </>
        )}
      </div>
      {error && (
        <p role="alert" className="text-sm text-red-700">
          {error}
        </p>
      )}
      <Button disabled={busy}>
        {busy ? "Submitting…" : "Submit for approval"}
      </Button>
    </form>
  );
}

export function FinanceControlsWorkspace({ allowed }: { allowed: Permission }) {
  const [vouchers, setVouchers] = useState<Row[]>([]);
  const [movements, setMovements] = useState<Row[]>([]);
  const [adjustments, setAdjustments] = useState<Row[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [kind, setKind] = useState("issue");

  const refresh = useCallback(async () => {
    try {
      const [v, m, a] = await Promise.all([
        allowed("voucher", "view")
          ? getRows("/finance/vouchers/")
          : Promise.resolve([]),
        allowed("petty_cash_movement", "view")
          ? getRows("/finance/petty-cash-movements/")
          : Promise.resolve([]),
        allowed("financial_adjustment", "view")
          ? getRows("/finance/financial-adjustments/")
          : Promise.resolve([]),
      ]);
      setVouchers(v);
      setMovements(m);
      setAdjustments(a);
      setError("");
    } catch {
      setError(
        "Finance workflow records could not be loaded. Check the relevant Finance permission.",
      );
    }
  }, [allowed]);
  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function act(path: string, payload: object = {}) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest(path, { method: "POST", body: JSON.stringify(payload) });
      setNotice("Finance workflow action completed.");
      await refresh();
    } catch {
      setError(
        "The action was not completed. Check its status, permission, and approval separation.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function createMovement(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = Object.fromEntries(
      new FormData(event.currentTarget).entries(),
    );
    await act("/finance/petty-cash-movements/", values);
  }

  async function createAdjustment(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    try {
      const lines = JSON.parse(String(form.get("lines")));
      await act("/finance/financial-adjustments/", {
        original_journal_id: form.get("original_journal_id"),
        entry_number: form.get("entry_number"),
        period_id: form.get("period_id"),
        entry_date: form.get("entry_date"),
        reason: form.get("reason"),
        lines,
      });
    } catch {
      setError("Enter valid JSON adjustment lines and all required values.");
    }
  }

  return (
    <div className="space-y-4">
      {error && (
        <p role="alert" className="text-sm text-red-700">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="text-sm text-emerald-700">
          {notice}
        </p>
      )}
      {allowed("voucher", "view") && (
        <Card>
          <h3 className="mb-3 font-semibold">Voucher approval queue</h3>
          {vouchers.length ? (
            vouchers.map((v) => (
              <div
                key={v.id}
                className="flex flex-wrap items-center justify-between gap-2 border-t py-2 text-sm"
              >
                <span>
                  {v.voucher_number ?? v.id} · {v.voucher_type ?? "voucher"} ·{" "}
                  {v.status}
                </span>
                <div className="flex gap-2">
                  {v.status === "submitted" &&
                    allowed("voucher_approval", "approve") && (
                      <Button
                        disabled={busy}
                        onClick={() =>
                          void act(`/finance/vouchers/${v.id}/approve/`)
                        }
                      >
                        Approve
                      </Button>
                    )}
                  {v.status === "submitted" &&
                    allowed("voucher_approval", "reject") && (
                      <Button
                        disabled={busy}
                        onClick={() =>
                          void act(`/finance/vouchers/${v.id}/reject/`, {
                            reason: "Rejected in Finance review",
                          })
                        }
                      >
                        Reject
                      </Button>
                    )}
                  {v.status === "approved" &&
                    allowed("voucher_post", "approve") && (
                      <Button
                        disabled={busy}
                        onClick={() =>
                          void act(`/finance/vouchers/${v.id}/post/`)
                        }
                      >
                        Post
                      </Button>
                    )}
                </div>
              </div>
            ))
          ) : (
            <p className="text-sm text-muted">No submitted vouchers.</p>
          )}
        </Card>
      )}
      {allowed("petty_cash_movement", "create") && (
        <Card>
          <h3 className="mb-3 font-semibold">Prepare petty-cash movement</h3>
          <form onSubmit={createMovement} className="grid gap-3 md:grid-cols-3">
            <label className="text-sm">
              Fund ID
              <input
                required
                name="fund_id"
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Open period ID
              <input
                required
                name="period_id"
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Type
              <select
                name="movement_type"
                value={kind}
                onChange={(e) => setKind(e.target.value)}
                className="mt-1 w-full rounded border p-2"
              >
                {[
                  "opening_balance",
                  "issue",
                  "settlement",
                  "return",
                  "replenishment",
                  "cash_count",
                ].map((x) => (
                  <option key={x} value={x}>
                    {x.replaceAll("_", " ")}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm">
              Date
              <input
                required
                type="date"
                name="transaction_date"
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Amount
              <input
                type="number"
                min="0"
                step="0.01"
                name="amount"
                defaultValue="0"
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Counterpart account ID
              <input
                required={kind !== "cash_count"}
                name="counterpart_account_id"
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            {kind === "cash_count" && (
              <label className="text-sm">
                Physical cash
                <input
                  required
                  type="number"
                  min="0"
                  step="0.01"
                  name="physical_cash"
                  className="mt-1 w-full rounded border p-2"
                />
              </label>
            )}
            <label className="text-sm md:col-span-2">
              Description
              <input
                required
                name="description"
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Custodian assignment ID
              <input
                required={["issue", "settlement", "return"].includes(kind)}
                name="custodian_assignment_id"
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Claim or source reference
              <input
                name="source_reference"
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <div>
              <Button disabled={busy}>Save draft</Button>
            </div>
          </form>
        </Card>
      )}
      {movements.length > 0 && allowed("petty_cash_movement", "view") && (
        <Card>
          <h3 className="mb-3 font-semibold">Petty-cash workflow</h3>
          {movements.map((m) => (
            <div
              key={m.id}
              className="flex flex-wrap items-center justify-between gap-2 border-t py-2 text-sm"
            >
              <span>
                {m.movement_type} · {m.amount} · {m.status} · {m.description}
              </span>
              <div className="flex flex-wrap gap-2">
                {m.status === "draft" &&
                  allowed("petty_cash_movement", "submit") && (
                    <Button
                      disabled={busy}
                      onClick={() =>
                        void act(
                          `/finance/petty-cash-movements/${m.id}/submit/`,
                        )
                      }
                    >
                      Submit
                    </Button>
                  )}
                {m.status === "submitted" &&
                  allowed("petty_cash_department_approval", "approve") && (
                    <Button
                      disabled={busy}
                      onClick={() =>
                        void act(
                          `/finance/petty-cash-movements/${m.id}/department-approve/`,
                        )
                      }
                    >
                      Department approve
                    </Button>
                  )}
                {m.status === "department_approved" &&
                  allowed("petty_cash_finance_approval", "approve") && (
                    <Button
                      disabled={busy}
                      onClick={() =>
                        void act(
                          `/finance/petty-cash-movements/${m.id}/approve/`,
                        )
                      }
                    >
                      Finance approve
                    </Button>
                  )}
                {m.status === "approved" &&
                  allowed("petty_cash_post", "approve") && (
                    <Button
                      disabled={busy}
                      onClick={() =>
                        void act(`/finance/petty-cash-movements/${m.id}/post/`)
                      }
                    >
                      Post
                    </Button>
                  )}
                {m.status === "department_approved" &&
                  allowed("petty_cash_finance_approval", "reject") && (
                    <Button
                      disabled={busy}
                      onClick={() =>
                        void act(
                          `/finance/petty-cash-movements/${m.id}/reject/`,
                          { reason: "Rejected in Finance review" },
                        )
                      }
                    >
                      Reject
                    </Button>
                  )}
              </div>
            </div>
          ))}
        </Card>
      )}
      {allowed("financial_adjustment", "create") && (
        <Card>
          <h3 className="mb-3 font-semibold">Prepare financial adjustment</h3>
          <p className="mb-3 text-sm text-muted">
            Adjustment lines must be balanced. Posting is a separate
            permission-controlled action.
          </p>
          <form
            onSubmit={createAdjustment}
            className="grid gap-3 md:grid-cols-3"
          >
            <label className="text-sm">
              Original posted journal ID
              <input
                required
                name="original_journal_id"
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Adjustment number
              <input
                required
                name="entry_number"
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Open period ID
              <input
                required
                name="period_id"
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Entry date
              <input
                required
                type="date"
                name="entry_date"
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm md:col-span-2">
              Reason
              <input
                required
                name="reason"
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm md:col-span-3">
              Journal lines JSON
              <textarea
                required
                name="lines"
                defaultValue={
                  '[{"account_id":"","debit":"0.00","credit":"0.00"},{"account_id":"","debit":"0.00","credit":"0.00"}]'
                }
                className="mt-1 min-h-24 w-full rounded border p-2 font-mono"
              />
            </label>
            <div>
              <Button disabled={busy}>Create adjustment draft</Button>
            </div>
          </form>
        </Card>
      )}
      {adjustments.length > 0 && allowed("financial_adjustment", "view") && (
        <Card>
          <h3 className="mb-3 font-semibold">Financial adjustment approvals</h3>
          {adjustments.map((a) => (
            <div
              key={a.id}
              className="flex flex-wrap items-center justify-between gap-2 border-t py-2 text-sm"
            >
              <span>
                {a.id} · original {a.original_journal_id} ·{" "}
                {a.adjustment_status} · {a.reason}
              </span>
              <div className="flex gap-2">
                {a.adjustment_status === "draft" &&
                  allowed("financial_adjustment", "submit") && (
                    <Button
                      disabled={busy}
                      onClick={() =>
                        void act(
                          `/finance/financial-adjustments/${a.id}/submit/`,
                        )
                      }
                    >
                      Submit
                    </Button>
                  )}
                {a.adjustment_status === "submitted" &&
                  allowed("financial_adjustment_approval", "approve") && (
                    <Button
                      disabled={busy}
                      onClick={() =>
                        void act(
                          `/finance/financial-adjustments/${a.id}/approve/`,
                        )
                      }
                    >
                      Approve
                    </Button>
                  )}
                {a.adjustment_status === "approved" &&
                  allowed("financial_adjustment_post", "approve") && (
                    <Button
                      disabled={busy}
                      onClick={() =>
                        void act(`/finance/financial-adjustments/${a.id}/post/`)
                      }
                    >
                      Post
                    </Button>
                  )}
                {a.adjustment_status === "submitted" &&
                  allowed("financial_adjustment_approval", "reject") && (
                    <Button
                      disabled={busy}
                      onClick={() =>
                        void act(
                          `/finance/financial-adjustments/${a.id}/reject/`,
                          { reason: "Rejected in Finance review" },
                        )
                      }
                    >
                      Reject
                    </Button>
                  )}
              </div>
            </div>
          ))}
        </Card>
      )}
    </div>
  );
}
