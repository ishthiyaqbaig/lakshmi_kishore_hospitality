import { useEffect, useState } from "react";

import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { DashboardLanguage } from "@/lib/i18n/translations";

import { getAppointmentDetailApi } from "./api";
import type { AppointmentItem } from "./types";

const LABELS: Record<DashboardLanguage, Record<string, string>> = {
  en: {
    heading: "Appointment details",
    back: "Back to Doctor workspace",
    number: "Appointment",
    patient: "Patient",
    uhid: "Patient ID",
    doctor: "Doctor",
    department: "Department",
    dateTime: "Date and time (IST)",
    visitType: "Visit type",
    service: "Service",
    notes: "Appointment notes",
    loading: "Loading appointment details...",
    unavailable: "Unable to load this appointment.",
  },
  te: {
    heading: "అపాయింట్‌మెంట్ వివరాలు",
    back: "డాక్టర్ వర్క్‌స్పేస్‌కు తిరిగి వెళ్ళండి",
    number: "అపాయింట్‌మెంట్",
    patient: "రోగి",
    uhid: "రోగి ఐడి",
    doctor: "వైద్యుడు",
    department: "విభాగం",
    dateTime: "తేదీ మరియు సమయం (IST)",
    visitType: "సందర్శన రకం",
    service: "సేవ",
    notes: "అపాయింట్‌మెంట్ గమనికలు",
    loading: "అపాయింట్‌మెంట్ వివరాలు లోడ్ అవుతున్నాయి...",
    unavailable: "ఈ అపాయింట్‌మెంట్‌ను లోడ్ చేయలేకపోయాము.",
  },
  hi: {
    heading: "अपॉइंटमेंट विवरण",
    back: "डॉक्टर कार्यक्षेत्र पर लौटें",
    number: "अपॉइंटमेंट",
    patient: "मरीज़",
    uhid: "मरीज़ आईडी",
    doctor: "डॉक्टर",
    department: "विभाग",
    dateTime: "तारीख और समय (IST)",
    visitType: "विज़िट प्रकार",
    service: "सेवा",
    notes: "अपॉइंटमेंट नोट्स",
    loading: "अपॉइंटमेंट विवरण लोड हो रहे हैं...",
    unavailable: "यह अपॉइंटमेंट लोड नहीं हो सका।",
  },
  ur: {
    heading: "اپائنٹمنٹ کی تفصیلات",
    back: "ڈاکٹر ورک اسپیس پر واپس جائیں",
    number: "اپائنٹمنٹ",
    patient: "مریض",
    uhid: "مریض آئی ڈی",
    doctor: "ڈاکٹر",
    department: "شعبہ",
    dateTime: "تاریخ اور وقت (IST)",
    visitType: "ملاقات کی قسم",
    service: "سروس",
    notes: "اپائنٹمنٹ نوٹس",
    loading: "اپائنٹمنٹ کی تفصیلات لوڈ ہو رہی ہیں...",
    unavailable: "یہ اپائنٹمنٹ لوڈ نہیں ہو سکی۔",
  },
};

function formatAppointmentTime(value: string): string {
  return new Date(value).toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata",
    dateStyle: "full",
    timeStyle: "short",
  });
}

export function DoctorAppointmentDetail({
  appointmentId,
  language = "en",
  onBack,
}: {
  appointmentId: string;
  language?: DashboardLanguage;
  onBack: () => void;
}) {
  const t = LABELS[language];
  const [appointment, setAppointment] = useState<AppointmentItem | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    setLoading(true);
    setError(null);
    void getAppointmentDetailApi(appointmentId)
      .then((response) => {
        if (current) setAppointment(response.data);
      })
      .catch(() => {
        if (current) setError(t.unavailable);
      })
      .finally(() => {
        if (current) setLoading(false);
      });
    return () => {
      current = false;
    };
  }, [appointmentId, t.unavailable]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-semibold text-ink">{t.heading}</h2>
        <Button type="button" variant="secondary" onClick={onBack}>
          {t.back}
        </Button>
      </div>
      {loading ? (
        <LoadingState message={t.loading} />
      ) : error ? (
        <ErrorState message={error} />
      ) : appointment ? (
        <Card className="space-y-5">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line pb-4">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-muted">
                {t.number}
              </p>
              <h3 className="mt-1 text-xl font-semibold text-ink">
                {appointment.appointment_number}
              </h3>
            </div>
            <StatusBadge
              label={appointment.status.replaceAll("_", " ")}
              tone={
                ["cancelled", "rejected", "no_show"].includes(appointment.status)
                  ? "warn"
                  : "ok"
              }
            />
          </div>
          <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {[
              [t.patient, appointment.patient_name],
              [t.uhid, appointment.uhid],
              [t.doctor, appointment.doctor_name],
              [t.department, appointment.department_name],
              [t.dateTime, formatAppointmentTime(appointment.start_at)],
              [t.visitType, appointment.visit_type.replaceAll("_", " ")],
              [t.service, appointment.service_name || appointment.service_code],
            ].map(([label, value]) => (
              <div key={label}>
                <dt className="text-xs font-medium text-muted">{label}</dt>
                <dd className="mt-1 text-sm font-medium text-ink">{value || "—"}</dd>
              </div>
            ))}
          </dl>
          {appointment.remarks ? (
            <div className="border-t border-line pt-4">
              <h4 className="text-xs font-semibold text-muted">{t.notes}</h4>
              <p className="mt-1 text-sm text-ink">{appointment.remarks}</p>
            </div>
          ) : null}
        </Card>
      ) : null}
    </div>
  );
}
