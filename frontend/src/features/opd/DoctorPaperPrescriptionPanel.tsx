import { CheckCircle2, FileText, Pill } from "lucide-react";

import { Card } from "@/components/ui/card";
import type { PreferredLanguage } from "@/features/patients/types";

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
};

export function DoctorPaperPrescriptionPanel({ language = "en" }: { language?: PreferredLanguage }) {
  const t = COPY[language];
  return (
    <div className="mx-auto max-w-4xl space-y-5">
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
          <p className="font-semibold text-ink">{t.patient}</p>
          <p className="mt-1 text-sm text-ink">{t.medicine}</p>
          <p className="mt-2 flex items-center gap-1.5 text-xs text-muted"><CheckCircle2 className="h-4 w-4 text-emerald-600" aria-hidden="true" />{t.bill}</p>
        </div>
        <p className="rounded-lg border border-cyan-300/70 bg-cyan-50 px-3 py-2 text-sm text-cyan-950 dark:border-cyan-500/30 dark:bg-cyan-950/30 dark:text-cyan-100">{t.note}</p>
      </Card>
    </div>
  );
}
