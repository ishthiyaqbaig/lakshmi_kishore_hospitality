import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Download, RefreshCw } from "lucide-react";

import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { FormField } from "@/components/shared/FormControls";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { DoctorLabOrderPanel } from "@/features/diagnostics/DoctorLabOrderPanel";
import { isMockMode } from "@/services/mock/provider";
import type { PreferredLanguage } from "@/features/patients/types";
import {
  acknowledgeOpdReferralApi,
  cancelOpdAdmissionRecommendationApi,
  cancelOpdCertificateApi,
  cancelOpdReferralApi,
  createOpdAdmissionRecommendationApi,
  createOpdCertificateApi,
  createOpdReferralApi,
  downloadOpdCertificatePdfApi,
  downloadOpdConsultationSummaryApi,
  getOpdFollowUpPlanApi,
  getOpdReferralTargetsApi,
  listOpdDoctorReferralsApi,
  listOpdEncounterReferralsApi,
  listOpdAdmissionRecommendationsApi,
  listOpdCertificatesApi,
  saveOpdFollowUpPlanApi,
} from "./api";
import type {
  OpdAdmissionRecommendation,
  OpdEncounterItem,
  OpdFollowUpPlan,
  OpdMedicalCertificate,
  OpdReferral,
  OpdReferralTargets,
} from "./types";

const TEXT = {
  en: {
    title: "Consultation actions",
    refresh: "Refresh clinical actions",
    loading: "Loading consultation actions...",
    retry: "Retry",
    referral: "Specialist referrals",
    incoming: "Incoming referrals for you",
    noReferrals: "No referrals for this encounter.",
    noIncoming: "No incoming referrals.",
    type: "Referral type",
    internalDept: "Internal department",
    internalDoctor: "Internal specialist",
    external: "External facility / specialist",
    department: "Target department",
    doctor: "Target specialist",
    facility: "External facility",
    specialist: "External specialist",
    urgency: "Urgency",
    reason: "Referral reason",
    clinicalSummary: "Clinical summary",
    acknowledgementNote: "Acknowledgement note",
    createReferral: "Create referral",
    acknowledge: "Accept referral",
    completeReferral: "Complete referral",
    cancel: "Cancel",
    cancelReason: "Cancellation reason",
    save: "Save",
    admission: "Admission recommendation",
    noAdmission: "No admission recommendation for this encounter.",
    admissionType: "Admission type",
    ward: "Preferred ward type",
    diagnosis: "Provisional diagnosis",
    indication: "Clinical indication",
    stay: "Estimated length of stay (days)",
    isolation: "Isolation required",
    recommend: "Recommend admission",
    admissionNotice: "This sends an admission recommendation through the approved IPD handoff. It does not create an inpatient admission.",
    followup: "Structured follow-up plan",
    followupDate: "Follow-up date",
    instructions: "Instructions",
    warningSigns: "Warning signs",
    existingText: "Existing free-text follow-up",
    savePlan: "Save follow-up plan",
    certificates: "Medical certificates",
    noCertificates: "No certificates for this encounter.",
    certificateType: "Certificate type",
    validFrom: "Valid from",
    validTo: "Valid to (optional)",
    restDays: "Rest days (optional)",
    fitness: "Fitness status (if applicable)",
    remarks: "Clinical remarks",
    issue: "Issue certificate",
    download: "Download PDF",
    summary: "Consultation summary",
    summaryPdf: "Download consultation summary PDF",
    status: "Status",
    saved: "Saved successfully.",
    submitted: "Submitted successfully.",
    pdfReady: "PDF downloaded.",
    notEditable: "This encounter is completed; new clinical actions are disabled.",
    encounter: "Encounter",
  },
  te: {
    title: "సంప్రదింపు చర్యలు",
    refresh: "చికిత్సా చర్యలను రిఫ్రెష్ చేయండి",
    loading: "సంప్రదింపు చర్యలు లోడ్ అవుతున్నాయి...",
    retry: "మళ్లీ ప్రయత్నించండి",
    referral: "నిపుణుల రిఫరల్స్",
    incoming: "మీకు వచ్చిన రిఫరల్స్",
    noReferrals: "ఈ ఎన్‌కౌంటర్‌కు రిఫరల్స్ లేవు.",
    noIncoming: "వచ్చిన రిఫరల్స్ లేవు.",
    type: "రిఫరల్ రకం",
    internalDept: "అంతర్గత విభాగం",
    internalDoctor: "అంతర్గత నిపుణుడు",
    external: "బాహ్య కేంద్రం / నిపుణుడు",
    department: "లక్ష్య విభాగం",
    doctor: "లక్ష్య నిపుణుడు",
    facility: "బాహ్య కేంద్రం",
    specialist: "బాహ్య నిపుణుడు",
    urgency: "అత్యవసరత",
    reason: "రిఫరల్ కారణం",
    clinicalSummary: "చికిత్సా సారాంశం",
    acknowledgementNote: "అంగీకార గమనిక",
    createReferral: "రిఫరల్ సృష్టించండి",
    acknowledge: "రిఫరల్‌ను అంగీకరించండి",
    completeReferral: "రిఫరల్‌ను పూర్తి చేయండి",
    cancel: "రద్దు చేయండి",
    cancelReason: "రద్దు కారణం",
    save: "సేవ్ చేయండి",
    admission: "చేరిక సిఫార్సు",
    noAdmission: "ఈ ఎన్‌కౌంటర్‌కు చేరిక సిఫార్సు లేదు.",
    admissionType: "చేరిక రకం",
    ward: "కోరిన వార్డు రకం",
    diagnosis: "తాత్కాలిక నిర్ధారణ",
    indication: "చికిత్సా కారణం",
    stay: "అంచనా ఆసుపత్రి రోజులు",
    isolation: "ఐసోలేషన్ అవసరం",
    recommend: "చేరికను సిఫార్సు చేయండి",
    admissionNotice: "ఇది ఆమోదిత IPD హ్యాండాఫ్ ద్వారా చేరిక సిఫార్సును పంపుతుంది. ఇన్‌పేషెంట్ చేరికను సృష్టించదు.",
    followup: "నిర్మిత ఫాలో-అప్ ప్రణాళిక",
    followupDate: "ఫాలో-అప్ తేదీ",
    instructions: "సూచనలు",
    warningSigns: "హెచ్చరిక లక్షణాలు",
    existingText: "ఇప్పటికే ఉన్న ఉచిత ఫాలో-అప్ వచనం",
    savePlan: "ఫాలో-అప్ ప్రణాళికను సేవ్ చేయండి",
    certificates: "వైద్య ధృవపత్రాలు",
    noCertificates: "ఈ ఎన్‌కౌంటర్‌కు ధృవపత్రాలు లేవు.",
    certificateType: "ధృవపత్ర రకం",
    validFrom: "నుండి చెల్లుతుంది",
    validTo: "వరకు చెల్లుతుంది (ఐచ్ఛికం)",
    restDays: "విశ్రాంతి రోజులు (ఐచ్ఛికం)",
    fitness: "ఆరోగ్య స్థితి (వర్తిస్తే)",
    remarks: "చికిత్సా వ్యాఖ్యలు",
    issue: "ధృవపత్రం జారీ చేయండి",
    download: "PDF డౌన్‌లోడ్ చేయండి",
    summary: "సంప్రదింపు సారాంశం",
    summaryPdf: "సంప్రదింపు సారాంశ PDF డౌన్‌లోడ్ చేయండి",
    status: "స్థితి",
    saved: "విజయవంతంగా సేవ్ చేయబడింది.",
    submitted: "విజయవంతంగా సమర్పించబడింది.",
    pdfReady: "PDF డౌన్‌లోడ్ చేయబడింది.",
    notEditable: "ఈ ఎన్‌కౌంటర్ పూర్తయింది; కొత్త చికిత్సా చర్యలు నిలిపివేయబడ్డాయి.",
    encounter: "ఎన్‌కౌంటర్",
  },
} as const;

function localDateString() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function errorMessage(error: unknown): string {
  if (error && typeof error === "object" && "error" in error) {
    return (error as { error?: { message?: string } }).error?.message || "The request could not be completed.";
  }
  return error instanceof Error ? error.message : "The request could not be completed.";
}

function savePdf(blob: Blob, filename: string) {
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 0);
}

function Input({ label, value, onChange, required = false, type = "text", maxLength }: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
  type?: string;
  maxLength?: number;
}) {
  const id = `opd-${label.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
  return <FormField id={id} label={label} required={required}><input id={id} type={type} value={value} onChange={(event) => onChange(event.target.value)} required={required} maxLength={maxLength} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink" /></FormField>;
}

function Textarea({ label, value, onChange, required = false, maxLength }: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
  maxLength?: number;
}) {
  const id = `opd-${label.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
  return <FormField id={id} label={label} required={required}><textarea id={id} value={value} onChange={(event) => onChange(event.target.value)} required={required} maxLength={maxLength} rows={3} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink" /></FormField>;
}

function Select({ label, value, onChange, children, required = false }: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  children: ReactNode;
  required?: boolean;
}) {
  const id = `opd-${label.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
  return <FormField id={id} label={label} required={required}><select id={id} value={value} onChange={(event) => onChange(event.target.value)} required={required} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink">{children}</select></FormField>;
}

export function DoctorOpdActionsPanel({ encounter, language, onUpdated, showSummaryAction = true }: {
  encounter: OpdEncounterItem;
  language: PreferredLanguage;
  onUpdated?: () => void;
  showSummaryAction?: boolean;
}) {
  const t = TEXT[language === "te" ? "te" : "en"];
  const editable = encounter.status !== "completed";
  const inProgress = encounter.status === "in_progress";
  const [targets, setTargets] = useState<OpdReferralTargets>({ departments: [], doctors: [] });
  const [referrals, setReferrals] = useState<OpdReferral[]>([]);
  const [incoming, setIncoming] = useState<OpdReferral[]>([]);
  const [recommendations, setRecommendations] = useState<OpdAdmissionRecommendation[]>([]);
  const [certificates, setCertificates] = useState<OpdMedicalCertificate[]>([]);
  const [followUp, setFollowUp] = useState<OpdFollowUpPlan | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [referralType, setReferralType] = useState("internal_department");
  const [referralDepartment, setReferralDepartment] = useState("");
  const [admissionDepartment, setAdmissionDepartment] = useState("");
  const [targetDoctor, setTargetDoctor] = useState("");
  const [urgency, setUrgency] = useState("routine");
  const [referralReason, setReferralReason] = useState("");
  const [clinicalSummary, setClinicalSummary] = useState("");
  const [externalSpecialist, setExternalSpecialist] = useState("");
  const [externalFacility, setExternalFacility] = useState("");
  const [admissionType, setAdmissionType] = useState("elective");
  const [wardType, setWardType] = useState("general");
  const [diagnosis, setDiagnosis] = useState("");
  const [indication, setIndication] = useState("");
  const [stayDays, setStayDays] = useState("");
  const [isolation, setIsolation] = useState(false);
  const [followDate, setFollowDate] = useState(localDateString());
  const [followDepartment, setFollowDepartment] = useState("");
  const [followInstructions, setFollowInstructions] = useState("");
  const [warningSigns, setWarningSigns] = useState("");
  const [certificateType, setCertificateType] = useState("sick_leave");
  const [validFrom, setValidFrom] = useState(localDateString());
  const [validTo, setValidTo] = useState("");
  const [restDays, setRestDays] = useState("");
  const [fitnessStatus, setFitnessStatus] = useState("");
  const [clinicalRemarks, setClinicalRemarks] = useState("");
  const [ackNote, setAckNote] = useState("");
  const [cancelReason, setCancelReason] = useState<Record<string, string>>({});
  const idempotencyKeys = useRef<Record<string, { signature: string; key: string }>>({});

  const refresh = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    const settled = await Promise.allSettled([
      getOpdReferralTargetsApi(),
      listOpdEncounterReferralsApi(encounter.id),
      listOpdDoctorReferralsApi("incoming"),
      listOpdAdmissionRecommendationsApi(encounter.id),
      listOpdCertificatesApi(encounter.id),
      getOpdFollowUpPlanApi(encounter.id),
    ]);
    const failures: string[] = [];
    if (settled[0].status === "fulfilled") {
      const referralTargets = settled[0].value;
      setTargets(referralTargets);
      setReferralDepartment((current) => current || referralTargets.departments.find((department) => department.id === encounter.department_id)?.id || referralTargets.departments[0]?.id || "");
      setAdmissionDepartment((current) => current || encounter.department_id);
    } else failures.push(errorMessage(settled[0].reason));
    if (settled[1].status === "fulfilled") setReferrals(settled[1].value); else failures.push(errorMessage(settled[1].reason));
    if (settled[2].status === "fulfilled") setIncoming(settled[2].value); else failures.push(errorMessage(settled[2].reason));
    if (settled[3].status === "fulfilled") setRecommendations(settled[3].value); else failures.push(errorMessage(settled[3].reason));
    if (settled[4].status === "fulfilled") setCertificates(settled[4].value); else failures.push(errorMessage(settled[4].reason));
    if (settled[5].status === "fulfilled") {
      const plan = settled[5].value;
      setFollowUp(plan);
      if (plan) {
        setFollowDate(plan.follow_up_date);
        setFollowDepartment(plan.follow_up_department_id || "");
        setFollowInstructions(plan.instructions);
        setWarningSigns(plan.warning_signs);
      }
    } else failures.push(errorMessage(settled[5].reason));
    setLoadError(failures.length ? failures[0] : "");
    setLoading(false);
  }, [encounter.department_id, encounter.id]);

  useEffect(() => { void refresh(); }, [refresh]);

  async function perform(action: () => Promise<unknown>, successMessage: string) {
    setBusy(true);
    setActionError("");
    setNotice("");
    try {
      await action();
      setNotice(successMessage);
      await refresh();
      onUpdated?.();
    } catch (error) {
      setActionError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  function idempotencyKey(action: string, payload: unknown) {
    const signature = JSON.stringify(payload);
    const existing = idempotencyKeys.current[action];
    if (existing?.signature === signature) return existing.key;
    const key = crypto.randomUUID();
    idempotencyKeys.current[action] = { signature, key };
    return key;
  }

  async function submitReferral(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const internal = referralType !== "external";
    const payload = {
      referral_type: referralType as "internal_department" | "internal_doctor" | "external",
      ...(internal ? { target_department_id: referralDepartment, ...(referralType === "internal_doctor" ? { target_doctor_id: targetDoctor } : {}) } : {}),
      ...(!internal ? { external_specialist_name: externalSpecialist, external_facility_name: externalFacility } : {}),
      urgency: urgency as "routine" | "urgent" | "emergency",
      reason: referralReason.trim(),
      clinical_summary: clinicalSummary.trim(),
    };
    await perform(async () => {
      await createOpdReferralApi(encounter.id, payload, idempotencyKey("referral", payload));
      delete idempotencyKeys.current.referral;
      setReferralReason(""); setClinicalSummary(""); setExternalSpecialist(""); setExternalFacility(""); setTargetDoctor("");
    }, t.submitted);
  }

  async function submitAdmission(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const payload = {
      ...(admissionDepartment && admissionDepartment !== encounter.department_id ? { recommended_department_id: admissionDepartment } : {}),
      admission_type: admissionType as "elective" | "urgent" | "emergency" | "day_care",
      preferred_ward_type: wardType as "general" | "semi_private" | "private" | "icu" | "isolation" | "maternity",
      provisional_diagnosis: diagnosis.trim(), clinical_indication: indication.trim(),
      ...(stayDays ? { estimated_length_of_stay_days: Number(stayDays) } : {}), isolation_required: isolation,
    };
    await perform(async () => {
      await createOpdAdmissionRecommendationApi(encounter.id, payload, idempotencyKey("admission", payload));
      delete idempotencyKeys.current.admission;
      setDiagnosis(""); setIndication(""); setStayDays(""); setIsolation(false);
    }, t.submitted);
  }

  async function submitFollowUp(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await perform(async () => {
      const plan = await saveOpdFollowUpPlanApi(encounter.id, {
        follow_up_date: followDate,
        ...(followDepartment ? { follow_up_department_id: followDepartment } : {}),
        instructions: followInstructions.trim(), warning_signs: warningSigns.trim(),
      });
      setFollowUp(plan);
    }, t.saved);
  }

  async function submitCertificate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const payload = {
      certificate_type: certificateType as "sick_leave" | "fitness" | "attendance" | "medical_unfitness",
      valid_from: validFrom, ...(validTo ? { valid_to: validTo } : {}),
      ...(restDays ? { rest_days: Number(restDays) } : {}),
      ...(fitnessStatus ? { fitness_status: fitnessStatus.trim() } : {}), clinical_remarks: clinicalRemarks.trim(),
    };
    await perform(async () => {
      await createOpdCertificateApi(encounter.id, payload, idempotencyKey("certificate", payload));
      delete idempotencyKeys.current.certificate;
      setClinicalRemarks(""); setValidTo(""); setRestDays(""); setFitnessStatus("");
    }, t.submitted);
  }

  async function downloadSummary() {
    await perform(async () => savePdf(await downloadOpdConsultationSummaryApi(encounter.id), `${encounter.encounter_number}-summary.pdf`), t.pdfReady);
  }

  async function downloadCertificate(cert: OpdMedicalCertificate) {
    await perform(async () => savePdf(await downloadOpdCertificatePdfApi(cert.id), `${cert.certificate_number}.pdf`), t.pdfReady);
  }

  const internalDoctors = targets.doctors.filter((doctor) => doctor.department_id === referralDepartment);
  const activeAdmission = recommendations.find((item) => ["recommended", "ipd_acknowledged", "admitted"].includes(item.status));

  return (
    <div className="space-y-4" aria-label={t.title}>
      <Card className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold text-ink">{t.title}</h2>
          <p className="text-xs text-muted">{t.encounter}: {encounter.encounter_number} · {encounter.patient_name} · {encounter.uhid}</p>
        </div>
        <Button type="button" variant="secondary" onClick={() => void refresh()} disabled={loading || busy}><RefreshCw className="mr-2 h-4 w-4" aria-hidden="true" />{t.refresh}</Button>
      </Card>
      {loading && <LoadingState message={t.loading} />}
      {loadError && <ErrorState message={loadError} onRetry={() => void refresh()} />}
      {actionError && <ErrorState message={actionError} />}
      {notice && <p role="status" className="rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-2 text-sm text-emerald-900">{notice}</p>}
      {!editable && <p className="rounded-lg border border-line px-3 py-2 text-sm text-muted">{t.notEditable}</p>}

      <div className="grid gap-4 xl:grid-cols-2">
        <Card className="space-y-4">
          <h3 className="font-semibold text-ink">{t.referral}</h3>
          <div className="space-y-3">
            {loading ? <p className="text-sm text-muted">{t.loading}</p> : referrals.length === 0 ? <p className="text-sm text-muted">{t.noReferrals}</p> : referrals.map((item) => (
              <div key={item.id} className="rounded-lg border border-line p-3 text-sm">
                <div className="flex flex-wrap justify-between gap-2"><strong>{item.referral_number}</strong><span>{item.status}</span></div>
                <p className="mt-1">{item.target_doctor_name || item.target_department_name || item.external_specialist_name || item.external_facility_name}</p>
                <p className="text-muted">{item.reason}</p>
                {item.status === "active" && item.referring_doctor_id === encounter.doctor_id && <div className="mt-2 flex flex-wrap gap-2">
                  <input aria-label={`${t.cancelReason} ${item.referral_number}`} value={cancelReason[`ref-${item.id}`] || ""} onChange={(e) => setCancelReason((current) => ({ ...current, [`ref-${item.id}`]: e.target.value }))} required maxLength={300} placeholder={t.cancelReason} className="min-w-40 flex-1 rounded border border-line bg-canvas px-2 py-1" />
                  <Button type="button" variant="secondary" disabled={busy || !cancelReason[`ref-${item.id}`]?.trim()} onClick={() => void perform(() => cancelOpdReferralApi(item.id, cancelReason[`ref-${item.id}`].trim()), t.saved)}>{t.cancel}</Button>
                </div>}
              </div>
            ))}
          </div>
          {inProgress && <form onSubmit={(event) => void submitReferral(event)} className="space-y-3 border-t border-line pt-4">
            <Select label={t.type} value={referralType} onChange={(value) => setReferralType(value)}><option value="internal_department">{t.internalDept}</option><option value="internal_doctor">{t.internalDoctor}</option><option value="external">{t.external}</option></Select>
            {referralType === "external" ? <div className="grid gap-3 sm:grid-cols-2"><Input label={t.specialist} value={externalSpecialist} onChange={setExternalSpecialist} required={!externalFacility.trim()} maxLength={160} /><Input label={t.facility} value={externalFacility} onChange={setExternalFacility} required={!externalSpecialist.trim()} maxLength={200} /></div> : <>
              <Select label={t.department} required value={referralDepartment} onChange={(value) => { setReferralDepartment(value); setTargetDoctor(""); }}><option value="">—</option>{targets.departments.map((department) => <option key={department.id} value={department.id}>{department.name}</option>)}</Select>
              {referralType === "internal_doctor" && <Select label={t.doctor} required value={targetDoctor} onChange={setTargetDoctor}><option value="">—</option>{internalDoctors.map((doctor) => <option key={doctor.id} value={doctor.id}>{doctor.display_name}{doctor.specialization_name ? ` · ${doctor.specialization_name}` : ""}</option>)}</Select>}
            </>}
            <Select label={t.urgency} value={urgency} onChange={setUrgency}><option value="routine">Routine</option><option value="urgent">Urgent</option><option value="emergency">Emergency</option></Select>
            <Textarea label={t.reason} value={referralReason} onChange={setReferralReason} required maxLength={500} />
            <Textarea label={t.clinicalSummary} value={clinicalSummary} onChange={setClinicalSummary} maxLength={4000} />
            <Button type="submit" disabled={busy || (referralType !== "external" && !referralDepartment) || (referralType === "internal_doctor" && !targetDoctor)}>{busy ? t.loading : t.createReferral}</Button>
          </form>}
          {encounter.status === "draft" && <p className="text-xs text-muted">Start the consultation to create a referral.</p>}
        </Card>

        <Card className="space-y-4">
          <h3 className="font-semibold text-ink">{t.incoming}</h3>
          {loading ? <p className="text-sm text-muted">{t.loading}</p> : incoming.length === 0 ? <p className="text-sm text-muted">{t.noIncoming}</p> : incoming.map((item) => (
            <div key={item.id} className="rounded-lg border border-line p-3 text-sm">
              <div className="flex flex-wrap justify-between gap-2"><strong>{item.referral_number} · {item.patient_name} ({item.uhid})</strong><span>{item.status}</span></div>
              <p className="text-muted">{item.reason}</p><p className="text-xs text-muted">{t.encounter}: {item.encounter_number}</p>
              {item.status === "active" && <Button type="button" className="mt-2" disabled={busy} onClick={() => void perform(() => acknowledgeOpdReferralApi(item.id, "accepted", ackNote), t.saved)}>{t.acknowledge}</Button>}
              {item.status === "accepted" && <Button type="button" className="mt-2" disabled={busy} onClick={() => void perform(() => acknowledgeOpdReferralApi(item.id, "completed", ackNote), t.saved)}>{t.completeReferral}</Button>}
            </div>
          ))}
          {incoming.length > 0 && <Input label={t.acknowledgementNote} value={ackNote} onChange={setAckNote} maxLength={300} />}
        </Card>

        <Card className="space-y-4">
          <h3 className="font-semibold text-ink">{t.admission}</h3>
          <p className="text-xs text-muted">{t.admissionNotice}</p>
          {loading ? <p className="text-sm text-muted">{t.loading}</p> : recommendations.length === 0 ? <p className="text-sm text-muted">{t.noAdmission}</p> : recommendations.map((item) => <div key={item.id} className="rounded-lg border border-line p-3 text-sm">
            <div className="flex justify-between gap-2"><strong>{item.recommendation_number}</strong><span>{item.status}</span></div><p>{item.provisional_diagnosis} · {item.recommended_department_name}</p><p className="text-muted">{item.clinical_indication}</p>
            {item.status === "recommended" && <div className="mt-2 flex flex-wrap gap-2"><input aria-label={`${t.cancelReason} ${item.recommendation_number}`} value={cancelReason[`adm-${item.id}`] || ""} onChange={(e) => setCancelReason((current) => ({ ...current, [`adm-${item.id}`]: e.target.value }))} required maxLength={300} placeholder={t.cancelReason} className="min-w-40 flex-1 rounded border border-line bg-canvas px-2 py-1"/><Button type="button" variant="secondary" disabled={busy || !cancelReason[`adm-${item.id}`]?.trim()} onClick={() => void perform(() => cancelOpdAdmissionRecommendationApi(item.id, cancelReason[`adm-${item.id}`].trim()), t.saved)}>{t.cancel}</Button></div>}
          </div>)}
          {inProgress && !activeAdmission && <form onSubmit={(event) => void submitAdmission(event)} className="space-y-3 border-t border-line pt-4">
            <Select label={t.department} value={admissionDepartment || encounter.department_id} onChange={setAdmissionDepartment}><option value={encounter.department_id}>{encounter.department_name} (current)</option>{targets.departments.filter((d) => d.id !== encounter.department_id).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</Select>
            <div className="grid gap-3 sm:grid-cols-2"><Select label={t.admissionType} value={admissionType} onChange={setAdmissionType}><option value="elective">Elective</option><option value="urgent">Urgent</option><option value="emergency">Emergency</option><option value="day_care">Day care</option></Select><Select label={t.ward} value={wardType} onChange={setWardType}><option value="general">General</option><option value="semi_private">Semi-private</option><option value="private">Private</option><option value="icu">ICU / HDU</option><option value="isolation">Isolation</option><option value="maternity">Maternity</option></Select></div>
            <Input label={t.diagnosis} value={diagnosis} onChange={setDiagnosis} required maxLength={300}/><Textarea label={t.indication} value={indication} onChange={setIndication} required maxLength={4000}/>
            <Input label={t.stay} value={stayDays} onChange={setStayDays} type="number" maxLength={3}/>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={isolation} onChange={(e) => setIsolation(e.target.checked)}/>{t.isolation}</label>
            <Button type="submit" disabled={busy}>{t.recommend}</Button>
          </form>}
        </Card>

        <Card className="space-y-4">
          <h3 className="font-semibold text-ink">{t.followup}</h3>
          {followUp && <div className="rounded-lg border border-line p-3 text-sm"><strong>{followUp.follow_up_date} · {followUp.follow_up_department_name || encounter.department_name}</strong><p>{followUp.instructions}</p>{followUp.warning_signs && <p className="text-muted">{t.warningSigns}: {followUp.warning_signs}</p>}<span className="text-xs text-muted">{followUp.status}</span></div>}
          {encounter.follow_up && <div className="rounded-lg bg-surface p-3"><p className="text-xs font-medium text-muted">{t.existingText}</p><p className="whitespace-pre-wrap text-sm text-ink">{encounter.follow_up}</p></div>}
          {editable && <form onSubmit={(event) => void submitFollowUp(event)} className="space-y-3">
            <Input label={t.followupDate} value={followDate} onChange={setFollowDate} type="date" required/>
            <Select label={t.department} value={followDepartment || encounter.department_id} onChange={setFollowDepartment}><option value={encounter.department_id}>{encounter.department_name} (current)</option>{targets.departments.filter((d) => d.id !== encounter.department_id).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</Select>
            <Textarea label={t.instructions} value={followInstructions} onChange={setFollowInstructions} required maxLength={4000}/><Textarea label={t.warningSigns} value={warningSigns} onChange={setWarningSigns} maxLength={2000}/>
            <Button type="submit" disabled={busy}>{t.savePlan}</Button>
          </form>}
        </Card>

        <Card className="space-y-4">
          <h3 className="font-semibold text-ink">{t.certificates}</h3>
          {loading ? <p className="text-sm text-muted">{t.loading}</p> : certificates.length === 0 ? <p className="text-sm text-muted">{t.noCertificates}</p> : certificates.map((cert) => <div key={cert.id} className="rounded-lg border border-line p-3 text-sm">
            <div className="flex flex-wrap justify-between gap-2"><strong>{cert.certificate_number}</strong><span>{cert.status}</span></div><p>{cert.certificate_type.replace(/_/g, " ")} · {cert.valid_from}{cert.valid_to ? ` — ${cert.valid_to}` : ""}</p><p className="text-muted">{cert.clinical_remarks}</p>
            {cert.status === "issued" && <div className="mt-2 flex flex-wrap gap-2"><Button type="button" variant="secondary" disabled={busy} onClick={() => void downloadCertificate(cert)}><Download className="mr-1 h-4 w-4"/>{t.download}</Button><input aria-label={`${t.cancelReason} ${cert.certificate_number}`} value={cancelReason[`cert-${cert.id}`] || ""} onChange={(e) => setCancelReason((current) => ({ ...current, [`cert-${cert.id}`]: e.target.value }))} required maxLength={300} placeholder={t.cancelReason} className="min-w-40 flex-1 rounded border border-line bg-canvas px-2 py-1"/><Button type="button" variant="secondary" disabled={busy || !cancelReason[`cert-${cert.id}`]?.trim()} onClick={() => void perform(() => cancelOpdCertificateApi(cert.id, cancelReason[`cert-${cert.id}`].trim()), t.saved)}>{t.cancel}</Button></div>}
          </div>)}
          {inProgress && <form onSubmit={(event) => void submitCertificate(event)} className="space-y-3 border-t border-line pt-4">
            <Select label={t.certificateType} value={certificateType} onChange={setCertificateType}><option value="sick_leave">Medical / sick leave</option><option value="fitness">Medical fitness</option><option value="attendance">OPD attendance</option><option value="medical_unfitness">Medical unfitness / rest</option></Select>
            <div className="grid gap-3 sm:grid-cols-2"><Input label={t.validFrom} value={validFrom} onChange={setValidFrom} type="date" required/><Input label={t.validTo} value={validTo} onChange={setValidTo} type="date"/></div>
            <div className="grid gap-3 sm:grid-cols-2"><Input label={t.restDays} value={restDays} onChange={setRestDays} type="number"/><Input label={t.fitness} value={fitnessStatus} onChange={setFitnessStatus} maxLength={160}/></div>
            <Textarea label={t.remarks} value={clinicalRemarks} onChange={setClinicalRemarks} required maxLength={4000}/>
            <Button type="submit" disabled={busy}>{t.issue}</Button>
          </form>}
        </Card>

        {showSummaryAction && (
          <Card className="space-y-3">
            <h3 className="font-semibold text-ink">{t.summary}</h3>
            <p className="text-sm text-muted">The existing OPD summary PDF endpoint applies encounter authorization and records downloads in the audit trail.</p>
            <Button type="button" variant="secondary" onClick={() => void downloadSummary()} disabled={busy}><Download className="mr-2 h-4 w-4" aria-hidden="true"/>{t.summaryPdf}</Button>
          </Card>
        )}
      </div>

      {isMockMode ? <ErrorState message="Laboratory orders require the live backend API; mock mode is disabled for clinical ordering." /> : <DoctorLabOrderPanel patientId={encounter.patient_id} encounterId={encounter.id} orderingDepartmentId={encounter.department_id} language={language} disabled={!editable}/>}
    </div>
  );
}
