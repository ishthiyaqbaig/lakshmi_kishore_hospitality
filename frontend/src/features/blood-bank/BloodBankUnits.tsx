import { useEffect, useState } from "react";
import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import { isBloodBankDemoWorkflowAvailable } from "./demoWorkflowApi";
import { extractBloodBankErrorMessage, type BloodUnit } from "./types";

const COPY = {
  en: {
    title: "Blood unit inventory",
    liveTitle: "Unit inventory is unavailable (policy-blocked)",
    liveIntro: "No approved live blood-unit inventory API exists yet.",
    liveBody:
      "Donor registration, collection, infectious screening release, crossmatch compatibility, quarantine, reservation, issue, return, and disposal remain fail-closed pending approved clinical transfusion governance and FR-LAB verification contracts.",
    apiStatusLabel: "Live inventory APIs",
    apiStatusValue: "GET /api/v1/blood-bank/units/ · Unavailable (fail-closed, 404)",
    invDepLabel: "Inventory custody dependency (FR-INV)",
    invDepValue:
      "Requires coordination with Inventory (FR-INV owner) and approved component custody ledger; BBK does not fabricate stock lots.",
    labDepLabel: "Lab screening & crossmatch (FR-LAB)",
    labDepValue:
      "Requires approved FR-LAB infectious screening release, compatibility contract, and Lab/Transfusion Governance sign-off.",
    rolePolicyLabel: "Role & clinical authorization",
    rolePolicyValue:
      "R-17 Blood Bank Officer holds hospital-scoped request review only; Reserve, Issue, Return, and Disposal remain locked.",
    intro: "Sample inventory for preview only.",
    disclaimer:
      "These sample records do not confirm screening, compatibility or release eligibility. Do not use them to reserve or issue blood.",
    reference: "Unit reference",
    component: "Component",
    group: "Blood group",
    status: "Demo status",
    screening: "Screening note",
    expires: "Expiry date",
    request: "Demo request",
    actions: "Actions",
    reserve: "Reserve",
    issue: "Issue",
    blocked: "Disabled: approval and inventory APIs are not available.",
    available: "Available (demo)",
    quarantined: "Quarantined (demo)",
    reserved: "Reserved (demo)",
    issued: "Issued (demo record)",
    returned: "Returned (demo)",
    notCleared: "Not cleared",
    screeningPending: "Screening pending",
    demoRecord: "Demo record only",
    demoScenario: "Demo scenario only",
    awaitingReview: "Awaiting review",
    error: "Unable to load demo units.",
  },
  te: {
    title: "బ్లడ్ యూనిట్ నిల్వ",
    liveTitle: "యూనిట్ నిల్వ అందుబాటులో లేదు (విధాన ఆమోదం పెండింగ్)",
    liveIntro: "ఆమోదిత లైవ్ బ్లడ్ యూనిట్ నిల్వ API ఇంకా అందుబాటులో లేదు.",
    liveBody:
      "దాత నమోదు, సేకరణ, స్క్రీనింగ్ విడుదల, క్రాస్‌మ్యాచింగ్, క్వారంటైన్, రిజర్వేషన్, జారీ మరియు తిరిగి స్వీకరణ ప్రక్రియలు ఆమోదిత వైద్య విధానాలు వచ్చే వరకు నిలిపివేయబడ్డాయి.",
    apiStatusLabel: "లైవ్ నిల్వ APIలు",
    apiStatusValue: "GET /api/v1/blood-bank/units/ · అందుబాటులో లేదు (విధాన రక్షితం)",
    invDepLabel: "నిల్వ కస్టడీ ఆధారత (FR-INV)",
    invDepValue: "ఇన్వెంటరీ (FR-INV) యజమానితో సమన్వయం మరియు ఆమోదిత బ్లడ్-యూనిట్ లెడ్జర్ అవసరం.",
    labDepLabel: "ల్యాబ్ స్క్రీనింగ్ & క్రాస్‌మ్యాచ్ (FR-LAB)",
    labDepValue: "ఆమోదిత FR-LAB స్క్రీనింగ్ విడుదల మరియు క్రాస్‌మ్యాచ్ ఒప్పందం అవసరం.",
    rolePolicyLabel: "పాత్ర & వైద్య అనుమతి",
    rolePolicyValue: "R-17 బ్లడ్ బ్యాంక్ అధికారికి సమీక్ష హక్కు మాత్రమే; రిజర్వ్ మరియు జారీ నిలిపివేయబడ్డాయి.",
    intro: "ప్రివ్యూ కోసం మాత్రమే నమూనా నిల్వ.",
    disclaimer:
      "ఈ నమూనా రికార్డులు స్క్రీనింగ్, అనుకూలత లేదా విడుదల అర్హతను నిర్ధారించవు. రక్తాన్ని రిజర్వ్ చేయడానికి లేదా జారీ చేయడానికి వీటిని ఉపయోగించవద్దు.",
    reference: "యూనిట్ సూచన",
    component: "భాగం",
    group: "రక్త వర్గం",
    status: "డెమో స్థితి",
    screening: "స్క్రీనింగ్ గమనిక",
    expires: "గడువు తేదీ",
    request: "డెమో అభ్యర్థన",
    actions: "చర్యలు",
    reserve: "రిజర్వ్",
    issue: "జారీ",
    blocked: "నిలిపివేశారు: ఆమోదం మరియు నిల్వ APIలు అందుబాటులో లేవు.",
    available: "అందుబాటులో (డెమో)",
    quarantined: "క్వారంటైన్ (డెమో)",
    reserved: "రిజర్వ్ (డెమో)",
    issued: "జారీ (డెమో రికార్డు)",
    returned: "తిరిగి ఇచ్చారు (డెమో)",
    notCleared: "క్లియర్ కాలేదు",
    screeningPending: "స్క్రీనింగ్ పెండింగ్",
    demoRecord: "డెమో రికార్డు మాత్రమే",
    demoScenario: "డెమో నమూనా మాత్రమే",
    awaitingReview: "సమీక్ష కోసం వేచి ఉంది",
    error: "డెమో యూనిట్లను లోడ్ చేయలేకపోయాం.",
  },
  hi: {
    title: "रक्त यूनिट इन्वेंटरी",
    liveTitle: "यूनिट इन्वेंटरी उपलब्ध नहीं है (नीति लंबित)",
    liveIntro: "अभी तक कोई स्वीकृत लाइव ब्लड-यूनिट इन्वेंटरी API उपलब्ध नहीं है।",
    liveBody:
      "दाता पंजीकरण, संग्रह, स्क्रीनिंग सत्यापन, क्रॉसमैच अनुकूलता, क्वारंटीन, आरक्षण, रक्त जारी करना, वापसी और निपटान स्वीकृत चिकित्सकीय नीतियों व FR-LAB अनुबंधों के बिना बंद हैं।",
    apiStatusLabel: "लाइव इन्वेंटरी API",
    apiStatusValue: "GET /api/v1/blood-bank/units/ · उपलब्ध नहीं (फ़ेल-क्लोज़्ड, 404)",
    invDepLabel: "इन्वेंटरी कस्टडी निर्भरता (FR-INV)",
    invDepValue: "इन्वेंटरी (FR-INV) टीम के साथ समन्वय और स्वीकृत ब्लड-यूनिट लेजर आवश्यक है।",
    labDepLabel: "लैब स्क्रीनिंग व क्रॉसमैच (FR-LAB)",
    labDepValue: "स्वीकृत FR-LAB स्क्रीनिंग सत्यापन और क्रॉसमैच अनुबंध आवश्यक हैं।",
    rolePolicyLabel: "भूमिका व चिकित्सकीय अनुमति",
    rolePolicyValue: "R-17 अधिकारी के पास केवल समीक्षा अनुमति है; आरक्षण व जारी करना बंद हैं।",
    intro: "केवल पूर्वावलोकन के लिए नमूना इन्वेंटरी।",
    disclaimer:
      "ये नमूना रिकॉर्ड स्क्रीनिंग, अनुकूलता या जारी करने की पात्रता की पुष्टि नहीं करते। इनसे रक्त आरक्षित या जारी न करें।",
    reference: "यूनिट संदर्भ",
    component: "घटक",
    group: "रक्त समूह",
    status: "डेमो स्थिति",
    screening: "स्क्रीनिंग टिप्पणी",
    expires: "समाप्ति तिथि",
    request: "डेमो अनुरोध",
    actions: "कार्रवाई",
    reserve: "आरक्षित करें",
    issue: "जारी करें",
    blocked: "बंद है: अनुमोदन और इन्वेंटरी API उपलब्ध नहीं हैं।",
    available: "उपलब्ध (डेमो)",
    quarantined: "क्वारंटीन (डेमो)",
    reserved: "आरक्षित (डेमो)",
    issued: "जारी (डेमो रिकॉर्ड)",
    returned: "वापस (डेमो)",
    notCleared: "स्वीकृत नहीं",
    screeningPending: "स्क्रीनिंग लंबित",
    demoRecord: "केवल डेमो रिकॉर्ड",
    demoScenario: "केवल डेमो परिदृश्य",
    awaitingReview: "समीक्षा की प्रतीक्षा",
    error: "डेमो इकाइयाँ लोड नहीं हो सकीं।",
  },
  ur: {
    title: "بلڈ یونٹ اسٹاک",
    liveTitle: "یونٹ اسٹاک دستیاب نہیں ہے (پالیسی کے تحت بند)",
    liveIntro: "ابھی تک کوئی منظور شدہ لائیو بلڈ یونٹ اسٹاک API دستیاب نہیں ہے۔",
    liveBody:
      "عطیہ دہندہ کی رجسٹریشن، خون جمع کرنا، اسکریننگ کی تصدیق، کراس میچنگ، قرنطینہ، ریزرویشن، اجرا اور واپسی منظور شدہ طبی پالیسیوں اور FR-LAB معاہدوں تک بند ہیں۔",
    apiStatusLabel: "لائیو اسٹاک APIs",
    apiStatusValue: "GET /api/v1/blood-bank/units/ · دستیاب نہیں (بند، 404)",
    invDepLabel: "اسٹاک تحویل انحصار (FR-INV)",
    invDepValue: "انوینٹری (FR-INV) ٹیم کے ساتھ ہم آہنگی اور منظور شدہ لیجر ضروری ہے۔",
    labDepLabel: "لیب اسکریننگ اور کراس میچ (FR-LAB)",
    labDepValue: "منظور شدہ FR-LAB اسکریننگ اور مطابقت معاہدے ضروری ہیں۔",
    rolePolicyLabel: "کردار اور طبی منظوری",
    rolePolicyValue: "R-17 افسر کے پاس صرف درخواست جائزے کا اختیار ہے؛ ریزرو اور اجرا بند ہیں۔",
    intro: "صرف پیش نظارہ کے لیے نمونہ اسٹاک۔",
    disclaimer:
      "یہ نمونہ ریکارڈ اسکریننگ، مطابقت یا اجرا کی اہلیت کی تصدیق نہیں کرتے۔ انہیں خون ریزرو یا جاری کرنے کے لیے استعمال نہ کریں۔",
    reference: "یونٹ حوالہ",
    component: "جزو",
    group: "بلڈ گروپ",
    status: "ڈیمو حیثیت",
    screening: "اسکریننگ نوٹ",
    expires: "میعاد ختم ہونے کی تاریخ",
    request: "ڈیمو درخواست",
    actions: "کارروائیاں",
    reserve: "ریزرو کریں",
    issue: "جاری کریں",
    blocked: "بند ہے: منظوری اور اسٹاک APIs دستیاب نہیں ہیں۔",
    available: "دستیاب (ڈیمو)",
    quarantined: "قرنطینہ (ڈیمو)",
    reserved: "ریزرو (ڈیمو)",
    issued: "جاری (ڈیمو ریکارڈ)",
    returned: "واپس (ڈیمو)",
    notCleared: "کلیئر نہیں",
    screeningPending: "اسکریننگ زیرِ التوا",
    demoRecord: "صرف ڈیمو ریکارڈ",
    demoScenario: "صرف ڈیمو منظرنامہ",
    awaitingReview: "جائزے کا انتظار",
    error: "ڈیمو یونٹس لوڈ نہیں ہو سکے۔",
  },
} satisfies Record<DashboardLanguage, Record<string, string>>;
const DATE_LOCALES: Record<DashboardLanguage, string> = {
  en: "en-IN",
  te: "te-IN",
  hi: "hi-IN",
  ur: "ur-IN",
};

export function BloodBankUnits({ language }: { language: DashboardLanguage }) {
  const t = COPY[language];
  const mockMode = isBloodBankDemoWorkflowAvailable();
  const [units, setUnits] = useState<BloodUnit[]>();
  const [endpointUnavailable, setEndpointUnavailable] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    if (!mockMode) return;
    const controller = new AbortController();
    apiRequest<BloodUnit[]>("/blood-bank/units/", { signal: controller.signal })
      .then(({ data }) => {
        if (!controller.signal.aborted) {
          setEndpointUnavailable(false);
          setErrorMessage(null);
          setUnits(data);
        }
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        const status = (err as { status?: number } | null)?.status;
        if (status === 404) {
          setEndpointUnavailable(true);
          return;
        }
        setErrorMessage(extractBloodBankErrorMessage(err, t.error));
      });
    return () => controller.abort();
  }, [mockMode, reload, t.error]);

  useEffect(() => {
    if (!mockMode) return;
    const refreshDemo = () => {
      setUnits(undefined);
      setEndpointUnavailable(false);
      setErrorMessage(null);
      setReload((value) => value + 1);
    };
    window.addEventListener("blood-bank-demo-workflow-updated", refreshDemo);
    return () => window.removeEventListener("blood-bank-demo-workflow-updated", refreshDemo);
  }, [mockMode]);

  if (!mockMode || endpointUnavailable) {
    const restrictions = [
      { label: t.apiStatusLabel, value: t.apiStatusValue },
      { label: t.invDepLabel, value: t.invDepValue },
      { label: t.labDepLabel, value: t.labDepValue },
      { label: t.rolePolicyLabel, value: t.rolePolicyValue },
    ];
    return (
      <Card className="space-y-4 border-amber-500/40 bg-amber-500/5">
        <div>
          <h2 className="font-semibold">{t.liveTitle}</h2>
          <p className="text-sm text-muted">{t.liveIntro}</p>
        </div>
        <p role="note" className="text-sm">
          {t.liveBody}
        </p>
        <dl className="grid gap-3 sm:grid-cols-2">
          {restrictions.map((item) => (
            <div key={item.label} className="rounded-lg border border-line bg-canvas p-3 text-sm">
              <dt className="text-xs font-semibold uppercase tracking-wide text-muted">
                {item.label}
              </dt>
              <dd className="mt-1 text-sm">{item.value}</dd>
            </div>
          ))}
        </dl>
        <div className="flex flex-wrap items-center gap-2 pt-1">
          <button
            type="button"
            disabled
            aria-disabled="true"
            title={t.blocked}
            className="rounded border border-line px-3 py-1.5 text-xs font-medium disabled:cursor-not-allowed disabled:opacity-50"
          >
            {t.reserve}
          </button>
          <button
            type="button"
            disabled
            aria-disabled="true"
            title={t.blocked}
            className="rounded border border-line px-3 py-1.5 text-xs font-medium disabled:cursor-not-allowed disabled:opacity-50"
          >
            {t.issue}
          </button>
          <span className="text-xs text-muted">{t.blocked}</span>
        </div>
      </Card>
    );
  }

  if (errorMessage) {
    return (
      <ErrorState
        message={errorMessage}
        onRetry={() => {
          setUnits(undefined);
          setErrorMessage(null);
          setReload((n) => n + 1);
        }}
      />
    );
  }
  if (!units) return <LoadingState />;

  const statusLabels: Record<string, string> = {
    available: t.available,
    quarantined: t.quarantined,
    reserved: t.reserved,
    issued: t.issued,
    returned: t.returned,
  };
  const screeningLabels: Record<string, string> = {
    "Not cleared": t.notCleared,
    "Screening pending": t.screeningPending,
    "Demo record only": t.demoRecord,
    "Demo scenario only": t.demoScenario,
    "Awaiting review": t.awaitingReview,
  };

  return (
    <Card className="space-y-3">
      <div>
        <h2 className="font-semibold">{t.title}</h2>
        <p className="text-sm text-muted">{t.intro}</p>
      </div>
      <p className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
        {t.disclaimer}
      </p>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] text-left text-sm">
          <thead>
            <tr className="border-b border-line">
              {[
                t.reference,
                t.component,
                t.group,
                t.status,
                t.screening,
                t.expires,
                t.request,
                t.actions,
              ].map((label) => (
                <th key={label} className="p-2 font-medium">
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {units.map((unit) => (
              <tr key={unit.unit_reference} className="border-b border-line last:border-0">
                <td className="p-2 font-medium">{unit.unit_reference}</td>
                <td className="p-2">{unit.component}</td>
                <td className="p-2">{unit.blood_group}</td>
                <td className="p-2">{statusLabels[unit.status] ?? unit.status}</td>
                <td className="p-2">
                  {screeningLabels[unit.screening_status] ?? unit.screening_status}
                </td>
                <td className="p-2">
                  {new Date(`${unit.expires_on}T00:00:00`).toLocaleDateString(
                    DATE_LOCALES[language],
                  )}
                </td>
                <td className="p-2">{unit.request_reference ?? "—"}</td>
                <td className="p-2">
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled
                      title={t.blocked}
                      className="rounded border border-line px-2 py-1 text-xs disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {t.reserve}
                    </button>
                    <button
                      type="button"
                      disabled
                      title={t.blocked}
                      className="rounded border border-line px-2 py-1 text-xs disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {t.issue}
                    </button>
                  </div>
                  <span className="sr-only">{t.blocked}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
