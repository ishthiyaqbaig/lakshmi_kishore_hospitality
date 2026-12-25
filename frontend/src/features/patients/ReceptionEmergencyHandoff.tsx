import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequestLive } from "@/lib/api/client";
import { usePreferences } from "@/app/usePreferences";
import { createIdempotencyKey } from "./api";
import type { PatientSummary } from "./types";

type HandoffResponse = {
  id: string;
  visit_number: string;
  patient_id: string;
  status: string;
  attending_doctor_id: string | null;
};

const copy = {
  en: { title: "Emergency clinical handoff", intro: "Find the existing patient record and send an emergency intake to the authorized Emergency worklist. This does not grant Break-Glass access.", search: "Search patient by name or UHID", searchHint: "Enter at least two characters. Results use your Reception patient scope.", complaint: "Reason for emergency handoff", submit: "Send to Emergency worklist", sending: "Sending…", noResults: "No matching patient in your Reception scope.", choose: "Select the patient", register: "Register patient in PAT", success: "Emergency visit {visit} was recorded for the Emergency clinical worklist.", error: "The emergency handoff could not be recorded. Check your Reception permission and patient selection.", required: "Select an existing patient and enter a brief handoff reason.", busy: "Searching…" },
  te: { title: "అత్యవసర వైద్య హ్యాండ్ఆఫ్", intro: "ఇప్పటికే ఉన్న రోగి రికార్డును వెతికి, అనుమతించిన ఎమర్జెన్సీ వర్క్‌లిస్ట్‌కు పంపండి. ఇది Break-Glass ప్రవేశాన్ని ఇవ్వదు.", search: "పేరు లేదా UHID ద్వారా రోగిని వెతకండి", searchHint: "కనీసం రెండు అక్షరాలు నమోదు చేయండి. ఫలితాలు మీ రిసెప్షన్ పరిధిలో ఉంటాయి.", complaint: "హ్యాండ్ఆఫ్ కారణం", submit: "ఎమర్జెన్సీ వర్క్‌లిస్ట్‌కు పంపండి", sending: "పంపుతోంది…", noResults: "మీ రిసెప్షన్ పరిధిలో సరిపోలే రోగి లేరు.", choose: "రోగిని ఎంచుకోండి", register: "PATలో రోగిని నమోదు చేయండి", success: "ఎమర్జెన్సీ సందర్శన {visit} నమోదు చేసి వర్క్‌లిస్ట్‌కు పంపబడింది.", error: "హ్యాండ్ఆఫ్ నమోదు కాలేదు. రిసెప్షన్ అనుమతి మరియు రోగి ఎంపికను తనిఖీ చేయండి.", required: "ఇప్పటికే ఉన్న రోగిని ఎంచుకుని కారణం నమోదు చేయండి.", busy: "వెతుకుతోంది…" },
  hi: { title: "आपातकालीन क्लिनिकल हैंडऑफ़", intro: "मौजूदा रोगी रिकॉर्ड खोजकर अधिकृत इमरजेंसी वर्कलिस्ट में भेजें। इससे Break-Glass access नहीं मिलता।", search: "नाम या UHID से रोगी खोजें", searchHint: "कम से कम दो अक्षर दर्ज करें। परिणाम आपके Reception दायरे तक सीमित हैं।", complaint: "हैंडऑफ़ का कारण", submit: "इमरजेंसी वर्कलिस्ट में भेजें", sending: "भेज रहे हैं…", noResults: "आपके Reception दायरे में कोई रोगी नहीं मिला।", choose: "रोगी चुनें", register: "PAT में रोगी का पंजीकरण करें", success: "इमरजेंसी विज़िट {visit} वर्कलिस्ट के लिए दर्ज हुई।", error: "हैंडऑफ़ दर्ज नहीं हुआ। Reception अनुमति और रोगी चयन जाँचें।", required: "मौजूदा रोगी चुनें और कारण दर्ज करें।", busy: "खोज रहे हैं…" },
  ur: { title: "ہنگامی طبی حوالگی", intro: "موجودہ مریض کا ریکارڈ تلاش کرکے مجاز ایمرجنسی ورک لسٹ میں بھیجیں۔ اس سے Break-Glass رسائی نہیں ملتی۔", search: "نام یا UHID سے مریض تلاش کریں", searchHint: "کم از کم دو حروف درج کریں۔ نتائج آپ کے Reception دائرے تک محدود ہیں۔", complaint: "حوالگی کی وجہ", submit: "ایمرجنسی ورک لسٹ میں بھیجیں", sending: "بھیجا جا رہا ہے…", noResults: "آپ کے Reception دائرے میں مریض نہیں ملا۔", choose: "مریض منتخب کریں", register: "PAT میں مریض کا اندراج کریں", success: "ایمرجنسی وزٹ {visit} ورک لسٹ کے لیے درج ہوگیا۔", error: "حوالگی درج نہیں ہوسکی۔ Reception اجازت اور مریض کا انتخاب چیک کریں۔", required: "موجودہ مریض منتخب کرکے وجہ درج کریں۔", busy: "تلاش جاری ہے…" },
} as const;

export function ReceptionEmergencyHandoff({ onRegisterPatient }: { onRegisterPatient?: () => void }) {
  const { lang } = usePreferences();
  const language = (["en", "te", "hi", "ur"][lang] ?? "en") as keyof typeof copy;
  const t = copy[language];
  const [query, setQuery] = useState("");
  const [patients, setPatients] = useState<PatientSummary[]>([]);
  const [selected, setSelected] = useState<PatientSummary | null>(null);
  const [complaint, setComplaint] = useState("");
  const [searching, setSearching] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const idempotencyAttempt = useRef<{ payload: string; key: string } | null>(null);

  useEffect(() => {
    const term = query.trim();
    if (term.length < 2 || selected) { setPatients([]); return; }
    let live = true;
    const timer = window.setTimeout(async () => {
      setSearching(true);
      try {
        const result = await apiRequestLive<PatientSummary[]>(`/patients/?search=${encodeURIComponent(term)}&page_size=20`);
        if (live) setPatients(result.data.filter((patient) => !patient.merged_into_patient_id));
      } catch {
        if (live) setError(t.error);
      } finally {
        if (live) setSearching(false);
      }
    }, 250);
    return () => { live = false; window.clearTimeout(timer); };
  }, [query, selected, t.error]);

  const submit = async () => {
    setError(""); setNotice("");
    if (!selected || !complaint.trim()) { setError(t.required); return; }
    setBusy(true);
    try {
      const payload = { patient_id: selected.id, chief_complaint: complaint.trim(), arrival_mode: "walk_in" };
      const serializedPayload = JSON.stringify(payload);
      if (idempotencyAttempt.current?.payload !== serializedPayload) {
        idempotencyAttempt.current = { payload: serializedPayload, key: createIdempotencyKey() };
      }
      const result = await apiRequestLive<HandoffResponse>("/emergency/visits/", {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyAttempt.current.key },
        body: serializedPayload,
      });
      if (!result.data.id || !result.data.visit_number) {
        throw new Error("The Emergency API response did not include the persisted visit ID and reference.");
      }
      setNotice(`${t.success.replace("{visit}", result.data.visit_number)} (ID: ${result.data.id})`);
      setSelected(null); setQuery(""); setComplaint(""); idempotencyAttempt.current = null;
    } catch {
      setError(t.error);
    } finally { setBusy(false); }
  };

  return <Card className="space-y-3" dir={language === "ur" ? "rtl" : "ltr"}>
    <div><h3 className="text-base font-semibold text-ink">{t.title}</h3><p className="mt-1 text-sm text-muted">{t.intro}</p></div>
    <label className="block text-sm font-semibold">{t.search}
      <input className="mt-1 w-full rounded-md border border-line px-3 py-2" value={selected ? `${selected.full_name} (${selected.uhid})` : query} onChange={(event) => { setSelected(null); setQuery(event.target.value); setError(""); }} aria-describedby="emergency-handoff-search-help" />
    </label>
    <p id="emergency-handoff-search-help" className="text-xs text-muted">{t.searchHint}</p>
    {searching && <p role="status" className="text-sm text-muted">{t.busy}</p>}
    {!searching && query.trim().length >= 2 && !selected && patients.length === 0 && <div className="space-y-2"><p className="text-sm text-muted">{t.noResults}</p>{onRegisterPatient && <Button type="button" variant="secondary" onClick={onRegisterPatient}>{t.register}</Button>}</div>}
    {patients.length > 0 && !selected && <ul className="max-h-48 overflow-auto rounded-md border border-line" aria-label={t.choose}>{patients.map((patient) => <li key={patient.id}><button type="button" className="w-full px-3 py-2 text-left text-sm hover:bg-muted/10" onClick={() => { setSelected(patient); setQuery(""); setPatients([]); }}>{patient.full_name} · {patient.uhid}</button></li>)}</ul>}
    <label className="block text-sm font-semibold">{t.complaint}<textarea className="mt-1 min-h-20 w-full rounded-md border border-line p-3" maxLength={300} value={complaint} onChange={(event) => setComplaint(event.target.value)} /></label>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {notice && <p role="status" className="text-sm text-emerald-800">{notice}</p>}
    <Button type="button" disabled={busy || !selected || !complaint.trim()} onClick={() => void submit()}>{busy ? t.sending : t.submit}</Button>
  </Card>;
}
