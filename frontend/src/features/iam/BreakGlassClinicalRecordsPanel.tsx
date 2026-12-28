import { useEffect, useMemo, useState } from "react";

import { Card } from "@/components/ui/card";
import { apiRequestLive } from "@/lib/api/client";

type Allergy = {
  id: string;
  substance: string;
  reaction: string | null;
  severity: string | null;
  status: string;
  onset_date: string | null;
};
type Diagnosis = {
  id: string;
  diagnosis_text: string;
  diagnosis_type: string;
  status: string;
  is_primary: boolean;
  recorded_at: string;
  recorded_by_name: string;
};
type ClinicalNote = {
  id: string;
  note_type: string;
  note_status: string;
  current_version: number;
  latest_content: Record<string, unknown> | null;
  created_by_name: string;
  finalized_at: string | null;
};

const labels = {
  en: { title: "Emergency Clinical Records · read only", intro: "The server checks the active patient-specific grant again for every request. This panel has no clinical write actions.", allergies: "Allergies", diagnoses: "Encounter diagnoses", notes: "Clinical notes", documents: "Discharge summary", loading: "Loading permitted records…", empty: "No records are available in this permitted category.", unavailable: "No scoped read endpoint is available for the permitted categories in this emergency context. No unsupported category was requested.", error: "One or more record reads were denied or unavailable. The server remains the authorization authority.", encounterMissing: "This Emergency visit has no linked clinical encounter, so encounter-scoped records are unavailable.", draft: "Draft", noContent: "No finalized note content is available.", viewPdf: "Open authorized discharge summary", scope: "Grant categories", expires: "Grant expires", primary: "Primary" },
  te: { title: "అత్యవసర క్లినికల్ రికార్డులు · చదవడానికి మాత్రమే", intro: "ప్రతి అభ్యర్థనకు సర్వర్ రోగి-ప్రత్యేక గ్రాంట్‌ను మళ్లీ తనిఖీ చేస్తుంది. ఈ ప్యానెల్‌లో క్లినికల్ మార్పు చర్యలు లేవు.", allergies: "అలర్జీలు", diagnoses: "సందర్శన నిర్ధారణలు", notes: "క్లినికల్ నోట్లు", documents: "డిశ్చార్జ్ సారాంశం", loading: "అనుమతించిన రికార్డులు లోడ్ అవుతున్నాయి…", empty: "ఈ అనుమతించిన విభాగంలో రికార్డులు లేవు.", unavailable: "ఈ అత్యవసర సందర్భంలో అనుమతించిన విభాగాలకు సురక్షిత రీడ్ API లేదు. మద్దతు లేని విభాగాన్ని అభ్యర్థించలేదు.", error: "కొన్ని రికార్డు అభ్యర్థనలు నిరాకరించబడ్డాయి లేదా అందుబాటులో లేవు. అనుమతిని సర్వర్ నిర్ణయిస్తుంది.", encounterMissing: "ఈ అత్యవసర సందర్శనకు క్లినికల్ సందర్శన లింక్ లేదు; సందర్శన రికార్డులు అందుబాటులో లేవు.", draft: "ముసాయిదా", noContent: "ఖరారు చేసిన నోట్ కంటెంట్ లేదు.", viewPdf: "అనుమతించిన డిశ్చార్జ్ సారాంశం తెరవండి", scope: "గ్రాంట్ విభాగాలు", expires: "గ్రాంట్ గడువు", primary: "ప్రధాన" },
  hi: { title: "आपातकालीन क्लिनिकल रिकॉर्ड · केवल पढ़ने के लिए", intro: "हर अनुरोध पर सर्वर सक्रिय रोगी-विशिष्ट ग्रांट की फिर जाँच करता है। इस पैनल में कोई क्लिनिकल बदलाव कार्रवाई नहीं है।", allergies: "एलर्जी", diagnoses: "एनकाउंटर निदान", notes: "क्लिनिकल नोट्स", documents: "डिस्चार्ज सारांश", loading: "अनुमत रिकॉर्ड लोड हो रहे हैं…", empty: "इस अनुमत श्रेणी में कोई रिकॉर्ड उपलब्ध नहीं है।", unavailable: "इस आपातकालीन संदर्भ में अनुमत श्रेणियों के लिए कोई scoped read API उपलब्ध नहीं है। असमर्थित श्रेणी का अनुरोध नहीं किया गया।", error: "कुछ रिकॉर्ड अनुरोध अस्वीकृत या अनुपलब्ध थे। प्राधिकरण सर्वर लागू करता है।", encounterMissing: "इस Emergency visit से कोई clinical encounter जुड़ा नहीं है; encounter रिकॉर्ड उपलब्ध नहीं हैं।", draft: "ड्राफ्ट", noContent: "कोई finalized note content उपलब्ध नहीं है।", viewPdf: "अनुमत डिस्चार्ज सारांश खोलें", scope: "ग्रांट श्रेणियाँ", expires: "ग्रांट समाप्ति", primary: "मुख्य" },
  ur: { title: "ہنگامی کلینیکل ریکارڈ · صرف مطالعہ", intro: "سرور ہر درخواست پر فعال مریض مخصوص گرانٹ دوبارہ جانچتا ہے۔ اس پینل میں کلینیکل ترمیم کی کوئی کارروائی نہیں۔", allergies: "الرجی", diagnoses: "انکاؤنٹر تشخیص", notes: "کلینیکل نوٹس", documents: "ڈسچارج خلاصہ", loading: "مجاز ریکارڈ لوڈ ہو رہے ہیں…", empty: "اس مجاز زمرے میں کوئی ریکارڈ دستیاب نہیں۔", unavailable: "اس ہنگامی سیاق میں مجاز زمروں کے لیے کوئی محفوظ ریڈ API دستیاب نہیں۔ غیر معاون زمرے کی درخواست نہیں کی گئی۔", error: "کچھ ریکارڈ درخواستیں مسترد یا دستیاب نہیں تھیں۔ اجازت سرور نافذ کرتا ہے۔", encounterMissing: "اس Emergency visit کے ساتھ کوئی کلینیکل انکاؤنٹر منسلک نہیں؛ انکاؤنٹر ریکارڈ دستیاب نہیں۔", draft: "مسودہ", noContent: "کوئی حتمی نوٹ مواد دستیاب نہیں۔", viewPdf: "مجاز ڈسچارج خلاصہ کھولیں", scope: "گرانٹ زمرے", expires: "گرانٹ کی میعاد", primary: "بنیادی" },
} as const;

export function BreakGlassClinicalRecordsPanel({
  patientId,
  encounterId,
  categories,
  expiresAt,
  language,
}: {
  patientId: string;
  encounterId: string | null;
  categories: string[];
  expiresAt: string;
  language: keyof typeof labels;
}) {
  const t = labels[language];
  const categorySet = useMemo(() => new Set(categories), [categories]);
  const canReadAllergies = categorySet.has("allergies");
  const canReadDiagnoses = categorySet.has("encounters") && categorySet.has("diagnoses");
  // Existing EMR note GET maps the Break-Glass encounters category to read-only note history.
  const canReadNotes = categorySet.has("encounters");
  const canReadEncounterRecords = Boolean(encounterId && (canReadDiagnoses || canReadNotes));
  const [allergies, setAllergies] = useState<Allergy[]>([]);
  const [diagnoses, setDiagnoses] = useState<Diagnosis[]>([]);
  const [notes, setNotes] = useState<ClinicalNote[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const hasSupportedRead = canReadAllergies || canReadEncounterRecords;

  useEffect(() => {
    let live = true;
    if (!hasSupportedRead) {
      setAllergies([]);
      setDiagnoses([]);
      setNotes([]);
      setLoading(false);
      setError(false);
      return () => { live = false; };
    }
    setLoading(true);
    setError(false);
    setAllergies([]);
    setDiagnoses([]);
    setNotes([]);
    const requests: Promise<void>[] = [];
    if (canReadAllergies) {
      requests.push(apiRequestLive<Allergy[]>(`/emr/patients/${encodeURIComponent(patientId)}/allergies/?page_size=50`)
        .then((response) => { if (live) setAllergies(response.data); })
        .catch(() => { if (live) setError(true); }));
    }
    if (canReadDiagnoses && encounterId) {
      requests.push(apiRequestLive<Diagnosis[]>(`/emr/encounters/${encodeURIComponent(encounterId)}/diagnoses/?page_size=50`)
        .then((response) => { if (live) setDiagnoses(response.data); })
        .catch(() => { if (live) setError(true); }));
    }
    if (canReadNotes && encounterId) {
      requests.push(apiRequestLive<ClinicalNote[]>(`/emr/encounters/${encodeURIComponent(encounterId)}/notes/?page_size=50`)
        .then((response) => { if (live) setNotes(response.data); })
        .catch(() => { if (live) setError(true); }));
    }
    void Promise.all(requests).finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [canReadAllergies, canReadDiagnoses, canReadNotes, encounterId, hasSupportedRead, patientId, refreshKey]);

  return <Card className="space-y-4 border-red-200" aria-label={t.title}>
    <div><h2 className="text-lg font-bold">{t.title}</h2><p className="text-sm text-muted">{t.intro}</p></div>
    <p className="text-xs text-muted">{t.scope}: {categories.join(", ") || "—"}</p>
    <p className="text-xs text-muted">{t.expires}: {new Date(expiresAt).toLocaleString(language === "ur" ? "ur-IN" : language === "hi" ? "hi-IN" : language === "te" ? "te-IN" : "en-IN")}</p>
    {loading && <p role="status" className="text-sm text-muted">{t.loading}</p>}
    {error && <p role="alert" className="text-sm text-red-700">{t.error}</p>}
    {!loading && !hasSupportedRead && <p role="status" className="text-sm text-muted">{t.unavailable}</p>}
    {!loading && (canReadDiagnoses || canReadNotes) && !encounterId && <p role="status" className="text-sm text-muted">{t.encounterMissing}</p>}
    {canReadAllergies && <section aria-label={t.allergies} className="space-y-2 border-t border-line pt-3"><h3 className="font-semibold">{t.allergies}</h3>{!loading && allergies.length === 0 ? <p className="text-sm text-muted">{t.empty}</p> : <ul className="space-y-2">{allergies.map((allergy) => <li key={allergy.id} className="rounded border border-line p-2 text-sm"><strong>{allergy.substance}</strong>{allergy.reaction ? ` · ${allergy.reaction}` : ""}{allergy.severity ? ` · ${allergy.severity}` : ""} · {allergy.status}</li>)}</ul>}</section>}
    {canReadDiagnoses && encounterId && <section aria-label={t.diagnoses} className="space-y-2 border-t border-line pt-3"><h3 className="font-semibold">{t.diagnoses}</h3>{!loading && diagnoses.length === 0 ? <p className="text-sm text-muted">{t.empty}</p> : <ul className="space-y-2">{diagnoses.map((diagnosis) => <li key={diagnosis.id} className="rounded border border-line p-2 text-sm"><strong>{diagnosis.diagnosis_text}</strong>{diagnosis.is_primary ? ` · ${t.primary}` : ""} · {diagnosis.diagnosis_type} · {diagnosis.status}</li>)}</ul>}</section>}
    {canReadNotes && encounterId && <section aria-label={t.notes} className="space-y-2 border-t border-line pt-3"><h3 className="font-semibold">{t.notes}</h3>{!loading && notes.length === 0 ? <p className="text-sm text-muted">{t.empty}</p> : <ul className="space-y-2">{notes.map((note) => <li key={note.id} className="rounded border border-line p-2 text-sm"><strong>{note.note_type}</strong> · {note.note_status} · v{note.current_version}{note.latest_content ? <pre className="mt-2 whitespace-pre-wrap font-sans text-xs">{JSON.stringify(note.latest_content, null, 2)}</pre> : <p className="mt-2 text-xs text-muted">{t.noContent}</p>}</li>)}</ul>}</section>}
    <button type="button" className="rounded border border-line px-3 py-2 text-sm font-semibold" disabled={loading || !hasSupportedRead} onClick={() => setRefreshKey((value) => value + 1)}>{language === "te" ? "మళ్లీ లోడ్ చేయండి" : language === "hi" ? "रिकॉर्ड फिर लोड करें" : language === "ur" ? "ریکارڈ دوبارہ لوڈ کریں" : "Refresh records"}</button>
  </Card>;
}
