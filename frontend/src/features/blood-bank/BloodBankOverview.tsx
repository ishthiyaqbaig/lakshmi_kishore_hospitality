import { useEffect, useState } from "react";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import { isBloodBankDemoWorkflowAvailable } from "./demoWorkflowApi";
import {
  extractBloodBankErrorMessage,
  formatBloodRequestStatus,
  type BloodRequest,
  type BloodUnit,
} from "./types";

const DATE_LOCALES: Record<DashboardLanguage, string> = {
  en: "en-IN",
  te: "te-IN",
  hi: "hi-IN",
  ur: "ur-IN",
};

const COPY = {
  en: {
    title: "Blood bank at a glance",
    introLive: "Live hospital intake queue summary and recent clinician blood component requests.",
    introDemo: "Demo preview mode: requests and simulated sample lots.",
    requests: "Total blood requests",
    pendingIntake: "Pending review (intake)",
    urgent: "Urgent requests",
    routine: "Routine requests",
    units: "Unit inventory status",
    unitsPolicyBlocked: "Policy-blocked (no live API)",
    unitsDemoCount: "demo sample lots",
    pageSliceHint: "Showing current-page counts; server aggregate pagination metadata unavailable.",
    recentTitle: "Recent request activity",
    noRequests: "No blood component requests have been recorded for this hospital.",
    priorityReportTitle: "Intake & priority breakdown",
    urgentShare: "Urgent priority",
    routineShare: "Routine priority",
    blockedTitle: "Governance-blocked clinical workflows",
    blockedNote:
      "Donor registration/deferral, collection, screening/quarantine release, crossmatching, reservation, blood issue, returns, and wastage disposal fail closed until approved transfusion governance and FR-LAB verification contracts are complete.",
    noteLive:
      "Every request remains in the read-only pending_review intake state until approved clinical fulfillment workflows exist.",
    noteDemo:
      "Demo figures only. Screening, compatibility, reservation and release must be confirmed through approved clinical procedures.",
    openRequests: "Review requests",
    openUnits: "View inventory status",
    refresh: "Refresh summary",
    urgentLabel: "Urgent",
    routineLabel: "Routine",
    pendingLabel: "Pending review",
    error: "Unable to load the blood bank summary.",
  },
  te: {
    title: "బ్లడ్ బ్యాంక్ సంక్షిప్తం",
    introLive: "ప్రస్తుత ఆసుపత్రి బ్లడ్ అభ్యర్థనల సారాంశం మరియు తాజా ఇన్‌టేక్ వివరాలు.",
    introDemo: "డెమో ప్రివ్యూ మోడ్: అభ్యర్థనలు మరియు నమూనా నిల్వలు.",
    requests: "మొత్తం రక్త అభ్యర్థనలు",
    pendingIntake: "సమీక్షలో ఉన్నవి (ఇన్‌టేక్)",
    urgent: "అత్యవసర అభ్యర్థనలు",
    routine: "సాధారణ అభ్యర్థనలు",
    units: "యూనిట్ నిల్వ స్థితి",
    unitsPolicyBlocked: "విధాన ఆమోదం కోసం నిలిపివేయబడింది (లైవ్ API లేదు)",
    unitsDemoCount: "డెమో నమూనా యూనిట్లు",
    pageSliceHint: "ప్రస్తుత పేజీ గణన చూపబడుతోంది.",
    recentTitle: "తాజా అభ్యర్థనలు",
    noRequests: "ఈ ఆసుపత్రిలో రక్త భాగాల అభ్యర్థనలు ఇంకా నమోదు కాలేదు.",
    priorityReportTitle: "ప్రాధాన్యత సారాంశం",
    urgentShare: "అత్యవసరం",
    routineShare: "సాధారణం",
    blockedTitle: "విధాన ఆమోదం కోసం నిలిపివేసిన ప్రక్రియలు",
    blockedNote:
      "దాత నమోదు, రక్త సేకరణ, స్క్రీనింగ్ విడుదల, క్రాస్‌మ్యాచింగ్, రిజర్వేషన్, జారీ మరియు తిరిగి స్వీకరణ ప్రక్రియలు ఆమోదిత వైద్య విధానాలు వచ్చే వరకు నిలిపివేయబడ్డాయి.",
    noteLive: "ఆమోదిత జారీ విధానాలు లేనందున అన్ని అభ్యర్థనలు సమీక్ష దశలో ఉంటాయి.",
    noteDemo:
      "ఇవి డెమో సంఖ్యలు మాత్రమే. స్క్రీనింగ్, అనుకూలత, రిజర్వేషన్ మరియు విడుదలను ఆమోదిత వైద్య విధానాల ప్రకారం నిర్ధారించాలి.",
    openRequests: "అభ్యర్థనలను చూడండి",
    openUnits: "నిల్వ స్థితి చూడండి",
    refresh: "రిఫ్రెష్",
    urgentLabel: "అత్యవసరం",
    routineLabel: "సాధారణం",
    pendingLabel: "సమీక్ష పెండింగ్",
    error: "సారాంశాన్ని లోడ్ చేయలేకపోయాం.",
  },
  hi: {
    title: "ब्लड बैंक सारांश",
    introLive: "अस्पताल के लाइव रक्त अनुरोध कतार और हालिया अनुरोधों का सारांश।",
    introDemo: "डेमो प्रीव्यू मोड: अनुरोध और नमूना इन्वेंटरी इकाइयाँ।",
    requests: "कुल रक्त अनुरोध",
    pendingIntake: "समीक्षा लंबित (इनटेक)",
    urgent: "तत्काल अनुरोध",
    routine: "सामान्य अनुरोध",
    units: "यूनिट इन्वेंटरी स्थिति",
    unitsPolicyBlocked: "नीति लंबित (लाइव API उपलब्ध नहीं)",
    unitsDemoCount: "डेमो नमूना इकाइयाँ",
    pageSliceHint: "वर्तमान पृष्ठ की गिनती दिखाई जा रही है।",
    recentTitle: "हाल के अनुरोध",
    noRequests: "इस अस्पताल के लिए अभी कोई रक्त घटक अनुरोध दर्ज नहीं है।",
    priorityReportTitle: "प्राथमिकता विवरण",
    urgentShare: "तत्काल प्राथमिकता",
    routineShare: "सामान्य प्राथमिकता",
    blockedTitle: "चिकित्सकीय स्वीकृति के बिना अवरुद्ध कार्य",
    blockedNote:
      "दाता पंजीकरण, रक्त संग्रह, स्क्रीनिंग, क्रॉसमैचिंग, आरक्षण, रक्त जारी करना और वापसी स्वीकृत नीतियों व लैब अनुबंधों के बिना बंद हैं।",
    noteLive: "स्वीकृत पूर्ति प्रक्रिया न होने तक सभी अनुरोध समीक्षा-प्रतीक्षा स्थिति में रहते हैं।",
    noteDemo:
      "ये केवल डेमो आँकड़े हैं। स्क्रीनिंग, अनुकूलता, आरक्षण और जारी करने की पुष्टि स्वीकृत चिकित्सकीय प्रक्रियाओं के अनुसार करें।",
    openRequests: "अनुरोध देखें",
    openUnits: "इन्वेंटरी स्थिति देखें",
    refresh: "रीफ़्रेश",
    urgentLabel: "तत्काल",
    routineLabel: "सामान्य",
    pendingLabel: "समीक्षा लंबित",
    error: "सारांश लोड नहीं हो सका।",
  },
  ur: {
    title: "بلڈ بینک کا خلاصہ",
    introLive: "اسپتال کی لائیو خون کی درخواستوں کا خلاصہ اور حالیہ سرگرمی۔",
    introDemo: "ڈیمو پیش نظارہ: درخواستیں اور نمونہ یونٹس۔",
    requests: "کل خون کی درخواستیں",
    pendingIntake: "جائزہ زیرِ التوا (ان ٹیک)",
    urgent: "فوری درخواستیں",
    routine: "معمول کی درخواستیں",
    units: "یونٹ اسٹاک کی صورتحال",
    unitsPolicyBlocked: "پالیسی کے تحت بند (لائیو API موجود نہیں)",
    unitsDemoCount: "ڈیمو نمونہ یونٹس",
    pageSliceHint: "موجودہ صفحے کی گنتی دکھائی جا رہی ہے۔",
    recentTitle: "حالیہ درخواستیں",
    noRequests: "اس اسپتال کے لیے ابھی تک کوئی خون کی درخواست درج نہیں ہے۔",
    priorityReportTitle: "ترجیح کا خلاصہ",
    urgentShare: "فوری ترجیح",
    routineShare: "معمول کی ترجیح",
    blockedTitle: "طبی منظوری کے بغیر بند مراحل",
    blockedNote:
      "عطیہ دہندہ کی رجسٹریشن، خون جمع کرنا، اسکریننگ، کراس میچنگ، ریزرویشن اور اجرا منظور شدہ طبی قواعد اور لیب معاہدوں تک بند ہیں۔",
    noteLive: "تکمیل کی منظوری تک تمام درخواستیں صرف جائزے کی حالت میں رہتی ہیں۔",
    noteDemo:
      "یہ صرف ڈیمو اعداد ہیں۔ اسکریننگ، مطابقت، ریزرویشن اور اجرا کی تصدیق منظور شدہ طبی طریقہ کار کے مطابق کریں۔",
    openRequests: "درخواستیں دیکھیں",
    openUnits: "اسٹاک کی صورتحال دیکھیں",
    refresh: "ریفریش",
    urgentLabel: "فوری",
    routineLabel: "معمول",
    pendingLabel: "جائزہ زیرِ التوا",
    error: "خلاصہ لوڈ نہیں ہو سکا۔",
  },
} satisfies Record<DashboardLanguage, Record<string, string>>;

type OverviewData = {
  recent: BloodRequest[];
  totalRequests: number;
  urgentRequests: number;
  routineRequests: number;
  usedAggregateCounts: boolean;
  demoUnitsCount: number | null;
};

function readPaginationCount(pagination: Record<string, unknown> | null): number | null {
  if (!pagination) return null;
  const raw = pagination.count;
  return typeof raw === "number" && Number.isFinite(raw) ? raw : null;
}

export function BloodBankOverview({
  language,
  onNavigateTab,
}: {
  language: DashboardLanguage;
  onNavigateTab: (tab: string) => void;
}) {
  const t = COPY[language];
  const mockMode = isBloodBankDemoWorkflowAvailable();
  const [data, setData] = useState<OverviewData>();
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;

    const unitsPromise: Promise<BloodUnit[] | null> = mockMode
      ? apiRequest<BloodUnit[]>("/blood-bank/units/", { signal })
          .then((res) => res.data)
          .catch(() => null)
      : Promise.resolve(null);

    Promise.all([
      apiRequest<BloodRequest[]>("/blood-bank/requests/?page=1&page_size=5", { signal }),
      apiRequest<BloodRequest[]>("/blood-bank/requests/?page=1&page_size=1&priority=urgent", { signal }),
      apiRequest<BloodRequest[]>("/blood-bank/requests/?page=1&page_size=1&priority=routine", { signal }),
      unitsPromise,
    ])
      .then(([recentRes, urgentRes, routineRes, demoUnits]) => {
        if (signal.aborted) return;
        const totalFromMeta = readPaginationCount(recentRes.meta.pagination);
        const urgentFromMeta = readPaginationCount(urgentRes.meta.pagination);
        const routineFromMeta = readPaginationCount(routineRes.meta.pagination);
        const usedAggregateCounts =
          totalFromMeta !== null && urgentFromMeta !== null && routineFromMeta !== null;

        setData({
          recent: recentRes.data.slice(0, 5),
          totalRequests: totalFromMeta ?? recentRes.data.length,
          urgentRequests:
            urgentFromMeta ?? recentRes.data.filter((item) => item.priority === "urgent").length,
          routineRequests:
            routineFromMeta ?? recentRes.data.filter((item) => item.priority === "routine").length,
          usedAggregateCounts,
          demoUnitsCount: demoUnits ? demoUnits.length : null,
        });
      })
      .catch((err) => {
        if (!signal.aborted) {
          setErrorMessage(extractBloodBankErrorMessage(err, t.error));
        }
      });

    return () => controller.abort();
  }, [mockMode, reload, t.error]);

  if (errorMessage) {
    return (
      <ErrorState
        message={errorMessage}
        onRetry={() => {
          setData(undefined);
          setErrorMessage(null);
          setReload((n) => n + 1);
        }}
      />
    );
  }
  if (!data) return <LoadingState />;

  const kpis: Array<{ label: string; value: string | number }> = [
    { label: t.requests, value: data.totalRequests },
    { label: t.pendingIntake, value: data.totalRequests },
    { label: t.urgent, value: data.urgentRequests },
    {
      label: t.units,
      value:
        mockMode && data.demoUnitsCount !== null
          ? `${data.demoUnitsCount} (${t.unitsDemoCount})`
          : t.unitsPolicyBlocked,
    },
  ];

  return (
    <div className="space-y-4">
      <Card className="space-y-4">
        <div>
          <h2 className="text-lg font-semibold">{t.title}</h2>
          <p className="text-sm text-muted">{mockMode ? t.introDemo : t.introLive}</p>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {kpis.map((item) => (
            <div key={item.label} className="rounded-lg border border-line p-4">
              <p className="text-sm text-muted">{item.label}</p>
              <p className="mt-1 text-xl font-semibold [overflow-wrap:anywhere]">{item.value}</p>
            </div>
          ))}
        </div>

        {!data.usedAggregateCounts && (
          <p className="text-xs text-muted">{t.pageSliceHint}</p>
        )}

        <div className="rounded-lg border border-line p-3 text-sm">
          <p className="font-medium">{t.priorityReportTitle}</p>
          <p className="mt-1 text-muted">
            {t.urgentShare}: <strong>{data.urgentRequests}</strong>
            {data.totalRequests > 0 && (
              <> ({Math.round((data.urgentRequests / data.totalRequests) * 100)}%)</>
            )}{" "}
            · {t.routineShare}: <strong>{data.routineRequests}</strong>
            {data.totalRequests > 0 && (
              <> ({Math.round((data.routineRequests / data.totalRequests) * 100)}%)</>
            )}
          </p>
        </div>

        <p className="text-sm text-muted">{mockMode ? t.noteDemo : t.noteLive}</p>

        <div className="flex flex-wrap gap-2">
          <Button onClick={() => onNavigateTab("Requests")}>{t.openRequests}</Button>
          <Button variant="secondary" onClick={() => onNavigateTab("Units")}>
            {t.openUnits}
          </Button>
          <Button
            variant="secondary"
            onClick={() => {
              setData(undefined);
              setErrorMessage(null);
              setReload((n) => n + 1);
            }}
          >
            {t.refresh}
          </Button>
        </div>
      </Card>

      <Card className="space-y-3">
        <h3 className="font-semibold">{t.recentTitle}</h3>
        {!data.recent.length ? (
          <EmptyState title={t.recentTitle} description={t.noRequests} />
        ) : (
          <ul className="space-y-2">
            {data.recent.map((req) => (
              <li
                key={req.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line p-3 text-sm"
              >
                <div>
                  <span className="font-medium">
                    {req.component} × {req.quantity}
                  </span>
                  <p className="text-xs text-muted">
                    {req.patient_uhid} · {req.encounter_number} · {req.clinician}
                  </p>
                </div>
                <div className="text-right text-xs text-muted">
                  <span
                    className={
                      req.priority === "urgent"
                        ? "font-semibold text-red-700 dark:text-red-300"
                        : "font-medium"
                    }
                  >
                    {req.priority === "urgent" ? t.urgentLabel : t.routineLabel}
                  </span>{" "}
                  · {formatBloodRequestStatus(req.status, t.pendingLabel)}
                  <p>{new Date(req.created_at).toLocaleString(DATE_LOCALES[language])}</p>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card className="space-y-2 border-amber-500/40 bg-amber-500/5">
        <h3 className="text-sm font-semibold">{t.blockedTitle}</h3>
        <p className="text-sm text-muted">{t.blockedNote}</p>
      </Card>
    </div>
  );
}
