import { CheckCircle2, FileText, Pill } from "lucide-react";

import { Card } from "@/components/ui/card";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import { usePreferences } from "@/app/usePreferences";

const COPY = {
  en: {
    title: "Paper prescription workflow",
    intro: "The Doctor workspace is read-only. The first visit records medicines only when pharmacy bills them; a paper prescription can be attached by Reception on a later visit.",
    step1: "First visit: pharmacy bills medicines against the patient",
    step2: "Later visit: Reception or an assistant scans or photographs the paper prescription",
    step3: "The uploaded prescription updates the patient's previous records",
    history: "Recent pharmacy-billed medicines",
    patient: "Ananya Rao • LKSH-10021",
    medicine: "Paracetamol 500 mg • 10 tablets",
    bill: "Billed today at Pharmacy Counter 1",
    note: "First visit: no prescription upload is needed. On a later visit, Reception or an assistant attaches the paper prescription to the patient's existing record.",
  },
  te: {
    title: "పేపర్ ప్రిస్క్రిప్షన్ విధానం",
    intro: "వైద్యుడి వర్క్‌స్పేస్ రీడ్-ఒన్లీ. మొదటి సందర్శనలో ఫార్మసీ బిల్ చేసిన మందులు మాత్రమే నమోదు అవుతాయి; తరువాతి సందర్శనలో రిసెప్షన్ పేపర్ ప్రిస్క్రిప్షన్‌ను జోడించవచ్చు.",
    step1: "మొదటి సందర్శన: ఫార్మసీ రోగి పేరుపై మందులను బిల్ చేస్తుంది",
    step2: "తదుపరి సందర్శన: రిసెప్షన్ లేదా అసిస్టెంట్ పేపర్ ప్రిస్క్రిప్షన్‌ను స్కాన్ లేదా ఫోటో తీస్తారు",
    step3: "అప్‌లోడ్ చేసిన ప్రిస్క్రిప్షన్ రోగి పాత రికార్డులను నవీకరిస్తుంది",
    history: "ఫార్మసీ బిల్ చేసిన ఇటీవలి మందులు",
    patient: "అనన్య రావు • LKSH-10021",
    medicine: "పారాసెటమాల్ 500 మి.గ్రా • 10 మాత్రలు",
    bill: "ఈ రోజు ఫార్మసీ కౌంటర్ 1 వద్ద బిల్ చేయబడింది",
    note: "మొదటి సందర్శనలో ప్రిస్క్రిప్షన్ అప్‌లోడ్ అవసరం లేదు. తరువాతి సందర్శనలో రిసెప్షన్ లేదా అసిస్టెంట్ పేపర్ ప్రిస్క్రిప్షన్‌ను రోగి పాత రికార్డుకు జోడిస్తారు.",
  },
  hi: {
    title: "काग़ज़ी प्रिस्क्रिप्शन प्रक्रिया", intro: "डॉक्टर कार्यक्षेत्र केवल पढ़ने के लिए है। पहली मुलाक़ात में केवल फ़ार्मेसी द्वारा बिल की गई दवाएँ दर्ज होती हैं; बाद की मुलाक़ात में रिसेप्शन काग़ज़ी प्रिस्क्रिप्शन जोड़ सकता है।", step1: "पहली मुलाक़ात: फ़ार्मेसी मरीज़ के नाम पर दवाओं का बिल बनाती है", step2: "बाद की मुलाक़ात: रिसेप्शन या सहायक काग़ज़ी प्रिस्क्रिप्शन स्कैन या फ़ोटो करके जोड़ता है", step3: "अपलोड किया गया प्रिस्क्रिप्शन मरीज़ के पिछले रिकॉर्ड अपडेट करता है", history: "हाल में फ़ार्मेसी से बिल की गई दवाएँ", patient: "Ananya Rao • LKSH-10021", medicine: "Paracetamol 500 mg • 10 tablets", bill: "आज फ़ार्मेसी काउंटर 1 पर बिल हुआ", note: "पहली मुलाक़ात में प्रिस्क्रिप्शन अपलोड आवश्यक नहीं है। बाद की मुलाक़ात में रिसेप्शन या सहायक काग़ज़ी प्रिस्क्रिप्शन को मरीज़ के मौजूदा रिकॉर्ड से जोड़ता है।",
  },
  ur: {
    title: "کاغذی نسخے کا طریقۂ کار", intro: "ڈاکٹر کا ورک اسپیس صرف مطالعے کے لیے ہے۔ پہلے دورے میں صرف فارمیسی کے بل کردہ ادویات درج ہوتی ہیں؛ بعد کے دورے میں استقبالیہ کاغذی نسخہ منسلک کر سکتا ہے۔", step1: "پہلا دورہ: فارمیسی مریض کے نام پر ادویات کا بل بناتی ہے", step2: "بعد کا دورہ: استقبالیہ یا معاون کاغذی نسخہ اسکین یا تصویر بنا کر منسلک کرتا ہے", step3: "اپ لوڈ شدہ نسخہ مریض کے سابقہ ریکارڈ کو تازہ کرتا ہے", history: "حال ہی میں فارمیسی سے بل شدہ ادویات", patient: "Ananya Rao • LKSH-10021", medicine: "Paracetamol 500 mg • 10 tablets", bill: "آج فارمیسی کاؤنٹر 1 پر بل ہوا", note: "پہلے دورے میں نسخہ اپ لوڈ کرنا ضروری نہیں۔ بعد کے دورے میں استقبالیہ یا معاون کاغذی نسخہ مریض کے موجودہ ریکارڈ سے منسلک کرتا ہے۔",
  },
};

export function DoctorPaperPrescriptionPanel({ language = "en" }: { language?: DashboardLanguage }) {
  const selectedUiLanguage = usePreferences().lang;
  const activeLanguage = (selectedUiLanguage === 2 ? "hi" : selectedUiLanguage === 3 ? "ur" : selectedUiLanguage === 1 ? "te" : language) as DashboardLanguage;
  const t = COPY[activeLanguage];
  return (
    <div className="mx-auto max-w-4xl space-y-5" lang={activeLanguage} dir={activeLanguage === "ur" ? "rtl" : "ltr"}>
      <Card className="space-y-3">
        <div className="flex items-center gap-2">
          <FileText className="h-5 w-5 text-primary" aria-hidden="true" />
          <h2 className="text-lg font-bold text-ink">{t.title}</h2>
        </div>
        <p className="text-sm text-muted">{t.intro}</p>
        <ol className="grid gap-3 text-sm sm:grid-cols-3">
          {[t.step1, t.step2, t.step3].map((step, index) => (
            <li key={step} className="flex gap-2 rounded-xl border border-line bg-canvas p-3 text-ink">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-bold text-primary-foreground">{index + 1}</span>
              <span>{step}</span>
            </li>
          ))}
        </ol>
      </Card>

      <Card className="space-y-3">
        <div className="flex items-center gap-2">
          <Pill className="h-5 w-5 text-primary" aria-hidden="true" />
          <h3 className="font-semibold text-ink">{t.history}</h3>
        </div>
        <div className="rounded-xl border border-line bg-canvas p-4">
          <p className="font-semibold text-ink" dir="ltr">{t.patient}</p>
          <p className="mt-1 text-sm text-ink" dir="ltr">{t.medicine}</p>
          <p className="mt-2 flex items-center gap-1.5 text-xs text-muted"><CheckCircle2 className="h-4 w-4 text-emerald-600" aria-hidden="true" />{t.bill}</p>
        </div>
        <p className="rounded-lg border border-cyan-300/70 bg-cyan-50 px-3 py-2 text-sm text-cyan-950 dark:border-cyan-500/30 dark:bg-cyan-950/30 dark:text-cyan-100">{t.note}</p>
      </Card>
    </div>
  );
}
