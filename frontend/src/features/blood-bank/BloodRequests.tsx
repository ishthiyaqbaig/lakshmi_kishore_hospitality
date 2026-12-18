import { useEffect, useRef, useState, type FormEvent } from "react";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import {
  buildBloodRequestQuery,
  extractBloodBankErrorMessage,
  formatBloodRequestStatus,
  type BloodRequest,
  type BloodRequestPriority,
} from "./types";

const COPY = {
  en: {
    title: "Blood component requests",
    notice:
      "Requests are held in intake review status. Screening, crossmatch, reservation and issue require approved clinical policies.",
    component: "Requested component",
    quantity: "Quantity",
    indication: "Clinical indication",
    priority: "Priority",
    routine: "Routine",
    urgent: "Urgent",
    allPriorities: "All priorities",
    searchPlaceholder: "Search UHID, encounter, component, clinician",
    filterLabel: "Priority filter",
    applySearch: "Search",
    clearFilters: "Clear",
    submit: "Submit request",
    submitting: "Submitting…",
    saved: "Request recorded for review.",
    validationError: "Enter a non-blank component, indication, and quantity between 1 and 32767.",
    submitError: "Unable to confirm submission. Retry with the same details.",
    loadError: "Unable to load requests.",
    noRequests: "No requests to display.",
    pending: "Pending review (intake only)",
    viewDetails: "View details",
    hideDetails: "Hide details",
    detailTitle: "Request details",
    requestIdLabel: "Request ID",
    statusLabel: "Queue state",
    patientLabel: "Patient UHID",
    encounterLabel: "Encounter",
    clinicianLabel: "Requested by",
    createdLabel: "Requested at",
    detailBlockedNote:
      "Approval, compatibility testing, reservation and blood issue transitions are unavailable pending clinical governance.",
    totalLabel: "Total requests",
    pageLabel: "Page",
    ofLabel: "of",
    previous: "Previous",
    next: "Next",
  },
  te: {
    title: "రక్త భాగాల అభ్యర్థనలు",
    notice:
      "అభ్యర్థనలు సమీక్ష దశలో ఉంచబడతాయి. స్క్రీనింగ్, క్రాస్‌మ్యాచింగ్, రిజర్వేషన్ మరియు జారీకి ఆమోదిత విధానాలు అవసరం.",
    component: "కోరిన రక్త భాగం",
    quantity: "పరిమాణం",
    indication: "వైద్య కారణం",
    priority: "ప్రాధాన్యత",
    routine: "సాధారణం",
    urgent: "అత్యవసరం",
    allPriorities: "అన్ని ప్రాధాన్యతలు",
    searchPlaceholder: "UHID, ఎన్‌కౌంటర్, భాగం లేదా వైద్యుడి ద్వారా శోధించండి",
    filterLabel: "ప్రాధాన్యత ఫిల్టర్",
    applySearch: "శోధించండి",
    clearFilters: "క్లియర్",
    submit: "అభ్యర్థన పంపండి",
    submitting: "పంపుతోంది…",
    saved: "అభ్యర్థన సమీక్ష కోసం నమోదు చేయబడింది.",
    validationError: "దయచేసి సరైన భాగం, కారణం మరియు 1-32767 పరిమాణం నమోదు చేయండి.",
    submitError: "అభ్యర్థనను నిర్ధారించలేకపోయాం. అదే వివరాలతో మళ్లీ ప్రయత్నించండి.",
    loadError: "అభ్యర్థనలను లోడ్ చేయలేకపోయాం.",
    noRequests: "చూపించడానికి అభ్యర్థనలు లేవు.",
    pending: "సమీక్ష పెండింగ్‌లో ఉంది (ఇన్‌టేక్)",
    viewDetails: "వివరాలు చూడండి",
    hideDetails: "వివరాలు దాచండి",
    detailTitle: "అభ్యర్థన వివరాలు",
    requestIdLabel: "అభ్యర్థన ID",
    statusLabel: "స్థితి",
    patientLabel: "రోగి UHID",
    encounterLabel: "ఎన్‌కౌంటర్",
    clinicianLabel: "వైద్యుడు",
    createdLabel: "నమోదు సమయం",
    detailBlockedNote: "వైద్య విధాన ఆమోదం వచ్చే వరకు రిజర్వేషన్ మరియు జారీ చర్యలు అందుబాటులో లేవు.",
    totalLabel: "మొత్తం అభ్యర్థనలు",
    pageLabel: "పేజీ",
    ofLabel: "/",
    previous: "మునుపటి",
    next: "తదుపరి",
  },
  hi: {
    title: "रक्त घटक अनुरोध",
    notice:
      "अनुरोध समीक्षा के लिए रखे जाते हैं। स्क्रीनिंग, क्रॉसमैच, आरक्षण और रक्त जारी करने के लिए स्वीकृत नीतियाँ आवश्यक हैं।",
    component: "अनुरोधित घटक",
    quantity: "मात्रा",
    indication: "चिकित्सकीय कारण",
    priority: "प्राथमिकता",
    routine: "सामान्य",
    urgent: "तत्काल",
    allPriorities: "सभी प्राथमिकताएँ",
    searchPlaceholder: "UHID, एनकाउंटर, घटक या चिकित्सक खोजें",
    filterLabel: "प्राथमिकता फ़िल्टर",
    applySearch: "खोजें",
    clearFilters: "साफ़ करें",
    submit: "अनुरोध भेजें",
    submitting: "भेजा जा रहा है…",
    saved: "अनुरोध समीक्षा के लिए दर्ज किया गया।",
    validationError: "कृपया मान्य घटक, कारण और 1 से 32767 के बीच मात्रा दर्ज करें।",
    submitError: "अनुरोध की पुष्टि नहीं हो सकी। उन्हीं विवरणों के साथ फिर प्रयास करें।",
    loadError: "अनुरोध लोड नहीं हो सके।",
    noRequests: "दिखाने के लिए कोई अनुरोध नहीं है।",
    pending: "समीक्षा लंबित (केवल इनटेक)",
    viewDetails: "विवरण देखें",
    hideDetails: "विवरण छिपाएँ",
    detailTitle: "अनुरोध विवरण",
    requestIdLabel: "अनुरोध ID",
    statusLabel: "कतार स्थिति",
    patientLabel: "मरीज UHID",
    encounterLabel: "एनकाउंटर",
    clinicianLabel: "चिकित्सक",
    createdLabel: "अनुरोध समय",
    detailBlockedNote: "स्वीकृत चिकित्सकीय नियमों के बिना आरक्षण और जारी करने की प्रक्रिया उपलब्ध नहीं है।",
    totalLabel: "कुल अनुरोध",
    pageLabel: "पृष्ठ",
    ofLabel: "/",
    previous: "पिछला",
    next: "अगला",
  },
  ur: {
    title: "خون کے اجزاء کی درخواستیں",
    notice:
      "درخواستیں جائزے کے لیے رکھی جاتی ہیں۔ اسکریننگ، کراس میچ، ریزرویشن اور اجرا کے لیے منظور شدہ قواعد ضروری ہیں۔",
    component: "درخواست کردہ جزو",
    quantity: "تعداد",
    indication: "طبی وجہ",
    priority: "ترجیح",
    routine: "معمول",
    urgent: "فوری",
    allPriorities: "تمام ترجیحات",
    searchPlaceholder: "UHID، انکاؤنٹر، جزو یا معالج تلاش کریں",
    filterLabel: "ترجیح فلٹر",
    applySearch: "تلاش کریں",
    clearFilters: "صاف کریں",
    submit: "درخواست بھیجیں",
    submitting: "بھیجی جا رہی ہے…",
    saved: "درخواست جائزے کے لیے درج ہو گئی۔",
    validationError: "درست جزو، طبی وجہ اور 1 تا 32767 تعداد درج کریں۔",
    submitError: "درخواست کی تصدیق نہیں ہو سکی۔ انہی تفصیلات کے ساتھ دوبارہ کوشش کریں۔",
    loadError: "درخواستیں لوڈ نہیں ہو سکیں۔",
    noRequests: "دکھانے کے لیے کوئی درخواست نہیں ہے۔",
    pending: "جائزہ زیرِ التوا (صرف ان ٹیک)",
    viewDetails: "تفصیل دیکھیں",
    hideDetails: "تفصیل چھپائیں",
    detailTitle: "درخواست کی تفصیلات",
    requestIdLabel: "درخواست ID",
    statusLabel: "حیثیت",
    patientLabel: "مریض UHID",
    encounterLabel: "انکاؤنٹر",
    clinicianLabel: "معالج",
    createdLabel: "درج کرنے کا وقت",
    detailBlockedNote: "طبی پالیسی کی منظوری تک ریزرویشن اور اجرا کے مراحل دستیاب نہیں ہیں۔",
    totalLabel: "کل درخواستیں",
    pageLabel: "صفحہ",
    ofLabel: "/",
    previous: "پچھلا",
    next: "اگلا",
  },
} satisfies Record<DashboardLanguage, Record<string, string>>;

const DATE_LOCALES: Record<DashboardLanguage, string> = {
  en: "en-IN",
  te: "te-IN",
  hi: "hi-IN",
  ur: "ur-IN",
};

type QueueResult = {
  rows: BloodRequest[];
  more: boolean;
  hasPrevious: boolean;
  totalCount: number | null;
  totalPages: number | null;
};

export function BloodRequests({
  language,
  encounterId,
  canSubmit = false,
}: {
  language: DashboardLanguage;
  encounterId?: string;
  canSubmit?: boolean;
}) {
  const t = COPY[language];
  const path = encounterId ? `/blood-bank/encounters/${encounterId}/requests/` : "/blood-bank/requests/";
  const [page, setPage] = useState(1);
  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [priorityFilter, setPriorityFilter] = useState<"all" | BloodRequestPriority>("all");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [result, setResult] = useState<QueueResult>();
  const [loadError, setLoadError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const submission = useRef<string | null>(null);
  const submitting = useRef(false);
  const prevEncounterId = useRef(encounterId);

  useEffect(() => {
    if (prevEncounterId.current === encounterId) return;
    prevEncounterId.current = encounterId;
    setPage(1);
    setSearchInput("");
    setAppliedSearch("");
    setPriorityFilter("all");
    setSelectedId(null);
    setResult(undefined);
    setLoadError(null);
    setSubmitError(null);
    setSaved(false);
    submission.current = null;
  }, [encounterId]);

  useEffect(() => {
    const controller = new AbortController();
    const qs = buildBloodRequestQuery({
      page,
      search: appliedSearch,
      priority: priorityFilter,
    });
    apiRequest<BloodRequest[]>(`${path}?${qs}`, { signal: controller.signal })
      .then(({ data, meta }) => {
        if (controller.signal.aborted) return;
        const pagination = meta.pagination;
        const countVal =
          pagination && typeof pagination.count === "number" ? pagination.count : null;
        const pagesVal =
          pagination && typeof pagination.total_pages === "number" ? pagination.total_pages : null;
        setResult({
          rows: data,
          more: Boolean(pagination?.next),
          hasPrevious: Boolean(pagination?.previous) || page > 1,
          totalCount: countVal,
          totalPages: pagesVal,
        });
      })
      .catch((err) => {
        if (!controller.signal.aborted) {
          setLoadError(extractBloodBankErrorMessage(err, t.loadError));
        }
      });
    return () => controller.abort();
  }, [path, page, appliedSearch, priorityFilter, refresh, t.loadError]);

  function reload() {
    setResult(undefined);
    setLoadError(null);
    setRefresh((value) => value + 1);
  }

  function applySearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextSearch = searchInput.trim();
    if (nextSearch === appliedSearch && page === 1) {
      if (loadError) {
        reload();
      }
      return;
    }
    setResult(undefined);
    setLoadError(null);
    setPage(1);
    setAppliedSearch(nextSearch);
  }

  function resetFilters() {
    const hasActiveFilters =
      page !== 1 || appliedSearch !== "" || priorityFilter !== "all";
    setSearchInput("");
    if (!hasActiveFilters) {
      if (loadError) {
        reload();
      }
      return;
    }
    setResult(undefined);
    setLoadError(null);
    setPage(1);
    setAppliedSearch("");
    setPriorityFilter("all");
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current) return;
    const form = event.currentTarget;
    const raw = Object.fromEntries(new FormData(form));
    const component = String(raw.component ?? "").trim();
    const indication = String(raw.indication ?? "").trim();
    const quantity = Number(raw.quantity);
    const priority = raw.priority === "urgent" ? "urgent" : "routine";

    if (
      !component ||
      !indication ||
      !Number.isInteger(quantity) ||
      quantity < 1 ||
      quantity > 32767
    ) {
      setSubmitError(t.validationError);
      return;
    }

    submitting.current = true;
    submission.current ??= crypto.randomUUID();
    setBusy(true);
    setSubmitError(null);
    setSaved(false);
    try {
      await apiRequest(path, {
        method: "POST",
        body: JSON.stringify({
          component,
          quantity,
          indication,
          priority,
          submission_id: submission.current,
        }),
      });
      submission.current = null;
      form.reset();
      setSaved(true);
      setPage(1);
      reload();
    } catch (err) {
      setSubmitError(extractBloodBankErrorMessage(err, t.submitError));
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  function statusLabelFor(row: BloodRequest): string {
    return formatBloodRequestStatus(row.status, t.pending);
  }

  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="font-semibold">{t.title}</h2>
          <p className="text-sm text-muted">{t.notice}</p>
        </div>
        {result && result.totalCount !== null && (
          <p className="text-xs font-medium text-muted">
            {t.totalLabel}: <strong>{result.totalCount}</strong>
          </p>
        )}
      </div>

      {canSubmit && encounterId && (
        <form
          onSubmit={(event) => void submit(event)}
          onChange={() => {
            submission.current = null;
          }}
        >
          <fieldset disabled={busy} className="grid gap-2 sm:grid-cols-2">
            <label>
              {t.component}
              <input
                name="component"
                required
                maxLength={120}
                className="block w-full rounded border bg-canvas p-2"
              />
            </label>
            <label>
              {t.quantity}
              <input
                name="quantity"
                type="number"
                min={1}
                max={32767}
                required
                className="block w-full rounded border bg-canvas p-2"
              />
            </label>
            <label>
              {t.indication}
              <textarea
                name="indication"
                required
                maxLength={4000}
                className="block w-full rounded border bg-canvas p-2"
              />
            </label>
            <label>
              {t.priority}
              <select name="priority" className="block w-full rounded border bg-canvas p-2">
                <option value="routine">{t.routine}</option>
                <option value="urgent">{t.urgent}</option>
              </select>
            </label>
            <Button type="submit" disabled={busy}>
              {busy ? t.submitting : t.submit}
            </Button>
          </fieldset>
        </form>
      )}

      <form onSubmit={applySearch} className="flex flex-wrap items-center gap-2">
        <input
          type="search"
          aria-label={t.searchPlaceholder}
          placeholder={t.searchPlaceholder}
          value={searchInput}
          onChange={(event) => setSearchInput(event.target.value)}
          className="min-w-[220px] flex-1 rounded border border-line bg-canvas p-2 text-sm"
        />
        <select
          aria-label={t.filterLabel}
          value={priorityFilter}
          onChange={(event) => {
            const nextPriority = event.target.value as "all" | BloodRequestPriority;
            if (nextPriority === priorityFilter && page === 1) return;
            setResult(undefined);
            setLoadError(null);
            setPage(1);
            setPriorityFilter(nextPriority);
          }}
          className="rounded border border-line bg-canvas p-2 text-sm"
        >
          <option value="all">{t.allPriorities}</option>
          <option value="urgent">{t.urgent}</option>
          <option value="routine">{t.routine}</option>
        </select>
        <Button type="submit" variant="secondary">
          {t.applySearch}
        </Button>
        {(appliedSearch || priorityFilter !== "all" || searchInput) && (
          <Button type="button" variant="secondary" onClick={resetFilters}>
            {t.clearFilters}
          </Button>
        )}
      </form>

      {saved && <p role="status">{t.saved}</p>}
      {submitError && <ErrorState message={submitError} />}
      {loadError ? (
        <ErrorState message={loadError} onRetry={reload} />
      ) : !result ? (
        <LoadingState />
      ) : !result.rows.length ? (
        <EmptyState title={t.title} description={t.noRequests} />
      ) : (
        <ul className="space-y-2">
          {result.rows.map((row) => {
            const expanded = selectedId === row.id;
            return (
              <li
                key={row.id}
                className="space-y-2 rounded border border-line p-3 text-sm [overflow-wrap:anywhere]"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <strong>
                      {row.component} × {row.quantity}
                    </strong>
                    <p>
                      {row.patient_uhid} · {row.encounter_number} · {row.clinician}
                    </p>
                    <p className="text-muted">
                      {new Date(row.created_at).toLocaleString(DATE_LOCALES[language])} ·{" "}
                      {row.priority === "urgent" ? t.urgent : t.routine} · {statusLabelFor(row)}
                    </p>
                  </div>
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => setSelectedId(expanded ? null : row.id)}
                  >
                    {expanded ? t.hideDetails : t.viewDetails}
                  </Button>
                </div>
                <p className="whitespace-pre-wrap">{row.indication}</p>
                {expanded && (
                  <div className="rounded border border-line bg-canvas p-3 text-xs space-y-1">
                    <p className="font-semibold">{t.detailTitle}</p>
                    <p>
                      {t.requestIdLabel}: {row.id}
                    </p>
                    <p>
                      {t.patientLabel}: {row.patient_uhid} · {t.encounterLabel}:{" "}
                      {row.encounter_number}
                    </p>
                    <p>
                      {t.clinicianLabel}: {row.clinician} · {t.statusLabel}:{" "}
                      {statusLabelFor(row)}
                    </p>
                    <p>
                      {t.createdLabel}:{" "}
                      {new Date(row.created_at).toLocaleString(DATE_LOCALES[language])}
                    </p>
                    <p className="text-muted">{t.detailBlockedNote}</p>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex gap-2">
          <Button
            variant="secondary"
            disabled={!result || !result.hasPrevious}
            onClick={() => {
              setResult(undefined);
              setPage(Math.max(1, page - 1));
            }}
          >
            {t.previous}
          </Button>
          <Button
            variant="secondary"
            disabled={!result?.more}
            onClick={() => {
              setResult(undefined);
              setPage(page + 1);
            }}
          >
            {t.next}
          </Button>
        </div>
        {result && result.totalPages !== null && (
          <p className="text-xs text-muted">
            {t.pageLabel} {page} {t.ofLabel} {Math.max(1, result.totalPages)}
          </p>
        )}
      </div>
    </Card>
  );
}