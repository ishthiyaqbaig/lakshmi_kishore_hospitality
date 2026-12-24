import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequestLive } from "@/lib/api/client";
import type { DashboardLanguage } from "@/lib/i18n/translations";

type EmergencyVisit = {
  id: string;
  visit_number: string;
  encounter_id: string | null;
  patient_id: string | null;
  patient_uhid: string | null;
  patient_name: string | null;
  identity_status: string | null;
  is_temporary_identity: boolean;
  chief_complaint: string;
  arrived_at: string;
  status: string;
  current_triage_category: string | null;
  attending_doctor_name: string | null;
};
const identityGate = {
  en: "A verified patient identity is required before opening Break-Glass.",
  te: "Break-Glass తెరవడానికి ధృవీకరించిన రోగి గుర్తింపు అవసరం.",
  hi: "Break-Glass खोलने से पहले सत्यापित रोगी पहचान आवश्यक है।",
  ur: "Break-Glass کھولنے سے پہلے مریض کی تصدیق شدہ شناخت ضروری ہے۔",
} as const;

type VisitResponse = {
  data: EmergencyVisit[] | EmergencyVisit;
  meta?: { pagination?: { total_pages?: number } | null };
};

const labels = {
  en: { title: "Emergency Cases", intro: "Cases returned by your authorized FR-ER hospital and department scope.", search: "Search visit, patient, or complaint", apply: "Search", status: "Case status", all: "All statuses", triage: "Triage category", allTriage: "All triage categories", refresh: "Refresh", loading: "Loading authorized Emergency cases…", error: "Emergency cases could not be loaded. Your FR-ER permission and department scope are enforced by the server.", empty: "No Emergency cases match this authorized view.", details: "View details", close: "Close details", patient: "Patient", uhid: "UHID", patientId: "Patient record ID", complaint: "Chief complaint", registered: "Registered", caseStatus: "Status", triageStatus: "Triage", clinician: "Assigned clinician", notTriaged: "Not triaged", openAccess: "Open Emergency Access", patientNotLinked: "This visit has no permanent patient record; Break-Glass cannot be preselected." , previous: "Previous", next: "Next", page: "Page" },
  te: { title: "అత్యవసర కేసులు", intro: "మీ FR-ER ఆసుపత్రి మరియు విభాగ అనుమతి పరిధిలోని కేసులు.", search: "సందర్శన, రోగి లేదా ఫిర్యాదు శోధించండి", apply: "శోధించండి", status: "కేసు స్థితి", all: "అన్ని స్థితులు", triage: "ట్రయాజ్ వర్గం", allTriage: "అన్ని ట్రయాజ్ వర్గాలు", refresh: "మళ్లీ పొందండి", loading: "అనుమతించిన అత్యవసర కేసులు లోడ్ అవుతున్నాయి…", error: "అత్యవసర కేసులు లోడ్ కాలేదు. FR-ER అనుమతి మరియు విభాగ పరిధిని సర్వర్ అమలు చేస్తుంది.", empty: "ఈ అనుమతించిన వీక్షణలో కేసులు లేవు.", details: "వివరాలు చూడండి", close: "వివరాలు మూసివేయండి", patient: "రోగి", uhid: "UHID", patientId: "రోగి రికార్డు ID", complaint: "ప్రధాన ఫిర్యాదు", registered: "నమోదైన సమయం", caseStatus: "స్థితి", triageStatus: "ట్రయాజ్", clinician: "కేటాయించిన వైద్యుడు", notTriaged: "ట్రయాజ్ కాలేదు", openAccess: "అత్యవసర ప్రవేశం తెరవండి", patientNotLinked: "ఈ సందర్శనకు శాశ్వత రోగి రికార్డు లేదు; Break-Glass ముందుగా ఎంచుకోలేరు.", previous: "మునుపటి", next: "తదుపరి", page: "పేజీ" },
  hi: { title: "आपातकालीन मामले", intro: "आपके अधिकृत FR-ER अस्पताल और विभाग दायरे में लौटे मामले।", search: "विज़िट, रोगी या शिकायत खोजें", apply: "खोजें", status: "केस स्थिति", all: "सभी स्थितियाँ", triage: "ट्रायेज श्रेणी", allTriage: "सभी ट्रायेज श्रेणियाँ", refresh: "रीफ़्रेश करें", loading: "अनुमत आपातकालीन मामले लोड हो रहे हैं…", error: "आपातकालीन मामले लोड नहीं हुए। FR-ER अनुमति और विभाग दायरा सर्वर लागू करता है।", empty: "इस अनुमत दृश्य में कोई केस नहीं मिला।", details: "विवरण देखें", close: "विवरण बंद करें", patient: "मरीज़", uhid: "UHID", patientId: "मरीज़ रिकॉर्ड ID", complaint: "मुख्य शिकायत", registered: "पंजीकरण समय", caseStatus: "स्थिति", triageStatus: "ट्रायेज", clinician: "निर्धारित चिकित्सक", notTriaged: "ट्रायेज नहीं हुआ", openAccess: "आपातकालीन पहुँच खोलें", patientNotLinked: "इस विज़िट से स्थायी मरीज़ रिकॉर्ड जुड़ा नहीं है; Break-Glass पहले से नहीं चुना जा सकता।", previous: "पिछला", next: "अगला", page: "पृष्ठ" },
  ur: { title: "ہنگامی کیسز", intro: "آپ کے مجاز FR-ER ہسپتال اور شعبے کے دائرے میں واپس آنے والے کیسز۔", search: "وزٹ، مریض یا شکایت تلاش کریں", apply: "تلاش کریں", status: "کیس کی حالت", all: "تمام حالتیں", triage: "ٹرائیج کی قسم", allTriage: "تمام ٹرائیج اقسام", refresh: "تازہ کریں", loading: "مجاز ہنگامی کیسز لوڈ ہو رہے ہیں…", error: "ہنگامی کیسز لوڈ نہیں ہو سکے۔ FR-ER اجازت اور شعبے کا دائرہ سرور نافذ کرتا ہے۔", empty: "اس مجاز منظر میں کوئی کیس نہیں ملا۔", details: "تفصیل دیکھیں", close: "تفصیل بند کریں", patient: "مریض", uhid: "UHID", patientId: "مریض ریکارڈ ID", complaint: "بنیادی شکایت", registered: "اندراج کا وقت", caseStatus: "حالت", triageStatus: "ٹرائیج", clinician: "مقررہ معالج", notTriaged: "ٹرائیج نہیں ہوا", openAccess: "ہنگامی رسائی کھولیں", patientNotLinked: "اس وزٹ کے ساتھ مستقل مریض ریکارڈ منسلک نہیں؛ Break-Glass پہلے سے منتخب نہیں کیا جا سکتا۔", previous: "پچھلا", next: "اگلا", page: "صفحہ" },
} as const;

export function DoctorEmergencyCasesPanel({ language, initialVisitId = null }: { language: DashboardLanguage; initialVisitId?: string | null }) {
  const t = labels[language];
  const navigate = useNavigate();
  const [draftSearch, setDraftSearch] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [triage, setTriage] = useState("");
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [refreshKey, setRefreshKey] = useState(0);
  const [records, setRecords] = useState<EmergencyVisit[]>([]);
  const [selected, setSelected] = useState<EmergencyVisit | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState(false);

  useEffect(() => {
    let live = true;
    const params = new URLSearchParams({ page: String(page), page_size: "50" });
    if (search) params.set("search", search);
    if (status) params.set("status", status);
    if (triage) params.set("triage_category", triage);
    setLoading(true);
    setError(false);
    apiRequestLive<unknown>(`/emergency/visits/?${params.toString()}`)
      .then((response) => {
        if (!live) return;
        const body = response as VisitResponse;
        setRecords(Array.isArray(body.data) ? body.data : []);
        setTotalPages(Math.max(1, body.meta?.pagination?.total_pages ?? 1));
      })
      .catch(() => { if (live) { setRecords([]); setError(true); } })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [page, refreshKey, search, status, triage]);

  useEffect(() => {
    if (!initialVisitId) return;
    let live = true;
    setDetailLoading(true);
    setDetailError(false);
    apiRequestLive<EmergencyVisit>(`/emergency/visits/${encodeURIComponent(initialVisitId)}/`)
      .then((response) => {
        if (!live) return;
        if (response.data.id !== initialVisitId) throw new Error("Emergency visit mismatch");
        setSelected(response.data);
      })
      .catch(() => { if (live) setDetailError(true); })
      .finally(() => { if (live) setDetailLoading(false); });
    return () => { live = false; };
  }, [initialVisitId]);

  const openDetails = async (visit: EmergencyVisit) => {
    setSelected(null);
    setDetailLoading(true);
    setDetailError(false);
    try {
      const response = await apiRequestLive<EmergencyVisit>(`/emergency/visits/${encodeURIComponent(visit.id)}/`);
      if (response.data.id !== visit.id) throw new Error("Emergency visit mismatch");
      setSelected(response.data);
    } catch {
      setDetailError(true);
    } finally {
      setDetailLoading(false);
    }
  };

  return <Card className="space-y-4" aria-label={t.title}>
    <div className="flex flex-wrap items-start justify-between gap-3"><div><h2 className="text-lg font-bold">{t.title}</h2><p className="text-sm text-muted">{t.intro}</p></div><Button type="button" variant="secondary" disabled={loading} onClick={() => setRefreshKey((value) => value + 1)}>{t.refresh}</Button></div>
    <form className="grid gap-3 sm:grid-cols-[2fr_1fr_1fr_auto] sm:items-end" onSubmit={(event) => { event.preventDefault(); setPage(1); setSearch(draftSearch.trim()); }}>
      <label className="block text-sm">{t.search}<input className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={draftSearch} onChange={(event) => setDraftSearch(event.target.value)} /></label>
      <label className="block text-sm">{t.status}<select className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={status} onChange={(event) => { setPage(1); setStatus(event.target.value); }}><option value="">{t.all}</option><option value="active">Active</option><option value="registered">Registered</option><option value="triaged">Triaged</option><option value="in_treatment">In treatment</option><option value="under_observation">Under observation</option><option value="admitted_to_ipd">Admitted to IPD</option><option value="referred_out">Referred out</option><option value="discharged">Discharged</option><option value="lama">LAMA</option><option value="expired">Expired</option><option value="absconded">Absconded</option></select></label>
      <label className="block text-sm">{t.triage}<select className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={triage} onChange={(event) => { setPage(1); setTriage(event.target.value); }}><option value="">{t.allTriage}</option><option value="red">Red</option><option value="orange">Orange</option><option value="yellow">Yellow</option><option value="green">Green</option><option value="black">Black</option></select></label>
      <Button type="submit">{t.apply}</Button>
    </form>
    {loading && <p role="status" className="text-sm text-muted">{t.loading}</p>}
    {error && <p role="alert" className="text-sm text-red-700">{t.error}</p>}
    {!loading && !error && records.length === 0 && <p className="text-sm text-muted">{t.empty}</p>}
    {!loading && !error && records.length > 0 && <div className="overflow-x-auto"><table className="w-full min-w-[760px] text-left text-sm"><thead><tr className="border-b border-line text-xs uppercase text-muted"><th className="p-2">Visit</th><th className="p-2">Patient</th><th className="p-2">Complaint</th><th className="p-2">Status</th><th className="p-2">Triage</th><th className="p-2">Action</th></tr></thead><tbody>{records.map((visit) => <tr key={visit.id} className="border-b border-line/70"><td className="p-2">{visit.visit_number}</td><td className="p-2">{visit.patient_name ?? "Temporary identity"}{visit.patient_uhid ? ` · ${visit.patient_uhid}` : ""}</td><td className="p-2">{visit.chief_complaint}</td><td className="p-2">{visit.status}</td><td className="p-2">{visit.current_triage_category ?? t.notTriaged}</td><td className="p-2"><Button type="button" variant="secondary" onClick={() => void openDetails(visit)}>{t.details}</Button></td></tr>)}</tbody></table></div>}
    {detailLoading && <p role="status" className="text-sm text-muted">{t.loading}</p>}
    {detailError && <p role="alert" className="text-sm text-red-700">{t.error}</p>}
    {selected && <section className="space-y-3 rounded-lg border border-line p-4" aria-label="Emergency case details"><div className="flex flex-wrap items-start justify-between gap-2"><div><h3 className="font-semibold">{selected.visit_number}</h3><p className="text-sm text-muted">{selected.patient_name ?? "Temporary identity"}{selected.patient_uhid ? ` · ${selected.patient_uhid}` : ""}</p></div><Button type="button" variant="secondary" onClick={() => setSelected(null)}>{t.close}</Button></div><dl className="grid gap-2 text-sm sm:grid-cols-2"><div><dt className="text-muted">{t.patientId}</dt><dd className="break-all font-mono text-xs">{selected.patient_id ?? "—"}</dd></div><div><dt className="text-muted">Identity</dt><dd>{selected.identity_status ?? "Not available"}</dd></div><div><dt className="text-muted">{t.caseStatus}</dt><dd>{selected.status}</dd></div><div><dt className="text-muted">{t.complaint}</dt><dd>{selected.chief_complaint}</dd></div><div><dt className="text-muted">{t.registered}</dt><dd>{new Date(selected.arrived_at).toLocaleString()}</dd></div><div><dt className="text-muted">{t.triageStatus}</dt><dd>{selected.current_triage_category ?? t.notTriaged}</dd></div><div><dt className="text-muted">{t.clinician}</dt><dd>{selected.attending_doctor_name ?? "Unassigned"}</dd></div></dl>{selected.patient_id && selected.identity_status === "verified" ? <Button type="button" onClick={() => navigate(`/portal/doctor/emergency-access?visit_id=${encodeURIComponent(selected.id)}`)}>{t.openAccess}</Button> : <p className="text-sm text-muted">{selected.patient_id ? identityGate[language] : t.patientNotLinked}</p>}</section>}
    {!error && <div className="flex items-center justify-between border-t border-line pt-3 text-sm"><span>{t.page} {page} / {totalPages}</span><div className="flex gap-2"><Button type="button" variant="secondary" disabled={loading || page <= 1} onClick={() => setPage((value) => Math.max(1, value - 1))}>{t.previous}</Button><Button type="button" variant="secondary" disabled={loading || page >= totalPages} onClick={() => setPage((value) => Math.min(totalPages, value + 1))}>{t.next}</Button></div></div>}
  </Card>;
}
