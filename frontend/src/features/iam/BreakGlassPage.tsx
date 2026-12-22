import { useCallback, useEffect, useState } from "react";
import { Navigate, useNavigate, useParams } from "react-router-dom";

import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { apiRequestLive } from "@/lib/api/client";
import { usePreferences } from "@/app/usePreferences";
import { useAuth } from "@/features/iam/authContextHelpers";

type Grant = {
  id: string;
  patient_id: string;
  expires_at: string;
  started_at?: string;
  ended_at?: string | null;
  status?: "active" | "ended" | "expired" | "revoked";
  reason_code: string;
  justification?: string;
  allowed_record_categories?: string[];
  allowed_actions?: string[];
};
type Policy = { version: number; duration_minutes: number; review_deadline_hours: number; allowed_record_categories: string[]; allowed_actions: string[]; reauthentication_mode: string } | null;
type GrantEvent = { id: string; event_time: string; action: string; outcome: string; actor_role_code: string; reason: string };

const text = {
  en: { loading: "Verifying authenticated session…", back: "← Back to Doctor workspace", eyebrow: "EMERGENCY PATIENT ACCESS", title: "Break-Glass — restricted clinical access", intro: "Use only when immediate patient care requires access outside normal authorization. Every action is audited.", active: "BREAK-GLASS ACTIVE", selected: "Selected patient", remaining: "min remaining", scope: "The server enforces this patient, category, read-only, session and expiry scope on each request.", end: "End emergency access", request: "Request emergency access", requirements: "An active R-03 Doctor session, enabled published same-hospital policy, patient, justification and fresh password verification are required.", policy: "Policy v{version}: read-only access for {minutes} minutes. Categories: {categories}. Password reauthentication required.", unavailable: "Emergency access is unavailable: no enabled published hospital policy or deployment feature gate is active.", patient: "Patient record ID", patientHint: "Select or verify the correct patient record in the clinical workflow before requesting access.", reason: "Emergency reason", chooseReason: "Select an emergency reason", justification: "Clinical justification", password: "Verify identity with password", confirm: "I confirm this access is necessary for emergency patient care.", activate: "Verify identity and activate", verifying: "Verifying…", errorActivate: "Emergency access could not be activated. Check eligibility, patient hospital, justification and step-up verification.", errorEnd: "Emergency access could not be ended.", errorLoad: "Emergency access status could not be verified. Activation is disabled until the server status is available.", history: "My emergency access history", noHistory: "No prior grants are available.", historyError: "Grant history is unavailable for this Doctor session.", events: "View event history", hideEvents: "Hide event history", eventsError: "Event history is not available for this grant in the current session.", eventTime: "Time", action: "Action", outcome: "Outcome", reasonLabel: "Reason", categories: "Categories", actions: "Actions", reasonLife: "Life-threatening emergency", reasonUnconscious: "Unconscious patient", reasonDeterioration: "Critical deterioration", reasonConsult: "Emergency consultation", eventLoad: "Loading events…", eventEmpty: "No grant audit events returned." },
  te: { loading: "ప్రామాణీకరించిన సెషన్‌ను ధృవీకరిస్తోంది…", back: "← వైద్యుడి వర్క్‌స్పేస్‌కు తిరిగి వెళ్ళండి", eyebrow: "అత్యవసర రోగి ప్రవేశం", title: "Break-Glass — పరిమిత వైద్య ప్రవేశం", intro: "సాధారణ అనుమతి వెలుపల తక్షణ వైద్య సంరక్షణ అవసరమైనప్పుడే ఉపయోగించండి. ప్రతి చర్య ఆడిట్ అవుతుంది.", active: "BREAK-GLASS యాక్టివ్", selected: "ఎంచుకున్న రోగి", remaining: "నిమిషాలు మిగిలాయి", scope: "ప్రతి అభ్యర్థనలో సర్వర్ రోగి, వర్గం, చదవడానికి మాత్రమే, సెషన్ మరియు గడువు పరిధిని అమలు చేస్తుంది.", end: "అత్యవసర ప్రవేశాన్ని ముగించండి", request: "అత్యవసర ప్రవేశం కోరండి", requirements: "యాక్టివ్ R-03 వైద్యుడి సెషన్, ప్రచురించబడిన హాస్పిటల్ పాలసీ, రోగి, కారణం మరియు తాజా పాస్‌వర్డ్ ధృవీకరణ అవసరం.", policy: "పాలసీ v{version}: {minutes} నిమిషాల పాటు చదవడానికి మాత్రమే ప్రవేశం. వర్గాలు: {categories}. పాస్‌వర్డ్ ధృవీకరణ అవసరం.", unavailable: "ప్రచురించబడిన పాలసీ లేదా డిప్లాయ్‌మెంట్ ఫీచర్ గేట్ యాక్టివ్‌లో లేదు; ప్రవేశం అందుబాటులో లేదు.", patient: "రోగి రికార్డు ID", patientHint: "ప్రవేశం కోరే ముందు క్లినికల్ వర్క్‌ఫ్లోలో సరైన రోగి రికార్డును ధృవీకరించండి.", reason: "అత్యవసర కారణం", chooseReason: "అత్యవసర కారణాన్ని ఎంచుకోండి", justification: "వైద్య కారణ వివరణ", password: "పాస్‌వర్డ్‌తో గుర్తింపును ధృవీకరించండి", confirm: "ఈ ప్రవేశం అత్యవసర రోగి సంరక్షణకు అవసరమని ధృవీకరిస్తున్నాను.", activate: "ధృవీకరించి ప్రవేశం ప్రారంభించండి", verifying: "ధృవీకరిస్తోంది…", errorActivate: "ప్రవేశం ప్రారంభం కాలేదు. అర్హత, హాస్పిటల్, కారణం మరియు పాస్‌వర్డ్‌ను తనిఖీ చేయండి.", errorEnd: "అత్యవసర ప్రవేశాన్ని ముగించలేకపోయాం.", errorLoad: "అత్యవసర ప్రవేశ స్థితి ధృవీకరణ కాలేదు. సర్వర్ స్థితి వచ్చే వరకు యాక్టివేషన్ నిలిపివేయబడింది.", history: "నా అత్యవసర ప్రవేశ చరిత్ర", noHistory: "మునుపటి గ్రాంట్లు లేవు.", historyError: "ఈ వైద్యుడి సెషన్‌లో గ్రాంట్ చరిత్ర అందుబాటులో లేదు.", events: "ఈవెంట్ చరిత్ర చూడండి", hideEvents: "ఈవెంట్ చరిత్ర దాచండి", eventsError: "ప్రస్తుత సెషన్‌లో ఈ గ్రాంట్ చరిత్ర అందుబాటులో లేదు.", eventTime: "సమయం", action: "చర్య", outcome: "ఫలితం", reasonLabel: "కారణం", categories: "వర్గాలు", actions: "చర్యలు", reasonLife: "ప్రాణాపాయ అత్యవసరం", reasonUnconscious: "స్పృహలేని రోగి", reasonDeterioration: "తీవ్రమైన క్షీణత", reasonConsult: "అత్యవసర సంప్రదింపు", eventLoad: "ఈవెంట్‌లు లోడ్ అవుతున్నాయి…", eventEmpty: "గ్రాంట్ ఆడిట్ ఈవెంట్‌లు లేవు." },
  hi: { loading: "प्रमाणित सत्र जाँचा जा रहा है…", back: "← डॉक्टर वर्कस्पेस पर लौटें", eyebrow: "आपातकालीन रोगी पहुँच", title: "Break-Glass — सीमित क्लिनिकल पहुँच", intro: "सामान्य अनुमति से बाहर तत्काल रोगी देखभाल आवश्यक होने पर ही उपयोग करें। हर कार्रवाई का ऑडिट होता है।", active: "BREAK-GLASS सक्रिय", selected: "चुना गया रोगी", remaining: "मिनट शेष", scope: "हर अनुरोध पर सर्वर रोगी, श्रेणी, केवल-पठन, सत्र और समय-सीमा लागू करता है।", end: "आपातकालीन पहुँच समाप्त करें", request: "आपातकालीन पहुँच माँगें", requirements: "सक्रिय R-03 डॉक्टर सत्र, प्रकाशित सक्षम अस्पताल नीति, रोगी, कारण और नया पासवर्ड सत्यापन आवश्यक है।", policy: "नीति v{version}: {minutes} मिनट केवल-पठन पहुँच। श्रेणियाँ: {categories}। पासवर्ड पुनः सत्यापन आवश्यक।", unavailable: "प्रकाशित नीति या डिप्लॉयमेंट सुविधा सक्रिय नहीं है; आपातकालीन पहुँच उपलब्ध नहीं है।", patient: "रोगी रिकॉर्ड ID", patientHint: "पहुँच माँगने से पहले क्लिनिकल वर्कफ़्लो में सही रोगी रिकॉर्ड सत्यापित करें।", reason: "आपातकालीन कारण", chooseReason: "आपातकालीन कारण चुनें", justification: "क्लिनिकल औचित्य", password: "पासवर्ड से पहचान सत्यापित करें", confirm: "मैं पुष्टि करता/करती हूँ कि यह पहुँच आपातकालीन रोगी देखभाल के लिए आवश्यक है।", activate: "पहचान सत्यापित कर सक्रिय करें", verifying: "सत्यापन जारी…", errorActivate: "पहुँच सक्रिय नहीं हुई। पात्रता, अस्पताल, औचित्य और पासवर्ड जाँचें।", errorEnd: "आपातकालीन पहुँच समाप्त नहीं हुई।", errorLoad: "आपातकालीन पहुँच की स्थिति सत्यापित नहीं हुई। सर्वर स्थिति मिलने तक सक्रियण बंद है।", history: "मेरी आपातकालीन पहुँच का इतिहास", noHistory: "कोई पिछला ग्रांट उपलब्ध नहीं है।", historyError: "इस डॉक्टर सत्र में ग्रांट इतिहास उपलब्ध नहीं है।", events: "इवेंट इतिहास देखें", hideEvents: "इवेंट इतिहास छिपाएँ", eventsError: "वर्तमान सत्र में इस ग्रांट का इतिहास उपलब्ध नहीं है।", eventTime: "समय", action: "कार्रवाई", outcome: "परिणाम", reasonLabel: "कारण", categories: "श्रेणियाँ", actions: "कार्रवाई", reasonLife: "जानलेवा आपातस्थिति", reasonUnconscious: "बेहोश रोगी", reasonDeterioration: "गंभीर स्थिति बिगड़ना", reasonConsult: "आपातकालीन परामर्श", eventLoad: "इवेंट लोड हो रहे हैं…", eventEmpty: "कोई ग्रांट ऑडिट इवेंट नहीं मिला।" },
  ur: { loading: "مصدقہ سیشن کی تصدیق ہو رہی ہے…", back: "← ڈاکٹر ورک اسپیس پر واپس جائیں", eyebrow: "ہنگامی مریض تک رسائی", title: "Break-Glass — محدود طبی رسائی", intro: "صرف اس وقت استعمال کریں جب فوری مریض کی دیکھ بھال کے لیے معمول کی اجازت سے باہر رسائی ضروری ہو۔ ہر عمل کا آڈٹ ہوتا ہے۔", active: "BREAK-GLASS فعال", selected: "منتخب مریض", remaining: "منٹ باقی", scope: "سرور ہر درخواست پر مریض، زمرہ، صرف مطالعہ، سیشن اور میعاد کی پابندی نافذ کرتا ہے۔", end: "ہنگامی رسائی ختم کریں", request: "ہنگامی رسائی کی درخواست", requirements: "فعال R-03 ڈاکٹر سیشن، شائع شدہ فعال ہسپتال پالیسی، مریض، وجہ اور تازہ پاس ورڈ تصدیق ضروری ہے۔", policy: "پالیسی v{version}: {minutes} منٹ کے لیے صرف مطالعہ رسائی۔ زمرے: {categories}۔ پاس ورڈ دوبارہ تصدیق ضروری ہے۔", unavailable: "فعال شائع شدہ پالیسی یا تعیناتی فیچر گیٹ دستیاب نہیں؛ ہنگامی رسائی بند ہے۔", patient: "مریض ریکارڈ ID", patientHint: "رسائی کی درخواست سے پہلے طبی ورک فلو میں درست مریض ریکارڈ کی تصدیق کریں۔", reason: "ہنگامی وجہ", chooseReason: "ہنگامی وجہ منتخب کریں", justification: "طبی جواز", password: "پاس ورڈ سے شناخت کی تصدیق", confirm: "میں تصدیق کرتا/کرتی ہوں کہ یہ رسائی ہنگامی مریض کی دیکھ بھال کے لیے ضروری ہے۔", activate: "شناخت کی تصدیق کرکے فعال کریں", verifying: "تصدیق جاری…", errorActivate: "ہنگامی رسائی فعال نہ ہوسکی۔ اہلیت، ہسپتال، جواز اور پاس ورڈ چیک کریں۔", errorEnd: "ہنگامی رسائی ختم نہ ہوسکی۔", errorLoad: "ہنگامی رسائی کی حیثیت کی تصدیق نہیں ہوسکی۔ سرور کی تصدیق تک فعال کرنا بند ہے۔", history: "میری ہنگامی رسائی کی تاریخ", noHistory: "کوئی سابقہ گرانٹ دستیاب نہیں۔", historyError: "اس ڈاکٹر سیشن میں گرانٹ کی تاریخ دستیاب نہیں۔", events: "ایونٹ کی تاریخ دیکھیں", hideEvents: "ایونٹ کی تاریخ چھپائیں", eventsError: "موجودہ سیشن میں اس گرانٹ کی تاریخ دستیاب نہیں۔", eventTime: "وقت", action: "عمل", outcome: "نتیجہ", reasonLabel: "وجہ", categories: "زمرے", actions: "اعمال", reasonLife: "جان لیوا ہنگامی حالت", reasonUnconscious: "بے ہوش مریض", reasonDeterioration: "شدید بگاڑ", reasonConsult: "ہنگامی مشاورت", eventLoad: "ایونٹس لوڈ ہو رہے ہیں…", eventEmpty: "گرانٹ آڈٹ ایونٹس نہیں ملے۔" },
} as const;

const policyLoadingText = {
  en: "Checking Break-Glass policy and grant status…",
  te: "Break-Glass విధానం మరియు గ్రాంట్ స్థితిని తనిఖీ చేస్తోంది…",
  hi: "Break-Glass नीति और ग्रांट स्थिति की जाँच हो रही है…",
  ur: "Break-Glass پالیسی اور گرانٹ کی حالت کی جانچ ہو رہی ہے…",
} as const;

export function BreakGlassPage() {
  const { slug } = useParams();
  const { user, loading, activeWorkspace } = useAuth();
  const navigate = useNavigate();
  const { lang } = usePreferences();
  const language = (["en", "te", "hi", "ur"][lang] ?? "en") as keyof typeof text;
  const t = text[language];
  const [active, setActive] = useState<Grant | null>(null);
  const [policy, setPolicy] = useState<Policy>(null);
  const [statusLoading, setStatusLoading] = useState(true);
  const [history, setHistory] = useState<Grant[]>([]);
  const [historyError, setHistoryError] = useState(false);
  const [statusError, setStatusError] = useState(false);
  const [eventGrant, setEventGrant] = useState<string | null>(null);
  const [events, setEvents] = useState<GrantEvent[]>([]);
  const [eventsError, setEventsError] = useState(false);
  const [eventsLoading, setEventsLoading] = useState(false);
  const [patientId, setPatientId] = useState("");
  const [reasonCode, setReasonCode] = useState("");
  const [reasonText, setReasonText] = useState("");
  const [password, setPassword] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [clock, setClock] = useState(Date.now());
  const authorized = Boolean(user && slug === "doctor" && activeWorkspace?.slug === "doctor" && activeWorkspace.role_code === "R-03");
  const patientIdValid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(patientId.trim());
  const remaining = active ? Math.max(0, Math.ceil((new Date(active.expires_at).getTime() - clock) / 60000)) : 0;

  const refresh = useCallback(async () => {
    setStatusLoading(true);
    const [grantResult, policyResult, historyResult] = await Promise.allSettled([
      apiRequestLive<Grant[]>("/iam/break-glass/grants/active/"),
      apiRequestLive<Policy>("/iam/break-glass/policies/active/"),
      apiRequestLive<Grant[]>("/iam/break-glass/grants/mine/"),
    ]);
    if (grantResult.status === "fulfilled") setActive(grantResult.value.data[0] ?? null);
    else setActive(null);
    if (policyResult.status === "fulfilled") setPolicy(policyResult.value.data);
    else setPolicy(null);
    setStatusError(grantResult.status === "rejected" || policyResult.status === "rejected");
    if (historyResult.status === "fulfilled") { setHistory(historyResult.value.data); setHistoryError(false); }
    else { setHistory([]); setHistoryError(true); }
    setStatusLoading(false);
  }, []);

  useEffect(() => {
    if (!loading && authorized) void refresh();
  }, [authorized, loading, refresh]);
  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  useEffect(() => {
    if (active && remaining === 0) void refresh();
  }, [active, remaining, refresh]);

  const activate = async (event: React.FormEvent) => {
    event.preventDefault(); setError(""); setBusy(true);
    try {
      const result = await apiRequestLive<Grant>("/iam/break-glass/grants/", { method: "POST", body: JSON.stringify({ patient_id: patientId, reason_code: reasonCode, reason_text: reasonText, step_up_password: password, confirm_emergency_need: confirmed }) });
      setPassword(""); setActive(result.data); setPatientId(""); setReasonCode(""); setReasonText(""); setConfirmed(false); await refresh();
    } catch { setError(t.errorActivate); }
    finally { setBusy(false); }
  };
  const end = async () => {
    if (!active) return; setBusy(true); setError("");
    try { await apiRequestLive(`/iam/break-glass/grants/${active.id}/end/`, { method: "POST", body: JSON.stringify({ reason: "clinician_ended" }) }); setActive(null); await refresh(); }
    catch { setError(t.errorEnd); } finally { setBusy(false); }
  };
  const toggleEvents = async (grantId: string) => {
    if (eventGrant === grantId) { setEventGrant(null); setEvents([]); setEventsError(false); return; }
    setEventGrant(grantId); setEvents([]); setEventsError(false); setEventsLoading(true);
    try { const result = await apiRequestLive<GrantEvent[]>(`/iam/break-glass/grants/${encodeURIComponent(grantId)}/events/`); setEvents(result.data); }
    catch { setEventsError(true); } finally { setEventsLoading(false); }
  };

  if (loading) return <main className="p-6 text-muted">{t.loading}</main>;
  if (!authorized) return <Navigate to="/login/doctor" replace />;

  return <main className="mx-auto w-full max-w-4xl space-y-6 p-6" dir={language === "ur" ? "rtl" : "ltr"}>
    <button className="text-sm font-semibold text-teal-700" onClick={() => navigate(`/portal/${slug}`)}>{t.back}</button>
    <Card className="border-amber-300 bg-amber-50 p-6"><p className="text-xs font-bold tracking-wider text-amber-800">{t.eyebrow}</p><h1 className="mt-1 text-2xl font-bold">{t.title}</h1><p className="mt-2 text-sm text-muted">{t.intro}</p></Card>
    {active && <Card className="space-y-4 border-red-400 bg-red-50 p-6"><div className="flex flex-wrap items-center justify-between gap-3"><div><p className="font-bold text-red-800">{t.active}</p><p className="text-sm">{t.selected}: {active.patient_id}</p></div><strong className="text-2xl text-red-800" aria-live="polite">{remaining} {t.remaining}</strong></div><p className="text-sm">{t.scope}</p><p className="text-xs">{t.categories}: {(active.allowed_record_categories ?? policy?.allowed_record_categories ?? []).join(", ") || "—"}; {t.actions}: {(active.allowed_actions ?? policy?.allowed_actions ?? []).join(", ") || "—"}</p><Button onClick={() => void end()} disabled={busy} variant="secondary">{t.end}</Button></Card>}
    {!active && <Card className="p-6"><form className="space-y-5" onSubmit={(event) => void activate(event)}><div><h2 className="text-xl font-bold">{t.request}</h2><p className="text-sm text-muted">{t.requirements}</p></div>
      {statusLoading ? <div className="rounded-md border border-line bg-muted/10 p-3 text-sm" role="status">{policyLoadingText[language]}</div> : statusError ? <div className="rounded-md border border-red-300 bg-red-50 p-3 text-sm" role="alert">{t.errorLoad}</div> : policy ? <div className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm" role="status">{t.policy.replace("{version}", String(policy.version)).replace("{minutes}", String(policy.duration_minutes)).replace("{categories}", policy.allowed_record_categories.join(", ") || "none")}</div> : <div className="rounded-md border border-line bg-muted/10 p-3 text-sm" role="status">{t.unavailable}</div>}
      <label className="block text-sm font-semibold">{t.patient}<input className="mt-2 w-full rounded-md border border-line px-3 py-2" value={patientId} onChange={(event) => setPatientId(event.target.value)} required pattern="[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}" title="Enter the patient record UUID from an authorized clinical workflow." placeholder="UUID" /><span className="mt-1 block text-xs font-normal text-muted">{t.patientHint}</span></label>
      <label className="block text-sm font-semibold">{t.reason}<select className="mt-2 w-full rounded-md border border-line bg-surface px-3 py-2" value={reasonCode} onChange={(event) => setReasonCode(event.target.value)} required><option value="">{t.chooseReason}</option><option value="life_threatening_emergency">{t.reasonLife}</option><option value="unconscious_patient">{t.reasonUnconscious}</option><option value="critical_deterioration">{t.reasonDeterioration}</option><option value="emergency_consultation">{t.reasonConsult}</option></select></label>
      <label className="block text-sm font-semibold">{t.justification}<textarea className="mt-2 min-h-24 w-full rounded-md border border-line p-3" value={reasonText} onChange={(event) => setReasonText(event.target.value)} required minLength={10} maxLength={2000} /></label>
      <label className="block text-sm font-semibold">{t.password}<input className="mt-2 w-full rounded-md border border-line px-3 py-2" type="password" value={password} onChange={(event) => setPassword(event.target.value)} required autoComplete="current-password" /></label>
      <label className="flex gap-2 text-sm"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />{t.confirm}</label>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}<Button type="submit" disabled={busy || statusLoading || statusError || !patientIdValid || !confirmed || !reasonCode || reasonText.trim().length < 10 || !password || !policy}>{busy ? t.verifying : t.activate}</Button>
    </form></Card>}
    <Card className="space-y-3"><h2 className="text-lg font-bold">{t.history}</h2>{historyError ? <p role="alert" className="text-sm text-red-700">{t.historyError}</p> : history.length === 0 ? <p className="text-sm text-muted">{t.noHistory}</p> : <ul className="space-y-3">{history.map((grant) => <li key={grant.id} className="rounded-md border border-line p-3"><div className="flex flex-wrap items-center justify-between gap-2"><div><p className="font-semibold">{grant.status ?? "—"} · {grant.reason_code}</p><p className="text-xs text-muted">{grant.patient_id} · {new Date(grant.started_at ?? grant.expires_at).toLocaleString()}</p></div><Button type="button" variant="secondary" onClick={() => void toggleEvents(grant.id)}>{eventGrant === grant.id ? t.hideEvents : t.events}</Button></div>{eventGrant === grant.id && <div className="mt-3 border-t border-line pt-3">{eventsLoading ? <p className="text-sm text-muted">{t.eventLoad}</p> : eventsError ? <p role="alert" className="text-sm text-red-700">{t.eventsError}</p> : events.length === 0 ? <p className="text-sm text-muted">{t.eventEmpty}</p> : <ul className="space-y-2">{events.map((item) => <li key={item.id} className="text-xs"><strong>{new Date(item.event_time).toLocaleString()}</strong> · {item.action} · {item.outcome}{item.reason ? ` · ${item.reason}` : ""}</li>)}</ul>}</div>}</li>)}</ul>}</Card>
  </main>;
}
