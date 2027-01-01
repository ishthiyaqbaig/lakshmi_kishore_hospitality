import { PayerClearance } from "../billing/PayerClearance";
import { useCallback, useEffect, useMemo, useState } from "react";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import { getInsuranceClaimReconciliation, getInsuranceClaimStatusReport, getInsuranceClaim, listInsuranceClaims, listInsurancePreAuthorizations, runInsuranceAction } from "./api";
import type { InsuranceClaim, InsurancePreAuthorization } from "./types";

const COPY = {
  en: {
    title: "Insurance claims", notice: "Hospital insurance records · No external payer connection", noticeBody: "Claims and authorizations are read from the hospital system. This screen does not contact insurers or create payer responses.",
    overview: "Claims overview", claims: "Claims", authorizations: "Pre-authorizations", open: "Open claims", submitted: "Submitted", approved: "Approved or settled", refresh: "Refresh", loading: "Loading insurance records…", error: "Unable to load insurance records.", retry: "Retry", emptyClaims: "No insurance claims are recorded.", emptyPreauths: "No pre-authorization requests are recorded.", claimNumber: "Claim number", patient: "Patient / UHID", insurer: "Insurer / TPA", invoice: "Invoice", amount: "Claimed amount", status: "Status", allStatuses: "All statuses", submittedAt: "Submitted", requested: "Requested amount", approvedAmount: "Approved amount", authReference: "Insurer reference", justification: "Clinical justification", details: "Claim details", invoiceDependency: "Billing dependency", invoiceNote: "This claim is linked to the canonical invoice. Claim creation enforces invoice and policy validation.", preauthDependency: "Pre-authorization dependency", notLinked: "No pre-authorization linked", documents: "Supporting documents", history: "Status history", settlement: "Settlement", noDocuments: "No supporting documents attached.", noHistory: "No status events recorded.", noSettlement: "No settlement recorded.", decisionNotes: "Decision notes", rejectionReason: "Rejection reason", careType: "Cashless", reimbursement: "Reimbursement", view: "View details", overviewAction: "Review claims", preauthAction: "Review pre-authorizations", count: "Records", stale: "Record status reflects the latest hospital-system response stored for this claim.",
  },
  te: {
    title: "బీమా క్లెయిమ్‌లు", notice: "ఆసుపత్రి బీమా రికార్డులు · బాహ్య బీమా అనుసంధానం లేదు", noticeBody: "క్లెయిమ్‌లు మరియు ముందస్తు అనుమతులు ఆసుపత్రి వ్యవస్థ నుంచి చదవబడతాయి. ఈ పేజీ బీమా సంస్థలను సంప్రదించదు లేదా స్పందనలను సృష్టించదు.",
    overview: "క్లెయిమ్‌ల అవలోకనం", claims: "క్లెయిమ్‌లు", authorizations: "ముందస్తు అనుమతులు", open: "తెరిచి ఉన్న క్లెయిమ్‌లు", submitted: "సమర్పించినవి", approved: "ఆమోదించినవి లేదా పరిష్కరించినవి", refresh: "రిఫ్రెష్", loading: "బీమా రికార్డులు లోడ్ అవుతున్నాయి…", error: "బీమా రికార్డులు లోడ్ కాలేదు.", retry: "మళ్లీ ప్రయత్నించండి", emptyClaims: "బీమా క్లెయిమ్‌లు నమోదు కాలేదు.", emptyPreauths: "ముందస్తు అనుమతి అభ్యర్థనలు నమోదు కాలేదు.", claimNumber: "క్లెయిమ్ నంబర్", patient: "రోగి / UHID", insurer: "బీమా సంస్థ / TPA", invoice: "ఇన్వాయిస్", amount: "క్లెయిమ్ మొత్తం", status: "స్థితి", allStatuses: "అన్ని స్థితులు", submittedAt: "సమర్పించిన తేదీ", requested: "అభ్యర్థించిన మొత్తం", approvedAmount: "ఆమోదించిన మొత్తం", authReference: "బీమా సంస్థ సూచన", justification: "వైద్య కారణం", details: "క్లెయిమ్ వివరాలు", invoiceDependency: "బిల్లింగ్ ఆధారిత అంశం", invoiceNote: "ఈ క్లెయిమ్ ఆసుపత్రి ఇన్వాయిస్‌కు అనుసంధానమై ఉంది. క్లెయిమ్ సృష్టించే సమయంలో ఇన్వాయిస్ మరియు పాలసీ ధృవీకరణ జరుగుతుంది.", preauthDependency: "ముందస్తు అనుమతి", notLinked: "ముందస్తు అనుమతి అనుసంధానం లేదు", documents: "ఆధార పత్రాలు", history: "స్థితి చరిత్ర", settlement: "పరిష్కారం", noDocuments: "ఆధార పత్రాలు జోడించలేదు.", noHistory: "స్థితి సంఘటనలు నమోదు కాలేదు.", noSettlement: "పరిష్కారం నమోదు కాలేదు.", decisionNotes: "నిర్ణయ గమనికలు", rejectionReason: "తిరస్కరణ కారణం", careType: "క్యాష్‌లెస్", reimbursement: "రీయింబర్స్‌మెంట్", view: "వివరాలు చూడండి", overviewAction: "క్లెయిమ్‌లను సమీక్షించండి", preauthAction: "ముందస్తు అనుమతులను సమీక్షించండి", count: "రికార్డులు", stale: "ఈ స్థితి ఆసుపత్రి వ్యవస్థలో నిల్వైన తాజా స్పందనను చూపుతుంది.",
  },
  hi: {
    title: "बीमा दावे", notice: "अस्पताल बीमा रिकॉर्ड · बाहरी बीमाकर्ता से कनेक्शन नहीं", noticeBody: "दावे और पूर्व-अनुमतियाँ अस्पताल प्रणाली से पढ़ी जाती हैं। यह स्क्रीन बीमाकर्ता से संपर्क या जवाब नहीं बनाती।",
    overview: "दावों का सारांश", claims: "दावे", authorizations: "पूर्व-अनुमतियाँ", open: "खुले दावे", submitted: "जमा किए गए", approved: "स्वीकृत या निपटाए गए", refresh: "रीफ़्रेश", loading: "बीमा रिकॉर्ड लोड हो रहे हैं…", error: "बीमा रिकॉर्ड लोड नहीं हुए।", retry: "फिर प्रयास करें", emptyClaims: "कोई बीमा दावा दर्ज नहीं है।", emptyPreauths: "पूर्व-अनुमति अनुरोध दर्ज नहीं हैं।", claimNumber: "दावा संख्या", patient: "मरीज़ / UHID", insurer: "बीमाकर्ता / TPA", invoice: "इनवॉइस", amount: "दावे की राशि", status: "स्थिति", allStatuses: "सभी स्थितियाँ", submittedAt: "जमा किया गया", requested: "अनुरोधित राशि", approvedAmount: "स्वीकृत राशि", authReference: "बीमाकर्ता संदर्भ", justification: "चिकित्सीय कारण", details: "दावे का विवरण", invoiceDependency: "बिलिंग निर्भरता", invoiceNote: "यह दावा अस्पताल के मूल इनवॉइस से जुड़ा है। दावा बनाते समय इनवॉइस और पॉलिसी सत्यापित होते हैं।", preauthDependency: "पूर्व-अनुमति निर्भरता", notLinked: "कोई पूर्व-अनुमति जुड़ी नहीं", documents: "सहायक दस्तावेज़", history: "स्थिति इतिहास", settlement: "निपटान", noDocuments: "सहायक दस्तावेज़ संलग्न नहीं हैं।", noHistory: "स्थिति घटनाएँ दर्ज नहीं हैं।", noSettlement: "निपटान दर्ज नहीं है।", decisionNotes: "निर्णय नोट", rejectionReason: "अस्वीकृति का कारण", careType: "कैशलेस", reimbursement: "प्रतिपूर्ति", view: "विवरण देखें", overviewAction: "दावों की समीक्षा करें", preauthAction: "पूर्व-अनुमतियाँ देखें", count: "रिकॉर्ड", stale: "स्थिति अस्पताल प्रणाली में सहेजे गए नवीनतम जवाब को दिखाती है।",
  },
  ur: {
    title: "انشورنس کلیمز", notice: "ہسپتال انشورنس ریکارڈ · بیمہ کنندہ سے بیرونی رابطہ نہیں", noticeBody: "کلیمز اور پیشگی منظوری ہسپتال کے نظام سے پڑھی جاتی ہے۔ یہ صفحہ بیمہ کنندہ سے رابطہ یا جواب تیار نہیں کرتا۔",
    overview: "کلیمز کا خلاصہ", claims: "کلیمز", authorizations: "پیشگی منظوری", open: "کھلے کلیمز", submitted: "جمع شدہ", approved: "منظور یا طے شدہ", refresh: "ریفریش", loading: "انشورنس ریکارڈ لوڈ ہو رہے ہیں…", error: "انشورنس ریکارڈ لوڈ نہیں ہو سکے۔", retry: "دوبارہ کوشش کریں", emptyClaims: "کوئی انشورنس کلیم درج نہیں۔", emptyPreauths: "پیشگی منظوری کی درخواست درج نہیں۔", claimNumber: "کلیم نمبر", patient: "مریض / UHID", insurer: "بیمہ کنندہ / TPA", invoice: "انوائس", amount: "کلیم رقم", status: "حیثیت", allStatuses: "تمام حالتیں", submittedAt: "جمع شدہ", requested: "درخواست کردہ رقم", approvedAmount: "منظور شدہ رقم", authReference: "بیمہ کنندہ حوالہ", justification: "طبی وجہ", details: "کلیم کی تفصیل", invoiceDependency: "بلنگ انحصار", invoiceNote: "یہ کلیم ہسپتال کی اصل انوائس سے منسلک ہے۔ کلیم بناتے وقت انوائس اور پالیسی کی جانچ ہوتی ہے۔", preauthDependency: "پیشگی منظوری", notLinked: "کوئی پیشگی منظوری منسلک نہیں", documents: "معاون دستاویزات", history: "حیثیت کی تاریخ", settlement: "تصفیہ", noDocuments: "معاون دستاویزات منسلک نہیں۔", noHistory: "حیثیت کی کوئی کارروائی درج نہیں۔", noSettlement: "تصفیہ درج نہیں۔", decisionNotes: "فیصلے کے نوٹس", rejectionReason: "مسترد کرنے کی وجہ", careType: "کیش لیس", reimbursement: "واپسی", view: "تفصیل دیکھیں", overviewAction: "کلیمز کا جائزہ لیں", preauthAction: "پیشگی منظوری دیکھیں", count: "ریکارڈ", stale: "حیثیت ہسپتال کے نظام میں محفوظ تازہ جواب دکھاتی ہے۔",
  },
} satisfies Record<DashboardLanguage, Record<string, string>>;

const STATUS_COPY: Record<DashboardLanguage, Record<string, string>> = {
  en: { draft: "Draft", submitted: "Submitted", under_review: "Under review", query_raised: "Query raised", approved: "Approved", partially_approved: "Partially approved", rejected: "Rejected", resubmitted: "Resubmitted", settled: "Settled", closed: "Closed", cancelled: "Cancelled", requested: "Requested" },
  te: { draft: "ముసాయిదా", submitted: "సమర్పించబడింది", under_review: "సమీక్షలో ఉంది", query_raised: "ప్రశ్న లేవనెత్తారు", approved: "ఆమోదించబడింది", partially_approved: "పాక్షికంగా ఆమోదించబడింది", rejected: "తిరస్కరించబడింది", resubmitted: "మళ్లీ సమర్పించబడింది", settled: "పరిష్కరించబడింది", closed: "మూసివేయబడింది", cancelled: "రద్దు చేయబడింది", requested: "అభ్యర్థించబడింది" },
  hi: { draft: "मसौदा", submitted: "जमा किया गया", under_review: "समीक्षाधीन", query_raised: "जानकारी माँगी गई", approved: "स्वीकृत", partially_approved: "आंशिक स्वीकृत", rejected: "अस्वीकृत", resubmitted: "फिर से जमा", settled: "निपटाया गया", closed: "बंद", cancelled: "रद्द", requested: "अनुरोधित" },
  ur: { draft: "مسودہ", submitted: "جمع شدہ", under_review: "جائزے میں", query_raised: "سوال اٹھایا گیا", approved: "منظور", partially_approved: "جزوی منظور", rejected: "مسترد", resubmitted: "دوبارہ جمع", settled: "طے شدہ", closed: "بند", cancelled: "منسوخ", requested: "درخواست شدہ" },
};
const labelStatus = (status: string, language: DashboardLanguage) => STATUS_COPY[language][status] ?? status.replaceAll("_", " ");
const statusTone = (status: string) => ["approved", "settled", "closed", "partially_approved"].includes(status) ? "ok" : ["rejected", "cancelled"].includes(status) ? "error" : ["draft", "query_raised", "requested"].includes(status) ? "warn" : "neutral";

function ReconcileClaim({id}: {id: string}) {
  const [result, setResult] = useState<Awaited<ReturnType<typeof getInsuranceClaimReconciliation>>>();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  async function load() {
    setResult(undefined);
    setBusy(true);
    setFailed(false);
    try {
      setResult(await getInsuranceClaimReconciliation(id));
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }
  return <section className="space-y-2">
    <Button type="button" variant="secondary" disabled={busy} onClick={load}>
      {busy ? "Reconciling..." : "Reconcile with invoice"}
    </Button>
    {failed && <p role="alert">Unable to reconcile this claim. Check access and retry.</p>}
    {result && <>
      <h4>{result.invoice_number} / {result.currency} / {result.reconciliation_status.replaceAll("_", " ")}</h4>
      <dl className="grid gap-3 sm:grid-cols-3">
        {Object.entries({
          "Invoice total": result.invoice_net_amount,
          "Invoice balance": result.invoice_balance_due,
          "After notes and advances": result.collectible_amount ?? "Unavailable",
          "Payer shortfall at settlement": result.settlement_shortfall ?? "Unavailable",
          "Net patient payments": result.net_patient_payments,
          "Copay outstanding": result.copay_outstanding,
          "Payer approved": result.approved_amount,
          "Payer settled": result.settled_amount,
          "TDS deducted": result.tds_deducted_amount,
          "Disallowed": result.disallowed_amount,
          "Insurer receivable": result.insurer_receivable_outstanding,
          "Unreconciled": result.residual_unreconciled_balance,
        }).map(([label, amount]) => <div key={label}><dt>{label}</dt><dd>{amount}</dd></div>)}
      </dl>
      {result.reconciliation_status === "balance_mismatch" &&
        <p role="alert">Payment history differs from the invoice. Reconcile before collecting.</p>}
      {result.dispute_state && <p>Dispute status {result.dispute_state.replaceAll("_", " ")}</p>}
      {result.reconciliation_status === "shortfall_or_pending_bil_adjustment" &&
        <p role="status">Review the shortfall with Billing before allocating a balance to the patient.</p>}
    </>}
  </section>;
}

function ClaimSummary() {
  const [report, setReport] = useState<Awaited<ReturnType<typeof getInsuranceClaimStatusReport>>>();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const invalid = Boolean(start || end) && (!start || !end || start > end);
  async function refresh() {
    setBusy(true);
    setFailed(false);
    setReport(undefined);
    try {
      setReport(await getInsuranceClaimStatusReport(start ? {expiry_from: start, expiry_to: end} : undefined));
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }
  return <section className="space-y-2">
    <fieldset disabled={busy} className="flex flex-wrap gap-3 text-sm">
      <legend>Optional policy expiry period. Claim totals cover all dates.</legend>
      <label>From <input type="date" value={start} onChange={e => {setStart(e.target.value); setReport(undefined);}} /></label>
      <label>Through <input type="date" value={end} onChange={e => {setEnd(e.target.value); setReport(undefined);}} /></label>
    </fieldset>
    {invalid && <p role="alert">Enter both dates in chronological order.</p>}
    <Button disabled={busy || invalid} onClick={refresh}>{busy ? "Loading..." : "Run hospital claims report"}</Button>
    {failed && <p role="alert">Claims report unavailable. Check report access and retry.</p>}
    {report && <div className="overflow-x-auto">
      <p>Approved {report.approved_amount} / Settled {report.settled_amount}</p>
      <table className="w-full text-left"><thead><tr>
        <th>Status</th><th>Claims</th><th>Claimed</th><th>Receivable</th>
      </tr></thead><tbody>{report.by_status.map(row => <tr key={row.status}>
        <th scope="row">{row.status}</th><td>{row.count}</td>
        <td>{row.claimed_amount}</td><td>{row.receivable_amount}</td>
      </tr>)}</tbody><tfoot><tr><th>Total</th><td>{report.total_claims}</td>
        <td>{report.claimed_amount}</td><td>{report.receivable_amount}</td></tr></tfoot></table>
      {(["by_insurer", "by_tpa"] as const).map(group => <table key={group} className="mt-4 w-full text-left">
        <caption>{group === "by_insurer" ? "Claims by insurer" : "Claims by TPA"}</caption>
        <thead><tr><th>Provider</th><th>Claims</th><th>Claimed</th><th>Settled</th><th>Disallowed</th><th>Receivable</th></tr></thead>
        <tbody>{report[group].map(row => <tr key={row.id ?? "none"}>
          <th scope="row">{row.name}</th><td>{row.count}</td><td>{row.claimed}</td>
          <td>{row.settled}</td><td>{row.disallowed}</td><td>{row.outstanding}</td>
        </tr>)}</tbody>
      </table>)}
      {report.policy_expiries && <div className="mt-4">
        <h3>Policy expiries by date and status</h3>
        {!report.policy_expiries.length && <p>No policies expire in this period.</p>}
        {report.policy_expiries.map(row => <p key={row.valid_to + row.status}>
          {row.valid_to} / {row.status} / {row.count}
        </p>)}
      </div>}
    </div>}
  </section>;
}

export function InsuranceWorkspace({ activeTab, language, onNavigateTab }: { activeTab: string; language: DashboardLanguage; onNavigateTab: (tab: string) => void }) {
  const t = COPY[language];
  const [claims, setClaims] = useState<InsuranceClaim[] | null>(null);
  const [preAuthorizations, setPreAuthorizations] = useState<InsurancePreAuthorization[] | null>(null);
  const [selected, setSelected] = useState<InsuranceClaim | null>(null);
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
      setSelected((current) => claimRows.find((claim) => claim.id === current?.id) ?? null);
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const filteredClaims = useMemo(
    () => (claims ?? []).filter((claim) => filter === "all" || claim.status === filter),
    [claims, filter],
  );
  const selectedPreauth = preAuthorizations?.find((item) => item.id === selected?.preauth) ?? null;
  const currency = (value: string) => new Intl.NumberFormat(language === "ur" ? "ur-IN" : language === "hi" ? "hi-IN" : language === "te" ? "te-IN" : "en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 }).format(Number(value || 0));

  const openCount = (claims ?? []).filter((claim) => !["approved", "settled", "rejected", "closed"].includes(claim.status)).length;
  const submittedCount = (claims ?? []).filter((claim) => ["submitted", "under_review", "resubmitted"].includes(claim.status)).length;
  const approvedCount = (claims ?? []).filter((claim) => ["approved", "settled"].includes(claim.status)).length;

  async function openClaim(id: string) {
    try {
      const claim = await getInsuranceClaim(id);
      setSelected(claim);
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

  function askAmount(label: string, fallback: string) {
    const value = window.prompt(`${label} (INR)`, fallback);
    return value === null ? null : value.trim();
  }

  const history = selected?.history_events ?? [];
  const lastDispute = history.filter(row => row.event_type.startsWith("dispute_")).slice(-1)[0];
  const shortfall = history.find(row => row.event_type === "settled")?.snapshot_json?.settlement_review?.shortfall;
  function dispute(action: string) {
    const reference = window.prompt("Unique dispute evidence reference")?.trim();
    if (!selected || !reference) return;
    const notes = window.prompt("Document the payer response or discrepancy. Do not include patient identifiers.")?.trim();
    if (notes) void act(`/insurance/claims/${selected.id}/disputes/`, {action, reference, notes});
  }

  if (loading) return <LoadingState message={t.loading} />;
  if (error && claims === null) return <ErrorState message={t.error} onRetry={() => void load()} />;

  return <div className="space-y-4">
    <PayerClearance module="insurance"/>
    <Card className="flex flex-wrap items-center justify-between gap-3 border-indigo-300 bg-indigo-50 text-indigo-950 dark:bg-indigo-950 dark:text-indigo-100">
      <div><p className="text-xs font-bold tracking-wide">{t.notice}</p><p className="mt-1 text-sm">{t.noticeBody}</p></div>
      <Button variant="secondary" onClick={() => void load()}>{t.refresh}</Button>
    </Card>
    {error && <p className="text-sm text-red-700" role="alert">{t.error}</p>}
    {activeTab === "Overview" ? <Card className="space-y-4">
      <ClaimSummary key={loading ? "refresh" : "ready"} />
      <div><h2 className="text-lg font-semibold">{t.overview}</h2><p className="text-sm text-muted">{t.stale}</p></div>
      <div className="grid gap-3 sm:grid-cols-3">{[[t.open, openCount], [t.submitted, submittedCount], [t.approved, approvedCount]].map(([label, value]) => <div className="rounded-lg border border-line p-4" key={String(label)}><p className="text-sm text-muted">{label}</p><p className="mt-1 text-2xl font-semibold">{value}</p></div>)}</div>
      <div className="flex flex-wrap gap-2"><Button onClick={() => onNavigateTab("Claims")}>{t.overviewAction}</Button><Button variant="secondary" onClick={() => onNavigateTab("Authorizations")}>{t.preauthAction}</Button></div>
    </Card> : activeTab === "Authorizations" ? <Card className="space-y-3">
      <h2 className="font-semibold">{t.authorizations}</h2>
      {preAuthorizations?.length ? <div className="overflow-x-auto"><table className="w-full min-w-[1050px] text-left text-sm"><thead><tr className="border-b border-line">{[t.claimNumber, t.patient, t.insurer, t.justification, t.requested, t.approvedAmount, t.status, "Actions"].map((label) => <th className="p-2" key={label}>{label}</th>)}</tr></thead><tbody>{preAuthorizations.map((preauth) => <tr className="border-b border-line" key={preauth.id}><td className="p-2 font-medium">{preauth.preauth_number}</td><td className="p-2">{preauth.patient_uhid}</td><td className="p-2">{preauth.insurer_code}{preauth.tpa ? ` · ${preauth.tpa}` : ""}</td><td className="max-w-xs p-2">{preauth.clinical_justification}</td><td className="p-2">{currency(preauth.requested_amount)}</td><td className="p-2">{currency(preauth.approved_amount)}</td><td className="p-2"><StatusBadge label={labelStatus(preauth.status, language)} tone={statusTone(preauth.status)} /></td><td className="p-2"><div className="flex gap-2">{["requested", "draft", "query_raised"].includes(preauth.status) && <Button variant="secondary" onClick={() => void act(`/insurance/preauths/${preauth.id}/submit/`)}>Record submission</Button>}{preauth.eligibility_record && <Button variant="secondary" onClick={() => {
          if (window.confirm("Check eligibility using the configured payer connection?")) void act(`/insurance/eligibilities/${preauth.eligibility_record}/verify-external/`);
        }}>Verify eligibility</Button>}
        {preauth.status === "submitted" && <Button variant="secondary" onClick={() => {
          if (window.confirm("Send this submitted request through the configured payer connection?")) void act(`/insurance/preauths/${preauth.id}/submit/`, {dispatch:true});
        }}>Send to payer</Button>}
        {["submitted", "under_review"].includes(preauth.status) && <Button onClick={() => { const approved = askAmount("Verified approved amount", preauth.requested_amount); const reference = approved && window.prompt("Verified authorization reference")?.trim();
          if (approved && reference) void act(`/insurance/preauths/${preauth.id}/decide/`, { decision: Number(approved) < Number(preauth.requested_amount) ? "partially_approved" : "approved", insurer_auth_reference: reference, approved_amount: approved, decision_notes: "Operator recorded payer response; no external connection used." }); }}>Record approval</Button>}</div></td></tr>)}</tbody></table><p className="mt-2 text-xs text-muted">Verify eligibility and Send to payer require a configured connection. Delivery does not approve coverage.</p></div> : <EmptyState title={t.authorizations} description={t.emptyPreauths} />}
    </Card> : <div className="space-y-4">
      <Card className="space-y-4"><div className="flex flex-wrap items-end justify-between gap-3"><div><h2 className="font-semibold">{t.claims}</h2><p className="text-xs text-muted">{t.count}: {claims?.length ?? 0}</p></div><label className="flex min-w-48 flex-col gap-1 text-sm"><span>{t.status}</span><select className="rounded border border-line bg-canvas p-2" value={filter} onChange={(event) => setFilter(event.target.value)}><option value="all">{t.allStatuses}</option>{[...new Set((claims ?? []).map((claim) => claim.status))].map((status) => <option key={status} value={status}>{labelStatus(status, language)}</option>)}</select></label></div>
        {filteredClaims.length ? <div className="overflow-x-auto"><table className="w-full min-w-[850px] text-left text-sm"><thead><tr className="border-b border-line">{[t.claimNumber, t.patient, t.insurer, t.invoice, t.amount, t.submittedAt, t.status].map((label) => <th className="p-2" key={label}>{label}</th>)}</tr></thead><tbody>{filteredClaims.map((claim) => <tr className={`border-b border-line ${selected?.id === claim.id ? "bg-canvas" : ""}`} key={claim.id}><td className="p-2"><button className="font-medium text-primary hover:underline" onClick={() => void openClaim(claim.id)}>{claim.claim_number}</button></td><td className="p-2">{claim.patient_uhid}</td><td className="p-2">{claim.insurer_code}</td><td className="p-2">{claim.invoice_number}</td><td className="p-2">{currency(claim.claimed_amount)}</td><td className="p-2">{claim.submitted_at ? new Date(claim.submitted_at).toLocaleDateString(language === "ur" ? "ur-IN" : language === "hi" ? "hi-IN" : language === "te" ? "te-IN" : "en-IN", { timeZone: "Asia/Kolkata" }) : "—"}</td><td className="p-2"><StatusBadge label={labelStatus(claim.status, language)} tone={statusTone(claim.status)} /></td></tr>)}</tbody></table></div> : <EmptyState title={t.claims} description={t.emptyClaims} />}
      </Card>
      {selected && <Card className="space-y-4"><div className="flex flex-wrap items-start justify-between gap-3"><div><h3 className="text-lg font-semibold">{t.details}: {selected.claim_number}</h3><p className="text-sm text-muted">{selected.patient_uhid} · {selected.insurer_code} · {selected.is_cashless ? t.careType : t.reimbursement}</p></div><StatusBadge label={labelStatus(selected.status, language)} tone={statusTone(selected.status)} /></div>
        <ReconcileClaim key={selected.id + ":" + selected.version + ":" + history.length} id={selected.id} />
        {selected.settlement && (Number(shortfall) > 0 || Number(selected.disallowed_amount) > 0) &&
          <section className="space-y-2"><h4>Settlement dispute</h4>
            <p>Evidence only. Closing a dispute does not change the invoice or post a write-off.</p>
            {lastDispute && lastDispute.event_type !== "dispute_closed" ? <>
              <Button onClick={() => dispute("updated")}>Add evidence</Button>
              <Button onClick={() => dispute("closed")}>Record independent closure</Button>
            </> : <Button onClick={() => dispute("opened")}>Open dispute</Button>}
          </section>}
        <div className="grid gap-4 md:grid-cols-3"><div className="rounded-lg border border-line p-3"><h4 className="font-medium">{t.invoiceDependency}</h4><p className="mt-1 text-sm">{selected.invoice_number}</p><p className="mt-2 text-xs text-muted">{t.invoiceNote}</p></div><div className="rounded-lg border border-line p-3"><h4 className="font-medium">{t.preauthDependency}</h4>{selectedPreauth ? <><p className="mt-1 text-sm">{selectedPreauth.preauth_number} · {labelStatus(selectedPreauth.status, language)}</p><p className="mt-1 text-xs text-muted">{selectedPreauth.insurer_auth_reference || t.notLinked}</p></> : <p className="mt-1 text-sm text-muted">{t.notLinked}</p>}</div><div className="rounded-lg border border-line p-3"><h4 className="font-medium">{t.amount}</h4><p className="mt-1 text-lg font-semibold">{currency(selected.claimed_amount)}</p><p className="text-xs text-muted">{t.approvedAmount}: {currency(selected.approved_amount)}</p></div></div>
        <div className="grid gap-5 md:grid-cols-2"><section><h4 className="mb-2 font-medium">{t.documents}</h4>{selected.documents.length ? <ul className="space-y-2">{selected.documents.map((document) => <li className="rounded border border-line p-3 text-sm" key={document.id}><strong>{document.document_number}</strong> · {document.title}<span className="block text-xs text-muted">{document.document_category} · {document.file_name || "—"}</span></li>)}</ul> : <p className="text-sm text-muted">{t.noDocuments}</p>}</section><section><h4 className="mb-2 font-medium">{t.settlement}</h4>{selected.settlement ? <div className="space-y-1 text-sm"><p><strong>{selected.settlement.settlement_number}</strong> · {selected.settlement.settlement_date}</p><p>{t.approvedAmount}: {currency(selected.settlement.approved_amount_snapshot)}</p><p>{t.amount}: {currency(selected.settlement.settled_amount)}</p><StatusBadge label={labelStatus(selected.settlement.finance_posting_status, language)} tone={statusTone(selected.settlement.finance_posting_status)} /></div> : <p className="text-sm text-muted">{t.noSettlement}</p>}{selected.rejection_reason && <p className="mt-3 text-sm"><strong>{t.rejectionReason}:</strong> {selected.rejection_reason}</p>}</section></div>
        <div className="flex flex-wrap gap-2"><p className="w-full text-xs text-muted">Record hospital-side workflow actions only. Payer responses must be verified from the payer; this screen does not transmit data externally.</p>{selected.status === "draft" && <Button onClick={() => void act(`/insurance/claims/${selected.id}/submit/`, { notes: "Submitted through authorized hospital workflow." })}>Submit claim</Button>}{["submitted", "under_review", "resubmitted"].includes(selected.status) && <Button onClick={() => { const decision = window.prompt("Record verified payer decision: approved, query_raised, or rejected"); if (!decision || !["approved", "query_raised", "rejected"].includes(decision)) return;
          const amounts: Record<string, string> = {};
          if (decision === "approved") {
            for (const [field, label] of [["approved_amount","Payer approved"],["patient_copay_amount","Patient co-pay"],["disallowed_amount","Disallowed at review"]]) {
              const amount = askAmount(label, "");
              if (!amount) return;
              amounts[field] = amount;
            }
          }
          const notes = window.prompt("Verified payer response or query details")?.trim();
          if (notes) void act(`/insurance/claims/${selected.id}/review/`, {decision, ...amounts, reason_or_notes: notes}); }}>Record verified payer response</Button>}{selected.status === "query_raised" && <Button variant="secondary" onClick={() => { const notes = window.prompt("Required resubmission notes"); if (notes?.trim()) void act(`/insurance/claims/${selected.id}/resubmit/`, { notes: notes.trim() }); }}>Resubmit claim</Button>}{selected.status === "approved" && !selected.settlement && <Button variant="secondary" onClick={() => { const amount = askAmount("Verified settled amount", selected.approved_amount); const reference = amount === null ? null : window.prompt("Payer remittance reference"); const settlementDate = reference ? window.prompt("Payer settlement date (YYYY-MM-DD)") : null; if (!amount || !reference?.trim() || !settlementDate?.trim()) return;
          const withheld = askAmount("TDS per remittance", "");
          const additional = withheld && askAmount("Additional disallowance at settlement only", "");
          if (withheld && additional) void act(`/insurance/claims/${selected.id}/settle/`, { settled_amount: amount, tds_deducted_amount: withheld, disallowed_amount: additional, payment_reference: reference.trim(), settlement_date: settlementDate.trim() }); }}>Record verified settlement</Button>}</div>
        <section><h4 className="mb-2 font-medium">{t.history}</h4>{selected.history_events.length ? <ol className="space-y-2 border-l border-line pl-4">{selected.history_events.map((event) => <li className="text-sm" key={event.id}><strong>{labelStatus(event.from_status || "draft", language)} → {labelStatus(event.to_status, language)}</strong><span className="ml-2 text-muted">· {event.actor ?? "—"}</span>{event.notes && <p className="text-xs text-muted">{event.notes}</p>}<p className="text-xs text-muted">{new Date(event.occurred_at).toLocaleString(language === "ur" ? "ur-IN" : language === "hi" ? "hi-IN" : language === "te" ? "te-IN" : "en-IN", { timeZone: "Asia/Kolkata" })}</p></li>)}</ol> : <p className="text-sm text-muted">{t.noHistory}</p>}</section>
      </Card>}
    </div>}
  </div>;
}
