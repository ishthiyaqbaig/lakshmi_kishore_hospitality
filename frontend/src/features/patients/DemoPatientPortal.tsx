import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import { usePreferences } from "@/app/usePreferences";
import { AppShell } from "@/components/shared/AppShell";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { findPortalBySlug } from "@/features/iam/portals";
import {
  clearDemoPatientPortal,
  getDemoPatientDisplayName,
} from "./demoPatientPortalSession";

const copy = [
  {
    demo: "DEMO MODE — no real patient account or records",
    title: "Demo Patient Portal",
    intro: "This isolated preview uses static empty states and does not contact patient or clinical APIs.",
    exit: "Exit Demo",
    appointments: "Appointments",
    appointmentsEmpty: "No appointments",
    records: "Medical records",
    recordsEmpty: "No records",
    prescriptions: "Prescriptions",
    prescriptionsEmpty: "No prescriptions",
    labs: "Lab reports",
    labsEmpty: "No reports",
    documents: "Documents",
    documentsEmpty: "No documents",
  },
  {
    demo: "డెమో మోడ్ — నిజమైన రోగి ఖాతా లేదా రికార్డులు లేవు",
    title: "డెమో పేషెంట్ పోర్టల్",
    intro: "ఈ వేరు ప్రివ్యూలో ఖాళీ స్థితులు మాత్రమే ఉంటాయి; రోగి లేదా వైద్య APIలను సంప్రదించదు.",
    exit: "డెమో నుండి నిష్క్రమించండి",
    appointments: "అపాయింట్‌మెంట్లు",
    appointmentsEmpty: "అపాయింట్‌మెంట్లు లేవు",
    records: "వైద్య రికార్డులు",
    recordsEmpty: "రికార్డులు లేవు",
    prescriptions: "ప్రిస్క్రిప్షన్లు",
    prescriptionsEmpty: "ప్రిస్క్రిప్షన్లు లేవు",
    labs: "ల్యాబ్ నివేదికలు",
    labsEmpty: "నివేదికలు లేవు",
    documents: "పత్రాలు",
    documentsEmpty: "పత్రాలు లేవు",
  },
  {
    demo: "डेमो मोड — कोई वास्तविक मरीज खाता या रिकॉर्ड नहीं",
    title: "डेमो मरीज पोर्टल",
    intro: "यह अलग पूर्वावलोकन केवल स्थिर खाली स्थितियाँ दिखाता है और मरीज या चिकित्सकीय API से संपर्क नहीं करता।",
    exit: "डेमो से बाहर निकलें",
    appointments: "अपॉइंटमेंट",
    appointmentsEmpty: "कोई अपॉइंटमेंट नहीं",
    records: "चिकित्सकीय रिकॉर्ड",
    recordsEmpty: "कोई रिकॉर्ड नहीं",
    prescriptions: "प्रिस्क्रिप्शन",
    prescriptionsEmpty: "कोई प्रिस्क्रिप्शन नहीं",
    labs: "लैब रिपोर्ट",
    labsEmpty: "कोई रिपोर्ट नहीं",
    documents: "दस्तावेज़",
    documentsEmpty: "कोई दस्तावेज़ नहीं",
  },
  {
    demo: "ڈیمو موڈ — کوئی حقیقی مریض اکاؤنٹ یا ریکارڈ نہیں",
    title: "ڈیمو مریض پورٹل",
    intro: "یہ الگ پیش نظارہ صرف جامد خالی حالتیں دکھاتا ہے اور مریض یا طبی API سے رابطہ نہیں کرتا۔",
    exit: "ڈیمو سے باہر نکلیں",
    appointments: "اپائنٹمنٹس",
    appointmentsEmpty: "کوئی اپائنٹمنٹ نہیں",
    records: "طبی ریکارڈ",
    recordsEmpty: "کوئی ریکارڈ نہیں",
    prescriptions: "نسخے",
    prescriptionsEmpty: "کوئی نسخہ نہیں",
    labs: "لیب رپورٹس",
    labsEmpty: "کوئی رپورٹ نہیں",
    documents: "دستاویزات",
    documentsEmpty: "کوئی دستاویز نہیں",
  },
] as const;

const sections = [
  ["appointments", "appointmentsEmpty"],
  ["records", "recordsEmpty"],
  ["prescriptions", "prescriptionsEmpty"],
  ["labs", "labsEmpty"],
  ["documents", "documentsEmpty"],
] as const;

export function DemoPatientPortal() {
  const navigate = useNavigate();
  const { lang } = usePreferences();
  const [activeTab, setActiveTab] = useState("Overview");
  const patientName = getDemoPatientDisplayName();
  const t = copy[lang] ?? copy[0];
  const portal = findPortalBySlug("patient");

  useEffect(() => {
    if (!patientName) navigate("/login", { replace: true });
  }, [navigate, patientName]);

  if (!patientName || !portal) return null;

  const exitDemo = () => {
    clearDemoPatientPortal();
    navigate("/login", { replace: true });
  };

  return (
    <AppShell
      portal={portal}
      userName={patientName}
      roleCode="DEMO"
      activeTab={activeTab}
      onSelectTab={setActiveTab}
      grants={[]}
      activeGrantId="demo"
      onSwitchGrant={() => undefined}
      demoMode
      onExitDemo={exitDemo}
      demoExitLabel={t.exit}
    >
      <div className="space-y-5">
        <Card className="flex flex-wrap items-center justify-between gap-4 p-4">
          <div>
            <p role="status" className="inline-flex rounded-md border border-amber-500 bg-amber-50 px-3 py-1 text-sm font-bold text-amber-950">
              {t.demo}
            </p>
            <h2 className="mt-3 text-xl font-bold">{t.title}</h2>
            <p className="text-sm text-muted">{patientName}</p>
          </div>
          <Button type="button" variant="secondary" onClick={exitDemo}>{t.exit}</Button>
        </Card>
        <p className="rounded-md border border-line bg-surface p-4 text-sm">{t.intro}</p>
        {activeTab === "Overview" ? (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {sections.map(([titleKey, emptyKey]) => (
              <Card key={titleKey} className="space-y-2">
                <h2 className="text-lg font-semibold">{t[titleKey]}</h2>
                <p className="text-sm text-muted">{t[emptyKey]}</p>
              </Card>
            ))}
          </div>
        ) : activeTab === "My Profile" ? (
          <Card className="space-y-2">
            <h2 className="text-lg font-semibold">{t.title}</h2>
            <p>{patientName}</p>
            <p className="text-sm text-muted">Demo profile only. No UHID or hospital patient record is attached.</p>
          </Card>
        ) : activeTab === "Appointments" ? (
          <Card className="space-y-2"><h2 className="text-lg font-semibold">{t.appointments}</h2><p className="text-sm text-muted">{t.appointmentsEmpty}</p></Card>
        ) : activeTab === "Queue Status" ? (
          <Card className="space-y-2"><h2 className="text-lg font-semibold">Queue Status</h2><p className="text-sm text-muted">No queue tokens</p></Card>
        ) : activeTab === "Prescriptions" ? (
          <Card className="space-y-2"><h2 className="text-lg font-semibold">{t.prescriptions}</h2><p className="text-sm text-muted">{t.prescriptionsEmpty}</p></Card>
        ) : activeTab === "Bills & Receipts" ? (
          <div className="grid gap-4 sm:grid-cols-2"><Card><h2 className="text-lg font-semibold">Invoices</h2><p className="text-sm text-muted">No invoices</p></Card><Card><h2 className="text-lg font-semibold">Receipts</h2><p className="text-sm text-muted">No receipts</p></Card></div>
        ) : (
          <Card className="space-y-2"><h2 className="text-lg font-semibold">{activeTab}</h2><p className="text-sm text-muted">{t.intro}</p><a className="text-primary underline" href="/public">Visit public hospital information</a></Card>
        )}
      </div>
    </AppShell>
  );
}
