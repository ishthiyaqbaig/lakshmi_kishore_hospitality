import {
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
} from "react";

import { DataTable } from "@/components/shared/DataTable";
import {
  CurrencyDisplay,
  FormField,
  SearchInput,
} from "@/components/shared/FormControls";
import {
  ConfirmDialog,
  ErrorState,
  LoadingState,
} from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { extractApiErrorMessage } from "@/features/administration/api";
import { generateIdempotencyKey } from "@/features/billing/api";
import { AuthContext } from "@/features/iam/authContextHelpers";
import { PortalArt } from "@/features/iam/PortalArt";
import type { V4PortalMeta } from "@/features/iam/portals";
import { FinanceJournalPanel } from "./FinanceJournalPanel";
import {
  getPortalDisplayName,
  useI18n,
  type UiLanguage,
} from "@/lib/i18n/translations";

import {
  approveRefund,
  downloadPaymentReceiptPdf,
  downloadRefundAcknowledgementPdf,
  getCollectionsSummary,
  listPaymentsPage,
  listRefundsPage,
  PAYMENT_METHODS,
  rejectRefund,
  type CollectionsSummary,
  type PaymentRecord,
  type RefundRecord,
} from "./api";
import {
  PaymentCollectionsSummaryGrid,
  PaymentHistoryTable,
  RefundHistoryTable,
} from "./PaymentShared";
import { FinanceExpenseDraftWorkspace } from "./FinanceExpenseDraftWorkspace";
import {
  PAYMENT_INPUT_CLASS,
  PAYMENT_SELECT_CLASS,
  paymentMethodLabel,
  triggerBlobDownload,
} from "./paymentUtils";

interface FinanceWorkspaceProps {
  portal: V4PortalMeta;
  activeTab: string;
  language?: UiLanguage;
  onNavigateTab?: (tab: string) => void;
}

const FINANCE_TEXT = {
  en: {
    eyebrow: "FINANCE • COLLECTIONS & REFUNDS",
    badge: "Today's totals",
    subtitle:
      "Review payments received, refunds, and today's total collection.",
    refresh: "Refresh",
    refreshing: "Refreshing...",
    openLedger: "Open Ledger",
    openReports: "Open Reports",
    todayTitle: "Today's Collections (IST)",
    pendingRefundTitle: "Pending Refund Approval Queue",
    pendingRefundDesc:
      "Refunds requested by Billing are reviewed here before they are processed.",
    recentReceiptsTitle: "Recent Posted Receipts",
  },
  te: {
    eyebrow: "ఫైనాన్స్ • వసూళ్లు & రీఫండ్లు",
    badge: "IST నికర వసూళ్లు",
    subtitle: "చెల్లింపులు, రీఫండ్లు మరియు నేటి మొత్తం వసూళ్లను సమీక్షించండి.",
    refresh: "రిఫ్రెష్",
    refreshing: "రిఫ్రెష్ అవుతోంది...",
    openLedger: "లెడ్జర్ చూడండి",
    openReports: "నివేదికలు చూడండి",
    todayTitle: "నేటి వసూళ్లు (IST)",
    pendingRefundTitle: "ఆమోదం కోసం వేచి ఉన్న రీఫండ్లు",
    pendingRefundDesc: "బిల్లింగ్ అభ్యర్థించిన రీఫండ్లు ప్రాసెస్ చేసే ముందు ఇక్కడ సమీక్షించబడతాయి.",
    recentReceiptsTitle: "ఇటీవలి రసీదులు",
  },
};

function getTodayIstDateString(): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

export function FinanceWorkspace({
  portal,
  activeTab,
  language,
  onNavigateTab,
}: FinanceWorkspaceProps) {
  const { language: ctxLang } = useI18n();
  const lang = language ?? ctxLang;
  const ft = FINANCE_TEXT[lang];
  const authCtx = useContext(AuthContext);
  const currentUserId = authCtx?.user?.id ?? null;
  const hasFinancePermission = (resource: string, action: string) =>
    authCtx?.user?.effective_permissions?.some(
      (permission) =>
        permission.module_code === "FR-FIN" &&
        permission.resource_code === resource &&
        permission.action === action,
    ) ?? false;

  const [initialLoading, setInitialLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const [todaySummary, setTodaySummary] = useState<CollectionsSummary | null>(
    null,
  );
  const [recentPayments, setRecentPayments] = useState<PaymentRecord[]>([]);
  const [pendingRefunds, setPendingRefunds] = useState<RefundRecord[]>([]);

  // Ledger tab filters (Payments + Refunds)
  const [ledgerPayments, setLedgerPayments] = useState<PaymentRecord[]>([]);
  const [ledgerCount, setLedgerCount] = useState(0);
  const [ledgerPage, setLedgerPage] = useState(1);
  const [ledgerHasNext, setLedgerHasNext] = useState<boolean | null>(null);
  const [ledgerHasPrevious, setLedgerHasPrevious] = useState<boolean | null>(
    null,
  );
  const [ledgerRequestFailed, setLedgerRequestFailed] = useState(false);
  const [ledgerSearch, setLedgerSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [methodFilter, setMethodFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");

  const [ledgerRefunds, setLedgerRefunds] = useState<RefundRecord[]>([]);
  const [refundPage, setRefundPage] = useState(1);
  const [refundHasNext, setRefundHasNext] = useState<boolean | null>(null);
  const [refundHasPrevious, setRefundHasPrevious] = useState<boolean | null>(
    null,
  );
  const [refreshingRefunds, setRefreshingRefunds] = useState(false);
  const [refundRequestFailed, setRefundRequestFailed] = useState(false);
  const [refundStatusFilter, setRefundStatusFilter] = useState("");
  const [refundSearch, setRefundSearch] = useState("");
  const [debouncedRefundSearch, setDebouncedRefundSearch] = useState("");

  // Independent Approve / Reject modals
  const [pendingApproveRefund, setPendingApproveRefund] =
    useState<RefundRecord | null>(null);
  const [approvingId, setApprovingId] = useState<string | null>(null);
  const [approveAttemptMap, setApproveAttemptMap] = useState<
    Record<string, string>
  >({});

  const [pendingRejectRefund, setPendingRejectRefund] =
    useState<RefundRecord | null>(null);
  const [rejectionReason, setRejectionReason] = useState("");
  const [rejectError, setRejectError] = useState<string | null>(null);
  const [rejectingId, setRejectingId] = useState<string | null>(null);
  const [rejectAttemptMap, setRejectAttemptMap] = useState<
    Record<string, { key: string; reason: string }>
  >({});

  // Reports tab state
  const [reportFrom, setReportFrom] = useState(() => getTodayIstDateString());
  const [reportTo, setReportTo] = useState(() => getTodayIstDateString());
  const [reportSummary, setReportSummary] = useState<CollectionsSummary | null>(
    null,
  );
  const [reportLoading, setReportLoading] = useState(false);

  const [downloadingReceiptId, setDownloadingReceiptId] = useState<
    string | null
  >(null);
  const [downloadingRefundId, setDownloadingRefundId] = useState<string | null>(
    null,
  );
  const ledgerReqSeqRef = useRef(0);
  const refundsReqSeqRef = useRef(0);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(ledgerSearch.trim());
    }, 250);
    return () => window.clearTimeout(timer);
  }, [ledgerSearch]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedRefundSearch(refundSearch.trim());
    }, 250);
    return () => window.clearTimeout(timer);
  }, [refundSearch]);

  const fetchOverviewData = useCallback(async () => {
    setError(null);
    const [summaryRes, recentRes, pendingRefRes] = await Promise.all([
      getCollectionsSummary(),
      listPaymentsPage({ page_size: "10" }),
      listRefundsPage({ status: "requested", page_size: "50" }),
    ]);
    setTodaySummary(summaryRes);
    setRecentPayments(recentRes.items);
    setPendingRefunds(pendingRefRes.items);
  }, []);

  const fetchLedgerData = useCallback(async () => {
    const seq = ++ledgerReqSeqRef.current;
    setRefreshing(true);
    setLedgerRequestFailed(false);
    setError(null);
    try {
      const page = await listPaymentsPage({
        search: debouncedSearch || undefined,
        payment_method: methodFilter || undefined,
        status: statusFilter || undefined,
        from: fromDate || undefined,
        to: toDate || undefined,
        page: String(ledgerPage),
        page_size: "50",
      });
      if (seq !== ledgerReqSeqRef.current) return;
      setLedgerPayments(page.items);
      setLedgerCount(page.totalCount);
      setLedgerHasNext(page.hasNext);
      setLedgerHasPrevious(page.hasPrevious);
    } catch (err) {
      if (seq !== ledgerReqSeqRef.current) return;
      setLedgerRequestFailed(true);
      setError(extractApiErrorMessage(err));
    } finally {
      if (seq === ledgerReqSeqRef.current) {
        setRefreshing(false);
      }
    }
  }, [
    debouncedSearch,
    fromDate,
    ledgerPage,
    methodFilter,
    statusFilter,
    toDate,
  ]);

  const fetchLedgerRefunds = useCallback(async () => {
    const seq = ++refundsReqSeqRef.current;
    setRefreshingRefunds(true);
    setRefundRequestFailed(false);
    try {
      const page = await listRefundsPage({
        status: refundStatusFilter || undefined,
        search: debouncedRefundSearch || undefined,
        page: String(refundPage),
        page_size: "50",
      });
      if (seq !== refundsReqSeqRef.current) return;
      setLedgerRefunds(page.items);
      setRefundHasNext(page.hasNext);
      setRefundHasPrevious(page.hasPrevious);
    } catch (err) {
      if (seq !== refundsReqSeqRef.current) return;
      setRefundRequestFailed(true);
      setError(extractApiErrorMessage(err));
    } finally {
      if (seq === refundsReqSeqRef.current) setRefreshingRefunds(false);
    }
  }, [debouncedRefundSearch, refundPage, refundStatusFilter]);

  const fetchReportRange = useCallback(
    async (fromVal: string, toVal: string) => {
      setReportLoading(true);
      setError(null);
      try {
        const summary = await getCollectionsSummary({
          from: fromVal || undefined,
          to: toVal || undefined,
        });
        setReportSummary(summary);
      } catch (err) {
        setError(extractApiErrorMessage(err));
      } finally {
        setReportLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    let active = true;
    void fetchOverviewData()
      .catch((err) => {
        if (active) setError(extractApiErrorMessage(err));
      })
      .finally(() => {
        if (active) setInitialLoading(false);
      });
    return () => {
      active = false;
    };
  }, [fetchOverviewData]);

  useEffect(() => {
    void fetchLedgerData();
  }, [fetchLedgerData]);

  useEffect(() => {
    void fetchLedgerRefunds();
  }, [fetchLedgerRefunds]);

  useEffect(() => {
    if (activeTab === "Reports" && !reportSummary && !reportLoading) {
      void fetchReportRange(reportFrom, reportTo);
    }
  }, [
    activeTab,
    fetchReportRange,
    reportFrom,
    reportLoading,
    reportSummary,
    reportTo,
  ]);

  useEffect(() => {
    if (!pendingRejectRefund) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !rejectingId) {
        setPendingRejectRefund(null);
        setRejectError(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [pendingRejectRefund, rejectingId]);

  const handleDownloadReceipt = useCallback(async (payment: PaymentRecord) => {
    setDownloadingReceiptId(payment.id);
    setError(null);
    try {
      const blob = await downloadPaymentReceiptPdf(payment.id, true);
      triggerBlobDownload(blob, `${payment.receipt_number}.pdf`);
      setSuccessMsg(`Downloaded receipt ${payment.receipt_number}.`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setDownloadingReceiptId(null);
    }
  }, []);

  const handleDownloadRefundPdf = useCallback(async (refund: RefundRecord) => {
    setDownloadingRefundId(refund.id);
    setError(null);
    try {
      const blob = await downloadRefundAcknowledgementPdf(refund.id, true);
      triggerBlobDownload(blob, `${refund.refund_number}.pdf`);
      setSuccessMsg(
        `Downloaded refund acknowledgement ${refund.refund_number}.`,
      );
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setDownloadingRefundId(null);
    }
  }, []);

  const handleRefreshAll = useCallback(async () => {
    setRefreshing(true);
    setError(null);
    try {
      await Promise.all([
        fetchOverviewData(),
        fetchLedgerData(),
        fetchLedgerRefunds(),
        activeTab === "Reports"
          ? fetchReportRange(reportFrom, reportTo)
          : Promise.resolve(),
      ]);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setRefreshing(false);
    }
  }, [
    activeTab,
    fetchLedgerData,
    fetchLedgerRefunds,
    fetchOverviewData,
    fetchReportRange,
    reportFrom,
    reportTo,
  ]);

  async function handleConfirmApprove() {
    if (!pendingApproveRefund || approvingId) return;
    const target = pendingApproveRefund;
    setApprovingId(target.id);
    setError(null);
    setSuccessMsg(null);
    const idemKey =
      approveAttemptMap[target.id] ?? generateIdempotencyKey("ui-ref-app");
    setApproveAttemptMap((prev) => ({ ...prev, [target.id]: idemKey }));

    try {
      const updated = await approveRefund(target.id, {}, idemKey);
      setPendingApproveRefund(null);
      setApproveAttemptMap((prev) => {
        const next = { ...prev };
        delete next[target.id];
        return next;
      });
      setSuccessMsg(
        `Approved refund ${updated.refund_number} (INR ${updated.amount}) for Billing manual completion.`,
      );
      await handleRefreshAll();
    } catch (err) {
      setError(extractApiErrorMessage(err));
      setPendingApproveRefund(null);
    } finally {
      setApprovingId(null);
    }
  }

  async function handleConfirmReject(event: FormEvent) {
    event.preventDefault();
    if (!pendingRejectRefund || rejectingId) return;
    const cleaned = rejectionReason.trim();
    if (!cleaned) {
      setRejectError("Rejection reason is required.");
      return;
    }
    const target = pendingRejectRefund;
    setRejectingId(target.id);
    setRejectError(null);
    setError(null);
    setSuccessMsg(null);

    const prevAttempt = rejectAttemptMap[target.id];
    const idemKey =
      prevAttempt && prevAttempt.reason === cleaned
        ? prevAttempt.key
        : generateIdempotencyKey("ui-ref-rej");
    setRejectAttemptMap((prev) => ({
      ...prev,
      [target.id]: { key: idemKey, reason: cleaned },
    }));

    try {
      const updated = await rejectRefund(
        target.id,
        { rejection_reason: cleaned },
        idemKey,
      );
      setPendingRejectRefund(null);
      setRejectionReason("");
      setRejectAttemptMap((prev) => {
        const next = { ...prev };
        delete next[target.id];
        return next;
      });
      setSuccessMsg(
        `Rejected refund ${updated.refund_number}; reserved payment balance released.`,
      );
      await handleRefreshAll();
    } catch (err) {
      setRejectError(extractApiErrorMessage(err));
    } finally {
      setRejectingId(null);
    }
  }

  function renderRefundDecisionActions(refund: RefundRecord) {
    if (refund.status !== "requested") return null;
    const isSelfRequester =
      currentUserId !== null && refund.requested_by_id === currentUserId;
    if (isSelfRequester) {
      return (
        <span className="text-xs font-medium text-amber-700 dark:text-amber-300">
          Self-approval blocked
        </span>
      );
    }
    return (
      <select
        aria-label={`Refund actions for ${refund.refund_number}`}
        className={PAYMENT_SELECT_CLASS}
        defaultValue=""
        onChange={(event) => {
          if (event.target.value === "approve") setPendingApproveRefund(refund);
          if (event.target.value === "reject") {
            setPendingRejectRefund(refund);
            setRejectionReason("");
            setRejectError(null);
          }
          event.currentTarget.value = "";
        }}
      >
        <option value="">More actions</option>
        <option value="approve">Approve refund</option>
        <option value="reject">Reject refund</option>
      </select>
    );
  }

  if (initialLoading) {
    return (
      <LoadingState message="Loading finance collections and refund queue..." />
    );
  }

  const effectiveSummary = reportSummary ?? todaySummary;
  const methodRows = PAYMENT_METHODS.map(({ value: method }) => ({
    method,
    gross: effectiveSummary?.methods?.[method]?.amount ?? "0.00",
    refunded: effectiveSummary?.refund_methods?.[method]?.amount ?? "0.00",
    net:
      effectiveSummary?.net_methods?.[method]?.amount ??
      effectiveSummary?.methods?.[method]?.amount ??
      "0.00",
    count:
      effectiveSummary?.net_methods?.[method]?.count ??
      effectiveSummary?.methods?.[method]?.count ??
      0,
  }));

  return (
    <div className="space-y-5">
      {error && <ErrorState message={error} />}

      {successMsg && (
        <div
          role="status"
          className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-200"
        >
          {successMsg}
        </div>
      )}

      {activeTab === "Overview" && (
        <div className="space-y-4">
          <section
            className="v4-hero flex flex-wrap items-center justify-between gap-6 overflow-hidden rounded-3xl p-6 md:p-7 text-white"
            style={{ "--nc-accent": portal.accent } as CSSProperties}
          >
            <div>
              <small className="text-xs font-semibold uppercase tracking-wider text-indigo-100">
                {ft.eyebrow}
              </small>
              <div className="mt-2 flex flex-wrap items-center gap-3">
                <h2 className="text-2xl md:text-3xl font-bold">
                  {getPortalDisplayName(portal.slug, portal.name, lang)}
                </h2>
                <StatusBadge label={ft.badge} tone="ok" />
              </div>
              <p className="mt-2 text-sm text-indigo-50">{ft.subtitle}</p>
              <div className="mt-4 flex flex-wrap gap-2">
                <Button
                  type="button"
                  variant="secondary"
                  disabled={refreshing}
                  onClick={() => void handleRefreshAll()}
                >
                  {refreshing ? ft.refreshing : ft.refresh}
                </Button>
                {onNavigateTab && (
                  <>
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => onNavigateTab("Ledger")}
                    >
                      {ft.openLedger}
                    </Button>
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => onNavigateTab("Reports")}
                    >
                      {ft.openReports}
                    </Button>
                  </>
                )}
              </div>
            </div>
            <PortalArt portal={portal} />
          </section>

          <Card className="space-y-3">
            <h3 className="text-base font-semibold text-ink">
              {ft.todayTitle}
            </h3>
            <PaymentCollectionsSummaryGrid
              summary={todaySummary}
              language={lang}
            />
          </Card>

          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-base font-semibold text-ink">
                  {ft.pendingRefundTitle}
                </h3>
                <p className="text-xs text-muted">{ft.pendingRefundDesc}</p>
              </div>
              <StatusBadge
                label={`${pendingRefunds.length} pending`}
                tone={pendingRefunds.length > 0 ? "warn" : "ok"}
              />
            </div>
            <RefundHistoryTable
              refunds={pendingRefunds}
              downloadingRefundId={downloadingRefundId}
              onDownloadAcknowledgement={(r) => void handleDownloadRefundPdf(r)}
              renderActions={renderRefundDecisionActions}
              emptyTitle="No pending refund approvals"
              emptyDescription="Requested refunds from Billing awaiting independent Finance review appear here."
            />
          </Card>

          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold text-ink">
                {ft.recentReceiptsTitle}
              </h3>
              <span className="text-xs text-muted">
                Showing latest {recentPayments.length} receipts
              </span>
            </div>
            <PaymentHistoryTable
              payments={recentPayments}
              downloadingReceiptId={downloadingReceiptId}
              onDownloadReceipt={(p) => void handleDownloadReceipt(p)}
              emptyTitle="No collections posted yet"
              emptyDescription="Recorded payments from Billing appear immediately in Finance collections."
            />
          </Card>
        </div>
      )}

      {activeTab === "Ledger" && (
        <div className="space-y-4">
          <Card className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold text-ink">
                Payments &amp; Receipts Ledger
              </h3>
              <span className="text-xs text-muted">
                {ledgerCount} matching record{ledgerCount === 1 ? "" : "s"}
              </span>
            </div>

            <div className="grid grid-cols-1 gap-3 md:grid-cols-6">
              <div className="md:col-span-2">
                <FormField label="Search ledger" id="finance-ledger-search">
                  <SearchInput
                    id="finance-ledger-search"
                    value={ledgerSearch}
                    onChange={(value) => {
                      setLedgerPage(1);
                      setLedgerSearch(value);
                    }}
                    placeholder="Search receipt #, payment #, invoice #, reference..."
                    ariaLabel="Search ledger"
                  />
                </FormField>
              </div>
              <FormField label="Method" id="finance-method-filter">
                <select
                  id="finance-method-filter"
                  value={methodFilter}
                  onChange={(e) => {
                    setLedgerPage(1);
                    setMethodFilter(e.target.value);
                  }}
                  className={PAYMENT_SELECT_CLASS}
                >
                  <option value="">All methods</option>
                  {PAYMENT_METHODS.map(({ value, label }) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </FormField>
              <FormField label="Status" id="finance-status-filter">
                <select
                  id="finance-status-filter"
                  value={statusFilter}
                  onChange={(e) => {
                    setLedgerPage(1);
                    setStatusFilter(e.target.value);
                  }}
                  className={PAYMENT_SELECT_CLASS}
                >
                  <option value="">All statuses</option>
                  <option value="completed">Completed</option>
                  <option value="refunded">Refunded</option>
                  <option value="reversed">Reversed</option>
                </select>
              </FormField>
              <FormField label="From Date (IST)" id="finance-from-date">
                <input
                  id="finance-from-date"
                  type="date"
                  value={fromDate}
                  onChange={(e) => {
                    setLedgerPage(1);
                    setFromDate(e.target.value);
                  }}
                  className={PAYMENT_INPUT_CLASS}
                />
              </FormField>
              <FormField label="To Date (IST)" id="finance-to-date">
                <input
                  id="finance-to-date"
                  type="date"
                  value={toDate}
                  onChange={(e) => {
                    setLedgerPage(1);
                    setToDate(e.target.value);
                  }}
                  className={PAYMENT_INPUT_CLASS}
                />
              </FormField>
            </div>

            {(ledgerSearch ||
              methodFilter ||
              statusFilter ||
              fromDate ||
              toDate) && (
              <div>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => {
                    setLedgerSearch("");
                    setMethodFilter("");
                    setStatusFilter("");
                    setFromDate("");
                    setToDate("");
                    setLedgerPage(1);
                  }}
                >
                  Clear Ledger Filters
                </Button>
              </div>
            )}

            <PaymentHistoryTable
              payments={ledgerPayments}
              downloadingReceiptId={downloadingReceiptId}
              onDownloadReceipt={(p) => void handleDownloadReceipt(p)}
              emptyTitle="No matching receipts"
              emptyDescription="Adjust the search or IST date range filters to inspect posted payments."
            />
            {ledgerRequestFailed && (
              <Button
                type="button"
                variant="secondary"
                disabled={refreshing}
                onClick={() => void fetchLedgerData()}
              >
                Retry payment page
              </Button>
            )}
            <div className="flex items-center justify-between gap-3">
              <span className="text-xs text-muted">Page {ledgerPage}</span>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="secondary"
                  disabled={
                    refreshing || ledgerPage === 1 || ledgerHasPrevious !== true
                  }
                  onClick={() => setLedgerPage((page) => Math.max(1, page - 1))}
                >
                  Previous
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  disabled={refreshing || ledgerHasNext !== true}
                  onClick={() => setLedgerPage((page) => page + 1)}
                >
                  Next
                </Button>
              </div>
            </div>
          </Card>

          <Card className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold text-ink">
                Refund Approvals &amp; Completed Refund Ledger
              </h3>
              <div className="flex flex-wrap items-center gap-2">
                <SearchInput
                  id="finance-refunds-search"
                  value={refundSearch}
                  onChange={(value) => {
                    setRefundPage(1);
                    setRefundSearch(value);
                  }}
                  placeholder="Search refund #, payment #, invoice #, reason..."
                  ariaLabel="Search refunds ledger"
                />
                <select
                  id="finance-refund-status-filter"
                  name="refundStatusFilter"
                  aria-label="Filter refunds by status"
                  value={refundStatusFilter}
                  onChange={(e) => {
                    setRefundPage(1);
                    setRefundStatusFilter(e.target.value);
                  }}
                  className={PAYMENT_SELECT_CLASS}
                >
                  <option value="">All statuses</option>
                  <option value="requested">Requested</option>
                  <option value="approved">Approved</option>
                  <option value="completed">Completed</option>
                  <option value="rejected">Rejected</option>
                </select>
              </div>
            </div>
            <RefundHistoryTable
              refunds={ledgerRefunds}
              downloadingRefundId={downloadingRefundId}
              onDownloadAcknowledgement={(r) => void handleDownloadRefundPdf(r)}
              renderActions={renderRefundDecisionActions}
              emptyTitle="No refund records"
              emptyDescription="Refund requests and audit decisions appear here."
            />
            {refundRequestFailed && (
              <Button
                type="button"
                variant="secondary"
                disabled={refreshingRefunds}
                onClick={() => void fetchLedgerRefunds()}
              >
                Retry refund page
              </Button>
            )}
            <div className="flex items-center justify-between gap-3">
              <span className="text-xs text-muted">
                Refund page {refundPage}
              </span>
              {refreshingRefunds && (
                <span role="status" className="text-xs text-muted">
                  Loading refunds...
                </span>
              )}
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="secondary"
                  disabled={
                    refreshingRefunds ||
                    refundPage === 1 ||
                    refundHasPrevious !== true
                  }
                  onClick={() => setRefundPage((page) => Math.max(1, page - 1))}
                >
                  Previous
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  disabled={refreshingRefunds || refundHasNext !== true}
                  onClick={() => setRefundPage((page) => page + 1)}
                >
                  Next
                </Button>
              </div>
            </div>
          </Card>
        </div>
      )}

      {activeTab === "Reports" && (
        <div className="space-y-4">
          <Card className="space-y-4">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <h3 className="text-base font-semibold text-ink">
                  Collections Breakdown Report (IST)
                </h3>
                <p className="text-xs text-muted">
                  Inspect gross collections by payment time, completed refunds
                  by completion time, and net totals.
                </p>
              </div>
              <div className="flex flex-wrap items-end gap-3">
                <FormField label="From (IST)" id="report-from-date">
                  <input
                    id="report-from-date"
                    type="date"
                    value={reportFrom}
                    onChange={(e) => setReportFrom(e.target.value)}
                    className={PAYMENT_INPUT_CLASS}
                  />
                </FormField>
                <FormField label="To (IST)" id="report-to-date">
                  <input
                    id="report-to-date"
                    type="date"
                    value={reportTo}
                    onChange={(e) => setReportTo(e.target.value)}
                    className={PAYMENT_INPUT_CLASS}
                  />
                </FormField>
                <Button
                  type="button"
                  disabled={reportLoading}
                  onClick={() => void fetchReportRange(reportFrom, reportTo)}
                >
                  {reportLoading ? "Running..." : "Apply Date Range"}
                </Button>
              </div>
            </div>

            <PaymentCollectionsSummaryGrid
              summary={effectiveSummary}
              loading={reportLoading}
            />

            <DataTable
              columns={[
                {
                  key: "method",
                  header: "Method",
                  render: (row) => (
                    <span className="font-medium text-ink">
                      {paymentMethodLabel(row.method)}
                    </span>
                  ),
                },
                {
                  key: "count",
                  header: "Tx Count",
                  render: (row) => row.count,
                },
                {
                  key: "gross",
                  header: "Gross Collected (INR)",
                  render: (row) => <CurrencyDisplay amount={row.gross} />,
                },
                {
                  key: "refunded",
                  header: "Completed Refunds (INR)",
                  render: (row) => <CurrencyDisplay amount={row.refunded} />,
                },
                {
                  key: "net",
                  header: "Net Collected (INR)",
                  render: (row) => <CurrencyDisplay amount={row.net} />,
                },
              ]}
              rows={methodRows}
              rowKey={(row) => row.method}
            />
          </Card>
        </div>
      )}

      {activeTab === "Expenses" && (
        <FinanceExpenseDraftWorkspace
          canView={hasFinancePermission("journal_entry", "view")}
          canCreate={hasFinancePermission("journal_entry", "create")}
          canEdit={hasFinancePermission("journal_entry", "update")}
          canViewCategories={hasFinancePermission("expense_category", "view")}
          canViewEvidence={hasFinancePermission("expense_evidence", "view")}
          canUploadEvidence={hasFinancePermission("expense_evidence", "create")}
          canViewCostCentres={hasFinancePermission("cost_centre", "view")}
          canViewEvidencePolicy={hasFinancePermission(
            "expense_evidence_policy",
            "view",
          )}
          canSubmit={hasFinancePermission("expense_approval", "submit")}
          canViewApprovals={hasFinancePermission("expense_approval", "view")}
          canApprove={hasFinancePermission("expense_approval", "approve")}
          canReject={hasFinancePermission("expense_approval", "reject")}
          currentUserId={currentUserId}
        />
      )}
      <ConfirmDialog
        open={pendingApproveRefund !== null}
        title={
          pendingApproveRefund
            ? `Approve Refund ${pendingApproveRefund.refund_number}?`
            : "Approve Refund"
        }
        message={
          pendingApproveRefund
            ? `Approve refund of INR ${pendingApproveRefund.amount} against Payment ${pendingApproveRefund.payment_number} (Invoice ${pendingApproveRefund.invoice_number}). Reason: "${pendingApproveRefund.reason}". Invoice balance stays unchanged until Billing records manual refund completion.`
            : ""
        }
        confirmLabel={approvingId ? "Approving..." : "Confirm Approve Refund"}
        onConfirm={() => void handleConfirmApprove()}
        onCancel={() => {
          if (!approvingId) setPendingApproveRefund(null);
        }}
      />

      {pendingRejectRefund && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="reject-refund-dialog-title"
          className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4"
        >
          <Card className="max-w-md w-full space-y-4">
            <h2
              id="reject-refund-dialog-title"
              className="text-lg font-semibold text-ink"
            >
              Reject Refund {pendingRejectRefund.refund_number}
            </h2>
            <p className="text-sm text-muted">
              Rejecting releases the INR {pendingRejectRefund.amount}{" "}
              reservation on {pendingRejectRefund.payment_number} without
              affecting invoice balance or collections.
            </p>
            <form
              onSubmit={(e) => void handleConfirmReject(e)}
              className="space-y-3"
            >
              <FormField
                label="Rejection Reason"
                id="reject-refund-reason"
                required
                error={rejectError ?? undefined}
              >
                <textarea
                  id="reject-refund-reason"
                  name="rejection_reason"
                  rows={3}
                  maxLength={300}
                  value={rejectionReason}
                  onChange={(e) => {
                    setRejectionReason(e.target.value);
                    if (rejectError) setRejectError(null);
                  }}
                  placeholder="Enter mandatory rejection reason..."
                  className={PAYMENT_INPUT_CLASS}
                />
              </FormField>
              <div className="flex justify-end gap-2">
                <Button
                  type="button"
                  variant="secondary"
                  disabled={rejectingId !== null}
                  onClick={() => {
                    setPendingRejectRefund(null);
                    setRejectError(null);
                  }}
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  variant="danger"
                  disabled={rejectingId !== null}
                >
                  {rejectingId ? "Rejecting..." : "Confirm Reject Refund"}
                </Button>
              </div>
            </form>
          </Card>
        </div>
      )}
      {/* The standalone Finance portal supplies tab navigation; the module dashboard mounts this panel beside its dashboard. */}
      {onNavigateTab && (
        <FinanceJournalPanel
          permissions={authCtx?.user?.effective_permissions ?? []}
        />
      )}
    </div>
  );
}
