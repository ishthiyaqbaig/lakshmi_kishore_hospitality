import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import { listBillingInvoices } from "@/features/billing/api";
import { InsuranceSetupWorkspace } from "./InsuranceSetupWorkspace";
import {
  getInsuranceClaim,
  getInsuranceClaimReconciliation,
  createInsurancePreAuthorization,
  createInsuranceClaim,
  listInsuranceClaims,
  listInsurancePolicies,
  listInsurancePreAuthorizations,
  runInsuranceAction,
} from "./api";
import type {
  InsuranceClaim,
  InsuranceClaimReconciliation,
  InsurancePreAuthorization,
  PatientInsurancePolicy,
} from "./types";

const COPY = {
  en: {
    title: "Insurance claims",
    notice: "Hospital insurance records · No external payer connection",
    noticeBody:
      "Claims and authorizations are read from the hospital system. This screen does not contact insurers or create payer responses.",
    overview: "Claims overview",
    claims: "Claims",
    authorizations: "Pre-authorizations",
    open: "Open claims",
    submitted: "Submitted",
    approved: "Approved or settled",
    refresh: "Refresh",
    loading: "Loading insurance records…",
    error: "Unable to load insurance records.",
    retry: "Retry",
    emptyClaims: "No insurance claims are recorded.",
    emptyPreauths: "No pre-authorization requests are recorded.",
    claimNumber: "Claim number",
    patient: "Patient / UHID",
    insurer: "Insurer / TPA",
    invoice: "Invoice",
    amount: "Claimed amount",
    status: "Status",
    allStatuses: "All statuses",
    submittedAt: "Submitted",
    requested: "Requested amount",
    approvedAmount: "Approved amount",
    authReference: "Insurer reference",
    justification: "Clinical justification",
    details: "Claim details",
    invoiceDependency: "Billing dependency",
    invoiceNote:
      "This claim is linked to the canonical invoice. Claim creation enforces invoice and policy validation.",
    preauthDependency: "Pre-authorization dependency",
    notLinked: "No pre-authorization linked",
    documents: "Supporting documents",
    history: "Status history",
    settlement: "Settlement",
    noDocuments: "No supporting documents attached.",
    noHistory: "No status events recorded.",
    noSettlement: "No settlement recorded.",
    decisionNotes: "Decision notes",
    rejectionReason: "Rejection reason",
    careType: "Cashless",
    reimbursement: "Reimbursement",
    view: "View details",
    overviewAction: "Review claims",
    preauthAction: "Review pre-authorizations",
    count: "Records",
    stale:
      "Record status reflects the latest hospital-system response stored for this claim.",
  },
  te: {
    title: "బీమా క్లెయిమ్‌లు",
    notice: "ఆసుపత్రి బీమా రికార్డులు · బాహ్య బీమా అనుసంధానం లేదు",
    noticeBody:
      "క్లెయిమ్‌లు మరియు ముందస్తు అనుమతులు ఆసుపత్రి వ్యవస్థ నుంచి చదవబడతాయి. ఈ పేజీ బీమా సంస్థలను సంప్రదించదు లేదా స్పందనలను సృష్టించదు.",
    overview: "క్లెయిమ్‌ల అవలోకనం",
    claims: "క్లెయిమ్‌లు",
    authorizations: "ముందస్తు అనుమతులు",
    open: "తెరిచి ఉన్న క్లెయిమ్‌లు",
    submitted: "సమర్పించినవి",
    approved: "ఆమోదించినవి లేదా పరిష్కరించినవి",
    refresh: "రిఫ్రెష్",
    loading: "బీమా రికార్డులు లోడ్ అవుతున్నాయి…",
    error: "బీమా రికార్డులు లోడ్ కాలేదు.",
    retry: "మళ్లీ ప్రయత్నించండి",
    emptyClaims: "బీమా క్లెయిమ్‌లు నమోదు కాలేదు.",
    emptyPreauths: "ముందస్తు అనుమతి అభ్యర్థనలు నమోదు కాలేదు.",
    claimNumber: "క్లెయిమ్ నంబర్",
    patient: "రోగి / UHID",
    insurer: "బీమా సంస్థ / TPA",
    invoice: "ఇన్వాయిస్",
    amount: "క్లెయిమ్ మొత్తం",
    status: "స్థితి",
    allStatuses: "అన్ని స్థితులు",
    submittedAt: "సమర్పించిన తేదీ",
    requested: "అభ్యర్థించిన మొత్తం",
    approvedAmount: "ఆమోదించిన మొత్తం",
    authReference: "బీమా సంస్థ సూచన",
    justification: "వైద్య కారణం",
    details: "క్లెయిమ్ వివరాలు",
    invoiceDependency: "బిల్లింగ్ ఆధారిత అంశం",
    invoiceNote:
      "ఈ క్లెయిమ్ ఆసుపత్రి ఇన్వాయిస్‌కు అనుసంధానమై ఉంది. క్లెయిమ్ సృష్టించే సమయంలో ఇన్వాయిస్ మరియు పాలసీ ధృవీకరణ జరుగుతుంది.",
    preauthDependency: "ముందస్తు అనుమతి",
    notLinked: "ముందస్తు అనుమతి అనుసంధానం లేదు",
    documents: "ఆధార పత్రాలు",
    history: "స్థితి చరిత్ర",
    settlement: "పరిష్కారం",
    noDocuments: "ఆధార పత్రాలు జోడించలేదు.",
    noHistory: "స్థితి సంఘటనలు నమోదు కాలేదు.",
    noSettlement: "పరిష్కారం నమోదు కాలేదు.",
    decisionNotes: "నిర్ణయ గమనికలు",
    rejectionReason: "తిరస్కరణ కారణం",
    careType: "క్యాష్‌లెస్",
    reimbursement: "రీయింబర్స్‌మెంట్",
    view: "వివరాలు చూడండి",
    overviewAction: "క్లెయిమ్‌లను సమీక్షించండి",
    preauthAction: "ముందస్తు అనుమతులను సమీక్షించండి",
    count: "రికార్డులు",
    stale: "ఈ స్థితి ఆసుపత్రి వ్యవస్థలో నిల్వైన తాజా స్పందనను చూపుతుంది.",
  },
  hi: {
    title: "बीमा दावे",
    notice: "अस्पताल बीमा रिकॉर्ड · बाहरी बीमाकर्ता से कनेक्शन नहीं",
    noticeBody:
      "दावे और पूर्व-अनुमतियाँ अस्पताल प्रणाली से पढ़ी जाती हैं। यह स्क्रीन बीमाकर्ता से संपर्क या जवाब नहीं बनाती।",
    overview: "दावों का सारांश",
    claims: "दावे",
    authorizations: "पूर्व-अनुमतियाँ",
    open: "खुले दावे",
    submitted: "जमा किए गए",
    approved: "स्वीकृत या निपटाए गए",
    refresh: "रीफ़्रेश",
    loading: "बीमा रिकॉर्ड लोड हो रहे हैं…",
    error: "बीमा रिकॉर्ड लोड नहीं हुए।",
    retry: "फिर प्रयास करें",
    emptyClaims: "कोई बीमा दावा दर्ज नहीं है।",
    emptyPreauths: "पूर्व-अनुमति अनुरोध दर्ज नहीं हैं।",
    claimNumber: "दावा संख्या",
    patient: "मरीज़ / UHID",
    insurer: "बीमाकर्ता / TPA",
    invoice: "इनवॉइस",
    amount: "दावे की राशि",
    status: "स्थिति",
    allStatuses: "सभी स्थितियाँ",
    submittedAt: "जमा किया गया",
    requested: "अनुरोधित राशि",
    approvedAmount: "स्वीकृत राशि",
    authReference: "बीमाकर्ता संदर्भ",
    justification: "चिकित्सीय कारण",
    details: "दावे का विवरण",
    invoiceDependency: "बिलिंग निर्भरता",
    invoiceNote:
      "यह दावा अस्पताल के मूल इनवॉइस से जुड़ा है। दावा बनाते समय इनवॉइस और पॉलिसी सत्यापित होते हैं।",
    preauthDependency: "पूर्व-अनुमति निर्भरता",
    notLinked: "कोई पूर्व-अनुमति जुड़ी नहीं",
    documents: "सहायक दस्तावेज़",
    history: "स्थिति इतिहास",
    settlement: "निपटान",
    noDocuments: "सहायक दस्तावेज़ संलग्न नहीं हैं।",
    noHistory: "स्थिति घटनाएँ दर्ज नहीं हैं।",
    noSettlement: "निपटान दर्ज नहीं है।",
    decisionNotes: "निर्णय नोट",
    rejectionReason: "अस्वीकृति का कारण",
    careType: "कैशलेस",
    reimbursement: "प्रतिपूर्ति",
    view: "विवरण देखें",
    overviewAction: "दावों की समीक्षा करें",
    preauthAction: "पूर्व-अनुमतियाँ देखें",
    count: "रिकॉर्ड",
    stale: "स्थिति अस्पताल प्रणाली में सहेजे गए नवीनतम जवाब को दिखाती है।",
  },
  ur: {
    title: "انشورنس کلیمز",
    notice: "ہسپتال انشورنس ریکارڈ · بیمہ کنندہ سے بیرونی رابطہ نہیں",
    noticeBody:
      "کلیمز اور پیشگی منظوری ہسپتال کے نظام سے پڑھی جاتی ہے۔ یہ صفحہ بیمہ کنندہ سے رابطہ یا جواب تیار نہیں کرتا۔",
    overview: "کلیمز کا خلاصہ",
    claims: "کلیمز",
    authorizations: "پیشگی منظوری",
    open: "کھلے کلیمز",
    submitted: "جمع شدہ",
    approved: "منظور یا طے شدہ",
    refresh: "ریفریش",
    loading: "انشورنس ریکارڈ لوڈ ہو رہے ہیں…",
    error: "انشورنس ریکارڈ لوڈ نہیں ہو سکے۔",
    retry: "دوبارہ کوشش کریں",
    emptyClaims: "کوئی انشورنس کلیم درج نہیں۔",
    emptyPreauths: "پیشگی منظوری کی درخواست درج نہیں۔",
    claimNumber: "کلیم نمبر",
    patient: "مریض / UHID",
    insurer: "بیمہ کنندہ / TPA",
    invoice: "انوائس",
    amount: "کلیم رقم",
    status: "حیثیت",
    allStatuses: "تمام حالتیں",
    submittedAt: "جمع شدہ",
    requested: "درخواست کردہ رقم",
    approvedAmount: "منظور شدہ رقم",
    authReference: "بیمہ کنندہ حوالہ",
    justification: "طبی وجہ",
    details: "کلیم کی تفصیل",
    invoiceDependency: "بلنگ انحصار",
    invoiceNote:
      "یہ کلیم ہسپتال کی اصل انوائس سے منسلک ہے۔ کلیم بناتے وقت انوائس اور پالیسی کی جانچ ہوتی ہے۔",
    preauthDependency: "پیشگی منظوری",
    notLinked: "کوئی پیشگی منظوری منسلک نہیں",
    documents: "معاون دستاویزات",
    history: "حیثیت کی تاریخ",
    settlement: "تصفیہ",
    noDocuments: "معاون دستاویزات منسلک نہیں۔",
    noHistory: "حیثیت کی کوئی کارروائی درج نہیں۔",
    noSettlement: "تصفیہ درج نہیں۔",
    decisionNotes: "فیصلے کے نوٹس",
    rejectionReason: "مسترد کرنے کی وجہ",
    careType: "کیش لیس",
    reimbursement: "واپسی",
    view: "تفصیل دیکھیں",
    overviewAction: "کلیمز کا جائزہ لیں",
    preauthAction: "پیشگی منظوری دیکھیں",
    count: "ریکارڈ",
    stale: "حیثیت ہسپتال کے نظام میں محفوظ تازہ جواب دکھاتی ہے۔",
  },
} satisfies Record<DashboardLanguage, Record<string, string>>;

const STATUS_COPY: Record<DashboardLanguage, Record<string, string>> = {
  en: {
    draft: "Draft",
    submitted: "Submitted",
    under_review: "Under review",
    query_raised: "Query raised",
    approved: "Approved",
    partially_approved: "Partially approved",
    rejected: "Rejected",
    resubmitted: "Resubmitted",
    settled: "Settled",
    closed: "Closed",
    cancelled: "Cancelled",
    requested: "Requested",
  },
  te: {
    draft: "ముసాయిదా",
    submitted: "సమర్పించబడింది",
    under_review: "సమీక్షలో ఉంది",
    query_raised: "ప్రశ్న లేవనెత్తారు",
    approved: "ఆమోదించబడింది",
    partially_approved: "పాక్షికంగా ఆమోదించబడింది",
    rejected: "తిరస్కరించబడింది",
    resubmitted: "మళ్లీ సమర్పించబడింది",
    settled: "పరిష్కరించబడింది",
    closed: "మూసివేయబడింది",
    cancelled: "రద్దు చేయబడింది",
    requested: "అభ్యర్థించబడింది",
  },
  hi: {
    draft: "मसौदा",
    submitted: "जमा किया गया",
    under_review: "समीक्षाधीन",
    query_raised: "जानकारी माँगी गई",
    approved: "स्वीकृत",
    partially_approved: "आंशिक स्वीकृत",
    rejected: "अस्वीकृत",
    resubmitted: "फिर से जमा",
    settled: "निपटाया गया",
    closed: "बंद",
    cancelled: "रद्द",
    requested: "अनुरोधित",
  },
  ur: {
    draft: "مسودہ",
    submitted: "جمع شدہ",
    under_review: "جائزے میں",
    query_raised: "سوال اٹھایا گیا",
    approved: "منظور",
    partially_approved: "جزوی منظور",
    rejected: "مسترد",
    resubmitted: "دوبارہ جمع",
    settled: "طے شدہ",
    closed: "بند",
    cancelled: "منسوخ",
    requested: "درخواست شدہ",
  },
};
const labelStatus = (status: string, language: DashboardLanguage) =>
  STATUS_COPY[language][status] ?? status.replaceAll("_", " ");
const statusTone = (status: string) =>
  ["approved", "settled", "closed", "partially_approved"].includes(status)
    ? "ok"
    : ["rejected", "cancelled"].includes(status)
      ? "error"
      : ["draft", "query_raised", "requested"].includes(status)
        ? "warn"
        : "neutral";

export function InsuranceWorkspace({
  activeTab,
  language,
  onNavigateTab,
}: {
  activeTab: string;
  language: DashboardLanguage;
  onNavigateTab: (tab: string) => void;
}) {
  const [workspaceTab, setWorkspaceTab] = useState(activeTab);
  const tabs = [
    "Overview",
    "Claims",
    "Authorizations",
    "Insurers",
    "TPAs",
    "Policies",
    "Eligibility",
    "Receivables",
    "Reports",
  ];
  const content = [
    "Insurers",
    "TPAs",
    "Policies",
    "Eligibility",
    "Receivables",
    "Reports",
  ].includes(workspaceTab) ? (
    <InsuranceSetupWorkspace
      activeTab={
        workspaceTab as
          | "Insurers"
          | "TPAs"
          | "Policies"
          | "Eligibility"
          | "Receivables"
          | "Reports"
      }
    />
  ) : (
    <InsuranceClaimsWorkspace
      activeTab={workspaceTab}
      language={language}
      onNavigateTab={(tab) => {
        setWorkspaceTab(tab);
        onNavigateTab(tab);
      }}
    />
  );
  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap gap-2">
        {tabs.map((tab) => (
          <Button
            key={tab}
            type="button"
            variant={workspaceTab === tab ? "default" : "secondary"}
            onClick={() => setWorkspaceTab(tab)}
          >
            {tab}
          </Button>
        ))}
      </Card>
      {content}
    </div>
  );
}

function InsuranceClaimsWorkspace({
  activeTab,
  language,
  onNavigateTab,
}: {
  activeTab: string;
  language: DashboardLanguage;
  onNavigateTab: (tab: string) => void;
}) {
  const t = COPY[language];
  const [claims, setClaims] = useState<InsuranceClaim[] | null>(null);
  const [preAuthorizations, setPreAuthorizations] = useState<
    InsurancePreAuthorization[] | null
  >(null);
  const [policies, setPolicies] = useState<PatientInsurancePolicy[]>([]);
  const [claimPolicies, setClaimPolicies] = useState<PatientInsurancePolicy[]>(
    [],
  );
  const [claimPolicyId, setClaimPolicyId] = useState("");
  const [claimInvoices, setClaimInvoices] = useState<
    Awaited<ReturnType<typeof listBillingInvoices>>
  >([]);
  const [claimSubmitting, setClaimSubmitting] = useState(false);
  const claimIdempotencyKey = useRef<string | null>(null);
  const [preauthSubmitting, setPreauthSubmitting] = useState(false);
  const preauthIdempotencyKey = useRef<string | null>(null);
  const [selected, setSelected] = useState<InsuranceClaim | null>(null);
  const [reconciliation, setReconciliation] =
    useState<InsuranceClaimReconciliation | null>(null);
  const [filter, setFilter] = useState("all");
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(false);
    try {
      const [claimRows, preauthRows] = await Promise.all([
        listInsuranceClaims(),
        listInsurancePreAuthorizations(),
      ]);
      setClaims(claimRows);
      setPreAuthorizations(preauthRows);
      setSelected(
        (current) =>
          claimRows.find((claim) => claim.id === current?.id) ?? null,
      );
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (activeTab !== "Authorizations") return;
    void listInsurancePolicies()
      .then(setPolicies)
      .catch(() => setError(true));
  }, [activeTab]);

  useEffect(() => {
    if (activeTab !== "Claims") return;
    void listInsurancePolicies()
      .then(setClaimPolicies)
      .catch(() => setError(true));
  }, [activeTab]);

  const filteredClaims = useMemo(
    () =>
      (claims ?? []).filter(
        (claim) => filter === "all" || claim.status === filter,
      ),
    [claims, filter],
  );
  const selectedPreauth =
    preAuthorizations?.find((item) => item.id === selected?.preauth) ?? null;
  const currency = (value: string) =>
    new Intl.NumberFormat(
      language === "ur"
        ? "ur-IN"
        : language === "hi"
          ? "hi-IN"
          : language === "te"
            ? "te-IN"
            : "en-IN",
      { style: "currency", currency: "INR", maximumFractionDigits: 2 },
    ).format(Number(value || 0));

  const openCount = (claims ?? []).filter(
    (claim) =>
      !["approved", "settled", "rejected", "closed"].includes(claim.status),
  ).length;
  const submittedCount = (claims ?? []).filter((claim) =>
    ["submitted", "under_review", "resubmitted"].includes(claim.status),
  ).length;
  const approvedCount = (claims ?? []).filter((claim) =>
    ["approved", "settled"].includes(claim.status),
  ).length;

  async function openClaim(id: string) {
    try {
      const claim = await getInsuranceClaim(id);
      setSelected(claim);
      setReconciliation(null);
    } catch {
      setError(true);
    }
  }

  async function act(path: string, payload: Record<string, unknown> = {}) {
    try {
      await runInsuranceAction(path, payload);
      await load();
      if (selected) await openClaim(selected.id);
    } catch {
      setError(true);
    }
  }

  function askAmount(label: string) {
    const value = window.prompt(`${label} (INR)`);
    return value === null ? null : value.trim();
  }

  async function loadReconciliation(claimId: string) {
    try {
      setReconciliation(await getInsuranceClaimReconciliation(claimId));
    } catch {
      setError(true);
    }
  }

  if (loading) return <LoadingState message={t.loading} />;
  if (error && claims === null)
    return <ErrorState message={t.error} onRetry={() => void load()} />;

  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center justify-between gap-3 border-indigo-300 bg-indigo-50 text-indigo-950 dark:bg-indigo-950 dark:text-indigo-100">
        <div>
          <p className="text-xs font-bold tracking-wide">{t.notice}</p>
          <p className="mt-1 text-sm">{t.noticeBody}</p>
        </div>
        <Button variant="secondary" onClick={() => void load()}>
          {t.refresh}
        </Button>
      </Card>
      {error && (
        <p className="text-sm text-red-700" role="alert">
          {t.error}
        </p>
      )}
      {activeTab === "Overview" ? (
        <Card className="space-y-4">
          <div>
            <h2 className="text-lg font-semibold">{t.overview}</h2>
            <p className="text-sm text-muted">{t.stale}</p>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            {[
              [t.open, openCount],
              [t.submitted, submittedCount],
              [t.approved, approvedCount],
            ].map(([label, value]) => (
              <div
                className="rounded-lg border border-line p-4"
                key={String(label)}
              >
                <p className="text-sm text-muted">{label}</p>
                <p className="mt-1 text-2xl font-semibold">{value}</p>
              </div>
            ))}
          </div>
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => onNavigateTab("Claims")}>
              {t.overviewAction}
            </Button>
            <Button
              variant="secondary"
              onClick={() => onNavigateTab("Authorizations")}
            >
              {t.preauthAction}
            </Button>
          </div>
        </Card>
      ) : activeTab === "Authorizations" ? (
        <Card className="space-y-3">
          <h2 className="font-semibold">{t.authorizations}</h2>
          <form
            className="grid gap-3 rounded-lg border border-line p-3 md:grid-cols-2"
            onSubmit={(event) => {
              event.preventDefault();
              const form = event.currentTarget;
              const data = new FormData(form);
              const policy = policies.find(
                (item) => item.id === String(data.get("policy_id")),
              );
              if (!policy || preauthSubmitting) return;
              const idempotencyKey =
                preauthIdempotencyKey.current ?? crypto.randomUUID();
              preauthIdempotencyKey.current = idempotencyKey;
              setPreauthSubmitting(true);
              void createInsurancePreAuthorization(
                {
                  patient_id: policy.patient,
                  policy_id: policy.id,
                  is_cashless_requested:
                    data.get("is_cashless_requested") === "on",
                  requested_amount: String(data.get("requested_amount") ?? ""),
                  clinical_justification: String(
                    data.get("clinical_justification") ?? "",
                  ).trim(),
                  admission_id: String(data.get("admission_id") ?? "") || null,
                  encounter_id: String(data.get("encounter_id") ?? "") || null,
                },
                idempotencyKey,
              )
                .then(() => {
                  preauthIdempotencyKey.current = null;
                  form.reset();
                  void load();
                })
                .catch(() => setError(true))
                .finally(() => setPreauthSubmitting(false));
            }}
          >
            <label className="flex flex-col gap-1 text-sm">
              <span>Patient policy</span>
              <select
                className="rounded border border-line bg-canvas p-2"
                name="policy_id"
                required
                defaultValue=""
              >
                <option value="" disabled>
                  Select a hospital policy record
                </option>
                {policies
                  .filter((policy) => policy.status === "active")
                  .map((policy) => (
                    <option key={policy.id} value={policy.id}>
                      {policy.patient_uhid} · {policy.insurer_code} ·{" "}
                      {policy.policy_number}
                    </option>
                  ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span>Requested amount from treatment estimate (INR)</span>
              <input
                className="rounded border border-line bg-canvas p-2"
                name="requested_amount"
                type="number"
                min="0.01"
                step="0.01"
                required
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span>Admission ID (optional)</span>
              <input
                className="rounded border border-line bg-canvas p-2"
                name="admission_id"
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span>Encounter ID (optional)</span>
              <input
                className="rounded border border-line bg-canvas p-2"
                name="encounter_id"
              />
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" name="is_cashless_requested" />
              Cashless requested (only if documented)
            </label>
            <label className="flex flex-col gap-1 text-sm md:col-span-2">
              <span>Clinical justification (required)</span>
              <textarea
                className="rounded border border-line bg-canvas p-2"
                name="clinical_justification"
                minLength={3}
                required
                rows={3}
              />
            </label>
            <p className="text-xs text-muted md:col-span-2">
              Creates a local pre-authorization request. Submission and payer
              decision remain separate audited actions; no external payer is
              contacted.
            </p>
            <div className="md:col-span-2">
              <Button type="submit" disabled={preauthSubmitting}>
                {preauthSubmitting
                  ? "Saving…"
                  : "Create pre-authorization draft"}
              </Button>
            </div>
          </form>
          {preAuthorizations?.length ? (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[1050px] text-left text-sm">
                <thead>
                  <tr className="border-b border-line">
                    {[
                      t.claimNumber,
                      t.patient,
                      t.insurer,
                      t.justification,
                      t.requested,
                      t.approvedAmount,
                      t.status,
                      "Actions",
                    ].map((label) => (
                      <th className="p-2" key={label}>
                        {label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {preAuthorizations.map((preauth) => (
                    <tr className="border-b border-line" key={preauth.id}>
                      <td className="p-2 font-medium">
                        {preauth.preauth_number}
                      </td>
                      <td className="p-2">{preauth.patient_uhid}</td>
                      <td className="p-2">
                        {preauth.insurer_code}
                        {preauth.tpa ? ` · ${preauth.tpa}` : ""}
                      </td>
                      <td className="max-w-xs p-2">
                        {preauth.clinical_justification}
                      </td>
                      <td className="p-2">
                        {currency(preauth.requested_amount)}
                      </td>
                      <td className="p-2">
                        {currency(preauth.approved_amount)}
                      </td>
                      <td className="p-2">
                        <StatusBadge
                          label={labelStatus(preauth.status, language)}
                          tone={statusTone(preauth.status)}
                        />
                      </td>
                      <td className="p-2">
                        <div className="flex gap-2">
                          {preauth.status === "requested" && (
                            <Button
                              variant="secondary"
                              onClick={() =>
                                void act(
                                  `/insurance/preauths/${preauth.id}/submit/`,
                                )
                              }
                            >
                              Record submission
                            </Button>
                          )}
                          {["requested", "submitted", "under_review"].includes(
                            preauth.status,
                          ) && (
                            <Button
                              onClick={() => {
                                const decision = window.prompt(
                                  "Record the verified payer decision: approved, partially_approved, query_raised, rejected, or cancelled",
                                );
                                if (
                                  !decision ||
                                  ![
                                    "approved",
                                    "partially_approved",
                                    "query_raised",
                                    "rejected",
                                    "cancelled",
                                  ].includes(decision)
                                )
                                  return;
                                const approved = askAmount(
                                  "Verified approved amount; enter the documented amount, including 0.00 when applicable",
                                );
                                const reference = window.prompt(
                                  "Verified payer authorization reference (enter the source value, or leave blank)",
                                );
                                const notes = window.prompt(
                                  "Decision notes from payer evidence (required)",
                                );
                                if (
                                  approved !== null &&
                                  reference !== null &&
                                  notes?.trim()
                                ) {
                                  void act(
                                    `/insurance/preauths/${preauth.id}/decide/`,
                                    {
                                      decision,
                                      approved_amount: approved,
                                      insurer_auth_reference: reference.trim(),
                                      decision_notes: notes.trim(),
                                    },
                                  );
                                }
                              }}
                            >
                              Record verified payer decision
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-2 text-xs text-muted">
                Actions record operator-verified local workflow events. No
                insurer is contacted and no payer response is invented.
              </p>
            </div>
          ) : (
            <EmptyState
              title={t.authorizations}
              description={t.emptyPreauths}
            />
          )}
        </Card>
      ) : (
        <div className="space-y-4">
          <Card className="space-y-3">
            <h2 className="font-semibold">Create claim draft</h2>
            <p className="text-xs text-muted">
              Choose a policy and a canonical Billing invoice. The backend
              validates patient, policy, invoice, hospital and amount
              consistency.
            </p>
            <form
              className="grid gap-3 md:grid-cols-2"
              onChange={() => {
                claimIdempotencyKey.current = null;
              }}
              onSubmit={(event) => {
                event.preventDefault();
                if (claimSubmitting) return;
                const form = event.currentTarget;
                const data = new FormData(form);
                const policy = claimPolicies.find(
                  (item) => item.id === String(data.get("policy_id")),
                );
                if (!policy) return;
                const idempotencyKey =
                  claimIdempotencyKey.current ?? crypto.randomUUID();
                claimIdempotencyKey.current = idempotencyKey;
                setClaimSubmitting(true);
                void createInsuranceClaim(
                  {
                    patient_id: policy.patient,
                    policy_id: policy.id,
                    invoice_id: String(data.get("invoice_id") ?? ""),
                    preauth_id: String(data.get("preauth_id") ?? "") || null,
                    is_cashless: data.get("is_cashless") === "on",
                    claimed_amount: String(data.get("claimed_amount") ?? ""),
                  },
                  idempotencyKey,
                )
                  .then(async (claim) => {
                    claimIdempotencyKey.current = null;
                    form.reset();
                    setClaimPolicyId("");
                    setClaimInvoices([]);
                    await load();
                    setSelected(claim);
                  })
                  .catch(() => setError(true))
                  .finally(() => setClaimSubmitting(false));
              }}
            >
              <label className="flex flex-col gap-1 text-sm">
                <span>Patient insurance policy</span>
                <select
                  className="rounded border border-line bg-canvas p-2"
                  name="policy_id"
                  required
                  value={claimPolicyId}
                  onChange={(event) => {
                    const selectedPolicyId = event.target.value;
                    setClaimPolicyId(selectedPolicyId);
                    const policy = claimPolicies.find(
                      (item) => item.id === selectedPolicyId,
                    );
                    setClaimInvoices([]);
                    if (policy)
                      void listBillingInvoices({ patient_id: policy.patient })
                        .then((invoices) =>
                          setClaimInvoices(
                            invoices.filter((invoice) =>
                              ["final", "part_paid", "paid"].includes(
                                invoice.status,
                              ),
                            ),
                          ),
                        )
                        .catch(() => setError(true));
                  }}
                >
                  <option value="" disabled>
                    Select policy
                  </option>
                  {claimPolicies
                    .filter((policy) => policy.status === "active")
                    .map((policy) => (
                      <option key={policy.id} value={policy.id}>
                        {policy.patient_uhid} · {policy.insurer_code} ·{" "}
                        {policy.policy_number}
                      </option>
                    ))}
                </select>
              </label>
              <label className="flex flex-col gap-1 text-sm">
                <span>Finalized Billing invoice</span>
                <select
                  className="rounded border border-line bg-canvas p-2"
                  name="invoice_id"
                  required
                  defaultValue=""
                >
                  <option value="" disabled>
                    Select invoice
                  </option>
                  {claimInvoices.map((invoice) => (
                    <option key={invoice.id} value={invoice.id}>
                      {invoice.invoice_number} · {invoice.status} · ₹
                      {invoice.net_amount}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex flex-col gap-1 text-sm">
                <span>Claim amount from payer documents (INR)</span>
                <input
                  className="rounded border border-line bg-canvas p-2"
                  name="claimed_amount"
                  type="number"
                  min="0.01"
                  step="0.01"
                  required
                />
              </label>
              <label className="flex flex-col gap-1 text-sm">
                <span>Linked pre-authorization (optional)</span>
                <select
                  className="rounded border border-line bg-canvas p-2"
                  name="preauth_id"
                  defaultValue=""
                >
                  <option value="">None</option>
                  {(preAuthorizations ?? [])
                    .filter(
                      (item) => !claimPolicyId || item.policy === claimPolicyId,
                    )
                    .map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.preauth_number} · {item.status}
                      </option>
                    ))}
                </select>
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" name="is_cashless" />
                Cashless claim (confirm from policy and treatment record)
              </label>
              <div>
                <Button type="submit" disabled={claimSubmitting}>
                  {claimSubmitting ? "Saving…" : "Create claim draft"}
                </Button>
              </div>
            </form>
          </Card>
          <Card className="space-y-4">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <h2 className="font-semibold">{t.claims}</h2>
                <p className="text-xs text-muted">
                  {t.count}: {claims?.length ?? 0}
                </p>
              </div>
              <label className="flex min-w-48 flex-col gap-1 text-sm">
                <span>{t.status}</span>
                <select
                  className="rounded border border-line bg-canvas p-2"
                  value={filter}
                  onChange={(event) => setFilter(event.target.value)}
                >
                  <option value="all">{t.allStatuses}</option>
                  {[
                    ...new Set((claims ?? []).map((claim) => claim.status)),
                  ].map((status) => (
                    <option key={status} value={status}>
                      {labelStatus(status, language)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {filteredClaims.length ? (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[850px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-line">
                      {[
                        t.claimNumber,
                        t.patient,
                        t.insurer,
                        t.invoice,
                        t.amount,
                        t.submittedAt,
                        t.status,
                      ].map((label) => (
                        <th className="p-2" key={label}>
                          {label}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {filteredClaims.map((claim) => (
                      <tr
                        className={`border-b border-line ${selected?.id === claim.id ? "bg-canvas" : ""}`}
                        key={claim.id}
                      >
                        <td className="p-2">
                          <button
                            className="font-medium text-primary hover:underline"
                            onClick={() => void openClaim(claim.id)}
                          >
                            {claim.claim_number}
                          </button>
                        </td>
                        <td className="p-2">{claim.patient_uhid}</td>
                        <td className="p-2">{claim.insurer_code}</td>
                        <td className="p-2">{claim.invoice_number}</td>
                        <td className="p-2">
                          {currency(claim.claimed_amount)}
                        </td>
                        <td className="p-2">
                          {claim.submitted_at
                            ? new Date(claim.submitted_at).toLocaleDateString(
                                language === "ur"
                                  ? "ur-IN"
                                  : language === "hi"
                                    ? "hi-IN"
                                    : language === "te"
                                      ? "te-IN"
                                      : "en-IN",
                                { timeZone: "Asia/Kolkata" },
                              )
                            : "—"}
                        </td>
                        <td className="p-2">
                          <StatusBadge
                            label={labelStatus(claim.status, language)}
                            tone={statusTone(claim.status)}
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState title={t.claims} description={t.emptyClaims} />
            )}
          </Card>
          {selected && (
            <Card className="space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h3 className="text-lg font-semibold">
                    {t.details}: {selected.claim_number}
                  </h3>
                  <p className="text-sm text-muted">
                    {selected.patient_uhid} · {selected.insurer_code} ·{" "}
                    {selected.is_cashless ? t.careType : t.reimbursement}
                  </p>
                </div>
                <StatusBadge
                  label={labelStatus(selected.status, language)}
                  tone={statusTone(selected.status)}
                />
              </div>
              <div className="grid gap-4 md:grid-cols-3">
                <div className="rounded-lg border border-line p-3">
                  <h4 className="font-medium">{t.invoiceDependency}</h4>
                  <p className="mt-1 text-sm">{selected.invoice_number}</p>
                  <p className="mt-2 text-xs text-muted">{t.invoiceNote}</p>
                </div>
                <div className="rounded-lg border border-line p-3">
                  <h4 className="font-medium">{t.preauthDependency}</h4>
                  {selectedPreauth ? (
                    <>
                      <p className="mt-1 text-sm">
                        {selectedPreauth.preauth_number} ·{" "}
                        {labelStatus(selectedPreauth.status, language)}
                      </p>
                      <p className="mt-1 text-xs text-muted">
                        {selectedPreauth.insurer_auth_reference || t.notLinked}
                      </p>
                    </>
                  ) : (
                    <p className="mt-1 text-sm text-muted">{t.notLinked}</p>
                  )}
                </div>
                <div className="rounded-lg border border-line p-3">
                  <h4 className="font-medium">{t.amount}</h4>
                  <p className="mt-1 text-lg font-semibold">
                    {currency(selected.claimed_amount)}
                  </p>
                  <p className="text-xs text-muted">
                    {t.approvedAmount}: {currency(selected.approved_amount)}
                  </p>
                </div>
              </div>
              <div className="grid gap-5 md:grid-cols-2">
                <section>
                  <h4 className="mb-2 font-medium">{t.documents}</h4>
                  {selected.documents.length ? (
                    <ul className="space-y-2">
                      {selected.documents.map((document) => (
                        <li
                          className="rounded border border-line p-3 text-sm"
                          key={document.id}
                        >
                          <strong>{document.document_number}</strong> ·{" "}
                          {document.title}
                          <span className="block text-xs text-muted">
                            {document.document_category} ·{" "}
                            {document.file_name || "—"}
                          </span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-sm text-muted">{t.noDocuments}</p>
                  )}
                </section>
                <section>
                  <h4 className="mb-2 font-medium">{t.settlement}</h4>
                  {selected.settlement ? (
                    <div className="space-y-1 text-sm">
                      <p>
                        <strong>{selected.settlement.settlement_number}</strong>{" "}
                        · {selected.settlement.settlement_date}
                      </p>
                      <p>
                        {t.approvedAmount}:{" "}
                        {currency(selected.settlement.approved_amount_snapshot)}
                      </p>
                      <p>
                        {t.amount}:{" "}
                        {currency(selected.settlement.settled_amount)}
                      </p>
                      <StatusBadge
                        label={labelStatus(
                          selected.settlement.finance_posting_status,
                          language,
                        )}
                        tone={statusTone(
                          selected.settlement.finance_posting_status,
                        )}
                      />
                    </div>
                  ) : (
                    <p className="text-sm text-muted">{t.noSettlement}</p>
                  )}
                  {selected.rejection_reason && (
                    <p className="mt-3 text-sm">
                      <strong>{t.rejectionReason}:</strong>{" "}
                      {selected.rejection_reason}
                    </p>
                  )}
                  <Button
                    className="mt-3"
                    variant="secondary"
                    onClick={() => void loadReconciliation(selected.id)}
                  >
                    Load invoice reconciliation
                  </Button>
                </section>
              </div>
              {reconciliation && (
                <section
                  className="rounded-lg border border-line p-3"
                  aria-label="Insurance invoice reconciliation"
                >
                  <h4 className="font-medium">
                    Invoice reconciliation ·{" "}
                    {reconciliation.reconciliation_status}
                  </h4>
                  <dl className="mt-2 grid gap-2 text-sm sm:grid-cols-2 lg:grid-cols-4">
                    {[
                      ["Invoice net amount", reconciliation.invoice_net_amount],
                      [
                        "Invoice balance due",
                        reconciliation.invoice_balance_due,
                      ],
                      [
                        "Net patient payments",
                        reconciliation.net_patient_payments,
                      ],
                      [
                        "Patient co-payment outstanding",
                        reconciliation.copay_outstanding,
                      ],
                      [
                        "Insurer receivable outstanding",
                        reconciliation.insurer_receivable_outstanding,
                      ],
                      [
                        "Residual unreconciled balance",
                        reconciliation.residual_unreconciled_balance,
                      ],
                    ].map(([label, value]) => (
                      <div key={label}>
                        <dt className="text-xs text-muted">{label}</dt>
                        <dd className="font-medium">{currency(value)}</dd>
                      </div>
                    ))}
                  </dl>
                </section>
              )}
              <div className="flex flex-wrap gap-2">
                <p className="w-full text-xs text-muted">
                  Record hospital-side workflow actions only. Payer responses
                  must be verified from the payer; this screen does not transmit
                  data externally.
                </p>
                {selected.status === "draft" && (
                  <Button
                    onClick={() =>
                      void act(`/insurance/claims/${selected.id}/submit/`, {
                        notes:
                          "Submitted through authorized hospital workflow.",
                      })
                    }
                  >
                    Submit claim
                  </Button>
                )}
                {["submitted", "under_review", "resubmitted"].includes(
                  selected.status,
                ) && (
                  <Button
                    onClick={() => {
                      const decision = window.prompt(
                        "Record verified payer decision: approved, query_raised, or rejected",
                      );
                      if (
                        ["approved", "query_raised", "rejected"].includes(
                          decision || "",
                        )
                      ) {
                        const approved = askAmount(
                          "Verified payer-approved amount; enter the documented amount, including 0.00 when applicable",
                        );
                        const copay = askAmount(
                          "Verified patient co-payment amount; enter the documented amount, including 0.00 when applicable",
                        );
                        const disallowed = askAmount(
                          "Verified disallowed amount; enter the documented amount, including 0.00 when applicable",
                        );
                        const notes = window.prompt(
                          "Notes from the verified payer response (required)",
                        );
                        if (
                          approved !== null &&
                          copay !== null &&
                          disallowed !== null &&
                          notes?.trim()
                        ) {
                          void act(`/insurance/claims/${selected.id}/review/`, {
                            decision,
                            approved_amount: approved,
                            patient_copay_amount: copay,
                            disallowed_amount: disallowed,
                            reason_or_notes: notes.trim(),
                          });
                        }
                      }
                    }}
                  >
                    Record verified payer response
                  </Button>
                )}
                {selected.status === "query_raised" && (
                  <Button
                    variant="secondary"
                    onClick={() => {
                      const notes = window.prompt(
                        "Required resubmission notes",
                      );
                      if (notes?.trim())
                        void act(`/insurance/claims/${selected.id}/resubmit/`, {
                          notes: notes.trim(),
                        });
                    }}
                  >
                    Resubmit claim
                  </Button>
                )}
                {selected.status === "approved" &&
                  Number(selected.patient_copay_amount) >
                    Number(selected.copay_collected_amount) && (
                    <Button
                      variant="secondary"
                      onClick={() => {
                        const amount = askAmount(
                          "Patient co-payment actually collected",
                        );
                        const method = window.prompt(
                          "Payment method: cash, card, upi, bank_transfer, or cheque",
                        );
                        const reference = window.prompt(
                          "Payment transaction reference (optional)",
                        );
                        if (
                          amount !== null &&
                          method &&
                          [
                            "cash",
                            "card",
                            "upi",
                            "bank_transfer",
                            "cheque",
                          ].includes(method)
                        ) {
                          void act(
                            `/insurance/claims/${selected.id}/collect-copay/`,
                            {
                              amount,
                              payment_method: method,
                              transaction_reference: reference?.trim() ?? "",
                            },
                          );
                        }
                      }}
                    >
                      Record collected co-payment
                    </Button>
                  )}
                {selected.status === "approved" && !selected.settlement && (
                  <Button
                    variant="secondary"
                    onClick={() => {
                      const amount = askAmount(
                        "Verified payer settlement amount",
                      );
                      const reference =
                        amount === null
                          ? null
                          : window.prompt("Payer remittance reference");
                      const settlementDate = reference
                        ? window.prompt("Payer settlement date (YYYY-MM-DD)")
                        : null;
                      const tds = settlementDate
                        ? askAmount(
                            "Verified TDS deducted amount; enter 0.00 if the remittance confirms no deduction",
                          )
                        : null;
                      const disallowed = tds
                        ? askAmount(
                            "Verified disallowed amount in this remittance; enter 0.00 if none",
                          )
                        : null;
                      if (
                        amount !== null &&
                        reference?.trim() &&
                        settlementDate?.trim() &&
                        tds !== null &&
                        disallowed !== null
                      )
                        void act(`/insurance/claims/${selected.id}/settle/`, {
                          settled_amount: amount,
                          tds_deducted_amount: tds,
                          disallowed_amount: disallowed,
                          payment_reference: reference.trim(),
                          settlement_date: settlementDate.trim(),
                        });
                    }}
                  >
                    Record verified settlement
                  </Button>
                )}
              </div>
              <section>
                <h4 className="mb-2 font-medium">{t.history}</h4>
                {selected.history_events.length ? (
                  <ol className="space-y-2 border-l border-line pl-4">
                    {selected.history_events.map((event) => (
                      <li className="text-sm" key={event.id}>
                        <strong>
                          {labelStatus(event.from_status || "draft", language)}{" "}
                          → {labelStatus(event.to_status, language)}
                        </strong>
                        <span className="ml-2 text-muted">
                          · {event.actor ?? "—"}
                        </span>
                        {event.notes && (
                          <p className="text-xs text-muted">{event.notes}</p>
                        )}
                        <p className="text-xs text-muted">
                          {new Date(event.occurred_at).toLocaleString(
                            language === "ur"
                              ? "ur-IN"
                              : language === "hi"
                                ? "hi-IN"
                                : language === "te"
                                  ? "te-IN"
                                  : "en-IN",
                            { timeZone: "Asia/Kolkata" },
                          )}
                        </p>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <p className="text-sm text-muted">{t.noHistory}</p>
                )}
              </section>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
