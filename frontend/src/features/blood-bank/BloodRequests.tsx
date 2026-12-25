import { useEffect, useRef, useState, type FormEvent } from "react";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import { apiRequest } from "@/lib/api/client";

type BloodRequest = {
  id: string;
  patient_uhid: string;
  encounter_number: string;
  clinician: string;
  component: string;
  quantity: number;
  indication: string;
  priority: "routine" | "urgent";
  created_at: string;
};

const COPY = {
  en: {
    title: "Blood component requests",
    notice: "Requests are held for review. This demo does not reserve or issue blood.",
    component: "Requested component",
    quantity: "Quantity",
    indication: "Clinical indication",
    priority: "Priority",
    routine: "Routine",
    urgent: "Urgent",
    submit: "Submit request",
    submitting: "Submitting…",
    saved: "Request recorded for review.",
    submitError: "Unable to confirm submission. Retry with the same details.",
    loadError: "Unable to load requests.",
    noRequests: "No requests to display.",
    pending: "Pending review",
    previous: "Previous",
    next: "Next",
  },
  te: {
    title: "రక్త భాగాల అభ్యర్థనలు",
    notice: "అభ్యర్థనలు సమీక్ష కోసం ఉంచబడతాయి. ఈ డెమో రక్తాన్ని నిల్వ చేయదు లేదా జారీ చేయదు.",
    component: "కోరిన రక్త భాగం",
    quantity: "పరిమాణం",
    indication: "వైద్య కారణం",
    priority: "ప్రాధాన్యత",
    routine: "సాధారణం",
    urgent: "అత్యవసరం",
    submit: "అభ్యర్థన పంపండి",
    submitting: "పంపుతోంది…",
    saved: "అభ్యర్థన సమీక్ష కోసం నమోదు చేయబడింది.",
    submitError: "అభ్యర్థనను నిర్ధారించలేకపోయాం. అదే వివరాలతో మళ్లీ ప్రయత్నించండి.",
    loadError: "అభ్యర్థనలను లోడ్ చేయలేకపోయాం.",
    noRequests: "చూపించడానికి అభ్యర్థనలు లేవు.",
    pending: "సమీక్ష పెండింగ్‌లో ఉంది",
    previous: "మునుపటి",
    next: "తదుపరి",
  },
  hi: {
    title: "रक्त घटक अनुरोध",
    notice: "अनुरोध समीक्षा के लिए रखे जाते हैं। यह डेमो रक्त आरक्षित या जारी नहीं करता।",
    component: "अनुरोधित घटक",
    quantity: "मात्रा",
    indication: "चिकित्सकीय कारण",
    priority: "प्राथमिकता",
    routine: "सामान्य",
    urgent: "तत्काल",
    submit: "अनुरोध भेजें",
    submitting: "भेजा जा रहा है…",
    saved: "अनुरोध समीक्षा के लिए दर्ज किया गया।",
    submitError: "अनुरोध की पुष्टि नहीं हो सकी। उन्हीं विवरणों के साथ फिर प्रयास करें।",
    loadError: "अनुरोध लोड नहीं हो सके।",
    noRequests: "दिखाने के लिए कोई अनुरोध नहीं है।",
    pending: "समीक्षा लंबित",
    previous: "पिछला",
    next: "अगला",
  },
  ur: {
    title: "خون کے اجزاء کی درخواستیں",
    notice: "درخواستیں جائزے کے لیے رکھی جاتی ہیں۔ یہ ڈیمو خون محفوظ یا جاری نہیں کرتا۔",
    component: "درخواست کردہ جزو",
    quantity: "تعداد",
    indication: "طبی وجہ",
    priority: "ترجیح",
    routine: "معمول",
    urgent: "فوری",
    submit: "درخواست بھیجیں",
    submitting: "بھیجی جا رہی ہے…",
    saved: "درخواست جائزے کے لیے درج ہو گئی۔",
    submitError: "درخواست کی تصدیق نہیں ہو سکی۔ انہی تفصیلات کے ساتھ دوبارہ کوشش کریں۔",
    loadError: "درخواستیں لوڈ نہیں ہو سکیں۔",
    noRequests: "دکھانے کے لیے کوئی درخواست نہیں ہے۔",
    pending: "جائزہ زیرِ التوا",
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

export function BloodRequests({ language, encounterId, canSubmit = false }: {
  language: DashboardLanguage;
  encounterId?: string;
  canSubmit?: boolean;
}) {
  const t = COPY[language];
  const path = encounterId ? `/blood-bank/encounters/${encounterId}/requests/` : "/blood-bank/requests/";
  const [page, setPage] = useState(1);
  const [refresh, setRefresh] = useState(0);
  const [result, setResult] = useState<{ rows: BloodRequest[]; more: boolean }>();
  const [loadError, setLoadError] = useState(false);
  const [submitError, setSubmitError] = useState(false);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const submission = useRef<string | null>(null);
  const submitting = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest<BloodRequest[]>(`${path}?page=${page}`, { signal: controller.signal })
      .then(({ data, meta }) => {
        if (!controller.signal.aborted) setResult({ rows: data, more: Boolean(meta.pagination?.next) });
      })
      .catch(() => { if (!controller.signal.aborted) setLoadError(true); });
    return () => controller.abort();
  }, [path, page, refresh]);

  function reload() {
    setResult(undefined);
    setLoadError(false);
    setRefresh((value) => value + 1);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current) return;
    submitting.current = true;
    const form = event.currentTarget;
    const data = Object.fromEntries(new FormData(form));
    submission.current ??= crypto.randomUUID();
    setBusy(true);
    setSubmitError(false);
    setSaved(false);
    try {
      await apiRequest(path, {
        method: "POST",
        body: JSON.stringify({ ...data, quantity: Number(data.quantity), submission_id: submission.current }),
      });
      submission.current = null;
      form.reset();
      setSaved(true);
      setPage(1);
      reload();
    } catch {
      setSubmitError(true);
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  return (
    <Card className="space-y-3">
      <h2 className="font-semibold">{t.title}</h2>
      <p className="text-sm text-muted">{t.notice}</p>
      {canSubmit && encounterId && (
        <form onSubmit={(event) => void submit(event)} onChange={() => { submission.current = null; }}>
          <fieldset disabled={busy} className="grid gap-2 sm:grid-cols-2">
            <label>{t.component} <input name="component" required maxLength={120} className="block w-full rounded border bg-canvas p-2" /></label>
            <label>{t.quantity} <input name="quantity" type="number" min={1} max={32767} required className="block w-full rounded border bg-canvas p-2" /></label>
            <label>{t.indication} <textarea name="indication" required maxLength={4000} className="block w-full rounded border bg-canvas p-2" /></label>
            <label>{t.priority} <select name="priority" className="block w-full rounded border bg-canvas p-2">
              <option value="routine">{t.routine}</option><option value="urgent">{t.urgent}</option>
            </select></label>
            <Button type="submit" disabled={busy}>{busy ? t.submitting : t.submit}</Button>
          </fieldset>
        </form>
      )}
      {saved && <p role="status">{t.saved}</p>}
      {submitError && <ErrorState message={t.submitError} />}
      {loadError ? <ErrorState message={t.loadError} onRetry={reload} />
        : !result ? <LoadingState /> : !result.rows.length ? <EmptyState title={t.title} description={t.noRequests} />
        : <ul className="space-y-2">{result.rows.map((row) => (
          <li key={row.id} className="rounded border border-line p-2 text-sm [overflow-wrap:anywhere]">
            <strong>{row.component} × {row.quantity}</strong>
            <p>{row.patient_uhid} · {row.encounter_number} · {row.clinician}</p>
            <p>{new Date(row.created_at).toLocaleString(DATE_LOCALES[language])} · {row.priority === "urgent" ? t.urgent : t.routine} · {t.pending}</p>
            <p className="whitespace-pre-wrap">{row.indication}</p>
          </li>
        ))}</ul>}
      <div className="flex gap-2">
        <Button variant="secondary" disabled={page === 1 || !result} onClick={() => { setResult(undefined); setPage(page - 1); }}>{t.previous}</Button>
        <Button variant="secondary" disabled={!result?.more} onClick={() => { setResult(undefined); setPage(page + 1); }}>{t.next}</Button>
      </div>
    </Card>
  );
}