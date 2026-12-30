import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";

type Fund = {
  id: string;
  code: string;
  name: string;
  is_active: boolean;
  ledger_account: string | null;
  ledger_account_code: string | null;
  cost_centre: string | null;
  cost_centre_code: string | null;
};
type Custodian = {
  id: string;
  custodian: string;
  custodian_username: string;
  custodian_name: string;
  created_at: string;
  is_active: boolean;
  revoked_at: string | null;
  revocation_reason: string;
};
type Account = {
  id: string;
  code: string;
  name: string;
  account_type: string;
  is_active: boolean;
  is_postable: boolean;
};
type CostCentre = {
  id: string;
  code: string;
  name: string;
  cash_account: string | null;
  cash_account_code: string | null;
  cost_centre: string | null;
  cost_centre_code: string | null;
  is_active: boolean;
};
type Assignment = {
  id: string;
  custodian_name: string;
  custodian_username: string;
  revoked_at: string | null;
  revoke_reason: string;
};
type PettyCashTransaction = {
  id: string;
  fund_id: string;
  transaction_number: string;
  transaction_type: "funding" | "expense" | "replenishment" | "return";
  transaction_date: string;
  amount: string;
  payee_or_source: string;
  purpose: string;
  status: string;
  journal_entry_id: string | null;
};
type PettyCashReconciliation = {
  id: string;
  fund_id: string;
  count_date: string;
  expected_amount: string;
  counted_amount: string;
  variance_amount: string;
  status: string;
};
type Page<T> = { results: T[] };

function rows<T>(data: T[] | Page<T>) {
  return Array.isArray(data) ? data : (data.results ?? []);
}

export function FinancePettyCashFundWorkspace({
  canView,
  canConfigure,
  canViewCustodian,
  canConfigureCustodian,
  canViewTransactions = false,
  canCreateTransactions = false,
  canSubmitTransactions = false,
  canApproveTransactions = false,
  canRejectTransactions = false,
  canPostTransactions = false,
  canViewReconciliations = false,
  canCreateReconciliations = false,
  canApproveReconciliations = false,
  canRejectReconciliations = false,
}: {
  canView: boolean;
  canConfigure: boolean;
  canViewCustodian: boolean;
  canConfigureCustodian: boolean;
  canViewTransactions?: boolean;
  canCreateTransactions?: boolean;
  canSubmitTransactions?: boolean;
  canApproveTransactions?: boolean;
  canRejectTransactions?: boolean;
  canPostTransactions?: boolean;
  canViewReconciliations?: boolean;
  canCreateReconciliations?: boolean;
  canApproveReconciliations?: boolean;
  canRejectReconciliations?: boolean;
}) {
  const [funds, setFunds] = useState<PettyCashFund[]>([]);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [costCentres, setCostCentres] = useState<CostCentre[]>([]);
  const [assignments, setAssignments] = useState<Assignment[]>([]);
  const [transactions, setTransactions] = useState<PettyCashTransaction[]>([]);
  const [reconciliations, setReconciliations] = useState<
    PettyCashReconciliation[]
  >([]);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [cashAccount, setCashAccount] = useState("");
  const [costCentre, setCostCentre] = useState("");
  const [editing, setEditing] = useState<PettyCashFund | null>(null);
  const [selectedFundId, setSelectedFundId] = useState("");
  const [custodianId, setCustodianId] = useState("");
  const [revokeReason, setRevokeReason] = useState("");
  const [transactionFundId, setTransactionFundId] = useState("");
  const [transactionNumber, setTransactionNumber] = useState("");
  const [transactionType, setTransactionType] =
    useState<PettyCashTransaction["transaction_type"]>("expense");
  const [transactionDate, setTransactionDate] = useState(
    new Date().toISOString().slice(0, 10),
  );
  const [transactionAmount, setTransactionAmount] = useState("");
  const [transactionParty, setTransactionParty] = useState("");
  const [transactionPurpose, setTransactionPurpose] = useState("");
  const [transactionReference, setTransactionReference] = useState("");
  const [debitAccountId, setDebitAccountId] = useState("");
  const [creditAccountId, setCreditAccountId] = useState("");
  const [countDate, setCountDate] = useState(
    new Date().toISOString().slice(0, 10),
  );
  const [countedAmount, setCountedAmount] = useState("");
  const [countNotes, setCountNotes] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    if (!canView) return;
    try {
      const fundResponse = await apiRequest<
        PettyCashFund[] | Page<PettyCashFund>
      >("/finance/petty-cash-funds/?page_size=100");
      setFunds(rows(fundResponse.data));
      if (canConfigure || canCreateTransactions) {
        const [accountResult, centreResult] = await Promise.allSettled([
          apiRequest<Account[] | Page<Account>>(
            "/finance/accounts/?page_size=100",
          ),
          apiRequest<CostCentre[] | Page<CostCentre>>(
            "/finance/cost-centres/?page_size=100",
          ),
        ]);
        setAccounts(
          accountResult.status === "fulfilled"
            ? rows(accountResult.value.data).filter(
                (account) =>
                  account.account_type === "asset" &&
                  account.is_active &&
                  account.is_postable,
              )
            : [],
        );
        setCostCentres(
          centreResult.status === "fulfilled"
            ? rows(centreResult.value.data).filter((centre) => centre.is_active)
            : [],
        );
        if (
          accountResult.status === "rejected" ||
          centreResult.status === "rejected"
        ) {
          setError(
            "Fund records loaded. Account and cost-centre options require their Finance view permissions.",
          );
          return;
        }
      }
      if (canViewTransactions) {
        const response = await apiRequest<
          PettyCashTransaction[] | Page<PettyCashTransaction>
        >("/finance/petty-cash-transactions/?page_size=100");
        setTransactions(rows(response.data));
      } else {
        setTransactions([]);
      }
      if (canViewReconciliations) {
        const response = await apiRequest<
          PettyCashReconciliation[] | Page<PettyCashReconciliation>
        >("/finance/petty-cash-reconciliations/?page_size=100");
        setReconciliations(rows(response.data));
      } else {
        setReconciliations([]);
      }
      setError("");
    } catch {
      setError(
        "Petty cash setup could not be loaded. Check Finance account, cost-centre and fund access.",
      );
    }
  }, [
    canConfigure,
    canCreateTransactions,
    canView,
    canViewReconciliations,
    canViewTransactions,
  ]);

  const loadAssignments = useCallback(
    async (fundId: string) => {
      if (!canViewCustodian || !fundId) return;
      try {
        const response = await apiRequest<Assignment[] | Page<Assignment>>(
          `/finance/petty-cash-funds/${fundId}/custodians/`,
        );
        setAssignments(rows(response.data));
        setError("");
      } catch {
        setError(
          "Custodian history could not be loaded. Check custodian view access.",
        );
      }
    },
    [canViewCustodian],
  );

  useEffect(() => {
    void load();
  }, [load]);

  async function createFund(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      await apiRequest<Fund>("/finance/petty-cash-funds/", {
        method: "POST",
        body: JSON.stringify({
          code,
          name,
          cash_account: cashAccount || null,
          cost_centre: costCentre || null,
        }),
      });
      setCode("");
      setName("");
      setCashAccount("");
      setCostCentre("");
      setNotice(
        "Petty cash fund setup saved. No cash movement or opening balance was recorded.",
      );
      setError("");
      await load();
    } catch {
      setError(
        "Fund could not be created. Check its code, account, cost centre and configuration access.",
      );
    }
  }

  async function saveFund(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editing) return;
    const form = new FormData(event.currentTarget);
    try {
      await apiRequest<PettyCashFund>(
        `/finance/petty-cash-funds/${editing.id}/`,
        {
          method: "PATCH",
          body: JSON.stringify({
            code: String(form.get("code") ?? ""),
            name: String(form.get("name") ?? ""),
            cash_account: String(form.get("cash_account") ?? "") || null,
            cost_centre: String(form.get("cost_centre") ?? "") || null,
          }),
        },
      );
      setEditing(null);
      setNotice("Fund account and cost-centre associations updated.");
      setError("");
      await load();
    } catch {
      setError(
        "Fund setup could not be updated. Check active hospital account and cost-centre associations.",
      );
    }
  }

  async function assignCustodian(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      await apiRequest(
        `/finance/petty-cash-funds/${selectedFundId}/custodians/`,
        {
          method: "POST",
          body: JSON.stringify({ custodian_id: custodianId.trim() }),
        },
      );
      setCustodianId("");
      setNotice("Custodian assignment recorded.");
      setError("");
      await loadAssignments(selectedFundId);
    } catch {
      setError(
        "Custodian must be an active staff user with Finance workspace access in this hospital.",
      );
    }
  }

  async function revokeCustodian(assignmentId: string) {
    try {
      await apiRequest(
        `/finance/petty-cash-funds/${selectedFundId}/custodians/${assignmentId}/revoke/`,
        {
          method: "POST",
          body: JSON.stringify({ reason: revokeReason.trim() }),
        },
      );
      setRevokeReason("");
      setNotice("Custodian assignment revoked with reason.");
      setError("");
      await loadAssignments(selectedFundId);
    } catch {
      setError("Custodian could not be revoked. A reason is required.");
    }
  }

  async function createTransaction(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      await apiRequest<PettyCashTransaction>(
        "/finance/petty-cash-transactions/",
        {
          method: "POST",
          headers: { "Idempotency-Key": crypto.randomUUID() },
          body: JSON.stringify({
            fund_id: transactionFundId,
            transaction_number: transactionNumber.trim(),
            transaction_type: transactionType,
            transaction_date: transactionDate,
            amount: transactionAmount,
            payee_or_source: transactionParty.trim(),
            purpose: transactionPurpose.trim(),
            reference_number: transactionReference.trim(),
            debit_account_id: debitAccountId,
            credit_account_id: creditAccountId,
          }),
        },
      );
      setNotice(
        "Petty-cash transaction draft saved. It has not affected cash or the ledger.",
      );
      setTransactionNumber("");
      setTransactionAmount("");
      setTransactionParty("");
      setTransactionPurpose("");
      setTransactionReference("");
      setError("");
      await load();
    } catch {
      setError(
        "Transaction draft could not be saved. Check fund, accounts, amount and access.",
      );
    }
  }

  async function transactionAction(
    id: string,
    action: "submit" | "approve" | "reject" | "post",
  ) {
    const reason =
      action === "reject"
        ? (window.prompt("Rejection reason")?.trim() ?? "")
        : "";
    if (action === "reject" && !reason) return;
    try {
      await apiRequest(`/finance/petty-cash-transactions/${id}/${action}/`, {
        method: "POST",
        body: JSON.stringify(
          action === "approve" || action === "reject"
            ? { decision: action, reason }
            : {},
        ),
      });
      setNotice(`Petty-cash transaction ${action} recorded.`);
      setError("");
      await load();
    } catch {
      setError(
        `Petty-cash transaction could not be ${action}d. Check its state, separation of duties and permission.`,
      );
    }
  }

  async function createReconciliation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      await apiRequest<PettyCashReconciliation>(
        "/finance/petty-cash-reconciliations/",
        {
          method: "POST",
          body: JSON.stringify({
            fund_id: transactionFundId,
            count_date: countDate,
            counted_amount: countedAmount,
            notes: countNotes.trim(),
          }),
        },
      );
      setCountedAmount("");
      setCountNotes("");
      setNotice(
        "Cash count submitted with the ledger balance and variance snapshot.",
      );
      setError("");
      await load();
    } catch {
      setError(
        "Cash count could not be submitted. Check fund, date and amount.",
      );
    }
  }

  async function reconciliationAction(
    id: string,
    action: "approve" | "reject",
  ) {
    const reason =
      action === "reject"
        ? (window.prompt("Rejection reason")?.trim() ?? "")
        : "";
    if (action === "reject" && !reason) return;
    try {
      await apiRequest(`/finance/petty-cash-reconciliations/${id}/${action}/`, {
        method: "POST",
        body: JSON.stringify({ decision: action, reason }),
      });
      setNotice(`Cash reconciliation ${action}d.`);
      setError("");
      await load();
    } catch {
      setError(
        `Cash reconciliation could not be ${action}d. The counter cannot review their own count.`,
      );
    }
  }

  const postableAssets = accounts.filter(
    (row) => row.is_active && row.is_postable && row.account_type === "asset",
  );
  return (
    <div className="space-y-4">
      <Card className="space-y-2">
        <h2 className="text-lg font-semibold">Petty Cash Funds</h2>
        <p className="text-sm text-amber-800" role="status">
          Fund-to-account and cost-centre setup plus custodian history are
          available. Cash issues, settlements, replenishment and cash counts
          still require their controlled transaction lifecycle.
        </p>
      </Card>
      {error && (
        <p role="alert" className="text-sm text-red-700">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="text-sm text-green-800">
          {notice}
        </p>
      )}
      {canConfigure && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Create fund</h3>
          <form className="grid gap-3 sm:grid-cols-2" onSubmit={createFund}>
            <label className="text-sm">
              Fund code
              <input
                required
                maxLength={40}
                value={code}
                onChange={(e) => setCode(e.target.value)}
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Fund name
              <input
                required
                maxLength={120}
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Cash / asset account
              <select
                value={cashAccount}
                onChange={(event) => setCashAccount(event.target.value)}
                className="mt-1 w-full rounded border p-2"
              >
                <option value="">Unmapped</option>
                {accounts.map((account) => (
                  <option key={account.id} value={account.id}>
                    {account.code} · {account.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm">
              Cost centre
              <select
                value={costCentre}
                onChange={(event) => setCostCentre(event.target.value)}
                className="mt-1 w-full rounded border p-2"
              >
                <option value="">Unassigned</option>
                {costCentres.map((centre) => (
                  <option key={centre.id} value={centre.id}>
                    {centre.code} · {centre.name}
                  </option>
                ))}
              </select>
            </label>
            <Button type="submit">Create fund</Button>
          </form>
        </Card>
      )}
      {canView && (
        <Card className="space-y-2">
          <h3 className="font-semibold">Funds</h3>
          {funds.length === 0 ? (
            <p className="text-sm text-muted">
              No fund registers are configured.
            </p>
          ) : (
            funds.map((fund) => (
              <div key={fund.id} className="border-t py-3 text-sm">
                {editing?.id === fund.id ? (
                  <form
                    className="grid gap-2 sm:grid-cols-2"
                    onSubmit={saveFund}
                  >
                    <input
                      name="code"
                      aria-label={`Code for ${fund.name}`}
                      defaultValue={fund.code}
                      required
                      className="rounded border p-2"
                    />
                    <input
                      name="name"
                      aria-label={`Name for ${fund.name}`}
                      defaultValue={fund.name}
                      required
                      className="rounded border p-2"
                    />
                    <label>
                      Cash account
                      <select
                        name="cash_account"
                        defaultValue={fund.cash_account ?? ""}
                        className="ml-2 rounded border p-2"
                      >
                        <option value="">Unmapped</option>
                        {accounts.map((account) => (
                          <option key={account.id} value={account.id}>
                            {account.code} · {account.name}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Cost centre
                      <select
                        name="cost_centre"
                        defaultValue={fund.cost_centre ?? ""}
                        className="ml-2 rounded border p-2"
                      >
                        <option value="">Unassigned</option>
                        {costCentres.map((centre) => (
                          <option key={centre.id} value={centre.id}>
                            {centre.code} · {centre.name}
                          </option>
                        ))}
                      </select>
                    </label>
                    <Button type="submit">Save changes</Button>
                    <Button type="button" onClick={() => setEditing(null)}>
                      Cancel
                    </Button>
                  </form>
                ) : (
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="min-w-48 flex-1">
                      {fund.code} · {fund.name} ·{" "}
                      {fund.is_active ? "Active" : "Inactive"}
                    </span>
                    <span>
                      {fund.cash_account_code
                        ? `Account ${fund.cash_account_code}`
                        : "Account unmapped"}
                    </span>
                    <span>
                      {fund.cost_centre_code
                        ? `Cost centre ${fund.cost_centre_code}`
                        : "No cost centre"}
                    </span>
                    {canConfigure && (
                      <>
                        <Button type="button" onClick={() => setEditing(fund)}>
                          Edit fund
                        </Button>
                        <Button
                          type="button"
                          onClick={async () => {
                            try {
                              await apiRequest(
                                `/finance/petty-cash-funds/${fund.id}/`,
                                {
                                  method: "PATCH",
                                  body: JSON.stringify({
                                    is_active: !fund.is_active,
                                  }),
                                },
                              );
                              setNotice("Fund active state updated.");
                              await load();
                            } catch {
                              setError(
                                "Fund active state could not be updated.",
                              );
                            }
                          }}
                        >
                          {fund.is_active ? "Deactivate" : "Activate"}
                        </Button>
                      </>
                    )}
                    {canViewCustodian && (
                      <Button
                        type="button"
                        onClick={() => {
                          setSelectedFundId(fund.id);
                          void loadAssignments(fund.id);
                        }}
                      >
                        Custodian history
                      </Button>
                    )}
                  </div>
                )}
                {(custodians[fund.id] ?? []).map((assignment) => (
                  <div
                    key={assignment.id}
                    className="flex flex-wrap items-center gap-2 pl-3"
                  >
                    <span>
                      {assignment.custodian_name} (
                      {assignment.custodian_username}) ·{" "}
                      {assignment.is_active
                        ? "Active"
                        : `Revoked ${assignment.revoked_at ?? ""}`}{" "}
                      {assignment.revocation_reason}
                    </span>
                    {assignment.is_active && canRevokeCustodians && (
                      <>
                        <input
                          aria-label={`Revocation reason for ${assignment.custodian_username}`}
                          required
                          value={revokeReasons[assignment.id] ?? ""}
                          onChange={(e) =>
                            setRevokeReasons((old) => ({
                              ...old,
                              [assignment.id]: e.target.value,
                            }))
                          }
                          placeholder="Revocation reason"
                          className="rounded border p-2"
                        />
                        <Button
                          type="button"
                          onClick={() => void revokeCustodian(fund, assignment)}
                        >
                          Revoke
                        </Button>
                      </>
                    )}
                  </div>
                ))}
              </div>
            ))
          )}
        </Card>
      )}
      {(canViewTransactions ||
        canCreateTransactions ||
        canViewReconciliations ||
        canCreateReconciliations) && (
        <Card className="space-y-4">
          <div>
            <h3 className="font-semibold">Petty cash ledger</h3>
            <p className="text-sm text-muted">
              Only posted, approved movements change the expected cash balance.
              Every movement posts balanced journal lines using the accounts
              selected for that transaction.
            </p>
          </div>
          {canCreateTransactions && (
            <form
              className="grid gap-3 border-b pb-4 md:grid-cols-3"
              onSubmit={createTransaction}
            >
              <label className="text-sm">
                Fund
                <select
                  required
                  value={transactionFundId}
                  onChange={(event) => {
                    const nextId = event.target.value;
                    setTransactionFundId(nextId);
                    const selected = funds.find((fund) => fund.id === nextId);
                    if (selected?.cash_account) {
                      if (transactionType === "expense")
                        setCreditAccountId(selected.cash_account);
                      else setDebitAccountId(selected.cash_account);
                    }
                  }}
                  className="mt-1 w-full rounded border p-2"
                >
                  <option value="">Select fund</option>
                  {funds
                    .filter((fund) => fund.is_active)
                    .map((fund) => (
                      <option key={fund.id} value={fund.id}>
                        {fund.code} · {fund.name}
                      </option>
                    ))}
                </select>
              </label>
              <label className="text-sm">
                Transaction number
                <input
                  required
                  maxLength={80}
                  value={transactionNumber}
                  onChange={(event) => setTransactionNumber(event.target.value)}
                  className="mt-1 w-full rounded border p-2"
                />
              </label>
              <label className="text-sm">
                Movement type
                <select
                  value={transactionType}
                  onChange={(event) => {
                    const nextType = event.target
                      .value as PettyCashTransaction["transaction_type"];
                    setTransactionType(nextType);
                    const selected = funds.find(
                      (fund) => fund.id === transactionFundId,
                    );
                    if (selected?.cash_account) {
                      if (nextType === "expense")
                        setCreditAccountId(selected.cash_account);
                      else setDebitAccountId(selected.cash_account);
                    }
                  }}
                  className="mt-1 w-full rounded border p-2"
                >
                  <option value="funding">Fund issue</option>
                  <option value="expense">Petty cash expense</option>
                  <option value="replenishment">Replenishment</option>
                  <option value="return">Cash return</option>
                </select>
              </label>
              <label className="text-sm">
                Date
                <input
                  type="date"
                  required
                  value={transactionDate}
                  onChange={(event) => setTransactionDate(event.target.value)}
                  className="mt-1 w-full rounded border p-2"
                />
              </label>
              <label className="text-sm">
                Amount
                <input
                  type="number"
                  min="0.01"
                  step="0.01"
                  required
                  value={transactionAmount}
                  onChange={(event) => setTransactionAmount(event.target.value)}
                  className="mt-1 w-full rounded border p-2"
                />
              </label>
              <label className="text-sm">
                Payee or source
                <input
                  required
                  maxLength={200}
                  value={transactionParty}
                  onChange={(event) => setTransactionParty(event.target.value)}
                  className="mt-1 w-full rounded border p-2"
                />
              </label>
              <label className="text-sm">
                Purpose
                <input
                  required
                  maxLength={500}
                  value={transactionPurpose}
                  onChange={(event) =>
                    setTransactionPurpose(event.target.value)
                  }
                  className="mt-1 w-full rounded border p-2"
                />
              </label>
              <label className="text-sm">
                Reference
                <input
                  maxLength={120}
                  value={transactionReference}
                  onChange={(event) =>
                    setTransactionReference(event.target.value)
                  }
                  className="mt-1 w-full rounded border p-2"
                />
              </label>
              <label className="text-sm">
                Debit account
                <select
                  required
                  value={debitAccountId}
                  onChange={(event) => setDebitAccountId(event.target.value)}
                  className="mt-1 w-full rounded border p-2"
                >
                  <option value="">Select account</option>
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
                  required
                  value={creditAccountId}
                  onChange={(event) => setCreditAccountId(event.target.value)}
                  className="mt-1 w-full rounded border p-2"
                >
                  <option value="">Select account</option>
                  {accounts.map((account) => (
                    <option key={account.id} value={account.id}>
                      {account.code} · {account.name}
                    </option>
                  ))}
                </select>
              </label>
              <div className="flex items-end">
                <Button type="submit">Save transaction draft</Button>
              </div>
            </form>
          )}
          {canViewTransactions && (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr>
                    <th className="p-2">Number</th>
                    <th className="p-2">Fund / date</th>
                    <th className="p-2">Type</th>
                    <th className="p-2">Payee/source</th>
                    <th className="p-2">Amount</th>
                    <th className="p-2">Status</th>
                    <th className="p-2">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {transactions.map((row) => (
                    <tr key={row.id} className="border-t">
                      <td className="p-2">{row.transaction_number}</td>
                      <td className="p-2">
                        {funds.find((fund) => fund.id === row.fund_id)?.code ??
                          row.fund_id}
                        <br />
                        {row.transaction_date}
                      </td>
                      <td className="p-2">{row.transaction_type}</td>
                      <td className="p-2">
                        {row.payee_or_source}
                        <br />
                        {row.purpose}
                      </td>
                      <td className="p-2">₹{row.amount}</td>
                      <td className="p-2">{row.status}</td>
                      <td className="p-2">
                        <div className="flex flex-wrap gap-1">
                          {row.status === "draft" && canSubmitTransactions && (
                            <Button
                              type="button"
                              onClick={() =>
                                void transactionAction(row.id, "submit")
                              }
                            >
                              Submit
                            </Button>
                          )}
                          {row.status === "submitted" &&
                            canApproveTransactions && (
                              <Button
                                type="button"
                                onClick={() =>
                                  void transactionAction(row.id, "approve")
                                }
                              >
                                Approve
                              </Button>
                            )}
                          {row.status === "submitted" &&
                            canRejectTransactions && (
                              <Button
                                type="button"
                                onClick={() =>
                                  void transactionAction(row.id, "reject")
                                }
                              >
                                Reject
                              </Button>
                            )}
                          {row.status === "approved" && canPostTransactions && (
                            <Button
                              type="button"
                              onClick={() =>
                                void transactionAction(row.id, "post")
                              }
                            >
                              Post to ledger
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                  {!transactions.length && (
                    <tr>
                      <td className="p-3 text-muted" colSpan={7}>
                        No petty cash movements recorded.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
          {canCreateReconciliations && (
            <form
              className="grid gap-3 border-t pt-4 md:grid-cols-4"
              onSubmit={createReconciliation}
            >
              <label className="text-sm">
                Fund
                <select
                  required
                  value={transactionFundId}
                  onChange={(event) => setTransactionFundId(event.target.value)}
                  className="mt-1 w-full rounded border p-2"
                >
                  <option value="">Select fund</option>
                  {funds
                    .filter((fund) => fund.is_active)
                    .map((fund) => (
                      <option key={fund.id} value={fund.id}>
                        {fund.code} · {fund.name}
                      </option>
                    ))}
                </select>
              </label>
              <label className="text-sm">
                Count date
                <input
                  type="date"
                  required
                  value={countDate}
                  onChange={(event) => setCountDate(event.target.value)}
                  className="mt-1 w-full rounded border p-2"
                />
              </label>
              <label className="text-sm">
                Physical cash counted
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  required
                  value={countedAmount}
                  onChange={(event) => setCountedAmount(event.target.value)}
                  className="mt-1 w-full rounded border p-2"
                />
              </label>
              <label className="text-sm">
                Count notes
                <input
                  maxLength={1000}
                  value={countNotes}
                  onChange={(event) => setCountNotes(event.target.value)}
                  className="mt-1 w-full rounded border p-2"
                />
              </label>
              <div>
                <Button type="submit">Submit cash count</Button>
              </div>
            </form>
          )}
          {canViewReconciliations && (
            <div className="space-y-2">
              <h4 className="font-medium">Cash counts and variances</h4>
              {reconciliations.map((row) => (
                <div
                  key={row.id}
                  className="flex flex-wrap items-center gap-3 border-t py-2 text-sm"
                >
                  <span className="flex-1">
                    {funds.find((fund) => fund.id === row.fund_id)?.code} ·{" "}
                    {row.count_date} · expected ₹{row.expected_amount} · counted
                    ₹{row.counted_amount} · variance ₹{row.variance_amount} ·{" "}
                    {row.status}
                  </span>
                  {row.status === "submitted" && canApproveReconciliations && (
                    <Button
                      type="button"
                      onClick={() =>
                        void reconciliationAction(row.id, "approve")
                      }
                    >
                      Approve count
                    </Button>
                  )}
                  {row.status === "submitted" && canRejectReconciliations && (
                    <Button
                      type="button"
                      onClick={() =>
                        void reconciliationAction(row.id, "reject")
                      }
                    >
                      Reject count
                    </Button>
                  )}
                </div>
              ))}
              {!reconciliations.length && (
                <p className="text-sm text-muted">No cash counts submitted.</p>
              )}
            </div>
          )}
        </Card>
      )}
      {selectedFundId && canViewCustodian && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Custodian assignment history</h3>
          {canConfigureCustodian && (
            <form className="flex flex-wrap gap-2" onSubmit={assignCustodian}>
              <label className="text-sm">
                Active staff user ID
                <input
                  required
                  value={custodianId}
                  onChange={(event) => setCustodianId(event.target.value)}
                  className="ml-2 rounded border p-2"
                />
              </label>
              <Button type="submit">Assign custodian</Button>
            </form>
          )}
          {assignments.map((assignment) => (
            <div
              key={assignment.id}
              className="flex flex-wrap items-center gap-2 border-t py-2 text-sm"
            >
              <span className="flex-1">
                {assignment.custodian_name} ({assignment.custodian_username}) ·{" "}
                {assignment.revoked_at
                  ? `Revoked: ${assignment.revoke_reason}`
                  : "Active"}
              </span>
              {!assignment.revoked_at && canConfigureCustodian && (
                <>
                  <input
                    aria-label="Custodian revocation reason"
                    value={revokeReason}
                    onChange={(event) => setRevokeReason(event.target.value)}
                    placeholder="Revocation reason"
                    className="rounded border p-2"
                  />
                  <Button
                    type="button"
                    disabled={!revokeReason.trim()}
                    onClick={() => void revokeCustodian(assignment.id)}
                  >
                    Revoke
                  </Button>
                </>
              )}
            </div>
          ))}
        </Card>
      )}
    </div>
  );
}
