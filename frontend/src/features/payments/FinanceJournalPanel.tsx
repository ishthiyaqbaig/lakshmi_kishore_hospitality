import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";

type Account = { id: string; code: string; name: string; is_active: boolean; is_postable: boolean };
type Period = { id: string; name: string; starts_on: string; ends_on: string; status: string };
type Entry = { id: string; entry_number: string; entry_date: string; description: string; status: string; total_debit: string; total_credit: string };
type Permission = { module_code: string; resource_code: string; action: string };

async function list<T>(path: string): Promise<T[]> {
  const result = await apiRequest<T[] | { results: T[] }>(path);
  const data = result.data;
  return Array.isArray(data) ? data : data.results ?? [];
}

export function FinanceJournalPanel({ permissions }: { permissions: readonly Permission[] }) {
  const canCreate = permissions.some((p) => p.module_code === "FR-FIN" && p.resource_code === "journal_entry" && p.action === "create");
  const canPost = permissions.some((p) => p.module_code === "FR-FIN" && p.resource_code === "journal_entry" && p.action === "approve");
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [periods, setPeriods] = useState<Period[]>([]);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    setError("");
    try {
      const [accountRows, periodRows, journalRows] = await Promise.all([
        list<Account>("/finance/accounts/?page_size=100"),
        list<Period>("/finance/periods/?page_size=100"),
        list<Entry>("/finance/journal-entries/?page_size=100"),
      ]);
      setAccounts(accountRows.filter((a) => a.is_active && a.is_postable));
      setPeriods(periodRows);
      setEntries(journalRows);
    } catch {
      setError("Finance records could not be loaded. Check workspace access and retry.");
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  async function createDraft(form: HTMLFormElement) {
    const data = new FormData(form);
    const amount = String(data.get("amount") || "");
    if (data.get("debit_account") === data.get("credit_account")) return setError("Choose different debit and credit accounts.");
    if (!Number.isFinite(Number(amount)) || Number(amount) <= 0) return setError("Enter a positive balanced journal amount.");
    setBusy(true); setError("");
    try {
      await apiRequest("/finance/journal-entries/", { method: "POST", body: JSON.stringify({
        entry_number: `MAN-${crypto.randomUUID().slice(0, 8).toUpperCase()}`,
        period_id: String(data.get("period_id")), entry_date: String(data.get("entry_date")),
        description: String(data.get("description")), source_system: "manual",
        lines: [
          { account_id: String(data.get("debit_account")), description: "Debit", debit: amount, credit: "0.00" },
          { account_id: String(data.get("credit_account")), description: "Credit", debit: "0.00", credit: amount },
        ],
      }) });
      form.reset(); await refresh();
    } catch {
      setError("Draft was not saved. The API enforces account, period, balance and role permissions.");
    } finally { setBusy(false); }
  }

  async function post(entryId: string) {
    setBusy(true); setError("");
    try { await apiRequest(`/finance/journal-entries/${entryId}/post/`, { method: "POST", body: "{}" }); await refresh(); }
    catch { setError("Journal was not posted. Check posting permission, open period and configured accounting controls."); }
    finally { setBusy(false); }
  }

  const openPeriods = periods.filter((period) => period.status === "open");
  return <div className="space-y-4">
    <Card className="space-y-2"><div className="flex items-center justify-between gap-2"><h2 className="font-semibold">General ledger & journals</h2><Button variant="secondary" onClick={() => void refresh()}>Refresh</Button></div><p className="text-sm text-muted">Drafts and posting use the hospital finance API. Posting mappings and external settlements remain governed by approved account configuration.</p>{error && <p className="text-sm text-red-700" role="alert">{error}</p>}</Card>
    {canCreate && <Card className="space-y-3"><h3 className="font-semibold">Create balanced journal draft</h3>{openPeriods.length && accounts.length >= 2 ? <form className="grid gap-3 md:grid-cols-2" onSubmit={(event) => { event.preventDefault(); void createDraft(event.currentTarget); }}>
      <label className="space-y-1 text-sm">Open period<select className="w-full rounded border border-line bg-canvas p-2" name="period_id" required>{openPeriods.map((period) => <option key={period.id} value={period.id}>{period.name} · {period.starts_on}–{period.ends_on}</option>)}</select></label>
      <label className="space-y-1 text-sm">Entry date<input className="w-full rounded border border-line bg-canvas p-2" type="date" name="entry_date" required defaultValue={new Date().toISOString().slice(0, 10)} /></label>
      <label className="space-y-1 text-sm">Debit account<select className="w-full rounded border border-line bg-canvas p-2" name="debit_account" required>{accounts.map((a) => <option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}</select></label>
      <label className="space-y-1 text-sm">Credit account<select className="w-full rounded border border-line bg-canvas p-2" name="credit_account" required>{accounts.map((a) => <option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}</select></label>
      <label className="space-y-1 text-sm">Equal debit and credit amount (INR)<input className="w-full rounded border border-line bg-canvas p-2" name="amount" type="number" min="0.01" step="0.01" required /></label>
      <label className="space-y-1 text-sm">Purpose<input className="w-full rounded border border-line bg-canvas p-2" name="description" maxLength={500} required /></label>
      <div><Button disabled={busy} type="submit">Save draft</Button></div>
    </form> : <p className="text-sm text-muted">An open financial period and two active postable accounts are required before a journal can be created.</p>}</Card>}
    <Card className="overflow-x-auto"><h3 className="mb-3 font-semibold">Journal entries</h3>{entries.length ? <table className="w-full min-w-[680px] text-left text-sm"><thead><tr className="border-b border-line">{["Entry", "Date", "Description", "Debit", "Credit", "Status", "Action"].map((h) => <th className="p-2" key={h}>{h}</th>)}</tr></thead><tbody>{entries.map((entry) => <tr className="border-b border-line" key={entry.id}><td className="p-2">{entry.entry_number}</td><td className="p-2">{entry.entry_date}</td><td className="p-2">{entry.description}</td><td className="p-2">₹{entry.total_debit}</td><td className="p-2">₹{entry.total_credit}</td><td className="p-2">{entry.status}</td><td className="p-2">{canPost && entry.status === "draft" && <Button disabled={busy} onClick={() => void post(entry.id)}>Post journal</Button>}</td></tr>)}</tbody></table> : <p className="text-sm text-muted">No journal entries returned for this workspace.</p>}</Card>
  </div>;
}
