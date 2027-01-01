import { BillingControls, EpisodeSummary, CashDesk, BalanceRegister, ClinicalImport, InvoiceReviews, ReleasesPanel, TaxReview } from "./BillingOperations";
import {
  useCallback,
  useEffect,
  useMemo,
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
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  extractApiErrorMessage,
  listServiceCatalog,
  type AdminServiceCatalogItem,
} from "@/features/administration/api";
import { PortalArt } from "@/features/iam/PortalArt";
import type { V4PortalMeta } from "@/features/iam/portals";
import {
  getCoreText,
  getPortalDisplayName,
  useI18n,
  type UiLanguage,
} from "@/lib/i18n/translations";
import {
  completeRefund,
  downloadPaymentReceiptPdf,
  downloadRefundAcknowledgementPdf,
  getCollectionsSummary,
  listPaymentsPage,
  listRefundsPage,
  recordPayment,
  recordSplitPayment,
  requestRefund,
  type CollectionsSummary,
  type PaymentMethod,
  type PaymentRecord,
  type RefundRecord,
} from "@/features/payments/api";
import {
  PaymentCollectionsSummaryGrid,
  PaymentHistoryTable,
  RefundHistoryTable,
} from "@/features/payments/PaymentShared";
import {
  isInvoicePayable,
  isPaymentRefundable,
  PAYMENT_INPUT_CLASS,
  PAYMENT_SELECT_CLASS,
  triggerBlobDownload,
  validateReferenceSafety,
} from "@/features/payments/paymentUtils";

import {
  appendBillingCharge, draftCandidates, releaseDraftLine, type DraftCandidate,
  cancelBillingInvoice,
  createBillingCharge,
  createDraftBillingInvoice,
  downloadBillingInvoicePdf,
  finalizeBillingInvoice,
  generateIdempotencyKey,
  getBillingFinanceHandoff,
  getBillingInvoiceDetail,
  listBillingChargesPage,
  listBillingInvoicesPage,
  listRejectedReconciliationPage,
  replayRejectedInbox,
  type BillingChargeRequest,
  type BillingFinanceHandoff,
  type BillingInvoice,
  type BillingInvoiceType,
  type RejectedInboxItem,
} from "./api";

type OverviewSection = "charges" | "create-charge" | "reconciliation";

const OVERVIEW_SUBTABS: { key: OverviewSection; label: string; teLabel: string }[] = [
  { key: "charges", label: "Charge Queue", teLabel: "ఛార్జీల జాబితా" },
  { key: "create-charge", label: "New Manual Charge", teLabel: "కొత్త ఛార్జ్" },
  { key: "reconciliation", label: "Rejected Reconciliation", teLabel: "రికన్సిలియేషన్" },
];

const BILLING_TEXT = {
  en: {
    eyebrow: "REVENUE CYCLE • FR-BIL & FR-PAY",
    subtitle:
      "Authoritative tariff pricing, reconciliation replay, invoice finalization, collections, and PDF output.",
    pendingCharges: "Pending Charges",
    unresolvedReconcile: "Unresolved Reconciliation",
    draftInvoices: "Draft Invoices",
    postedPayments: "Payments (Count)",
    requestedRefunds: "Requested Refunds",
    openInvoices: "Invoices",
    openPayments: "Payments",
    openRefunds: "Refunds",
    searchChargesPlaceholder: "Search service, charge key, or module...",
    statusLabel: "Status",
    allStatuses: "All statuses",
  },
  te: {
    eyebrow: "ఆదాయ విభాగం • బిల్లింగ్ & చెల్లింపులు",
    subtitle:
      "అధికారిక టారిఫ్ ధరలు, రికన్సిలియేషన్, బిల్లు ఖరారు, వసూళ్లు మరియు PDF అవుట్‌పుట్.",
    pendingCharges: "పెండింగ్ ఛార్జీలు",
    unresolvedReconcile: "పెండింగ్ రికన్సిలియేషన్",
    draftInvoices: "డ్రాఫ్ట్ బిల్లులు",
    postedPayments: "చెల్లింపులు (మొత్తం)",
    requestedRefunds: "అభ్యర్థించిన రీఫండ్లు",
    openInvoices: "బిల్లులు",
    openPayments: "చెల్లింపులు",
    openRefunds: "రీఫండ్లు",
    searchChargesPlaceholder: "సేవ, ఛార్జ్ కీ లేదా మాడ్యూల్ వెతకండి...",
    statusLabel: "స్థితి",
    allStatuses: "అన్ని స్థితులు",
  },
};

const SEARCH_DEBOUNCE_MS = 180;

const INPUT_CLASS =
  "w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink";
const SELECT_CLASS =
  "rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink [color-scheme:light] dark:[color-scheme:dark]";

function chargeStatusTone(status: BillingChargeRequest["status"]): "ok" | "warn" | "error" {
  if (status === "invoiced") return "ok";
  if (status === "pending") return "warn";
  return "error";
}

function invoiceStatusTone(status: BillingInvoice["status"]): "ok" | "warn" | "error" {
  if (status === "paid" || status === "final") return "ok";
  if (status === "cancelled") return "error";
  return "warn";
}

export function BillingWorkspace({
  portal,
  activeTab,
  language,
  onNavigateTab,
}: {
  portal: V4PortalMeta;
  activeTab: string;
  language?: UiLanguage;
  onNavigateTab?: (tab: string) => void;
}) {
  const { language: ctxLang } = useI18n();
  const lang = language ?? ctxLang;
  const bt = BILLING_TEXT[lang];
  const [section, setSection] = useState<OverviewSection>("charges");
  const [initialLoading, setInitialLoading] = useState(true);
  const [refreshingCharges, setRefreshingCharges] = useState(false);
  const [refreshingRejected, setRefreshingRejected] = useState(false);
  const [refreshingInvoices, setRefreshingInvoices] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [draftReason, setDraftReason] = useState("");
  const [options, setOptions] = useState<{invoice:string; offset:number; rows:DraftCandidate[]}>();
  async function loadCandidates(invoice:string, offset:number) {
    try {
      setOptions({invoice, offset, rows:await draftCandidates(invoice, offset)});
    } catch (err) { setError(extractApiErrorMessage(err)); }
  }
  const [appending, setAppending] = useState(false);
  const appendKeys = useRef(new Map<string, string>());
  const [charges, setCharges] = useState<BillingChargeRequest[]>([]);
  const [pendingAssemblyCharges, setPendingAssemblyCharges] = useState<
    BillingChargeRequest[]
  >([]);
  const [rejectedItems, setRejectedItems] = useState<RejectedInboxItem[]>([]);
  const [invoices, setInvoices] = useState<BillingInvoice[]>([]);
  const [services, setServices] = useState<AdminServiceCatalogItem[]>([]);
  const [selectedInvoice, setSelectedInvoice] = useState<BillingInvoice | null>(null);
  const [financeHandoff, setFinanceHandoff] = useState<BillingFinanceHandoff | null>(null);
  const [financeHandoffLoading, setFinanceHandoffLoading] = useState(false);

  // Authoritative dashboard-wide KPI counts (unfiltered across pagination pages)
  const [pendingKpiCount, setPendingKpiCount] = useState(0);
  const [rejectedKpiCount, setRejectedKpiCount] = useState(0);
  const [draftInvoiceKpiCount, setDraftInvoiceKpiCount] = useState(0);
  const [paymentTotalKpiCount, setPaymentTotalKpiCount] = useState<number | null>(null);
  const [requestedRefundKpiCount, setRequestedRefundKpiCount] = useState<number | null>(null);

  // Filters & debounced server search inputs
  const [chargeSearch, setChargeSearch] = useState("");
  const [debouncedChargeSearch, setDebouncedChargeSearch] = useState("");
  const [chargeStatusFilter, setChargeStatusFilter] = useState("");
  const [invoiceStatusFilter, setInvoiceStatusFilter] = useState("");
  const [reconcileFilter, setReconcileFilter] = useState("");
  const [debouncedReconcileFilter, setDebouncedReconcileFilter] = useState("");

  // Stale-response sequence guards
  const chargesReqSeqRef = useRef(0);
  const rejectedReqSeqRef = useRef(0);
  const invoicesReqSeqRef = useRef(0);
  const financeHandoffReqSeqRef = useRef(0);
  const summaryReqSeqRef = useRef(0);

  // Manual Charge Creation Form
  const [patientId, setPatientId] = useState("");
  const sourceModule = "FR-BIL";
  const [sourceRecordId, setSourceRecordId] = useState("");
  const [chargeKey, setChargeKey] = useState("");
  const [serviceCode, setServiceCode] = useState("");
  const [quantity, setQuantity] = useState("1.000");
  const [description, setDescription] = useState("");
  const [chargeIdemKey, setChargeIdemKey] = useState(() =>
    generateIdempotencyKey("ui-chg"),
  );
  const [submittingCharge, setSubmittingCharge] = useState(false);

  // Reconciliation replay overrides per inbox row & operation-scoped idempotency tracking
  const [overrideServiceMap, setOverrideServiceMap] = useState<Record<string, string>>(
    {},
  );
  const [replayingId, setReplayingId] = useState<string | null>(null);
  const [lastChargeAttempt, setLastChargeAttempt] = useState<{
    key: string;
    fingerprint: string;
    performedAt: string;
  } | null>(null);
  const [replayAttemptMap, setReplayAttemptMap] = useState<
    Record<string, { key: string; override: string }>
  >({});
  const [invoiceAttempt, setInvoiceAttempt] = useState<{
    key: string;
    fingerprint: string;
  } | null>(null);

  // Draft Invoice assembly selection & lifecycle actions
  const [selectedChargeIds, setSelectedChargeIds] = useState<string[]>([]);
  const [invoiceType, setInvoiceType] = useState<BillingInvoiceType>("OPD");
  const [creatingInvoice, setCreatingInvoice] = useState(false);
  const [pendingFinalizeInvoice, setPendingFinalizeInvoice] =
    useState<BillingInvoice | null>(null);
  const [finalizingInvoiceId, setFinalizingInvoiceId] = useState<string | null>(null);
  const [finalizeAttemptMap, setFinalizeAttemptMap] = useState<Record<string, string>>({});
  const [pendingCancelInvoice, setPendingCancelInvoice] =
    useState<BillingInvoice | null>(null);
  const [cancelReasonInput, setCancelReasonInput] = useState("");
  const [cancelReasonError, setCancelReasonError] = useState<string | null>(null);
  const [cancellingInvoiceId, setCancellingInvoiceId] = useState<string | null>(null);
  const [cancelAttemptMap, setCancelAttemptMap] = useState<
    Record<string, { key: string; reason: string }>
  >({});
  const [downloadingPdfId, setDownloadingPdfId] = useState<string | null>(null);

  // Payment collection & history (FR-PAY)
  const [payments, setPayments] = useState<PaymentRecord[]>([]);
  const [paymentsSummary, setPaymentsSummary] = useState<CollectionsSummary | null>(null);
  const [refreshingPayments, setRefreshingPayments] = useState(false);
  const [paymentSearch, setPaymentSearch] = useState("");
  const [debouncedPaymentSearch, setDebouncedPaymentSearch] = useState("");
  const [paymentMethodFilter, setPaymentMethodFilter] = useState("");
  const [invoicePayments, setInvoicePayments] = useState<PaymentRecord[]>([]);
  const [loadingInvoicePayments, setLoadingInvoicePayments] = useState(false);
  const [pendingPaymentInvoice, setPendingPaymentInvoice] =
    useState<BillingInvoice | null>(null);
  const [splitMethod, setSplitMethod] = useState<PaymentMethod | "">("");
  const [splitAmount, setSplitAmount] = useState("");
  const [splitReference, setSplitReference] = useState("");
  const [paymentAmountInput, setPaymentAmountInput] = useState("");
  const [paymentMethodInput, setPaymentMethodInput] = useState<PaymentMethod>("cash");
  const [paymentRefInput, setPaymentRefInput] = useState("");
  const [paymentNotesInput, setPaymentNotesInput] = useState("");
  const [paymentFormError, setPaymentFormError] = useState<string | null>(null);
  const [submittingPayment, setSubmittingPayment] = useState(false);
  const [paymentAttempt, setPaymentAttempt] = useState<{
    key: string;
    fingerprint: string;
  } | null>(null);
  const [downloadingReceiptId, setDownloadingReceiptId] = useState<string | null>(null);
  const paymentsReqSeqRef = useRef(0);

  // Refunds lifecycle & manual completion (FR-PAY A4)
  const [refunds, setRefunds] = useState<RefundRecord[]>([]);
  const [refreshingRefunds, setRefreshingRefunds] = useState(false);
  const [refundSearch, setRefundSearch] = useState("");
  const [debouncedRefundSearch, setDebouncedRefundSearch] = useState("");
  const [refundStatusFilter, setRefundStatusFilter] = useState("");
  const [pendingRefundPayment, setPendingRefundPayment] =
    useState<PaymentRecord | null>(null);
  const [refundAmountInput, setRefundAmountInput] = useState("");
  const [refundReasonInput, setRefundReasonInput] = useState("");
  const [refundNotesInput, setRefundNotesInput] = useState("");
  const [refundFormError, setRefundFormError] = useState<string | null>(null);
  const [submittingRefund, setSubmittingRefund] = useState(false);
  const [refundAttempt, setRefundAttempt] = useState<{
    key: string;
    fingerprint: string;
  } | null>(null);

  const [pendingCompleteRefund, setPendingCompleteRefund] =
    useState<RefundRecord | null>(null);
  const [completeMethodInput, setCompleteMethodInput] = useState<PaymentMethod>("cash");
  const [completeRefInput, setCompleteRefInput] = useState("");
  const [completeNotesInput, setCompleteNotesInput] = useState("");
  const [completeConfirmed, setCompleteConfirmed] = useState(false);
  const [completeFormError, setCompleteFormError] = useState<string | null>(null);
  const [submittingComplete, setSubmittingComplete] = useState(false);
  const [completeAttempt, setCompleteAttempt] = useState<{
    key: string;
    fingerprint: string;
  } | null>(null);
  const [downloadingRefundId, setDownloadingRefundId] = useState<string | null>(null);
  const refundsReqSeqRef = useRef(0);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedRefundSearch(refundSearch.trim());
    }, SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [refundSearch]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedPaymentSearch(paymentSearch.trim());
    }, SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [paymentSearch]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedChargeSearch(chargeSearch);
    }, SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [chargeSearch]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedReconcileFilter(reconcileFilter);
    }, SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [reconcileFilter]);

  const fetchSummaryAndCatalog = useCallback(async () => {
    const seq = ++summaryReqSeqRef.current;
    try {
      const [pendingSummary, rejectedSummary, draftInvSummary, pendingPool, catalogData, payCountRes, refCountRes] =
        await Promise.all([
          listBillingChargesPage({ status: "pending", page_size: "1" }),
          listRejectedReconciliationPage({ page_size: "1" }),
          listBillingInvoicesPage({ status: "draft", page_size: "1" }),
          listBillingChargesPage({ status: "pending", page_size: "100" }),
          listServiceCatalog().catch(() => [] as AdminServiceCatalogItem[]),
          listPaymentsPage({ page_size: "1" }).catch(() => null),
          listRefundsPage({ status: "requested", page_size: "1" }).catch(() => null),
        ]);
      if (seq !== summaryReqSeqRef.current) return;
      setPendingKpiCount(pendingSummary.totalCount);
      setRejectedKpiCount(rejectedSummary.totalCount);
      setDraftInvoiceKpiCount(draftInvSummary.totalCount);
      if (payCountRes) setPaymentTotalKpiCount(payCountRes.totalCount);
      if (refCountRes) setRequestedRefundKpiCount(refCountRes.totalCount);
      setPendingAssemblyCharges(pendingPool.items);
      setServices(catalogData);
      if (catalogData.length > 0) {
        setServiceCode((prev) => prev || catalogData[0].service_code);
      }
    } catch (err) {
      if (seq !== summaryReqSeqRef.current) return;
      setError(extractApiErrorMessage(err));
    }
  }, []);

  const fetchChargesTable = useCallback(
    async (searchValue: string, statusValue: string) => {
      const seq = ++chargesReqSeqRef.current;
      setRefreshingCharges(true);
      setError(null);
      try {
        const res = await listBillingChargesPage({
          search: searchValue || undefined,
          status: statusValue || undefined,
          page_size: "50",
        });
        if (seq !== chargesReqSeqRef.current) return;
        setCharges(res.items);
      } catch (err) {
        if (seq !== chargesReqSeqRef.current) return;
        setError(extractApiErrorMessage(err));
      } finally {
        if (seq === chargesReqSeqRef.current) {
          setRefreshingCharges(false);
        }
      }
    },
    [],
  );

  const fetchRejectedTable = useCallback(async (sourceModuleFilter: string) => {
    const seq = ++rejectedReqSeqRef.current;
    setRefreshingRejected(true);
    setError(null);
    try {
      const res = await listRejectedReconciliationPage({
        source_module: sourceModuleFilter || undefined,
        page_size: "50",
      });
      if (seq !== rejectedReqSeqRef.current) return;
      setRejectedItems(res.items);
    } catch (err) {
      if (seq !== rejectedReqSeqRef.current) return;
      setError(extractApiErrorMessage(err));
    } finally {
      if (seq === rejectedReqSeqRef.current) {
        setRefreshingRejected(false);
      }
    }
  }, []);

  const fetchInvoicesTable = useCallback(async (statusValue: string) => {
    const seq = ++invoicesReqSeqRef.current;
    setRefreshingInvoices(true);
    setError(null);
    try {
      const res = await listBillingInvoicesPage({
        status: statusValue || undefined,
        page_size: "50",
      });
      if (seq !== invoicesReqSeqRef.current) return;
      setInvoices(res.items);
    } catch (err) {
      if (seq !== invoicesReqSeqRef.current) return;
      setError(extractApiErrorMessage(err));
    } finally {
      if (seq === invoicesReqSeqRef.current) {
        setRefreshingInvoices(false);
      }
    }
  }, []);

  const fetchPaymentsData = useCallback(
    async (searchValue: string, methodValue: string) => {
      const seq = ++paymentsReqSeqRef.current;
      setRefreshingPayments(true);
      try {
        const [page, summary] = await Promise.all([
          listPaymentsPage({
            search: searchValue || undefined,
            payment_method: methodValue || undefined,
            page_size: "50",
          }),
          getCollectionsSummary(),
        ]);
        if (seq !== paymentsReqSeqRef.current) return;
        setPayments(page.items);
        setPaymentsSummary(summary);
      } catch (err) {
        if (seq !== paymentsReqSeqRef.current) return;
        setError(extractApiErrorMessage(err));
      } finally {
        if (seq === paymentsReqSeqRef.current) {
          setRefreshingPayments(false);
        }
      }
    },
    [],
  );

  const fetchRefundsData = useCallback(
    async (searchValue: string, statusValue: string) => {
      const seq = ++refundsReqSeqRef.current;
      setRefreshingRefunds(true);
      try {
        const page = await listRefundsPage({
          search: searchValue || undefined,
          status: statusValue || undefined,
          page_size: "50",
        });
        if (seq !== refundsReqSeqRef.current) return;
        setRefunds(page.items);
      } catch (err) {
        if (seq !== refundsReqSeqRef.current) return;
        setError(extractApiErrorMessage(err));
      } finally {
        if (seq === refundsReqSeqRef.current) {
          setRefreshingRefunds(false);
        }
      }
    },
    [],
  );

  const reloadAllBilling = useCallback(async () => {
    await Promise.all([
      fetchSummaryAndCatalog(),
      fetchChargesTable(debouncedChargeSearch, chargeStatusFilter),
      fetchRejectedTable(debouncedReconcileFilter),
      fetchInvoicesTable(invoiceStatusFilter),
    ]);
  }, [
    chargeStatusFilter,
    debouncedChargeSearch,
    debouncedReconcileFilter,
    fetchChargesTable,
    fetchInvoicesTable,
    fetchRejectedTable,
    fetchSummaryAndCatalog,
    invoiceStatusFilter,
  ]);

  useEffect(() => {
    let active = true;
    void fetchSummaryAndCatalog().finally(() => {
      if (active) setInitialLoading(false);
    });
    return () => {
      active = false;
    };
  }, [fetchSummaryAndCatalog]);

  useEffect(() => {
    void fetchChargesTable(debouncedChargeSearch, chargeStatusFilter);
  }, [debouncedChargeSearch, chargeStatusFilter, fetchChargesTable]);

  useEffect(() => {
    void fetchRejectedTable(debouncedReconcileFilter);
  }, [debouncedReconcileFilter, fetchRejectedTable]);

  useEffect(() => {
    void fetchInvoicesTable(invoiceStatusFilter);
  }, [invoiceStatusFilter, fetchInvoicesTable]);

  useEffect(() => {
    if (activeTab === "Payments") {
      void fetchPaymentsData(debouncedPaymentSearch, paymentMethodFilter);
    }
  }, [activeTab, debouncedPaymentSearch, paymentMethodFilter, fetchPaymentsData]);

  useEffect(() => {
    if (activeTab === "Refunds") {
      void fetchRefundsData(debouncedRefundSearch, refundStatusFilter);
    }
  }, [activeTab, debouncedRefundSearch, refundStatusFilter, fetchRefundsData]);

  const selectedCharges = useMemo(
    () =>
      pendingAssemblyCharges.filter((c) => selectedChargeIds.includes(c.id)),
    [pendingAssemblyCharges, selectedChargeIds],
  );

  const selectedPatientId = useMemo(() => {
    if (selectedCharges.length === 0) return null;
    return selectedCharges[0].patient_id;
  }, [selectedCharges]);

  const draftChargeFingerprint = useMemo(
    () =>
      JSON.stringify({
        patient_id: patientId.trim(),
        source_module: sourceModule.trim(),
        source_record_id: sourceRecordId.trim(),
        charge_key: chargeKey,
        service_code: serviceCode.trim(),
        quantity: quantity.trim(),
        discount_amount: "0.00",
        description: description.trim(),
      }),
    [
      patientId,
      sourceModule,
      sourceRecordId,
      chargeKey,
      serviceCode,
      quantity,
      description,
    ],
  );

  // Rotate manual charge Idempotency-Key automatically when payload changes after an attempt
  useEffect(() => {
    if (
      lastChargeAttempt !== null &&
      lastChargeAttempt.fingerprint !== draftChargeFingerprint
    ) {
      setLastChargeAttempt(null);
      setChargeIdemKey(generateIdempotencyKey("ui-chg"));
    }
  }, [draftChargeFingerprint, lastChargeAttempt]);

  async function handleCreateCharge(e: FormEvent) {
    e.preventDefault();
    if (submittingCharge) return;
    setError(null);
    setNotice(null);
    setSubmittingCharge(true);

    const samePayloadRetry =
      lastChargeAttempt !== null &&
      lastChargeAttempt.fingerprint === draftChargeFingerprint;
    const effectiveKey = samePayloadRetry
      ? lastChargeAttempt.key
      : lastChargeAttempt !== null
        ? generateIdempotencyKey("ui-chg")
        : chargeIdemKey.trim() || generateIdempotencyKey("ui-chg");
    const effectivePerformedAt = samePayloadRetry
      ? lastChargeAttempt.performedAt
      : new Date().toISOString();

    if (!samePayloadRetry) {
      setChargeIdemKey(effectiveKey);
      setLastChargeAttempt({
        key: effectiveKey,
        fingerprint: draftChargeFingerprint,
        performedAt: effectivePerformedAt,
      });
    }

    try {
      const created = await createBillingCharge(
        {
          patient_id: patientId.trim(),
          source_module: sourceModule.trim(),
          source_record_id: sourceRecordId.trim(),
          charge_key: chargeKey,
          service_code: serviceCode.trim(),
          quantity: quantity.trim(),
          discount_amount: "0.00",
          description: description.trim() || undefined,
          performed_at: effectivePerformedAt,
        },
        effectiveKey,
      );
      setNotice(
        `Charge '${created.charge_key}' posted (${created.service_code}, INR ${created.net_amount}).`,
      );
      setChargeKey("");
      setDescription("");
      setLastChargeAttempt(null);
      setChargeIdemKey(generateIdempotencyKey("ui-chg"));
      setSection("charges");
      await reloadAllBilling();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setSubmittingCharge(false);
    }
  }

  async function handleReplayInbox(item: RejectedInboxItem) {
    if (replayingId) return;
    setError(null);
    setNotice(null);
    setReplayingId(item.inbox_id);

    const override = (overrideServiceMap[item.inbox_id] || "").trim();
    const prior = replayAttemptMap[item.inbox_id];
    const effectiveKey =
      prior && prior.override === override
        ? prior.key
        : generateIdempotencyKey("ui-replay");

    setReplayAttemptMap((prev) => ({
      ...prev,
      [item.inbox_id]: { key: effectiveKey, override },
    }));

    try {
      const res = await replayRejectedInbox(
        item.inbox_id,
        override ? { override_service_code: override } : {},
        effectiveKey,
      );
      setReplayAttemptMap((prev) => {
        const next = { ...prev };
        delete next[item.inbox_id];
        return next;
      });
      setOverrideServiceMap((prev) => {
        const next = { ...prev };
        delete next[item.inbox_id];
        return next;
      });
      setNotice(
        `Inbox event replayed (${res.new_event_id.slice(0, 8)}…) -> Charge posted.`,
      );
      await reloadAllBilling();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setReplayingId(null);
    }
  }

  function toggleChargeSelection(charge: BillingChargeRequest) {
    setSelectedChargeIds((prev) => {
      if (prev.includes(charge.id)) {
        return prev.filter((id) => id !== charge.id);
      }
      if (selectedPatientId && charge.patient_id !== selectedPatientId) {
        setError("All selected charges for a draft invoice must belong to one patient.");
        return prev;
      }
      setError(null);
      return [...prev, charge.id];
    });
  }

  async function handleAssembleDraftInvoice() {
    if (selectedCharges.length === 0 || !selectedPatientId || creatingInvoice) return;
    setError(null);
    setNotice(null);
    setCreatingInvoice(true);

    const encounters = new Set(selectedCharges.map(c => c.encounter_id).filter(Boolean));
    const admissions = new Set(selectedCharges.map(c => c.admission_id).filter(Boolean));
    const combined = encounters.size > 1 || admissions.size > 1;
    if (selectedCharges.some(c => c.patient_id !== selectedPatientId || c.currency !== selectedCharges[0].currency)) {
      setCreatingInvoice(false);
      setError("Select charges for one patient and currency.");
      return;
    }
    const draft = {
      patient_id: selectedPatientId,
      invoice_type: invoiceType,
      charge_request_ids: selectedCharges.map(c => c.id),
      consolidation_reason: draftReason.trim(),
      encounter_id: combined ? null : [...encounters][0] ?? null,
      admission_id: combined ? null : [...admissions][0] ?? null,
    };
    const fingerprint = JSON.stringify(draft);
    const effectiveKey =
      invoiceAttempt && invoiceAttempt.fingerprint === fingerprint
        ? invoiceAttempt.key
        : generateIdempotencyKey("ui-inv");
    setInvoiceAttempt({ key: effectiveKey, fingerprint });

    try {
      const created = await createDraftBillingInvoice(draft, effectiveKey);
      setInvoiceAttempt(null);
      setDraftReason("");
      setSelectedChargeIds([]);
      setSelectedInvoice(created);
      setNotice(
        `Draft invoice ${created.invoice_number} created (Net INR ${created.net_amount}).`,
      );
      await reloadAllBilling();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setCreatingInvoice(false);
    }
  }

  async function fetchPaymentsForInvoice(invoiceId: string) {
    setLoadingInvoicePayments(true);
    try {
      const page = await listPaymentsPage({ invoice_id: invoiceId, page_size: "50" });
      setInvoicePayments(page.items);
    } catch (err) {
      setInvoicePayments([]);
      setError(extractApiErrorMessage(err));
    } finally {
      setLoadingInvoicePayments(false);
    }
  }

  async function refreshFinanceHandoff(invoiceId: string) {
    const seq = ++financeHandoffReqSeqRef.current;
    setFinanceHandoffLoading(true);
    setFinanceHandoff(null);
    try {
      const result = await getBillingFinanceHandoff(invoiceId);
      if (seq === financeHandoffReqSeqRef.current) setFinanceHandoff(result);
    } catch (err) {
      if (seq === financeHandoffReqSeqRef.current) {
        setError(extractApiErrorMessage(err));
      }
    } finally {
      if (seq === financeHandoffReqSeqRef.current) setFinanceHandoffLoading(false);
    }
  }

  async function appendToDraft(event: FormEvent<HTMLFormElement>, invoice: BillingInvoice) {
    event.preventDefault();
    const charge = String(new FormData(event.currentTarget).get("charge") ?? "");
    if (appending || !charge || invoice.status !== "draft") return;
    const reason = String(new FormData(event.currentTarget).get("reason") ?? "").trim();
    const operation = invoice.id + "/" + charge + "/" + reason;
    const key = appendKeys.current.get(operation) ?? generateIdempotencyKey("ui-item");
    appendKeys.current.set(operation, key);
    setAppending(true);
    setError(null);
    setNotice(null);
    try {
      if (charge.startsWith("release/")) {
        await releaseDraftLine(invoice.id, charge.slice(8), reason);
      } else {
        await appendBillingCharge(invoice.id, charge, key, reason);
      }
      setOptions(undefined);
      appendKeys.current.delete(operation);
      setSelectedChargeIds(ids => ids.filter(id => id !== charge));
      setNotice("Draft updated. Review the recalculated pricing before finalization.");
      setSelectedInvoice(current => current?.id === invoice.id ? null : current);
      const updated = await getBillingInvoiceDetail(invoice.id);
      setSelectedInvoice(current => current ?? updated);
      await reloadAllBilling();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setAppending(false);
    }
  }

  async function handleInspectInvoice(invoiceId: string) {
    setError(null);
    financeHandoffReqSeqRef.current += 1;
    setFinanceHandoff(null);
    setFinanceHandoffLoading(false);
    try {
      const detail = await getBillingInvoiceDetail(invoiceId);
      setSelectedInvoice(detail);
      if (detail.status !== "draft" && detail.status !== "cancelled") {
        void refreshFinanceHandoff(detail.id);
        await fetchPaymentsForInvoice(detail.id);
      } else {
        setInvoicePayments([]);
      }
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  }

  function openPaymentModal(invoice: BillingInvoice) {
    setPendingPaymentInvoice(invoice);
    setPaymentAmountInput(invoice.balance_due);
    setSplitMethod("");
    setSplitAmount("");
    setSplitReference("");
    setPaymentMethodInput("cash");
    setPaymentRefInput("");
    setPaymentNotesInput("");
    setPaymentFormError(null);
    setPaymentAttempt(null);
  }

  async function handleSubmitPayment(event: FormEvent) {
    event.preventDefault();
    if (!pendingPaymentInvoice || submittingPayment) return;

    const parsedAmount = Number(paymentAmountInput.trim());
    if (!Number.isFinite(parsedAmount) || parsedAmount <= 0) {
      setPaymentFormError("Enter a valid payment amount greater than 0.00 INR.");
      return;
    }
    const outstanding = Number(pendingPaymentInvoice.balance_due);
    if (parsedAmount > outstanding + 1e-9) {
      setPaymentFormError(
        `Amount cannot exceed outstanding balance (INR ${pendingPaymentInvoice.balance_due}).`,
      );
      return;
    }

    const trimmedRef = paymentRefInput.trim();
    if (paymentMethodInput !== "cash") {
      if (!trimmedRef) {
        setPaymentFormError(
          ["cheque","bank_transfer"].includes(paymentMethodInput)
            ? "Enter the cheque or bank transfer reference."
            : "Transaction reference is required for Card and UPI payments.",
        );
        return;
      }
      if (/\b\d{13,19}\b/.test(trimmedRef.replace(/[\s-]+/g, ""))) {
        setPaymentFormError(
          "Do not enter raw card numbers (PAN) in transaction reference.",
        );
        return;
      }
      if (/\b(cvv|pin|mpin|password|secret)\b/i.test(trimmedRef)) {
        setPaymentFormError("Do not enter CVV, PIN, MPIN, or secret values.");
        return;
      }
    }

    const totalMinor = Math.round(parsedAmount * 100);
    const secondMinor = splitMethod ? Math.round(Number(splitAmount) * 100) : 0;
    if (splitMethod && (!/^\d+(\.\d{1,2})?$/.test(splitAmount) || secondMinor < 1 ||
        secondMinor >= totalMinor || splitMethod === paymentMethodInput)) {
      setPaymentFormError("Choose a different second method and enter a positive share below the total.");
      return;
    }
    if (splitMethod && splitMethod !== "cash" && !splitReference.trim()) {
      setPaymentFormError("Enter a reference for the second payment.");
      return;
    }
    const normalizedAmount = ((totalMinor - secondMinor) / 100).toFixed(2);
    const fingerprint = JSON.stringify({
      splitMethod, secondMinor, splitReference: splitMethod && splitMethod !== "cash" ? splitReference.trim() : "",
      invoice_id: pendingPaymentInvoice.id,
      amount: normalizedAmount,
      payment_method: paymentMethodInput,
      transaction_reference: paymentMethodInput === "cash" ? "" : trimmedRef,
      notes: paymentNotesInput.trim(),
    });
    const idemKey =
      paymentAttempt && paymentAttempt.fingerprint === fingerprint
        ? paymentAttempt.key
        : generateIdempotencyKey("ui-pay");
    setPaymentAttempt({ key: idemKey, fingerprint });
    setPaymentFormError(null);
    setError(null);
    setNotice(null);
    setSubmittingPayment(true);

    try {
      const first = {
        amount: normalizedAmount,
        payment_method: paymentMethodInput,
        transaction_reference: paymentMethodInput === "cash" ? undefined : trimmedRef,
        notes: paymentNotesInput.trim() || undefined,
      };
      const collected = splitMethod
        ? await recordSplitPayment(pendingPaymentInvoice.id, [first, {
            payment_method: splitMethod, amount: (secondMinor / 100).toFixed(2),
            transaction_reference: splitMethod === "cash" ? undefined : splitReference.trim(),
          }], idemKey)
        : [await recordPayment({invoice_id: pendingPaymentInvoice.id, ...first}, idemKey)];
      const created = collected[0];
      const updatedDetail = await getBillingInvoiceDetail(pendingPaymentInvoice.id);
      setSelectedInvoice(updatedDetail);
      await Promise.all([
        fetchPaymentsForInvoice(updatedDetail.id),
        reloadAllBilling(),
        activeTab === "Payments"
          ? fetchPaymentsData(debouncedPaymentSearch, paymentMethodFilter)
          : Promise.resolve(),
      ]);
      setPendingPaymentInvoice(null);
      setPaymentAttempt(null);
      setNotice(
        `Payment ${created.payment_number} recorded (Receipt ${collected.map(row => row.receipt_number).join(", ")}, New balance INR ${updatedDetail.balance_due}).`,
      );
    } catch (err) {
      setPaymentFormError(extractApiErrorMessage(err));
    } finally {
      setSubmittingPayment(false);
    }
  }

  async function handleDownloadReceiptPdf(payment: PaymentRecord) {
    if (downloadingReceiptId) return;
    setError(null);
    setDownloadingReceiptId(payment.id);
    try {
      const blob = await downloadPaymentReceiptPdf(payment.id, true);
      triggerBlobDownload(blob, `${payment.receipt_number}.pdf`);
      setNotice(`Receipt PDF generated for ${payment.receipt_number}.`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setDownloadingReceiptId(null);
    }
  }

  function openRefundModal(payment: PaymentRecord) {
    setPendingRefundPayment(payment);
    setRefundAmountInput(payment.refundable_remaining || payment.amount);
    setRefundReasonInput("");
    setRefundNotesInput("");
    setRefundFormError(null);
    setRefundAttempt(null);
  }

  async function handleSubmitRefundRequest(event: FormEvent) {
    event.preventDefault();
    if (!pendingRefundPayment || submittingRefund) return;

    const parsedAmount = Number(refundAmountInput.trim());
    if (!Number.isFinite(parsedAmount) || parsedAmount <= 0) {
      setRefundFormError("Enter a valid refund amount greater than 0.00 INR.");
      return;
    }
    const maxRefundable = Number(
      pendingRefundPayment.refundable_remaining || pendingRefundPayment.amount,
    );
    if (parsedAmount > maxRefundable + 1e-9) {
      setRefundFormError(
        `Amount cannot exceed remaining refundable balance (INR ${pendingRefundPayment.refundable_remaining}).`,
      );
      return;
    }
    const cleanedReason = refundReasonInput.trim();
    if (!cleanedReason) {
      setRefundFormError("Refund reason is required.");
      return;
    }

    const normalizedAmount = parsedAmount.toFixed(2);
    const fingerprint = JSON.stringify({
      payment_id: pendingRefundPayment.id,
      amount: normalizedAmount,
      reason: cleanedReason,
      notes: refundNotesInput.trim(),
    });
    const idemKey =
      refundAttempt && refundAttempt.fingerprint === fingerprint
        ? refundAttempt.key
        : generateIdempotencyKey("ui-ref-req");
    setRefundAttempt({ key: idemKey, fingerprint });
    setRefundFormError(null);
    setError(null);
    setNotice(null);
    setSubmittingRefund(true);

    try {
      const created = await requestRefund(
        {
          payment_id: pendingRefundPayment.id,
          amount: normalizedAmount,
          reason: cleanedReason,
          notes: refundNotesInput.trim() || undefined,
        },
        idemKey,
      );
      setPendingRefundPayment(null);
      setRefundAttempt(null);
      await Promise.all([
        selectedInvoice ? fetchPaymentsForInvoice(selectedInvoice.id) : Promise.resolve(),
        activeTab === "Payments"
          ? fetchPaymentsData(debouncedPaymentSearch, paymentMethodFilter)
          : Promise.resolve(),
        activeTab === "Refunds"
          ? fetchRefundsData(debouncedRefundSearch, refundStatusFilter)
          : Promise.resolve(),
      ]);
      setNotice(
        `Refund request ${created.refund_number} (INR ${created.amount}) submitted for Finance approval.`,
      );
    } catch (err) {
      setRefundFormError(extractApiErrorMessage(err));
    } finally {
      setSubmittingRefund(false);
    }
  }

  function openCompleteRefundModal(refund: RefundRecord) {
    setPendingCompleteRefund(refund);
    setCompleteMethodInput(refund.payment_method || "cash");
    setCompleteRefInput("");
    setCompleteNotesInput("");
    setCompleteConfirmed(false);
    setCompleteFormError(null);
    setCompleteAttempt(null);
  }

  async function handleSubmitCompleteRefund(event: FormEvent) {
    event.preventDefault();
    if (!pendingCompleteRefund || submittingComplete) return;
    if (!completeConfirmed) {
      setCompleteFormError("Confirm that manual refund payout has been performed.");
      return;
    }
    const refErr = validateReferenceSafety(completeMethodInput, completeRefInput);
    if (refErr) {
      setCompleteFormError(refErr);
      return;
    }
    const trimmedRef = completeRefInput.trim();
    const fingerprint = JSON.stringify({
      refund_id: pendingCompleteRefund.id,
      refund_method: completeMethodInput,
      transaction_reference: completeMethodInput === "cash" ? "" : trimmedRef,
      notes: completeNotesInput.trim(),
    });
    const idemKey =
      completeAttempt && completeAttempt.fingerprint === fingerprint
        ? completeAttempt.key
        : generateIdempotencyKey("ui-ref-comp");
    setCompleteAttempt({ key: idemKey, fingerprint });
    setCompleteFormError(null);
    setError(null);
    setNotice(null);
    setSubmittingComplete(true);

    try {
      const updated = await completeRefund(
        pendingCompleteRefund.id,
        {
          completion_confirmed: true,
          refund_method: completeMethodInput,
          transaction_reference:
            completeMethodInput === "cash" ? undefined : trimmedRef,
          notes: completeNotesInput.trim() || undefined,
        },
        idemKey,
      );
      setPendingCompleteRefund(null);
      setCompleteAttempt(null);
      if (selectedInvoice && selectedInvoice.id === updated.invoice_id) {
        const refreshedInv = await getBillingInvoiceDetail(updated.invoice_id);
        setSelectedInvoice(refreshedInv);
        await fetchPaymentsForInvoice(updated.invoice_id);
      }
      await Promise.all([
        reloadAllBilling(),
        fetchRefundsData(debouncedRefundSearch, refundStatusFilter),
        activeTab === "Payments"
          ? fetchPaymentsData(debouncedPaymentSearch, paymentMethodFilter)
          : Promise.resolve(),
      ]);
      setNotice(
        `Refund ${updated.refund_number} completed. Invoice ${updated.invoice_number} balance updated to INR ${updated.invoice_balance_due}.`,
      );
    } catch (err) {
      setCompleteFormError(extractApiErrorMessage(err));
    } finally {
      setSubmittingComplete(false);
    }
  }

  async function handleDownloadRefundPdf(refund: RefundRecord) {
    if (downloadingRefundId) return;
    setError(null);
    setDownloadingRefundId(refund.id);
    try {
      const blob = await downloadRefundAcknowledgementPdf(refund.id, true);
      triggerBlobDownload(blob, `${refund.refund_number}.pdf`);
      setNotice(`Refund acknowledgement PDF generated for ${refund.refund_number}.`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setDownloadingRefundId(null);
    }
  }

  async function handleConfirmFinalizeInvoice() {
    if (!pendingFinalizeInvoice || finalizingInvoiceId) return;
    const target = pendingFinalizeInvoice;
    setError(null);
    setNotice(null);
    setFinalizingInvoiceId(target.id);

    const idemKey =
      finalizeAttemptMap[target.id] ?? generateIdempotencyKey("ui-inv-fin");
    setFinalizeAttemptMap((prev) => ({ ...prev, [target.id]: idemKey }));

    try {
      const updated = await finalizeBillingInvoice(target.id, idemKey, target.pricing?.revision);
      setPendingFinalizeInvoice(null);
      setFinalizeAttemptMap((prev) => {
        const next = { ...prev };
        delete next[target.id];
        return next;
      });
      setSelectedInvoice(updated);
      void refreshFinanceHandoff(updated.id);
      setNotice(
        `Invoice ${updated.invoice_number} finalized (Net INR ${updated.net_amount}).`,
      );
      await reloadAllBilling();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setFinalizingInvoiceId(null);
    }
  }

  async function handleConfirmCancelInvoice(event?: FormEvent) {
    if (event) {
      event.preventDefault();
    }
    if (!pendingCancelInvoice || cancellingInvoiceId) return;
    const trimmedReason = cancelReasonInput.trim();
    if (!trimmedReason) {
      setCancelReasonError("Cancellation reason is required.");
      return;
    }

    const target = pendingCancelInvoice;
    setCancelReasonError(null);
    setError(null);
    setNotice(null);
    setCancellingInvoiceId(target.id);

    const existingAttempt = cancelAttemptMap[target.id];
    const idemKey =
      existingAttempt && existingAttempt.reason === trimmedReason
        ? existingAttempt.key
        : generateIdempotencyKey("ui-inv-can");
    setCancelAttemptMap((prev) => ({
      ...prev,
      [target.id]: { key: idemKey, reason: trimmedReason },
    }));

    try {
      const updated = await cancelBillingInvoice(
        target.id,
        { cancel_reason: trimmedReason },
        idemKey,
      );
      setPendingCancelInvoice(null);
      setCancelReasonInput("");
      setCancelAttemptMap((prev) => {
        const next = { ...prev };
        delete next[target.id];
        return next;
      });
      setSelectedInvoice(updated);
      setNotice(
        `Draft invoice ${updated.invoice_number} cancelled and linked charges released.`,
      );
      await reloadAllBilling();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setCancellingInvoiceId(null);
    }
  }

  async function handleDownloadInvoicePdf(invoice: BillingInvoice) {
    if (downloadingPdfId) return;
    setError(null);
    setDownloadingPdfId(invoice.id);
    let objectUrl: string | null = null;
    try {
      const blob = await (lang === "en" ? downloadBillingInvoicePdf(invoice.id, true) : downloadBillingInvoicePdf(invoice.id, true, lang));
      if (typeof window !== "undefined" && typeof window.URL?.createObjectURL === "function") {
        objectUrl = window.URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = objectUrl;
        anchor.download = `${invoice.invoice_number}.pdf`;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
      }
      setNotice(`Invoice PDF generated for ${invoice.invoice_number}.`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      if (objectUrl && typeof window.URL?.revokeObjectURL === "function") {
        window.URL.revokeObjectURL(objectUrl);
      }
      setDownloadingPdfId(null);
    }
  }

  useEffect(() => {
    if (!pendingCancelInvoice && !pendingPaymentInvoice) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        if (pendingCancelInvoice && !cancellingInvoiceId) {
          setPendingCancelInvoice(null);
          setCancelReasonError(null);
        }
        if (pendingPaymentInvoice && !submittingPayment) {
          setPendingPaymentInvoice(null);
          setPaymentFormError(null);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    pendingCancelInvoice,
    cancellingInvoiceId,
    pendingPaymentInvoice,
    submittingPayment,
  ]);

  return (
    <div className="space-y-5">
      {error && (
        <ErrorState
          title="Billing operation error"
          message={error}
          onRetry={() => void reloadAllBilling()}
        />
      )}

      {notice && (
        <Card className="border-emerald-200 bg-emerald-50 text-emerald-950 p-3 text-sm">
          {notice}
        </Card>
      )}

      {activeTab === "Overview" && (
        <div className="space-y-4">
          <section
            className="v4-hero flex flex-wrap items-center justify-between gap-6 overflow-hidden rounded-3xl p-6 md:p-7 text-white"
            style={{ "--nc-accent": portal.accent } as CSSProperties}
          >
            <div>
              <small className="text-xs font-semibold uppercase tracking-wider text-[#b7f2ee]">
                {bt.eyebrow}
              </small>
              <h2 className="mt-1 text-2xl md:text-3xl font-bold">
                {getPortalDisplayName(portal.slug, portal.name, lang)}
              </h2>
              <p className="mt-1 text-sm text-[#e1f6f6]">{bt.subtitle}</p>
              {onNavigateTab && (
                <div className="mt-4 flex flex-wrap gap-2">
                  <Button type="button" onClick={() => onNavigateTab("Invoices")}>
                    {bt.openInvoices}
                  </Button>
                  <Button type="button" variant="secondary" onClick={() => onNavigateTab("Payments")}>
                    {bt.openPayments}
                  </Button>
                  <Button type="button" variant="secondary" onClick={() => onNavigateTab("Refunds")}>
                    {bt.openRefunds}
                  </Button>
                </div>
              )}
            </div>
            <PortalArt portal={portal} />
          </section>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <Card className="p-4">
              <div className="text-xs text-muted uppercase">{bt.pendingCharges}</div>
              <div className="mt-1 text-2xl font-bold">{pendingKpiCount}</div>
            </Card>
            <Card className="p-4">
              <div className="text-xs text-muted uppercase">{bt.unresolvedReconcile}</div>
              <div className="mt-1 text-2xl font-bold">{rejectedKpiCount}</div>
            </Card>
            <Card className="p-4">
              <div className="text-xs text-muted uppercase">{bt.draftInvoices}</div>
              <div className="mt-1 text-2xl font-bold">{draftInvoiceKpiCount}</div>
            </Card>
            <Card className="p-4">
              <div className="text-xs text-muted uppercase">{bt.postedPayments}</div>
              <div className="mt-1 text-2xl font-bold">
                {paymentTotalKpiCount !== null ? paymentTotalKpiCount : "—"}
              </div>
            </Card>
            <Card className="p-4">
              <div className="text-xs text-muted uppercase">{bt.requestedRefunds}</div>
              <div className="mt-1 text-2xl font-bold">
                {requestedRefundKpiCount !== null ? requestedRefundKpiCount : "—"}
              </div>
            </Card>
          </div>

          <div className="flex flex-wrap gap-2">
            {OVERVIEW_SUBTABS.map((tab) => (
              <Button
                key={tab.key}
                type="button"
                variant={section === tab.key ? "default" : "secondary"}
                onClick={() => setSection(tab.key)}
              >
                {lang === "te" ? tab.teLabel : tab.label}
              </Button>
            ))}
          </div>

          {initialLoading ? (
            <LoadingState message={getCoreText(lang, "loadingDefault")} />
          ) : section === "charges" ? (
            <Card className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex-1 min-w-[220px]">
                  <label htmlFor="bill-charge-search" className="sr-only">
                    Search billing charges
                  </label>
                  <SearchInput
                    id="bill-charge-search"
                    name="chargeSearch"
                    value={chargeSearch}
                    onChange={setChargeSearch}
                    placeholder={bt.searchChargesPlaceholder}
                    ariaLabel="Search billing charges"
                  />
                </div>
                <div className="flex items-center gap-2">
                  {refreshingCharges && (
                    <span role="status" className="text-xs text-muted">
                      Refreshing...
                    </span>
                  )}
                  <label htmlFor="charge-status-filter" className="text-xs text-muted">
                    {bt.statusLabel}
                  </label>
                  <select
                    id="charge-status-filter"
                    name="chargeStatusFilter"
                    value={chargeStatusFilter}
                    onChange={(e) => setChargeStatusFilter(e.target.value)}
                    className={SELECT_CLASS}
                  >
                    <option value="" className="bg-canvas text-ink">
                      {bt.allStatuses}
                    </option>
                    <option value="pending" className="bg-canvas text-ink">
                      pending
                    </option>
                    <option value="invoiced" className="bg-canvas text-ink">
                      invoiced
                    </option>
                    <option value="reversed" className="bg-canvas text-ink">
                      reversed
                    </option>
                    <option value="on_hold_tariff" className="bg-canvas text-ink">
                      on_hold_tariff
                    </option>
                  </select>
                </div>
              </div>

              {charges.length === 0 ? (
                <EmptyState
                  title="No billing charges found"
                  description="Create a manual charge or consume billing.charge_requested.v1 outbox events."
                />
              ) : (
                <DataTable
                  columns={[
                    {
                      key: "charge_key",
                      header: "Charge Key",
                      render: (r) => (
                        <div>
                          <div className="font-mono text-xs font-medium">{r.charge_key}</div>
                          <div className="text-xs text-muted">{r.source_module}</div>
                        </div>
                      ),
                    },
                    {
                      key: "service_code",
                      header: "Service",
                      render: (r) => (
                        <div>
                          <div className="font-medium">{r.service_code}</div>
                          <div className="text-xs text-muted">{r.description}</div>
                        </div>
                      ),
                    },
                    {
                      key: "patient",
                      header: "Patient Ref",
                      render: (r) => (
                        <span className="font-mono text-xs">
                          {r.uhid_label || `${r.patient_id.slice(0, 8)}…`}
                        </span>
                      ),
                    },
                    {
                      key: "unit_price",
                      header: "Tariff (INR)",
                      render: (r) => <CurrencyDisplay amount={r.unit_price} />,
                    },
                    {
                      key: "net_amount",
                      header: "Net (INR)",
                      render: (r) => <CurrencyDisplay amount={r.net_amount} />,
                    },
                    {
                      key: "status",
                      header: "Status",
                      render: (r) => (
                        <StatusBadge
                          label={r.status}
                          tone={chargeStatusTone(r.status)}
                        />
                      ),
                    },
                  ]}
                  rows={charges}
                  rowKey={(r) => r.id}
                />
              )}
            </Card>
          ) : section === "create-charge" ? (
            <Card className="space-y-4">
              <div>
                <h3 className="text-base font-semibold">Manual Billing Charge Request</h3>
                <p className="text-xs text-muted">
                  Unit prices resolve strictly on the server from active FR-ADM INR tariffs
                  (explicit 0.00 free service permitted; missing tariff rejects 422).
                </p>
              </div>
              <form className="grid gap-4 md:grid-cols-2" onSubmit={handleCreateCharge}>
                <FormField label="Patient UUID" id="bill-patient-id" required>
                  <input
                    id="bill-patient-id"
                    name="patient_id"
                    value={patientId}
                    onChange={(e) => setPatientId(e.target.value)}
                    placeholder="e.g. 7f6b19a1-3f93-4a91-b36c-7f10a913b202"
                    className={INPUT_CLASS}
                    required
                  />
                </FormField>

                <FormField label="Source Module" id="bill-source-module" required>
                  <input
                    id="bill-source-module"
                    name="source_module"
                    value={sourceModule}
                    readOnly
                    className={INPUT_CLASS}
                    required
                  />
                </FormField>

                <FormField label="Source Record UUID" id="bill-source-record-id" required>
                  <input
                    id="bill-source-record-id"
                    name="source_record_id"
                    value={sourceRecordId}
                    onChange={(e) => setSourceRecordId(e.target.value)}
                    placeholder="Encounter, dispense, or order UUID"
                    className={INPUT_CLASS}
                    required
                  />
                </FormField>

                <FormField
                  label="Canonical charge_key"
                  id="bill-charge-key"
                  help="Lowercase 1..80 matching ^[a-z0-9][a-z0-9._:-]*$ (no default)."
                  required
                >
                  <input
                    id="bill-charge-key"
                    name="charge_key"
                    value={chargeKey}
                    onChange={(e) => setChargeKey(e.target.value)}
                    placeholder="e.g. opd-consult or reg-card"
                    className={`${INPUT_CLASS} font-mono`}
                    required
                  />
                </FormField>

                <FormField label="Service Code" id="bill-service-code" required>
                  {services.length > 0 ? (
                    <select
                      id="bill-service-code"
                      name="service_code"
                      value={serviceCode}
                      onChange={(e) => setServiceCode(e.target.value)}
                      className={`w-full ${SELECT_CLASS}`}
                      required
                    >
                      {services.map((s) => (
                        <option
                          key={s.id}
                          value={s.service_code}
                          className="bg-canvas text-ink"
                        >
                          {s.service_code} — {s.name}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      id="bill-service-code"
                      name="service_code"
                      value={serviceCode}
                      onChange={(e) => setServiceCode(e.target.value)}
                      placeholder="CONS-OPD-GEN"
                      className={INPUT_CLASS}
                      required
                    />
                  )}
                </FormField>

                <FormField label="Quantity" id="bill-quantity" required>
                  <input
                    id="bill-quantity"
                    name="quantity"
                    value={quantity}
                    onChange={(e) => setQuantity(e.target.value)}
                    className={INPUT_CLASS}
                    required
                  />
                </FormField>

                <p className="text-sm text-muted">Approved packages and concessions appear during invoice pricing review.</p>

                <FormField label="Idempotency-Key" id="bill-idem-key" required>
                  <input
                    id="bill-idem-key"
                    name="idempotency_key"
                    value={chargeIdemKey}
                    onChange={(e) => setChargeIdemKey(e.target.value)}
                    className={`${INPUT_CLASS} font-mono`}
                    required
                  />
                </FormField>

                <div className="md:col-span-2">
                  <FormField label="Description" id="bill-description">
                    <input
                      id="bill-description"
                      name="description"
                      value={description}
                      onChange={(e) => setDescription(e.target.value)}
                      placeholder="Optional line description"
                      className={INPUT_CLASS}
                    />
                  </FormField>
                </div>

                <div className="md:col-span-2 flex justify-end gap-2">
                  <Button type="submit" disabled={submittingCharge}>
                    {submittingCharge ? "Posting charge..." : "Create Billing Charge"}
                  </Button>
                </div>
              </form>
            </Card>
          ) : (
            <Card className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h3 className="text-base font-semibold">
                    Rejected Integration Reconciliation Queue
                  </h3>
                  <p className="text-xs text-muted">
                    Failed events preserved cleanly without partial charges. Configure missing
                    tariffs or specify an override service code, then replay.
                  </p>
                </div>
                <div className="flex items-center gap-2 min-w-[220px]">
                  {refreshingRejected && (
                    <span role="status" className="text-xs text-muted">
                      Refreshing...
                    </span>
                  )}
                  <label htmlFor="bill-recon-search" className="sr-only">
                    Filter reconciliation by source module
                  </label>
                  <SearchInput
                    id="bill-recon-search"
                    name="reconcileFilter"
                    value={reconcileFilter}
                    onChange={setReconcileFilter}
                    placeholder="Filter source_module (e.g. FR-PAT)..."
                    ariaLabel="Filter reconciliation by source module"
                  />
                </div>
              </div>

              {rejectedItems.length === 0 ? (
                <EmptyState
                  title="No rejected inbox events"
                  description="All billing integration events have been processed cleanly."
                />
              ) : (
                <DataTable
                  columns={[
                    {
                      key: "reason",
                      header: "Failure Reason",
                      render: (r) => (
                        <div className="space-y-1">
                          <StatusBadge label={r.reason_code || "REJECTED"} tone="error" />
                          <div className="text-xs text-muted">{r.failure_reason}</div>
                        </div>
                      ),
                    },
                    {
                      key: "event",
                      header: "Event / Failed Service",
                      render: (r) => {
                        const failedSvc =
                          typeof r.payload?.service_code === "string"
                            ? r.payload.service_code
                            : "unknown";
                        const failedKey =
                          typeof r.payload?.charge_key === "string"
                            ? r.payload.charge_key
                            : "";
                        return (
                          <div>
                            <div className="font-mono text-xs font-medium">
                              {failedSvc}
                              {failedKey ? ` • ${failedKey}` : ""}
                            </div>
                            <div className="text-xs text-muted">
                              {r.event_id.slice(0, 8)}… • {r.consumer_name} • attempts:{" "}
                              {r.attempt_count}
                            </div>
                          </div>
                        );
                      },
                    },
                    {
                      key: "override",
                      header: "Override Service Code",
                      render: (r) => (
                        <div className="space-y-1">
                          <input
                            id={`bill-override-${r.inbox_id}`}
                            name={`override_service_code_${r.inbox_id}`}
                            list={`override-services-${r.inbox_id}`}
                            aria-label={`Override service code for ${r.inbox_id}`}
                            value={overrideServiceMap[r.inbox_id] ?? ""}
                            onChange={(e) =>
                              setOverrideServiceMap((prev) => ({
                                ...prev,
                                [r.inbox_id]: e.target.value,
                              }))
                            }
                            placeholder="Optional e.g. CONS-OPD-GEN"
                            className="w-52 rounded-lg border border-line bg-canvas px-2.5 py-1.5 text-xs font-mono text-ink"
                          />
                          {services.length > 0 && (
                            <datalist id={`override-services-${r.inbox_id}`}>
                              {services.map((s) => (
                                <option key={s.id} value={s.service_code}>
                                  {s.name}
                                </option>
                              ))}
                            </datalist>
                          )}
                        </div>
                      ),
                    },
                    {
                      key: "action",
                      header: "Replay",
                      render: (r) =>
                        r.status && r.status !== "rejected" ? (
                          <StatusBadge label="Resolved" tone="ok" />
                        ) : (
                          <Button
                            type="button"
                            disabled={replayingId === r.inbox_id}
                            onClick={() => void handleReplayInbox(r)}
                          >
                            {replayingId === r.inbox_id ? "Replaying..." : "Replay"}
                          </Button>
                        ),
                    },
                  ]}
                  rows={rejectedItems}
                  rowKey={(r) => r.inbox_id}
                />
              )}
            </Card>
          )}
        </div>
      )}

      {activeTab === "Invoices" && (
        <div className="space-y-5">
          <CashDesk />
          <BillingControls />
          <TaxReview />
          <ClinicalImport refresh={reloadAllBilling} />
          {initialLoading ? (
            <LoadingState message="Loading draft invoices and pending charges..." />
          ) : (
            <>
              <Card className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h3 className="text-base font-semibold">Draft Invoice Assembly</h3>
                    <p className="text-xs text-muted">
                      Select one or more pending charges for a single patient to allocate an
                      INV sequence draft invoice.
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <input className={SELECT_CLASS} placeholder="Reason for combining episodes" maxLength={300}
                      value={draftReason} onChange={e => setDraftReason(e.target.value)} />
                    <label htmlFor="draft-inv-type" className="text-xs text-muted">
                      Invoice Type
                    </label>
                    <select
                      id="draft-inv-type"
                      name="invoice_type"
                      value={invoiceType}
                      onChange={(e) => setInvoiceType(e.target.value as BillingInvoiceType)}
                      className={SELECT_CLASS}
                    >
                      <option value="OPD" className="bg-canvas text-ink">
                        OPD
                      </option>
                      <option value="IPD">IPD / Inpatient</option>
                      <option value="ER">ER / Emergency</option>
                      <option value="OTHER" className="bg-canvas text-ink">
                        OTHER
                      </option>
                    </select>
                    <Button
                      type="button"
                      disabled={selectedCharges.length === 0 || creatingInvoice}
                      onClick={() => void handleAssembleDraftInvoice()}
                    >
                      {creatingInvoice
                        ? "Assembling..."
                        : `Assemble Draft Invoice (${selectedCharges.length})`}
                    </Button>
                  </div>
                </div>

                {(new Set(selectedCharges.map(c => c.encounter_id).filter(Boolean)).size > 1 ||
                  new Set(selectedCharges.map(c => c.admission_id).filter(Boolean)).size > 1) && (
                  <details className="rounded border p-3 text-sm">
                    <summary>Multiple episodes selected · approved consolidation required</summary>
                    <p>Use the consolidations group and key {[...selectedCharges.map(c => c.id)].sort()[0]}.
                      Include the authorized from and until dates with these values.</p>
                    <pre className="overflow-auto whitespace-pre-wrap break-all">{JSON.stringify({
                      patient: selectedPatientId,
                      charges: Object.fromEntries(selectedCharges.map(c => [c.id, {
                        encounter: c.encounter_id ?? null, admission: c.admission_id ?? null,
                        payer: c.payer_category, currency: c.currency,
                      }])),
                    }, null, 2)}</pre>
                  </details>
                )}
                {pendingAssemblyCharges.length === 0 ? (
                  <EmptyState
                    title="No pending charges available"
                    description="All posted charges are already invoiced or reversed."
                  />
                ) : (
                  <DataTable
                    columns={[
                      {
                        key: "select",
                        header: "Select",
                        render: (c) => (
                          <input
                            id={`bill-select-charge-${c.id}`}
                            name="selected_charge_ids"
                            type="checkbox"
                            aria-label={`Select charge ${c.charge_key}`}
                            checked={selectedChargeIds.includes(c.id)}
                            onChange={() => toggleChargeSelection(c)}
                          />
                        ),
                      },
                      {
                        key: "charge_key",
                        header: "Charge Key",
                        render: (c) => <span className="font-mono text-xs">{c.charge_key}</span>,
                      },
                      {
                        key: "service",
                        header: "Service",
                        render: (c) => `${c.service_code} — ${c.description}`,
                      },
                      {
                        key: "patient",
                        header: "Patient UUID",
                        render: (c) => (
                          <span className="font-mono text-xs">{c.patient_id.slice(0, 8)}…</span>
                        ),
                      },
                      {
                        key: "net",
                        header: "Net (INR)",
                        render: (c) => <CurrencyDisplay amount={c.net_amount} />,
                      },
                    ]}
                    rows={pendingAssemblyCharges}
                    rowKey={(c) => c.id}
                  />
                )}
              </Card>

              <Card className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <h3 className="text-base font-semibold">Invoices</h3>
                  <div className="flex items-center gap-2">
                    {refreshingInvoices && (
                      <span role="status" className="text-xs text-muted">
                        Refreshing...
                      </span>
                    )}
                    <label htmlFor="invoice-status-filter" className="text-xs text-muted">
                      Status
                    </label>
                    <select
                      id="invoice-status-filter"
                      name="invoiceStatusFilter"
                      aria-label="Filter invoices by status"
                      value={invoiceStatusFilter}
                      onChange={(e) => setInvoiceStatusFilter(e.target.value)}
                      className={SELECT_CLASS}
                    >
                      <option value="" className="bg-canvas text-ink">
                        All statuses
                      </option>
                      <option value="draft" className="bg-canvas text-ink">
                        draft
                      </option>
                      <option value="final" className="bg-canvas text-ink">
                        final
                      </option>
                      <option value="part_paid" className="bg-canvas text-ink">
                        part_paid
                      </option>
                      <option value="paid" className="bg-canvas text-ink">
                        paid
                      </option>
                      <option value="cancelled" className="bg-canvas text-ink">
                        cancelled
                      </option>
                    </select>
                  </div>
                </div>

                {invoices.length === 0 ? (
                  <EmptyState
                    title="No invoices found"
                    description="Select pending charges above to create your first draft invoice."
                  />
                ) : (
                  <DataTable
                    columns={[
                      {
                        key: "number",
                        header: "Invoice #",
                        render: (inv) => (
                          <button
                            type="button"
                            className="font-mono font-semibold text-primary underline"
                            onClick={() => void handleInspectInvoice(inv.id)}
                          >
                            {inv.invoice_number}
                          </button>
                        ),
                      },
                      {
                        key: "type",
                        header: "Type",
                        render: (inv) => inv.invoice_type,
                      },
                      {
                        key: "billing_date",
                        header: "Billing Date",
                        render: (inv) => inv.billing_date ?? "—",
                      },
                      {
                        key: "net",
                        header: "Net Amount",
                        render: (inv) => <CurrencyDisplay amount={inv.net_amount} />,
                      },
                      {
                        key: "balance",
                        header: "Balance Due",
                        render: (inv) => <CurrencyDisplay amount={inv.balance_due} />,
                      },
                      {
                        key: "status",
                        header: "Status",
                        render: (inv) => (
                          <StatusBadge
                            label={inv.status}
                            tone={invoiceStatusTone(inv.status)}
                          />
                        ),
                      },
                    ]}
                    rows={invoices}
                    rowKey={(inv) => inv.id}
                  />
                )}
              </Card>

              {selectedInvoice && (
                <Card className="space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h4 className="text-base font-semibold">
                      Invoice Details: {selectedInvoice.invoice_number}
                    </h4>
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge
                        label={selectedInvoice.status}
                        tone={invoiceStatusTone(selectedInvoice.status)}
                      />
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={downloadingPdfId === selectedInvoice.id}
                        onClick={() => void handleDownloadInvoicePdf(selectedInvoice)}
                      >
                        {downloadingPdfId === selectedInvoice.id
                          ? "Generating PDF..."
                          : "Download PDF"}
                      </Button>
                      {selectedInvoice.settlement?.reconciled !== false && isInvoicePayable(selectedInvoice.status, selectedInvoice.balance_due) && (
                        <Button
                          type="button"
                          onClick={() => openPaymentModal(selectedInvoice)}
                        >
                          Record Payment
                        </Button>
                      )}
                      {selectedInvoice.status === "draft" && (
                        <>
                          <Button
                            type="button"
                            disabled={
                              appending || !selectedInvoice.pricing?.ready ||
                              finalizingInvoiceId === selectedInvoice.id ||
                              cancellingInvoiceId === selectedInvoice.id
                            }
                            onClick={() => setPendingFinalizeInvoice(selectedInvoice)}
                          >
                            {finalizingInvoiceId === selectedInvoice.id
                              ? "Finalizing..."
                              : "Finalize Invoice"}
                          </Button>
                          <Button
                            type="button"
                            variant="danger"
                            disabled={
                              cancellingInvoiceId === selectedInvoice.id ||
                              finalizingInvoiceId === selectedInvoice.id
                            }
                            onClick={() => {
                              setPendingCancelInvoice(selectedInvoice);
                              setCancelReasonInput("");
                              setCancelReasonError(null);
                            }}
                          >
                            {cancellingInvoiceId === selectedInvoice.id
                              ? "Cancelling..."
                              : "Cancel Draft"}
                          </Button>
                        </>
                      )}
                    </div>
                  </div>
                  {selectedInvoice.status === "draft" && (
                    <form key={selectedInvoice.id} className="space-y-2 rounded border p-3"
                      onSubmit={event => void appendToDraft(event, selectedInvoice)}>
                      <Button type="button" disabled={appending} onClick={() => void loadCandidates(selectedInvoice.id, 0)}>
                        View patient charges and eligibility
                      </Button>
                      {options?.invoice === selectedInvoice.id && <>
                        {options.rows.map(c => <p key={c.id} className="text-sm">{c.description} / {c.episode} / {c.performed} / {c.currency} {c.amount} / {c.reason || "Eligible"}</p>)}
                        {options.offset > 0 && <Button type="button" onClick={() => void loadCandidates(selectedInvoice.id, options.offset-50)}>Previous charges</Button>}
                        {options.rows.length === 50 && <Button type="button" onClick={() => void loadCandidates(selectedInvoice.id, options.offset+50)}>Next charges</Button>}
                      </>}
                      <select name="charge" required defaultValue="" className="block w-full rounded border p-2">
                        <option value="">Select a draft change</option>
                        {options?.invoice === selectedInvoice.id && options.rows.filter(c => !c.reason).map(c =>
                          <option key={c.id} value={c.id}>Add {c.description} / {c.amount} / {c.episode}</option>)}
                        {selectedInvoice.items?.filter(i => i.is_active !== false).map(i =>
                          <option key={i.id} value={"release/"+i.id}>Release line {i.line_number} / {i.description}</option>)}
                      </select>
                      <input required name="reason" maxLength={300} placeholder="Reason for draft change" className={SELECT_CLASS}/>
                      <p className="text-sm">Released charges need new authorization before rebilling. Combining episodes requires approval for the updated selection.</p>
                      <Button type="submit" disabled={appending || !!finalizingInvoiceId || !!cancellingInvoiceId}>
                        {appending ? "Updating..." : "Apply draft change"}
                      </Button>
                    </form>
                  )}
                  <div className="flex flex-wrap gap-6 text-sm">
                    <div>
                      Gross: <CurrencyDisplay amount={selectedInvoice.gross_amount} />
                    </div>
                    <div>
                      Discount: <CurrencyDisplay amount={selectedInvoice.discount_amount} />
                    </div>
                    <div>
                      Tax: <CurrencyDisplay amount={selectedInvoice.tax_amount} />
                    </div>
                    <div>
                      Net: <CurrencyDisplay amount={selectedInvoice.net_amount} />
                    </div>
                    <div>
                      Balance Due: <CurrencyDisplay amount={selectedInvoice.balance_due} />
                    </div>
                  </div>
                  {(selectedInvoice.status === "final" ||
                    selectedInvoice.status === "part_paid" ||
                    selectedInvoice.status === "paid" ||
                    selectedInvoice.status === "adjusted") && (
                    <p className="text-xs text-muted">
                      Finalized invoice values are locked and immutable. Adjustments or post-finalization cancellations require the approved credit-note / refund workflow.
                    </p>
                  )}
                  {(selectedInvoice.status === "final" ||
                    selectedInvoice.status === "part_paid" ||
                    selectedInvoice.status === "paid" ||
                    selectedInvoice.status === "adjusted") && (
                    <div className="rounded-lg border border-line bg-canvas p-3 text-sm">
                      <div className="flex flex-wrap items-center gap-2">
                        <strong>Finance GL handoff</strong>
                        {financeHandoffLoading ? (
                          <span className="text-muted">Checking status…</span>
                        ) : financeHandoff ? (
                          <StatusBadge
                            label={financeHandoff.state.replaceAll("_", " ")}
                            tone={financeHandoff.finance_acknowledged ? "ok" : "warn"}
                          />
                        ) : (
                          <StatusBadge label="status unavailable" tone="warn" />
                        )}
                      </div>
                      <p className="mt-1 text-xs text-muted">
                        {financeHandoff?.message ??
                          "Finance acknowledgement is not inferred from invoice finalization."}
                      </p>
                      {financeHandoff?.ledger_match && (
                        <p>Finance reconciliation / {financeHandoff.ledger_match.replaceAll("_", " ")}</p>
                      )}
                      {financeHandoff?.balance_review_required && (
                        <p>Review approved balance entries separately with Finance.</p>
                      )}
                      <Button type="button" variant="secondary" disabled={financeHandoffLoading}
                        onClick={() => void refreshFinanceHandoff(selectedInvoice.id)}>Refresh Finance status</Button>
                      {financeHandoff?.event && (
                        <p className="mt-1 break-all font-mono text-xs text-muted">
                          {financeHandoff.event.event_type} · v{financeHandoff.event.schema_version} · {financeHandoff.event.event_id}
                        </p>
                      )}
                    </div>
                  )}
                  {selectedInvoice.status === "cancelled" && (
                    <p className="text-xs text-muted">
                      Cancelled draft invoice{selectedInvoice.cancel_reason ? ` — Reason: ${selectedInvoice.cancel_reason}` : ""}. Linked charges were released for re-billing.
                    </p>
                  )}
                  {selectedInvoice.status === "draft" && (
                    <section aria-label="Invoice pricing" className="space-y-2 text-sm">
                      {selectedInvoice.pricing?.ready && selectedInvoice.pricing.net && selectedInvoice.pricing.tax ? (
                        <p>Calculated tax <CurrencyDisplay amount={selectedInvoice.pricing.tax} /> /
                          Total on finalization <CurrencyDisplay amount={selectedInvoice.pricing.net} /></p>
                      ) : (
                        <p role="alert">{selectedInvoice.pricing?.message ?? "Pricing review required."} Draft amounts are provisional.</p>
                      )}
                      <Button type="button" variant="secondary" onClick={() => void handleInspectInvoice(selectedInvoice.id)}>
                        Refresh pricing
                      </Button>
                    </section>
                  )}
                  {selectedInvoice.corrections?.map(link => (
                    <button key={link.invoice_id} type="button" className="block underline"
                      onClick={() => void handleInspectInvoice(link.invoice_id)}>
                      Related invoice {link.number} ({link.status})
                    </button>
                  ))}
                  {selectedInvoice.pricing?.breakdown?.map(part => (
                    <p key={JSON.stringify(part)}>{part.component} / {part.rate}% / {part.treatment} / {part.amount}</p>
                  ))}
                  <ReleasesPanel key={"release-" + selectedInvoice.id} invoice={selectedInvoice}
                    refresh={() => handleInspectInvoice(selectedInvoice.id)} />
                  {Object.entries(selectedInvoice.pricing?.packages ?? {}).map(([ref, item]) =>
                    <p key={ref}>{item.replacement ? "Replacement package" : item.split ? "Package share" : "Package"} {ref} / Actual charges {item.actual} / Package price {item.price} / Difference {item.difference}</p>)}
                  {selectedInvoice.settlement && <p>Patient due {selectedInvoice.settlement.patient_due ?? "Under review"} / Approved payer due {selectedInvoice.settlement.payer_due}</p>}
                  {selectedInvoice.settlement?.claims?.map(c => <article key={c.claim} className="rounded border p-3 text-sm">
                    <strong>{c.payer} / {c.reference} / Claim {c.claim} / {c.status}</strong>
                    <p>Eligibility {c.eligibility ?? "unverified"} / Preauthorization {c.authorization ?? "unavailable"} {c.preapproved}</p>
                    <p className="break-all">Claim {c.id} / version {c.version} / Invoice {selectedInvoice.id}</p>
                    {c.settlement && <p className="break-all">{c.source} settlement {c.settlement} / Journal {c.journal ?? "Pending"} / Offset {c.offset ?? "None"}</p>}
                    <p>Claimed {c.claimed} / Approved {c.approved} / Patient contribution {c.contribution} / Disallowed {c.disallowed}</p>
                    <p>Settled {c.settled} / Payer receivable {c.receivable}</p>
                  </article>)}
                  <EpisodeSummary key={"episode-" + selectedInvoice.id} invoice={selectedInvoice} open={async id => {
                    await reloadAllBilling();
                    await handleInspectInvoice(id);
                  }}/>
                  <InvoiceReviews key={selectedInvoice.id} invoice={selectedInvoice} refresh={async () => {
                    await handleInspectInvoice(selectedInvoice.id);
                    await reloadAllBilling();
                  }} />
                  {selectedInvoice.settlement && (
                    <BalanceRegister invoiceId={selectedInvoice.id} key={selectedInvoice.id} refresh={async () => {
                      await handleInspectInvoice(selectedInvoice.id);
                      await reloadAllBilling();
                    }} />
                  )}
                  {selectedInvoice.settlement && (
                    <section aria-label="Payment reconciliation" className="space-y-2 text-sm">
                      <p>Advance applied {selectedInvoice.settlement.advance} / Credits {selectedInvoice.settlement.credit} / Debits {selectedInvoice.settlement.debit}</p>
                      <p>Collected <CurrencyDisplay amount={selectedInvoice.settlement.collected} /> /
                        Refunded <CurrencyDisplay amount={selectedInvoice.settlement.refunded} /> /
                        Net paid <CurrencyDisplay amount={selectedInvoice.settlement.paid} /> /
                        Insurance and scheme credits <CurrencyDisplay amount={selectedInvoice.settlement.payer_credit} /></p>
                      {!selectedInvoice.settlement.reconciled && (
                        <p role="alert">Payment history shows <CurrencyDisplay amount={selectedInvoice.settlement.outstanding} /> outstanding. Reconcile the balance before collecting payment.</p>
                      )}
                    </section>
                  )}
                  {selectedInvoice.items && selectedInvoice.items.length > 0 && (
                    <DataTable
                      columns={[
                        {
                          key: "line",
                          header: "#",
                          render: (it) => it.line_number,
                        },
                        {
                          key: "service",
                          header: "Service",
                          render: (it) => `${it.service_code} — ${it.description}`,
                        },
                        {
                          key: "pricing",
                          header: "Payer / tax treatment",
                          render: (it) => {
                            const line = selectedInvoice.pricing?.lines?.[it.id];
                            if (!line) return "Unavailable";
                            const allocation = line.allocation;
                            return <div>
                              <div>{line.payer} / {line.treatment} / {line.basis} / {line.tax}</div>
                              {line.reverse_tax && line.reverse_tax !== "0.00" && <div>Reverse charge {line.reverse_tax}</div>}
                              {line.withheld && line.withheld !== "0.00" && <div>Calculated withholding {line.withheld} / Payable {line.payable}</div>}
                              {allocation && <div>
                                {allocation.kind} {allocation.package_id} {allocation.version} ({allocation.reference})
                                {" "}Discount <CurrencyDisplay amount={line.discount} />
                              </div>}
                              <div>Calculated net <CurrencyDisplay amount={line.net} /></div>
                            </div>;
                          },
                        },
                        {
                          key: "qty",
                          header: "Qty",
                          render: (it) => it.quantity,
                        },
                        {
                          key: "unit",
                          header: "Tariff",
                          render: (it) => <CurrencyDisplay amount={it.unit_price} />,
                        },
                        {
                          key: "net",
                          header: "Line Net",
                          render: (it) => <CurrencyDisplay amount={it.net_amount} />,
                        },
                      ]}
                      rows={selectedInvoice.items.filter(item => item.is_active !== false || selectedInvoice.status === "cancelled")}
                      rowKey={(it) => it.id}
                    />
                  )}
                  {(selectedInvoice.status === "final" ||
                    selectedInvoice.status === "part_paid" ||
                    selectedInvoice.status === "paid" ||
                    selectedInvoice.status === "adjusted" ||
                    invoicePayments.length > 0) && (
                    <div className="space-y-2 border-t border-line pt-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h5 className="text-sm font-semibold text-ink">
                          Payment History &amp; Receipts
                        </h5>
                        {loadingInvoicePayments && (
                          <span className="text-xs text-muted">Loading receipts...</span>
                        )}
                      </div>
                      <PaymentHistoryTable
                        payments={invoicePayments}
                        downloadingReceiptId={downloadingReceiptId}
                        onDownloadReceipt={(p) => void handleDownloadReceiptPdf(p)}
                        renderExtraActions={(p) =>
                          isPaymentRefundable(p) ? (
                            <Button
                              type="button"
                              variant="secondary"
                              onClick={() => openRefundModal(p)}
                            >
                              Request Refund
                            </Button>
                          ) : null
                        }
                        includeInvoiceColumn={false}
                        includePatientColumn={false}
                        emptyTitle="No payments recorded yet"
                        emptyDescription="Use Record Payment to collect Cash, Card, or UPI against this invoice."
                      />
                    </div>
                  )}
                </Card>
              )}
            </>
          )}
        </div>
      )}

      {activeTab === "Payments" && (
        <div className="space-y-4">
          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold text-ink">
                Today&apos;s Collections (IST)
              </h3>
              <Button
                type="button"
                variant="secondary"
                disabled={refreshingPayments}
                onClick={() =>
                  void Promise.all([
                    fetchPaymentsData(debouncedPaymentSearch, paymentMethodFilter),
                    fetchInvoicesTable(invoiceStatusFilter),
                  ])
                }
              >
                {refreshingPayments ? "Refreshing..." : "Refresh Payments"}
              </Button>
            </div>
            <PaymentCollectionsSummaryGrid
              summary={paymentsSummary}
              loading={refreshingPayments && paymentsSummary === null}
            />
          </Card>

          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-base font-semibold text-ink">
                  Payable Finalized Invoices
                </h3>
                <p className="text-xs text-muted">
                  Only finalized or part-paid invoices with positive balance due are eligible for payment collection.
                </p>
              </div>
            </div>
            {invoices.filter((inv) => isInvoicePayable(inv.status, inv.balance_due)).length ===
            0 ? (
              <EmptyState
                title="No payable finalized invoices"
                description="Finalize a draft invoice in the Invoices tab to collect payment here."
              />
            ) : (
              <DataTable
                columns={[
                  {
                    key: "invoice_number",
                    header: "Invoice #",
                    render: (inv) => (
                      <span className="font-mono text-xs font-semibold text-ink">
                        {inv.invoice_number}
                      </span>
                    ),
                  },
                  {
                    key: "net",
                    header: "Net Amount",
                    render: (inv) => <CurrencyDisplay amount={inv.net_amount} />,
                  },
                  {
                    key: "balance",
                    header: "Balance Due",
                    render: (inv) => <CurrencyDisplay amount={inv.balance_due} />,
                  },
                  {
                    key: "status",
                    header: "Status",
                    render: (inv) => (
                      <StatusBadge
                        label={inv.status}
                        tone={invoiceStatusTone(inv.status)}
                      />
                    ),
                  },
                  {
                    key: "collect",
                    header: "Action",
                    render: (inv) => (
                      <Button
                        type="button"
                        onClick={() => openPaymentModal(inv)}
                      >
                        Record Payment
                      </Button>
                    ),
                  },
                ]}
                rows={invoices.filter((inv) =>
                  isInvoicePayable(inv.status, inv.balance_due),
                )}
                rowKey={(inv) => inv.id}
              />
            )}
          </Card>

          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold text-ink">
                Recorded Payments &amp; Receipts
              </h3>
              <div className="flex flex-wrap items-center gap-2">
                <SearchInput
                  id="billing-payments-search"
                  value={paymentSearch}
                  onChange={setPaymentSearch}
                  placeholder="Search receipt #, payment #, invoice #..."
                  ariaLabel="Search payments"
                />
                <select
                  id="billing-payment-method-filter"
                  name="paymentMethodFilter"
                  aria-label="Filter payments by method"
                  value={paymentMethodFilter}
                  onChange={(e) => setPaymentMethodFilter(e.target.value)}
                  className={PAYMENT_SELECT_CLASS}
                >
                  <option value="">All methods</option>
                  <option value="cash">Cash</option>
                  <option value="card">Card</option>
                  <option value="bank_transfer">Bank transfer</option>
                  <option value="cheque">Cheque</option>
                  <option value="upi">UPI</option>
                </select>
              </div>
            </div>
            <PaymentHistoryTable
              payments={payments}
              downloadingReceiptId={downloadingReceiptId}
              onDownloadReceipt={(p) => void handleDownloadReceiptPdf(p)}
              renderExtraActions={(p) =>
                isPaymentRefundable(p) ? (
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => openRefundModal(p)}
                  >
                    Request Refund
                  </Button>
                ) : null
              }
              emptyTitle="No payments posted yet"
              emptyDescription="Recorded receipts will appear here immediately with downloadable PDF receipts."
            />
          </Card>
        </div>
      )}

      {activeTab === "Refunds" && (
        <div className="space-y-4">
          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-lg font-semibold text-ink">
                  Refund Requests &amp; Completions (FR-PAY)
                </h2>
                <p className="text-xs text-muted">
                  Billing Executives request refunds and record authorized manual completion after independent Finance approval. Credit-note adjustments remain planned for subsequent phases.
                </p>
              </div>
              <Button
                type="button"
                variant="secondary"
                disabled={refreshingRefunds}
                onClick={() =>
                  void fetchRefundsData(debouncedRefundSearch, refundStatusFilter)
                }
              >
                {refreshingRefunds ? "Refreshing..." : "Refresh Refunds"}
              </Button>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <SearchInput
                id="billing-refunds-search"
                value={refundSearch}
                onChange={setRefundSearch}
                placeholder="Search refund #, payment #, invoice #, reason..."
                ariaLabel="Search refunds"
              />
              <select
                id="billing-refund-status-filter"
                name="refundStatusFilter"
                aria-label="Filter refunds by status"
                value={refundStatusFilter}
                onChange={(e) => setRefundStatusFilter(e.target.value)}
                className={PAYMENT_SELECT_CLASS}
              >
                <option value="">All statuses</option>
                <option value="requested">Requested (Pending Finance)</option>
                <option value="approved">Approved (Ready to Complete)</option>
                <option value="completed">Completed</option>
                <option value="rejected">Rejected</option>
              </select>
            </div>

            <RefundHistoryTable
              refunds={refunds}
              downloadingRefundId={downloadingRefundId}
              onDownloadAcknowledgement={(r) => void handleDownloadRefundPdf(r)}
              renderActions={(r) =>
                r.status === "approved" ? (
                  <Button
                    type="button"
                    onClick={() => openCompleteRefundModal(r)}
                  >
                    Record Completion
                  </Button>
                ) : null
              }
              emptyTitle="No refunds recorded yet"
              emptyDescription="Request a refund from any eligible completed payment in Invoices or Payments."
            />
          </Card>
        </div>
      )}

      <ConfirmDialog
        open={pendingFinalizeInvoice !== null}
        title={
          pendingFinalizeInvoice
            ? `Finalize ${pendingFinalizeInvoice.invoice_number}?`
            : "Finalize Invoice"
        }
        message={
          pendingFinalizeInvoice
            ? `Finalizing locks financial amounts (Net INR ${pendingFinalizeInvoice.pricing?.net ?? pendingFinalizeInvoice.net_amount}) permanently. This action cannot be undone without a credit note.`
            : ""
        }
        confirmLabel={
          finalizingInvoiceId ? "Finalizing..." : "Confirm Finalize"
        }
        onConfirm={() => void handleConfirmFinalizeInvoice()}
        onCancel={() => {
          if (!finalizingInvoiceId) setPendingFinalizeInvoice(null);
        }}
      />

      {pendingPaymentInvoice && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="record-payment-dialog-title"
          className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4"
        >
          <Card className="max-w-lg w-full space-y-4">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h2 id="record-payment-dialog-title" className="text-lg font-semibold text-ink">
                  Record Payment — {pendingPaymentInvoice.invoice_number}
                </h2>
                <p className="text-sm text-muted">
                  Net: <CurrencyDisplay amount={pendingPaymentInvoice.net_amount} /> •
                  Outstanding: <CurrencyDisplay amount={pendingPaymentInvoice.balance_due} />
                </p>
              </div>
              <StatusBadge
                label={pendingPaymentInvoice.status}
                tone={invoiceStatusTone(pendingPaymentInvoice.status)}
              />
            </div>

            {paymentFormError && (
              <div
                role="alert"
                className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-900 dark:border-red-900 dark:bg-red-950/60 dark:text-red-200"
              >
                {paymentFormError}
              </div>
            )}

            <form onSubmit={(e) => void handleSubmitPayment(e)} className="space-y-3">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <FormField label="Amount (INR)" id="payment-amount-input" required>
                  <input
                    id="payment-amount-input"
                    name="amount"
                    type="text"
                    inputMode="decimal"
                    value={paymentAmountInput}
                    onChange={(e) => {
                      setPaymentAmountInput(e.target.value);
                      if (paymentFormError) setPaymentFormError(null);
                    }}
                    className={PAYMENT_INPUT_CLASS}
                    required
                  />
                </FormField>

                <FormField label="Payment Method" id="payment-method-select" required>
                  <select
                    id="payment-method-select"
                    name="payment_method"
                    value={paymentMethodInput}
                    onChange={(e) => {
                      const nextMethod = e.target.value as PaymentMethod;
                      setPaymentMethodInput(nextMethod);
                      if (nextMethod === splitMethod) setSplitMethod("");
                      if (nextMethod === "cash") setPaymentRefInput("");
                      if (paymentFormError) setPaymentFormError(null);
                    }}
                    className={PAYMENT_INPUT_CLASS}
                  >
                    <option value="cash">Cash</option>
                    <option value="card">Card</option>
                  <option value="bank_transfer">Bank transfer</option>
                  <option value="cheque">Cheque</option>
                    <option value="upi">UPI</option>
                  </select>
                </FormField>
              </div>

              <label className="block text-sm">Split this total with a second method
                <select className={PAYMENT_INPUT_CLASS} value={splitMethod}
                  onChange={e => { setSplitMethod(e.target.value as PaymentMethod | ""); setSplitReference(""); }}>
                  <option value="">Single payment</option>
                  {(["cash","card","upi","bank_transfer","cheque"] as const).filter(m => m !== paymentMethodInput)
                    .map(m => <option key={m} value={m}>{m.replace("_"," ")}</option>)}
                </select>
              </label>
              {splitMethod && <div className="grid gap-3">
                <label>Second share (INR)
                  <input type="number" step="0.01" min="0.01" required className={PAYMENT_INPUT_CLASS}
                    value={splitAmount} onChange={e => setSplitAmount(e.target.value)} />
                </label>
                {splitMethod !== "cash" && <label>Second transaction reference
                  <input required maxLength={80} className={PAYMENT_INPUT_CLASS} value={splitReference}
                    onChange={e => setSplitReference(e.target.value)} />
                </label>}
              </div>}
              {paymentMethodInput !== "cash" && (
                <FormField
                  label="Transaction Reference (UTR / POS Auth ID)"
                  id="payment-reference-input"
                  required
                >
                  <input
                    id="payment-reference-input"
                    name="transaction_reference"
                    type="text"
                    maxLength={80}
                    value={paymentRefInput}
                    onChange={(e) => {
                      setPaymentRefInput(e.target.value);
                      if (paymentFormError) setPaymentFormError(null);
                    }}
                    placeholder={
                      paymentMethodInput === "upi"
                        ? "e.g. UTR-908877665544"
                        : "e.g. POS-AUTH-48219"
                    }
                    className={PAYMENT_INPUT_CLASS}
                  />
                  <p className="mt-1 text-xs text-muted">
                    Enter the transaction reference only. Never enter raw card numbers (PAN), CVV, PIN, or MPIN.
                  </p>
                </FormField>
              )}

              <FormField label="Notes (optional)" id="payment-notes-input">
                <input
                  id="payment-notes-input"
                  name="notes"
                  type="text"
                  maxLength={250}
                  value={paymentNotesInput}
                  onChange={(e) => setPaymentNotesInput(e.target.value)}
                  placeholder="Optional counter note..."
                  className={PAYMENT_INPUT_CLASS}
                />
              </FormField>

              <div className="flex justify-end gap-2 pt-2">
                <Button
                  type="button"
                  variant="secondary"
                  disabled={submittingPayment}
                  onClick={() => {
                    setPendingPaymentInvoice(null);
                    setPaymentFormError(null);
                  }}
                >
                  Cancel
                </Button>
                <Button type="submit" disabled={submittingPayment}>
                  {submittingPayment ? "Recording Payment..." : "Confirm Payment"}
                </Button>
              </div>
            </form>
          </Card>
        </div>
      )}

      {pendingRefundPayment && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="request-refund-dialog-title"
          className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4"
        >
          <Card className="max-w-lg w-full space-y-4">
            <div>
              <h2 id="request-refund-dialog-title" className="text-lg font-semibold text-ink">
                Request Refund — {pendingRefundPayment.payment_number}
              </h2>
              <p className="text-sm text-muted">
                Receipt {pendingRefundPayment.receipt_number} • Original:{" "}
                <CurrencyDisplay amount={pendingRefundPayment.amount} /> • Refunded:{" "}
                <CurrencyDisplay amount={pendingRefundPayment.refunded_amount ?? "0.00"} />{" "}
                • Refundable:{" "}
                <CurrencyDisplay
                  amount={
                    pendingRefundPayment.refundable_remaining ||
                    pendingRefundPayment.amount
                  }
                />
              </p>
            </div>

            {refundFormError && (
              <div
                role="alert"
                className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-900 dark:border-red-900 dark:bg-red-950/60 dark:text-red-200"
              >
                {refundFormError}
              </div>
            )}

            <form onSubmit={(e) => void handleSubmitRefundRequest(e)} className="space-y-3">
              <FormField label="Refund Amount (INR)" id="refund-amount-input" required>
                <input
                  id="refund-amount-input"
                  name="amount"
                  type="text"
                  inputMode="decimal"
                  value={refundAmountInput}
                  onChange={(e) => {
                    setRefundAmountInput(e.target.value);
                    if (refundFormError) setRefundFormError(null);
                  }}
                  className={PAYMENT_INPUT_CLASS}
                  required
                />
              </FormField>

              <FormField label="Refund Reason" id="refund-reason-input" required>
                <textarea
                  id="refund-reason-input"
                  name="reason"
                  rows={3}
                  maxLength={300}
                  value={refundReasonInput}
                  onChange={(e) => {
                    setRefundReasonInput(e.target.value);
                    if (refundFormError) setRefundFormError(null);
                  }}
                  placeholder="Enter mandatory refund reason..."
                  className={PAYMENT_INPUT_CLASS}
                />
              </FormField>

              <FormField label="Notes (optional)" id="refund-notes-input">
                <input
                  id="refund-notes-input"
                  name="notes"
                  type="text"
                  maxLength={250}
                  value={refundNotesInput}
                  onChange={(e) => setRefundNotesInput(e.target.value)}
                  className={PAYMENT_INPUT_CLASS}
                />
              </FormField>

              <p className="text-xs text-muted">
                Pending refund requests reserve refundable capacity without modifying invoice balance until independent Finance approval and Billing completion.
              </p>

              <div className="flex justify-end gap-2 pt-2">
                <Button
                  type="button"
                  variant="secondary"
                  disabled={submittingRefund}
                  onClick={() => {
                    setPendingRefundPayment(null);
                    setRefundFormError(null);
                  }}
                >
                  Cancel
                </Button>
                <Button type="submit" disabled={submittingRefund}>
                  {submittingRefund ? "Submitting Request..." : "Confirm Refund Request"}
                </Button>
              </div>
            </form>
          </Card>
        </div>
      )}

      {pendingCompleteRefund && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="complete-refund-dialog-title"
          className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4"
        >
          <Card className="max-w-lg w-full space-y-4">
            <div>
              <h2 id="complete-refund-dialog-title" className="text-lg font-semibold text-ink">
                Record Manual Refund Completion — {pendingCompleteRefund.refund_number}
              </h2>
              <p className="text-sm text-muted">
                Approved Amount:{" "}
                <CurrencyDisplay amount={pendingCompleteRefund.amount} /> • Payment:{" "}
                {pendingCompleteRefund.payment_number} • Invoice:{" "}
                {pendingCompleteRefund.invoice_number}
              </p>
            </div>

            {completeFormError && (
              <div
                role="alert"
                className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-900 dark:border-red-900 dark:bg-red-950/60 dark:text-red-200"
              >
                {completeFormError}
              </div>
            )}

            <form onSubmit={(e) => void handleSubmitCompleteRefund(e)} className="space-y-3">
              <FormField label="Actual Refund Method" id="complete-refund-method" required>
                <select
                  id="complete-refund-method"
                  name="refund_method"
                  value={completeMethodInput}
                  onChange={(e) => {
                    const nextM = e.target.value as PaymentMethod;
                    setCompleteMethodInput(nextM);
                    if (nextM === "cash") setCompleteRefInput("");
                    if (completeFormError) setCompleteFormError(null);
                  }}
                  className={PAYMENT_INPUT_CLASS}
                >
                  <option value="cash">Cash</option>
                  <option value="card">Card</option>
                  <option value="upi">UPI</option>
                </select>
              </FormField>

              {completeMethodInput !== "cash" && (
                <FormField
                  label="Refund Transaction Reference"
                  id="complete-refund-ref"
                  required
                >
                  <input
                    id="complete-refund-ref"
                    name="transaction_reference"
                    type="text"
                    maxLength={80}
                    value={completeRefInput}
                    onChange={(e) => {
                      setCompleteRefInput(e.target.value);
                      if (completeFormError) setCompleteFormError(null);
                    }}
                    placeholder="e.g. UTR-RFD-908877"
                    className={PAYMENT_INPUT_CLASS}
                  />
                  <p className="mt-1 text-xs text-muted">
                    Enter the transaction reference only. Never enter raw card numbers (PAN), CVV, PIN, or MPIN.
                  </p>
                </FormField>
              )}

              <label className="flex items-start gap-2 text-sm text-ink">
                <input
                  id="complete-refund-confirmed"
                  type="checkbox"
                  checked={completeConfirmed}
                  onChange={(e) => {
                    setCompleteConfirmed(e.target.checked);
                    if (completeFormError) setCompleteFormError(null);
                  }}
                  className="mt-1 h-4 w-4 rounded border-line"
                />
                <span>
                  I confirm that the authorized manual refund payout of INR{" "}
                  {pendingCompleteRefund.amount} has been completed (the application does not execute bank transfers).
                </span>
              </label>

              <FormField label="Completion Notes (optional)" id="complete-refund-notes">
                <input
                  id="complete-refund-notes"
                  name="notes"
                  type="text"
                  maxLength={250}
                  value={completeNotesInput}
                  onChange={(e) => setCompleteNotesInput(e.target.value)}
                  className={PAYMENT_INPUT_CLASS}
                />
              </FormField>

              <div className="flex justify-end gap-2 pt-2">
                <Button
                  type="button"
                  variant="secondary"
                  disabled={submittingComplete}
                  onClick={() => {
                    setPendingCompleteRefund(null);
                    setCompleteFormError(null);
                  }}
                >
                  Cancel
                </Button>
                <Button type="submit" disabled={submittingComplete}>
                  {submittingComplete ? "Recording Completion..." : "Confirm Refund Completion"}
                </Button>
              </div>
            </form>
          </Card>
        </div>
      )}

      {pendingCancelInvoice && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="cancel-invoice-dialog-title"
          className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-4"
        >
          <Card className="max-w-md w-full space-y-4">
            <h2 id="cancel-invoice-dialog-title" className="text-lg font-semibold">
              Cancel Draft {pendingCancelInvoice.invoice_number}
            </h2>
            <p className="text-sm text-muted">
              Cancelling releases linked pending charges so they can be re-assembled, while retaining
              the cancelled invoice record and audit history.
            </p>
            <form onSubmit={(e) => void handleConfirmCancelInvoice(e)} className="space-y-3">
              <FormField
                label="Cancellation Reason"
                id="cancel-invoice-reason"
                required
                error={cancelReasonError ?? undefined}
              >
                <textarea
                  id="cancel-invoice-reason"
                  name="cancel_reason"
                  rows={3}
                  maxLength={300}
                  value={cancelReasonInput}
                  onChange={(e) => {
                    setCancelReasonInput(e.target.value);
                    if (cancelReasonError) setCancelReasonError(null);
                  }}
                  placeholder="Enter mandatory cancellation reason..."
                  className={INPUT_CLASS}
                />
              </FormField>
              <div className="flex justify-end gap-2">
                <Button
                  type="button"
                  variant="secondary"
                  disabled={cancellingInvoiceId !== null}
                  onClick={() => {
                    setPendingCancelInvoice(null);
                    setCancelReasonError(null);
                  }}
                >
                  Keep Draft
                </Button>
                <Button
                  type="submit"
                  variant="danger"
                  disabled={cancellingInvoiceId !== null}
                >
                  {cancellingInvoiceId ? "Cancelling..." : "Confirm Cancel Draft"}
                </Button>
              </div>
            </form>
          </Card>
        </div>
      )}
    </div>
  );
}
