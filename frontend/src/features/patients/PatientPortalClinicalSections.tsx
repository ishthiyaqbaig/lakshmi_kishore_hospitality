import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";

import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { extractApiErrorMessage } from "@/features/administration/api";
import { triggerBlobDownload } from "@/features/payments/paymentUtils";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import { PatientPortalAccessSection } from "./PatientPortalAccessSection";

import {
  downloadPatientDischargeSummaryPdf,
  downloadPatientEncounterSummaryPdf,
  downloadPatientCertificatePdf,
  getPatientPortalClinicalRecords,
  getPatientPortalConsultations,
  listPatientPortalDischargeSummaries,
  listPatientPortalFeedback,
  listPatientPortalFollowUpReminders,
  submitPatientPortalFeedback,
  type PatientPortalClinicalRecord,
  type PatientPortalConsultations,
  type PatientPortalDischargeSummary,
  type PatientPortalFeedback,
  type PatientPortalFeedbackCategory,
  type PatientPortalContextSelection,
  type PatientPortalFollowUpReminder,
} from "./patientPortalApi";

export type PatientPortalClinicalSection =
  | "Clinical History"
  | "Discharge Summaries"
  | "Follow-up Reminders"
  | "Feedback"
  | "Dependents & Authorized Access";

const COPY = {
  en: {
    clinicalHistory: "Clinical History",
    dischargeSummaries: "Discharge Summaries",
    reminders: "Follow-up Reminders",
    feedback: "Feedback",
    loading: "Loading patient records…",
    retry: "Unable to load this section",
    clinicalEmpty: "No completed clinical history is available.",
    allergyTitle: "Active allergies",
    opdTitle: "Completed OPD encounters",
    ipdTitle: "Hospital admissions",
    diagnosis: "Diagnoses",
    notes: "Finalized clinical notes",
    followUp: "Follow-up plan",
    certificates: "Issued certificates",
    diagnosisPrimary: "Primary",
    dischargeDiagnosis: "Discharge diagnosis",
    conditionAtDischarge: "Condition at discharge",
    hospitalCourse: "Hospital course",
    procedures: "Procedures",
    dischargeMedications: "Discharge medications",
    followUpInstructions: "Follow-up instructions",
    noDischarge: "No finalized discharge summaries are available.",
    noReminder: "No follow-up reminders are available.",
    noFeedback: "No feedback has been submitted.",
    viewPdf: "View PDF",
    downloadPdf: "Download PDF",
    closePdf: "Close PDF",
    feedbackTitle: "Share feedback",
    rating: "Rating",
    category: "Category",
    comments: "Comments",
    submit: "Submit feedback",
    submitting: "Submitting…",
    submitted: "Feedback was saved.",
    required: "Choose a rating from 1 to 5.",
    previous: "Previous",
    next: "Next",
    page: "Page",
    categories: {
      consultation: "Doctor consultation",
      nursing: "Nursing care",
      diagnostics: "Laboratory and radiology",
      billing: "Billing and refunds",
      facility: "Hospital facility",
      general: "General experience",
    },
  },
  te: {
    clinicalHistory: "వైద్య చరిత్ర",
    dischargeSummaries: "డిశ్చార్జ్ సారాంశాలు",
    reminders: "తదుపరి సందర్శన గుర్తింపులు",
    feedback: "అభిప్రాయం",
    loading: "రోగి రికార్డులు లోడ్ అవుతున్నాయి…",
    retry: "ఈ విభాగాన్ని లోడ్ చేయలేకపోయాం",
    clinicalEmpty: "పూర్తయిన వైద్య చరిత్ర అందుబాటులో లేదు.",
    allergyTitle: "ప్రస్తుత అలర్జీలు",
    opdTitle: "పూర్తయిన OPD సందర్శనలు",
    ipdTitle: "ఆసుపత్రి చేరికలు",
    diagnosis: "నిర్ధారణలు",
    notes: "చివరిగా ఆమోదించిన వైద్య గమనికలు",
    followUp: "తదుపరి చికిత్స ప్రణాళిక",
    certificates: "జారీ చేసిన ధృవపత్రాలు",
    diagnosisPrimary: "ప్రధాన",
    dischargeDiagnosis: "డిశ్చార్జ్ నిర్ధారణ",
    conditionAtDischarge: "డిశ్చార్జ్ సమయంలో పరిస్థితి",
    hospitalCourse: "ఆసుపత్రి చికిత్స వివరాలు",
    procedures: "చేసిన విధానాలు",
    dischargeMedications: "డిశ్చార్జ్ మందులు",
    followUpInstructions: "తదుపరి సందర్శన సూచనలు",
    noDischarge: "చివరిగా ఆమోదించిన డిశ్చార్జ్ సారాంశాలు లేవు.",
    noReminder: "తదుపరి సందర్శన గుర్తింపులు లేవు.",
    noFeedback: "ఇంకా అభిప్రాయం ఇవ్వలేదు.",
    viewPdf: "PDF చూడండి",
    downloadPdf: "PDF డౌన్‌లోడ్",
    closePdf: "PDF మూసివేయండి",
    feedbackTitle: "అభిప్రాయం పంపండి",
    rating: "రేటింగ్",
    category: "వర్గం",
    comments: "వ్యాఖ్యలు",
    submit: "అభిప్రాయం పంపండి",
    submitting: "పంపుతోంది…",
    submitted: "అభిప్రాయం సేవ్ అయింది.",
    required: "1 నుండి 5 మధ్య రేటింగ్ ఎంచుకోండి.",
    previous: "మునుపటి",
    next: "తదుపరి",
    page: "పేజీ",
    categories: {
      consultation: "వైద్యుని సంప్రదింపు",
      nursing: "నర్సింగ్ సేవ",
      diagnostics: "ప్రయోగశాల మరియు రేడియాలజీ",
      billing: "బిల్లింగ్ మరియు రీఫండ్",
      facility: "ఆసుపత్రి సదుపాయం",
      general: "సాధారణ అనుభవం",
    },
  },
  hi: {
    clinicalHistory: "चिकित्सकीय इतिहास",
    dischargeSummaries: "डिस्चार्ज सारांश",
    reminders: "अनुवर्ती स्मरणपत्र",
    feedback: "प्रतिक्रिया",
    loading: "रोगी के रिकॉर्ड लोड हो रहे हैं…",
    retry: "यह अनुभाग लोड नहीं हो सका",
    clinicalEmpty: "कोई पूर्ण चिकित्सकीय इतिहास उपलब्ध नहीं है।",
    allergyTitle: "सक्रिय एलर्जी",
    opdTitle: "पूर्ण OPD परामर्श",
    ipdTitle: "अस्पताल में भर्ती",
    diagnosis: "निदान",
    notes: "अंतिम चिकित्सकीय टिप्पणियाँ",
    followUp: "अनुवर्ती योजना",
    certificates: "जारी प्रमाणपत्र",
    diagnosisPrimary: "मुख्य",
    dischargeDiagnosis: "डिस्चार्ज निदान",
    conditionAtDischarge: "डिस्चार्ज के समय स्थिति",
    hospitalCourse: "अस्पताल में उपचार",
    procedures: "की गई प्रक्रियाएँ",
    dischargeMedications: "डिस्चार्ज दवाएँ",
    followUpInstructions: "अनुवर्ती निर्देश",
    noDischarge: "कोई अंतिम डिस्चार्ज सारांश उपलब्ध नहीं है।",
    noReminder: "कोई अनुवर्ती स्मरणपत्र उपलब्ध नहीं है।",
    noFeedback: "अभी कोई प्रतिक्रिया नहीं दी गई।",
    viewPdf: "PDF देखें",
    downloadPdf: "PDF डाउनलोड करें",
    closePdf: "PDF बंद करें",
    feedbackTitle: "प्रतिक्रिया दें",
    rating: "रेटिंग",
    category: "श्रेणी",
    comments: "टिप्पणियाँ",
    submit: "प्रतिक्रिया भेजें",
    submitting: "भेजा जा रहा है…",
    submitted: "प्रतिक्रिया सहेजी गई।",
    required: "1 से 5 तक की रेटिंग चुनें।",
    previous: "पिछला",
    next: "अगला",
    page: "पृष्ठ",
    categories: {
      consultation: "डॉक्टर परामर्श",
      nursing: "नर्सिंग देखभाल",
      diagnostics: "प्रयोगशाला और रेडियोलॉजी",
      billing: "बिलिंग और रिफंड",
      facility: "अस्पताल सुविधा",
      general: "सामान्य अनुभव",
    },
  },
  ur: {
    clinicalHistory: "طبی تاریخ",
    dischargeSummaries: "ڈسچارج خلاصے",
    reminders: "فالو اَپ یاددہانیاں",
    feedback: "رائے",
    loading: "مریض کے ریکارڈ لوڈ ہو رہے ہیں…",
    retry: "یہ حصہ لوڈ نہیں ہو سکا",
    clinicalEmpty: "مکمل طبی تاریخ دستیاب نہیں۔",
    allergyTitle: "فعال الرجی",
    opdTitle: "مکمل OPD معائنے",
    ipdTitle: "ہسپتال میں داخلے",
    diagnosis: "تشخیص",
    notes: "حتمی طبی نوٹس",
    followUp: "فالو اَپ منصوبہ",
    certificates: "جاری شدہ سرٹیفکیٹ",
    diagnosisPrimary: "بنیادی",
    dischargeDiagnosis: "ڈسچارج تشخیص",
    conditionAtDischarge: "ڈسچارج کے وقت حالت",
    hospitalCourse: "ہسپتال میں علاج",
    procedures: "کیے گئے طریقۂ کار",
    dischargeMedications: "ڈسچارج کی ادویات",
    followUpInstructions: "فالو اَپ ہدایات",
    noDischarge: "حتمی ڈسچارج خلاصہ دستیاب نہیں۔",
    noReminder: "کوئی فالو اَپ یاددہانی دستیاب نہیں۔",
    noFeedback: "ابھی کوئی رائے جمع نہیں ہوئی۔",
    viewPdf: "PDF دیکھیں",
    downloadPdf: "PDF ڈاؤن لوڈ کریں",
    closePdf: "PDF بند کریں",
    feedbackTitle: "اپنی رائے دیں",
    rating: "درجہ بندی",
    category: "قسم",
    comments: "تبصرے",
    submit: "رائے جمع کریں",
    submitting: "جمع ہو رہا ہے…",
    submitted: "رائے محفوظ ہو گئی۔",
    required: "1 سے 5 تک درجہ بندی منتخب کریں۔",
    previous: "پچھلا",
    next: "اگلا",
    page: "صفحہ",
    categories: {
      consultation: "ڈاکٹر سے مشاورت",
      nursing: "نرسنگ کیئر",
      diagnostics: "لیبارٹری اور ریڈیولوجی",
      billing: "بلنگ اور ریفنڈ",
      facility: "ہسپتال کی سہولت",
      general: "عمومی تجربہ",
    },
  },
} as const;

type Copy = (typeof COPY)[keyof typeof COPY];

function getCopy(language: DashboardLanguage): Copy {
  if (language === "te" || language === "hi" || language === "ur")
    return COPY[language];
  return COPY.en;
}

function createFeedbackKey(): string {
  return typeof crypto !== "undefined" &&
    typeof crypto.randomUUID === "function"
    ? `por-feedback-${crypto.randomUUID()}`
    : `por-feedback-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

function dateLabel(value: string | null | undefined): string {
  if (!value) return "—";
  return value;
}

export function PatientPortalClinicalSections({
  section,
  language = "en",
  patientContextId = null,
  onSelectPatientContext,
}: {
  section: PatientPortalClinicalSection | null;
  language?: DashboardLanguage;
  patientContextId?: string | null;
  onSelectPatientContext?: (selection: PatientPortalContextSelection) => void;
}) {
  const t = getCopy(language);
  const direction = language === "ur" ? "rtl" : "ltr";
  const [clinical, setClinical] = useState<PatientPortalClinicalRecord | null>(
    null,
  );
  const [consultations, setConsultations] =
    useState<PatientPortalConsultations | null>(null);
  const [summaries, setSummaries] = useState<PatientPortalDischargeSummary[]>(
    [],
  );
  const [summaryCount, setSummaryCount] = useState(0);
  const [summaryPage, setSummaryPage] = useState(1);
  const [reminders, setReminders] = useState<PatientPortalFollowUpReminder[]>(
    [],
  );
  const [feedbackRows, setFeedbackRows] = useState<PatientPortalFeedback[]>([]);
  const [feedbackCount, setFeedbackCount] = useState(0);
  const [feedbackPage, setFeedbackPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [rating, setRating] = useState(5);
  const [category, setCategory] =
    useState<PatientPortalFeedbackCategory>("general");
  const [comments, setComments] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [pdfBusy, setPdfBusy] = useState<string | null>(null);
  const [viewingPdf, setViewingPdf] = useState<{
    url: string;
    filename: string;
  } | null>(null);
  const feedbackIdempotency = useRef<{
    fingerprint: string;
    key: string;
  } | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadFeedback = useCallback(
    async (page: number) => {
      setLoading(true);
      setLoadError(null);
      try {
        const result = patientContextId
          ? await listPatientPortalFeedback(page, patientContextId)
          : await listPatientPortalFeedback(page);
        setFeedbackRows(result.items);
        setFeedbackCount(result.totalCount);
        setFeedbackPage(page);
      } catch (error) {
        setLoadError(extractApiErrorMessage(error));
      } finally {
        setLoading(false);
      }
    },
    [patientContextId],
  );

  const loadDischargeSummaries = useCallback(
    async (page: number) => {
      setLoading(true);
      setLoadError(null);
      try {
        const result = patientContextId
          ? await listPatientPortalDischargeSummaries(page, patientContextId)
          : await listPatientPortalDischargeSummaries(page);
        setSummaries(result.items);
        setSummaryCount(result.totalCount);
        setSummaryPage(page);
      } catch (error) {
        setLoadError(extractApiErrorMessage(error));
      } finally {
        setLoading(false);
      }
    },
    [patientContextId],
  );

  const loadSection = useCallback(async () => {
    if (!section) return;
    setLoading(true);
    setLoadError(null);
    try {
      if (section === "Clinical History") {
        const [records, history] = await Promise.all([
          patientContextId
            ? getPatientPortalClinicalRecords(patientContextId)
            : getPatientPortalClinicalRecords(),
          patientContextId
            ? getPatientPortalConsultations(patientContextId)
            : getPatientPortalConsultations(),
        ]);
        setClinical(records);
        setConsultations(history);
      } else if (section === "Discharge Summaries") {
        await loadDischargeSummaries(1);
      } else if (section === "Follow-up Reminders") {
        setReminders(
          patientContextId
            ? await listPatientPortalFollowUpReminders(patientContextId)
            : await listPatientPortalFollowUpReminders(),
        );
      } else {
        await loadFeedback(1);
      }
    } catch (error) {
      setLoadError(extractApiErrorMessage(error));
    } finally {
      setLoading(false);
    }
  }, [loadDischargeSummaries, loadFeedback, patientContextId, section]);

  useEffect(() => {
    if (section) void loadSection();
  }, [loadSection, section]);

  useEffect(() => {
    const url = viewingPdf?.url;
    return () => {
      if (url) URL.revokeObjectURL(url);
    };
  }, [viewingPdf?.url]);

  const handlePdf = async (
    key: string,
    filename: string,
    fetcher: () => Promise<Blob>,
    view = false,
  ) => {
    setPdfBusy(key);
    setLoadError(null);
    try {
      const blob = await fetcher();
      if (!mountedRef.current) return;
      if (view) setViewingPdf({ url: URL.createObjectURL(blob), filename });
      else triggerBlobDownload(blob, filename);
    } catch (error) {
      if (mountedRef.current) setLoadError(extractApiErrorMessage(error));
    } finally {
      if (mountedRef.current) setPdfBusy(null);
    }
  };

  const handleSubmitFeedback = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);
    setNotice(null);
    if (!Number.isInteger(rating) || rating < 1 || rating > 5) {
      setFormError(t.required);
      return;
    }
    setSubmitting(true);
    try {
      const payload = { rating, category, comments: comments.trim() };
      const fingerprint = JSON.stringify(payload);
      if (
        !feedbackIdempotency.current ||
        feedbackIdempotency.current.fingerprint !== fingerprint
      ) {
        feedbackIdempotency.current = { fingerprint, key: createFeedbackKey() };
      }
      if (patientContextId) {
        await submitPatientPortalFeedback(
          payload,
          feedbackIdempotency.current.key,
          patientContextId,
        );
      } else {
        await submitPatientPortalFeedback(
          payload,
          feedbackIdempotency.current.key,
        );
      }
      feedbackIdempotency.current = null;
      setNotice(t.submitted);
      setComments("");
      await loadFeedback(1);
    } catch (error) {
      setFormError(extractApiErrorMessage(error));
    } finally {
      setSubmitting(false);
    }
  };

  if (!section) return null;
  if (section === "Dependents & Authorized Access") {
    return (
      <PatientPortalAccessSection
        language={language}
        selectedPatientId={patientContextId}
        onSelectContext={(selection) => onSelectPatientContext?.(selection)}
      />
    );
  }
  if (
    loading &&
    !clinical &&
    !summaries.length &&
    !reminders.length &&
    !feedbackRows.length
  ) {
    return <LoadingState message={t.loading} />;
  }
  if (
    loadError &&
    !clinical &&
    !summaries.length &&
    !reminders.length &&
    !feedbackRows.length
  ) {
    return (
      <ErrorState
        title={t.retry}
        message={loadError}
        onRetry={() => void loadSection()}
      />
    );
  }

  if (section === "Clinical History") {
    const encounters = clinical?.completed_encounters ?? [];
    const certificates = (clinical?.certificates ?? []).filter(
      (certificate) => certificate.status === "issued",
    );
    const admissions = consultations?.ipd_admissions ?? [];
    const hasContent = Boolean(
      clinical?.allergies.length ||
      encounters.length ||
      certificates.length ||
      admissions.length,
    );
    return (
      <div dir={direction} className="space-y-4">
        {loadError && (
          <ErrorState
            title={t.retry}
            message={loadError}
            onRetry={() => void loadSection()}
          />
        )}
        {!hasContent ? (
          <EmptyState title={t.clinicalHistory} description={t.clinicalEmpty} />
        ) : (
          <>
            {clinical?.allergies.length ? (
              <Card className="space-y-3 p-5">
                <h2 className="text-lg font-bold text-ink">{t.allergyTitle}</h2>
                <ul className="grid gap-3 sm:grid-cols-2">
                  {clinical.allergies.map((allergy) => (
                    <li
                      key={allergy.id}
                      className="rounded-lg border border-line p-3"
                    >
                      <strong>{allergy.substance}</strong>
                      <p className="text-sm text-muted">
                        {allergy.reaction} · {allergy.severity}
                      </p>
                      <StatusBadge label={allergy.status} tone="warn" />
                    </li>
                  ))}
                </ul>
              </Card>
            ) : null}
            {certificates.length ? (
              <Card className="space-y-3 p-5">
                <h2 className="text-lg font-bold text-ink">{t.certificates}</h2>
                <div className="space-y-2">
                  {certificates.map((certificate) => (
                    <article
                      key={certificate.id}
                      className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line p-3"
                    >
                      <div>
                        <strong>{certificate.certificate_number}</strong>
                        <p className="text-sm text-muted">
                          {certificate.certificate_type} ·{" "}
                          {certificate.valid_from}
                          {certificate.valid_to
                            ? ` – ${certificate.valid_to}`
                            : ""}
                        </p>
                      </div>
                      <div className="flex gap-2">
                        <Button
                          type="button"
                          variant="secondary"
                          disabled={pdfBusy === `${certificate.id}-view`}
                          onClick={() =>
                            void handlePdf(
                              `${certificate.id}-view`,
                              `${certificate.certificate_number}.pdf`,
                              () =>
                                patientContextId
                                  ? downloadPatientCertificatePdf(
                                      certificate.id,
                                      false,
                                      patientContextId,
                                    )
                                  : downloadPatientCertificatePdf(
                                      certificate.id,
                                      false,
                                    ),
                              true,
                            )
                          }
                        >
                          {t.viewPdf}
                        </Button>
                        <Button
                          type="button"
                          variant="secondary"
                          disabled={pdfBusy === `${certificate.id}-download`}
                          onClick={() =>
                            void handlePdf(
                              `${certificate.id}-download`,
                              `${certificate.certificate_number}.pdf`,
                              () =>
                                patientContextId
                                  ? downloadPatientCertificatePdf(
                                      certificate.id,
                                      true,
                                      patientContextId,
                                    )
                                  : downloadPatientCertificatePdf(
                                      certificate.id,
                                      true,
                                    ),
                            )
                          }
                        >
                          {t.downloadPdf}
                        </Button>
                      </div>
                    </article>
                  ))}
                </div>
              </Card>
            ) : null}
            <Card className="space-y-3 p-5">
              <h2 className="text-lg font-bold text-ink">{t.opdTitle}</h2>
              {encounters.length ? (
                <div className="space-y-3">
                  {encounters.map((encounter) => (
                    <article
                      key={encounter.id}
                      className="rounded-xl border border-line p-4"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                          <h3 className="font-semibold">
                            {encounter.encounter_number}
                          </h3>
                          <p className="text-sm text-muted">
                            {encounter.department_name} ·{" "}
                            {encounter.doctor_name ?? "—"}
                          </p>
                          <p className="text-xs text-muted">
                            {dateLabel(encounter.completed_at_ist)}
                          </p>
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <Button
                            type="button"
                            variant="secondary"
                            disabled={pdfBusy === `${encounter.id}-view`}
                            onClick={() =>
                              void handlePdf(
                                `${encounter.id}-view`,
                                `${encounter.encounter_number}-summary.pdf`,
                                () =>
                                  patientContextId
                                    ? downloadPatientEncounterSummaryPdf(
                                        encounter.id,
                                        false,
                                        patientContextId,
                                      )
                                    : downloadPatientEncounterSummaryPdf(
                                        encounter.id,
                                        false,
                                      ),
                                true,
                              )
                            }
                          >
                            {t.viewPdf}
                          </Button>
                          <Button
                            type="button"
                            variant="secondary"
                            disabled={pdfBusy === `${encounter.id}-download`}
                            onClick={() =>
                              void handlePdf(
                                `${encounter.id}-download`,
                                `${encounter.encounter_number}-summary.pdf`,
                                () =>
                                  patientContextId
                                    ? downloadPatientEncounterSummaryPdf(
                                        encounter.id,
                                        true,
                                        patientContextId,
                                      )
                                    : downloadPatientEncounterSummaryPdf(
                                        encounter.id,
                                        true,
                                      ),
                              )
                            }
                          >
                            {t.downloadPdf}
                          </Button>
                        </div>
                      </div>
                      {encounter.diagnoses.length ? (
                        <div className="mt-3">
                          <h4 className="text-sm font-semibold">
                            {t.diagnosis}
                          </h4>
                          <ul className="list-disc pl-5 text-sm">
                            {encounter.diagnoses.map((diagnosis) => (
                              <li key={diagnosis.id}>
                                {diagnosis.diagnosis_text}
                                {diagnosis.is_primary
                                  ? ` · ${t.diagnosisPrimary}`
                                  : ""}
                              </li>
                            ))}
                          </ul>
                        </div>
                      ) : null}
                      {encounter.clinical_notes.length ? (
                        <div className="mt-3 space-y-2">
                          <h4 className="text-sm font-semibold">{t.notes}</h4>
                          {encounter.clinical_notes.map((note) => (
                            <div
                              key={note.id}
                              className="rounded-lg bg-surface p-3"
                            >
                              <p className="text-xs text-muted">
                                {note.note_type} · {note.note_status} ·{" "}
                                {dateLabel(note.finalized_at_ist)}
                              </p>
                              <p className="mt-1 whitespace-pre-wrap text-sm">
                                {note.content}
                              </p>
                            </div>
                          ))}
                        </div>
                      ) : null}
                      {encounter.follow_up_plan ? (
                        <div className="mt-3 rounded-lg bg-surface p-3">
                          <h4 className="text-sm font-semibold">
                            {t.followUp}
                          </h4>
                          <p className="text-sm">
                            {encounter.follow_up_plan.follow_up_date} ·{" "}
                            {encounter.follow_up_plan
                              .follow_up_department_name ?? "—"}
                          </p>
                          <p className="text-sm">
                            {encounter.follow_up_plan.instructions}
                          </p>
                          {encounter.follow_up_plan.warning_signs ? (
                            <p className="text-sm">
                              {encounter.follow_up_plan.warning_signs}
                            </p>
                          ) : null}
                        </div>
                      ) : null}
                    </article>
                  ))}
                </div>
              ) : (
                <p className="text-sm text-muted">{t.clinicalEmpty}</p>
              )}
            </Card>
            {admissions.length ? (
              <Card className="space-y-3 p-5">
                <h2 className="text-lg font-bold text-ink">{t.ipdTitle}</h2>
                <div className="space-y-2">
                  {admissions.map((admission) => (
                    <article
                      key={admission.id}
                      className="rounded-lg border border-line p-3"
                    >
                      <div className="flex flex-wrap justify-between gap-2">
                        <strong>{admission.admission_number}</strong>
                        <StatusBadge label={admission.status} tone="neutral" />
                      </div>
                      <p className="text-sm text-muted">
                        {admission.department_name} ·{" "}
                        {admission.attending_doctor_name ?? "—"}
                      </p>
                      <p className="text-xs text-muted">
                        {dateLabel(admission.admitted_at)}
                      </p>
                    </article>
                  ))}
                </div>
              </Card>
            ) : null}
          </>
        )}
        {viewingPdf ? (
          <ProtectedPdfViewer
            filename={viewingPdf.filename}
            url={viewingPdf.url}
            closeLabel={t.closePdf}
            onClose={() => setViewingPdf(null)}
          />
        ) : null}
      </div>
    );
  }

  if (section === "Discharge Summaries") {
    return (
      <div dir={direction} className="space-y-4">
        {loadError && (
          <ErrorState
            title={t.retry}
            message={loadError}
            onRetry={() => void loadSection()}
          />
        )}
        {!summaries.length && !loadError ? (
          <EmptyState
            title={t.dischargeSummaries}
            description={t.noDischarge}
          />
        ) : null}
        {summaries.map((summary) => (
          <DischargeSummaryCard
            key={summary.id}
            summary={summary}
            copy={t}
            pdfBusy={pdfBusy}
            patientContextId={patientContextId}
            onPdf={handlePdf}
          />
        ))}
        {viewingPdf ? (
          <ProtectedPdfViewer
            filename={viewingPdf.filename}
            url={viewingPdf.url}
            closeLabel={t.closePdf}
            onClose={() => setViewingPdf(null)}
          />
        ) : null}
        {summaryCount > 25 ? (
          <div className="flex items-center justify-between">
            <Button
              type="button"
              variant="secondary"
              disabled={loading || summaryPage <= 1}
              onClick={() => void loadDischargeSummaries(summaryPage - 1)}
            >
              {t.previous}
            </Button>
            <span className="text-sm">
              {t.page} {summaryPage} / {Math.ceil(summaryCount / 25)}
            </span>
            <Button
              type="button"
              variant="secondary"
              disabled={loading || summaryPage * 25 >= summaryCount}
              onClick={() => void loadDischargeSummaries(summaryPage + 1)}
            >
              {t.next}
            </Button>
          </div>
        ) : null}
      </div>
    );
  }

  if (section === "Follow-up Reminders") {
    return (
      <Card dir={direction} className="space-y-4 p-5">
        <h2 className="text-lg font-bold text-ink">{t.reminders}</h2>
        {loadError ? (
          <ErrorState
            title={t.retry}
            message={loadError}
            onRetry={() => void loadSection()}
          />
        ) : null}
        {!reminders.length && !loadError ? (
          <EmptyState title={t.reminders} description={t.noReminder} />
        ) : null}
        {reminders.map((reminder) => (
          <ReminderRow
            key={`${reminder.source}-${reminder.reference_id}`}
            reminder={reminder}
          />
        ))}
      </Card>
    );
  }

  return (
    <div dir={direction} className="space-y-4">
      {loadError && (
        <ErrorState
          title={t.retry}
          message={loadError}
          onRetry={() => void loadFeedback(feedbackPage)}
        />
      )}
      <Card className="space-y-4 p-5">
        <h2 className="text-lg font-bold text-ink">{t.feedbackTitle}</h2>
        {formError && (
          <p role="alert" className="text-sm text-red-700">
            {formError}
          </p>
        )}
        {notice && (
          <p role="status" className="text-sm text-emerald-700">
            {notice}
          </p>
        )}
        <form
          className="space-y-3"
          onSubmit={(event) => void handleSubmitFeedback(event)}
        >
          <label className="block text-sm font-medium">
            {t.rating}
            <select
              aria-label={t.rating}
              className="mt-1 block w-full rounded-lg border border-line bg-canvas p-2"
              value={rating}
              onChange={(event) => setRating(Number(event.target.value))}
            >
              {[5, 4, 3, 2, 1].map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-sm font-medium">
            {t.category}
            <select
              aria-label={t.category}
              className="mt-1 block w-full rounded-lg border border-line bg-canvas p-2"
              value={category}
              onChange={(event) =>
                setCategory(event.target.value as PatientPortalFeedbackCategory)
              }
            >
              {(
                Object.keys(t.categories) as PatientPortalFeedbackCategory[]
              ).map((value) => (
                <option key={value} value={value}>
                  {t.categories[value]}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-sm font-medium">
            {t.comments}
            <textarea
              aria-label={t.comments}
              className="mt-1 block w-full rounded-lg border border-line bg-canvas p-2"
              maxLength={2000}
              rows={4}
              value={comments}
              onChange={(event) => setComments(event.target.value)}
            />
          </label>
          <Button type="submit" disabled={submitting}>
            {submitting ? t.submitting : t.submit}
          </Button>
        </form>
      </Card>
      <Card className="space-y-3 p-5">
        <h2 className="text-lg font-bold text-ink">{t.feedback}</h2>
        {loading ? (
          <LoadingState message={t.loading} />
        ) : feedbackRows.length ? (
          <div className="space-y-2">
            {feedbackRows.map((row) => (
              <article
                key={row.id}
                className="rounded-lg border border-line p-3"
              >
                <div className="flex flex-wrap justify-between gap-2">
                  <strong>{row.feedback_number}</strong>
                  <StatusBadge label={`${row.rating}/5`} tone="neutral" />
                </div>
                <p className="text-xs text-muted">
                  {t.categories[row.category]} · {row.submitted_at}
                </p>
                {row.comments ? (
                  <p className="mt-2 whitespace-pre-wrap text-sm">
                    {row.comments}
                  </p>
                ) : null}
              </article>
            ))}
          </div>
        ) : (
          <EmptyState title={t.feedback} description={t.noFeedback} />
        )}
        {feedbackCount > 25 ? (
          <div className="flex items-center justify-between">
            <Button
              type="button"
              variant="secondary"
              disabled={loading || feedbackPage <= 1}
              onClick={() => void loadFeedback(feedbackPage - 1)}
            >
              {t.previous}
            </Button>
            <span className="text-sm">
              {t.page} {feedbackPage} / {Math.ceil(feedbackCount / 25)}
            </span>
            <Button
              type="button"
              variant="secondary"
              disabled={loading || feedbackPage * 25 >= feedbackCount}
              onClick={() => void loadFeedback(feedbackPage + 1)}
            >
              {t.next}
            </Button>
          </div>
        ) : null}
      </Card>
    </div>
  );
}

function DischargeSummaryCard({
  summary,
  copy,
  pdfBusy,
  patientContextId,
  onPdf,
}: {
  summary: PatientPortalDischargeSummary;
  copy: Copy;
  pdfBusy: string | null;
  patientContextId: string | null;
  onPdf: (
    key: string,
    filename: string,
    fetcher: () => Promise<Blob>,
    view?: boolean,
  ) => Promise<void>;
}) {
  const filename = `${summary.summary_number}.pdf`;
  return (
    <Card className="space-y-3 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-bold text-ink">{summary.summary_number}</h2>
          <p className="text-sm text-muted">
            {summary.admission_number} · {summary.department_name}
          </p>
          <p className="text-xs text-muted">{summary.approved_at_ist}</p>
        </div>
        <div className="flex gap-2">
          <Button
            type="button"
            variant="secondary"
            disabled={pdfBusy === `${summary.id}-view`}
            onClick={() =>
              void onPdf(
                `${summary.id}-view`,
                filename,
                () =>
                  patientContextId
                    ? downloadPatientDischargeSummaryPdf(
                        summary.id,
                        false,
                        patientContextId,
                      )
                    : downloadPatientDischargeSummaryPdf(summary.id, false),
                true,
              )
            }
          >
            {copy.viewPdf}
          </Button>
          <Button
            type="button"
            variant="secondary"
            disabled={pdfBusy === `${summary.id}-download`}
            onClick={() =>
              void onPdf(`${summary.id}-download`, filename, () =>
                patientContextId
                  ? downloadPatientDischargeSummaryPdf(
                      summary.id,
                      true,
                      patientContextId,
                    )
                  : downloadPatientDischargeSummaryPdf(summary.id, true),
              )
            }
          >
            {copy.downloadPdf}
          </Button>
        </div>
      </div>
      <dl className="grid gap-3 text-sm sm:grid-cols-2">
        <div>
          <dt className="font-semibold">{copy.dischargeDiagnosis}</dt>
          <dd>{summary.final_diagnosis}</dd>
        </div>
        <div>
          <dt className="font-semibold">{copy.conditionAtDischarge}</dt>
          <dd>{summary.condition_at_discharge}</dd>
        </div>
        <div>
          <dt className="font-semibold">{copy.hospitalCourse}</dt>
          <dd>{summary.hospital_course}</dd>
        </div>
        <div>
          <dt className="font-semibold">{copy.procedures}</dt>
          <dd>{summary.procedures_performed || "—"}</dd>
        </div>
        <div>
          <dt className="font-semibold">{copy.dischargeMedications}</dt>
          <dd>{summary.discharge_medications_note || "—"}</dd>
        </div>
        <div>
          <dt className="font-semibold">{copy.followUpInstructions}</dt>
          <dd>
            {summary.follow_up_instructions || "—"}
            {summary.follow_up_date ? ` · ${summary.follow_up_date}` : ""}
          </dd>
        </div>
      </dl>
    </Card>
  );
}

function ReminderRow({
  reminder,
}: {
  reminder: PatientPortalFollowUpReminder;
}) {
  return (
    <article className="rounded-lg border border-line p-3">
      <div className="flex flex-wrap justify-between gap-2">
        <strong>{reminder.reference_number}</strong>
        <StatusBadge
          label={reminder.status}
          tone={reminder.overdue ? "error" : "neutral"}
        />
      </div>
      <p className="text-sm text-muted">
        {reminder.due_date} · {reminder.department_name ?? "—"} ·{" "}
        {reminder.doctor_name ?? "—"}
      </p>
      <p className="mt-1 text-sm">{reminder.instructions}</p>
      <p className="text-xs text-muted">{reminder.source}</p>
    </article>
  );
}

function ProtectedPdfViewer({
  filename,
  url,
  closeLabel,
  onClose,
}: {
  filename: string;
  url: string;
  closeLabel: string;
  onClose: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/60 p-3">
      <section
        aria-label={filename}
        aria-modal="true"
        className="flex h-[90vh] w-full max-w-5xl flex-col rounded-xl bg-canvas p-3 shadow-xl"
        role="dialog"
      >
        <div className="mb-2 flex items-center justify-between gap-3">
          <h2 className="truncate font-semibold">{filename}</h2>
          <Button type="button" variant="secondary" onClick={onClose}>
            {closeLabel}
          </Button>
        </div>
        <iframe
          className="min-h-0 flex-1 rounded-lg border border-line"
          src={url}
          title={filename}
        />
      </section>
    </div>
  );
}
