import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { apiRequest } from "@/lib/api/client";

type VoucherType = "receipt" | "payment" | "contra";
type Account = {
  id: string;
  code: string;
  name: string;
  account_type: string;
  is_active: boolean;
  is_postable: boolean;
};
type AccountPage = { results: Account[] };

function accountRows(data: Account[] | AccountPage) {
  return Array.isArray(data) ? data : (data.results ?? []);
}

export function FinanceDraftVoucherWorkflow({
  voucherType,
  voucherId,
  workflowStatus,
  workflowJournalId,
  canSubmit,
  canApprove,
  canReject,
  canPost,
  onChanged,
}: {
  voucherType: VoucherType;
  voucherId: string;
  workflowStatus: string;
  workflowJournalId: string | null;
  canSubmit: boolean;
  canApprove: boolean;
  canReject: boolean;
  canPost: boolean;
  onChanged: () => Promise<void>;
}) {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [debitAccountId, setDebitAccountId] = useState("");
  const [creditAccountId, setCreditAccountId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (!canSubmit || voucherType === "contra") return;
    let active = true;
    void apiRequest<AccountPage | Account[]>(
      "/finance/accounts/?is_active=true&is_postable=true&page_size=100",
    )
      .then((response) => {
        if (active)
          setAccounts(
            accountRows(response.data).filter(
              (account) => account.is_active && account.is_postable,
            ),
          );
      })
      .catch(() => {
        if (active)
          setError("Account choices require Finance account view access.");
      });
    return () => {
      active = false;
    };
  }, [canSubmit, voucherType]);

  async function act(action: "submit" | "approve" | "reject" | "post") {
    const reason =
      action === "reject"
        ? (window.prompt("Reason for rejecting this voucher")?.trim() ?? "")
        : "";
    if (action === "reject" && !reason) return;
    if (
      action === "submit" &&
      voucherType !== "contra" &&
      (!debitAccountId || !creditAccountId)
    ) {
      setError("Select both ledger accounts before submitting.");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest(
        `/finance/${voucherType}-vouchers/${voucherId}/${action}/`,
        {
          method: "POST",
          body: JSON.stringify(
            action === "submit"
              ? {
                  debit_account_id: debitAccountId,
                  credit_account_id: creditAccountId,
                }
              : action === "reject"
                ? { reason }
                : {},
          ),
        },
      );
      setNotice(`Voucher ${action} recorded.`);
      await onChanged();
    } catch {
      setError(
        `Voucher could not be ${action}d. Check the period, account mapping, state and permission.`,
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      className="space-y-2 rounded border p-3"
      aria-label="Voucher approval and posting"
    >
      <h4 className="font-medium">Approval and ledger posting</h4>
      <p className="text-sm text-muted">
        Journal state: {workflowStatus}.{" "}
        {workflowJournalId
          ? `Journal ${workflowJournalId}`
          : "No journal submitted"}
      </p>
      {canSubmit && workflowStatus === "draft" && voucherType !== "contra" && (
        <div className="grid gap-2 sm:grid-cols-2">
          <label className="text-sm">
            Debit account
            <select
              value={debitAccountId}
              onChange={(event) => setDebitAccountId(event.target.value)}
              className="mt-1 w-full rounded border p-2"
            >
              <option value="">Select account</option>
              {accounts.map((account) => (
                <option key={account.id} value={account.id}>
                  {account.code} · {account.name} ({account.account_type})
                </option>
              ))}
            </select>
          </label>
          <label className="text-sm">
            Credit account
            <select
              value={creditAccountId}
              onChange={(event) => setCreditAccountId(event.target.value)}
              className="mt-1 w-full rounded border p-2"
            >
              <option value="">Select account</option>
              {accounts.map((account) => (
                <option key={account.id} value={account.id}>
                  {account.code} · {account.name} ({account.account_type})
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      {canSubmit && workflowStatus === "draft" && (
        <Button
          type="button"
          disabled={busy}
          onClick={() => void act("submit")}
        >
          Submit for approval
        </Button>
      )}
      {canApprove && workflowStatus === "submitted" && (
        <Button
          type="button"
          disabled={busy}
          onClick={() => void act("approve")}
        >
          Approve
        </Button>
      )}
      {canReject && workflowStatus === "submitted" && (
        <Button
          type="button"
          variant="secondary"
          disabled={busy}
          onClick={() => void act("reject")}
        >
          Reject
        </Button>
      )}
      {canPost && workflowStatus === "approved" && (
        <Button type="button" disabled={busy} onClick={() => void act("post")}>
          Post journal
        </Button>
      )}
      {error && (
        <p className="text-sm text-red-700" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="text-sm text-green-800" role="status">
          {notice}
        </p>
      )}
    </section>
  );
}
