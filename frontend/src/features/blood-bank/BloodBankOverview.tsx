import { useEffect, useState } from "react";
import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import { apiRequest } from "@/lib/api/client";

type BloodRequest = { id: string; priority: "routine" | "urgent" };
type BloodUnit = { unit_reference: string; status: string };

const COPY = {
  en: { title: "Blood bank at a glance", intro: "A read-only summary of demo requests and inventory lots.", requests: "Tracked requests", urgent: "Urgent requests", units: "Demo inventory lots", note: "Demo figures only. Screening, compatibility, reservation and release must be confirmed through approved clinical procedures.", openRequests: "Review requests", openUnits: "View inventory", error: "Unable to load the summary." },
  te: { title: "బ్లడ్ బ్యాంక్ సంక్షిప్తం", intro: "డెమో అభ్యర్థనలు మరియు నిల్వల చదవడానికి మాత్రమే సారాంశం.", requests: "నమోదైన అభ్యర్థనలు", urgent: "అత్యవసర అభ్యర్థనలు", units: "డెమో నిల్వ యూనిట్లు", note: "ఇవి డెమో సంఖ్యలు మాత్రమే. స్క్రీనింగ్, అనుకూలత, రిజర్వేషన్ మరియు విడుదలను ఆమోదిత వైద్య విధానాల ప్రకారం నిర్ధారించాలి.", openRequests: "అభ్యర్థనలను చూడండి", openUnits: "నిల్వను చూడండి", error: "సారాంశాన్ని లోడ్ చేయలేకపోయాం." },
  hi: { title: "ब्लड बैंक सारांश", intro: "डेमो अनुरोधों और इन्वेंटरी इकाइयों का केवल पढ़ने योग्य सारांश।", requests: "दर्ज अनुरोध", urgent: "तत्काल अनुरोध", units: "डेमो इन्वेंटरी इकाइयाँ", note: "ये केवल डेमो आँकड़े हैं। स्क्रीनिंग, अनुकूलता, आरक्षण और जारी करने की पुष्टि स्वीकृत चिकित्सकीय प्रक्रियाओं के अनुसार करें।", openRequests: "अनुरोध देखें", openUnits: "इन्वेंटरी देखें", error: "सारांश लोड नहीं हो सका।" },
  ur: { title: "بلڈ بینک کا خلاصہ", intro: "ڈیمو درخواستوں اور اسٹاک یونٹس کا صرف مطالعے کے لیے خلاصہ۔", requests: "درج درخواستیں", urgent: "فوری درخواستیں", units: "ڈیمو اسٹاک یونٹس", note: "یہ صرف ڈیمو اعداد ہیں۔ اسکریننگ، مطابقت، ریزرویشن اور اجرا کی تصدیق منظور شدہ طبی طریقہ کار کے مطابق کریں۔", openRequests: "درخواستیں دیکھیں", openUnits: "اسٹاک دیکھیں", error: "خلاصہ لوڈ نہیں ہو سکا۔" },
} satisfies Record<DashboardLanguage, Record<string, string>>;

export function BloodBankOverview({ language, onNavigateTab }: { language: DashboardLanguage; onNavigateTab: (tab: string) => void }) {
  const t = COPY[language];
  const [data, setData] = useState<{ requests: BloodRequest[]; units: BloodUnit[] }>();
  const [failed, setFailed] = useState(false);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      apiRequest<BloodRequest[]>("/blood-bank/requests/?page=1", { signal: controller.signal }),
      apiRequest<BloodUnit[]>("/blood-bank/units/", { signal: controller.signal }),
    ]).then(([requests, units]) => {
      if (!controller.signal.aborted) setData({ requests: requests.data, units: units.data });
    }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [reload]);

  if (failed) return <ErrorState message={t.error} onRetry={() => { setData(undefined); setFailed(false); setReload((n) => n + 1); }} />;
  if (!data) return <LoadingState />;
  const urgentCount = data.requests.filter((request) => request.priority === "urgent").length;
  return (
    <div className="space-y-4">
      <Card className="space-y-4">
        <div><h2 className="text-lg font-semibold">{t.title}</h2><p className="text-sm text-muted">{t.intro}</p></div>
        <div className="grid gap-3 sm:grid-cols-3">
          {[[t.requests, data.requests.length], [t.urgent, urgentCount], [t.units, data.units.length]].map(([label, value]) => (
            <div key={String(label)} className="rounded-lg border border-line p-4"><p className="text-sm text-muted">{label}</p><p className="mt-1 text-2xl font-semibold">{value}</p></div>
          ))}
        </div>
        <p className="text-sm text-muted">{t.note}</p>
        <div className="flex flex-wrap gap-2"><Button onClick={() => onNavigateTab("Requests")}>{t.openRequests}</Button><Button variant="secondary" onClick={() => onNavigateTab("Units")}>{t.openUnits}</Button></div>
      </Card>
    </div>
  );
}
