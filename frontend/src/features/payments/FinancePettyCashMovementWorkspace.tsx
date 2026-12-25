import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";

type Movement = {
  id: string; movement_type: string; movement_date: string; amount: string;
  description: string; status: string; rejection_reason: string;
  journal_entry: string | null;
};
type Page<T> = { results: T[] };
type Account = { id: string; code: string; name: string; is_active: boolean; is_postable: boolean };
type Period = { id: string; name: string; starts_on: string; ends_on: string; status: string };
type Props = { fundId: string; canView: boolean; canCreate: boolean; canSubmit: boolean; canApprove: boolean; canReject: boolean; canPost: boolean };

export function FinancePettyCashMovementWorkspace(props: Props) {
  const { fundId, canView, canCreate, canSubmit, canApprove, canReject, canPost } = props;
  const [rows, setRows] = useState<Movement[]>([]);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [periods, setPeriods] = useState<Period[]>([]);
  const [balance, setBalance] = useState("0.00");
  const [type, setType] = useState("funding");
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [periodId, setPeriodId] = useState("");
  const [amount, setAmount] = useState("");
  const [count, setCount] = useState("");
  const [accountId, setAccountId] = useState("");
  const [description, setDescription] = useState("");
  const [counterparty, setCounterparty] = useState("");
  const [reference, setReference] = useState("");
  const [expenseId, setExpenseId] = useState("");
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    if (!canView || !fundId) return;
    const [ledger, current] = await Promise.all([
      apiRequest<Movement[] | Page<Movement>>(`/finance/petty-cash-movements/?fund_id=${fundId}&page_size=100`),
      apiRequest<{ balance: string }>(`/finance/petty-cash-funds/${fundId}/balance/`),
    ]);
    setRows(Array.isArray(ledger.data) ? ledger.data : ledger.data.results);
    setBalance(current.data.balance);
    if (canCreate) {
      const [accountResult, periodResult] = await Promise.allSettled([
        apiRequest<Account[] | Page<Account>>("/finance/accounts/?page_size=100"),
        apiRequest<Period[] | Page<Period>>("/finance/periods/?page_size=100"),
      ]);
      if (accountResult.status === "fulfilled") {
        const accountRows = Array.isArray(accountResult.value.data) ? accountResult.value.data : accountResult.value.data.results;
        setAccounts(accountRows.filter((item) => item.is_active && item.is_postable));
      }
      if (periodResult.status === "fulfilled") {
        const periodRows = Array.isArray(periodResult.value.data) ? periodResult.value.data : periodResult.value.data.results;
        setPeriods(periodRows.filter((item) => item.status === "open"));
      }
    }
  }, [canCreate, canView, fundId]);
  useEffect(() => { void load().catch(() => setMessage("Ledger could not be loaded. Check access and configuration.")); }, [load]);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      await apiRequest("/finance/petty-cash-movements/", { method: "POST", body: JSON.stringify({
        fund_id: fundId, movement_type: type, movement_date: date, period_id: periodId,
        counterpart_account_id: accountId || null, description,
        counterparty, reference_number: reference,
        ...(type === "expense" ? { expense_id: expenseId } : {}),
        ...(type === "count" ? { counted_balance: count } : { amount }),
      }) });
      setMessage("Movement draft recorded."); setAmount(""); setCount(""); setDescription(""); setCounterparty(""); setReference(""); setExpenseId(""); await load();
    } catch { setMessage("Movement was not saved. Confirm the open period, approved account mapping and fields."); }
  }
  async function act(id: string, action: string) {
    try {
      await apiRequest(`/finance/petty-cash-movements/${id}/${action}/`, { method: "POST", body: JSON.stringify(action === "reject" ? { reason } : {}) });
      setReason(""); setMessage(`Movement ${action} recorded.`); await load();
    } catch { setMessage(`Movement ${action} failed. Check status, maker-checker separation and IAM grant.`); }
  }

  if (!canView) return null;
  return <Card className="space-y-3">
    <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">Petty cash ledger</h3><strong>Posted balance: {balance}</strong></div>
    {message && <p role="status" className="text-sm">{message}</p>}
    {canCreate && <form onSubmit={create} className="grid gap-3 sm:grid-cols-2">
      <label>Movement<select value={type} onChange={(event) => setType(event.target.value)} className="mt-1 w-full rounded border p-2"><option value="funding">Initial funding</option><option value="cash_advance">Cash advance</option><option value="expense">Expense settlement</option><option value="cash_return">Cash return</option><option value="replenishment">Replenishment</option><option value="count">Physical cash count</option></select></label>
      <label>Date<input type="date" required value={date} onChange={(event) => setDate(event.target.value)} className="mt-1 w-full rounded border p-2" /></label>
      <label>Open financial period<select required value={periodId} onChange={(event) => setPeriodId(event.target.value)} className="mt-1 w-full rounded border p-2"><option value="">Select period</option>{periods.map((item) => <option key={item.id} value={item.id}>{item.name} · {item.starts_on} to {item.ends_on}</option>)}</select></label>
      <label>Counterpart / variance account<select value={accountId} onChange={(event) => setAccountId(event.target.value)} className="mt-1 w-full rounded border p-2"><option value="">Select postable account</option>{accounts.map((item) => <option key={item.id} value={item.id}>{item.code} · {item.name}</option>)}</select></label>
      {type === "count" ? <label>Counted cash<input required type="number" min="0" step="0.01" value={count} onChange={(event) => setCount(event.target.value)} className="mt-1 w-full rounded border p-2" /></label> : <label>Amount<input required type="number" min="0.01" step="0.01" value={amount} onChange={(event) => setAmount(event.target.value)} className="mt-1 w-full rounded border p-2" /></label>}
      <label>Description<input required maxLength={500} value={description} onChange={(event) => setDescription(event.target.value)} className="mt-1 w-full rounded border p-2" /></label>
      {type !== "count" && <label>Counterparty<input maxLength={200} value={counterparty} onChange={(event) => setCounterparty(event.target.value)} className="mt-1 w-full rounded border p-2" /></label>}
      <label>Reference number<input maxLength={120} value={reference} onChange={(event) => setReference(event.target.value)} className="mt-1 w-full rounded border p-2" /></label>
      {type === "expense" && <label>Approved Finance expense ID<input required value={expenseId} onChange={(event) => setExpenseId(event.target.value)} className="mt-1 w-full rounded border p-2" /></label>}
      <Button type="submit">Create draft</Button>
    </form>}
    {rows.length === 0 ? <p className="text-sm text-muted">No petty cash movements.</p> : rows.map((row) => <div key={row.id} className="space-y-2 border-t py-3 text-sm">
      <div className="flex flex-wrap items-center gap-2"><strong>{row.movement_type.replaceAll("_", " ")}</strong><span>{row.movement_date}</span><span>{row.amount}</span><span>{row.status}</span><span className="flex-1">{row.description}</span></div>
      {row.rejection_reason && <p className="text-red-700">{row.rejection_reason}</p>}
      <div className="flex flex-wrap items-center gap-2">{row.status === "draft" && canSubmit && <Button type="button" onClick={() => void act(row.id, "submit")}>Submit</Button>}{row.status === "submitted" && canApprove && <Button type="button" onClick={() => void act(row.id, "approve")}>Approve</Button>}{row.status === "submitted" && canReject && <><input aria-label="Rejection reason" value={reason} onChange={(event) => setReason(event.target.value)} className="rounded border p-2" placeholder="Rejection reason" /><Button type="button" disabled={!reason.trim()} onClick={() => void act(row.id, "reject")}>Reject</Button></>}{row.status === "approved" && canPost && <Button type="button" onClick={() => void act(row.id, "post")}>Post to journal</Button>}{row.journal_entry && <span>Journal {row.journal_entry}</span>}</div>
    </div>)}
  </Card>;
}
