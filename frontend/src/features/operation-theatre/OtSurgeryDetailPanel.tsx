import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import type { EffectivePermission } from "@/features/modules/moduleRegistry";
import {
  cancelOtSurgery,
  completeOtSurgery,
  consumeOtConsumable,
  createOtOperativeNote,
  dischargeOtRecovery,
  extractOtErrorMessage,
  fetchOtAnaesthesiaRecord,
  fetchOtOperativeNote,
  fetchOtPostopRecovery,
  fetchOtPreopAssessment,
  fetchOtSafetyChecklist,
  fetchOtSurgeryDetail,
  postOtCharge,
  reassignOtSurgery,
  recordOtAnaesthesia,
  recordOtPreopAssessment,
  recordOtRecovery,
  rescheduleOtSurgery,
  startOtSurgery,
  tryFetchPatientConsentsLookup,
  updateOtSafetyChecklist,
  verifyOtConsent,
  verifyOtSterileBatch,
} from "./api";
import { useAttemptIdempotency } from "./idempotency";
import type {
  LinkedOptionItem,
  OtAnaesthesiaRecord,
  OtOperativeNoteRecord,
  OtPostopRecoveryRecord,
  OtPreopAssessmentRecord,
  OtRoomRecord,
  OtSafetyChecklistRecord,
  OtSurgeryDetailRecord,
} from "./types";

type DetailSection = "overview" | "gates" | "intraop" | "recovery";

function hasPerm(
  perms: readonly EffectivePermission[],
  resource: string,
  action: string,
): boolean {
  return perms.some(
    (p) => p.module_code === "FR-OT" && p.resource_code === resource && p.action === action,
  );
}

function parseJsonObjectInput(raw: string, label: string): Record<string, unknown> {
  const trimmed = raw.trim();
  if (!trimmed) return {};
  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    throw new Error(`${label} must be valid JSON object syntax.`);
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error(`${label} must be a JSON object.`);
  }
  return parsed as Record<string, unknown>;
}

function parseJsonArrayInput(raw: string, label: string): Array<Record<string, unknown>> {
  const trimmed = raw.trim();
  if (!trimmed) return [];
  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    throw new Error(`${label} must be valid JSON array syntax.`);
  }
  if (!Array.isArray(parsed)) {
    throw new Error(`${label} must be a JSON array.`);
  }
  return parsed as Array<Record<string, unknown>>;
}

export function OtSurgeryDetailPanel({
  surgeryId,
  effectivePermissions,
  rooms,
  doctors,
  doctorLookupUnavailable,
  onClose,
  onUpdated,
}: {
  surgeryId: string;
  effectivePermissions: readonly EffectivePermission[];
  rooms: OtRoomRecord[];
  doctors: LinkedOptionItem[];
  doctorLookupUnavailable: boolean;
  onClose: () => void;
  onUpdated: () => void;
}) {
  const [section, setSection] = useState<DetailSection>("overview");
  const [detail, setDetail] = useState<OtSurgeryDetailRecord | null>(null);
  const [preop, setPreop] = useState<OtPreopAssessmentRecord | null>(null);
  const [checklist, setChecklist] = useState<OtSafetyChecklistRecord | null>(null);
  const [anaesthesia, setAnaesthesia] = useState<OtAnaesthesiaRecord | null>(null);
  const [operativeNote, setOperativeNote] = useState<OtOperativeNoteRecord | null>(null);
  const [recovery, setRecovery] = useState<OtPostopRecoveryRecord | null>(null);
  const [subErrors, setSubErrors] = useState<Record<string, string>>({});

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [actionBusy, setActionBusy] = useState(false);
  const [actionStatus, setActionStatus] = useState("");
  const [actionError, setActionError] = useState("");

  const [consentOptions, setConsentOptions] = useState<LinkedOptionItem[]>([]);
  const [consentLookupUnavailable, setConsentLookupUnavailable] = useState(false);
  const [consentLookupError, setConsentLookupError] = useState<string | null>(null);

  const { getKey, resetKey } = useAttemptIdempotency();

  const canUpdateSurgery = hasPerm(effectivePermissions, "surgery", "update");
  const canCancelSurgery = hasPerm(effectivePermissions, "surgery", "cancel");
  const canApproveConsent = hasPerm(effectivePermissions, "consent", "approve");
  const canViewPreop = hasPerm(effectivePermissions, "preop", "view");
  const canCreatePreop = hasPerm(effectivePermissions, "preop", "create");
  const canVerifySterile = hasPerm(effectivePermissions, "sterile_batch", "approve");
  const canViewChecklist = hasPerm(effectivePermissions, "checklist", "view");
  const canUpdateChecklist = hasPerm(effectivePermissions, "checklist", "update");
  const canViewAnaesthesia = hasPerm(effectivePermissions, "anaesthesia", "view");
  const canCreateAnaesthesia = hasPerm(effectivePermissions, "anaesthesia", "create");
  const canViewOpNote = hasPerm(effectivePermissions, "operative_note", "view");
  const canCreateOpNote = hasPerm(effectivePermissions, "operative_note", "create");
  const canConsume = hasPerm(effectivePermissions, "consumable", "create");
  const canCharge = hasPerm(effectivePermissions, "charge", "create");
  const canViewRecovery = hasPerm(effectivePermissions, "recovery", "view");
  const canUpdateRecovery = hasPerm(effectivePermissions, "recovery", "update");
  const canReleaseRecovery = hasPerm(effectivePermissions, "recovery", "release");

  // Form states
  const [reschedRoomId, setReschedRoomId] = useState("");
  const [reschedStart, setReschedStart] = useState("");
  const [reschedEnd, setReschedEnd] = useState("");
  const [reschedReason, setReschedReason] = useState("");

  const [reassignSurgeonId, setReassignSurgeonId] = useState("");
  const [reassignAnaId, setReassignAnaId] = useState("");
  const [clearAnaesthetist, setClearAnaesthetist] = useState(false);
  const [reassignReason, setReassignReason] = useState("");

  const [cancelReason, setCancelReason] = useState("");

  const [consentId, setConsentId] = useState("");
  const [consentType, setConsentType] = useState("surgical_procedure");

  const [asaClass, setAsaClass] = useState("asa_i");
  const [isEmergencyAsa, setIsEmergencyAsa] = useState(false);
  const [npoConfirmed, setNpoConfirmed] = useState(false);
  const [npoHours, setNpoHours] = useState("8");
  const [airwayAssessment, setAirwayAssessment] = useState("");
  const [allergyConfirmed, setAllergyConfirmed] = useState(false);
  const [baselineVitalsJson, setBaselineVitalsJson] = useState("{}");
  const [fitnessStatus, setFitnessStatus] = useState("fit");
  const [preopNotes, setPreopNotes] = useState("");

  const [cssdBatch, setCssdBatch] = useState("");
  const [cssdPack, setCssdPack] = useState("");

  const [whoPhase, setWhoPhase] = useState<"sign_in" | "time_out" | "sign_out">("sign_in");
  const [siIdentity, setSiIdentity] = useState(false);
  const [siConsent, setSiConsent] = useState(false);
  const [siAllergy, setSiAllergy] = useState(false);
  const [siAnaesth, setSiAnaesth] = useState(false);
  const [toTeam, setToTeam] = useState(false);
  const [toSite, setToSite] = useState(false);
  const [toAntibiotic, setToAntibiotic] = useState(false);
  const [toEvents, setToEvents] = useState(false);
  const [toSterileId, setToSterileId] = useState("");
  const [soProc, setSoProc] = useState(false);
  const [soCounts, setSoCounts] = useState(false);
  const [soSpecimens, setSoSpecimens] = useState(false);
  const [soEquipNotes, setSoEquipNotes] = useState("");
  const [whoNotes, setWhoNotes] = useState("");

  const [anaType, setAnaType] = useState("general");
  const [anaInduction, setAnaInduction] = useState("");
  const [anaEmergence, setAnaEmergence] = useState("");
  const [anaAirway, setAnaAirway] = useState("");
  const [anaSummary, setAnaSummary] = useState("");
  const [anaMedsJson, setAnaMedsJson] = useState("[]");
  const [anaFluids, setAnaFluids] = useState("");
  const [anaEbl, setAnaEbl] = useState("");
  const [anaComplications, setAnaComplications] = useState("");

  const [opPostopDx, setOpPostopDx] = useState("");
  const [opProcPerformed, setOpProcPerformed] = useState("");
  const [opFindings, setOpFindings] = useState("");
  const [opImplants, setOpImplants] = useState("");
  const [opSpecimens, setOpSpecimens] = useState("");
  const [opBloodLoss, setOpBloodLoss] = useState("");
  const [opComplications, setOpComplications] = useState("");
  const [opOrders, setOpOrders] = useState("");

  const [conItemCode, setConItemCode] = useState("");
  const [conLotNumber, setConLotNumber] = useState("");
  const [conQuantity, setConQuantity] = useState("1.000");
  const [conServiceCode, setConServiceCode] = useState("");
  const [conDescription, setConDescription] = useState("");

  const [chgServiceCode, setChgServiceCode] = useState("");
  const [chgKey, setChgKey] = useState("");
  const [chgQty, setChgQty] = useState("1.000");
  const [chgDescription, setChgDescription] = useState("");

  const [completeServiceCode, setCompleteServiceCode] = useState("");
  const [completeNotes, setCompleteNotes] = useState("");

  const [pacuAldrete, setPacuAldrete] = useState("");
  const [pacuPain, setPacuPain] = useState("");
  const [pacuVitalsJson, setPacuVitalsJson] = useState("{}");
  const [pacuBleeding, setPacuBleeding] = useState(false);
  const [pacuNv, setPacuNv] = useState(false);
  const [pacuNotes, setPacuNotes] = useState("");

  const [dischDisposition, setDischDisposition] = useState<"ward_return" | "day_care_discharge">(
    "ward_return",
  );
  const [dischAldrete, setDischAldrete] = useState("");
  const [dischNotes, setDischNotes] = useState("");

  const loadAllDetail = useCallback(async () => {
    setLoading(true);
    setError("");
    setSubErrors({});
    try {
      const mainDetail = await fetchOtSurgeryDetail(surgeryId);
      setDetail(mainDetail);

      const nextSubErrors: Record<string, string> = {};
      const tasks: Promise<void>[] = [];

      if (canViewPreop) {
        tasks.push(
          fetchOtPreopAssessment(surgeryId)
            .then((d) => setPreop(d ?? mainDetail.preop_assessment ?? null))
            .catch((e) => {
              nextSubErrors.preop = extractOtErrorMessage(e);
              setPreop(mainDetail.preop_assessment ?? null);
            }),
        );
      } else {
        setPreop(mainDetail.preop_assessment ?? null);
      }

      if (canViewChecklist) {
        tasks.push(
          fetchOtSafetyChecklist(surgeryId)
            .then((d) => setChecklist(d ?? mainDetail.safety_checklist ?? null))
            .catch((e) => {
              nextSubErrors.checklist = extractOtErrorMessage(e);
              setChecklist(mainDetail.safety_checklist ?? null);
            }),
        );
      } else {
        setChecklist(mainDetail.safety_checklist ?? null);
      }

      if (canViewAnaesthesia) {
        tasks.push(
          fetchOtAnaesthesiaRecord(surgeryId)
            .then((d) => setAnaesthesia(d ?? mainDetail.anaesthesia_record ?? null))
            .catch((e) => {
              nextSubErrors.anaesthesia = extractOtErrorMessage(e);
              setAnaesthesia(mainDetail.anaesthesia_record ?? null);
            }),
        );
      } else {
        setAnaesthesia(mainDetail.anaesthesia_record ?? null);
      }

      if (canViewOpNote) {
        tasks.push(
          fetchOtOperativeNote(surgeryId)
            .then((d) => setOperativeNote(d ?? mainDetail.operative_note ?? null))
            .catch((e) => {
              nextSubErrors.operativeNote = extractOtErrorMessage(e);
              setOperativeNote(mainDetail.operative_note ?? null);
            }),
        );
      } else {
        setOperativeNote(mainDetail.operative_note ?? null);
      }

      if (canViewRecovery) {
        tasks.push(
          fetchOtPostopRecovery(surgeryId)
            .then((d) => setRecovery(d ?? mainDetail.postop_recovery ?? null))
            .catch((e) => {
              nextSubErrors.recovery = extractOtErrorMessage(e);
              setRecovery(mainDetail.postop_recovery ?? null);
            }),
        );
      } else {
        setRecovery(mainDetail.postop_recovery ?? null);
      }

      await Promise.all(tasks);
      setSubErrors(nextSubErrors);

      if (canApproveConsent && mainDetail.patient) {
        void tryFetchPatientConsentsLookup(mainDetail.patient).then((res) => {
          setConsentOptions(res.items);
          setConsentLookupUnavailable(res.unavailable);
          setConsentLookupError(res.errorMessage);
        });
      }
    } catch (err) {
      setDetail(null);
      setError(extractOtErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [
    canApproveConsent,
    canViewAnaesthesia,
    canViewChecklist,
    canViewOpNote,
    canViewPreop,
    canViewRecovery,
    surgeryId,
  ]);

  useEffect(() => {
    void loadAllDetail();
  }, [loadAllDetail]);

  async function runAction(
    fn: () => Promise<unknown>,
    successText: string,
    idempScope?: string,
  ) {
    setActionBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      await fn();
      if (idempScope) resetKey(idempScope);
      setActionStatus(successText);
      await loadAllDetail();
      onUpdated();
    } catch (err) {
      setActionError(extractOtErrorMessage(err));
    } finally {
      setActionBusy(false);
    }
  }

  async function handleReschedule(e: FormEvent) {
    e.preventDefault();
    if (!reschedStart || !reschedEnd || new Date(reschedEnd) <= new Date(reschedStart)) {
      setActionError("New end time must be after new start time.");
      return;
    }
    const payload: Record<string, unknown> = {
      scheduled_start_at: reschedStart,
      scheduled_end_at: reschedEnd,
      reason: reschedReason.trim(),
    };
    if (reschedRoomId) payload.ot_room_id = reschedRoomId;
    const key = getKey(`resched:${surgeryId}`, payload);
    await runAction(
      () => rescheduleOtSurgery(surgeryId, payload, key),
      "Surgery rescheduled.",
      `resched:${surgeryId}`,
    );
  }

  async function handleReassign(e: FormEvent) {
    e.preventDefault();
    const payload: Record<string, unknown> = {
      reason: reassignReason.trim(),
    };
    if (reassignSurgeonId.trim()) payload.primary_surgeon_id = reassignSurgeonId.trim();
    if (clearAnaesthetist) payload.anaesthetist_id = null;
    else if (reassignAnaId.trim()) payload.anaesthetist_id = reassignAnaId.trim();

    if (!("primary_surgeon_id" in payload) && !("anaesthetist_id" in payload)) {
      setActionError("Specify a surgeon or anaesthetist change before reassigning.");
      return;
    }
    const key = getKey(`reassign:${surgeryId}`, payload);
    await runAction(
      () => reassignOtSurgery(surgeryId, payload, key),
      "Surgical team assignment updated.",
      `reassign:${surgeryId}`,
    );
  }

  async function handleCancel(e: FormEvent) {
    e.preventDefault();
    if (!cancelReason.trim()) {
      setActionError("Cancellation reason is required.");
      return;
    }
    const payload = { reason: cancelReason.trim() };
    const key = getKey(`cancel:${surgeryId}`, payload);
    await runAction(
      () => cancelOtSurgery(surgeryId, cancelReason.trim(), key),
      "Surgery cancelled and slot released.",
      `cancel:${surgeryId}`,
    );
  }

  async function handleVerifyConsent(e: FormEvent) {
    e.preventDefault();
    const payload: Record<string, unknown> = consentId.trim()
      ? { consent_id: consentId.trim() }
      : { consent_type: consentType.trim() || "surgical_procedure" };
    await runAction(
      () => verifyOtConsent(surgeryId, payload),
      "Surgical consent verified against PatientConsent ledger.",
    );
  }

  async function handlePreop(e: FormEvent) {
    e.preventDefault();
    let baselineVitals: Record<string, unknown> = {};
    try {
      baselineVitals = parseJsonObjectInput(baselineVitalsJson, "Baseline vitals");
    } catch (jsonErr) {
      setActionError(extractOtErrorMessage(jsonErr));
      return;
    }
    const payload: Record<string, unknown> = {
      asa_class: asaClass,
      is_emergency_asa: isEmergencyAsa,
      npo_status_confirmed: npoConfirmed,
      airway_assessment: airwayAssessment.trim(),
      allergy_review_confirmed: allergyConfirmed,
      baseline_vitals: baselineVitals,
      fitness_status: fitnessStatus,
      clinical_notes: preopNotes.trim(),
    };
    if (npoHours.trim()) payload.npo_hours = Number(npoHours);
    await runAction(
      () => recordOtPreopAssessment(surgeryId, payload),
      "Pre-operative assessment saved.",
    );
  }

  async function handleVerifyCssd(e: FormEvent) {
    e.preventDefault();
    if (!cssdBatch.trim() || !cssdPack.trim()) {
      setActionError("CSSD batch number and instrument pack code are required.");
      return;
    }
    await runAction(
      () =>
        verifyOtSterileBatch(surgeryId, {
          batch_number: cssdBatch.trim(),
          instrument_pack_code: cssdPack.trim(),
        }),
      "CSSD sterile batch verification submitted.",
    );
  }

  async function handleChecklist(e: FormEvent) {
    e.preventDefault();
    const payload: Record<string, unknown> = {
      phase: whoPhase,
      notes: whoNotes.trim(),
    };
    if (whoPhase === "sign_in") {
      payload.identity_site_confirmed = siIdentity;
      payload.consent_confirmed = siConsent;
      payload.allergy_airway_checked = siAllergy;
      payload.anaesthesia_safety_checked = siAnaesth;
    } else if (whoPhase === "time_out") {
      payload.team_introduced = toTeam;
      payload.procedure_site_confirmed = toSite;
      payload.antibiotic_prophylaxis_confirmed = toAntibiotic;
      payload.critical_events_reviewed = toEvents;
      if (toSterileId.trim()) payload.sterile_validation_id = toSterileId.trim();
    } else {
      payload.procedure_recorded = soProc;
      payload.counts_reconciled = soCounts;
      payload.specimens_labelled = soSpecimens;
      payload.equipment_issues_notes = soEquipNotes.trim();
    }
    await runAction(
      () => updateOtSafetyChecklist(surgeryId, payload),
      `WHO checklist phase '${whoPhase}' recorded.`,
    );
  }

  async function handleStartSurgery() {
    const key = getKey(`start:${surgeryId}`, { surgery_id: surgeryId, action: "start" });
    await runAction(
      () => startOtSurgery(surgeryId, key),
      "Surgery started — theatre room transitioned to IN USE.",
      `start:${surgeryId}`,
    );
  }

  async function handleAnaesthesia(e: FormEvent) {
    e.preventDefault();
    let meds: Array<Record<string, unknown>> = [];
    try {
      meds = parseJsonArrayInput(anaMedsJson, "Medications administered");
    } catch (jsonErr) {
      setActionError(extractOtErrorMessage(jsonErr));
      return;
    }
    const payload: Record<string, unknown> = {
      anaesthesia_type: anaType,
      airway_device: anaAirway.trim(),
      monitoring_summary: anaSummary.trim(),
      medications_administered: meds,
      complications: anaComplications.trim(),
    };
    if (anaInduction) payload.induction_at = anaInduction;
    if (anaEmergence) payload.emergence_at = anaEmergence;
    if (anaFluids.trim()) payload.iv_fluids_ml = Number(anaFluids);
    if (anaEbl.trim()) payload.estimated_blood_loss_ml = Number(anaEbl);
    await runAction(
      () => recordOtAnaesthesia(surgeryId, payload),
      "Anaesthesia record saved.",
    );
  }

  async function handleOpNote(e: FormEvent) {
    e.preventDefault();
    const payload: Record<string, unknown> = {
      postop_diagnosis: opPostopDx.trim(),
      procedure_performed: opProcPerformed.trim(),
      operative_findings: opFindings.trim(),
      implants_used: opImplants.trim(),
      specimens_collected: opSpecimens.trim(),
      complications: opComplications.trim(),
      postop_orders: opOrders.trim(),
    };
    if (opBloodLoss.trim()) payload.blood_loss_ml = Number(opBloodLoss);
    await runAction(
      () => createOtOperativeNote(surgeryId, payload),
      "Operative note finalized and synced to EMR / IPD.",
    );
  }

  async function handleConsumable(e: FormEvent) {
    e.preventDefault();
    const payload: Record<string, unknown> = {
      item_code: conItemCode.trim(),
      lot_number: conLotNumber.trim(),
      quantity: conQuantity.trim(),
      service_code: conServiceCode.trim(),
      description: conDescription.trim(),
    };
    const key = getKey(`consumable:${surgeryId}`, payload);
    await runAction(
      () => consumeOtConsumable(surgeryId, payload, key),
      "Consumable recorded against verified inventory contract.",
      `consumable:${surgeryId}`,
    );
  }

  async function handleCharge(e: FormEvent) {
    e.preventDefault();
    const payload = {
      service_code: chgServiceCode.trim(),
      charge_key: chgKey.trim(),
      quantity: chgQty.trim(),
      description: chgDescription.trim(),
    };
    const key = getKey(`charge:${surgeryId}`, payload);
    await runAction(
      () => postOtCharge(surgeryId, payload, key),
      "OT billing charge posted.",
      `charge:${surgeryId}`,
    );
  }

  async function handleComplete(e: FormEvent) {
    e.preventDefault();
    const payload = {
      service_code: completeServiceCode.trim(),
      notes: completeNotes.trim(),
    };
    const key = getKey(`complete:${surgeryId}`, payload);
    await runAction(
      () => completeOtSurgery(surgeryId, payload, key),
      "Procedure completed — moved to PACU and room marked cleaning_required.",
      `complete:${surgeryId}`,
    );
  }

  async function handleRecoverySave(e: FormEvent) {
    e.preventDefault();
    let vitals: Record<string, unknown> = {};
    try {
      vitals = parseJsonObjectInput(pacuVitalsJson, "PACU vital signs snapshot");
    } catch (jsonErr) {
      setActionError(extractOtErrorMessage(jsonErr));
      return;
    }
    const payload: Record<string, unknown> = {
      vital_signs_snapshot: vitals,
      bleeding_checked: pacuBleeding,
      nausea_vomiting_controlled: pacuNv,
      recovery_notes: pacuNotes.trim(),
    };
    if (pacuAldrete.trim()) payload.aldrete_score = Number(pacuAldrete);
    if (pacuPain.trim()) payload.pain_score = Number(pacuPain);
    await runAction(
      () => recordOtRecovery(surgeryId, payload),
      "PACU recovery observations updated.",
    );
  }

  async function handlePacuDischarge(e: FormEvent) {
    e.preventDefault();
    const payload: Record<string, unknown> = {
      disposition: dischDisposition,
      recovery_notes: dischNotes.trim(),
    };
    if (dischAldrete.trim()) payload.aldrete_score = Number(dischAldrete);
    await runAction(
      () => dischargeOtRecovery(surgeryId, payload),
      "Patient discharged from PACU.",
    );
  }

  if (loading) {
    return <LoadingState message="Loading surgery clinical record…" />;
  }
  if (error) {
    return <ErrorState message={error} onRetry={() => void loadAllDetail()} />;
  }
  if (!detail) {
    return (
      <EmptyState
        title="Surgery record unavailable"
        description="Select another surgery case from the worklist."
      />
    );
  }

  const verifiedBatches = detail.sterile_validations.filter(
    (v) => v.validation_status === "verified",
  );
  const canModifyScheduleState =
    detail.status === "scheduled" ||
    detail.status === "preop_ready" ||
    detail.status === "postponed";

  return (
    <Card className="space-y-4 border-teal-300">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line pb-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-bold">
              {detail.surgery_number} · {detail.procedure_name}
            </h3>
            <StatusBadge label={detail.status} tone={detail.status === "cancelled" ? "error" : detail.status === "completed" ? "ok" : "neutral"} />
            <StatusBadge label={detail.urgency} tone={detail.urgency === "emergency" ? "error" : "warn"} />
          </div>
          <p className="mt-1 text-sm text-muted">
            Patient: <strong>{detail.patient_name}</strong> ({detail.patient_uhid}) · Room:{" "}
            <strong>{detail.ot_room_code}</strong> ({detail.ot_room_name}) · Surgeon:{" "}
            <strong>{detail.primary_surgeon_name}</strong>
            {detail.anaesthetist_name ? ` · Anaesthetist: ${detail.anaesthetist_name}` : ""}
          </p>
        </div>
        <div className="flex gap-2">
          <Button type="button" variant="secondary" onClick={() => void loadAllDetail()}>
            Refresh detail
          </Button>
          <Button type="button" variant="secondary" onClick={onClose}>
            Back to list
          </Button>
        </div>
      </div>

      <nav className="flex flex-wrap gap-2" aria-label="Surgery workflow sections">
        {(
          [
            ["overview", "Overview & Team"],
            ["gates", "Consent, Pre-Op & WHO Gates"],
            ["intraop", "Intra-Op, Notes & Billing"],
            ["recovery", "PACU Recovery"],
          ] as Array<[DetailSection, string]>
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-current={section === key ? "page" : undefined}
            className={`rounded-full border px-3 py-1.5 text-sm font-medium transition-colors ${
              section === key
                ? "border-primary bg-primary text-primary-foreground shadow-sm"
                : "border-line text-ink hover:bg-canvas"
            }`}
            onClick={() => setSection(key)}
          >
            {label}
          </button>
        ))}
      </nav>

      {actionStatus && (
        <p role="status" className="text-sm text-emerald-700 font-medium">
          {actionStatus}
        </p>
      )}
      {actionError && (
        <p role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-900">
          {actionError}
        </p>
      )}

      {section === "overview" && (
        <div className="space-y-4">
          <div className="grid gap-3 md:grid-cols-2">
            <Card className="space-y-2 p-4">
              <h4 className="font-semibold">Case Summary</h4>
              <dl className="grid grid-cols-2 gap-y-1 text-sm">
                <dt className="text-muted">Patient UHID</dt>
                <dd>{detail.patient_uhid}</dd>
                <dt className="text-muted">Encounter ID</dt>
                <dd className="font-mono text-xs">{detail.encounter}</dd>
                <dt className="text-muted">Admission ID</dt>
                <dd className="font-mono text-xs">{detail.admission ?? "Day-care / OPD"}</dd>
                <dt className="text-muted">Pre-op diagnosis</dt>
                <dd>{detail.preop_diagnosis}</dd>
                <dt className="text-muted">Scheduled window</dt>
                <dd>
                  {new Date(detail.scheduled_start_at).toLocaleString()} –{" "}
                  {new Date(detail.scheduled_end_at).toLocaleString()}
                </dd>
                <dt className="text-muted">Actual theatre</dt>
                <dd>
                  {detail.actual_start_at
                    ? `${new Date(detail.actual_start_at).toLocaleString()}${
                        detail.actual_end_at
                          ? ` – ${new Date(detail.actual_end_at).toLocaleString()}`
                          : " (In progress)"
                      }`
                    : "Not started"}
                </dd>
                <dt className="text-muted">Safety gates</dt>
                <dd>
                  Consent: {detail.consent_verified ? "Yes" : "No"} · Pre-op:{" "}
                  {detail.preop_assessment_completed ? "Yes" : "No"} · CSSD:{" "}
                  {detail.cssd_sterile_verified ? "Yes" : "No"} · WHO:{" "}
                  {detail.who_checklist_completed ? "Yes" : "No"}
                </dd>
              </dl>
              {detail.cancellation_reason && (
                <p className="text-sm text-red-700">
                  Cancellation reason: {detail.cancellation_reason}
                </p>
              )}
            </Card>

            <Card className="space-y-2 p-4">
              <h4 className="font-semibold">Assigned Surgical Team</h4>
              {detail.team_members.length === 0 ? (
                <p className="text-sm text-muted">No team roster entries recorded.</p>
              ) : (
                <ul className="space-y-1 text-sm">
                  {detail.team_members.map((m) => (
                    <li key={m.id} className="flex items-center justify-between border-b border-line/60 pb-1">
                      <span>
                        <strong>{m.role_in_ot}</strong>: {m.username}
                        {!m.is_active && <span className="ml-2 text-xs text-muted">(inactive)</span>}
                      </span>
                      <span className="text-xs text-muted">{m.notes}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>

          {canModifyScheduleState && canUpdateSurgery && (
            <div className="grid gap-4 lg:grid-cols-2">
              <Card className="p-4">
                <form className="space-y-3" onSubmit={handleReassign}>
                  <h4 className="font-semibold">Reassign Surgeon / Anaesthetist</h4>
                  <label className="block text-sm">
                    Primary surgeon
                    {!doctorLookupUnavailable && doctors.length > 0 ? (
                      <select
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        value={reassignSurgeonId}
                        onChange={(e) => setReassignSurgeonId(e.target.value)}
                      >
                        <option value="">Keep current ({detail.primary_surgeon_name})</option>
                        {doctors.map((d) => (
                          <option key={d.id} value={d.id}>
                            {d.label}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <input
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        placeholder="Primary surgeon DoctorProfile UUID (optional)"
                        value={reassignSurgeonId}
                        onChange={(e) => setReassignSurgeonId(e.target.value)}
                      />
                    )}
                  </label>
                  <label className="block text-sm">
                    Anaesthetist
                    {!doctorLookupUnavailable && doctors.length > 0 ? (
                      <select
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        disabled={clearAnaesthetist}
                        value={reassignAnaId}
                        onChange={(e) => setReassignAnaId(e.target.value)}
                      >
                        <option value="">
                          Keep current ({detail.anaesthetist_name ?? "Unassigned"})
                        </option>
                        {doctors.map((d) => (
                          <option key={d.id} value={d.id}>
                            {d.label}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <input
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        disabled={clearAnaesthetist}
                        placeholder="Anaesthetist DoctorProfile UUID (optional)"
                        value={reassignAnaId}
                        onChange={(e) => setReassignAnaId(e.target.value)}
                      />
                    )}
                  </label>
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={clearAnaesthetist}
                      onChange={(e) => setClearAnaesthetist(e.target.checked)}
                    />
                    Clear assigned anaesthetist
                  </label>
                  <label className="block text-sm">
                    Reassignment reason
                    <input
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={reassignReason}
                      onChange={(e) => setReassignReason(e.target.value)}
                    />
                  </label>
                  <Button type="submit" disabled={actionBusy}>
                    Reassign team
                  </Button>
                </form>
              </Card>

              <Card className="p-4">
                <form className="space-y-3" onSubmit={handleReschedule}>
                  <h4 className="font-semibold">Reschedule Surgery Slot</h4>
                  <label className="block text-sm">
                    OT Room
                    <select
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={reschedRoomId}
                      onChange={(e) => setReschedRoomId(e.target.value)}
                    >
                      <option value="">Keep current ({detail.ot_room_code})</option>
                      {rooms.map((r) => (
                        <option key={r.id} value={r.id}>
                          {r.room_code} · {r.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="grid gap-2 sm:grid-cols-2">
                    <label className="text-sm">
                      New start *
                      <input
                        type="datetime-local"
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        value={reschedStart}
                        onChange={(e) => setReschedStart(e.target.value)}
                        required
                      />
                    </label>
                    <label className="text-sm">
                      New end *
                      <input
                        type="datetime-local"
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        value={reschedEnd}
                        onChange={(e) => setReschedEnd(e.target.value)}
                        required
                      />
                    </label>
                  </div>
                  <label className="block text-sm">
                    Reason
                    <input
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={reschedReason}
                      onChange={(e) => setReschedReason(e.target.value)}
                    />
                  </label>
                  <Button type="submit" disabled={actionBusy}>
                    Reschedule surgery
                  </Button>
                </form>
              </Card>
            </div>
          )}

          {canModifyScheduleState && canCancelSurgery && (
            <Card className="p-4 border-red-200">
              <form className="flex flex-wrap items-end gap-3" onSubmit={handleCancel}>
                <label className="flex-1 min-w-[240px] text-sm">
                  Cancellation reason *
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={cancelReason}
                    onChange={(e) => setCancelReason(e.target.value)}
                    required
                  />
                </label>
                <Button type="submit" variant="danger" disabled={actionBusy}>
                  Cancel surgery
                </Button>
              </form>
            </Card>
          )}
        </div>
      )}

      {section === "gates" && (
        <div className="space-y-4">
          <Card className="space-y-3 p-4">
            <div className="flex items-center justify-between">
              <h4 className="font-semibold">1. Surgical Consent Verification</h4>
              <StatusBadge
                label={detail.consent_verified ? "Verified" : "Pending"}
                tone={detail.consent_verified ? "ok" : "warn"}
              />
            </div>
            {detail.verified_consent && (
              <p className="text-xs text-muted">
                Linked PatientConsent: <span className="font-mono">{detail.verified_consent}</span>{" "}
                ({detail.consent_verified_at
                  ? new Date(detail.consent_verified_at).toLocaleString()
                  : ""})
              </p>
            )}
            {canApproveConsent && (
              <form className="grid gap-3 sm:grid-cols-3 sm:items-end" onSubmit={handleVerifyConsent}>
                {consentLookupUnavailable && consentLookupError && (
                  <p className="sm:col-span-3 text-xs text-amber-800">
                    Consent directory lookup restricted/unavailable ({consentLookupError}); enter PatientConsent UUID fallback or leave blank to resolve latest granted consent by type.
                  </p>
                )}
                <label className="text-sm">
                  {!consentLookupUnavailable && consentOptions.length > 0
                    ? "Consent record"
                    : "Consent record (UUID Fallback)"}
                  {!consentLookupUnavailable && consentOptions.length > 0 ? (
                    <select
                      aria-label="Patient consent selector"
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={consentId}
                      onChange={(e) => setConsentId(e.target.value)}
                    >
                      <option value="">Latest granted by consent type</option>
                      {consentOptions.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      aria-label="Patient consent UUID"
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      placeholder="Consent UUID Fallback (or leave blank for latest by type)"
                      value={consentId}
                      onChange={(e) => setConsentId(e.target.value)}
                    />
                  )}
                </label>
                <label className="text-sm">
                  Consent type fallback
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={consentType}
                    onChange={(e) => setConsentType(e.target.value)}
                    disabled={Boolean(consentId.trim())}
                  />
                </label>
                <Button type="submit" disabled={actionBusy}>
                  Verify surgical consent
                </Button>
              </form>
            )}
          </Card>

          <Card className="space-y-3 p-4">
            <div className="flex items-center justify-between">
              <h4 className="font-semibold">2. Pre-Operative Assessment & Allergy Snapshot</h4>
              <StatusBadge
                label={detail.preop_assessment_completed ? "Cleared" : "Incomplete"}
                tone={detail.preop_assessment_completed ? "ok" : "warn"}
              />
            </div>
            {subErrors.preop && (
              <p role="alert" className="text-xs text-red-700">
                Pre-op viewer error: {subErrors.preop}
              </p>
            )}
            {preop ? (
              <div className="rounded-lg border border-line bg-canvas p-3 text-sm space-y-2">
                <p>
                  <strong>{preop.assessment_number}</strong> · ASA:{" "}
                  <strong>{preop.asa_class.toUpperCase()}</strong>
                  {preop.is_emergency_asa ? " (E)" : ""} · Fitness:{" "}
                  <strong>{preop.fitness_status}</strong> · NPO:{" "}
                  {preop.npo_status_confirmed ? `Yes (${preop.npo_hours ?? "?"}h)` : "No"} · Assessed
                  by {preop.assessed_by_username} ({new Date(preop.assessed_at).toLocaleString()})
                </p>
                {preop.airway_assessment && (
                  <p>
                    <strong>Airway:</strong> {preop.airway_assessment}
                  </p>
                )}
                {preop.clinical_notes && (
                  <p>
                    <strong>Clinical notes:</strong> {preop.clinical_notes}
                  </p>
                )}
                <div>
                  <strong>Active EMR Allergies Snapshot ({preop.active_allergy_snapshot.length}):</strong>
                  {preop.active_allergy_snapshot.length === 0 ? (
                    <span className="ml-2 text-muted">No active EMR allergies recorded at assessment.</span>
                  ) : (
                    <ul className="mt-1 list-disc pl-5 text-red-800">
                      {preop.active_allergy_snapshot.map((al, i) => (
                        <li key={i}>
                          {al.substance} ({al.severity}) — {al.reaction}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            ) : (
              <p className="text-sm text-muted">No pre-operative assessment recorded yet.</p>
            )}

            {canCreatePreop && (
              <form className="grid gap-3 sm:grid-cols-2 border-t border-line pt-3" onSubmit={handlePreop}>
                <label className="text-sm">
                  ASA classification
                  <select
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={asaClass}
                    onChange={(e) => setAsaClass(e.target.value)}
                  >
                    <option value="asa_i">ASA I</option>
                    <option value="asa_ii">ASA II</option>
                    <option value="asa_iii">ASA III</option>
                    <option value="asa_iv">ASA IV</option>
                    <option value="asa_v">ASA V</option>
                    <option value="asa_vi">ASA VI</option>
                  </select>
                </label>
                <label className="text-sm">
                  Fitness decision
                  <select
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={fitnessStatus}
                    onChange={(e) => setFitnessStatus(e.target.value)}
                  >
                    <option value="fit">Fit for surgery</option>
                    <option value="fit_with_precautions">Fit with precautions</option>
                    <option value="unfit_deferred">Unfit / defer surgery</option>
                  </select>
                </label>
                <label className="text-sm">
                  Hours since oral intake
                  <input
                    type="number"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={npoHours}
                    onChange={(e) => setNpoHours(e.target.value)}
                  />
                </label>
                <div className="flex flex-wrap gap-4 pt-6 text-sm">
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={npoConfirmed}
                      onChange={(e) => setNpoConfirmed(e.target.checked)}
                    />
                    NPO confirmed
                  </label>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={allergyConfirmed}
                      onChange={(e) => setAllergyConfirmed(e.target.checked)}
                    />
                    Allergies reviewed *
                  </label>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={isEmergencyAsa}
                      onChange={(e) => setIsEmergencyAsa(e.target.checked)}
                    />
                    Emergency (E)
                  </label>
                </div>
                <label className="text-sm sm:col-span-2">
                  Airway assessment
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={airwayAssessment}
                    onChange={(e) => setAirwayAssessment(e.target.value)}
                  />
                </label>
                <label className="text-sm sm:col-span-2">
                  Baseline vitals (JSON)
                  <textarea
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2 font-mono text-xs"
                    value={baselineVitalsJson}
                    onChange={(e) => setBaselineVitalsJson(e.target.value)}
                  />
                </label>
                <label className="text-sm sm:col-span-2">
                  Clinical notes
                  <textarea
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={preopNotes}
                    onChange={(e) => setPreopNotes(e.target.value)}
                  />
                </label>
                <div>
                  <Button type="submit" disabled={actionBusy}>
                    Save pre-op assessment
                  </Button>
                </div>
              </form>
            )}
          </Card>

          <Card className="space-y-3 p-4">
            <div className="flex items-center justify-between">
              <h4 className="font-semibold">3. CSSD Sterile Instrument Batch Verification</h4>
              <StatusBadge
                label={detail.cssd_sterile_verified ? "Verified" : "Pending"}
                tone={detail.cssd_sterile_verified ? "ok" : "warn"}
              />
            </div>
            {detail.sterile_validations.length > 0 && (
              <ul className="space-y-1 text-sm">
                {detail.sterile_validations.map((sv) => (
                  <li key={sv.id} className="rounded border border-line p-2">
                    <strong>{sv.validation_number}</strong>: Batch {sv.batch_number} / Pack{" "}
                    {sv.instrument_pack_code} — <strong>{sv.validation_status}</strong> (
                    {sv.contract_source}, {sv.validated_by_username})
                  </li>
                ))}
              </ul>
            )}
            {canVerifySterile && (
              <form className="grid gap-3 sm:grid-cols-3 sm:items-end" onSubmit={handleVerifyCssd}>
                <label className="text-sm">
                  CSSD batch number *
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={cssdBatch}
                    onChange={(e) => setCssdBatch(e.target.value)}
                    required
                  />
                </label>
                <label className="text-sm">
                  Instrument pack code *
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={cssdPack}
                    onChange={(e) => setCssdPack(e.target.value)}
                    required
                  />
                </label>
                <Button type="submit" disabled={actionBusy}>
                  Verify CSSD batch
                </Button>
              </form>
            )}
          </Card>

          <Card className="space-y-3 p-4">
            <div className="flex items-center justify-between">
              <h4 className="font-semibold">4. WHO Surgical Safety Checklist</h4>
              <StatusBadge
                label={detail.who_checklist_completed ? "Sign-In & Time-Out Complete" : "Incomplete"}
                tone={detail.who_checklist_completed ? "ok" : "warn"}
              />
            </div>
            {subErrors.checklist && (
              <p role="alert" className="text-xs text-red-700">
                Checklist viewer error: {subErrors.checklist}
              </p>
            )}
            {checklist ? (
              <div className="grid gap-3 md:grid-cols-3 text-sm">
                <div className="rounded border border-line p-3 space-y-1">
                  <p className="font-semibold">
                    Sign-In: {checklist.sign_in_completed ? "Complete" : "Pending"}
                  </p>
                  <p className="text-xs text-muted">
                    Identity/Site: {checklist.sign_in_identity_site_confirmed ? "Yes" : "No"} ·
                    Consent: {checklist.sign_in_consent_confirmed ? "Yes" : "No"} · Allergy/Airway:{" "}
                    {checklist.sign_in_allergy_airway_checked ? "Yes" : "No"} · Anaesthesia Safety:{" "}
                    {checklist.sign_in_anaesthesia_safety_checked ? "Yes" : "No"}
                  </p>
                </div>
                <div className="rounded border border-line p-3 space-y-1">
                  <p className="font-semibold">
                    Time-Out: {checklist.time_out_completed ? "Complete" : "Pending"}
                  </p>
                  <p className="text-xs text-muted">
                    Team Intro: {checklist.time_out_team_introduced ? "Yes" : "No"} · Site:{" "}
                    {checklist.time_out_procedure_site_confirmed ? "Yes" : "No"} · Antibiotic:{" "}
                    {checklist.time_out_antibiotic_prophylaxis_confirmed ? "Yes" : "No"} · Critical
                    Events: {checklist.time_out_critical_events_reviewed ? "Yes" : "No"}
                  </p>
                </div>
                <div className="rounded border border-line p-3 space-y-1">
                  <p className="font-semibold">
                    Sign-Out: {checklist.sign_out_completed ? "Complete" : "Pending"}
                  </p>
                  <p className="text-xs text-muted">
                    Procedure Recorded: {checklist.sign_out_procedure_recorded ? "Yes" : "No"} ·
                    Counts Reconciled: {checklist.sign_out_counts_reconciled ? "Yes" : "No"} ·
                    Specimens Labelled: {checklist.sign_out_specimens_labelled ? "Yes" : "No"}
                  </p>
                </div>
              </div>
            ) : (
              <p className="text-sm text-muted">WHO Surgical Safety Checklist has not been started yet.</p>
            )}

            {canUpdateChecklist && (
              <form className="space-y-3 border-t border-line pt-3" onSubmit={handleChecklist}>
                <label className="block max-w-xs text-sm">
                  Checklist phase
                  <select
                    aria-label="WHO checklist phase"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={whoPhase}
                    onChange={(e) =>
                      setWhoPhase(e.target.value as "sign_in" | "time_out" | "sign_out")
                    }
                  >
                    <option value="sign_in">Sign-In (before induction)</option>
                    <option value="time_out">Time-Out (before incision)</option>
                    <option value="sign_out">Sign-Out (before leaving theatre)</option>
                  </select>
                </label>

                {whoPhase === "sign_in" && (
                  <div className="grid gap-2 sm:grid-cols-2 text-sm">
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={siIdentity} onChange={(e) => setSiIdentity(e.target.checked)} />
                      Identity and site confirmed
                    </label>
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={siConsent} onChange={(e) => setSiConsent(e.target.checked)} />
                      Consent confirmed
                    </label>
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={siAllergy} onChange={(e) => setSiAllergy(e.target.checked)} />
                      Allergy and airway checked
                    </label>
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={siAnaesth} onChange={(e) => setSiAnaesth(e.target.checked)} />
                      Anaesthesia safety check complete
                    </label>
                  </div>
                )}

                {whoPhase === "time_out" && (
                  <div className="space-y-2 text-sm">
                    <div className="grid gap-2 sm:grid-cols-2">
                      <label className="flex items-center gap-2">
                        <input type="checkbox" checked={toTeam} onChange={(e) => setToTeam(e.target.checked)} />
                        Team members introduced
                      </label>
                      <label className="flex items-center gap-2">
                        <input type="checkbox" checked={toSite} onChange={(e) => setToSite(e.target.checked)} />
                        Procedure and site confirmed
                      </label>
                      <label className="flex items-center gap-2">
                        <input type="checkbox" checked={toAntibiotic} onChange={(e) => setToAntibiotic(e.target.checked)} />
                        Antibiotic prophylaxis confirmed
                      </label>
                      <label className="flex items-center gap-2">
                        <input type="checkbox" checked={toEvents} onChange={(e) => setToEvents(e.target.checked)} />
                        Critical events reviewed
                      </label>
                    </div>
                    <label className="block max-w-md text-sm">
                      Verified CSSD sterile validation
                      <select
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        value={toSterileId}
                        onChange={(e) => setToSterileId(e.target.value)}
                      >
                        <option value="">Latest verified CSSD batch on file</option>
                        {verifiedBatches.map((sv) => (
                          <option key={sv.id} value={sv.id}>
                            {sv.validation_number} · {sv.batch_number} / {sv.instrument_pack_code}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                )}

                {whoPhase === "sign_out" && (
                  <div className="space-y-2 text-sm">
                    <div className="grid gap-2 sm:grid-cols-3">
                      <label className="flex items-center gap-2">
                        <input type="checkbox" checked={soProc} onChange={(e) => setSoProc(e.target.checked)} />
                        Procedure recorded
                      </label>
                      <label className="flex items-center gap-2">
                        <input type="checkbox" checked={soCounts} onChange={(e) => setSoCounts(e.target.checked)} />
                        Instrument/sponge counts reconciled
                      </label>
                      <label className="flex items-center gap-2">
                        <input type="checkbox" checked={soSpecimens} onChange={(e) => setSoSpecimens(e.target.checked)} />
                        Specimens labelled
                      </label>
                    </div>
                    <label className="block text-sm">
                      Equipment issues notes
                      <input
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        value={soEquipNotes}
                        onChange={(e) => setSoEquipNotes(e.target.value)}
                      />
                    </label>
                  </div>
                )}

                <label className="block text-sm">
                  Checklist notes
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={whoNotes}
                    onChange={(e) => setWhoNotes(e.target.value)}
                  />
                </label>
                <Button type="submit" disabled={actionBusy}>
                  Record checklist phase
                </Button>
              </form>
            )}
          </Card>
        </div>
      )}

      {section === "intraop" && (
        <div className="space-y-4">
          {canUpdateSurgery &&
            (detail.status === "scheduled" || detail.status === "preop_ready") && (
              <Card className="flex flex-wrap items-center justify-between gap-3 p-4">
                <div>
                  <h4 className="font-semibold">Start Procedure in Theatre</h4>
                  <p className="text-xs text-muted">
                    Backend enforces consent, fit pre-op assessment, verified CSSD batch, WHO Sign-In/Time-Out, and available certified OT room.
                  </p>
                </div>
                <Button type="button" disabled={actionBusy} onClick={() => void handleStartSurgery()}>
                  Start surgery
                </Button>
              </Card>
            )}

          <Card className="space-y-3 p-4">
            <h4 className="font-semibold">Anaesthesia Record</h4>
            {subErrors.anaesthesia && (
              <p role="alert" className="text-xs text-red-700">
                Anaesthesia viewer error: {subErrors.anaesthesia}
              </p>
            )}
            {anaesthesia ? (
              <div className="rounded-lg border border-line bg-canvas p-3 text-sm space-y-1">
                <p>
                  <strong>{anaesthesia.record_number}</strong> · Type:{" "}
                  <strong>{anaesthesia.anaesthesia_type}</strong> · Anaesthetist:{" "}
                  <strong>{anaesthesia.anaesthetist_username}</strong> · Airway:{" "}
                  {anaesthesia.airway_device || "—"}
                </p>
                <p>
                  IV fluids: {anaesthesia.iv_fluids_ml ?? "—"} mL · Blood loss:{" "}
                  {anaesthesia.estimated_blood_loss_ml ?? "—"} mL
                </p>
                {anaesthesia.monitoring_summary && (
                  <p>Monitoring: {anaesthesia.monitoring_summary}</p>
                )}
                {anaesthesia.complications && (
                  <p className="text-red-800">Complications: {anaesthesia.complications}</p>
                )}
              </div>
            ) : (
              <p className="text-sm text-muted">No anaesthesia record recorded yet.</p>
            )}

            {canCreateAnaesthesia && (
              <form className="grid gap-3 sm:grid-cols-2 border-t border-line pt-3" onSubmit={handleAnaesthesia}>
                <label className="text-sm">
                  Anaesthesia type *
                  <select
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={anaType}
                    onChange={(e) => setAnaType(e.target.value)}
                  >
                    <option value="general">General</option>
                    <option value="spinal">Spinal</option>
                    <option value="epidural">Epidural</option>
                    <option value="regional_block">Regional block</option>
                    <option value="local">Local</option>
                    <option value="sedation_monitored">Monitored sedation</option>
                  </select>
                </label>
                <label className="text-sm">
                  Airway device
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={anaAirway}
                    onChange={(e) => setAnaAirway(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Induction time
                  <input
                    type="datetime-local"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={anaInduction}
                    onChange={(e) => setAnaInduction(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Emergence time
                  <input
                    type="datetime-local"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={anaEmergence}
                    onChange={(e) => setAnaEmergence(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  IV fluids (mL)
                  <input
                    type="number"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={anaFluids}
                    onChange={(e) => setAnaFluids(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Estimated blood loss (mL)
                  <input
                    type="number"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={anaEbl}
                    onChange={(e) => setAnaEbl(e.target.value)}
                  />
                </label>
                <label className="text-sm sm:col-span-2">
                  Monitoring summary
                  <textarea
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={anaSummary}
                    onChange={(e) => setAnaSummary(e.target.value)}
                  />
                </label>
                <label className="text-sm sm:col-span-2">
                  Medications administered (JSON array)
                  <textarea
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2 font-mono text-xs"
                    value={anaMedsJson}
                    onChange={(e) => setAnaMedsJson(e.target.value)}
                  />
                </label>
                <label className="text-sm sm:col-span-2">
                  Complications
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={anaComplications}
                    onChange={(e) => setAnaComplications(e.target.value)}
                  />
                </label>
                <div>
                  <Button type="submit" disabled={actionBusy}>
                    Save anaesthesia record
                  </Button>
                </div>
              </form>
            )}
          </Card>

          <Card className="space-y-3 p-4">
            <h4 className="font-semibold">Operative Note (EMR & IPD Synced)</h4>
            {subErrors.operativeNote && (
              <p role="alert" className="text-xs text-red-700">
                Operative note viewer error: {subErrors.operativeNote}
              </p>
            )}
            {operativeNote ? (
              <div className="rounded-lg border border-line bg-canvas p-3 text-sm space-y-1">
                <p>
                  <strong>{operativeNote.note_number}</strong> · Finalized by{" "}
                  <strong>{operativeNote.authored_by_username}</strong> (
                  {new Date(operativeNote.recorded_at).toLocaleString()})
                </p>
                <p>
                  <strong>Post-op diagnosis:</strong> {operativeNote.postop_diagnosis}
                </p>
                <p>
                  <strong>Procedure performed:</strong> {operativeNote.procedure_performed}
                </p>
                <p>
                  <strong>Operative findings:</strong> {operativeNote.operative_findings}
                </p>
                {operativeNote.implants_used && (
                  <p>
                    <strong>Implants used:</strong> {operativeNote.implants_used}
                  </p>
                )}
                {operativeNote.postop_orders && (
                  <p>
                    <strong>Post-op orders:</strong> {operativeNote.postop_orders}
                  </p>
                )}
                <p className="text-xs text-muted">
                  EMR ClinicalNote: {operativeNote.emr_clinical_note ?? "—"} · IPD ProgressNote:{" "}
                  {operativeNote.ipd_progress_note ?? "N/A (day-care)"}
                </p>
              </div>
            ) : (
              <>
                <p className="text-sm text-muted">
                  No operative note authored yet. (Procedure completion into PACU requires WHO Sign-Out counts reconciliation; operative note can be authored in theatre, recovery, or post-PACU.)
                </p>
                {canCreateOpNote && (
                  <form className="grid gap-3 sm:grid-cols-2 border-t border-line pt-3" onSubmit={handleOpNote}>
                    <label className="text-sm sm:col-span-2">
                      Post-operative diagnosis *
                      <input
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        value={opPostopDx}
                        onChange={(e) => setOpPostopDx(e.target.value)}
                        required
                      />
                    </label>
                    <label className="text-sm sm:col-span-2">
                      Procedure performed *
                      <textarea
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        value={opProcPerformed}
                        onChange={(e) => setOpProcPerformed(e.target.value)}
                        required
                      />
                    </label>
                    <label className="text-sm sm:col-span-2">
                      Operative findings *
                      <textarea
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        value={opFindings}
                        onChange={(e) => setOpFindings(e.target.value)}
                        required
                      />
                    </label>
                    <label className="text-sm">
                      Implants used
                      <input
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        value={opImplants}
                        onChange={(e) => setOpImplants(e.target.value)}
                      />
                    </label>
                    <label className="text-sm">
                      Specimens collected
                      <input
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        value={opSpecimens}
                        onChange={(e) => setOpSpecimens(e.target.value)}
                      />
                    </label>
                    <label className="text-sm">
                      Blood loss (mL)
                      <input
                        type="number"
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        value={opBloodLoss}
                        onChange={(e) => setOpBloodLoss(e.target.value)}
                      />
                    </label>
                    <label className="text-sm">
                      Complications
                      <input
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        value={opComplications}
                        onChange={(e) => setOpComplications(e.target.value)}
                      />
                    </label>
                    <label className="text-sm sm:col-span-2">
                      Post-op orders
                      <textarea
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                        value={opOrders}
                        onChange={(e) => setOpOrders(e.target.value)}
                      />
                    </label>
                    <div>
                      <Button type="submit" disabled={actionBusy}>
                        Finalize operative note
                      </Button>
                    </div>
                  </form>
                )}
              </>
            )}
          </Card>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card className="space-y-3 p-4">
              <h4 className="font-semibold">Consumables & Implants ({detail.consumable_usages.length})</h4>
              {detail.consumable_usages.length > 0 && (
                <ul className="space-y-1 text-xs">
                  {detail.consumable_usages.map((c) => (
                    <li key={c.id} className="rounded border border-line p-2">
                      <strong>{c.usage_number}</strong>: {c.item_code} ({c.item_name}) Lot{" "}
                      {c.lot_number} × {c.quantity} {c.unit_of_measure} · Ref:{" "}
                      {c.contract_reference}
                    </li>
                  ))}
                </ul>
              )}
              {canConsume && (
                <form className="grid gap-2 border-t border-line pt-2" onSubmit={handleConsumable}>
                  <input
                    placeholder="Inventory item code *"
                    className="rounded-lg border border-line bg-surface px-3 py-2 text-sm"
                    value={conItemCode}
                    onChange={(e) => setConItemCode(e.target.value)}
                    required
                  />
                  <input
                    placeholder="Lot number *"
                    className="rounded-lg border border-line bg-surface px-3 py-2 text-sm"
                    value={conLotNumber}
                    onChange={(e) => setConLotNumber(e.target.value)}
                    required
                  />
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      type="number"
                      step="0.001"
                      placeholder="Quantity *"
                      className="rounded-lg border border-line bg-surface px-3 py-2 text-sm"
                      value={conQuantity}
                      onChange={(e) => setConQuantity(e.target.value)}
                      required
                    />
                    <input
                      placeholder="Service code (optional)"
                      className="rounded-lg border border-line bg-surface px-3 py-2 text-sm"
                      value={conServiceCode}
                      onChange={(e) => setConServiceCode(e.target.value)}
                    />
                  </div>
                  <input
                    placeholder="Description (optional)"
                    className="rounded-lg border border-line bg-surface px-3 py-2 text-sm"
                    value={conDescription}
                    onChange={(e) => setConDescription(e.target.value)}
                  />
                  <Button type="submit" disabled={actionBusy}>
                    Record consumable
                  </Button>
                </form>
              )}
            </Card>

            <Card className="space-y-3 p-4">
              <h4 className="font-semibold">OT Billing Traces ({detail.billing_traces.length})</h4>
              {detail.billing_traces.length > 0 && (
                <ul className="space-y-1 text-xs">
                  {detail.billing_traces.map((b) => (
                    <li key={b.id} className="rounded border border-line p-2">
                      <strong>{b.charge_key}</strong> · {b.service_code} × {b.quantity} —{" "}
                      {b.description}
                    </li>
                  ))}
                </ul>
              )}
              {canCharge && (
                <form className="grid gap-2 border-t border-line pt-2" onSubmit={handleCharge}>
                  <input
                    placeholder="Approved service code *"
                    className="rounded-lg border border-line bg-surface px-3 py-2 text-sm"
                    value={chgServiceCode}
                    onChange={(e) => setChgServiceCode(e.target.value)}
                    required
                  />
                  <input
                    placeholder="Unique charge key *"
                    className="rounded-lg border border-line bg-surface px-3 py-2 text-sm"
                    value={chgKey}
                    onChange={(e) => setChgKey(e.target.value)}
                    required
                  />
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      type="number"
                      step="0.001"
                      placeholder="Quantity *"
                      className="rounded-lg border border-line bg-surface px-3 py-2 text-sm"
                      value={chgQty}
                      onChange={(e) => setChgQty(e.target.value)}
                      required
                    />
                    <input
                      placeholder="Description *"
                      className="rounded-lg border border-line bg-surface px-3 py-2 text-sm"
                      value={chgDescription}
                      onChange={(e) => setChgDescription(e.target.value)}
                      required
                    />
                  </div>
                  <Button type="submit" disabled={actionBusy}>
                    Post OT charge
                  </Button>
                </form>
              )}
            </Card>
          </div>

          {canUpdateSurgery && detail.status === "in_theatre" && (
            <Card className="p-4 border-teal-300">
              <form className="space-y-3" onSubmit={handleComplete}>
                <h4 className="font-semibold">Complete Theatre Procedure into PACU</h4>
                <div className="grid gap-3 sm:grid-cols-2">
                  <input
                    placeholder="Approved billing service code (optional)"
                    className="rounded-lg border border-line bg-surface px-3 py-2 text-sm"
                    value={completeServiceCode}
                    onChange={(e) => setCompleteServiceCode(e.target.value)}
                  />
                  <input
                    placeholder="PACU handoff notes"
                    className="rounded-lg border border-line bg-surface px-3 py-2 text-sm"
                    value={completeNotes}
                    onChange={(e) => setCompleteNotes(e.target.value)}
                  />
                </div>
                <Button type="submit" disabled={actionBusy}>
                  Complete procedure to PACU
                </Button>
              </form>
            </Card>
          )}
        </div>
      )}

      {section === "recovery" && (
        <div className="space-y-4">
          <Card className="space-y-3 p-4">
            <h4 className="font-semibold">PACU Recovery Status & Observations</h4>
            {subErrors.recovery && (
              <p role="alert" className="text-xs text-red-700">
                PACU viewer error: {subErrors.recovery}
              </p>
            )}
            {recovery ? (
              <div className="rounded-lg border border-line bg-canvas p-3 text-sm space-y-1">
                <p>
                  <strong>{recovery.recovery_number}</strong> · Admitted to PACU:{" "}
                  {new Date(recovery.admitted_to_pacu_at).toLocaleString()}
                </p>
                <p>
                  Aldrete score: <strong>{recovery.aldrete_score ?? "—"}</strong> · Pain score:{" "}
                  <strong>{recovery.pain_score ?? "—"}</strong> · Bleeding checked:{" "}
                  {recovery.bleeding_checked ? "Yes" : "No"} · PONV controlled:{" "}
                  {recovery.nausea_vomiting_controlled ? "Yes" : "No"}
                </p>
                {recovery.recovery_notes && <p>Notes: {recovery.recovery_notes}</p>}
                <p>
                  Disposition:{" "}
                  <strong>{recovery.disposition || "In PACU monitoring"}</strong>
                  {recovery.discharged_from_pacu_at
                    ? ` (${new Date(recovery.discharged_from_pacu_at).toLocaleString()})`
                    : ""}
                </p>
              </div>
            ) : (
              <p className="text-sm text-muted">Patient has not entered PACU recovery yet.</p>
            )}

            {canUpdateRecovery && detail.status === "recovery" && (
              <form className="grid gap-3 sm:grid-cols-2 border-t border-line pt-3" onSubmit={handleRecoverySave}>
                <label className="text-sm">
                  Aldrete score (0–10)
                  <input
                    type="number"
                    min={0}
                    max={10}
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={pacuAldrete}
                    onChange={(e) => setPacuAldrete(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Pain score (0–10)
                  <input
                    type="number"
                    min={0}
                    max={10}
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={pacuPain}
                    onChange={(e) => setPacuPain(e.target.value)}
                  />
                </label>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={pacuBleeding}
                    onChange={(e) => setPacuBleeding(e.target.checked)}
                  />
                  Bleeding checked
                </label>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={pacuNv}
                    onChange={(e) => setPacuNv(e.target.checked)}
                  />
                  Nausea/vomiting controlled
                </label>
                <label className="text-sm sm:col-span-2">
                  Vital signs snapshot (JSON)
                  <textarea
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2 font-mono text-xs"
                    value={pacuVitalsJson}
                    onChange={(e) => setPacuVitalsJson(e.target.value)}
                  />
                </label>
                <label className="text-sm sm:col-span-2">
                  Recovery notes
                  <textarea
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={pacuNotes}
                    onChange={(e) => setPacuNotes(e.target.value)}
                  />
                </label>
                <div>
                  <Button type="submit" disabled={actionBusy}>
                    Record PACU recovery
                  </Button>
                </div>
              </form>
            )}
          </Card>

          {canReleaseRecovery && detail.status === "recovery" && (
            <Card className="space-y-3 p-4">
              <h4 className="font-semibold">Discharge from PACU</h4>
              <p className="text-xs text-muted">
                Automated postoperative ICU handoff remains deferred pending FR-ICU contract approval (backend fails closed with 424 ICU_HANDOFF_DEFERRED). Use FR-ICU explicitly with an allocated ICU bed for high-acuity transfer.
              </p>
              <form className="grid gap-3 sm:grid-cols-3 sm:items-end" onSubmit={handlePacuDischarge}>
                <label className="text-sm">
                  Disposition *
                  <select
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={dischDisposition}
                    onChange={(e) =>
                      setDischDisposition(
                        e.target.value as "ward_return" | "day_care_discharge",
                      )
                    }
                  >
                    <option value="ward_return">Return to inpatient ward</option>
                    <option value="day_care_discharge">Day-care discharge</option>
                  </select>
                </label>
                <label className="text-sm">
                  Final Aldrete score
                  <input
                    type="number"
                    min={0}
                    max={10}
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={dischAldrete}
                    onChange={(e) => setDischAldrete(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Discharge notes
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={dischNotes}
                    onChange={(e) => setDischNotes(e.target.value)}
                  />
                </label>
                <div>
                  <Button type="submit" disabled={actionBusy}>
                    Discharge from PACU
                  </Button>
                </div>
              </form>
            </Card>
          )}
        </div>
      )}
    </Card>
  );
}
