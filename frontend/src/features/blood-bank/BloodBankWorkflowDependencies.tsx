import { useCallback, useEffect, useState } from "react";
import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import { getBloodBankDemoWorkflow, isBloodBankDemoWorkflowAvailable, runBloodBankDemoAction } from "./demoWorkflowApi";
import type { BloodDemoAction, BloodDemoActor, BloodDemoWorkflow } from "./demoWorkflowTypes";

const COPY = {
  en: { title: "Approval workflow demo", intro: "Scripted sample scenario only. No laboratory test or compatibility check is performed, and no real inventory moves.", request: "Demo request", patient: "Synthetic patient", component: "Requested component", unit: "Demo unit", demoTag: "DEMO SIMULATION ONLY", pending: "Waiting", done: "Simulated complete", next: "Next demo action", doctorReview: "Doctor review", labProcess: "Lab technician processing", labVerify: "Lab approver verification", doctorAuthorize: "Doctor issue authorization", reserve: "Blood Bank reserve", issue: "Blood Bank issue", returned: "Blood Bank return", doctorReviewAction: "Simulate Doctor review", labProcessAction: "Simulate Lab technician processing", labVerifyAction: "Simulate Lab approver verification", doctorAuthorizeAction: "Simulate Doctor authorization", reserveAction: "Simulate Blood Bank reserve", issueAction: "Simulate Blood Bank issue", returnAction: "Simulate Blood Bank return", reset: "Reset demo scenario", resetDone: "Demo scenario reset.", actionDone: "Demo step recorded.", actionError: "The demo step could not be recorded.", timeline: "Demo activity", noEvents: "No demo steps recorded yet.", viewOnly: "Scripted demo actions are available only in the mock preview.", actorDoctor: "Demo Doctor", actorLabTech: "Demo Laboratory Technician", actorLabApprover: "Demo Laboratory Approver", actorBloodBank: "Demo Blood Bank Staff", unitAvailable: "Available (demo)", unitReserved: "Reserved (demo)", unitIssued: "Issued (demo)", unitReturned: "Returned (demo)", simulatedNote: "Simulated step only; not a clinical record." },
  te: { title: "ఆమోద ప్రక్రియ డెమో", intro: "స్క్రిప్ట్ చేసిన నమూనా మాత్రమే. ప్రయోగశాల పరీక్ష లేదా అనుకూలత తనిఖీ జరగదు; నిజమైన నిల్వ కదలదు.", request: "డెమో అభ్యర్థన", patient: "కల్పిత రోగి", component: "కోరిన భాగం", unit: "డెమో యూనిట్", demoTag: "డెమో అనుకరణ మాత్రమే", pending: "వేచి ఉంది", done: "అనుకరణ పూర్తయింది", next: "తదుపరి డెమో చర్య", doctorReview: "వైద్యుడి సమీక్ష", labProcess: "ప్రయోగశాల సాంకేతిక నిపుణుడి ప్రక్రియ", labVerify: "ప్రయోగశాల ఆమోదకుడి ధృవీకరణ", doctorAuthorize: "వైద్యుడి జారీ అనుమతి", reserve: "బ్లడ్ బ్యాంక్ రిజర్వేషన్", issue: "బ్లడ్ బ్యాంక్ జారీ", returned: "బ్లడ్ బ్యాంక్ తిరిగి స్వీకరణ", doctorReviewAction: "వైద్యుడి సమీక్షను అనుకరించండి", labProcessAction: "ప్రయోగశాల ప్రక్రియను అనుకరించండి", labVerifyAction: "ప్రయోగశాల ధృవీకరణను అనుకరించండి", doctorAuthorizeAction: "వైద్యుడి అనుమతిని అనుకరించండి", reserveAction: "బ్లడ్ బ్యాంక్ రిజర్వేషన్‌ను అనుకరించండి", issueAction: "బ్లడ్ బ్యాంక్ జారీని అనుకరించండి", returnAction: "బ్లడ్ బ్యాంక్ తిరిగి స్వీకరణను అనుకరించండి", reset: "డెమోను మళ్లీ ప్రారంభించండి", resetDone: "డెమో మళ్లీ ప్రారంభించబడింది.", actionDone: "డెమో దశ నమోదు చేయబడింది.", actionError: "డెమో దశను నమోదు చేయలేకపోయాం.", timeline: "డెమో కార్యాచరణ", noEvents: "ఇంకా డెమో దశలు నమోదు కాలేదు.", viewOnly: "స్క్రిప్ట్ చేసిన డెమో చర్యలు మాక్ ప్రివ్యూలో మాత్రమే అందుబాటులో ఉంటాయి.", actorDoctor: "డెమో వైద్యుడు", actorLabTech: "డెమో ప్రయోగశాల సాంకేతిక నిపుణుడు", actorLabApprover: "డెమో ప్రయోగశాల ఆమోదకుడు", actorBloodBank: "డెమో బ్లడ్ బ్యాంక్ సిబ్బంది", unitAvailable: "అందుబాటులో (డెమో)", unitReserved: "రిజర్వ్ (డెమో)", unitIssued: "జారీ (డెమో)", unitReturned: "తిరిగి ఇచ్చారు (డెమో)", simulatedNote: "అనుకరణ దశ మాత్రమే; వైద్య రికార్డు కాదు." },
  hi: { title: "अनुमोदन प्रक्रिया डेमो", intro: "केवल स्क्रिप्ट किया हुआ उदाहरण। कोई लैब टेस्ट या अनुकूलता जाँच नहीं होती और वास्तविक इन्वेंटरी नहीं बदलती।", request: "डेमो अनुरोध", patient: "काल्पनिक मरीज", component: "अनुरोधित घटक", unit: "डेमो यूनिट", demoTag: "केवल डेमो सिमुलेशन", pending: "प्रतीक्षा में", done: "सिमुलेशन पूरा", next: "अगली डेमो कार्रवाई", doctorReview: "डॉक्टर की समीक्षा", labProcess: "लैब टेक्नीशियन की प्रक्रिया", labVerify: "लैब अनुमोदक का सत्यापन", doctorAuthorize: "डॉक्टर की जारी करने की अनुमति", reserve: "ब्लड बैंक आरक्षण", issue: "ब्लड बैंक जारी करना", returned: "ब्लड बैंक वापसी", doctorReviewAction: "डॉक्टर की समीक्षा सिमुलेट करें", labProcessAction: "लैब टेक्नीशियन की प्रक्रिया सिमुलेट करें", labVerifyAction: "लैब सत्यापन सिमुलेट करें", doctorAuthorizeAction: "डॉक्टर की अनुमति सिमुलेट करें", reserveAction: "ब्लड बैंक आरक्षण सिमुलेट करें", issueAction: "ब्लड बैंक जारी करना सिमुलेट करें", returnAction: "ब्लड बैंक वापसी सिमुलेट करें", reset: "डेमो रीसेट करें", resetDone: "डेमो रीसेट हो गया।", actionDone: "डेमो चरण दर्ज हुआ।", actionError: "डेमो चरण दर्ज नहीं हो सका।", timeline: "डेमो गतिविधि", noEvents: "अभी कोई डेमो चरण दर्ज नहीं हुआ।", viewOnly: "स्क्रिप्टेड डेमो कार्रवाई केवल मॉक प्रीव्यू में उपलब्ध है।", actorDoctor: "डेमो डॉक्टर", actorLabTech: "डेमो लैब टेक्नीशियन", actorLabApprover: "डेमो लैब अनुमोदक", actorBloodBank: "डेमो ब्लड बैंक स्टाफ", unitAvailable: "उपलब्ध (डेमो)", unitReserved: "आरक्षित (डेमो)", unitIssued: "जारी (डेमो)", unitReturned: "वापस (डेमो)", simulatedNote: "केवल सिमुलेटेड चरण; चिकित्सकीय रिकॉर्ड नहीं।" },
  ur: { title: "منظوری کے عمل کا ڈیمو", intro: "صرف اسکرپٹ شدہ نمونہ۔ کوئی لیب ٹیسٹ یا مطابقت کی جانچ نہیں ہوتی اور حقیقی اسٹاک تبدیل نہیں ہوتا۔", request: "ڈیمو درخواست", patient: "فرضی مریض", component: "درخواست کردہ جزو", unit: "ڈیمو یونٹ", demoTag: "صرف ڈیمو نقل", pending: "انتظار میں", done: "نقل مکمل", next: "اگلا ڈیمو عمل", doctorReview: "ڈاکٹر کا جائزہ", labProcess: "لیب ٹیکنیشن کی کارروائی", labVerify: "لیب منظوری دہندہ کی توثیق", doctorAuthorize: "ڈاکٹر کی اجرا اجازت", reserve: "بلڈ بینک ریزرو", issue: "بلڈ بینک اجرا", returned: "بلڈ بینک واپسی", doctorReviewAction: "ڈاکٹر کا جائزہ نقل کریں", labProcessAction: "لیب ٹیکنیشن کی کارروائی نقل کریں", labVerifyAction: "لیب توثیق نقل کریں", doctorAuthorizeAction: "ڈاکٹر کی اجازت نقل کریں", reserveAction: "بلڈ بینک ریزرو نقل کریں", issueAction: "بلڈ بینک اجرا نقل کریں", returnAction: "بلڈ بینک واپسی نقل کریں", reset: "ڈیمو دوبارہ شروع کریں", resetDone: "ڈیمو دوبارہ شروع ہو گیا۔", actionDone: "ڈیمو مرحلہ درج ہو گیا۔", actionError: "ڈیمو مرحلہ درج نہیں ہو سکا۔", timeline: "ڈیمو سرگرمی", noEvents: "ابھی کوئی ڈیمو مرحلہ درج نہیں ہوا۔", viewOnly: "اسکرپٹ شدہ ڈیمو اعمال صرف موک پیش نظارہ میں دستیاب ہیں۔", actorDoctor: "ڈیمو ڈاکٹر", actorLabTech: "ڈیمو لیب ٹیکنیشن", actorLabApprover: "ڈیمو لیب منظوری دہندہ", actorBloodBank: "ڈیمو بلڈ بینک عملہ", unitAvailable: "دستیاب (ڈیمو)", unitReserved: "ریزرو (ڈیمو)", unitIssued: "جاری (ڈیمو)", unitReturned: "واپس (ڈیمو)", simulatedNote: "صرف نقل شدہ مرحلہ؛ طبی ریکارڈ نہیں۔" },
} satisfies Record<DashboardLanguage, Record<string, string>>;

type WorkflowStep = Exclude<BloodDemoAction, "reset">;
const STEP_LABELS: Record<DashboardLanguage, Record<WorkflowStep, string>> = {
  en: { doctor_review: COPY.en.doctorReview, lab_process: COPY.en.labProcess, lab_verify: COPY.en.labVerify, doctor_authorize: COPY.en.doctorAuthorize, reserve: COPY.en.reserve, issue: COPY.en.issue, return: COPY.en.returned },
  te: { doctor_review: COPY.te.doctorReview, lab_process: COPY.te.labProcess, lab_verify: COPY.te.labVerify, doctor_authorize: COPY.te.doctorAuthorize, reserve: COPY.te.reserve, issue: COPY.te.issue, return: COPY.te.returned },
  hi: { doctor_review: COPY.hi.doctorReview, lab_process: COPY.hi.labProcess, lab_verify: COPY.hi.labVerify, doctor_authorize: COPY.hi.doctorAuthorize, reserve: COPY.hi.reserve, issue: COPY.hi.issue, return: COPY.hi.returned },
  ur: { doctor_review: COPY.ur.doctorReview, lab_process: COPY.ur.labProcess, lab_verify: COPY.ur.labVerify, doctor_authorize: COPY.ur.doctorAuthorize, reserve: COPY.ur.reserve, issue: COPY.ur.issue, return: COPY.ur.returned },
};
const ACTION_LABELS: Record<DashboardLanguage, Record<WorkflowStep, string>> = {
  en: { doctor_review: COPY.en.doctorReviewAction, lab_process: COPY.en.labProcessAction, lab_verify: COPY.en.labVerifyAction, doctor_authorize: COPY.en.doctorAuthorizeAction, reserve: COPY.en.reserveAction, issue: COPY.en.issueAction, return: COPY.en.returnAction },
  te: { doctor_review: COPY.te.doctorReviewAction, lab_process: COPY.te.labProcessAction, lab_verify: COPY.te.labVerifyAction, doctor_authorize: COPY.te.doctorAuthorizeAction, reserve: COPY.te.reserveAction, issue: COPY.te.issueAction, return: COPY.te.returnAction },
  hi: { doctor_review: COPY.hi.doctorReviewAction, lab_process: COPY.hi.labProcessAction, lab_verify: COPY.hi.labVerifyAction, doctor_authorize: COPY.hi.doctorAuthorizeAction, reserve: COPY.hi.reserveAction, issue: COPY.hi.issueAction, return: COPY.hi.returnAction },
  ur: { doctor_review: COPY.ur.doctorReviewAction, lab_process: COPY.ur.labProcessAction, lab_verify: COPY.ur.labVerifyAction, doctor_authorize: COPY.ur.doctorAuthorizeAction, reserve: COPY.ur.reserveAction, issue: COPY.ur.issueAction, return: COPY.ur.returnAction },
};
const ACTOR_LABELS: Record<DashboardLanguage, Record<BloodDemoActor, string>> = {
  en: { doctor: COPY.en.actorDoctor, lab_technician: COPY.en.actorLabTech, lab_approver: COPY.en.actorLabApprover, blood_bank: COPY.en.actorBloodBank },
  te: { doctor: COPY.te.actorDoctor, lab_technician: COPY.te.actorLabTech, lab_approver: COPY.te.actorLabApprover, blood_bank: COPY.te.actorBloodBank },
  hi: { doctor: COPY.hi.actorDoctor, lab_technician: COPY.hi.actorLabTech, lab_approver: COPY.hi.actorLabApprover, blood_bank: COPY.hi.actorBloodBank },
  ur: { doctor: COPY.ur.actorDoctor, lab_technician: COPY.ur.actorLabTech, lab_approver: COPY.ur.actorLabApprover, blood_bank: COPY.ur.actorBloodBank },
};

export function BloodBankWorkflowDependencies({ language }: { language: DashboardLanguage }) {
  const t = COPY[language];
  const [workflow, setWorkflow] = useState<BloodDemoWorkflow>();
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const load = useCallback(() => {
    setFailed(false);
    void getBloodBankDemoWorkflow().then(setWorkflow).catch(() => setFailed(true));
  }, []);
  useEffect(() => {
    if (!isBloodBankDemoWorkflowAvailable()) return;
    load();
  }, [load]);

  async function act(action: BloodDemoAction) {
    setBusy(true);
    setNotice("");
    try {
      setWorkflow(await runBloodBankDemoAction(action));
      setNotice(action === "reset" ? t.resetDone : t.actionDone);
      window.dispatchEvent(new Event("blood-bank-demo-workflow-updated"));
    } catch { setNotice(t.actionError); }
    finally { setBusy(false); }
  }

  if (!isBloodBankDemoWorkflowAvailable()) {
    return (
      <Card className="space-y-2">
        <h3 className="font-semibold">{t.title}</h3>
        <p role="note" className="text-sm text-muted">
          {t.viewOnly}
        </p>
        <p className="text-xs text-muted">
          R-17 Blood Bank Officer review is limited to hospital blood requests while donor, collection, screening, compatibility, reservation, issue, and return workflows remain fail-closed.
        </p>
      </Card>
    );
  }
  if (failed) return <ErrorState message={t.actionError} onRetry={load} />;
  if (!workflow) return <LoadingState />;
  const nextAction = workflow.next_action && workflow.next_action !== "reset" ? workflow.next_action : null;
  const unitStatus = workflow.unit_status === "reserved" ? t.unitReserved : workflow.unit_status === "issued" ? t.unitIssued : workflow.unit_status === "returned" ? t.unitReturned : t.unitAvailable;
  return <Card className="space-y-4 border-amber-500/40">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><div className="flex flex-wrap items-center gap-2"><h3 className="font-semibold">{t.title}</h3><span className="rounded-full bg-amber-500/15 px-2 py-1 text-xs font-bold">{t.demoTag}</span></div><p className="mt-1 text-sm text-muted">{t.intro}</p></div>
      <Button variant="secondary" disabled={busy} onClick={() => void act("reset")}>{t.reset}</Button>
    </div>
    <dl className="grid gap-2 rounded-lg border border-line p-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
      <div><dt className="text-muted">{t.request}</dt><dd className="font-semibold">{workflow.request_reference}</dd></div>
      <div><dt className="text-muted">{t.patient}</dt><dd className="font-semibold">{workflow.patient_label}</dd></div>
      <div><dt className="text-muted">{t.component}</dt><dd className="font-semibold">{workflow.component} × {workflow.quantity}</dd></div>
      <div><dt className="text-muted">{t.unit}</dt><dd className="font-semibold">{workflow.unit_reference} · {workflow.unit_blood_group} · {unitStatus}</dd></div>
    </dl>
    <ol className="space-y-2">
      {workflow.steps.map((step) => <li key={step.action} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line p-3 text-sm"><span><strong>{STEP_LABELS[language][step.action]}</strong><span className="ml-2 text-muted">· {ACTOR_LABELS[language][step.actor]}</span></span><span className={step.complete ? "font-medium text-emerald-500" : "text-muted"}>{step.complete ? t.done : t.pending}</span></li>)}
    </ol>
    <div className="flex flex-wrap items-center gap-3"><span className="text-sm font-medium">{t.next}</span><Button disabled={busy || !nextAction} onClick={() => nextAction && void act(nextAction)}>{busy ? "…" : nextAction ? ACTION_LABELS[language][nextAction] : t.done}</Button></div>
    {notice && <p role="status" className="text-sm">{notice}</p>}
    <div><h4 className="mb-2 text-sm font-semibold">{t.timeline}</h4>{workflow.timeline.length ? <ol className="space-y-2 border-l border-line pl-4">{workflow.timeline.map((event, index) => <li key={`${event.action}-${index}`} className="text-sm"><span className="font-medium">{ACTOR_LABELS[language][event.actor]}</span> · {STEP_LABELS[language][event.action]}<p className="text-xs text-muted">{t.simulatedNote} · {new Date(event.at).toLocaleString(language === "ur" ? "ur-IN" : language === "hi" ? "hi-IN" : language === "te" ? "te-IN" : "en-IN")}</p></li>)}</ol> : <p className="text-sm text-muted">{t.noEvents}</p>}</div>
  </Card>;
}
