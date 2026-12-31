import {
  Fragment,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { AuthContext } from "@/features/iam/authContextHelpers";
import { apiRequest, apiUrl } from "@/lib/api/client";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { FinanceReceiptVoucherDraftWorkspace } from "./FinanceReceiptVoucherDraftWorkspace";
import { FinancePaymentVoucherDraftWorkspace } from "./FinancePaymentVoucherDraftWorkspace";
import { FinanceContraVoucherDraftWorkspace } from "./FinanceContraVoucherDraftWorkspace";
import { FinanceAdjustmentWorkspace } from "./FinanceAdjustmentWorkspace";
import { FinanceControlsWorkspace } from "./FinanceControlsWorkspace";
import { FinanceReviewWorkspace } from "./FinanceReviewWorkspace";
import { FinanceExpenseDraftWorkspace } from "./FinanceExpenseDraftWorkspace";
import { FinanceExpenseCategoryWorkspace } from "./FinanceExpenseCategoryWorkspace";
import { FinanceSubledgerPanel } from "./FinanceSubledgerPanel";
import { InventoryEventReview } from "./InventoryEventReview";
import { FinancePettyCashFundWorkspace } from "./FinancePettyCashFundWorkspace";
import { FinanceOpeningBalanceWorkspace } from "./FinanceOpeningBalanceWorkspace";

type Permission = {
  module_code: string;
  resource_code: string;
  action: string;
};
type Account = {
  id: string;
  code: string;
  name: string;
  account_type: string;
  classification: string;
  description: string;
  normal_balance: string;
  parent: string | null;
  is_active: boolean;
  is_postable: boolean;
};
type PostingMapping = {
  id: string;
  source_system: string;
  component: string;
  debit_account: string;
  credit_account: string;
  is_active: boolean;
};
type FiscalYear = {
  id: string;
  name: string;
  starts_on: string;
  ends_on: string;
  status: string;
};
type Period = {
  id: string;
  fiscal_year: string | null;
  name: string;
  starts_on: string;
  ends_on: string;
  status: string;
};
type CostCentre = {
  id: string;
  code: string;
  name: string;
  description: string;
  department: string | null;
  department_name: string | null;
  is_active: boolean;
};
type BankAccount = {
  id: string;
  code: string;
  name: string;
  bank_name: string;
  masked_reference: string;
  finance_account: string;
  finance_account_code: string;
  finance_account_name: string;
  statement_debit_journal_side: "" | "debit" | "credit";
  is_active: boolean;
};
type BankStatementLine = {
  id: string;
  bank_account: string;
  transaction_date: string;
  reference: string;
  description: string;
  debit: string;
  credit: string;
  status: string;
  matched_journal_line: string | null;
  reconciliation_reason: string;
};
type Journal = {
  id: string;
  entry_number: string;
  entry_date: string;
  description: string;
  status: string;
  total_debit: string;
  total_credit: string;
  created_by_id: string | null;
  submitted_by_id: string | null;
  reversal_of: string | null;
  lines?: Array<{ id: string; account: string; debit: string; credit: string;
    account_code: string; account_name: string; cost_centre_code: string | null }>;
};
type JournalAttachment = {
  id: string;
  entry: string;
  original_filename: string;
  mime_type: string;
  file_size_bytes: number;
  sha256_checksum: string;
  status: "quarantined" | "safe" | "rejected";
  scanned_at: string | null;
  created_at: string;
};
type LedgerData = {
  total_debit: string;
  total_credit: string;
  account: Account;
  opening_balance: string;
  closing_balance: string;
  entries: Array<{
    line_id: string;
    source_system: string;
    source_reference: string;
    reversal_of: string | null;
    entry_id: string;
    entry_number: string;
    entry_date: string;
    description: string;
    debit: string;
    credit: string;
    running_balance: string;
  }>;
};
function LedgerSource({ line, journalAccess, voucherAccess }: {
  line: LedgerData["entries"][number]; journalAccess: boolean; voucherAccess: boolean;
}) {
  const [detail, setDetail] = useState<Journal | null>(null);
  const [voucher, setVoucher] = useState<{voucher_number:string; counterparty:string; amount:string} | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const showVoucher = voucherAccess && line.source_system === "FR-FIN-VOUCHER";
  if (!journalAccess && !showVoucher) return <>{line.entry_number}</>;
  async function load() {
    setLoading(true);
    setError("");
    try {
      if (journalAccess) {
        const result = await apiRequest<Journal>("/finance/journal-entries/" + line.entry_id + "/");
        if (result.data.status !== "posted") throw Error();
        setDetail(result.data);
      }
      if (showVoucher) {
        const result = await apiRequest<Array<{id:string; voucher_number:string; counterparty:string; amount:string}>>(
          "/finance/vouchers/?journal_entry_id=" + line.entry_id);
        const linked = result.data.find(row => row.id === line.source_reference);
        if (!linked) throw Error();
        setVoucher(linked);
      }
    } catch {
      setError("Unable to verify the linked source. Close and reopen to retry.");
    } finally {
      setLoading(false);
    }
  }
  return <details onToggle={event => {
    if (event.currentTarget.open && !loading) void load();
  }}>
    <summary className="cursor-pointer underline">{line.entry_number}</summary>
    {loading ? <p>Loading source…</p> : error ? <p role="alert">{error}</p> : <>
      {journalAccess && detail && <div className="min-w-64">
        <p>Journal totals · {detail.total_debit} debit · {detail.total_credit} credit</p>
        {detail.lines?.map(item => <p key={item.id}>
          {item.account_code} {item.account_name} {item.cost_centre_code ?? ""} · {item.debit} / {item.credit}
        </p>)}
      </div>}
      {showVoucher && voucher && <p>Voucher {voucher.voucher_number} · {voucher.counterparty} · {voucher.amount}</p>}
    </>}
  </details>;
}

type TrialData = {
  accounts: Array<{
    account_id: string;
    account_code: string;
    account_name: string;
    debit_balance: string;
    opening_debit: string;
    opening_credit: string;
    debit: string;
    credit: string;
    credit_balance: string;
  }>;
  total_debit: string;
  total_credit: string;
  difference: string;
  is_balanced: boolean;
};
type DashboardData = {
  income: string;
  expenses: string;
  net_operating_balance: string;
  revenue_expense_trends: Array<{
    month: string;
    income: string;
    expenses: string;
  }>;
  cash_balance: string | null;
  bank_balance: string | null;
  cash_and_bank_balances: string | null;
  accounts_receivable: string | null;
  accounts_payable: string | null;
  supplier_invoice_summary: unknown | null;
  outstanding_invoices: string | null;
  unavailable_metrics: string[];
  metric_availability: Record<string, { available: boolean; reason: string }>;
  pending_journal_approvals: number;
  posted_journal_count: number;
  draft_journal_count: number;
  trial_balance_status: string;
  bank_reconciliation_status: {
    unmatched: number;
    matched: number;
    reconciled: number;
    total: number;
  };
  period_summaries: Array<{
    period_id: string;
    period_name: string;
    starts_on: string;
    ends_on: string;
    income: string;
    expenses: string;
    net_operating_balance: string;
  }>;
  cost_centre_summaries: Array<{
    cost_centre_id: string;
    code: string;
    name: string;
    income: string;
    expenses: string;
    net_operating_balance: string;
  }>;
  recent_audit_activity: Array<{
    id: string;
    event_time: string;
    action: string;
    resource_type: string;
    actor: string | null;
    outcome: string;
  }>;
  recent_transactions: Journal[];
};
type StatementData = {
  cumulative_net_result?: string;
  prior_posted_net?: string;
  closing_posted_net?: string;
  ledger_difference?: string;
  unclassified_net_movement?: string;
  classified_movements?: Record<string,string>;
  unclassified_lines?: number;
  revenue?: string;
  expenses?: string;
  net_result?: string;
  assets?: string;
  liabilities?: string;
  equity?: string;
  difference?: string;
  net_movement?: string;
  complete: boolean;
  includes_opening_balances?: boolean;
  opening_balances_complete?: boolean;
  completeness_reasons?: string[];
  control_digest?: string;
  accounts: Array<{
    code: string;
    name: string;
    type: string;
    amount?: string;
    balance?: string;
  }>;
};
type DepartmentReportData = {
  from: string | null;
  to: string | null;
  period_id: string | null;
  fiscal_year_id: string | null;
  department_filter_id: string | null;
  source: string;
  complete: boolean;
  completeness_reasons: string[];
  missing_lines?: string[];
  allocated_lines?: number;
  control_digest?: string;
  totals: { revenue: string; expenses: string; net_result: string };
  attributed: { revenue: string; expenses: string };
  unattributed: { revenue: string; expenses: string };
  reconciles_to_posted_movement: boolean;
  departments: Array<{
    department_id: string;
    department_code: string;
    department_name: string;
    revenue: string;
    expenses: string;
    net_result: string;
  }>;
};

async function list<T>(path: string): Promise<T[]> {
  const result = await apiRequest<T[] | { results: T[] }>(path);
  return Array.isArray(result.data) ? result.data : (result.data.results ?? []);
}

function allowed(
  permissions: readonly Permission[],
  resource: string,
  action: string,
) {
  return permissions.some(
    (item) =>
      item.module_code === "FR-FIN" &&
      item.resource_code === resource &&
      item.action === action,
  );
}

function downloadRows(name: string, rows: object[]) {
  const fields = Object.keys(rows[0]);
  const quote = (value: unknown) => {
    const text = String(value ?? "");
    const prefix = /^\s*[=+@-]/.test(text) && !/^-?\d+(\.\d+)?$/.test(text) ? "'" : "";
    return '"' + prefix + text.replaceAll('"', '""') + '"';
  };
  const csv = [fields, ...rows.map(row => fields.map(key => Reflect.get(row, key)))]
    .map(row => row.map(quote).join(",")).join("\r\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob(["\uFEFF", csv], {type:"text/csv;charset=utf-8"}));
  link.download = name + ".csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function accountDepth(account: Account, accounts: Account[]) {
  const byId = new Map(accounts.map((row) => [row.id, row]));
  const seen = new Set<string>([account.id]);
  let parentId = account.parent;
  let depth = 0;
  while (parentId && byId.has(parentId) && !seen.has(parentId)) {
    seen.add(parentId);
    depth += 1;
    parentId = byId.get(parentId)?.parent ?? null;
  }
  return depth;
}

function query(values: Record<string, string>) {
  const params = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  const encoded = params.toString();
  return encoded ? "?" + encoded : "";
}

export function FinanceAccountingWorkspace({
  permissions,
  initialSection = "Journals",
}: {
  permissions: readonly Permission[];
  initialSection?: string;
}) {
  const userId = useContext(AuthContext)?.user?.id ?? null;
  const sections = [
    ["Dashboard", allowed(permissions, "report", "view")],
    ["Chart of Accounts", allowed(permissions, "account", "view")],
    ["Posting Mappings", allowed(permissions, "account", "view")],
    ["Fiscal Years & Periods", allowed(permissions, "period", "view")],
    [
      "Opening Balances",
      allowed(permissions, "journal_entry", "create") &&
        allowed(permissions, "account", "view") &&
        allowed(permissions, "period", "view"),
    ],
    ["Cost Centres", allowed(permissions, "cost_centre", "view")],
    ["Expense Categories", allowed(permissions, "expense_category", "view")],
    [
      "Petty Cash Funds",
      allowed(permissions, "petty_cash_fund", "view") ||
        allowed(permissions, "petty_cash_fund", "configure") ||
        allowed(permissions, "petty_cash_custodian", "view") ||
        allowed(permissions, "petty_cash_custodian", "create") ||
        allowed(permissions, "petty_cash_custodian", "update") ||
        allowed(permissions, "petty_cash_movement", "view") ||
        allowed(permissions, "petty_cash_movement", "create") ||
        allowed(permissions, "petty_cash_department_approval", "approve") ||
        allowed(permissions, "petty_cash_finance_approval", "approve") ||
        allowed(permissions, "petty_cash_finance_approval", "reject") ||
        allowed(permissions, "petty_cash_post", "approve"),
    ],
    ["Department Revenue & Expense", allowed(permissions, "report", "view")],
    ["Bank & Reconciliation", allowed(permissions, "bank_account", "view")],
    ["Journals", allowed(permissions, "journal_entry", "view")],
    ["General Ledger", allowed(permissions, "report", "view")],
    ["Trial Balance", allowed(permissions, "report", "view")],
    ["Profit and Loss", allowed(permissions, "report", "view")],
    ["Balance Sheet", allowed(permissions, "report", "view")],
    ["Cash Flow", allowed(permissions, "report", "view")],
    [
      "Financial Adjustments",
      allowed(permissions, "journal_entry", "view") ||
        allowed(permissions, "journal_entry", "create"),
    ],
    ["Finance Audit History", allowed(permissions, "report", "view")],
    [
      "Accounts Receivable",
      allowed(permissions, "ar_invoice", "view") ||
        allowed(permissions, "debtor_account", "view"),
    ],
    [
      "Accounts Payable",
      allowed(permissions, "ap_invoice", "view") ||
        allowed(permissions, "supplier_invoice", "view"),
    ],
    [
      "Voucher Approvals",
      allowed(permissions, "voucher", "view"),
    ],
    ["Petty Cash Movements", allowed(permissions, "petty_cash_movement", "view") ||
      allowed(permissions, "petty_cash_movement", "create")],
    [
      "Adjustment Approvals",
      allowed(permissions, "financial_adjustment", "view") ||
        allowed(permissions, "financial_adjustment", "create") ||
        allowed(permissions, "financial_adjustment_approval", "approve") ||
        allowed(permissions, "financial_adjustment_approval", "reject") ||
        allowed(permissions, "financial_adjustment_post", "approve"),
    ],
    [
      "Receipt Vouchers",
      allowed(permissions, "journal_entry", "view") ||
        allowed(permissions, "journal_entry", "create"),
    ],
    [
      "Payment Vouchers",
      allowed(permissions, "journal_entry", "view") ||
        allowed(permissions, "journal_entry", "create"),
    ],
    [
      "Contra Vouchers",
      allowed(permissions, "journal_entry", "view") ||
        allowed(permissions, "journal_entry", "create"),
    ],
    [
      "Expense Drafts",
      allowed(permissions, "expense_draft", "view") ||
        allowed(permissions, "expense_draft", "create") ||
        allowed(permissions, "expense_approval", "view") ||
        allowed(permissions, "expense_approval", "submit") ||
        allowed(permissions, "expense_approval", "approve") ||
        allowed(permissions, "expense_approval", "reject"),
    ],
    ["Expense Authorities", allowed(permissions, "expense_approval_authority", "view")],
    ["Period Reviews", allowed(permissions, "period", "view")],
    ["Year Reviews", allowed(permissions, "period", "view")],
    ["Bank Corrections", allowed(permissions, "bank_statement", "view")],
    ["Expense Settlements", allowed(permissions,"expense_payout","view") && allowed(permissions,"expense_draft","view")],
    ["Account Reconciliation", allowed(permissions, "account", "view") && allowed(permissions, "report", "view")],
    ["Finance Policies", allowed(permissions, "finance_policy", "view")],
    ["Tax Reporting", allowed(permissions, "report", "view")],
    ["Expense Reconciliation", allowed(permissions, "report", "view") &&
      allowed(permissions, "expense_draft", "view") && allowed(permissions, "expense_approval", "view") &&
      allowed(permissions, "journal_entry", "view")],
    ["Voucher Reconciliation", allowed(permissions, "report", "view") &&
      allowed(permissions, "voucher", "view") && allowed(permissions, "journal_entry", "view")],
    ["Reconciliation Exceptions", allowed(permissions, "report", "view") &&
      allowed(permissions, "ar_invoice", "view") && allowed(permissions, "ap_invoice", "view")],
    ["Other Finance Workflows", allowed(permissions, "report", "view")],
  ]
    .filter((item) => item[1])
    .map((item) => item[0] as string);
  const [section, setSection] = useState(initialSection);
  const activeSection = sections.includes(section)
    ? section
    : (sections[0] ?? "");
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [postingMappings, setPostingMappings] = useState<PostingMapping[]>([]);
  const [editingPostingMapping, setEditingPostingMapping] =
    useState<PostingMapping | null>(null);
  const [accountSearch, setAccountSearch] = useState("");
  const [accountTypeFilter, setAccountTypeFilter] = useState("");
  const [accountStatusFilter, setAccountStatusFilter] = useState("");
  const [editingAccountId, setEditingAccountId] = useState("");
  const [editingPeriodId, setEditingPeriodId] = useState("");
  const [years, setYears] = useState<FiscalYear[]>([]);
  const [periods, setPeriods] = useState<Period[]>([]);
  const [costCentres, setCostCentres] = useState<CostCentre[]>([]);
  const [bankAccounts, setBankAccounts] = useState<BankAccount[]>([]);
  const [bankStatementLines, setBankStatementLines] = useState<
    BankStatementLine[]
  >([]);
  const [bankImportHistory, setBankImportHistory] = useState<
    Array<{
      id: string;
      original_filename: string;
      imported_at: string;
      imported_count: number;
      duplicate_count: number;
    }>
  >([]);
  const [selectedBankAccount, setSelectedBankAccount] = useState("");
  const [bankMatchJournalIds, setBankMatchJournalIds] = useState<
    Record<string, string>
  >({});
  const [bankReconcileReasons, setBankReconcileReasons] = useState<
    Record<string, string>
  >({});
  const [journals, setJournals] = useState<Journal[]>([]);
  const journalRequest = useRef(0);
  const [attachmentEntryId, setAttachmentEntryId] = useState("");
  const [journalAttachments, setJournalAttachments] = useState<
    JournalAttachment[]
  >([]);
  const [journalFilter, setJournalFilter] = useState({
    search: "",
    status: "",
    period_id: "",
    from: "",
    to: "",
  });
  const [ledger, setLedger] = useState<LedgerData | null>(null);
  const [ledgerPage, setLedgerPage] = useState(1);
  const [ledgerExport, setLedgerExport] = useState("");
  const [ledgerPages, setLedgerPages] = useState(1);
  const canExport = allowed(permissions, "report", "export");
  const [trial, setTrial] = useState<TrialData | null>(null);
  const [dashboard, setDashboard] = useState<DashboardData | null>(null);
  const [statement, setStatement] = useState<StatementData | null>(null);
  const [departmentReport, setDepartmentReport] =
    useState<DepartmentReportData | null>(null);
  const [departmentReportFilter, setDepartmentReportFilter] = useState({
    from: "",
    to: "",
    period_id: "",
    fiscal_year_id: "",
    department_id: "",
  });
  const [departmentReportLoading, setDepartmentReportLoading] = useState(false);
  const [statementFilter, setStatementFilter] = useState({ from: "", to: "" });
  const [dashboardScope, setDashboardScope] = useState({
    fiscal_year_id: "",
    period_id: "",
  });
  const [auditFilter, setAuditFilter] = useState({ action: "", resource_type: "", page: 1 });
  const [auditPages, setAuditPages] = useState(1);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditRows, setAuditRows] = useState<
    Array<{
      id: string;
      event_time: string;
      actor: string | null;
      action: string;
      resource_type: string;
      resource_id?: string;
      outcome: string;
      reason: string;
    }>
  >([]);
  const [ledgerAccount, setLedgerAccount] = useState("");
  const [ledgerFrom, setLedgerFrom] = useState("");
  const [ledgerTo, setLedgerTo] = useState("");
  const [ledgerRef, setLedgerRef] = useState("");
  const [trialPeriod, setTrialPeriod] = useState("");
  const [trialFrom, setTrialFrom] = useState("");
  const [trialTo, setTrialTo] = useState("");
  const [reversalId, setReversalId] = useState("");
  const [rejectId, setRejectId] = useState("");
  const [rejectReason, setRejectReason] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const controlAllowed = useCallback((resource: string, action: string) => {
    const prefix = activeSection === "Voucher Approvals" ? "voucher"
      : activeSection === "Petty Cash Movements" ? "petty_cash_" : "financial_adjustment";
    return resource.startsWith(prefix) && allowed(permissions, resource, action);
  }, [activeSection, permissions]);

  async function refreshJournalQueue() {
    if (!allowed(permissions, "journal_entry", "view")) return;
    const version = ++journalRequest.current;
    setJournals([]);
    setError("");
    try {
      const records = await list<Journal>("/finance/journal-entries/" +
        query({ page_size: "100", ...journalFilter }));
      if (version === journalRequest.current) setJournals(records);
    } catch {
      if (version === journalRequest.current) setError("Could not refresh the journal queue. Retry before reviewing.");
    }
  }

  const refresh = useCallback(async () => {
    const version = ++journalRequest.current;
    setError("");
    try {
      const results = await Promise.allSettled([
        allowed(permissions, "account", "view")
          ? list<Account>("/finance/accounts/?page_size=100")
          : Promise.resolve([] as Account[]),
        allowed(permissions, "period", "view")
          ? list<FiscalYear>("/finance/fiscal-years/?page_size=100")
          : Promise.resolve([] as FiscalYear[]),
        allowed(permissions, "period", "view")
          ? list<Period>("/finance/periods/?page_size=100")
          : Promise.resolve([] as Period[]),
        allowed(permissions, "journal_entry", "view")
          ? list<Journal>(
              "/finance/journal-entries/" +
                query({ page_size: "100", ...journalFilter }),
            )
          : Promise.resolve([] as Journal[]),
        allowed(permissions, "cost_centre", "view")
          ? list<CostCentre>("/finance/cost-centres/?page_size=100")
          : Promise.resolve([] as CostCentre[]),
        allowed(permissions, "bank_account", "view")
          ? list<BankAccount>("/finance/bank-accounts/?page_size=100")
          : Promise.resolve([] as BankAccount[]),
        allowed(permissions, "bank_statement", "view")
          ? list<BankStatementLine>(
              "/finance/bank-statement-lines/?page_size=100",
            )
          : Promise.resolve([] as BankStatementLine[]),
        allowed(permissions, "account", "view")
          ? list<PostingMapping>("/finance/posting-mappings/")
          : Promise.resolve([] as PostingMapping[]),
      ]);
      const [accountsResult, yearsResult, periodsResult, journalsResult,
        costCentresResult, bankAccountsResult, statementLinesResult, mappingsResult] = results;
      const a = accountsResult.status === "fulfilled" ? accountsResult.value : [];
      const y = yearsResult.status === "fulfilled" ? yearsResult.value : [];
      const p = periodsResult.status === "fulfilled" ? periodsResult.value : [];
      const j = journalsResult.status === "fulfilled" ? journalsResult.value : [];
      const c = costCentresResult.status === "fulfilled" ? costCentresResult.value : [];
      const b = bankAccountsResult.status === "fulfilled" ? bankAccountsResult.value : [];
      const sl = statementLinesResult.status === "fulfilled" ? statementLinesResult.value : [];
      const pm = mappingsResult.status === "fulfilled" ? mappingsResult.value : [];
      setAccounts(a);
      setYears(y);
      setPeriods(p);
      if (version === journalRequest.current) setJournals(j);
      setCostCentres(c);
      setBankAccounts(b);
      setBankStatementLines(sl);
      setPostingMappings(pm);
      if (!ledgerAccount && a.length) setLedgerAccount(a[0].id);
      if (!selectedBankAccount && b.length) setSelectedBankAccount(b[0].id);
      if ([accountsResult, yearsResult, periodsResult, journalsResult].some(
        (result) => result.status === "rejected",
      )) {
        setError("Some core finance records could not be loaded. Check this account’s Finance view access and retry.");
      } else if ([costCentresResult, bankAccountsResult, statementLinesResult, mappingsResult].some(
        (result) => result.status === "rejected",
      )) {
        setNotice("Core finance records loaded. Some cost centre, bank or posting mapping sections are unavailable for this account.");
      }
    } catch {
      setError("Finance records could not be loaded. Check access and retry.");
    } finally {
      setLoading(false);
    }
  }, [journalFilter, ledgerAccount, permissions, selectedBankAccount]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (!allowed(permissions, "report", "view")) return;
    let current = true;
    setStatement(null);
    const qs = query(activeSection === "Balance Sheet" ? { to: statementFilter.to } : statementFilter);
    if (activeSection === "Dashboard") {
      void apiRequest<DashboardData>(
        "/finance/dashboard/" +
          query({ ...statementFilter, ...dashboardScope }),
      )
        .then((response) => setDashboard(response.data))
        .catch(() => setError("Finance dashboard could not be loaded."));
    } else if (["Profit and Loss", "Balance Sheet", "Cash Flow"].includes(activeSection)) {
      const endpoint = activeSection === "Profit and Loss" ? "profit-and-loss"
        : activeSection === "Balance Sheet" ? "balance-sheet" : "cash-flow";
      void apiRequest<StatementData>("/finance/reports/" + endpoint + "/" + qs)
        .then((response) => { if (current) setStatement(response.data); })
        .catch(() => { if (current) setError(activeSection + " report could not be loaded."); });
    } else if (activeSection === "Department Revenue & Expense") {
      setDepartmentReportLoading(true);
      void apiRequest<DepartmentReportData>(
        "/finance/reports/department-revenue-expense/" +
          query(departmentReportFilter),
      )
        .then((response) => setDepartmentReport(response.data))
        .catch(() =>
          setError(
            "Department revenue and expense report could not be loaded.",
          ),
        )
        .finally(() => setDepartmentReportLoading(false));
    } else if (activeSection === "Finance Audit History") {
      setAuditLoading(true);
      setAuditRows([]);
      setAuditPages(1);
      void apiRequest<typeof auditRows | { results: typeof auditRows }>(
        "/finance/audit-history/" + query({
          page_size: "50", page: String(auditFilter.page),
          action: auditFilter.action, resource_type: auditFilter.resource_type,
        }),
      ).then(({data, meta}) => {
        if (!current) return;
        setAuditRows(Array.isArray(data) ? data : data.results);
        setAuditPages(Number(meta.pagination?.total_pages ?? 1));
      }).catch(() => {
        if (current) setError("Finance audit history could not be loaded.");
      }).finally(() => { if (current) setAuditLoading(false); });
    }
    return () => { current = false; };
  }, [
    activeSection,
    auditFilter,
    dashboardScope,
    departmentReportFilter,
    permissions,
    statementFilter,
  ]);

  useEffect(() => {
    if (!selectedBankAccount || !allowed(permissions, "bank_statement", "view"))
      return;
    void list<{
      id: string;
      original_filename: string;
      imported_at: string;
      imported_count: number;
      duplicate_count: number;
    }>(
      `/finance/bank-accounts/${selectedBankAccount}/statement-imports/?page_size=100`,
    )
      .then(setBankImportHistory)
      .catch(() =>
        setError("Bank statement import history could not be loaded."),
      );
  }, [permissions, selectedBankAccount]);

  async function postForm(event: FormEvent<HTMLFormElement>, path: string) {
    event.preventDefault();
    const form = event.currentTarget;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const formData = new FormData(form);
      const values = Object.fromEntries(formData.entries()) as Record<
        string,
        FormDataEntryValue
      >;
      if (values.parent === "") delete values.parent;
      if (values.department === "") delete values.department;
      if (path === "/finance/accounts/")
        values.is_postable =
          formData.get("is_postable") === "true" ? "true" : "false";
      await apiRequest(path, { method: "POST", body: JSON.stringify(values) });
      form.reset();
      setNotice("Finance record saved.");
      await refresh();
    } catch {
      setError(
        "The Finance API rejected the request. Check fields, period and role permissions.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function savePostingMapping(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = Object.fromEntries(
      new FormData(event.currentTarget).entries(),
    );
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest<PostingMapping>("/finance/posting-mappings/", {
        method: "PUT",
        body: JSON.stringify({
          source_system: values.source_system,
          component: String(values.component ?? "").trim(),
          debit_account: values.debit_account,
          credit_account: values.credit_account,
          is_active: values.is_active === "on",
        }),
      });
      setEditingPostingMapping(null);
      setNotice(
        "Posting mapping saved. It applies only to future posting attempts.",
      );
      await refresh();
    } catch {
      setError(
        "Mapping save failed. Check account ownership, postability, and Finance permission.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function action(
    id: string,
    verb: string,
    data: Record<string, string> = {},
  ) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest("/finance/journal-entries/" + id + "/" + verb + "/", {
        method: "POST",
        body: JSON.stringify(data),
      });
      setRejectId("");
      setRejectReason("");
      setReversalId("");
      setNotice("Journal " + verb + " action completed.");
      await refresh();
    } catch {
      setError(
        "Journal action failed. Check workflow state, approval separation and open period.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function loadJournalAttachments(entryId: string) {
    try {
      const rows = await list<JournalAttachment>(
        `/finance/journal-entries/${entryId}/attachments/`,
      );
      setJournalAttachments(rows);
    } catch {
      setError(
        "Journal attachments could not be loaded. Check Finance attachment access.",
      );
    }
  }

  async function uploadJournalAttachment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!attachmentEntryId) return;
    const form = event.currentTarget;
    const file = new FormData(form).get("file");
    if (!(file instanceof File)) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const body = new FormData();
      body.append("file", file);
      await apiRequest<JournalAttachment>(
        `/finance/journal-entries/${attachmentEntryId}/attachments/`,
        { method: "POST", body },
      );
      form.reset();
      setNotice(
        "Attachment uploaded to private quarantine. Download is available after a clean security scan.",
      );
      await loadJournalAttachments(attachmentEntryId);
    } catch {
      setError(
        "Attachment upload failed. Check file type, size and Finance attachment permission.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function closePeriodOrYear(path: string, id: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest(path + id + "/close/", { method: "POST", body: "{}" });
      setNotice("Finance period closed.");
      await refresh();
    } catch {
      setError(
        "Close was rejected. Resolve outstanding journals and check configuration permission.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function reopenPeriod(period: Period) {
    const reason = window
      .prompt(`Reason for reopening ${period.name}:`)
      ?.trim();
    if (!reason) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest(`/finance/periods/${period.id}/reopen/`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      });
      setNotice("Reopening requested. The period stays closed until independent approval.");
      await refresh();
    } catch {
      setError(
        "Reopen was rejected. Check the reason, period configuration permission, and fiscal year status.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function patchAccount(account: Account, changes: Partial<Account>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest("/finance/accounts/" + account.id + "/", {
        method: "PATCH",
        body: JSON.stringify(changes),
      });
      setNotice("Account configuration updated.");
      await refresh();
    } catch {
      setError(
        "Account update failed. Referenced accounts remain protected from unsafe changes.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function updatePeriod(period: Period, values: Record<string, string>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest("/finance/periods/" + period.id + "/", {
        method: "PATCH",
        body: JSON.stringify(values),
      });
      setEditingPeriodId("");
      setNotice("Accounting period updated.");
      await refresh();
    } catch {
      setError(
        "Period update failed. Closed periods, periods with journals and overlapping dates cannot be changed.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function importBankStatement(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedBankAccount) return;
    const form = event.currentTarget;
    const file = new FormData(form).get("file");
    if (!(file instanceof File)) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await apiRequest<{
        imported_count: number;
        duplicate_count: number;
        idempotent_replay: boolean;
      }>(`/finance/bank-accounts/${selectedBankAccount}/statement-imports/`, {
        method: "POST",
        body: new FormData(form),
      });
      setNotice(
        result.data.idempotent_replay
          ? "This statement file was already imported."
          : `Statement imported: ${result.data.imported_count} new rows, ${result.data.duplicate_count} duplicates.`,
      );
      form.reset();
      await refresh();
    } catch {
      setError(
        "Statement import failed validation. Use UTF-8 CSV with date, reference, description, debit and credit columns.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function bankLineAction(
    lineId: string,
    actionName: "match" | "reconcile",
    body: Record<string, string>,
  ) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest(
        `/finance/bank-statement-lines/${lineId}/${actionName}/`,
        { method: "POST", body: JSON.stringify(body) },
      );
      setNotice(
        `Bank statement line ${actionName === "match" ? "matched" : "reconciled"}.`,
      );
      await refresh();
    } catch {
      setError(
        "Bank statement action failed. Match a posted line with the exact amount and date, then provide a reconciliation reason.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function updateBankDirection(
    bankAccount: BankAccount,
    direction: "" | "debit" | "credit",
  ) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest(`/finance/bank-accounts/${bankAccount.id}/`, {
        method: "PATCH",
        body: JSON.stringify({ statement_debit_journal_side: direction }),
      });
      setNotice("Bank statement direction mapping updated.");
      await refresh();
    } catch {
      setError(
        "Direction mapping could not be changed. Existing statement history keeps its original mapping.",
      );
      await refresh();
    } finally {
      setBusy(false);
    }
  }

  async function createJournal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const amount = String(data.get("amount") ?? "");
    const debitAccount = String(data.get("debit_account") ?? "");
    const creditAccount = String(data.get("credit_account") ?? "");
    if (debitAccount === creditAccount) {
      setError("Debit and credit accounts must differ.");
      return;
    }
    if (!/^(?:0|[1-9]\d*)(?:\.\d{1,2})?$/.test(amount) || Number(amount) <= 0) {
      setError("Enter a positive amount with at most two decimal places.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await apiRequest("/finance/journal-entries/", {
        method: "POST",
        body: JSON.stringify({
          entry_number: "MAN-" + crypto.randomUUID().slice(0, 8).toUpperCase(),
          period_id: String(data.get("period_id")),
          entry_date: String(data.get("entry_date")),
          description: String(data.get("description")),
          source_system: "manual",
          lines: [
            {
              account_id: debitAccount,
              ...(data.get("debit_centre") ? {cost_centre_id: data.get("debit_centre")} : {}),
              description: "Debit",
              debit: amount,
              credit: "0.00",
            },
            {
              account_id: creditAccount,
              ...(data.get("credit_centre") ? {cost_centre_id: data.get("credit_centre")} : {}),
              description: "Credit",
              debit: "0.00",
              credit: amount,
            },
          ],
        }),
      });
      form.reset();
      setNotice("Balanced draft created. Submit it for independent approval.");
      await refresh();
    } catch {
      setError(
        "Draft was not saved. Server-side account, period, balance and permission checks apply.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function loadLedger(event?: FormEvent, page = 1,
    account = ledgerAccount, from = ledgerFrom, to = ledgerTo, reference = ledgerRef) {
    event?.preventDefault();
    if (!account) return;
    setBusy(true);
    setError("");
    try {
      const path = "/finance/ledger/" + account + "/";
      const filters = { from, to, journal_reference: reference };
      const result = await apiRequest<LedgerData>(path +
        query({ ...filters, page: String(page), page_size: "100" }));
      setLedgerExport(path + query({ ...filters, export: "csv" }));
      setLedger(result.data);
      setLedgerPage(page);
      setLedgerPages(Number(result.meta.pagination?.total_pages ?? 1));
    } catch {
      setError(
        "General Ledger could not be loaded. Check account and date filters.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function loadTrial(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await apiRequest<TrialData>(
        "/finance/trial-balance/" +
          query({ period_id: trialPeriod, from: trialFrom, to: trialTo }),
      );
      setTrial(result.data);
    } catch {
      setError(
        "Trial Balance could not be loaded. Check period and date filters.",
      );
    } finally {
      setBusy(false);
    }
  }

  function drill(code: string, from: string, to: string) {
    const account = accounts.find(row => row.code === code);
    if (!account) return <span>{code}</span>;
    return <button className="underline" title="View ledger" onClick={()=>{
      setLedger(null);
      setLedgerAccount(account.id);
      setLedgerFrom(from);
      setLedgerTo(to);
      setLedgerRef("");
      setSection("General Ledger");
      void loadLedger(undefined, 1, account.id, from, to, "");
    }}>{code}</button>;
  }
  const openPeriods = periods.filter((period) => period.status === "open");
  const postable = accounts.filter(
    (account) => account.is_active && account.is_postable,
  );
  const displayedAccounts = accounts.filter(
    (account) =>
      (!accountSearch ||
        (account.code + " " + account.name)
          .toLowerCase()
          .includes(accountSearch.toLowerCase())) &&
      (!accountTypeFilter || account.account_type === accountTypeFilter) &&
      (!accountStatusFilter ||
        String(account.is_active) === accountStatusFilter),
  );
  const departmentOptions = new Map<
    string,
    { id: string; code: string; name: string }
  >();
  for (const centre of costCentres) {
    if (centre.department && centre.department_name) {
      departmentOptions.set(centre.department, {
        id: centre.department,
        code: "",
        name: centre.department_name,
      });
    }
  }
  for (const department of departmentReport?.departments ?? []) {
    departmentOptions.set(department.department_id, {
      id: department.department_id,
      code: department.department_code,
      name: department.department_name,
    });
  }

  if (sections.length === 0) {
    return (
      <Card className="space-y-2">
        <h2 className="font-semibold">Finance accounting</h2>
        <p role="status" className="text-sm text-muted">
          Your current workspace role has no Finance accounting permissions.
          Switch to an authorized Finance role or sign in with a Finance account.
        </p>
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold">Finance accounting</h2>
            <p className="text-sm text-muted">
              Ledger and balance figures come from posted journal lines.
            </p>
          </div>
          <Button
            variant="secondary"
            disabled={busy}
            onClick={() => void refresh()}
          >
            Refresh
          </Button>
        </div>
        <nav
          className="flex flex-wrap gap-2"
          aria-label="Finance accounting sections"
        >
          {sections.map((name) => (
            <Button
              key={name}
              variant={activeSection === name ? "default" : "secondary"}
              onClick={() => {
                setSection(name);
                if (name === "Journals") void refreshJournalQueue();
              }}
            >
              {name}
            </Button>
          ))}
        </nav>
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
      </Card>
      {loading && <Card role="status">Loading Finance records…</Card>}

      {activeSection === "Dashboard" && !loading && (
        <div className="space-y-4">
          <Card>
            <form
              className="grid gap-2 md:grid-cols-4"
              onSubmit={(event) => {
                event.preventDefault();
                const values = new FormData(event.currentTarget);
                setStatementFilter({
                  from: String(values.get("from") ?? ""),
                  to: String(values.get("to") ?? ""),
                });
                setDashboardScope({
                  fiscal_year_id: String(values.get("fiscal_year_id") ?? ""),
                  period_id: String(values.get("period_id") ?? ""),
                });
              }}
            >
              <label className="text-sm">
                From
                <input
                  name="from"
                  type="date"
                  className="mt-1 w-full rounded border p-2"
                  defaultValue={statementFilter.from}
                />
              </label>
              <label className="text-sm">
                To
                <input
                  name="to"
                  type="date"
                  className="mt-1 w-full rounded border p-2"
                  defaultValue={statementFilter.to}
                />
              </label>
              <label className="text-sm">
                Fiscal year
                <select
                  name="fiscal_year_id"
                  className="mt-1 w-full rounded border p-2"
                  defaultValue={dashboardScope.fiscal_year_id}
                >
                  <option value="">All fiscal years</option>
                  {years.map((year) => (
                    <option key={year.id} value={year.id}>
                      {year.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-sm">
                Period
                <select
                  name="period_id"
                  className="mt-1 w-full rounded border p-2"
                  defaultValue={dashboardScope.period_id}
                >
                  <option value="">All periods</option>
                  {periods.map((period) => (
                    <option key={period.id} value={period.id}>
                      {period.name}
                    </option>
                  ))}
                </select>
              </label>
              <Button>Apply filters</Button>
            </form>
          </Card>
          <Card className="space-y-3">
            <h3 className="font-semibold">Finance dashboard</h3>
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              {[
                ["Income", dashboard?.income],
                ["Expenses", dashboard?.expenses],
                ["Net operating balance", dashboard?.net_operating_balance],
                ["Cash balance", dashboard?.cash_balance],
                ["Bank balance", dashboard?.bank_balance],
                ["Accounts receivable", dashboard?.accounts_receivable],
                ["Accounts payable", dashboard?.accounts_payable],
                ["Pending approvals", dashboard?.pending_journal_approvals],
                ["Trial balance", dashboard?.trial_balance_status],
              ].map(([label, value]) => (
                <div key={String(label)} className="rounded border p-3">
                  <p className="text-xs text-muted">{label}</p>
                  <p className="mt-1 font-semibold">{value ?? "Unavailable"}</p>
                </div>
              ))}
            </div>
            <p className="text-xs text-muted">
              Official amounts use posted Finance journals. Unavailable values
              are shown without substituting zero. Configure opening balances
              and approved source integrations before relying on them.
            </p>
            <div className="grid gap-3 md:grid-cols-2">
              <div className="rounded border p-3">
                <h4 className="font-medium">Journal activity</h4>
                <p className="text-sm">
                  Drafts {dashboard?.draft_journal_count ?? "—"} · Pending
                  approval {dashboard?.pending_journal_approvals ?? "—"} ·
                  Posted {dashboard?.posted_journal_count ?? "—"}
                </p>
              </div>
              <div className="rounded border p-3">
                <h4 className="font-medium">Bank reconciliation</h4>
                <p className="text-sm">
                  Unmatched{" "}
                  {dashboard?.bank_reconciliation_status.unmatched ?? "—"} ·
                  Matched {dashboard?.bank_reconciliation_status.matched ?? "—"}{" "}
                  · Reconciled{" "}
                  {dashboard?.bank_reconciliation_status.reconciled ?? "—"}
                </p>
              </div>
            </div>
            <div className="overflow-x-auto rounded border p-3">
              <h4 className="font-medium">Monthly revenue and expense trend</h4>
              <p className="mb-2 text-xs text-muted">
                Posted journal movement only; opening balances are excluded.
              </p>
              {dashboard ? (
                <>
                  <div
                    aria-label="Monthly posted income and expenses bar chart"
                    className="h-72 w-full"
                    role="img"
                  >
                    <ResponsiveContainer height="100%" width="100%">
                      <BarChart
                        data={dashboard.revenue_expense_trends.map((row) => ({
                          month: row.month,
                          income: Number(row.income),
                          expenses: Number(row.expenses),
                        }))}
                        margin={{ top: 8, right: 12, left: 8, bottom: 8 }}
                      >
                        <CartesianGrid strokeDasharray="3 3" />
                        <XAxis dataKey="month" />
                        <YAxis />
                        <Tooltip
                          formatter={(value, name) => [
                            Number(value).toFixed(2),
                            String(name),
                          ]}
                        />
                        <Legend />
                        <Bar dataKey="income" fill="#0f766e" name="Income" />
                        <Bar
                          dataKey="expenses"
                          fill="#d97706"
                          name="Expenses"
                        />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                  {dashboard.revenue_expense_trends.length ? (
                    <table className="w-full text-left text-sm">
                      <thead>
                        <tr>
                          <th className="p-2">Month</th>
                          <th className="p-2">Revenue</th>
                          <th className="p-2">Expenses</th>
                        </tr>
                      </thead>
                      <tbody>
                        {dashboard.revenue_expense_trends.map((row) => (
                          <tr key={row.month} className="border-t">
                            <td className="p-2">{row.month}</td>
                            <td className="p-2">{row.income}</td>
                            <td className="p-2">{row.expenses}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  ) : (
                    <p className="text-sm text-muted">
                      No posted revenue or expense activity for these filters.
                    </p>
                  )}
                </>
              ) : (
                <p className="text-sm text-muted">
                  Dashboard data could not be loaded.
                </p>
              )}
            </div>
            <div className="grid gap-4 xl:grid-cols-2">
              <div className="overflow-x-auto">
                <h4 className="mb-2 font-medium">Period summaries</h4>
                {dashboard?.period_summaries.length ? (
                  <table className="w-full text-left text-sm">
                    <thead>
                      <tr>
                        <th className="p-2">Period</th>
                        <th className="p-2">Income</th>
                        <th className="p-2">Expenses</th>
                        <th className="p-2">Net</th>
                      </tr>
                    </thead>
                    <tbody>
                      {dashboard.period_summaries.map((row) => (
                        <tr key={row.period_id} className="border-t">
                          <td className="p-2">{row.period_name}</td>
                          <td className="p-2">{row.income}</td>
                          <td className="p-2">{row.expenses}</td>
                          <td className="p-2">{row.net_operating_balance}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : (
                  <p className="text-sm text-muted">
                    No posted period activity for these filters.
                  </p>
                )}
              </div>
              <div className="overflow-x-auto">
                <h4 className="mb-2 font-medium">Cost-centre summaries</h4>
                {dashboard?.cost_centre_summaries.length ? (
                  <table className="w-full text-left text-sm">
                    <thead>
                      <tr>
                        <th className="p-2">Cost centre</th>
                        <th className="p-2">Income</th>
                        <th className="p-2">Expenses</th>
                        <th className="p-2">Net</th>
                      </tr>
                    </thead>
                    <tbody>
                      {dashboard.cost_centre_summaries.map((row) => (
                        <tr key={row.cost_centre_id} className="border-t">
                          <td className="p-2">
                            {row.code} · {row.name}
                          </td>
                          <td className="p-2">{row.income}</td>
                          <td className="p-2">{row.expenses}</td>
                          <td className="p-2">{row.net_operating_balance}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : (
                  <p className="text-sm text-muted">
                    No posted cost-centre attribution for these filters.
                  </p>
                )}
              </div>
            </div>
          </Card>
          <Card>
            <h3 className="mb-3 font-semibold">Recent posted journals</h3>
            {dashboard?.recent_transactions.length ? (
              <ul className="divide-y">
                {dashboard.recent_transactions.map((entry) => (
                  <li
                    key={entry.id}
                    className="flex flex-wrap justify-between gap-2 py-2 text-sm"
                  >
                    <span>
                      {entry.entry_number} · {entry.entry_date} ·{" "}
                      {entry.description}
                    </span>
                    <span>
                      Debit {entry.total_debit} / Credit {entry.total_credit}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted">
                No posted journals match the selected filters.
              </p>
            )}
          </Card>
          <Card>
            <h3 className="mb-3 font-semibold">
              Recent financial audit activity
            </h3>
            {dashboard?.recent_audit_activity.length ? (
              <ul className="divide-y">
                {dashboard.recent_audit_activity.map((event) => (
                  <li
                    key={event.id}
                    className="flex flex-wrap justify-between gap-2 py-2 text-sm"
                  >
                    <span>
                      {event.action} · {event.resource_type} ·{" "}
                      {event.actor ?? "System"}
                    </span>
                    <span className="text-muted">
                      {event.event_time} · {event.outcome}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted">
                No recent Finance audit activity.
              </p>
            )}
          </Card>
        </div>
      )}

      {(activeSection === "Profit and Loss" ||
        activeSection === "Balance Sheet" ||
        activeSection === "Cash Flow") &&
        !loading && (
          <div className="space-y-4">
            <Card>
              <form
                className="grid gap-3 sm:grid-cols-3"
                onSubmit={(event) => {
                  event.preventDefault();
                  const values = new FormData(event.currentTarget);
                  setStatementFilter({
                    from: activeSection === "Balance Sheet" ? statementFilter.from : String(values.get("from") ?? ""),
                    to: String(values.get("to") ?? ""),
                  });
                }}
              >
                <label className="text-sm" hidden={activeSection === "Balance Sheet"}>
                  From
                  <input
                    name="from"
                    defaultValue={statementFilter.from}
                    disabled={activeSection === "Balance Sheet"}
                    type="date"
                    className="mt-1 w-full rounded border p-2"
                  />
                </label>
                <label className="text-sm">
                  To / as of
                  <input
                    name="to"
                    defaultValue={statementFilter.to}
                    type="date"
                    className="mt-1 w-full rounded border p-2"
                  />
                </label>
                <Button>Generate report</Button>
              </form>
            </Card>
            <Card className="space-y-3">
              <h3 className="font-semibold">{activeSection}</h3>
              <p role="status" className="text-sm text-amber-800">
                {statement?.complete ? "Reconciled to the reviewed reporting scope." :
                  statement?.completeness_reasons?.join(" ") ||
                  (activeSection === "Cash Flow" && statement?.accounts?.length === 0 && !statement.includes_opening_balances
                    ? "Cash accounts and opening balances are not included. Review the reporting scope."
                    : "Provisional until source reconciliation is confirmed.")}
                {statement?.control_digest && <span className="block break-all">Statement digest {statement.control_digest}</span>}
              </p>
              {statement && (
                <>
                  <p className="text-sm">
                    {activeSection === "Profit and Loss"
                      ? `Revenue ${statement.revenue} · Expenses ${statement.expenses} · Net result ${statement.net_result}`
                      : activeSection === "Balance Sheet"
                        ? `Assets ${statement.assets} · Liabilities ${statement.liabilities} · Equity ${statement.equity} · Difference ${statement.difference}`
                        : `Net movement in configured cash and bank accounts ${statement.net_movement} · Unclassified ${statement.unclassified_net_movement ?? "unknown"}`}
                  </p>
                  {activeSection === "Balance Sheet" && statement.cumulative_net_result !== undefined && (
                    <p>Cumulative revenue less expenses through cutoff {statement.cumulative_net_result} · Unexplained ledger difference {statement.ledger_difference}</p>
                  )}
                  {activeSection === "Cash Flow" && statement.prior_posted_net !== undefined && (
                    <p>Prior posted net {statement.prior_posted_net} · Closing posted net {statement.closing_posted_net} · Ledger difference {statement.ledger_difference}</p>
                  )}
                  {activeSection === "Cash Flow" && statement.classified_movements && (
                    <div className="grid gap-2 sm:grid-cols-2">
                      {Object.entries(statement.classified_movements).map(([name,amount]) =>
                        <div className="rounded border p-3 capitalize" key={name}>{name} · {amount}</div>)}
                      <p>Cash and bank lines awaiting classification · {statement.unclassified_lines}</p>
                    </div>
                  )}
                  {canExport && statement.accounts.length > 0 && <Button onClick={() =>
                    downloadRows(activeSection + "-provisional", statement.accounts)}>Export displayed accounts</Button>}
                  {statement.accounts.length ? (
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-sm">
                        <thead>
                          <tr>
                            {["Code", "Account", "Type", "Amount"].map(
                              (label) => (
                                <th key={label} className="p-2">
                                  {label}
                                </th>
                              ),
                            )}
                          </tr>
                        </thead>
                        <tbody>
                          {statement.accounts.map((row) => (
                            <tr key={row.code} className="border-t">
                              <td className="p-2">{drill(row.code, activeSection === "Balance Sheet" ? "" : statementFilter.from, statementFilter.to)}</td>
                              <td className="p-2">{row.name}</td>
                              <td className="p-2">{row.type}</td>
                              <td className="p-2">
                                {row.amount ?? row.balance}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <p className="text-sm text-muted">
                      No posted account activity matches this report.
                    </p>
                  )}
                </>
              )}
            </Card>
          </div>
        )}

      {activeSection === "Department Revenue & Expense" && !loading && (
        <div className="space-y-4">
          <Card>
            <form
              className="grid gap-3 sm:grid-cols-2 lg:grid-cols-6"
              onSubmit={(event) => {
                event.preventDefault();
                const values = new FormData(event.currentTarget);
                setDepartmentReportFilter({
                  from: String(values.get("from") ?? ""),
                  to: String(values.get("to") ?? ""),
                  period_id: String(values.get("period_id") ?? ""),
                  fiscal_year_id: String(values.get("fiscal_year_id") ?? ""),
                  department_id: String(values.get("department_id") ?? ""),
                });
              }}
            >
              <label className="text-sm">
                From
                <input
                  name="from"
                  type="date"
                  className="mt-1 w-full rounded border p-2"
                  defaultValue={departmentReportFilter.from}
                />
              </label>
              <label className="text-sm">
                To
                <input
                  name="to"
                  type="date"
                  className="mt-1 w-full rounded border p-2"
                  defaultValue={departmentReportFilter.to}
                />
              </label>
              <label className="text-sm">
                Period
                <select
                  name="period_id"
                  className="mt-1 w-full rounded border p-2"
                  defaultValue={departmentReportFilter.period_id}
                >
                  <option value="">All periods</option>
                  {periods.map((period) => (
                    <option key={period.id} value={period.id}>
                      {period.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-sm">
                Fiscal year
                <select
                  name="fiscal_year_id"
                  className="mt-1 w-full rounded border p-2"
                  defaultValue={departmentReportFilter.fiscal_year_id}
                >
                  <option value="">All fiscal years</option>
                  {years.map((year) => (
                    <option key={year.id} value={year.id}>
                      {year.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-sm">
                Department
                <select
                  name="department_id"
                  className="mt-1 w-full rounded border p-2"
                  defaultValue={departmentReportFilter.department_id}
                >
                  <option value="">All departments</option>
                  {[...departmentOptions.values()].map((department) => (
                    <option key={department.id} value={department.id}>
                      {[department.code, department.name]
                        .filter(Boolean)
                        .join(" · ")}
                    </option>
                  ))}
                </select>
              </label>
              <div className="flex items-end">
                <Button disabled={departmentReportLoading}>
                  Generate report
                </Button>
              </div>
            </form>
          </Card>
          {departmentReportLoading && (
            <Card role="status">Loading department report…</Card>
          )}
          {departmentReport && !departmentReportLoading && (
            <Card className="space-y-3">
              <h3 className="font-semibold">Department revenue and expense</h3>
              <p role="status" className="text-sm text-amber-800">
                {departmentReport.complete ? "Reviewed department movement" :
                  departmentReport.completeness_reasons?.join(" ") || "Provisional movement"}
              </p>
              <p className="break-all">Reviewed allocations {departmentReport.allocated_lines ?? 0}
                {" "}· Statement digest {departmentReport.control_digest ?? "Unavailable"}</p>
              {!!departmentReport.missing_lines?.length && <details>
                <summary>Unassigned journal lines (first 100)</summary>
                {departmentReport.missing_lines.map(id => <p key={id}>{id}</p>)}
              </details>}
              <p className="text-sm">
                Revenue {departmentReport.totals.revenue} · Expenses{" "}
                {departmentReport.totals.expenses} · Net result{" "}
                {departmentReport.totals.net_result}
              </p>
              <p className="text-sm text-muted">
                Attributed: revenue {departmentReport.attributed.revenue},
                expenses {departmentReport.attributed.expenses}. Unattributed:
                revenue {departmentReport.unattributed.revenue}, expenses{" "}
                {departmentReport.unattributed.expenses}.
              </p>
              {canExport && departmentReport.departments.length > 0 && <Button onClick={() =>
                downloadRows("department-activity", departmentReport.departments)}>Export departments</Button>}
              {departmentReport.departments.length ? (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[620px] text-left text-sm">
                    <thead>
                      <tr>
                        {["Department", "Revenue", "Expense", "Net result"].map(
                          (label) => (
                            <th key={label} className="p-2">
                              {label}
                            </th>
                          ),
                        )}
                      </tr>
                    </thead>
                    <tbody>
                      {departmentReport.departments.map((department) => (
                        <tr key={department.department_id} className="border-t">
                          <td className="p-2">
                            {[
                              department.department_code,
                              department.department_name,
                            ]
                              .filter(Boolean)
                              .join(" · ")}
                          </td>
                          <td className="p-2">{department.revenue}</td>
                          <td className="p-2">{department.expenses}</td>
                          <td className="p-2">{department.net_result}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="text-sm text-muted">
                  No posted department-attributed movement matches these
                  filters.
                </p>
              )}
            </Card>
          )}
        </div>
      )}

      {activeSection === "Finance Audit History" && !loading && (
        <Card className="overflow-x-auto">
          <h3 className="mb-3 font-semibold">Finance audit history</h3>
          <form className="flex flex-wrap items-end gap-3" onSubmit={event => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            setAuditFilter({action: String(data.get("action")).trim(),
              resource_type: String(data.get("resource_type")).trim(), page: 1});
          }}>
            <label>Exact audit action<input name="action" defaultValue={auditFilter.action}
              className="block rounded border p-2" /></label>
            <label>Record type<input name="resource_type" defaultValue={auditFilter.resource_type}
              className="block rounded border p-2" /></label>
            <Button disabled={auditLoading}>Filter audit history</Button>
          </form>
          {auditLoading ? <p role="status">Loading history…</p> : auditRows.length ? (
            <table className="w-full min-w-[760px] text-left text-sm">
              <thead>
                <tr>
                  {[
                    "When",
                    "Actor",
                    "Action",
                    "Record",
                    "Outcome",
                    "Reason",
                  ].map((label) => (
                    <th key={label} className="p-2">
                      {label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {auditRows.map((row) => (
                  <tr key={row.id} className="border-t">
                    <td className="p-2">
                      {new Date(row.event_time).toLocaleString()}
                    </td>
                    <td className="p-2">{row.actor ?? "System"}</td>
                    <td className="p-2">{row.action}</td>
                    <td className="p-2">{row.resource_type}<small className="block">{row.resource_id}</small></td>
                    <td className="p-2">{row.outcome}</td>
                    <td className="p-2">{row.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p className="text-sm text-muted">
              No Finance audit events are available.
            </p>
          )}
          {auditPages > 1 && <div className="flex items-center gap-3">
            <Button disabled={auditLoading || auditFilter.page <= 1}
              onClick={() => setAuditFilter(f => ({...f, page:f.page - 1}))}>Previous</Button>
            <span>Page {auditFilter.page} of {auditPages}</span>
            <Button disabled={auditLoading || auditFilter.page >= auditPages}
              onClick={() => setAuditFilter(f => ({...f, page:f.page + 1}))}>Next</Button>
          </div>}
        </Card>
      )}

      {activeSection === "Cost Centres" && !loading && (
        <div className="space-y-4">
          {allowed(permissions, "cost_centre", "configure") && (
            <Card>
              <h3 className="mb-3 font-semibold">Create cost centre</h3>
              <form
                className="grid gap-3 md:grid-cols-4"
                onSubmit={(event) =>
                  void postForm(event, "/finance/cost-centres/")
                }
              >
                <label className="text-sm">
                  Code
                  <input
                    name="code"
                    maxLength={40}
                    required
                    className="mt-1 w-full rounded border p-2"
                  />
                </label>
                <label className="text-sm">
                  Name
                  <input
                    name="name"
                    maxLength={160}
                    required
                    className="mt-1 w-full rounded border p-2"
                  />
                </label>
                <label className="text-sm">
                  Description
                  <input
                    name="description"
                    maxLength={500}
                    className="mt-1 w-full rounded border p-2"
                  />
                </label>
                <label className="text-sm">Department ID (optional)
                  <input className="mt-1 w-full rounded border p-2" name="department"
                    list="centre-departments" placeholder="Approved hospital department ID" />
                  <datalist id="centre-departments">
                    {[...departmentOptions.values()].map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
                  </datalist>
                </label>
                <Button disabled={busy}>Create cost centre</Button>
              </form>
            </Card>
          )}
          <Card>
            <h3 className="mb-3 font-semibold">Cost centres</h3>
            {costCentres.length ? (
              <ul className="divide-y">
                {costCentres.map((centre) => (
                  <li
                    key={centre.id}
                    className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm"
                  >
                    <span>
                      <strong>
                        {centre.code} · {centre.name}
                      </strong>
                      {centre.department_name && (
                        <span> · {centre.department_name}</span>
                      )}
                      <span className="block text-muted">
                        {centre.description} ·{" "}
                        {centre.is_active ? "Active" : "Inactive"}
                      </span>
                    </span>
                    {allowed(permissions, "cost_centre", "configure") && (
                      <Button
                        variant="secondary"
                        disabled={busy}
                        onClick={async () => {
                          setBusy(true);
                          try {
                            await apiRequest(
                              "/finance/cost-centres/" + centre.id + "/",
                              {
                                method: "PATCH",
                                body: JSON.stringify({
                                  is_active: !centre.is_active,
                                }),
                              },
                            );
                            await refresh();
                          } catch {
                            setError("Cost centre update failed.");
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        {centre.is_active ? "Deactivate" : "Activate"}
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted">No cost centres configured.</p>
            )}
            <p className="mt-3 text-xs text-muted">
              Only assign approved departments. A centre with journal activity retains its original department.
            </p>
          </Card>
        </div>
      )}

      {activeSection === "Bank & Reconciliation" && !loading && (
        <div className="space-y-4">
          {allowed(permissions, "bank_account", "configure") && (
            <Card>
              <h3 className="mb-3 font-semibold">
                Configure bank account reference
              </h3>
              <form
                className="grid gap-3 md:grid-cols-3"
                onSubmit={(event) =>
                  void postForm(event, "/finance/bank-accounts/")
                }
              >
                <label className="text-sm">
                  Code
                  <input
                    name="code"
                    maxLength={40}
                    required
                    className="mt-1 w-full rounded border p-2"
                  />
                </label>
                <label className="text-sm">
                  Display name
                  <input
                    name="name"
                    maxLength={160}
                    required
                    className="mt-1 w-full rounded border p-2"
                  />
                </label>
                <label className="text-sm">
                  Bank name
                  <input
                    name="bank_name"
                    maxLength={160}
                    className="mt-1 w-full rounded border p-2"
                  />
                </label>
                <label className="text-sm">
                  Masked reference only
                  <input
                    name="masked_reference"
                    maxLength={40}
                    className="mt-1 w-full rounded border p-2"
                    placeholder="•••• 1234"
                  />
                </label>
                <label className="text-sm">
                  Linked Finance account
                  <select
                    name="finance_account"
                    className="mt-1 w-full rounded border p-2"
                    required
                  >
                    {accounts
                      .filter(
                        (account) => account.is_active && account.is_postable,
                      )
                      .map((account) => (
                        <option key={account.id} value={account.id}>
                          {account.code} · {account.name}
                        </option>
                      ))}
                  </select>
                </label>
                <label className="text-sm">
                  Statement debit maps to
                  <select
                    name="statement_debit_journal_side"
                    className="mt-1 w-full rounded border p-2"
                    defaultValue=""
                  >
                    <option value="">Not configured</option>
                    <option value="debit">Journal debit</option>
                    <option value="credit">Journal credit</option>
                  </select>
                </label>
                <Button
                  disabled={
                    busy ||
                    !accounts.some(
                      (account) => account.is_active && account.is_postable,
                    )
                  }
                >
                  Save bank reference
                </Button>
              </form>
              <p className="mt-2 text-xs text-muted">
                No bank credentials or full account numbers are collected. This
                screen does not connect to a bank.
              </p>
              <div className="mt-4 space-y-2">
                <h4 className="text-sm font-medium">
                  Approved direction mapping
                </h4>
                {bankAccounts.map((account) => (
                  <label
                    key={account.id}
                    className="flex flex-wrap items-center gap-3 text-sm"
                  >
                    <span>{account.code} — statement debit maps to</span>
                    <select
                      aria-label={`Statement debit mapping for ${account.code}`}
                      className="rounded border p-2"
                      value={account.statement_debit_journal_side}
                      disabled={busy}
                      onChange={(event) =>
                        void updateBankDirection(
                          account,
                          event.target.value as "" | "debit" | "credit",
                        )
                      }
                    >
                      <option value="">Not configured</option>
                      <option value="debit">Journal debit</option>
                      <option value="credit">Journal credit</option>
                    </select>
                  </label>
                ))}
              </div>
              <p className="mt-2 text-xs text-muted">
                Confirm the bank's CSV convention with the finance owner before
                selecting a mapping. Existing statement history locks it.
              </p>
            </Card>
          )}
          <Card className="space-y-3">
            <h3 className="font-semibold">Bank statement import</h3>
            {bankAccounts.length ? (
              <label className="text-sm">
                Bank account
                <select
                  className="ml-2 rounded border p-2"
                  value={selectedBankAccount}
                  onChange={(event) =>
                    setSelectedBankAccount(event.target.value)
                  }
                >
                  {bankAccounts.map((account) => (
                    <option key={account.id} value={account.id}>
                      {account.code} · {account.name} (
                      {account.finance_account_code})
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <p className="text-sm text-muted">
                Configure a bank account reference to import a statement.
              </p>
            )}
            {selectedBankAccount &&
              allowed(permissions, "bank_statement", "create") && (
                <form
                  className="flex flex-wrap items-end gap-3"
                  onSubmit={(event) => void importBankStatement(event)}
                >
                  <label className="text-sm">
                    UTF-8 CSV
                    <input
                      className="mt-1 block rounded border p-2"
                      type="file"
                      name="file"
                      accept=".csv,text/csv"
                      required
                    />
                  </label>
                  <label>Statement separator
                    <select name="delimiter" className="block rounded border p-2">
                      <option value="comma">Comma</option>
                      <option value="semicolon">Semicolon</option>
                      <option value="tab">Tab</option>
                    </select>
                  </label>
                  <label>Statement date format
                    <select name="date_format" className="block rounded border p-2">
                      <option value="iso">YYYY-MM-DD</option>
                      <option value="dmy">DD/MM/YYYY</option>
                      <option value="mdy">MM/DD/YYYY</option>
                      <option value="dmy_dash">DD-MM-YYYY</option>
                    </select>
                  </label>
                  <details className="w-full">
                    <summary>Map custom CSV headers</summary>
                    <div className="flex flex-wrap gap-2">
                      {["date", "reference", "description", "debit", "credit"].map(key =>
                        <label key={key}>{key} column
                          <input name={"column_" + key} maxLength={160} placeholder={key}
                            className="block rounded border p-2" />
                        </label>
                      )}
                    </div>
                  </details>
                  <Button disabled={busy}>Validate and import</Button>
                </form>
              )}
            <p className="text-xs text-muted">
              Default headers: date, reference, description, debit, credit.
              Limit: 5 MiB and 5,000 rows. Duplicate rows are detected by
              normalized content. Imported rows are never converted into
              journals automatically.
            </p>
            {bankImportHistory.length > 0 && (
              <div>
                <h4 className="font-medium">Recent imports</h4>
                <ul className="text-sm">
                  {bankImportHistory.map((batch) => (
                    <li key={batch.id}>
                      {batch.imported_at} · {batch.original_filename} ·{" "}
                      {batch.imported_count} imported · {batch.duplicate_count}{" "}
                      duplicates
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </Card>
          <Card className="overflow-x-auto">
            <h3 className="mb-3 font-semibold">Statement transactions</h3>
            {bankStatementLines.length ? (
              <table className="w-full min-w-[1000px] text-left text-sm">
                <thead>
                  <tr>
                    {[
                      "Date",
                      "Reference",
                      "Description",
                      "Debit",
                      "Credit",
                      "Status",
                      "Action",
                    ].map((name) => (
                      <th key={name} className="p-2">
                        {name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {bankStatementLines
                    .filter(
                      (line) =>
                        !selectedBankAccount ||
                        line.bank_account === selectedBankAccount,
                    )
                    .map((line) => {
                      const bank = bankAccounts.find(
                        (item) => item.id === line.bank_account,
                      );
                      const statementAmount =
                        line.debit !== "0.00" ? line.debit : line.credit;
                      const mappedDebitSide =
                        bank?.statement_debit_journal_side;
                      const expectedJournalSide = !mappedDebitSide
                        ? null
                        : line.debit !== "0.00"
                          ? mappedDebitSide
                          : mappedDebitSide === "debit"
                            ? "credit"
                            : "debit";
                      const candidates = journals
                        .filter(
                          (entry) =>
                            entry.status === "posted" &&
                            entry.entry_date === line.transaction_date,
                        )
                        .flatMap((entry) =>
                          (entry.lines ?? [])
                            .filter(
                              (journalLine) =>
                                journalLine.account === bank?.finance_account &&
                                (expectedJournalSide === "debit"
                                  ? journalLine.debit === statementAmount
                                  : expectedJournalSide === "credit"
                                    ? journalLine.credit === statementAmount
                                    : false),
                            )
                            .map((journalLine) => ({
                              id: journalLine.id,
                              label: `${entry.entry_number} · ${entry.entry_date} · ${journalLine.debit}/${journalLine.credit}`,
                            })),
                        );
                      return (
                        <tr key={line.id} className="border-t">
                          <td className="p-2">{line.transaction_date}</td>
                          <td className="p-2">{line.reference || "—"}</td>
                          <td className="p-2">{line.description}</td>
                          <td className="p-2">{line.debit}</td>
                          <td className="p-2">{line.credit}</td>
                          <td className="p-2">{line.status}</td>
                          <td className="p-2">
                            {line.status === "matched" && line.matched_journal_line &&
                              allowed(permissions, "bank_statement", "approve") &&
                              <form className="flex gap-2 mb-2" onSubmit={event => {
                                event.preventDefault();
                                const data = new FormData(event.currentTarget);
                                void bankLineAction(line.id, "match", {
                                  previous_line_id: line.matched_journal_line!,
                                  journal_line_id: String(data.get("replacement")),
                                  reason: String(data.get("reason")),
                                });
                              }}>
                                <select name="replacement" required aria-label="Replacement journal">
                                  <option value="">Select replacement</option>
                                  {candidates.filter(c => c.id !== line.matched_journal_line).map(c =>
                                    <option key={c.id} value={c.id}>{c.label}</option>)}
                                </select>
                                <input required name="reason" maxLength={500} placeholder="Correction reason" />
                                <Button disabled={busy}>Correct match</Button>
                              </form>}
                            {line.status === "unmatched" &&
                            allowed(
                              permissions,
                              "bank_statement",
                              "approve",
                            ) ? (
                              !expectedJournalSide ? (
                                <span className="text-muted">
                                  Configure the approved debit/credit mapping
                                  first.
                                </span>
                              ) : (
                                <div className="flex min-w-72 gap-2">
                                  <select
                                    aria-label={`Journal match for ${line.reference || line.id}`}
                                    className="rounded border p-1"
                                    value={bankMatchJournalIds[line.id] ?? ""}
                                    onChange={(event) =>
                                      setBankMatchJournalIds((current) => ({
                                        ...current,
                                        [line.id]: event.target.value,
                                      }))
                                    }
                                  >
                                    <option value="">
                                      Select exact posted match
                                    </option>
                                    {candidates.map((candidate) => (
                                      <option
                                        key={candidate.id}
                                        value={candidate.id}
                                      >
                                        {candidate.label}
                                      </option>
                                    ))}
                                  </select>
                                  <Button
                                    disabled={
                                      busy || !bankMatchJournalIds[line.id]
                                    }
                                    onClick={() =>
                                      void bankLineAction(line.id, "match", {
                                        journal_line_id:
                                          bankMatchJournalIds[line.id],
                                      })
                                    }
                                  >
                                    Match
                                  </Button>
                                </div>
                              )
                            ) : line.status === "matched" &&
                              allowed(
                                permissions,
                                "bank_statement",
                                "release",
                              ) ? (
                              <form
                                className="flex min-w-72 gap-2"
                                onSubmit={(event) => {
                                  event.preventDefault();
                                  void bankLineAction(line.id, "reconcile", {
                                    expected_line_id: line.matched_journal_line ?? "",
                                    reason: bankReconcileReasons[line.id] ?? "",
                                  });
                                }}
                              >
                                <input
                                  className="rounded border p-1"
                                  aria-label={`Reconciliation reason for ${line.reference || line.id}`}
                                  value={bankReconcileReasons[line.id] ?? ""}
                                  onChange={(event) =>
                                    setBankReconcileReasons((current) => ({
                                      ...current,
                                      [line.id]: event.target.value,
                                    }))
                                  }
                                  required
                                  placeholder="Reason"
                                />
                                <Button disabled={busy}>Reconcile</Button>
                              </form>
                            ) : line.status === "reconciled" ? (
                              line.reconciliation_reason
                            ) : (
                              "—"
                            )}
                          </td>
                        </tr>
                      );
                    })}
                </tbody>
              </table>
            ) : (
              <p className="text-sm text-muted">
                No statement transactions have been imported.
              </p>
            )}
          </Card>
        </div>
      )}

      {["Expense Settlements", "Year Reviews", "Bank Corrections", "Account Reconciliation", "Expense Authorities", "Period Reviews", "Finance Policies", "Tax Reporting", "Reconciliation Exceptions", "Voucher Reconciliation", "Expense Reconciliation"].includes(activeSection) && (
        <FinanceReviewWorkspace key={activeSection} section={activeSection}
          allowed={(resource, action) => allowed(permissions, resource, action)} />
      )}
      {activeSection === "Other Finance Workflows" && !loading && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Additional Finance workflows</h3>
          <p className="text-sm text-muted">
            Implemented Finance workspaces remain available in the navigation.
            The remaining items identify upstream contracts or accounting
            policies that still need owner acceptance.
          </p>
          <p className="text-sm text-amber-800">
            Receipt, payment and contra vouchers support maker-checker approval
            and journal posting. External payment and bank transfer execution
            remains with the source systems.
          </p>
          <ul className="grid gap-2 sm:grid-cols-2">
            {[
              {
                name: "Accounts receivable and payment allocation",
                blocker:
                  "Finance AR posting and voucher allocations exist. Billing invoice and Payments event consumers still need durable source events, approved mappings and reconciliation acceptance.",
              },
              {
                name: "Accounts payable and supplier accounting",
                blocker:
                  "Verified Procurement handoffs can now import as Finance AP drafts. Posting and Procurement acknowledgement remain gated on an approved consumer contract and account mapping.",
              },
              {
                name: "Expense classification, approval and reporting",
                blocker:
                  "Approved expenses can submit an explicit expense-to-cash/bank journal through maker-checker. External payout execution and report reconciliation remain to be verified.",
              },
              {
                name: "Petty cash register and reconciliation",
                blocker:
                  "Petty cash now has a journal-backed transaction lifecycle and reviewed count snapshots. Shared role grants, opening fund transactions, account mappings and live reconciliation remain to be verified.",
              },
              {
                name: "Inventory and asset financial posting",
                blocker:
                  "No approved Inventory/Asset event with source identity, valuation, posting date, correction and acknowledgement semantics is connected to Finance.",
              },
              {
                name: "Department allocation rules",
                blocker:
                  "Reports retain unattributed amounts; required allocation rules are pending approval.",
              },
              {
                name: "Cash flow report",
                blocker:
                  "A partial bank-ledger movement report is available. Cash-account coverage, approved cash-flow classifications, and opening balances are still required for a complete statement.",
              },
              {
                name: "Tax and statutory reports",
                blocker:
                  "Tax jurisdiction, rates, basis and account mappings need Finance/Legal approval.",
              },
              {
                name: "Additional financial exports",
                blocker:
                  "Export scope and authorization remain to be confirmed; the current trial-balance export is separate.",
              },
              {
                name: "Voucher approval and posting",
                blocker:
                  "Receipt, payment, and contra drafts now enter the journal maker-checker workflow with explicit account selections. Runtime and role-grant verification remain pending.",
              },
              {
                name: "Financial adjustments and closed-period corrections",
                blocker:
                  "A reasoned adjustment workflow with separate approval and posting controls is available. Period reopen now requires a reason and an open fiscal year. Runtime and role-grant verification remain pending.",
              },
            ].map(({ name, blocker }) => (
              <li key={name} className="rounded border p-3 text-sm">
                <strong>{name}</strong>
                <p className="mt-1 text-muted">Remaining gap — {blocker}</p>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {activeSection === "Accounts Receivable" && !loading && (
        <FinanceSubledgerPanel
          side="ar"
          canViewInvoices={allowed(permissions, "ar_invoice", "view")}
          canViewParties={allowed(permissions, "debtor_account", "view")}
          canCreate={allowed(permissions, "ar_invoice", "create")}
          canCreateParty={allowed(permissions, "debtor_account", "create")}
          canApprove={allowed(permissions, "ar_invoice", "approve")}
          canReport={allowed(permissions, "report", "view")}
          canTax={allowed(permissions, "tax_register", "view") && allowed(permissions, "tax_register", "create")}
          canAllocate={allowed(permissions, "receipt_allocation", "allocate")}
          canSubmit={allowed(permissions, "ar_invoice", "submit")}
          canReject={allowed(permissions, "ar_invoice", "reject")}
          canPost={allowed(permissions, "ar_invoice", "release")}
          canCancel={allowed(permissions, "ar_invoice", "cancel")}
          canReverseAllocation={allowed(permissions, "subledger_allocation", "reverse")}
        />
      )}

      {activeSection === "Accounts Payable" && !loading && (
        <FinanceSubledgerPanel
          side="ap"
          support={{
            documents: allowed(permissions, "ap_document", "view"),
            upload: allowed(permissions, "ap_document", "create"),
            plans: allowed(permissions, "ap_payment_plan", "view"),
            edit: allowed(permissions, "ap_payment_plan", "update"),
          }}
          canViewInvoices={allowed(permissions, "ap_invoice", "view")}
          canViewParties={allowed(permissions, "supplier_invoice", "view")}
          canCreate={allowed(permissions, "ap_invoice", "create")}
          canCreateParty={allowed(permissions, "supplier_invoice", "create")}
          canApprove={allowed(permissions, "ap_invoice", "approve")}
          canReport={allowed(permissions, "report", "view")}
          canAllocate={allowed(permissions, "payment_allocation", "allocate")}
          canSubmit={allowed(permissions, "ap_invoice", "submit")}
          canReject={allowed(permissions, "ap_invoice", "reject")}
          canPost={allowed(permissions, "ap_invoice", "release")}
          canCancel={allowed(permissions, "ap_invoice", "cancel")}
          canReverseAllocation={allowed(permissions, "subledger_allocation", "reverse")}
        />
      )}

      {["Voucher Approvals", "Petty Cash Movements", "Adjustment Approvals"].includes(activeSection) && !loading && (
        <FinanceControlsWorkspace key={activeSection} allowed={controlAllowed}
          accounts={postable} periods={openPeriods} journals={journals} />
      )}
      {activeSection === "Financial Adjustments" && !loading && (
        <FinanceAdjustmentWorkspace permissions={permissions} userId={userId} />
      )}

      {["Receipt Vouchers", "Payment Vouchers", "Contra Vouchers"].includes(activeSection) && (
        <>
          <datalist id="voucher-periods">
            {openPeriods.map((period) => <option key={period.id} value={period.id}>{period.name}</option>)}
          </datalist>
          <datalist id="voucher-accounts">
            {postable.map((account) => <option key={account.id} value={account.id}>{account.code} · {account.name}</option>)}
          </datalist>
        </>
      )}
      {activeSection === "Receipt Vouchers" && !loading && (
        <FinanceReceiptVoucherDraftWorkspace
          canView={allowed(permissions, "journal_entry", "view")}
          canCreate={allowed(permissions, "journal_entry", "create")}
          canEdit={allowed(permissions, "journal_entry", "update")}
          canSubmit={allowed(permissions, "voucher", "submit")}
          canApprove={allowed(permissions, "journal_entry", "approve")}
          canReject={allowed(permissions, "journal_entry", "reject")}
          canPost={allowed(permissions, "journal_entry", "approve")}
        />
      )}

      {activeSection === "Payment Vouchers" && !loading && (
        <FinancePaymentVoucherDraftWorkspace
          canView={allowed(permissions, "journal_entry", "view")}
          canCreate={allowed(permissions, "journal_entry", "create")}
          canEdit={allowed(permissions, "journal_entry", "update")}
          canSubmit={allowed(permissions, "voucher", "submit")}
          canApprove={allowed(permissions, "journal_entry", "approve")}
          canReject={allowed(permissions, "journal_entry", "reject")}
          canPost={allowed(permissions, "journal_entry", "approve")}
        />
      )}

      {activeSection === "Contra Vouchers" && !loading && (
        <FinanceContraVoucherDraftWorkspace
          canView={allowed(permissions, "journal_entry", "view")}
          canCreate={allowed(permissions, "journal_entry", "create")}
          canEdit={allowed(permissions, "journal_entry", "update")}
          canViewBankAccounts={allowed(permissions, "bank_account", "view")}
          canApprove={allowed(permissions, "journal_entry", "approve")}
          canReject={allowed(permissions, "journal_entry", "reject")}
          canPost={allowed(permissions, "journal_entry", "approve")}
        />
      )}

      {activeSection === "Expense Drafts" && !loading && (
        <FinanceExpenseDraftWorkspace
          canViewAccounts={allowed(permissions, "account", "view")}
          canView={allowed(permissions, "expense_draft", "view")}
          canCreate={
            allowed(permissions, "expense_draft", "create") &&
            allowed(permissions, "expense_category", "view")
          }
          canEdit={
            allowed(permissions, "expense_draft", "update") &&
            allowed(permissions, "expense_category", "view")
          }
          canViewCategories={allowed(permissions, "expense_category", "view")}
          canViewEvidence={allowed(permissions, "expense_evidence", "view")}
          canUploadEvidence={allowed(permissions, "expense_evidence", "create")}
          canViewCostCentres={allowed(permissions, "cost_centre", "view")}
          canViewEvidencePolicy={allowed(
            permissions,
            "expense_evidence_policy",
            "view",
          )}
          canSubmit={allowed(permissions, "expense_approval", "submit")}
          canViewApprovals={allowed(permissions, "expense_approval", "view")}
          canApprove={allowed(permissions, "expense_approval", "approve")}
          canReject={allowed(permissions, "expense_approval", "reject")}
          currentUserId={userId}
        />
      )}

      {activeSection === "Expense Categories" && !loading && (
        <FinanceExpenseCategoryWorkspace
          canView={allowed(permissions, "expense_category", "view")}
          canConfigure={allowed(permissions, "expense_category", "configure")}
        />
      )}

      {activeSection === "Petty Cash Funds" && !loading && (
        <FinancePettyCashFundWorkspace
          canView={allowed(permissions, "petty_cash_fund", "view")}
          canConfigure={allowed(permissions, "petty_cash_fund", "configure")}
          canViewCustodian={allowed(
            permissions,
            "petty_cash_custodian",
            "view",
          )}
          canConfigureCustodian={allowed(
            permissions,
            "petty_cash_custodian",
            "configure",
          )}
          canViewTransactions={allowed(
            permissions,
            "petty_cash_transaction",
            "view",
          )}
          canCreateTransactions={allowed(
            permissions,
            "petty_cash_transaction",
            "create",
          )}
          canSubmitTransactions={allowed(
            permissions,
            "petty_cash_transaction",
            "submit",
          )}
          canApproveTransactions={allowed(
            permissions,
            "petty_cash_transaction",
            "approve",
          )}
          canRejectTransactions={allowed(
            permissions,
            "petty_cash_transaction",
            "reject",
          )}
          canPostTransactions={allowed(
            permissions,
            "petty_cash_transaction",
            "release",
          )}
          canViewReconciliations={allowed(
            permissions,
            "petty_cash_reconciliation",
            "view",
          )}
          canCreateReconciliations={allowed(
            permissions,
            "petty_cash_reconciliation",
            "create",
          )}
          canApproveReconciliations={allowed(
            permissions,
            "petty_cash_reconciliation",
            "approve",
          )}
          canRejectReconciliations={allowed(
            permissions,
            "petty_cash_reconciliation",
            "reject",
          )}
        />
      )}

      {activeSection === "Accounts Receivable" && !loading && (
        <FinanceSubledgerPanel
          side="ar"
          canViewInvoices={allowed(permissions, "ar_invoice", "view")}
          canViewParties={allowed(permissions, "debtor_account", "view")}
          canCreateParty={allowed(permissions, "debtor_account", "create")}
          canCreate={allowed(permissions, "ar_invoice", "create")}
          canApprove={allowed(permissions, "ar_invoice", "approve")}
          canReport={allowed(permissions, "report", "view")}
          canAllocate={allowed(permissions, "receipt_allocation", "allocate")}
          canSubmit={allowed(permissions, "ar_invoice", "submit")}
          canReject={allowed(permissions, "ar_invoice", "reject")}
          canPost={allowed(permissions, "ar_invoice", "release")}
          canCancel={allowed(permissions, "ar_invoice", "cancel")}
          canReverseAllocation={allowed(permissions, "subledger_allocation", "reverse")}
        />
      )}
      {activeSection === "Accounts Payable" && !loading && (
        <FinanceSubledgerPanel
          side="ap"
          canViewInvoices={allowed(permissions, "ap_invoice", "view")}
          canViewParties={allowed(permissions, "supplier_invoice", "view")}
          canCreateParty={false}
          canCreate={allowed(permissions, "ap_invoice", "create")}
          canApprove={allowed(permissions, "ap_invoice", "approve")}
          canReport={allowed(permissions, "report", "view")}
          canAllocate={allowed(permissions, "payment_allocation", "allocate")}
          canSubmit={allowed(permissions, "ap_invoice", "submit")}
          canReject={allowed(permissions, "ap_invoice", "reject")}
          canPost={allowed(permissions, "ap_invoice", "release")}
          canCancel={allowed(permissions, "ap_invoice", "cancel")}
          canReverseAllocation={allowed(permissions, "subledger_allocation", "reverse")}
        />
      )}
      {activeSection === "Posting Mappings" && !loading && (
        <div className="space-y-4">
          {allowed(permissions, "report", "view") && <InventoryEventReview />}
          <Card className="space-y-3">
            <h3 className="font-semibold">Finance posting mappings</h3>
            <p className="text-sm text-muted">
              Configure mappings only from Finance-approved account values and
              the exact component keys published by each source workflow.
              Mappings are hospital-scoped and audited.
              For FR-INV, save stock_consumed or stock_disposed as inactive
              until Finance approves activation. For supplier invoices use FR-FIN and ap_invoice.
            </p>
            {allowed(permissions, "account", "configure") ? (
              <form
                key={editingPostingMapping?.id ?? "new-posting-mapping"}
                className="grid gap-3 md:grid-cols-3"
                onSubmit={(event) => void savePostingMapping(event)}
              >
                <label className="text-sm">
                  Source system
                  <select
                    name="source_system"
                    onChange={(event) => {
                      const active = event.currentTarget.form?.elements.namedItem("is_active");
                      if (active instanceof HTMLInputElement) {
                        active.disabled = event.currentTarget.value === "FR-INV";
                        if (active.disabled) active.checked = false;
                      }
                    }}
                    className="mt-1 w-full rounded border p-2"
                    defaultValue={
                      editingPostingMapping?.source_system ?? "FR-BIL"
                    }
                  >
                    {[
                      "FR-BIL",
                      "FR-PAY",
                      "FR-PRO",
                      "FR-FIN",
                      "FR-INV",
                      "FR-PRL",
                      "FR-INS",
                      "FR-GOV",
                    ].map((source) => (
                      <option key={source}>{source}</option>
                    ))}
                  </select>
                </label>
                <label className="text-sm">
                  Exact component key
                  <input
                    name="component"
                    list="finance-mapping-components"
                    className="mt-1 w-full rounded border p-2"
                    maxLength={80}
                    required
                    defaultValue={editingPostingMapping?.component ?? ""}
                  />
                  <datalist id="finance-mapping-components">
                    <option value="stock_consumed" />
                    <option value="stock_disposed" />
                    <option value="ap_invoice" />
                    <option value="ar_invoice" />
                  </datalist>
                </label>
                <label className="text-sm">
                  Debit account
                  <select
                    name="debit_account"
                    className="mt-1 w-full rounded border p-2"
                    defaultValue={editingPostingMapping?.debit_account ?? ""}
                    required
                  >
                    <option value="">Select account</option>
                    {accounts
                      .filter(
                        (account) => account.is_active && account.is_postable,
                      )
                      .map((account) => (
                        <option key={account.id} value={account.id}>
                          {account.code} · {account.name}
                        </option>
                      ))}
                  </select>
                </label>
                <label className="text-sm">
                  Credit account
                  <select
                    name="credit_account"
                    className="mt-1 w-full rounded border p-2"
                    defaultValue={editingPostingMapping?.credit_account ?? ""}
                    required
                  >
                    <option value="">Select account</option>
                    {accounts
                      .filter(
                        (account) => account.is_active && account.is_postable,
                      )
                      .map((account) => (
                        <option key={account.id} value={account.id}>
                          {account.code} · {account.name}
                        </option>
                      ))}
                  </select>
                </label>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    name="is_active"
                    defaultChecked={editingPostingMapping?.is_active ?? false}
                  />{" "}
                  Active with a released mapping policy
                </label>
                <div className="flex gap-2">
                  <Button disabled={busy}>
                    {editingPostingMapping ? "Update mapping" : "Save mapping"}
                  </Button>
                  {editingPostingMapping && (
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => setEditingPostingMapping(null)}
                    >
                      Cancel edit
                    </Button>
                  )}
                </div>
              </form>
            ) : (
              <p className="text-sm text-muted">
                Your role can view mappings but cannot configure them.
              </p>
            )}
          </Card>
          <Card className="overflow-x-auto">
            <h3 className="mb-3 font-semibold">Configured mappings</h3>
            {postingMappings.length ? (
              <table className="w-full min-w-[700px] text-left text-sm">
                <thead>
                  <tr>
                    {[
                      "Source",
                      "Component",
                      "Debit account",
                      "Credit account",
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
                  {postingMappings.map((mapping) => (
                    <tr className="border-t" key={mapping.id}>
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
                      <td className="p-2">
                        {allowed(permissions, "account", "configure") && (
                          <Button
                            type="button"
                            variant="secondary"
                            onClick={() => setEditingPostingMapping(mapping)}
                          >
                            Edit
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="text-sm text-muted">
                No posting mappings are configured.
              </p>
            )}
          </Card>
        </div>
      )}

      {activeSection === "Chart of Accounts" && !loading && (
        <div className="space-y-4">
          {allowed(permissions, "account", "configure") && (
            <Card>
              <h3 className="mb-3 font-semibold">Create account</h3>
              <form
                className="grid gap-3 md:grid-cols-3"
                onSubmit={(event) => void postForm(event, "/finance/accounts/")}
              >
                <label className="text-sm">
                  Code
                  <input
                    className="mt-1 w-full rounded border p-2"
                    name="code"
                    maxLength={64}
                    required
                  />
                </label>
                <label className="text-sm">
                  Name
                  <input
                    className="mt-1 w-full rounded border p-2"
                    name="name"
                    maxLength={200}
                    required
                  />
                </label>
                <label className="text-sm">
                  Account type
                  <select
                    className="mt-1 w-full rounded border p-2"
                    name="account_type"
                  >
                    {["asset", "liability", "equity", "revenue", "expense"].map(
                      (type) => (
                        <option key={type}>{type}</option>
                      ),
                    )}
                  </select>
                </label>
                <label className="text-sm">
                  Classification
                  <input
                    className="mt-1 w-full rounded border p-2"
                    name="classification"
                    maxLength={100}
                  />
                </label>
                <label className="text-sm">
                  Normal balance
                  <select
                    className="mt-1 w-full rounded border p-2"
                    name="normal_balance"
                    defaultValue=""
                  >
                    <option value="">Use standard account type</option>
                    <option value="debit">Debit</option>
                    <option value="credit">Credit</option>
                  </select>
                </label>
                <label className="text-sm md:col-span-2">
                  Description
                  <input
                    className="mt-1 w-full rounded border p-2"
                    name="description"
                    maxLength={500}
                  />
                </label>
                <label className="text-sm">
                  Parent
                  <select
                    className="mt-1 w-full rounded border p-2"
                    name="parent"
                    defaultValue=""
                  >
                    <option value="">No parent</option>
                    {accounts.map((account) => (
                      <option key={account.id} value={account.id}>
                        {account.code} · {account.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    name="is_postable"
                    value="true"
                    defaultChecked
                  />
                  Postable
                </label>
                <Button disabled={busy}>Create account</Button>
              </form>
            </Card>
          )}
          <Card className="overflow-x-auto">
            <h3 className="mb-3 font-semibold">Chart of Accounts</h3>
            <div className="mb-3 flex flex-wrap gap-2">
              <label className="text-sm">
                Search
                <input
                  className="ml-2 rounded border p-2"
                  value={accountSearch}
                  onChange={(event) => setAccountSearch(event.target.value)}
                />
              </label>
              <label className="text-sm">
                Type
                <select
                  className="ml-2 rounded border p-2"
                  value={accountTypeFilter}
                  onChange={(event) => setAccountTypeFilter(event.target.value)}
                >
                  <option value="">All</option>
                  {["asset", "liability", "equity", "revenue", "expense"].map(
                    (type) => (
                      <option key={type}>{type}</option>
                    ),
                  )}
                </select>
              </label>
              <label className="text-sm">
                Status
                <select
                  className="ml-2 rounded border p-2"
                  value={accountStatusFilter}
                  onChange={(event) =>
                    setAccountStatusFilter(event.target.value)
                  }
                >
                  <option value="">All</option>
                  <option value="true">Active</option>
                  <option value="false">Inactive</option>
                </select>
              </label>
            </div>
            {displayedAccounts.length ? (
              <table className="w-full min-w-[720px] text-left text-sm">
                <thead>
                  <tr>
                    {[
                      "Code",
                      "Name",
                      "Type",
                      "Parent",
                      "Postable",
                      "Status",
                      "Actions",
                    ].map((x) => (
                      <th key={x} className="p-2">
                        {x}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {displayedAccounts.map((a) => (
                    <Fragment key={a.id}>
                      <tr className="border-t">
                        <td className="p-2">{a.code}</td>
                        <td
                          className="p-2"
                          style={{
                            paddingLeft: 8 + accountDepth(a, accounts) * 16,
                          }}
                        >
                          <div>{a.name}</div>
                          {a.classification && (
                            <div className="text-xs text-muted">
                              {a.classification}
                            </div>
                          )}
                        </td>
                        <td className="p-2">{a.account_type}</td>
                        <td className="p-2">
                          {accounts.find((x) => x.id === a.parent)?.code ?? "—"}
                        </td>
                        <td className="p-2">{a.is_postable ? "Yes" : "No"}</td>
                        <td className="p-2">
                          {a.is_active ? "Active" : "Inactive"}
                        </td>
                        <td className="p-2">
                          {allowed(permissions, "account", "configure") && (
                            <div className="flex gap-1">
                              <Button
                                disabled={busy}
                                variant="secondary"
                                onClick={() =>
                                  setEditingAccountId(
                                    editingAccountId === a.id ? "" : a.id,
                                  )
                                }
                              >
                                {editingAccountId === a.id
                                  ? "Cancel edit"
                                  : "Edit details"}
                              </Button>
                              <Button
                                disabled={busy}
                                variant="secondary"
                                onClick={() =>
                                  void patchAccount(a, {
                                    is_active: !a.is_active,
                                  })
                                }
                              >
                                {a.is_active ? "Deactivate" : "Activate"}
                              </Button>
                              <Button
                                disabled={busy}
                                variant="secondary"
                                onClick={() =>
                                  void patchAccount(a, {
                                    is_postable: !a.is_postable,
                                  })
                                }
                              >
                                {a.is_postable
                                  ? "Make non-postable"
                                  : "Make postable"}
                              </Button>
                            </div>
                          )}
                        </td>
                      </tr>
                      {editingAccountId === a.id && (
                        <tr className="border-t">
                          <td colSpan={7} className="p-3">
                            <form
                              className="grid gap-2 md:grid-cols-4"
                              onSubmit={(event) => {
                                event.preventDefault();
                                const values = new FormData(
                                  event.currentTarget,
                                );
                                void patchAccount(a, {
                                  name: String(values.get("name") ?? ""),
                                  classification: String(
                                    values.get("classification") ?? "",
                                  ),
                                  description: String(
                                    values.get("description") ?? "",
                                  ),
                                  normal_balance: String(
                                    values.get("normal_balance") ?? "",
                                  ),
                                }).then(() => setEditingAccountId(""));
                              }}
                            >
                              <label className="text-sm">
                                Name
                                <input
                                  className="mt-1 w-full rounded border p-2"
                                  name="name"
                                  defaultValue={a.name}
                                  maxLength={200}
                                  required
                                />
                              </label>
                              <label className="text-sm">
                                Classification
                                <input
                                  className="mt-1 w-full rounded border p-2"
                                  name="classification"
                                  defaultValue={a.classification}
                                  maxLength={100}
                                />
                              </label>
                              <label className="text-sm">
                                Normal balance
                                <select
                                  className="mt-1 w-full rounded border p-2"
                                  name="normal_balance"
                                  defaultValue={a.normal_balance}
                                >
                                  <option value="">Use account type</option>
                                  <option value="debit">Debit</option>
                                  <option value="credit">Credit</option>
                                </select>
                              </label>
                              <label className="text-sm">
                                Description
                                <input
                                  className="mt-1 w-full rounded border p-2"
                                  name="description"
                                  defaultValue={a.description}
                                  maxLength={500}
                                />
                              </label>
                              <Button disabled={busy}>
                                Save account details
                              </Button>
                            </form>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="text-sm text-muted">
                No accounts match these filters.
              </p>
            )}
          </Card>
        </div>
      )}

      {activeSection === "Fiscal Years & Periods" && !loading && (
        <div className="space-y-4">
          {allowed(permissions, "period", "configure") && (
            <>
              <Card>
                <h3 className="mb-3 font-semibold">Create fiscal year</h3>
                <form
                  className="grid gap-3 md:grid-cols-4"
                  onSubmit={(event) =>
                    void postForm(event, "/finance/fiscal-years/")
                  }
                >
                  <label className="text-sm">
                    Name
                    <input
                      className="mt-1 w-full rounded border p-2"
                      name="name"
                      maxLength={120}
                      required
                    />
                  </label>
                  <label className="text-sm">
                    Starts on
                    <input
                      className="mt-1 w-full rounded border p-2"
                      type="date"
                      name="starts_on"
                      required
                    />
                  </label>
                  <label className="text-sm">
                    Ends on
                    <input
                      className="mt-1 w-full rounded border p-2"
                      type="date"
                      name="ends_on"
                      required
                    />
                  </label>
                  <Button disabled={busy}>Create fiscal year</Button>
                </form>
              </Card>
              <Card>
                <h3 className="mb-3 font-semibold">Create accounting period</h3>
                <form
                  className="grid gap-3 md:grid-cols-5"
                  onSubmit={(event) =>
                    void postForm(event, "/finance/periods/")
                  }
                >
                  <label className="text-sm">
                    Fiscal year
                    <select
                      className="mt-1 w-full rounded border p-2"
                      name="fiscal_year"
                      required
                    >
                      <option value="">Select</option>
                      {years
                        .filter((y) => y.status === "open")
                        .map((y) => (
                          <option key={y.id} value={y.id}>
                            {y.name}
                          </option>
                        ))}
                    </select>
                  </label>
                  <label className="text-sm">
                    Name
                    <input
                      className="mt-1 w-full rounded border p-2"
                      name="name"
                      required
                    />
                  </label>
                  <label className="text-sm">
                    Starts on
                    <input
                      className="mt-1 w-full rounded border p-2"
                      type="date"
                      name="starts_on"
                      required
                    />
                  </label>
                  <label className="text-sm">
                    Ends on
                    <input
                      className="mt-1 w-full rounded border p-2"
                      type="date"
                      name="ends_on"
                      required
                    />
                  </label>
                  <Button disabled={busy}>Create period</Button>
                </form>
              </Card>
            </>
          )}
          <Card>
            <h3 className="mb-3 font-semibold">Fiscal years</h3>
            {years.length ? (
              years.map((year) => (
                <div
                  key={year.id}
                  className="flex flex-wrap justify-between gap-2 border-t py-2"
                >
                  <span>
                    {year.name} · {year.starts_on} – {year.ends_on} ·{" "}
                    {year.status}
                  </span>
                  {year.status === "open" &&
                    allowed(permissions, "period_close", "approve") && (
                      <Button
                        disabled={busy}
                        variant="secondary"
                        onClick={() =>
                          void closePeriodOrYear(
                            "/finance/fiscal-years/",
                            year.id,
                          )
                        }
                      >
                        Close year
                      </Button>
                    )}
                </div>
              ))
            ) : (
              <p className="text-sm text-muted">No fiscal years configured.</p>
            )}
          </Card>
          <Card>
            <h3 className="mb-3 font-semibold">Accounting periods</h3>
            {periods.length ? (
              periods.map((period) => (
                <Fragment key={period.id}>
                  <div className="flex flex-wrap justify-between gap-2 border-t py-2">
                    <span>
                      {period.name} · {period.starts_on} – {period.ends_on} ·{" "}
                      {years.find((y) => y.id === period.fiscal_year)?.name ??
                        "Legacy unlinked"}{" "}
                      · {period.status}
                    </span>
                    {period.status === "open" && (
                      <div className="flex gap-2">
                        {allowed(permissions, "period", "configure") && (
                          <Button
                            disabled={busy}
                            variant="secondary"
                            onClick={() =>
                              setEditingPeriodId(
                                editingPeriodId === period.id ? "" : period.id,
                              )
                            }
                          >
                            {editingPeriodId === period.id
                              ? "Cancel edit"
                              : "Edit period"}
                          </Button>
                        )}
                        {allowed(permissions, "period_close", "approve") && (
                          <Button
                            disabled={busy}
                            variant="secondary"
                            onClick={() =>
                              void closePeriodOrYear(
                                "/finance/periods/",
                                period.id,
                              )
                            }
                          >
                            Close period
                          </Button>
                        )}
                      </div>
                    )}
                    {period.status === "closed" &&
                      allowed(permissions, "period", "configure") && (
                        <Button
                          disabled={busy}
                          variant="secondary"
                          onClick={() => void reopenPeriod(period)}
                        >
                          Request reopening
                        </Button>
                      )}
                  </div>
                  {editingPeriodId === period.id && (
                    <form
                      className="grid gap-2 border-b p-3 md:grid-cols-4"
                      onSubmit={(event) => {
                        event.preventDefault();
                        const values = new FormData(event.currentTarget);
                        void updatePeriod(period, {
                          fiscal_year: String(values.get("fiscal_year") ?? ""),
                          name: String(values.get("name") ?? ""),
                          starts_on: String(values.get("starts_on") ?? ""),
                          ends_on: String(values.get("ends_on") ?? ""),
                        });
                      }}
                    >
                      <label className="text-sm">
                        Fiscal year
                        <select
                          className="mt-1 w-full rounded border p-2"
                          name="fiscal_year"
                          defaultValue={period.fiscal_year ?? ""}
                          required
                        >
                          <option value="">Select fiscal year</option>
                          {years
                            .filter((year) => year.status === "open")
                            .map((year) => (
                              <option key={year.id} value={year.id}>
                                {year.name}
                              </option>
                            ))}
                        </select>
                      </label>
                      <label className="text-sm">
                        Name
                        <input
                          className="mt-1 w-full rounded border p-2"
                          name="name"
                          defaultValue={period.name}
                          required
                          maxLength={120}
                        />
                      </label>
                      <label className="text-sm">
                        Starts on
                        <input
                          className="mt-1 w-full rounded border p-2"
                          name="starts_on"
                          type="date"
                          defaultValue={period.starts_on}
                          required
                        />
                      </label>
                      <label className="text-sm">
                        Ends on
                        <input
                          className="mt-1 w-full rounded border p-2"
                          name="ends_on"
                          type="date"
                          defaultValue={period.ends_on}
                          required
                        />
                      </label>
                      <Button disabled={busy}>Save period</Button>
                    </form>
                  )}
                </Fragment>
              ))
            ) : (
              <p className="text-sm text-muted">
                No accounting periods configured.
              </p>
            )}
          </Card>
        </div>
      )}

      {activeSection === "Opening Balances" && !loading && (
        <FinanceOpeningBalanceWorkspace
          canCreate={allowed(permissions, "journal_entry", "create")}
        />
      )}

      {activeSection === "Journals" && !loading && (
        <div className="space-y-4">
          {allowed(permissions, "journal_entry", "create") && (
            <Card>
              <h3 className="mb-3 font-semibold">
                Create balanced journal draft
              </h3>
              {openPeriods.length && postable.length >= 2 ? (
                <form
                  className="grid gap-3 md:grid-cols-3"
                  onSubmit={(event) => void createJournal(event)}
                >
                  <label className="text-sm">
                    Open period
                    <select
                      className="mt-1 w-full rounded border p-2"
                      name="period_id"
                      required
                    >
                      {openPeriods.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} · {p.starts_on}–{p.ends_on}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="text-sm">
                    Entry date
                    <input
                      className="mt-1 w-full rounded border p-2"
                      type="date"
                      name="entry_date"
                      required
                    />
                  </label>
                  <label className="text-sm">
                    Purpose
                    <input
                      className="mt-1 w-full rounded border p-2"
                      name="description"
                      maxLength={500}
                      required
                    />
                  </label>
                  <label className="text-sm">
                    Debit account
                    <select
                      className="mt-1 w-full rounded border p-2"
                      name="debit_account"
                    >
                      {postable.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.code} · {a.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="text-sm">
                    Credit account
                    <select
                      className="mt-1 w-full rounded border p-2"
                      name="credit_account"
                    >
                      {postable.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.code} · {a.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="text-sm">
                    Amount (INR)
                    <input
                      className="mt-1 w-full rounded border p-2"
                      name="amount"
                      inputMode="decimal"
                      required
                    />
                  </label>
                  {allowed(permissions, "cost_centre", "view") && ["Debit", "Credit"].map(side =>
                    <label key={side} className="text-sm">{side} cost centre
                      <select className="mt-1 w-full rounded border p-2" name={side.toLowerCase()+"_centre"}>
                        <option value="">Unassigned</option>
                        {costCentres.filter(c=>c.is_active).map(c=>
                          <option key={c.id} value={c.id}>{c.code} · {c.name}</option>)}
                      </select>
                    </label>)}
                  <Button disabled={busy}>Save draft</Button>
                </form>
              ) : (
                <p className="text-sm text-muted">
                  An open period and two active postable accounts are required.
                </p>
              )}
            </Card>
          )}
          <Card>
            <h3 className="mb-3 font-semibold">Filter journals</h3>
            <form
              className="grid gap-2 md:grid-cols-5"
              onSubmit={(event) => {
                event.preventDefault();
                const values = new FormData(event.currentTarget);
                setJournalFilter({
                  search: String(values.get("search") ?? ""),
                  status: String(values.get("status") ?? ""),
                  period_id: String(values.get("period_id") ?? ""),
                  from: String(values.get("from") ?? ""),
                  to: String(values.get("to") ?? ""),
                });
              }}
            >
              <label className="text-sm">
                Search
                <input
                  name="search"
                  className="mt-1 w-full rounded border p-2"
                  defaultValue={journalFilter.search}
                />
              </label>
              <label className="text-sm">
                Status
                <select
                  name="status"
                  className="mt-1 w-full rounded border p-2"
                  defaultValue={journalFilter.status}
                >
                  <option value="">All</option>
                  {["draft", "submitted", "approved", "rejected", "posted"].map(
                    (s) => (
                      <option key={s}>{s}</option>
                    ),
                  )}
                </select>
              </label>
              <label className="text-sm">
                Period
                <select
                  name="period_id"
                  className="mt-1 w-full rounded border p-2"
                  defaultValue={journalFilter.period_id}
                >
                  <option value="">All periods</option>
                  {periods.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-sm">
                From
                <input
                  name="from"
                  type="date"
                  className="mt-1 w-full rounded border p-2"
                  defaultValue={journalFilter.from}
                />
              </label>
              <label className="text-sm">
                To
                <input
                  name="to"
                  type="date"
                  className="mt-1 w-full rounded border p-2"
                  defaultValue={journalFilter.to}
                />
              </label>
              <Button>Apply filters</Button>
            </form>
          </Card>
          <Card className="overflow-x-auto">
            <h3 className="mb-3 font-semibold">Journal entries</h3>
            {journals.length ? (
              <table className="w-full min-w-[900px] text-left text-sm">
                <thead>
                  <tr>
                    {[
                      "Entry",
                      "Date",
                      "Description",
                      "Debit",
                      "Credit",
                      "Status",
                      "Actions",
                    ].map((x) => (
                      <th key={x} className="p-2">
                        {x}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {journals.map((entry) => {
                    const maker =
                      userId !== null &&
                      (entry.created_by_id === userId ||
                        entry.submitted_by_id === userId);
                    return (
                      <tr key={entry.id} className="border-t">
                        <td className="p-2">{entry.entry_number}</td>
                        <td className="p-2">{entry.entry_date}</td>
                        <td className="p-2">{entry.description}</td>
                        <td className="p-2">₹{entry.total_debit}</td>
                        <td className="p-2">₹{entry.total_credit}</td>
                        <td className="p-2">{entry.status}</td>
                        <td className="p-2">
                          <div className="flex flex-wrap gap-1">
                            {entry.status === "draft" &&
                              allowed(
                                permissions,
                                "journal_entry",
                                "submit",
                              ) && (
                                <Button
                                  disabled={busy}
                                  variant="secondary"
                                  onClick={() =>
                                    void action(entry.id, "submit")
                                  }
                                >
                                  Submit
                                </Button>
                              )}
                            {entry.status === "submitted" &&
                              !maker &&
                              allowed(
                                permissions,
                                "journal_entry",
                                "approve",
                              ) && (
                                <Button
                                  disabled={busy}
                                  variant="secondary"
                                  onClick={() =>
                                    void action(entry.id, "approve")
                                  }
                                >
                                  Approve
                                </Button>
                              )}
                            {entry.status === "submitted" &&
                              !maker &&
                              allowed(
                                permissions,
                                "journal_entry",
                                "reject",
                              ) && (
                                <Button
                                  disabled={busy}
                                  variant="secondary"
                                  onClick={() => {
                                    setRejectId(entry.id);
                                    setRejectReason("");
                                  }}
                                >
                                  Reject
                                </Button>
                              )}
                            {entry.status === "approved" &&
                              allowed(
                                permissions,
                                "journal_entry",
                                "release",
                              ) && (
                                <Button
                                  disabled={busy}
                                  onClick={() => void action(entry.id, "post")}
                                >
                                  Post
                                </Button>
                              )}
                            {entry.status === "posted" &&
                              !entry.reversal_of &&
                              allowed(
                                permissions,
                                "journal_entry",
                                "reverse",
                              ) && (
                                <Button
                                  disabled={busy}
                                  variant="secondary"
                                  onClick={() => setReversalId(entry.id)}
                                >
                                  Reverse
                                </Button>
                              )}
                            {entry.reversal_of && <span>Reversal draft</span>}
                            {allowed(
                              permissions,
                              "journal_attachment",
                              "view",
                            ) && (
                              <Button
                                disabled={busy}
                                variant="secondary"
                                onClick={() => {
                                  const nextId =
                                    attachmentEntryId === entry.id
                                      ? ""
                                      : entry.id;
                                  setAttachmentEntryId(nextId);
                                  setJournalAttachments([]);
                                  if (nextId)
                                    void loadJournalAttachments(nextId);
                                }}
                              >
                                {attachmentEntryId === entry.id
                                  ? "Close attachments"
                                  : "Attachments"}
                              </Button>
                            )}
                          </div>
                          {rejectId === entry.id && (
                            <form
                              className="mt-2 flex gap-2"
                              onSubmit={(event) => {
                                event.preventDefault();
                                void action(entry.id, "reject", {
                                  reason: rejectReason,
                                });
                              }}
                            >
                              <input
                                aria-label="Rejection reason"
                                className="rounded border p-1"
                                value={rejectReason}
                                onChange={(event) =>
                                  setRejectReason(event.target.value)
                                }
                                required
                              />
                              <Button disabled={busy}>Confirm rejection</Button>
                            </form>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            ) : (
              <p className="text-sm text-muted">No journal entries returned.</p>
            )}
          </Card>
          {attachmentEntryId &&
            allowed(permissions, "journal_attachment", "view") && (
              <Card className="space-y-3">
                <h3 className="font-semibold">Journal attachments</h3>
                {allowed(permissions, "journal_attachment", "create") && (
                  <form
                    className="flex flex-wrap items-end gap-2"
                    onSubmit={(event) => void uploadJournalAttachment(event)}
                  >
                    <label className="text-sm">
                      Add private evidence (PDF, PNG, JPEG or DOCX, up to 10 MB)
                      <input
                        className="mt-1 block w-full rounded border p-2"
                        type="file"
                        name="file"
                        accept=".pdf,.png,.jpg,.jpeg,.docx"
                        required
                      />
                    </label>
                    <Button disabled={busy}>Upload to quarantine</Button>
                  </form>
                )}
                {journalAttachments.length ? (
                  <ul className="space-y-2">
                    {journalAttachments.map((attachment) => (
                      <li
                        key={attachment.id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded border p-2 text-sm"
                      >
                        <span>
                          {attachment.original_filename} · {attachment.status}
                        </span>
                        {attachment.status === "safe" && (
                          <a
                            className="underline"
                            href={apiUrl(
                              `/finance/journal-attachments/${attachment.id}/download/`,
                            )}
                            download
                          >
                            Download
                          </a>
                        )}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-muted">
                    No attachments, or files are waiting for the configured
                    scanner.
                  </p>
                )}
              </Card>
            )}
          {reversalId && (
            <Card>
              <h3 className="mb-3 font-semibold">Create reversal draft</h3>
              <form
                className="grid gap-3 md:grid-cols-4"
                onSubmit={(event) => {
                  event.preventDefault();
                  const d = new FormData(event.currentTarget);
                  void action(reversalId, "reverse", {
                    period_id: String(d.get("period_id")),
                    reversal_date: String(d.get("reversal_date")),
                    reason: String(d.get("reason")),
                  });
                }}
              >
                <label className="text-sm">
                  Open period
                  <select
                    className="mt-1 w-full rounded border p-2"
                    name="period_id"
                    required
                  >
                    {openPeriods.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="text-sm">
                  Reversal date
                  <input
                    className="mt-1 w-full rounded border p-2"
                    type="date"
                    name="reversal_date"
                    required
                  />
                </label>
                <label className="text-sm">
                  Reason
                  <input
                    className="mt-1 w-full rounded border p-2"
                    name="reason"
                    maxLength={500}
                    required
                  />
                </label>
                <Button disabled={busy}>Create reversal</Button>
              </form>
            </Card>
          )}
        </div>
      )}

      {activeSection === "General Ledger" && !loading && (
        <div className="space-y-4">
          <Card>
            <form
              className="grid gap-3 md:grid-cols-5"
              onSubmit={(event) => void loadLedger(event)}
            >
              <label className="text-sm">
                Account
                <select
                  className="mt-1 w-full rounded border p-2"
                  value={ledgerAccount}
                  onChange={(event) => setLedgerAccount(event.target.value)}
                  required
                >
                  {accounts.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.code} · {a.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-sm">
                From
                <input
                  className="mt-1 w-full rounded border p-2"
                  type="date"
                  value={ledgerFrom}
                  onChange={(event) => setLedgerFrom(event.target.value)}
                />
              </label>
              <label className="text-sm">
                To
                <input
                  className="mt-1 w-full rounded border p-2"
                  type="date"
                  value={ledgerTo}
                  onChange={(event) => setLedgerTo(event.target.value)}
                />
              </label>
              <label className="text-sm">
                Journal reference
                <input
                  className="mt-1 w-full rounded border p-2"
                  value={ledgerRef}
                  onChange={(event) => setLedgerRef(event.target.value)}
                />
              </label>
              <Button disabled={busy}>Load ledger</Button>
            </form>
          </Card>
          {ledger && (
            <Card className="overflow-x-auto">
              <p className="mb-3 text-sm">
                Opening balance: ₹{ledger.opening_balance} · Closing balance: ₹
                {ledger.closing_balance}
                {" · "}Debit ₹{ledger.total_debit} · Credit ₹{ledger.total_credit}
              </p>
              {canExport && ledgerExport && ledger.entries.length > 0 &&
                <a className="mr-3 underline" href={apiUrl(ledgerExport)} download>Export all matching entries</a>}
              {canExport && ledger.entries.length > 0 && <Button onClick={() =>
                downloadRows("ledger-page-"+ledgerPage, ledger.entries)}>Export displayed entries</Button>}
              {ledgerPages > 1 && <div>
                <Button disabled={busy || ledgerPage <= 1} onClick={()=>void loadLedger(undefined,ledgerPage-1)}>Previous</Button>
                {ledgerPage} / {ledgerPages}
                <Button disabled={busy || ledgerPage >= ledgerPages} onClick={()=>void loadLedger(undefined,ledgerPage+1)}>Next</Button>
              </div>}
              {ledger.entries.length ? (
                <table className="w-full min-w-[760px] text-left text-sm">
                  <thead>
                    <tr>
                      {[
                        "Date",
                        "Journal",
                        "Description",
                        "Debit",
                        "Credit",
                        "Running balance",
                      ].map((x) => (
                        <th key={x} className="p-2">
                          {x}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {ledger.entries.map((line) => (
                      <tr key={line.line_id} className="border-t">
                        <td className="p-2">{line.entry_date}</td>
                        <td className="p-2"><LedgerSource line={line}
                          journalAccess={allowed(permissions, "journal_entry", "view")}
                          voucherAccess={allowed(permissions, "voucher", "view")} /></td>
                        <td className="p-2">{line.description}
                          <small className="block">{line.source_system} {line.source_reference}
                            {line.reversal_of && " · Reversal of " + line.reversal_of}</small>
                        </td>
                        <td className="p-2">₹{line.debit}</td>
                        <td className="p-2">₹{line.credit}</td>
                        <td className="p-2">₹{line.running_balance}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p className="text-sm text-muted">
                  No posted lines match these filters.
                </p>
              )}
            </Card>
          )}
        </div>
      )}

      {activeSection === "Trial Balance" && !loading && (
        <div className="space-y-4">
          <Card>
            <form
              className="grid gap-3 md:grid-cols-4"
              onSubmit={(event) => void loadTrial(event)}
            >
              <label className="text-sm">
                Period
                <select
                  className="mt-1 w-full rounded border p-2"
                  value={trialPeriod}
                  onChange={(event) => setTrialPeriod(event.target.value)}
                >
                  <option value="">All periods</option>
                  {periods.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-sm">
                From
                <input
                  className="mt-1 w-full rounded border p-2"
                  type="date"
                  value={trialFrom}
                  onChange={(event) => setTrialFrom(event.target.value)}
                />
              </label>
              <label className="text-sm">
                To
                <input
                  className="mt-1 w-full rounded border p-2"
                  type="date"
                  value={trialTo}
                  onChange={(event) => setTrialTo(event.target.value)}
                />
              </label>
              <Button disabled={busy}>Load trial balance</Button>
            </form>
          </Card>
          {trial && (
            <Card className="overflow-x-auto">
              <p
                role="status"
                className={
                  trial.is_balanced
                    ? "mb-3 text-sm text-emerald-700"
                    : "mb-3 text-sm text-amber-800"
                }
              >
                Debit ₹{trial.total_debit} · Credit ₹{trial.total_credit} ·
                Difference ₹{trial.difference}
                {trial.is_balanced ? " · Balanced" : " · Out of balance"}
              </p>
              {canExport && trial.accounts.length > 0 && <Button onClick={() =>
                downloadRows("trial-balance", trial.accounts)}>Export trial balance</Button>}
              {trial.accounts.length ? (
                <table className="w-full min-w-[620px] text-left text-sm">
                  <thead>
                    <tr>
                      {[
                        "Code",
                        "Account",
                        "Opening debit", "Opening credit", "Period debit", "Period credit",
                        "Closing debit", "Closing credit",
                      ].map((x) => (
                        <th key={x} className="p-2">
                          {x}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {trial.accounts.map((row) => (
                      <tr key={row.account_id} className="border-t">
                        <td className="p-2">{drill(row.account_code,
                          trialFrom || periods.find(p=>p.id===trialPeriod)?.starts_on || "",
                          trialTo || periods.find(p=>p.id===trialPeriod)?.ends_on || "")}</td>
                        <td className="p-2">{row.account_name}</td>
                        <td className="p-2">₹{row.opening_debit}</td>
                        <td className="p-2">₹{row.opening_credit}</td>
                        <td className="p-2">₹{row.debit}</td>
                        <td className="p-2">₹{row.credit}</td>
                        <td className="p-2">₹{row.debit_balance}</td>
                        <td className="p-2">₹{row.credit_balance}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p className="text-sm text-muted">
                  No posted entries match this selection.
                </p>
              )}
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
