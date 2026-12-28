import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";
import { usePreferences } from "@/app/usePreferences";
import { createIdempotencyKey } from "./api";
import type { PatientSummary } from "./types";

type HandoffResponse = {
  id: string;
  visit_number: string;
  patient_id: string;
  status: string;
  attending_doctor_id: string | null;
};

type EmergencyVisitDetail = {
  id: string;
  visit_number: string;
  patient_id: string | null;
  patient_name: string | null;
  patient_uhid: string | null;
  status: string;
  arrived_at: string;
  current_triage_category: string | null;
  triage_completed_at: string | null;
};

const copy = {
  en: { title: "Emergency clinical handoff", intro: "Find the existing patient record and send an emergency intake to the authorized Emergency worklist. This does not grant Break-Glass access.", search: "Search patient by name or UHID", searchHint: "Enter at least two characters. Results use your Reception patient scope.", complaint: "Reason for emergency handoff", submit: "Send to Emergency worklist", sending: "Sending…", noResults: "No matching patient in your Reception scope.", choose: "Select the patient", register: "Register patient in PAT", success: "Emergency visit {visit} was recorded for the Emergency clinical worklist.", error: "The emergency handoff could not be recorded. Check your Reception permission and patient selection.", required: "Select an existing patient and enter a brief handoff reason.", busy: "Searching…" },
  te: { title: "అత్యవసర వైద్య హ్యాండ్ఆఫ్", intro: "ఇప్పటికే ఉన్న రోగి రికార్డును వెతికి, అనుమతించిన ఎమర్జెన్సీ వర్క్‌లిస్ట్‌కు పంపండి. ఇది Break-Glass ప్రవేశాన్ని ఇవ్వదు.", search: "పేరు లేదా UHID ద్వారా రోగిని వెతకండి", searchHint: "కనీసం రెండు అక్షరాలు నమోదు చేయండి. ఫలితాలు మీ రిసెప్షన్ పరిధిలో ఉంటాయి.", complaint: "హ్యాండ్ఆఫ్ కారణం", submit: "ఎమర్జెన్సీ వర్క్‌లిస్ట్‌కు పంపండి", sending: "పంపుతోంది…", noResults: "మీ రిసెప్షన్ పరిధిలో సరిపోలే రోగి లేరు.", choose: "రోగిని ఎంచుకోండి", register: "PATలో రోగిని నమోదు చేయండి", success: "ఎమర్జెన్సీ సందర్శన {visit} నమోదు చేసి వర్క్‌లిస్ట్‌కు పంపబడింది.", error: "హ్యాండ్ఆఫ్ నమోదు కాలేదు. రిసెప్షన్ అనుమతి మరియు రోగి ఎంపికను తనిఖీ చేయండి.", required: "ఇప్పటికే ఉన్న రోగిని ఎంచుకుని కారణం నమోదు చేయండి.", busy: "వెతుకుతోంది…" },
  hi: { title: "आपातकालीन क्लिनिकल हैंडऑफ़", intro: "मौजूदा रोगी रिकॉर्ड खोजकर अधिकृत इमरजेंसी वर्कलिस्ट में भेजें। इससे Break-Glass access नहीं मिलता।", search: "नाम या UHID से रोगी खोजें", searchHint: "कम से कम दो अक्षर दर्ज करें। परिणाम आपके Reception दायरे तक सीमित हैं।", complaint: "हैंडऑफ़ का कारण", submit: "इमरजेंसी वर्कलिस्ट में भेजें", sending: "भेज रहे हैं…", noResults: "आपके Reception दायरे में कोई रोगी नहीं मिला।", choose: "रोगी चुनें", register: "PAT में रोगी का पंजीकरण करें", success: "इमरजेंसी विज़िट {visit} वर्कलिस्ट के लिए दर्ज हुई।", error: "हैंडऑफ़ दर्ज नहीं हुआ। Reception अनुमति और रोगी चयन जाँचें।", required: "मौजूदा रोगी चुनें और कारण दर्ज करें।", busy: "खोज रहे हैं…" },
  ur: { title: "ہنگامی طبی حوالگی", intro: "موجودہ مریض کا ریکارڈ تلاش کرکے مجاز ایمرجنسی ورک لسٹ میں بھیجیں۔ اس سے Break-Glass رسائی نہیں ملتی۔", search: "نام یا UHID سے مریض تلاش کریں", searchHint: "کم از کم دو حروف درج کریں۔ نتائج آپ کے Reception دائرے تک محدود ہیں۔", complaint: "حوالگی کی وجہ", submit: "ایمرجنسی ورک لسٹ میں بھیجیں", sending: "بھیجا جا رہا ہے…", noResults: "آپ کے Reception دائرے میں مریض نہیں ملا۔", choose: "مریض منتخب کریں", register: "PAT میں مریض کا اندراج کریں", success: "ایمرجنسی وزٹ {visit} ورک لسٹ کے لیے درج ہوگیا۔", error: "حوالگی درج نہیں ہوسکی۔ Reception اجازت اور مریض کا انتخاب چیک کریں۔", required: "موجودہ مریض منتخب کرکے وجہ درج کریں۔", busy: "تلاش جاری ہے…" },
} as const;

const statusCopy = {
  en: { view: "View Emergency Status", title: "Emergency status", refresh: "Refresh status", loading: "Loading the authorized Emergency visit…", error: "Emergency status could not be loaded. Your Reception permissions and the visit scope were checked by the server.", patient: "Patient", identifier: "Patient identifier", registered: "Registered", status: "Case status", triage: "Triage status", notTriaged: "Not triaged", close: "Close status" },
  te: { view: "అత్యవసర స్థితిని చూడండి", title: "అత్యవసర స్థితి", refresh: "స్థితిని మళ్లీ పొందండి", loading: "అనుమతించబడిన అత్యవసర సందర్శనను లోడ్ చేస్తోంది…", error: "అత్యవసర స్థితి అందుబాటులో లేదు. సర్వర్ మీ రిసెప్షన్ అనుమతులు మరియు సందర్శన పరిధిని తనిఖీ చేసింది.", patient: "రోగి", identifier: "రోగి గుర్తింపు", registered: "నమోదైన సమయం", status: "కేసు స్థితి", triage: "ట్రయాజ్ స్థితి", notTriaged: "ట్రయాజ్ చేయలేదు", close: "స్థితిని మూసివేయండి" },
  hi: { view: "आपात स्थिति देखें", title: "आपात स्थिति", refresh: "स्थिति फिर से लोड करें", loading: "अनुमत इमरजेंसी विज़िट लोड हो रही है…", error: "आपात स्थिति नहीं मिली। सर्वर ने आपके Reception अधिकार और विज़िट का दायरा जाँचा।", patient: "मरीज़", identifier: "मरीज़ पहचान", registered: "पंजीकरण समय", status: "केस स्थिति", triage: "ट्रायेज स्थिति", notTriaged: "ट्रायेज नहीं हुआ", close: "स्थिति बंद करें" },
  ur: { view: "ہنگامی حالت دیکھیں", title: "ہنگامی حالت", refresh: "حالت دوبارہ لوڈ کریں", loading: "مجاز ہنگامی وزٹ لوڈ ہو رہا ہے…", error: "ہنگامی حالت دستیاب نہیں۔ سرور نے Reception کی اجازت اور وزٹ کا دائرہ چیک کیا۔", patient: "مریض", identifier: "مریض کی شناخت", registered: "اندراج کا وقت", status: "کیس کی حالت", triage: "ٹرائیج کی حالت", notTriaged: "ٹرائیج نہیں ہوا", close: "حالت بند کریں" },
} as const;

const handoffFailureCopy = {
  en: {
    session: "Your session expired. Sign in again and retry.",
    permission: "Your account is not authorized to create an Emergency intake. Contact your administrator.",
    department: "Your Reception account is restricted from the Emergency department. Ask an ER/IAM administrator to review the approved intake scope.",
    departmentUnavailable: "No active clinical Emergency department is configured. Contact the hospital administrator.",
    patient: "The selected patient record is unavailable in this hospital. Search again and confirm the authorized record.",
    duplicate: "This patient already has an active Emergency visit. Open Emergency Status; do not submit another intake.",
    idempotency: "This request is already processing or conflicts with a previous attempt. Refresh Emergency Status before retrying.",
    validation: "The handoff details were not accepted. Check the patient and reason, then retry.",
    service: "The Emergency service could not complete the handoff. Contact support with the error code below.",
    network: "The Emergency service could not be reached. Check your connection and retry.",
  },
  te: {
    session: "మీ సెషన్ గడువు ముగిసింది. మళ్లీ సైన్ ఇన్ చేసి ప్రయత్నించండి.",
    permission: "మీ ఖాతాకు అత్యవసర నమోదు అనుమతి లేదు. నిర్వాహకుడిని సంప్రదించండి.",
    department: "మీ రిసెప్షన్ ఖాతాకు ఎమర్జెన్సీ విభాగం అనుమతి లేదు. ER/IAM నిర్వాహకుడిని సంప్రదించండి.",
    departmentUnavailable: "సక్రియ క్లినికల్ ఎమర్జెన్సీ విభాగం కాన్ఫిగర్ కాలేదు. ఆసుపత్రి నిర్వాహకుడిని సంప్రదించండి.",
    patient: "ఎంచుకున్న రోగి రికార్డు ఈ ఆసుపత్రిలో అందుబాటులో లేదు. మళ్లీ వెతికి అధీకృత రికార్డును నిర్ధారించండి.",
    duplicate: "ఈ రోగికి ఇప్పటికే క్రియాశీల అత్యవసర సందర్శన ఉంది. మరో నమోదు చేయకుండా Emergency Status ను తెరవండి.",
    idempotency: "ఈ అభ్యర్థన ఇప్పటికే ప్రాసెస్ అవుతోంది లేదా మునుపటి ప్రయత్నంతో విభేదిస్తోంది. మళ్లీ ప్రయత్నించే ముందు Emergency Status ను రిఫ్రెష్ చేయండి.",
    validation: "హ్యాండాఫ్ వివరాలు ఆమోదించబడలేదు. రోగి ఎంపిక, కారణం తనిఖీ చేసి మళ్లీ ప్రయత్నించండి.",
    service: "ఎమర్జెన్సీ సేవ హ్యాండాఫ్ పూర్తి చేయలేకపోయింది. క్రింది కోడ్‌తో సహాయాన్ని సంప్రదించండి.",
    network: "ఎమర్జెన్సీ సేవను చేరుకోలేకపోయాం. కనెక్షన్ తనిఖీ చేసి మళ్లీ ప్రయత్నించండి.",
  },
  hi: {
    session: "आपका सत्र समाप्त हो गया है। फिर से साइन इन करके प्रयास करें।",
    permission: "आपके खाते को Emergency intake बनाने की अनुमति नहीं है। व्यवस्थापक से संपर्क करें।",
    department: "आपका Reception खाता Emergency विभाग तक सीमित है। ER/IAM व्यवस्थापक से संपर्क करें।",
    departmentUnavailable: "सक्रिय क्लिनिकल Emergency विभाग कॉन्फ़िगर नहीं है। अस्पताल व्यवस्थापक से संपर्क करें।",
    patient: "चुना गया रोगी रिकॉर्ड इस अस्पताल में उपलब्ध नहीं है। फिर खोजकर अधिकृत रिकॉर्ड की पुष्टि करें।",
    duplicate: "इस रोगी की Emergency visit पहले से सक्रिय है। दूसरी intake न भेजें; Emergency Status खोलें।",
    idempotency: "यह अनुरोध पहले से चल रहा है या पिछले प्रयास से टकरा रहा है। फिर कोशिश से पहले Emergency Status रीफ़्रेश करें।",
    validation: "हैंडऑफ़ विवरण स्वीकार नहीं हुए। रोगी और कारण जाँचकर फिर प्रयास करें।",
    service: "Emergency सेवा हैंडऑफ़ पूरा नहीं कर सकी। नीचे दिए कोड के साथ सहायता से संपर्क करें।",
    network: "Emergency सेवा तक पहुँचा नहीं जा सका। कनेक्शन जाँचकर फिर प्रयास करें।",
  },
  ur: {
    session: "آپ کا سیشن ختم ہو گیا ہے۔ دوبارہ سائن اِن کرکے کوشش کریں۔",
    permission: "آپ کے اکاؤنٹ کو ایمرجنسی ان ٹیک بنانے کی اجازت نہیں۔ منتظم سے رابطہ کریں۔",
    department: "آپ کا Reception اکاؤنٹ ایمرجنسی شعبے تک محدود ہے۔ ER/IAM منتظم سے رابطہ کریں۔",
    departmentUnavailable: "فعال کلینیکل ایمرجنسی شعبہ ترتیب نہیں دیا گیا۔ ہسپتال منتظم سے رابطہ کریں۔",
    patient: "منتخب مریض کا ریکارڈ اس ہسپتال میں دستیاب نہیں۔ دوبارہ تلاش کرکے مجاز ریکارڈ کی تصدیق کریں۔",
    duplicate: "اس مریض کی ایمرجنسی وزٹ پہلے سے فعال ہے۔ دوسری حوالگی نہ بھیجیں؛ Emergency Status کھولیں۔",
    idempotency: "یہ درخواست پہلے سے جاری ہے یا پچھلی کوشش سے متصادم ہے۔ دوبارہ کوشش سے پہلے Emergency Status تازہ کریں۔",
    validation: "حوالگی کی تفصیل قبول نہیں ہوئی۔ مریض اور وجہ جانچ کر دوبارہ کوشش کریں۔",
    service: "ایمرجنسی سروس حوالگی مکمل نہیں کر سکی۔ نیچے دیے گئے کوڈ کے ساتھ معاونت سے رابطہ کریں۔",
    network: "ایمرجنسی سروس تک رسائی نہیں ہو سکی۔ کنکشن جانچ کر دوبارہ کوشش کریں۔",
  },
} as const;

function handoffFailureMessage(error: unknown, language: keyof typeof handoffFailureCopy): string {
  const text = handoffFailureCopy[language];
  const apiError = (error as Partial<ApiErrorEnvelope> | null)?.error;
  const code = typeof apiError?.code === "string" ? apiError.code : "";
  let message: string;

  switch (code) {
    case "AUTHENTICATION_REQUIRED":
      message = text.session;
      break;
    case "AUTH_PERMISSION_DENIED":
      message = /department/i.test(apiError?.message ?? "") ? text.department : text.permission;
      break;
    case "INVALID_DEPARTMENT":
      message = text.departmentUnavailable;
      break;
    case "RESOURCE_NOT_FOUND":
    case "NOT_FOUND":
      message = text.patient;
      break;
    case "DUPLICATE_ACTIVE_ER_VISIT":
    case "CONFLICTING_ACTIVE_ER_VISIT":
      message = text.duplicate;
      break;
    case "IDEMPOTENCY_PAYLOAD_CONFLICT":
    case "IDEMPOTENCY_REQUEST_IN_PROGRESS":
      message = text.idempotency;
      break;
    case "IDEMPOTENCY_KEY_REQUIRED":
    case "IDEMPOTENCY_KEY_INVALID":
    case "VALIDATION_ERROR":
      message = text.validation;
      break;
    default:
      message = code ? text.service : text.network;
  }

  return code ? `${message} (${code})` : message;
}

export function ReceptionEmergencyHandoff({ onRegisterPatient, view = "intake", storageKey = "nextcare:reception-emergency-visit:default" }: { onRegisterPatient?: () => void; view?: "intake" | "status"; storageKey?: string }) {
  const { lang } = usePreferences();
  const language = (["en", "te", "hi", "ur"][lang] ?? "en") as keyof typeof copy;
  const t = copy[language];
  const statusText = statusCopy[language];
  const [query, setQuery] = useState("");
  const [patients, setPatients] = useState<PatientSummary[]>([]);
  const [selected, setSelected] = useState<PatientSummary | null>(null);
  const [complaint, setComplaint] = useState("");
  const [searching, setSearching] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [savedVisit, setSavedVisit] = useState<{ id: string; visitNumber: string } | null>(() => {
    try {
      const stored = window.sessionStorage.getItem(storageKey);
      if (!stored) return null;
      const parsed = JSON.parse(stored) as { id?: unknown; visitNumber?: unknown };
      return typeof parsed.id === "string" && typeof parsed.visitNumber === "string"
        ? { id: parsed.id, visitNumber: parsed.visitNumber }
        : null;
    } catch {
      return null;
    }
  });
  const [visitDetail, setVisitDetail] = useState<EmergencyVisitDetail | null>(null);
  const [statusLoading, setStatusLoading] = useState(false);
  const [statusError, setStatusError] = useState(false);
  const idempotencyAttempt = useRef<{ payload: string; key: string } | null>(null);

  useEffect(() => {
    const term = query.trim();
    if (term.length < 2 || selected) { setPatients([]); return; }
    let live = true;
    const timer = window.setTimeout(async () => {
      setSearching(true);
      try {
        const result = await apiRequestLive<PatientSummary[]>(`/patients/?search=${encodeURIComponent(term)}&page_size=20`);
        if (live) setPatients(result.data.filter((patient) => !patient.merged_into_patient_id));
      } catch {
        if (live) setError(t.error);
      } finally {
        if (live) setSearching(false);
      }
    }, 250);
    return () => { live = false; window.clearTimeout(timer); };
  }, [query, selected, t.error]);

  const submit = async () => {
    setError(""); setNotice("");
    if (!selected || !complaint.trim()) { setError(t.required); return; }
    setBusy(true);
    try {
      const payload = { patient_id: selected.id, chief_complaint: complaint.trim(), arrival_mode: "walk_in" };
      const serializedPayload = JSON.stringify(payload);
      if (idempotencyAttempt.current?.payload !== serializedPayload) {
        idempotencyAttempt.current = { payload: serializedPayload, key: createIdempotencyKey() };
      }
      const result = await apiRequestLive<HandoffResponse>("/emergency/visits/", {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyAttempt.current.key },
        body: serializedPayload,
      });
      if (!result.data.id || !result.data.visit_number) {
        throw new Error("The Emergency API response did not include the persisted visit ID and reference.");
      }
      setSavedVisit({
        id: result.data.id,
        visitNumber: result.data.visit_number,
      });
      try {
        window.sessionStorage.setItem(storageKey, JSON.stringify({ id: result.data.id, visitNumber: result.data.visit_number }));
      } catch {
        // The visit remains available in the current component state if browser storage is unavailable.
      }
      setVisitDetail(null);
      setStatusError(false);
      setNotice(`${t.success.replace("{visit}", result.data.visit_number)} (ID: ${result.data.id})`);
      setSelected(null); setQuery(""); setComplaint(""); idempotencyAttempt.current = null;
    } catch (error) {
      setError(handoffFailureMessage(error, language));
    } finally { setBusy(false); }
  };

  const loadStatus = async () => {
    if (!savedVisit) return;
    setStatusLoading(true);
    setStatusError(false);
    try {
      const result = await apiRequestLive<EmergencyVisitDetail>(`/emergency/visits/${encodeURIComponent(savedVisit.id)}/`);
      if (result.data.id !== savedVisit.id) throw new Error("Emergency visit response did not match the requested visit.");
      setVisitDetail(result.data);
    } catch {
      setVisitDetail(null);
      setStatusError(true);
    } finally {
      setStatusLoading(false);
    }
  };

  useEffect(() => {
    if (view === "status" && savedVisit) void loadStatus();
    // A saved visit reference is revalidated through the authorized detail API on the Status page.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, savedVisit?.id]);

  return <Card className="space-y-3" dir={language === "ur" ? "rtl" : "ltr"}>
    <div><h3 className="text-base font-semibold text-ink">{t.title}</h3><p className="mt-1 text-sm text-muted">{t.intro}</p></div>
    {view !== "status" && <>
    <label className="block text-sm font-semibold">{t.search}
      <input className="mt-1 w-full rounded-md border border-line px-3 py-2" value={selected ? `${selected.full_name} (${selected.uhid})` : query} onChange={(event) => { setSelected(null); setQuery(event.target.value); setError(""); }} aria-describedby="emergency-handoff-search-help" />
    </label>
    <p id="emergency-handoff-search-help" className="text-xs text-muted">{t.searchHint}</p>
    {searching && <p role="status" className="text-sm text-muted">{t.busy}</p>}
    {!searching && query.trim().length >= 2 && !selected && patients.length === 0 && <div className="space-y-2"><p className="text-sm text-muted">{t.noResults}</p>{onRegisterPatient && <Button type="button" variant="secondary" onClick={onRegisterPatient}>{t.register}</Button>}</div>}
    {patients.length > 0 && !selected && <ul className="max-h-48 overflow-auto rounded-md border border-line" aria-label={t.choose}>{patients.map((patient) => <li key={patient.id}><button type="button" className="w-full px-3 py-2 text-left text-sm hover:bg-muted/10" onClick={() => { setSelected(patient); setQuery(""); setPatients([]); }}>{patient.full_name} · {patient.uhid}</button></li>)}</ul>}
    <label className="block text-sm font-semibold">{t.complaint}<textarea className="mt-1 min-h-20 w-full rounded-md border border-line p-3" maxLength={300} value={complaint} onChange={(event) => setComplaint(event.target.value)} /></label>
    </>}
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {notice && <p role="status" className="text-sm text-emerald-800">{notice}</p>}
    {view === "status" && !savedVisit && <p role="status" className="rounded-md border border-line bg-muted/10 p-3 text-sm">{language === "te" ? "ఈ సెషన్‌లో నమోదు చేసిన అత్యవసర సందర్శన లేదు." : language === "hi" ? "इस सत्र में कोई आपातकालीन विज़िट दर्ज नहीं की गई है।" : language === "ur" ? "اس سیشن میں کوئی ہنگامی وزٹ محفوظ नहीं है।" : "No Emergency visit has been recorded in this session."}</p>}
    {view === "status" && Boolean(savedVisit) && <section className="space-y-3 rounded-lg border border-line bg-surface p-4" aria-label={statusText.title}>
      <div className="flex flex-wrap items-center justify-between gap-2"><div><h4 className="font-semibold">{statusText.title}: {savedVisit?.visitNumber}</h4><p className="text-sm text-muted">{statusText.patient}: {visitDetail?.patient_name ?? "—"} · {visitDetail?.patient_uhid ?? "—"}</p></div><Button type="button" variant="secondary" disabled={statusLoading} onClick={() => void loadStatus()}>{statusText.refresh}</Button></div>
      {statusLoading && <p role="status" className="text-sm text-muted">{statusText.loading}</p>}
      {statusError && <p role="alert" className="text-sm text-red-700">{statusText.error}</p>}
      {visitDetail && !statusLoading && !statusError && <dl className="grid gap-2 text-sm sm:grid-cols-3"><div><dt className="text-muted">{statusText.status}</dt><dd>{visitDetail.status}</dd></div><div><dt className="text-muted">{statusText.registered}</dt><dd>{new Date(visitDetail.arrived_at).toLocaleString()}</dd></div><div><dt className="text-muted">{statusText.triage}</dt><dd>{visitDetail.current_triage_category ?? statusText.notTriaged}</dd></div><div><dt className="text-muted">{statusText.patient}</dt><dd>{visitDetail.patient_name ?? "—"}</dd></div><div><dt className="text-muted">{statusText.identifier}</dt><dd>{visitDetail.patient_uhid ?? "—"}</dd></div></dl>}
    </section>}
    {view !== "status" && <Button type="button" disabled={busy || !selected || !complaint.trim()} onClick={() => void submit()}>{busy ? t.sending : t.submit}</Button>}
  </Card>;
}
