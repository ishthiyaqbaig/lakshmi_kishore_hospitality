import { useCallback, useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";
import { FinanceSubledgerPanel } from "./FinanceSubledgerPanel";

type AccountType = "asset" | "liability" | "equity" | "revenue" | "expense";
type Account = {
  id: string;
  code: string;
  name: string;
  account_type: AccountType;
  parent: string | null;
  is_active: boolean;
  is_postable: boolean;
};
type Period = {
  id: string;
  name: string;
  starts_on: string;
  ends_on: string;
  status: "open" | "closed";
};
type Entry = {
  id: string;
  entry_number: string;
  entry_date: string;
  description: string;
  status: string;
  total_debit: string;
  total_credit: string;
  reversal_of?: string | null;
  reversal_entry_id?: string | null;
};
type Mapping = {
  id: string;
  source_system: string;
  component: string;
  debit_account: string;
  credit_account: string;
  is_active: boolean;
};
type Voucher = {
  id: string;
  voucher_number: string;
  voucher_type: "receipt" | "payment" | "contra";
  voucher_date: string;
  counterparty: string;
  payment_mode: string;
  reference_number: string;
  purpose: string;
  amount: string;
  status: "draft" | "posted" | "cancelled";
  journal_entry: string | null;
};
type LedgerResult = {
  account: Account;
  opening_balance: string;
  entries: Array<{
    entry_id: string;
    entry_number: string;
    entry_date: string;
    description: string;
    debit: string;
    credit: string;
    running_balance: string;
  }>;
};
type TrialBalanceResult = {
  rows: TrialBalanceRow[];
  totals: { debit: string; credit: string; balanced: boolean };
};
type StatementReport = {
  rows: Array<Record<string, string>>;
  income?: string;
  expenses?: string;
  net_income?: string;
  as_of_date?: string;
  totals?: {
    assets: string;
    liabilities: string;
    equity: string;
    difference: string;
    balanced: boolean;
  };
  classification_limitations: string[];
};
type TrialBalanceRow = {
  account_id: string;
  account_code: string;
  account_name: string;
  debit: string;
  credit: string;
  balance: string;
};

function localDateInputValue() {
  const local = new Date();
  local.setMinutes(local.getMinutes() - local.getTimezoneOffset());
  return local.toISOString().slice(0, 10);
}
type FinanceDashboard = {
  classification: "synthetic_demo" | "finance_ledger";
  hospital_name: string;
  currency: string;
  metrics: {
    posted_revenue: string;
    posted_expenses: string;
    net_income: string;
    outstanding_receivables: string | null;
    outstanding_payables: string | null;
    posted_receivable_invoice_gross: string;
    active_receipt_allocations: string;
    posted_payable_invoice_gross: string;
    active_payment_allocations: string;
    cash_and_bank_balances: string | null;
  };
  unavailable_metrics: Record<string, string>;
  posted_journal_count: number;
  recent_journal_entries: Entry[];
  financial_periods: Period[];
};
type Reconciliation = {
  gl_control_balance: string;
  subledger_balance: string;
  unallocated_control_vouchers: string;
  difference: string;
  reconciled: boolean;
};
type Permission = {
  module_code: string;
  resource_code: string;
  action: string;
};
type Section =
  | "overview"
  | "journals"
  | "accounts"
  | "periods"
  | "mappings"
  | "ledger"
  | "trial-balance"
  | "profit-loss"
  | "balance-sheet"
  | "vouchers"
  | "ar"
  | "ap";
// AR/AP are Finance-owned pages backed by the same posted voucher and journal APIs.

async function list<T>(path: string): Promise<T[]> {
  const result = await apiRequest<T[] | { results: T[] }>(path);
  const data = result.data;
  return Array.isArray(data) ? data : (data.results ?? []);
}

export function FinanceJournalPanel({
  permissions,
}: {
  permissions: readonly Permission[];
}) {
  const has = (resource: string, action: string) =>
    permissions.some(
      (p) =>
        p.module_code === "FR-FIN" &&
        p.resource_code === resource &&
        p.action === action,
    );
  const canConfigureAccounts = has("account", "configure");
  const canCreate = has("journal_entry", "create");
  const canUpdateJournal = has("journal_entry", "update");
  const canPost = has("journal_entry", "approve");
  const canClosePeriods = has("period", "configure");
  const canReport = has("report", "view");
  const canViewVouchers = has("voucher", "view");
  const canCreateVoucher = has("voucher", "create");
  const canViewSubledger = has("report", "view");
  const canCreateSubledger = has("voucher", "create");
  const [section, setSection] = useState<Section>("overview");
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [periods, setPeriods] = useState<Period[]>([]);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [mappings, setMappings] = useState<Mapping[]>([]);
  const [vouchers, setVouchers] = useState<Voucher[]>([]);
  const [voucherType, setVoucherType] =
    useState<Voucher["voucher_type"]>("receipt");
  const [ledger, setLedger] = useState<LedgerResult | null>(null);
  const [ledgerPage, setLedgerPage] = useState(1);
  const [ledgerPageCount, setLedgerPageCount] = useState(1);
  const [trialBalance, setTrialBalance] = useState<TrialBalanceRow[]>([]);
  const [statement, setStatement] = useState<StatementReport | null>(null);
  const [overview, setOverview] = useState<FinanceDashboard | null>(null);
  const [reconciliation, setReconciliation] = useState<{
    ar: Reconciliation | null;
    ap: Reconciliation | null;
  }>({ ar: null, ap: null });
  const [reportAccountId, setReportAccountId] = useState("");
  const [reportPeriodId, setReportPeriodId] = useState("");
  const [reportFromDate, setReportFromDate] = useState("");
  const [reportToDate, setReportToDate] = useState("");
  const [accountSearch, setAccountSearch] = useState("");
  const [journalSearch, setJournalSearch] = useState("");
  const [journalStatus, setJournalStatus] = useState("");
  const [reversalTarget, setReversalTarget] = useState<Entry | null>(null);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async (): Promise<boolean> => {
    setError("");
    setLoading(true);
    try {
      const [
        accountRows,
        periodRows,
        journalRows,
        mappingRows,
        voucherRows,
        overviewData,
      ] = await Promise.all([
        list<Account>("/finance/accounts/?page_size=100"),
        list<Period>("/finance/periods/?page_size=100"),
        list<Entry>("/finance/journal-entries/?page_size=100"),
        apiRequest<Mapping[]>("/finance/posting-mappings/").then(
          (result) => result.data,
        ),
        canViewVouchers
          ? list<Voucher>("/finance/vouchers/?page_size=100")
          : Promise.resolve([]),
        canReport
          ? apiRequest<FinanceDashboard>("/finance/dashboard/").then(
              (result) => result.data,
            )
          : Promise.resolve(null),
      ]);
      setAccounts(accountRows);
      setPeriods(periodRows);
      setEntries(journalRows);
      setMappings(mappingRows);
      setVouchers(voucherRows);
      setOverview(overviewData);
      if (canReport) {
        const [arResult, apResult] = await Promise.allSettled([
          apiRequest<Reconciliation>("/finance/subledger/ar/reconciliation/"),
          apiRequest<Reconciliation>("/finance/subledger/ap/reconciliation/"),
        ]);
        setReconciliation({
          ar: arResult.status === "fulfilled" ? arResult.value.data : null,
          ap: apResult.status === "fulfilled" ? apResult.value.data : null,
        });
      } else {
        setReconciliation({ ar: null, ap: null });
      }
      setReportAccountId(
        (current) =>
          current || accountRows.find((row) => row.is_active)?.id || "",
      );
      setReportPeriodId(
        (current) =>
          current || periodRows.find((row) => row.status === "open")?.id || "",
      );
      return true;
    } catch {
      setError(
        "Finance records could not be loaded. Check workspace access and retry.",
      );
      return false;
    } finally {
      setLoading(false);
    }
  }, [canReport, canViewVouchers]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const visibleAccounts = useMemo(
    () =>
      accounts.filter((account) => {
        const needle = accountSearch.trim().toLowerCase();
        return (
          !needle ||
          `${account.code} ${account.name} ${account.account_type}`
            .toLowerCase()
            .includes(needle)
        );
      }),
    [accounts, accountSearch],
  );
  const visibleEntries = useMemo(
    () =>
      entries.filter((entry) => {
        const needle = journalSearch.trim().toLowerCase();
        return (
          (!journalStatus || entry.status === journalStatus) &&
          (!needle ||
            `${entry.entry_number} ${entry.description}`
              .toLowerCase()
              .includes(needle))
        );
      }),
    [entries, journalSearch, journalStatus],
  );

  async function runMutation(
    action: () => Promise<unknown>,
    message: string,
  ): Promise<boolean> {
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await action();
      if (!(await refresh())) {
        setError(
          "The Finance action completed, but the updated records could not be refreshed.",
        );
        return true;
      }
      setSuccess(message);
      return true;
    } catch {
      setError(
        "Finance action failed. Check the entered values, workspace permission, period status, and account configuration.",
      );
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function createDraft(form: HTMLFormElement) {
    const data = new FormData(form);
    const amount = String(data.get("amount") || "").trim();
    if (!/^\d+(\.\d{1,2})?$/.test(amount) || /^0+(\.0+)?$/.test(amount)) {
      setError("Enter a positive amount with no more than two decimal places.");
      return;
    }
    if (data.get("debit_account") === data.get("credit_account")) {
      setError("Choose different debit and credit accounts.");
      return;
    }
    const saved = await runMutation(
      () =>
        apiRequest("/finance/journal-entries/", {
          method: "POST",
          body: JSON.stringify({
            entry_number: `MAN-${crypto.randomUUID().slice(0, 8).toUpperCase()}`,
            period_id: String(data.get("period_id")),
            entry_date: String(data.get("entry_date")),
            description: String(data.get("description")),
            source_system: "manual",
            lines: [
              {
                account_id: String(data.get("debit_account")),
                description: "Debit",
                debit: amount,
                credit: "0.00",
              },
              {
                account_id: String(data.get("credit_account")),
                description: "Credit",
                debit: "0.00",
                credit: amount,
              },
            ],
          }),
        }),
      "Journal draft saved.",
    );
    if (saved) form.reset();
  }

  async function createAccount(form: HTMLFormElement) {
    const data = new FormData(form);
    const saved = await runMutation(
      () =>
        apiRequest("/finance/accounts/", {
          method: "POST",
          body: JSON.stringify({
            code: String(data.get("code")).trim(),
            name: String(data.get("name")).trim(),
            account_type: String(data.get("account_type")),
            parent: String(data.get("parent") || "") || null,
            is_postable: data.get("is_postable") === "on",
          }),
        }),
      "Account created.",
    );
    if (saved) form.reset();
  }

  async function createPeriod(form: HTMLFormElement) {
    const data = new FormData(form);
    const startsOn = String(data.get("starts_on"));
    const endsOn = String(data.get("ends_on"));
    if (endsOn < startsOn) {
      setError("Period end date must be on or after its start date.");
      return;
    }
    const saved = await runMutation(
      () =>
        apiRequest("/finance/periods/", {
          method: "POST",
          body: JSON.stringify({
            name: String(data.get("name")).trim(),
            starts_on: startsOn,
            ends_on: endsOn,
          }),
        }),
      "Financial period created.",
    );
    if (saved) form.reset();
  }

  async function createVoucher(form: HTMLFormElement) {
    const data = new FormData(form);
    const amount = String(data.get("amount") || "").trim();
    if (!/^\d+(\.\d{1,2})?$/.test(amount) || /^0+(\.0+)?$/.test(amount)) {
      setError(
        "Enter a positive voucher amount with no more than two decimal places.",
      );
      return;
    }
    const saved = await runMutation(
      () =>
        apiRequest("/finance/vouchers/", {
          method: "POST",
          body: JSON.stringify({
            voucher_number: String(data.get("voucher_number")).trim(),
            voucher_type: String(data.get("voucher_type")),
            voucher_date: String(data.get("voucher_date")),
            period_id: String(data.get("period_id")),
            counterparty: String(data.get("counterparty") || "").trim(),
            payment_mode: String(data.get("payment_mode") || "").trim(),
            reference_number: String(data.get("reference_number") || "").trim(),
            purpose: String(data.get("purpose")).trim(),
            amount,
            debit_account_id: String(data.get("debit_account_id")),
            credit_account_id: String(data.get("credit_account_id")),
          }),
        }),
      "Voucher draft saved.",
    );
    if (saved) form.reset();
  }

  async function postVoucher(voucherId: string) {
    await runMutation(
      () =>
        apiRequest(`/finance/vouchers/${voucherId}/post/`, {
          method: "POST",
          body: "{}",
        }),
      "Voucher journal posted.",
    );
  }

  async function saveMapping(form: HTMLFormElement) {
    const data = new FormData(form);
    if (data.get("debit_account") === data.get("credit_account")) {
      setError("Choose different debit and credit accounts.");
      return;
    }
    const saved = await runMutation(
      () =>
        apiRequest("/finance/posting-mappings/", {
          method: "PUT",
          body: JSON.stringify({
            source_system: String(data.get("source_system")).trim(),
            component: String(data.get("component")).trim(),
            debit_account: String(data.get("debit_account")),
            credit_account: String(data.get("credit_account")),
            is_active: true,
          }),
        }),
      "Posting mapping saved.",
    );
    if (saved) form.reset();
  }

  async function loadLedger(pageNumber = ledgerPage) {
    if (!reportAccountId) return;
    const params = new URLSearchParams();
    if (reportPeriodId) params.set("period_id", reportPeriodId);
    if (reportFromDate) params.set("from_date", reportFromDate);
    if (reportToDate) params.set("to_date", reportToDate);
    params.set("page", String(pageNumber));
    const query = params.size ? `?${params.toString()}` : "";
    setBusy(true);
    setError("");
    try {
      const result = await apiRequest<LedgerResult>(
        `/finance/ledger/${reportAccountId}/${query}`,
      );
      setLedger(result.data);
      setLedgerPageCount(Number(result.meta.pagination?.total_pages ?? 1));
    } catch {
      setError(
        "General ledger could not be loaded for that account and period.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function loadTrialBalance() {
    const params = new URLSearchParams();
    if (reportPeriodId) params.set("period_id", reportPeriodId);
    if (reportFromDate) params.set("from_date", reportFromDate);
    if (reportToDate) params.set("to_date", reportToDate);
    const query = params.size ? `?${params.toString()}` : "";
    setBusy(true);
    setError("");
    try {
      const result = await apiRequest<TrialBalanceResult>(
        `/finance/trial-balance/${query}`,
      );
      setTrialBalance(result.data.rows);
    } catch {
      setError("Trial balance could not be loaded for that period.");
    } finally {
      setBusy(false);
    }
  }

  async function loadStatement(kind: "profit-loss" | "balance-sheet") {
    const params = new URLSearchParams();
    if (reportPeriodId) params.set("period_id", reportPeriodId);
    if (reportFromDate) params.set("from_date", reportFromDate);
    if (reportToDate)
      params.set(
        kind === "balance-sheet" ? "as_of_date" : "to_date",
        reportToDate,
      );
    setBusy(true);
    setError("");
    try {
      const result = await apiRequest<StatementReport>(
        `/finance/reports/${kind === "profit-loss" ? "profit-loss" : "balance-sheet"}/${params.size ? `?${params}` : ""}`,
      );
      setStatement(result.data);
    } catch {
      setError(
        "Financial statement could not be loaded. Check the selected dates and Finance access.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function post(entryId: string) {
    await runMutation(
      () =>
        apiRequest(`/finance/journal-entries/${entryId}/post/`, {
          method: "POST",
          body: "{}",
        }),
      "Journal posted.",
    );
  }

  async function reverseJournal(form: HTMLFormElement) {
    if (!reversalTarget) return;
    const data = new FormData(form);
    const saved = await runMutation(
      () =>
        apiRequest(`/finance/journal-entries/${reversalTarget.id}/reverse/`, {
          method: "POST",
          body: JSON.stringify({
            period_id: String(data.get("period_id")),
            entry_date: String(data.get("entry_date")),
            reason: String(data.get("reason")),
          }),
        }),
      "Linked reversing journal posted.",
    );
    if (saved) {
      setReversalTarget(null);
      form.reset();
    }
  }

  async function searchAccounts() {
    setBusy(true);
    setError("");
    try {
      const query = new URLSearchParams({ page_size: "100" });
      if (accountSearch.trim()) query.set("search", accountSearch.trim());
      setAccounts(await list<Account>(`/finance/accounts/?${query}`));
    } catch {
      setError(
        "Chart of accounts search failed. Check Finance access and retry.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function searchJournals() {
    setBusy(true);
    setError("");
    try {
      const query = new URLSearchParams({ page_size: "100" });
      if (journalSearch.trim()) query.set("search", journalSearch.trim());
      if (journalStatus) query.set("status", journalStatus);
      setEntries(await list<Entry>(`/finance/journal-entries/?${query}`));
    } catch {
      setError("Journal search failed. Check Finance access and retry.");
    } finally {
      setBusy(false);
    }
  }

  async function editDraft(entry: Entry) {
    const description = window.prompt(
      "Update draft description",
      entry.description,
    );
    if (description === null || description.trim() === "") return;
    await runMutation(
      () =>
        apiRequest(`/finance/journal-entries/${entry.id}/`, {
          method: "PATCH",
          body: JSON.stringify({ description: description.trim() }),
        }),
      "Draft updated.",
    );
  }

  const sections: Array<[Section, string, boolean]> = [
    ["overview", "Overview", canReport],
    ["journals", "Journals", true],
    ["vouchers", "Receipt / payment / contra vouchers", canViewVouchers],
    ["ar", "Accounts receivable", canViewSubledger],
    ["ap", "Accounts payable & supplier invoices", canViewSubledger],
    ["accounts", "Accounts", canConfigureAccounts],
    ["periods", "Periods", canClosePeriods],
    ["mappings", "Posting mappings", canConfigureAccounts],
    ["ledger", "General ledger", canReport],
    ["trial-balance", "Trial balance", canReport],
    ["profit-loss", "Profit & loss", canReport],
    ["balance-sheet", "Balance sheet", canReport],
  ];
  const activeAccounts = accounts.filter(
    (account) => account.is_active && account.is_postable,
  );
  const openPeriods = periods.filter((period) => period.status === "open");
  const fieldClass = "w-full rounded border border-line bg-canvas p-2";

  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-semibold">Finance accounting</h2>
          <Button
            variant="secondary"
            disabled={busy}
            onClick={() => void refresh()}
          >
            Refresh
          </Button>
        </div>
        <p className="text-sm text-muted">
          Journals, account setup, periods, mappings, and reports use the
          hospital Finance API. Payment activity remains in the collections
          workspace.
        </p>
        <nav className="flex flex-wrap gap-2" aria-label="Finance sections">
          {sections
            .filter(([, , visible]) => visible)
            .map(([key, label]) => (
              <Button
                key={key}
                type="button"
                variant={section === key ? "default" : "secondary"}
                onClick={() => {
                  setSection(key);
                  setError("");
                  setSuccess("");
                }}
              >
                {label}
              </Button>
            ))}
        </nav>
        {error && (
          <p className="text-sm text-red-700" role="alert">
            {error}
          </p>
        )}
        {success && (
          <p className="text-sm text-green-700" role="status">
            {success}
          </p>
        )}
        {loading && (
          <p className="text-sm text-muted" role="status">
            Loading Finance records…
          </p>
        )}
      </Card>

      {section === "overview" && canReport && overview && (
        <>
          <Card className="space-y-2">
            <h3 className="font-semibold">{overview.hospital_name}</h3>
            {overview.classification === "synthetic_demo" && (
              <p
                className="rounded border border-amber-400 bg-amber-50 p-3 text-sm text-amber-950"
                role="note"
              >
                LOCAL DEMO · Synthetic data only · Not real hospital financial
                records
              </p>
            )}
            <p className="text-sm text-muted">
              Revenue, expenses, and net income use posted journal lines.
              Receivables and payables show posted invoice balances after active
              allocations; these invoice balances are distinct from GL control
              account reconciliation. Unapplied vouchers appear separately in
              the reconciliation results. Cash and bank totals remain
              unavailable until account classifications are approved.
            </p>
          </Card>
          <div className="grid gap-3 md:grid-cols-3">
            {[
              ["Posted revenue", overview.metrics.posted_revenue],
              ["Posted expenses", overview.metrics.posted_expenses],
              ["Net income", overview.metrics.net_income],
              [
                "Posted AR invoice gross",
                overview.metrics.posted_receivable_invoice_gross,
              ],
              [
                "Active receipt allocations",
                overview.metrics.active_receipt_allocations,
              ],
              [
                "Outstanding receivables",
                overview.metrics.outstanding_receivables,
              ],
              [
                "Posted AP invoice gross",
                overview.metrics.posted_payable_invoice_gross,
              ],
              [
                "Active payment allocations",
                overview.metrics.active_payment_allocations,
              ],
              ["Outstanding payables", overview.metrics.outstanding_payables],
              [
                "Cash and bank balances",
                overview.metrics.cash_and_bank_balances,
              ],
            ].map(([label, amount]) => (
              <Card key={label}>
                <p className="text-sm text-muted">{label}</p>
                <p className="mt-2 text-xl font-semibold">
                  {amount === null
                    ? "Not available"
                    : new Intl.NumberFormat("en-IN", {
                        style: "currency",
                        currency: overview.currency,
                      }).format(Number(amount))}
                </p>
              </Card>
            ))}
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            {(["ar", "ap"] as const).map((side) => {
              const row = reconciliation[side];
              const hasResult =
                row !== null && typeof row.reconciled === "boolean";
              const label =
                side === "ar" ? "Accounts receivable" : "Accounts payable";
              return (
                <Card className="space-y-2" key={side}>
                  <h3 className="font-semibold">{label} reconciliation</h3>
                  <p role="status">
                    {hasResult && row
                      ? row.reconciled
                        ? "Reconciled"
                        : "Review required"
                      : "Reconciliation unavailable"}
                  </p>
                  {hasResult && row && (
                    <dl className="grid grid-cols-2 gap-2 text-sm">
                      <dt>GL control balance</dt>
                      <dd>{row.gl_control_balance}</dd>
                      <dt>Subledger balance</dt>
                      <dd>{row.subledger_balance}</dd>
                      <dt>Unallocated vouchers</dt>
                      <dd>{row.unallocated_control_vouchers}</dd>
                      <dt>Difference</dt>
                      <dd>{row.difference}</dd>
                    </dl>
                  )}
                </Card>
              );
            })}
          </div>
          <Card className="space-y-3">
            <h3 className="font-semibold">Financial periods</h3>
            {overview.financial_periods.length ? (
              <ul className="grid gap-2 md:grid-cols-2">
                {overview.financial_periods.map((period) => (
                  <li
                    className="rounded border border-line p-3"
                    key={period.id}
                  >
                    <span className="font-medium">{period.name}</span>
                    <span className="ml-2 text-sm text-muted">
                      {period.starts_on} to {period.ends_on} · {period.status}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted">No financial periods found.</p>
            )}
          </Card>
          <Card className="space-y-3">
            <h3 className="font-semibold">
              Recent journal entries ({overview.posted_journal_count} posted)
            </h3>
            {overview.recent_journal_entries.length ? (
              <ul className="divide-y divide-line">
                {overview.recent_journal_entries.map((entry) => (
                  <li className="py-2" key={entry.id}>
                    <span className="font-medium">{entry.entry_number}</span>
                    <span className="ml-2">{entry.description}</span>
                    <span className="ml-2 text-sm text-muted">
                      {entry.entry_date} · {entry.status}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted">No journal entries found.</p>
            )}
          </Card>
        </>
      )}

      {section === "journals" && (
        <>
          {canCreate && (
            <Card className="space-y-3">
              <h3 className="font-semibold">Create balanced journal draft</h3>
              {openPeriods.length && activeAccounts.length >= 2 ? (
                <form
                  className="grid gap-3 md:grid-cols-2"
                  onSubmit={(event) => {
                    event.preventDefault();
                    void createDraft(event.currentTarget);
                  }}
                >
                  <label className="space-y-1 text-sm">
                    Open period
                    <select className={fieldClass} name="period_id" required>
                      {openPeriods.map((period) => (
                        <option key={period.id} value={period.id}>
                          {period.name} · {period.starts_on}–{period.ends_on}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="space-y-1 text-sm">
                    Entry date
                    <input
                      className={fieldClass}
                      type="date"
                      name="entry_date"
                      required
                    />
                  </label>
                  <label className="space-y-1 text-sm">
                    Debit account
                    <select
                      className={fieldClass}
                      name="debit_account"
                      required
                    >
                      {activeAccounts.map((account) => (
                        <option key={account.id} value={account.id}>
                          {account.code} · {account.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="space-y-1 text-sm">
                    Credit account
                    <select
                      className={fieldClass}
                      name="credit_account"
                      required
                    >
                      {activeAccounts.map((account) => (
                        <option key={account.id} value={account.id}>
                          {account.code} · {account.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="space-y-1 text-sm">
                    Equal debit and credit amount (INR)
                    <input
                      className={fieldClass}
                      name="amount"
                      inputMode="decimal"
                      pattern="[0-9]+(\.[0-9]{1,2})?"
                      required
                    />
                  </label>
                  <label className="space-y-1 text-sm">
                    Purpose
                    <input
                      className={fieldClass}
                      name="description"
                      maxLength={500}
                      required
                    />
                  </label>
                  <div>
                    <Button disabled={busy} type="submit">
                      Save draft
                    </Button>
                  </div>
                </form>
              ) : (
                <p className="text-sm text-muted">
                  An open period and two active postable accounts are required
                  before a journal can be created.
                </p>
              )}
            </Card>
          )}
          {canPost && reversalTarget && (
            <Card className="space-y-3">
              <h3 className="font-semibold">
                Reverse {reversalTarget.entry_number}
              </h3>
              <p className="text-sm text-muted">
                This creates and posts an immutable linked reversing journal.
                Choose an open period containing the reversal date.
              </p>
              <form
                className="grid gap-3 md:grid-cols-3"
                onSubmit={(event) => {
                  event.preventDefault();
                  void reverseJournal(event.currentTarget);
                }}
              >
                <label className="space-y-1 text-sm">
                  Open period
                  <select className={fieldClass} name="period_id" required>
                    {openPeriods.map((period) => (
                      <option key={period.id} value={period.id}>
                        {period.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1 text-sm">
                  Reversal date
                  <input
                    className={fieldClass}
                    type="date"
                    name="entry_date"
                    required
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Reason
                  <input
                    className={fieldClass}
                    name="reason"
                    maxLength={500}
                    required
                  />
                </label>
                <div className="flex gap-2">
                  <Button disabled={busy || !openPeriods.length} type="submit">
                    Post reversal
                  </Button>
                  <Button
                    variant="secondary"
                    type="button"
                    onClick={() => setReversalTarget(null)}
                  >
                    Cancel
                  </Button>
                </div>
              </form>
            </Card>
          )}
          <Card className="space-y-3 overflow-x-auto">
            <div className="flex flex-wrap items-center gap-3">
              <h3 className="font-semibold">Journal entries</h3>
              <input
                className="rounded border border-line bg-canvas p-2"
                aria-label="Search journals"
                placeholder="Search entry or description"
                value={journalSearch}
                onChange={(event) => setJournalSearch(event.target.value)}
              />
              <select
                className="rounded border border-line bg-canvas p-2"
                aria-label="Journal status"
                value={journalStatus}
                onChange={(event) => setJournalStatus(event.target.value)}
              >
                <option value="">All statuses</option>
                <option value="draft">Draft</option>
                <option value="posted">Posted</option>
              </select>
              <Button
                variant="secondary"
                disabled={busy}
                onClick={() => void searchJournals()}
              >
                Search journals
              </Button>
            </div>
            {visibleEntries.length ? (
              <table className="w-full min-w-[720px] text-left text-sm">
                <thead>
                  <tr className="border-b border-line">
                    {[
                      "Entry",
                      "Date",
                      "Description",
                      "Debit",
                      "Credit",
                      "Status",
                      "Action",
                    ].map((label) => (
                      <th className="p-2" key={label}>
                        {label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {visibleEntries.map((entry) => (
                    <tr className="border-b border-line" key={entry.id}>
                      <td className="p-2">{entry.entry_number}</td>
                      <td className="p-2">{entry.entry_date}</td>
                      <td className="p-2">{entry.description}</td>
                      <td className="p-2">₹{entry.total_debit}</td>
                      <td className="p-2">₹{entry.total_credit}</td>
                      <td className="p-2">{entry.status}</td>
                      <td className="space-x-2 p-2">
                        {canUpdateJournal && entry.status === "draft" && (
                          <Button
                            variant="secondary"
                            disabled={busy}
                            onClick={() => void editDraft(entry)}
                          >
                            Edit
                          </Button>
                        )}
                        {canPost && entry.status === "draft" && (
                          <Button
                            disabled={busy}
                            onClick={() => void post(entry.id)}
                          >
                            Post
                          </Button>
                        )}
                        {canPost &&
                          entry.status === "posted" &&
                          !entry.reversal_of &&
                          !entry.reversal_entry_id && (
                            <Button
                              variant="secondary"
                              disabled={busy}
                              onClick={() => setReversalTarget(entry)}
                            >
                              Reverse
                            </Button>
                          )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="text-sm text-muted">
                No journal entries match these filters.
              </p>
            )}
          </Card>
        </>
      )}

      {section === "vouchers" && canViewVouchers && (
        <>
          {canCreateVoucher && (
            <Card className="space-y-3">
              <h3 className="font-semibold">
                Create receipt, payment or contra voucher
              </h3>
              <p className="text-sm text-muted">
                Choose the debit and credit accounts explicitly. Receipt invoice
                allocation and source-owned payment settlement are not
                configured in this workflow.
              </p>
              {openPeriods.length > 0 && activeAccounts.length > 1 ? (
                <form
                  className="grid gap-3 md:grid-cols-3"
                  onSubmit={(event) => {
                    event.preventDefault();
                    void createVoucher(event.currentTarget);
                  }}
                >
                  <label className="space-y-1 text-sm">
                    Voucher type
                    <select
                      className={fieldClass}
                      name="voucher_type"
                      value={voucherType}
                      onChange={(event) =>
                        setVoucherType(
                          event.target.value as Voucher["voucher_type"],
                        )
                      }
                    >
                      <option value="receipt">Receipt</option>
                      <option value="payment">Payment</option>
                      <option value="contra">Contra</option>
                    </select>
                  </label>
                  <label className="space-y-1 text-sm">
                    Voucher number
                    <input
                      className={fieldClass}
                      name="voucher_number"
                      maxLength={80}
                      required
                    />
                  </label>
                  <label className="space-y-1 text-sm">
                    Date
                    <input
                      className={fieldClass}
                      name="voucher_date"
                      type="date"
                      defaultValue={localDateInputValue()}
                      required
                    />
                  </label>
                  <label className="space-y-1 text-sm">
                    Open period
                    <select className={fieldClass} name="period_id" required>
                      {openPeriods.map((period) => (
                        <option key={period.id} value={period.id}>
                          {period.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  {voucherType !== "contra" && (
                    <>
                      <label className="space-y-1 text-sm">
                        {voucherType === "receipt" ? "Payer" : "Payee"}
                        <input
                          className={fieldClass}
                          name="counterparty"
                          maxLength={200}
                          required
                        />
                      </label>
                      <label className="space-y-1 text-sm">
                        Payment mode
                        <input
                          className={fieldClass}
                          name="payment_mode"
                          maxLength={80}
                          required
                        />
                      </label>
                    </>
                  )}
                  <label className="space-y-1 text-sm">
                    Reference
                    <input
                      className={fieldClass}
                      name="reference_number"
                      maxLength={120}
                    />
                  </label>
                  <label className="space-y-1 text-sm">
                    Amount (INR)
                    <input
                      className={fieldClass}
                      name="amount"
                      inputMode="decimal"
                      pattern="[0-9]+(\.[0-9]{1,2})?"
                      required
                    />
                  </label>
                  <label className="space-y-1 text-sm">
                    Debit account
                    <select
                      className={fieldClass}
                      name="debit_account_id"
                      required
                    >
                      {activeAccounts.map((account) => (
                        <option key={account.id} value={account.id}>
                          {account.code} · {account.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="space-y-1 text-sm">
                    Credit account
                    <select
                      className={fieldClass}
                      name="credit_account_id"
                      required
                    >
                      {activeAccounts.map((account) => (
                        <option key={account.id} value={account.id}>
                          {account.code} · {account.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="space-y-1 text-sm md:col-span-2">
                    Purpose
                    <input
                      className={fieldClass}
                      name="purpose"
                      maxLength={500}
                      required
                    />
                  </label>
                  <div>
                    <Button disabled={busy} type="submit">
                      Save voucher draft
                    </Button>
                  </div>
                </form>
              ) : (
                <p className="text-sm text-muted">
                  An open period and two active postable accounts are required.
                </p>
              )}
            </Card>
          )}
          <Card className="space-y-3 overflow-x-auto">
            <h3 className="font-semibold">Persisted vouchers</h3>
            {vouchers.length ? (
              <table className="w-full min-w-[850px] text-left text-sm">
                <thead>
                  <tr>
                    {[
                      "Number",
                      "Type",
                      "Date",
                      "Counterparty",
                      "Reference",
                      "Amount",
                      "Status",
                      "Journal",
                      "Action",
                    ].map((label) => (
                      <th className="p-2" key={label}>
                        {label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {vouchers.map((voucher) => (
                    <tr className="border-b border-line" key={voucher.id}>
                      <td className="p-2">{voucher.voucher_number}</td>
                      <td className="p-2">{voucher.voucher_type}</td>
                      <td className="p-2">{voucher.voucher_date}</td>
                      <td className="p-2">{voucher.counterparty || "—"}</td>
                      <td className="p-2">{voucher.reference_number || "—"}</td>
                      <td className="p-2">₹{voucher.amount}</td>
                      <td className="p-2">{voucher.status}</td>
                      <td className="p-2">{voucher.journal_entry || "—"}</td>
                      <td className="p-2">
                        {canPost && voucher.status === "draft" && (
                          <Button
                            disabled={busy}
                            onClick={() => void postVoucher(voucher.id)}
                          >
                            Post
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="text-sm text-muted">No vouchers found.</p>
            )}
          </Card>
        </>
      )}

      {section === "accounts" && (
        <>
          {canConfigureAccounts && (
            <Card className="space-y-3">
              <h3 className="font-semibold">Create account</h3>
              <form
                className="grid gap-3 md:grid-cols-3"
                onSubmit={(event) => {
                  event.preventDefault();
                  void createAccount(event.currentTarget);
                }}
              >
                <label className="space-y-1 text-sm">
                  Code
                  <input
                    className={fieldClass}
                    name="code"
                    maxLength={64}
                    required
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Name
                  <input
                    className={fieldClass}
                    name="name"
                    maxLength={200}
                    required
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Type
                  <select className={fieldClass} name="account_type">
                    {(
                      [
                        "asset",
                        "liability",
                        "equity",
                        "revenue",
                        "expense",
                      ] as AccountType[]
                    ).map((type) => (
                      <option key={type}>{type}</option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1 text-sm">
                  Parent account
                  <select className={fieldClass} name="parent">
                    <option value="">No parent</option>
                    {accounts.map((account) => (
                      <option key={account.id} value={account.id}>
                        {account.code} · {account.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex items-center gap-2 text-sm">
                  <input name="is_postable" type="checkbox" defaultChecked />{" "}
                  Postable account
                </label>
                <div>
                  <Button disabled={busy} type="submit">
                    Create account
                  </Button>
                </div>
              </form>
            </Card>
          )}
          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-semibold">Chart of accounts</h3>
              <input
                className="max-w-sm rounded border border-line bg-canvas p-2"
                aria-label="Search accounts"
                placeholder="Search code, name, type"
                value={accountSearch}
                onChange={(event) => setAccountSearch(event.target.value)}
              />
              <Button
                variant="secondary"
                disabled={busy}
                onClick={() => void searchAccounts()}
              >
                Search accounts
              </Button>
            </div>
            {visibleAccounts.length ? (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[650px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-line">
                      {[
                        "Code",
                        "Name",
                        "Type",
                        "Parent",
                        "Postable",
                        "Status",
                        "Action",
                      ].map((label) => (
                        <th className="p-2" key={label}>
                          {label}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {visibleAccounts.map((account) => (
                      <tr className="border-b border-line" key={account.id}>
                        <td className="p-2">{account.code}</td>
                        <td className="p-2">{account.name}</td>
                        <td className="p-2">{account.account_type}</td>
                        <td className="p-2">
                          {accounts.find((row) => row.id === account.parent)
                            ?.code ?? "—"}
                        </td>
                        <td className="p-2">
                          {account.is_postable ? "Yes" : "No"}
                        </td>
                        <td className="p-2">
                          {account.is_active ? "Active" : "Inactive"}
                        </td>
                        <td className="p-2">
                          {canConfigureAccounts && (
                            <Button
                              variant="secondary"
                              disabled={busy}
                              onClick={() =>
                                void runMutation(
                                  () =>
                                    apiRequest(
                                      `/finance/accounts/${account.id}/`,
                                      {
                                        method: "PATCH",
                                        body: JSON.stringify({
                                          is_active: !account.is_active,
                                        }),
                                      },
                                    ),
                                  account.is_active
                                    ? "Account deactivated."
                                    : "Account activated.",
                                )
                              }
                            >
                              {account.is_active ? "Deactivate" : "Activate"}
                            </Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="text-sm text-muted">
                No accounts match this search.
              </p>
            )}
          </Card>
        </>
      )}

      {section === "periods" && (
        <>
          {canClosePeriods && (
            <Card className="space-y-3">
              <h3 className="font-semibold">Create financial period</h3>
              <form
                className="grid gap-3 md:grid-cols-4"
                onSubmit={(event) => {
                  event.preventDefault();
                  void createPeriod(event.currentTarget);
                }}
              >
                <label className="space-y-1 text-sm">
                  Name
                  <input
                    className={fieldClass}
                    name="name"
                    maxLength={120}
                    required
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Starts on
                  <input
                    className={fieldClass}
                    type="date"
                    name="starts_on"
                    required
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Ends on
                  <input
                    className={fieldClass}
                    type="date"
                    name="ends_on"
                    required
                  />
                </label>
                <div className="self-end">
                  <Button disabled={busy} type="submit">
                    Create period
                  </Button>
                </div>
              </form>
            </Card>
          )}
          <Card className="overflow-x-auto">
            <h3 className="mb-3 font-semibold">Financial periods</h3>
            {periods.length ? (
              <table className="w-full min-w-[620px] text-left text-sm">
                <thead>
                  <tr className="border-b border-line">
                    {["Name", "Start", "End", "Status", "Action"].map(
                      (label) => (
                        <th className="p-2" key={label}>
                          {label}
                        </th>
                      ),
                    )}
                  </tr>
                </thead>
                <tbody>
                  {periods.map((period) => (
                    <tr className="border-b border-line" key={period.id}>
                      <td className="p-2">{period.name}</td>
                      <td className="p-2">{period.starts_on}</td>
                      <td className="p-2">{period.ends_on}</td>
                      <td className="p-2">{period.status}</td>
                      <td className="p-2">
                        {canClosePeriods && period.status === "open" && (
                          <Button
                            variant="secondary"
                            disabled={busy}
                            onClick={() =>
                              void runMutation(
                                () =>
                                  apiRequest(
                                    `/finance/periods/${period.id}/close/`,
                                    { method: "POST", body: "{}" },
                                  ),
                                "Financial period closed.",
                              )
                            }
                          >
                            Close period
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="text-sm text-muted">No financial periods found.</p>
            )}
          </Card>
        </>
      )}

      {section === "mappings" && (
        <>
          <Card className="space-y-3">
            <h3 className="font-semibold">Configure source account mapping</h3>
            <p className="text-sm text-muted">
              Choose explicit accounts approved for this source and component.
              No default account mapping is applied.
            </p>
            <form
              className="grid gap-3 md:grid-cols-2"
              onSubmit={(event) => {
                event.preventDefault();
                void saveMapping(event.currentTarget);
              }}
            >
              <label className="space-y-1 text-sm">
                Source system
                <input
                  className={fieldClass}
                  name="source_system"
                  maxLength={40}
                  placeholder="For example, FR-PRL"
                  required
                />
              </label>
              <label className="space-y-1 text-sm">
                Component
                <input
                  className={fieldClass}
                  name="component"
                  maxLength={80}
                  required
                />
              </label>
              <label className="space-y-1 text-sm">
                Debit account
                <select className={fieldClass} name="debit_account" required>
                  {activeAccounts.map((account) => (
                    <option key={account.id} value={account.id}>
                      {account.code} · {account.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="space-y-1 text-sm">
                Credit account
                <select className={fieldClass} name="credit_account" required>
                  {activeAccounts.map((account) => (
                    <option key={account.id} value={account.id}>
                      {account.code} · {account.name}
                    </option>
                  ))}
                </select>
              </label>
              <div>
                <Button
                  disabled={busy || activeAccounts.length < 2}
                  type="submit"
                >
                  Save mapping
                </Button>
              </div>
            </form>
          </Card>
          <Card className="overflow-x-auto">
            <h3 className="mb-3 font-semibold">Configured mappings</h3>
            {mappings.length ? (
              <table className="w-full min-w-[620px] text-left text-sm">
                <thead>
                  <tr className="border-b border-line">
                    {["Source", "Component", "Debit", "Credit", "Status"].map(
                      (label) => (
                        <th className="p-2" key={label}>
                          {label}
                        </th>
                      ),
                    )}
                  </tr>
                </thead>
                <tbody>
                  {mappings.map((mapping) => (
                    <tr className="border-b border-line" key={mapping.id}>
                      <td className="p-2">{mapping.source_system}</td>
                      <td className="p-2">{mapping.component}</td>
                      <td className="p-2">
                        {accounts.find(
                          (account) => account.id === mapping.debit_account,
                        )?.code ?? mapping.debit_account}
                      </td>
                      <td className="p-2">
                        {accounts.find(
                          (account) => account.id === mapping.credit_account,
                        )?.code ?? mapping.credit_account}
                      </td>
                      <td className="p-2">
                        {mapping.is_active ? "Active" : "Inactive"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="text-sm text-muted">
                No posting mappings configured.
              </p>
            )}
          </Card>
        </>
      )}

      {(section === "ledger" ||
        section === "trial-balance" ||
        section === "profit-loss" ||
        section === "balance-sheet") && (
        <>
          <Card className="flex flex-wrap items-end gap-3">
            {section !== "balance-sheet" && (
              <label className="space-y-1 text-sm">
                Period
                <select
                  className={fieldClass}
                  value={reportPeriodId}
                  onChange={(event) => {
                    setReportPeriodId(event.target.value);
                    setLedgerPage(1);
                  }}
                >
                  <option value="">All periods</option>
                  {periods.map((period) => (
                    <option key={period.id} value={period.id}>
                      {period.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {section !== "balance-sheet" && (
              <label className="space-y-1 text-sm">
                From date
                <input
                  className={fieldClass}
                  type="date"
                  value={reportFromDate}
                  onChange={(event) => {
                    setReportFromDate(event.target.value);
                    setLedgerPage(1);
                  }}
                />
              </label>
            )}
            <label className="space-y-1 text-sm">
              {section === "balance-sheet" ? "As of date" : "To date"}
              <input
                className={fieldClass}
                type="date"
                value={reportToDate}
                onChange={(event) => {
                  setReportToDate(event.target.value);
                  setLedgerPage(1);
                }}
              />
            </label>
            {section === "ledger" && (
              <label className="space-y-1 text-sm">
                Account
                <select
                  className={fieldClass}
                  value={reportAccountId}
                  onChange={(event) => {
                    setReportAccountId(event.target.value);
                    setLedgerPage(1);
                  }}
                >
                  {accounts.map((account) => (
                    <option key={account.id} value={account.id}>
                      {account.code} · {account.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <Button
              disabled={busy || (section === "ledger" && !reportAccountId)}
              onClick={() =>
                void (section === "ledger"
                  ? loadLedger()
                  : section === "trial-balance"
                    ? loadTrialBalance()
                    : loadStatement(section))
              }
            >
              Load{" "}
              {section === "ledger"
                ? "ledger"
                : section === "trial-balance"
                  ? "trial balance"
                  : section === "profit-loss"
                    ? "P&L"
                    : "balance sheet"}
            </Button>
          </Card>
          {section === "ledger" && (
            <Card className="overflow-x-auto">
              <h3 className="mb-3 font-semibold">
                {ledger
                  ? `${ledger.account.code} · ${ledger.account.name}`
                  : "General ledger"}
              </h3>
              {ledger?.entries.length ? (
                <>
                  <p className="mb-2 text-sm text-muted">
                    Opening balance: ₹{ledger.opening_balance} · Page{" "}
                    {ledgerPage} of {ledgerPageCount}
                  </p>
                  <table className="w-full min-w-[740px] text-left text-sm">
                    <thead>
                      <tr className="border-b border-line">
                        {[
                          "Date",
                          "Journal",
                          "Description",
                          "Debit",
                          "Credit",
                          "Running balance",
                        ].map((label) => (
                          <th className="p-2" key={label}>
                            {label}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {ledger.entries.map((row) => (
                        <tr
                          className="border-b border-line"
                          key={`${row.entry_id}-${row.entry_number}`}
                        >
                          <td className="p-2">{row.entry_date}</td>
                          <td className="p-2">{row.entry_number}</td>
                          <td className="p-2">{row.description}</td>
                          <td className="p-2">₹{row.debit}</td>
                          <td className="p-2">₹{row.credit}</td>
                          <td className="p-2">₹{row.running_balance}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <div className="mt-3 flex gap-2">
                    <Button
                      variant="secondary"
                      disabled={busy || ledgerPage <= 1}
                      onClick={() => {
                        const page = ledgerPage - 1;
                        setLedgerPage(page);
                        void loadLedger(page);
                      }}
                    >
                      Previous
                    </Button>
                    <Button
                      variant="secondary"
                      disabled={busy || ledgerPage >= ledgerPageCount}
                      onClick={() => {
                        const page = ledgerPage + 1;
                        setLedgerPage(page);
                        void loadLedger(page);
                      }}
                    >
                      Next
                    </Button>
                  </div>
                </>
              ) : (
                <p className="text-sm text-muted">
                  No posted ledger rows returned for this account and period.
                </p>
              )}
            </Card>
          )}
          {section === "trial-balance" && (
            <Card className="overflow-x-auto">
              <h3 className="mb-3 font-semibold">Trial balance</h3>
              {trialBalance.length ? (
                <table className="w-full min-w-[650px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-line">
                      {["Code", "Account", "Debit", "Credit", "Balance"].map(
                        (label) => (
                          <th className="p-2" key={label}>
                            {label}
                          </th>
                        ),
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {trialBalance.map((row) => (
                      <tr className="border-b border-line" key={row.account_id}>
                        <td className="p-2">{row.account_code}</td>
                        <td className="p-2">{row.account_name}</td>
                        <td className="p-2">₹{row.debit}</td>
                        <td className="p-2">₹{row.credit}</td>
                        <td className="p-2">₹{row.balance}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p className="text-sm text-muted">
                  No trial-balance rows returned for this period.
                </p>
              )}
            </Card>
          )}
          {(section === "profit-loss" || section === "balance-sheet") &&
            statement && (
              <Card className="space-y-3 overflow-x-auto">
                <h3 className="font-semibold">
                  {section === "profit-loss"
                    ? "Profit and loss"
                    : `Balance sheet as of ${statement.as_of_date}`}
                </h3>
                {statement.income !== undefined && (
                  <p>
                    Income ₹{statement.income} · Expenses ₹{statement.expenses}{" "}
                    · Net income ₹{statement.net_income}
                  </p>
                )}
                {statement.totals && (
                  <p>
                    Assets ₹{statement.totals.assets} · Liabilities ₹
                    {statement.totals.liabilities} · Equity ₹
                    {statement.totals.equity} · Difference ₹
                    {statement.totals.difference}
                  </p>
                )}
                {statement.classification_limitations.map((item) => (
                  <p className="text-sm text-muted" key={item}>
                    {item}
                  </p>
                ))}
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr>
                      <th className="p-2">Code</th>
                      <th className="p-2">Account</th>
                      <th className="p-2">Type</th>
                      <th className="p-2">Amount</th>
                    </tr>
                  </thead>
                  <tbody>
                    {statement.rows.map((row) => (
                      <tr className="border-b border-line" key={row.account_id}>
                        <td className="p-2">{row.account_code}</td>
                        <td className="p-2">{row.account_name}</td>
                        <td className="p-2">{row.classification}</td>
                        <td className="p-2">
                          ₹{row.net_amount ?? row.balance}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Card>
            )}
        </>
      )}
      {section === "ar" && canViewSubledger && (
        <FinanceSubledgerPanel
          side="ar"
          canCreate={canCreateSubledger}
          canApprove={canPost}
          canReport={canReport}
        />
      )}
      {section === "ap" && canViewSubledger && (
        <FinanceSubledgerPanel
          side="ap"
          canCreate={canCreateSubledger}
          canApprove={canPost}
          canReport={canReport}
        />
      )}
    </div>
  );
}
