import { useCallback, useEffect, useState, type CSSProperties } from "react";
import { Calendar, ClipboardList, RefreshCw, Users } from "lucide-react";

import { DataTable } from "@/components/shared/DataTable";
import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { listAppointmentsApi } from "@/features/appointments/api";
import { PortalArt } from "@/features/iam/PortalArt";
import type { V4PortalMeta } from "@/features/iam/portals";
import { listQueueTokensApi } from "@/features/queue/api";
import type { QueueTokenItem } from "@/features/queue/types";
import { usePreferences } from "@/app/usePreferences";
import {
  getPortalDisplayName,
  getPortalDisplayTagline,
  useI18n,
  type DashboardLanguage,
  type UiLanguage,
} from "@/lib/i18n/translations";

import { listPatientsApi } from "./api";
import { ReceptionContactInbox } from "./ReceptionContactInbox";
import { TelemedicinePortalBooking } from "@/features/telemedicine/TelemedicinePortalBooking";

function todayIstIso(): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

const TEXT = {
  en: {
    eyebrow: "CONNECTED CARE • PATIENT ACCESS",
    refresh: "Refresh",
    loading: "Loading reception summary...",
    totalPatients: "Registered Patients",
    todayAppts: "Today's Appointments (IST)",
    checkedIn: "Checked In (Listed Today)",
    waitingQueue: "Waiting Queue Tokens",
    queuePreview: "Recent Queue Snapshot",
    quickActions: "Quick Workflows",
    openPatients: "Register / Search Patients",
    openAppointments: "Manage Appointments",
    openQueue: "Open Queue Desk",
    tokenCol: "Token",
    patientCol: "Patient / UHID",
    statusCol: "Status",
    counterCol: "Counter",
    noTokens: "No queue tokens issued today yet.",
    detailsTitle: "Reception details",
    totalPatientsDetail: "Registered patients available to the reception team.",
    todayApptsDetail: "Appointments scheduled for today in India Standard Time.",
    checkedInDetail: "Appointments already checked in or completed today.",
    waitingQueueDetail: "Patients currently waiting for a queue call.",
    close: "Close",
  },
  te: {
    eyebrow: "సమన్వయ సేవ • రిసెప్షన్ డెస్క్",
    refresh: "రిఫ్రెష్",
    loading: "రిసెప్షన్ వివరాలు లోడ్ అవుతున్నాయి...",
    totalPatients: "నమోదైన రోగులు",
    todayAppts: "నేటి అపాయింట్‌మెంట్లు (IST)",
    checkedIn: "చెక్-ఇన్ అయినవి",
    waitingQueue: "వేచి ఉన్న క్యూ టోకెన్లు",
    queuePreview: "ఇటీవలి క్యూ స్థితి",
    quickActions: "త్వరిత సేవలు",
    openPatients: "రోగుల నమోదు / శోధన",
    openAppointments: "అపాయింట్‌మెంట్లు",
    openQueue: "క్యూ & టోకెన్ డెస్క్",
    tokenCol: "టోకెన్",
    patientCol: "రోగి / UHID",
    statusCol: "స్థితి",
    counterCol: "కౌంటర్",
    noTokens: "నేటి క్యూ టోకెన్లు ఇంకా లేవు.",
    detailsTitle: "రిసెప్షన్ వివరాలు",
    totalPatientsDetail: "రిసెప్షన్ బృందానికి అందుబాటులో ఉన్న నమోదైన రోగులు.",
    todayApptsDetail: "భారత ప్రామాణిక సమయం ప్రకారం ఈ రోజు అపాయింట్‌మెంట్లు.",
    checkedInDetail: "ఈ రోజు చెక్-ఇన్ అయిన లేదా పూర్తయిన అపాయింట్‌మెంట్లు.",
    waitingQueueDetail: "క్యూ పిలుపు కోసం ప్రస్తుతం వేచి ఉన్న రోగులు.",
    close: "మూసివేయండి",
  },
  hi: {
    eyebrow: "एकीकृत देखभाल • रिसेप्शन डेस्क", refresh: "रीफ़्रेश", loading: "रिसेप्शन सारांश लोड हो रहा है...", totalPatients: "पंजीकृत मरीज", todayAppts: "आज की अपॉइंटमेंट (IST)", checkedIn: "चेक-इन", waitingQueue: "प्रतीक्षारत टोकन", queuePreview: "हाल का क्यू सारांश", quickActions: "त्वरित कार्य", openPatients: "मरीज पंजीकरण / खोज", openAppointments: "अपॉइंटमेंट प्रबंधित करें", openQueue: "क्यू डेस्क खोलें", tokenCol: "टोकन", patientCol: "मरीज / UHID", statusCol: "स्थिति", counterCol: "काउंटर", noTokens: "आज अभी तक कोई क्यू टोकन जारी नहीं हुआ।", detailsTitle: "रिसेप्शन विवरण", totalPatientsDetail: "रिसेप्शन टीम के लिए उपलब्ध पंजीकृत मरीज।", todayApptsDetail: "भारतीय मानक समय के अनुसार आज निर्धारित अपॉइंटमेंट।", checkedInDetail: "आज चेक-इन या पूर्ण हो चुके अपॉइंटमेंट।", waitingQueueDetail: "क्यू कॉल की प्रतीक्षा कर रहे मरीज।", close: "बंद करें",
  },
  ur: {
    eyebrow: "مربوط نگہداشت • ریسیپشن ڈیسک", refresh: "ریفریش", loading: "ریسیپشن خلاصہ لوڈ ہو رہا ہے...", totalPatients: "رجسٹرڈ مریض", todayAppts: "آج کی اپائنٹمنٹس (IST)", checkedIn: "چیک اِن", waitingQueue: "منتظر ٹوکن", queuePreview: "حالیہ قطار کا خلاصہ", quickActions: "فوری کام", openPatients: "مریض رجسٹریشن / تلاش", openAppointments: "اپائنٹمنٹس کا انتظام", openQueue: "قطار ڈیسک کھولیں", tokenCol: "ٹوکن", patientCol: "مریض / UHID", statusCol: "حالت", counterCol: "کاؤنٹر", noTokens: "آج ابھی تک کوئی قطار ٹوکن جاری نہیں ہوا۔", detailsTitle: "ریسیپشن تفصیلات", totalPatientsDetail: "ریسیپشن ٹیم کے لیے دستیاب رجسٹرڈ مریض۔", todayApptsDetail: "انڈین اسٹینڈرڈ ٹائم کے مطابق آج طے شدہ اپائنٹمنٹس۔", checkedInDetail: "آج چیک اِن یا مکمل ہونے والی اپائنٹمنٹس۔", waitingQueueDetail: "قطار کال کے منتظر مریض۔", close: "بند کریں",
  },
};

export function ReceptionOverviewPanel({
  portal,
  language,
  onNavigateTab,
}: {
  portal: V4PortalMeta;
  language?: UiLanguage;
  onNavigateTab: (tab: string) => void;
}) {
  const { language: ctxLang } = useI18n();
  const { lang: preferenceLang } = usePreferences();
  const lang = (["en", "te", "hi", "ur"][preferenceLang] ?? language ?? ctxLang) as DashboardLanguage;
  const t = TEXT[lang];

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [patientTotal, setPatientTotal] = useState(0);
  const [todayApptTotal, setTodayApptTotal] = useState(0);
  const [checkedInCount, setCheckedInCount] = useState(0);
  const [waitingTotal, setWaitingTotal] = useState(0);
  const [tokens, setTokens] = useState<QueueTokenItem[]>([]);
  const [selectedMetric, setSelectedMetric] = useState<"totalPatients" | "todayAppts" | "checkedIn" | "waitingQueue" | null>(null);

  const loadSummary = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const today = todayIstIso();
      const [patRes, apptRes, waitRes, recentTokensRes] = await Promise.all([
        listPatientsApi({ page: 1, page_size: 1 }),
        listAppointmentsApi({ date: today, page_size: 50 }),
        listQueueTokensApi({ status: "waiting", page_size: 1 }),
        listQueueTokensApi({ page_size: 10 }),
      ]);
      const patPag = patRes.meta?.pagination as Record<string, unknown> | null;
      const pCount =
        patPag && typeof patPag.count === "number" ? patPag.count : patRes.data.length;
      setPatientTotal(pCount);
      setTodayApptTotal(apptRes.totalCount);
      setCheckedInCount(
        apptRes.items.filter((a) => a.status === "checked_in" || a.status === "completed").length,
      );
      setWaitingTotal(waitRes.totalCount);
      setTokens(recentTokensRes.items.slice(0, 6));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load reception summary.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSummary();
  }, [loadSummary]);

  useEffect(() => {
    const refreshTimer = window.setInterval(() => void loadSummary(), 15 * 60 * 1000);
    return () => window.clearInterval(refreshTimer);
  }, [loadSummary]);

  return (
    <div className="space-y-5">
      <section
        className="v4-hero flex flex-wrap items-center justify-between gap-6 overflow-hidden rounded-3xl p-6 text-white"
        style={{ "--nc-accent": portal.accent } as CSSProperties}
      >
        <div>
          <small className="text-xs font-semibold uppercase tracking-wider text-[#b7f2ee]">
            {t.eyebrow}
          </small>
          <h2 className="mt-1 text-2xl font-bold">
            {getPortalDisplayName(portal.slug, portal.name, lang)}
          </h2>
          <p className="mt-1 text-sm text-[#e1f6f6]">
            {getPortalDisplayTagline(portal.slug, portal.tagline, lang)}
          </p>
          <div className="mt-4">
            <Button type="button" variant="secondary" title="Refresh now — this summary also refreshes automatically every 15 minutes" onClick={() => void loadSummary()}>
              <RefreshCw className="mr-1.5 h-4 w-4" aria-hidden="true" />
              {t.refresh}
            </Button>
          </div>
        </div>
        <PortalArt portal={portal} />
      </section>

      {error && <ErrorState message={error} onRetry={() => void loadSummary()} />}

      {loading ? (
        <LoadingState message={t.loading} />
      ) : (
        <>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <button type="button" onClick={() => setSelectedMetric("totalPatients")} className="text-left"><Card className="space-y-1 transition hover:-translate-y-0.5 hover:border-primary/50">
              <p className="text-xs uppercase tracking-wide text-muted">{t.totalPatients}</p>
              <p className="text-2xl font-bold text-ink">{patientTotal}</p>
              <span className="text-sm font-semibold text-primary">{t.detailsTitle} →</span>
            </Card></button>
            <button type="button" onClick={() => setSelectedMetric("todayAppts")} className="text-left"><Card className="space-y-1 transition hover:-translate-y-0.5 hover:border-primary/50">
              <p className="text-xs uppercase tracking-wide text-muted">{t.todayAppts}</p>
              <p className="text-2xl font-bold text-ink">{todayApptTotal}</p>
              <span className="text-sm font-semibold text-primary">{t.detailsTitle} →</span>
            </Card></button>
            <button type="button" onClick={() => setSelectedMetric("checkedIn")} className="text-left"><Card className="space-y-1 transition hover:-translate-y-0.5 hover:border-primary/50">
              <p className="text-xs uppercase tracking-wide text-muted">{t.checkedIn}</p>
              <p className="text-2xl font-bold text-ink">{checkedInCount}</p>
              <span className="text-sm font-semibold text-primary">{t.detailsTitle} →</span>
            </Card></button>
            <button type="button" onClick={() => setSelectedMetric("waitingQueue")} className="text-left"><Card className="space-y-1 transition hover:-translate-y-0.5 hover:border-primary/50">
              <p className="text-xs uppercase tracking-wide text-muted">{t.waitingQueue}</p>
              <p className="text-2xl font-bold text-ink">{waitingTotal}</p>
              <span className="text-sm font-semibold text-primary">{t.detailsTitle} →</span>
            </Card></button>
          </div>

          {selectedMetric && <div role="dialog" aria-modal="true" aria-label={`${t[selectedMetric]} ${t.detailsTitle}`} className="fixed inset-0 z-[120] grid place-items-center bg-slate-950/45 p-4" onClick={() => setSelectedMetric(null)}><section className="w-full max-w-lg rounded-2xl border border-line bg-surface p-6 shadow-2xl" onClick={(event) => event.stopPropagation()}><p className="text-xs font-semibold uppercase tracking-wide text-primary">{t.detailsTitle}</p><h3 className="mt-2 text-xl font-bold text-ink">{t[selectedMetric]}</h3><p className="mt-3 leading-6 text-muted">{t[`${selectedMetric}Detail` as "totalPatientsDetail" | "todayApptsDetail" | "checkedInDetail" | "waitingQueueDetail"]}</p><button type="button" onClick={() => setSelectedMetric(null)} className="mt-5 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white hover:opacity-90">{t.close}</button></section></div>}

          <Card className="space-y-3">
            <h3 className="text-base font-semibold text-ink">{t.quickActions}</h3>
            <div className="flex flex-wrap gap-2">
              <Button type="button" onClick={() => onNavigateTab("Patients")}>
                <Users className="mr-1.5 h-4 w-4" aria-hidden="true" />
                {t.openPatients}
              </Button>
              <Button type="button" variant="secondary" onClick={() => onNavigateTab("Appointments")}>
                <Calendar className="mr-1.5 h-4 w-4" aria-hidden="true" />
                {t.openAppointments}
              </Button>
              <Button type="button" variant="secondary" onClick={() => onNavigateTab("Queue")}>
                <ClipboardList className="mr-1.5 h-4 w-4" aria-hidden="true" />
                {t.openQueue}
              </Button>
            </div>
          </Card>

          <Card className="space-y-3">
            <h3 className="text-base font-semibold text-ink">{t.queuePreview}</h3>
            {tokens.length === 0 ? (
              <p className="text-sm text-muted">{t.noTokens}</p>
            ) : (
              <DataTable
                columns={[
                  { key: "token", header: t.tokenCol, render: (r) => <code>{r.display_token}</code> },
                  {
                    key: "patient",
                    header: t.patientCol,
                    render: (r) => `${r.patient_name || "—"} (${r.uhid || "—"})`,
                  },
                  {
                    key: "status",
                    header: t.statusCol,
                    render: (r) => (
                      <StatusBadge
                        label={r.status}
                        tone={r.status === "waiting" ? "warn" : r.status === "completed" ? "ok" : "neutral"}
                      />
                    ),
                  },
                  { key: "counter", header: t.counterCol, render: (r) => r.counter_label || "—" },
                ]}
                rows={tokens}
                rowKey={(r) => r.id}
              />
            )}
          </Card>
          <TelemedicinePortalBooking audience="reception" language={lang === "te" ? "te" : "en"} />
          <ReceptionContactInbox language={lang} />
        </>
      )}
    </div>
  );
}
