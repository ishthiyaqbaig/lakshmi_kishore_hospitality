import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import type { EffectivePermission } from "@/features/modules/moduleRegistry";
import {
  dischargeMatEpisode,
  extractMatErrorCode,
  extractMatErrorMessage,
  fetchMatEpisodeCharges,
  fetchMatEpisodeDetail,
  fetchMatLabourDelivery,
  linkMatBloodRequest,
  postMatCharge,
  recordMatPostnatalCheck,
  registerMatNewborn,
  submitBbkEncounterBloodRequest,
  updateMatEpisode,
  upsertMatLabourDelivery,
} from "./api";
import { useMatAttemptIdempotency } from "./idempotency";
import type {
  LabourDeliveryRecord,
  LinkedOptionItem,
  MaternityBillingTraceRecord,
  MaternityEpisodeDetailRecord,
  MaternityEpisodeStatusValue,
  MaternityRiskCategoryValue,
  NewbornCareStatusValue,
} from "./types";

type EpisodeSection =
  | "overview"
  | "labour"
  | "newborns"
  | "postnatal"
  | "blood"
  | "billing"
  | "discharge";

const TERMINAL_EPISODE_STATUSES = new Set<MaternityEpisodeStatusValue>([
  "discharged",
  "referred_out",
  "cancelled",
]);

function hasMatPerm(
  perms: readonly EffectivePermission[],
  resource: string,
  action: string,
): boolean {
  return perms.some(
    (p) => p.module_code === "FR-MAT" && p.resource_code === resource && p.action === action,
  );
}

function toIsoDateTimeLocal(iso: string | null): string {
  if (!iso) return "";
  return iso.slice(0, 16);
}

export function MaternityEpisodeDetailPanel({
  episodeId,
  initialSection = "overview",
  effectivePermissions,
  beds,
  bedLookupUnavailable,
  bedLookupError,
  onRetryBedLookup,
  doctors,
  doctorLookupUnavailable,
  doctorLookupError,
  onSelectNewborn,
  onClose,
  onUpdated,
}: {
  episodeId: string;
  initialSection?: EpisodeSection;
  effectivePermissions: readonly EffectivePermission[];
  beds: LinkedOptionItem[];
  bedLookupUnavailable: boolean;
  bedLookupError: string | null;
  onRetryBedLookup: () => void;
  doctors: LinkedOptionItem[];
  doctorLookupUnavailable: boolean;
  doctorLookupError: string | null;
  onSelectNewborn: (newbornId: string) => void;
  onClose: () => void;
  onUpdated: () => void;
}) {
  const [section, setSection] = useState<EpisodeSection>(initialSection);
  const [detail, setDetail] = useState<MaternityEpisodeDetailRecord | null>(null);
  const [labour, setLabour] = useState<LabourDeliveryRecord | null>(null);
  const [charges, setCharges] = useState<MaternityBillingTraceRecord[]>([]);
  const [subErrors, setSubErrors] = useState<Record<string, string>>({});

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionStatus, setActionStatus] = useState("");
  const [actionError, setActionError] = useState("");

  const { getKey, resetKey } = useMatAttemptIdempotency();

  const canUpdateAdmission = hasMatPerm(effectivePermissions, "admission", "update");
  const canViewLabour = hasMatPerm(effectivePermissions, "labour", "view");
  const canWriteLabour =
    hasMatPerm(effectivePermissions, "labour", "create") &&
    hasMatPerm(effectivePermissions, "labour", "update");
  const canViewNewborn = hasMatPerm(effectivePermissions, "newborn", "view");
  const canCreateNewborn = hasMatPerm(effectivePermissions, "newborn", "create");
  const canViewPostnatal = hasMatPerm(effectivePermissions, "postnatal", "view");
  const canCreatePostnatal = hasMatPerm(effectivePermissions, "postnatal", "create");
  const canDischarge = hasMatPerm(effectivePermissions, "postnatal", "release");
  const canCreateCharge = hasMatPerm(effectivePermissions, "charge", "create");
  const canViewBlood = hasMatPerm(effectivePermissions, "blood_request", "view");
  const canCreateBlood = hasMatPerm(effectivePermissions, "blood_request", "create");

  // Context edit form
  const [editStatus, setEditStatus] = useState<MaternityEpisodeStatusValue>("antenatal_admitted");
  const [editRisk, setEditRisk] = useState<MaternityRiskCategoryValue>("low_risk");
  const [editGaWeeks, setEditGaWeeks] = useState("");
  const [editGaDays, setEditGaDays] = useState("");
  const [editPresentation, setEditPresentation] = useState("");
  const [editBloodGroup, setEditBloodGroup] = useState("");
  const [editRh, setEditRh] = useState<"positive" | "negative" | "unknown">("unknown");
  const [editHighRiskFactors, setEditHighRiskFactors] = useState("");
  const [editAntenatalNotes, setEditAntenatalNotes] = useState("");

  // Labour & Delivery form (safe explicit selection for placenta_delivered_complete)
  const [labOnset, setLabOnset] = useState("spontaneous");
  const [labStartedAt, setLabStartedAt] = useState("");
  const [labMembranesAt, setLabMembranesAt] = useState("");
  const [labDilationAt, setLabDilationAt] = useState("");
  const [labCompletedAt, setLabCompletedAt] = useState("");
  const [labMode, setLabMode] = useState("");
  const [labOutcome, setLabOutcome] = useState("stable");
  const [labEbl, setLabEbl] = useState("");
  const [labOxytocin, setLabOxytocin] = useState(false);
  const [labEpisiotomy, setLabEpisiotomy] = useState(false);
  const [labAnalgesia, setLabAnalgesia] = useState("");
  const [labPlacentaComplete, setLabPlacentaComplete] = useState<"" | "true" | "false">("");
  const [labThirdStageNotes, setLabThirdStageNotes] = useState("");
  const [labDeliveredById, setLabDeliveredById] = useState("");

  // Newborn registration form (immunizations default false until confirmed)
  const [nbBirthOrder, setNbBirthOrder] = useState("1");
  const [nbPlurality, setNbPlurality] = useState("1");
  const [nbFirstName, setNbFirstName] = useState("");
  const [nbOutcome, setNbOutcome] = useState("live_birth");
  const [nbSex, setNbSex] = useState("unspecified");
  const [nbDeliveredAt, setNbDeliveredAt] = useState("");
  const [nbWeightG, setNbWeightG] = useState("");
  const [nbLengthCm, setNbLengthCm] = useState("");
  const [nbHcCm, setNbHcCm] = useState("");
  const [nbApgar1, setNbApgar1] = useState("");
  const [nbApgar5, setNbApgar5] = useState("");
  const [nbVitK, setNbVitK] = useState(false);
  const [nbBcg, setNbBcg] = useState(false);
  const [nbOpv0, setNbOpv0] = useState(false);
  const [nbHepB0, setNbHepB0] = useState(false);
  const [nbFeeding, setNbFeeding] = useState("breastfeeding");
  const [nbCribBedId, setNbCribBedId] = useState("");
  const [nbCareStatus, setNbCareStatus] = useState<NewbornCareStatusValue>("rooming_in_stable");
  const [nbServiceCode, setNbServiceCode] = useState("");
  const [nbResuscNotes, setNbResuscNotes] = useState("");

  // Postnatal check form (safe explicit selection for newborn_cord_clean & sync_to_nursing)
  const [pnSubjectType, setPnSubjectType] = useState<"maternal" | "newborn">("maternal");
  const [pnNewbornId, setPnNewbornId] = useState("");
  const [pnTemp, setPnTemp] = useState("");
  const [pnPulse, setPnPulse] = useState("");
  const [pnRr, setPnRr] = useState("");
  const [pnSbp, setPnSbp] = useState("");
  const [pnDbp, setPnDbp] = useState("");
  const [pnSpo2, setPnSpo2] = useState("");
  const [pnFundus, setPnFundus] = useState("");
  const [pnLochia, setPnLochia] = useState("");
  const [pnWound, setPnWound] = useState("");
  const [pnJaundiceChecked, setPnJaundiceChecked] = useState(false);
  const [pnCordClean, setPnCordClean] = useState<"" | "true" | "false">("");
  const [pnFeedingNotes, setPnFeedingNotes] = useState("");
  const [pnObservations, setPnObservations] = useState("");
  const [pnEscalation, setPnEscalation] = useState(false);
  const [pnSyncNursing, setPnSyncNursing] = useState<"" | "true" | "false">("");

  // Blood request form (2-step BBK intake OR link existing submission UUID)
  const [brMode, setBrMode] = useState<"intake_and_link" | "link_existing">("intake_and_link");
  const [brComponent, setBrComponent] = useState("Packed Red Blood Cells (PRBC)");
  const [brQuantity, setBrQuantity] = useState("1");
  const [brIndCat, setBrIndCat] = useState("surgical_standby");
  const [brIndication, setBrIndication] = useState("");
  const [brPriority, setBrPriority] = useState<"routine" | "urgent">("routine");
  const [brExistingSubId, setBrExistingSubId] = useState("");
  const [brNotes, setBrNotes] = useState("");

  // Charge form
  const [chgNewbornId, setChgNewbornId] = useState("");
  const [chgServiceCode, setChgServiceCode] = useState("");
  const [chgKey, setChgKey] = useState("");
  const [chgQty, setChgQty] = useState("1.000");
  const [chgDesc, setChgDesc] = useState("");

  // Discharge form
  const [dischType, setDischType] = useState("routine");
  const [dischDx, setDischDx] = useState("");
  const [dischCourse, setDischCourse] = useState("");
  const [dischProcedures, setDischProcedures] = useState("");
  const [dischMeds, setDischMeds] = useState("");
  const [dischFollowUpInst, setDischFollowUpInst] = useState("");
  const [dischFollowUpDate, setDischFollowUpDate] = useState("");
  const [dischCondition, setDischCondition] = useState("Stable / Postnatal Discharged");
  const [dischNotes, setDischNotes] = useState("");
  const [dischNbNotes, setDischNbNotes] = useState("");

  useEffect(() => {
    setSection(initialSection);
  }, [initialSection, episodeId]);

  const loadAllDetail = useCallback(async () => {
    setLoading(true);
    setError("");
    setSubErrors({});
    try {
      const ep = await fetchMatEpisodeDetail(episodeId);
      setDetail(ep);
      setEditStatus(ep.status);
      setEditRisk(ep.risk_category);
      setEditGaWeeks(ep.gestational_age_weeks !== null ? String(ep.gestational_age_weeks) : "");
      setEditGaDays(ep.gestational_age_days !== null ? String(ep.gestational_age_days) : "");
      setEditPresentation(ep.presentation || "");
      setEditBloodGroup(ep.maternal_blood_group || "");
      setEditRh(ep.rh_status);
      setEditHighRiskFactors(ep.high_risk_factors || "");
      setEditAntenatalNotes(ep.antenatal_notes || "");

      const nextErrors: Record<string, string> = {};
      const tasks: Promise<void>[] = [];

      if (canViewLabour) {
        tasks.push(
          fetchMatLabourDelivery(episodeId)
            .then((rec) => {
              const target = rec ?? ep.labour_record ?? null;
              setLabour(target);
              if (target) {
                setLabOnset(target.labour_onset_type);
                setLabStartedAt(toIsoDateTimeLocal(target.labour_started_at));
                setLabMembranesAt(toIsoDateTimeLocal(target.membranes_ruptured_at));
                setLabDilationAt(toIsoDateTimeLocal(target.full_dilation_at));
                setLabCompletedAt(toIsoDateTimeLocal(target.delivery_completed_at));
                setLabMode(target.delivery_mode || "");
                setLabOutcome(target.maternal_outcome);
                setLabEbl(target.estimated_blood_loss_ml !== null ? String(target.estimated_blood_loss_ml) : "");
                setLabOxytocin(target.oxytocin_used);
                setLabEpisiotomy(target.episiotomy_performed);
                setLabAnalgesia(target.analgesia_type || "");
                setLabPlacentaComplete(target.placenta_delivered_complete ? "true" : "false");
                setLabThirdStageNotes(target.third_stage_notes || "");
              }
            })
            .catch((e) => {
              nextErrors.labour = extractMatErrorMessage(e);
              setLabour(ep.labour_record ?? null);
            }),
        );
      } else {
        setLabour(ep.labour_record ?? null);
      }

      tasks.push(
        fetchMatEpisodeCharges(episodeId)
          .then((list) => setCharges(list))
          .catch((e) => {
            nextErrors.charges = extractMatErrorMessage(e);
            setCharges(ep.billing_traces ?? []);
          }),
      );

      await Promise.all(tasks);
      setSubErrors(nextErrors);
    } catch (err) {
      setDetail(null);
      setError(extractMatErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [canViewLabour, episodeId]);

  useEffect(() => {
    void loadAllDetail();
  }, [loadAllDetail]);

  async function runAction(fn: () => Promise<string>) {
    setBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      const msg = await fn();
      setActionStatus(msg);
      await loadAllDetail();
      onUpdated();
    } catch (err) {
      setActionError(extractMatErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleUpdateEpisode(e: FormEvent) {
    e.preventDefault();
    if (!detail) return;
    await runAction(async () => {
      const payload: Record<string, unknown> = {
        status: editStatus,
        risk_category: editRisk,
        presentation: editPresentation.trim(),
        rh_status: editRh,
        high_risk_factors: editHighRiskFactors.trim(),
        antenatal_notes: editAntenatalNotes.trim(),
      };
      if (editGaWeeks !== "") payload.gestational_age_weeks = Number(editGaWeeks);
      if (editGaDays !== "") payload.gestational_age_days = Number(editGaDays);
      if (editBloodGroup.trim()) payload.maternal_blood_group = editBloodGroup.trim();
      const updated = await updateMatEpisode(detail.id, payload);
      return `Updated maternity episode ${updated.episode_number} (v${updated.version}).`;
    });
  }

  async function handleUpsertLabour(e: FormEvent) {
    e.preventDefault();
    if (!detail) return;
    if (labPlacentaComplete === "") {
      setActionError("Deliberately select whether placenta delivery is complete before saving.");
      return;
    }
    if (labCompletedAt && !labMode) {
      setActionError("Delivery mode is required when delivery completed time is recorded.");
      return;
    }
    await runAction(async () => {
      const payload: Record<string, unknown> = {
        labour_onset_type: labOnset,
        oxytocin_used: labOxytocin,
        episiotomy_performed: labEpisiotomy,
        analgesia_type: labAnalgesia.trim(),
        placenta_delivered_complete: labPlacentaComplete === "true",
        third_stage_notes: labThirdStageNotes.trim(),
        maternal_outcome: labOutcome,
      };
      if (labStartedAt) payload.labour_started_at = labStartedAt;
      if (labMembranesAt) payload.membranes_ruptured_at = labMembranesAt;
      if (labDilationAt) payload.full_dilation_at = labDilationAt;
      if (labCompletedAt) payload.delivery_completed_at = labCompletedAt;
      if (labMode) payload.delivery_mode = labMode;
      if (labEbl !== "") payload.estimated_blood_loss_ml = Number(labEbl);
      if (labDeliveredById.trim()) payload.delivered_by_id = labDeliveredById.trim();

      const rec = await upsertMatLabourDelivery(detail.id, payload);
      return `Saved labour & delivery record ${rec.delivery_number}.`;
    });
  }

  async function handleRegisterNewborn(e: FormEvent) {
    e.preventDefault();
    if (!detail) return;
    const payload: Record<string, unknown> = {
      birth_order: Number(nbBirthOrder),
      plurality_total: Number(nbPlurality),
      delivery_outcome: nbOutcome,
      sex: nbSex,
      vitamin_k_given: nbVitK,
      bcg_given: nbBcg,
      opv_zero_given: nbOpv0,
      hep_b_zero_given: nbHepB0,
      feeding_initiated: nbFeeding,
      care_status: nbCareStatus,
      resuscitation_notes: nbResuscNotes.trim(),
    };
    if (nbFirstName.trim()) payload.baby_first_name = nbFirstName.trim();
    if (nbDeliveredAt) payload.delivered_at = nbDeliveredAt;
    if (nbWeightG !== "") payload.birth_weight_grams = Number(nbWeightG);
    if (nbLengthCm !== "") payload.birth_length_cm = nbLengthCm;
    if (nbHcCm !== "") payload.head_circumference_cm = nbHcCm;
    if (nbApgar1 !== "") payload.apgar_1_min = Number(nbApgar1);
    if (nbApgar5 !== "") payload.apgar_5_min = Number(nbApgar5);
    if (nbCribBedId.trim()) payload.crib_bed_id = nbCribBedId.trim();
    if (nbServiceCode.trim()) payload.service_code = nbServiceCode.trim();

    const scope = `mat_register_nb_${detail.id}`;
    const key = getKey(scope, payload);
    await runAction(async () => {
      const nb = await registerMatNewborn(detail.id, payload, key);
      resetKey(scope);
      setNbFirstName("");
      setNbResuscNotes("");
      return `Registered newborn ${nb.newborn_record_number} (UHID ${nb.newborn_uhid}).`;
    });
  }

  async function handleRecordPostnatal(e: FormEvent) {
    e.preventDefault();
    if (!detail) return;
    if (pnSubjectType === "newborn" && !pnNewbornId) {
      setActionError("Select a registered newborn for a newborn postnatal assessment.");
      return;
    }
    if (pnSubjectType === "newborn" && pnCordClean === "") {
      setActionError("Explicitly confirm umbilical cord status before recording a newborn check.");
      return;
    }
    if (pnSyncNursing === "") {
      setActionError("Explicitly select whether to synchronize this check into Nursing assessments.");
      return;
    }

    await runAction(async () => {
      const payload: Record<string, unknown> = {
        subject_type: pnSubjectType,
        escalation_needed: pnEscalation,
        sync_to_nursing: pnSyncNursing === "true",
        fundus_status: pnFundus.trim(),
        lochia_status: pnLochia.trim(),
        wound_status: pnWound.trim(),
        newborn_jaundice_checked: pnJaundiceChecked,
        newborn_cord_clean: pnCordClean === "true",
        feeding_adequacy_notes: pnFeedingNotes.trim(),
        clinical_observations: pnObservations.trim(),
      };
      if (pnSubjectType === "newborn") payload.newborn_id = pnNewbornId;
      if (pnTemp !== "") payload.temperature_c = pnTemp;
      if (pnPulse !== "") payload.pulse_bpm = Number(pnPulse);
      if (pnRr !== "") payload.respiratory_rate = Number(pnRr);
      if (pnSbp !== "") payload.systolic_bp_mmhg = Number(pnSbp);
      if (pnDbp !== "") payload.diastolic_bp_mmhg = Number(pnDbp);
      if (pnSpo2 !== "") payload.spo2_percent = pnSpo2;

      const chk = await recordMatPostnatalCheck(detail.id, payload);
      setPnObservations("");
      setPnFeedingNotes("");
      return `Recorded postnatal check ${chk.check_number}.`;
    });
  }

  async function handleBloodRequest(e: FormEvent) {
    e.preventDefault();
    if (!detail) return;

    if (brMode === "link_existing") {
      if (!brExistingSubId.trim()) {
        setActionError("Enter the existing Blood Bank submission UUID.");
        return;
      }
      const linkPayload = {
        component: brComponent.trim(),
        quantity: Number(brQuantity),
        indication_category: brIndCat,
        indication: brIndication.trim(),
        priority: brPriority,
        submission_id: brExistingSubId.trim(),
        notes: brNotes.trim(),
      };
      const linkScope = `mat_blood_link_${detail.id}`;
      const key = getKey(linkScope, linkPayload);
      await runAction(async () => {
        const linked = await linkMatBloodRequest(detail.id, linkPayload, key);
        resetKey(linkScope);
        setBrIndication("");
        setBrNotes("");
        setBrExistingSubId("");
        return `Linked BBK blood request (${linked.component} × ${linked.quantity}, status: ${linked.status}).`;
      });
      return;
    }

    // Two-step BBK intake -> Maternity link with stable submission_id & Idempotency-Key across retries
    const intakeFingerprint = {
      episode_id: detail.id,
      encounter: detail.encounter,
      component: brComponent.trim(),
      quantity: Number(brQuantity),
      indication: brIndication.trim(),
      priority: brPriority,
    };
    const subScope = `mat_bbk_submission_${detail.id}`;
    const submissionId = getKey(subScope, intakeFingerprint);

    const linkPayload = {
      component: brComponent.trim(),
      quantity: Number(brQuantity),
      indication_category: brIndCat,
      indication: brIndication.trim(),
      priority: brPriority,
      submission_id: submissionId,
      notes: brNotes.trim(),
    };
    const linkScope = `mat_blood_link_${detail.id}`;
    const idemKey = getKey(linkScope, linkPayload);

    setBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      await submitBbkEncounterBloodRequest(detail.encounter, {
        component: brComponent.trim(),
        quantity: Number(brQuantity),
        indication: brIndication.trim(),
        priority: brPriority,
        submission_id: submissionId,
      });
      const linked = await linkMatBloodRequest(detail.id, linkPayload, idemKey);
      resetKey(subScope);
      resetKey(linkScope);
      setBrIndication("");
      setBrNotes("");
      setActionStatus(
        `Submitted to Blood Bank intake and linked (${linked.component} × ${linked.quantity}, status: ${linked.status}).`,
      );
      await loadAllDetail();
      onUpdated();
    } catch (err) {
      const code = extractMatErrorCode(err);
      const msg = extractMatErrorMessage(err);
      if (
        code === "AUTH_PERMISSION_DENIED" ||
        code === "PERMISSION_DENIED" ||
        msg.toLowerCase().includes("workspace") ||
        msg.toLowerCase().includes("authorized")
      ) {
        setActionError(
          `Blood Bank intake step requires Doctor workspace ('doctor' / R-03 / FR-OPD:encounter:update): ${msg}. Submit in Doctor Blood Bank intake first, then switch to 'Link existing BBK submission UUID' below.`,
        );
      } else {
        setActionError(msg);
      }
    } finally {
      setBusy(false);
    }
  }

  async function handlePostCharge(e: FormEvent) {
    e.preventDefault();
    if (!detail) return;
    const payload: Record<string, unknown> = {
      service_code: chgServiceCode.trim(),
      charge_key: chgKey.trim(),
      quantity: chgQty.trim() || "1.000",
      description: chgDesc.trim(),
    };
    if (chgNewbornId) payload.newborn_id = chgNewbornId;

    const scope = `mat_charge_${detail.id}`;
    const key = getKey(scope, payload);
    await runAction(async () => {
      const tr = await postMatCharge(detail.id, payload, key);
      resetKey(scope);
      setChgKey("");
      setChgDesc("");
      return `Posted charge ${tr.charge_key} (${tr.service_code}).`;
    });
  }

  async function handleDischarge(e: FormEvent) {
    e.preventDefault();
    if (!detail) return;
    const payload: Record<string, unknown> = {
      discharge_type: dischType,
      final_diagnosis: dischDx.trim(),
      hospital_course: dischCourse.trim(),
      procedures_performed: dischProcedures.trim(),
      discharge_medications_note: dischMeds.trim(),
      follow_up_instructions: dischFollowUpInst.trim(),
      condition_at_discharge: dischCondition.trim(),
      discharge_notes: dischNotes.trim(),
      newborn_discharge_notes: dischNbNotes.trim(),
    };
    if (dischFollowUpDate) payload.follow_up_date = dischFollowUpDate;

    const scope = `mat_discharge_${detail.id}`;
    const key = getKey(scope, payload);
    await runAction(async () => {
      const updated = await dischargeMatEpisode(detail.id, payload, key);
      resetKey(scope);
      return `Discharged maternity episode ${updated.episode_number} (${updated.status}).`;
    });
  }

  if (loading) {
    return <LoadingState message="Loading maternity clinical episode…" />;
  }
  if (error) {
    return <ErrorState message={error} onRetry={() => void loadAllDetail()} />;
  }
  if (!detail) {
    return (
      <EmptyState
        title="Maternity episode unavailable"
        description="Select another maternity episode from the list."
      />
    );
  }

  const isTerminal = TERMINAL_EPISODE_STATUSES.has(detail.status);

  return (
    <Card className="space-y-4 border-pink-300">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line pb-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-bold">
              {detail.episode_number} · {detail.mother_name}
            </h3>
            <StatusBadge
              label={detail.status}
              tone={detail.status === "cancelled" ? "error" : detail.status === "discharged" ? "ok" : "neutral"}
            />
            <StatusBadge
              label={detail.risk_category}
              tone={
                detail.risk_category === "critical"
                  ? "error"
                  : detail.risk_category === "high_risk" || detail.risk_category === "moderate_risk"
                    ? "warn"
                    : "ok"
              }
            />
          </div>
          <p className="mt-1 text-sm text-muted">
            Mother UHID: <strong className="font-mono">{detail.mother_uhid}</strong> · Admission:{" "}
            <strong>{detail.admission_number}</strong> · Obstetrician: <strong>{detail.obstetrician_name}</strong> ·
            G{detail.gravida} P{detail.para} L{detail.living_children} A{detail.abortions} · Bed:{" "}
            <strong>{detail.current_bed_code || "Unassigned"}</strong>
          </p>
        </div>
        <div className="flex gap-2">
          <Button type="button" variant="secondary" onClick={() => void loadAllDetail()}>
            Refresh episode
          </Button>
          <Button type="button" variant="secondary" onClick={onClose}>
            Back to episodes
          </Button>
        </div>
      </div>

      <nav className="flex flex-wrap gap-2" aria-label="Maternity episode sections">
        {(
          [
            ["overview", "Episode & Antenatal"],
            ["labour", "Labour & Delivery"],
            ["newborns", `Newborns (${detail.newborns.length})`],
            ["postnatal", `Postnatal Checks (${detail.postnatal_checks.length})`],
            ["blood", `Blood Requests (${detail.blood_requests.length})`],
            ["billing", `Billing Trace (${charges.length})`],
            ["discharge", "Discharge"],
          ] as Array<[EpisodeSection, string]>
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-current={section === key ? "page" : undefined}
            className={`rounded-full border px-3 py-1 text-xs font-semibold transition-colors ${
              section === key
                ? "border-primary bg-primary text-primary-foreground shadow-sm"
                : "border-line bg-surface text-ink hover:bg-canvas"
            }`}
            onClick={() => setSection(key)}
          >
            {label}
          </button>
        ))}
      </nav>

      {actionStatus && (
        <p role="status" className="rounded-lg border border-emerald-300 bg-emerald-50 p-2 text-sm text-emerald-900">
          {actionStatus}
        </p>
      )}
      {actionError && (
        <p role="alert" className="rounded-lg border border-red-300 bg-red-50 p-2 text-sm text-red-900">
          {actionError}
        </p>
      )}

      {section === "overview" && (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 text-sm">
            <div className="rounded-lg border border-line p-3">
              <p className="text-xs text-muted">Gestation &amp; EDD</p>
              <p className="mt-1 font-medium">
                {detail.gestational_age_weeks !== null ? `${detail.gestational_age_weeks}w ${detail.gestational_age_days ?? 0}d` : "—"}
              </p>
              <p className="text-xs text-muted">EDD: {detail.edd_date || "—"} · Fetus expected: {detail.fetus_count_expected}</p>
            </div>
            <div className="rounded-lg border border-line p-3">
              <p className="text-xs text-muted">Blood Group &amp; Rh</p>
              <p className="mt-1 font-medium">{detail.maternal_blood_group || "Unknown"}</p>
              <p className="text-xs text-muted">Rh: {detail.rh_status}</p>
            </div>
            <div className="rounded-lg border border-line p-3">
              <p className="text-xs text-muted">Admission Indication</p>
              <p className="mt-1 font-medium">{detail.admission_indication}</p>
              <p className="text-xs text-muted">Presentation: {detail.presentation || "—"}</p>
            </div>
            <div className="rounded-lg border border-line p-3">
              <p className="text-xs text-muted">Cross-Module Clinical Context</p>
              <p className="mt-1 text-xs text-muted">
                Prescriptions (RX/PHM) &amp; Lab investigations (LAB) are managed in their dedicated modules (`RX` / `LAB`); no auto-prescribed medications are generated here.
              </p>
            </div>
          </div>

          {canUpdateAdmission && !isTerminal && (
            <form className="space-y-3 rounded-xl border border-line p-4" onSubmit={handleUpdateEpisode}>
              <h4 className="font-semibold">Update Antenatal Context &amp; Obstetric Risk</h4>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <label className="text-sm">
                  Episode status (forward progression only)
                  <select
                    aria-label="Episode status update"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={editStatus}
                    onChange={(e) => setEditStatus(e.target.value as MaternityEpisodeStatusValue)}
                  >
                    <option
                      value="antenatal_admitted"
                      disabled={detail.status !== "antenatal_admitted"}
                    >
                      Antenatal Admitted
                    </option>
                    <option
                      value="in_labour"
                      disabled={detail.status === "delivered_postnatal"}
                    >
                      In Labour / Delivery Room
                    </option>
                    <option value="delivered_postnatal">Delivered / Postnatal</option>
                  </select>
                </label>
                <label className="text-sm">
                  Risk category
                  <select
                    aria-label="Episode risk category update"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={editRisk}
                    onChange={(e) => setEditRisk(e.target.value as MaternityRiskCategoryValue)}
                  >
                    <option value="low_risk">Low Risk</option>
                    <option value="moderate_risk">Moderate Risk</option>
                    <option value="high_risk">High Risk (triggers alert)</option>
                    <option value="critical">Critical Escalation (triggers urgent alert)</option>
                  </select>
                </label>
                <label className="text-sm">
                  Gestational age (weeks)
                  <input
                    type="number"
                    min={0}
                    max={45}
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={editGaWeeks}
                    onChange={(e) => setEditGaWeeks(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Additional days (0–6)
                  <input
                    type="number"
                    min={0}
                    max={6}
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={editGaDays}
                    onChange={(e) => setEditGaDays(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Presentation
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={editPresentation}
                    onChange={(e) => setEditPresentation(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Maternal blood group
                  <select
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={editBloodGroup}
                    onChange={(e) => setEditBloodGroup(e.target.value)}
                  >
                    <option value="">Unknown / keep</option>
                    {["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"].map((bg) => (
                      <option key={bg} value={bg}>
                        {bg}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="text-sm">
                  Rh status
                  <select
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={editRh}
                    onChange={(e) => setEditRh(e.target.value as "positive" | "negative" | "unknown")}
                  >
                    <option value="positive">Positive</option>
                    <option value="negative">Negative</option>
                    <option value="unknown">Unknown</option>
                  </select>
                </label>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="text-sm">
                  High-risk factors
                  <textarea
                    className="mt-1 min-h-20 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={editHighRiskFactors}
                    onChange={(e) => setEditHighRiskFactors(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Antenatal clinical notes
                  <textarea
                    className="mt-1 min-h-20 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={editAntenatalNotes}
                    onChange={(e) => setEditAntenatalNotes(e.target.value)}
                  />
                </label>
              </div>
              <Button type="submit" disabled={busy}>
                {busy ? "Saving episode…" : "Save episode context"}
              </Button>
            </form>
          )}
        </div>
      )}

      {section === "labour" && (
        <div className="space-y-4">
          {subErrors.labour && (
            <p role="alert" className="rounded-lg border border-red-300 bg-red-50 p-2 text-sm text-red-900">
              {subErrors.labour}
            </p>
          )}
          {!labour ? (
            <EmptyState
              title="No labour or delivery record yet"
              description="Record intrapartum onset or delivery completion details below."
            />
          ) : (
            <Card className="space-y-2 p-4 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="font-semibold">
                  {labour.delivery_number} · {labour.labour_onset_type}
                </h4>
                <StatusBadge
                  label={labour.maternal_outcome}
                  tone={labour.maternal_outcome === "stable" ? "ok" : "warn"}
                />
              </div>
              <p>
                Mode: <strong>{labour.delivery_mode || "In progress"}</strong> · Blood Loss:{" "}
                <strong>{labour.estimated_blood_loss_ml !== null ? `${labour.estimated_blood_loss_ml} mL` : "—"}</strong> ·
                Placenta Complete: <strong>{labour.placenta_delivered_complete ? "Yes" : "No"}</strong>
              </p>
              <p className="text-xs text-muted">
                Labour started: {new Date(labour.labour_started_at).toLocaleString()}
                {labour.delivery_completed_at
                  ? ` · Delivered: ${new Date(labour.delivery_completed_at).toLocaleString()}`
                  : ""}
                {labour.emr_clinical_note ? ` · EMR Note ID: ${labour.emr_clinical_note}` : ""}
                {labour.ipd_progress_note ? ` · IPD Note ID: ${labour.ipd_progress_note}` : ""}
              </p>
              {labour.third_stage_notes && <p className="text-xs">{labour.third_stage_notes}</p>}
            </Card>
          )}

          {canWriteLabour && !isTerminal && (
            <form className="space-y-3 rounded-xl border border-line p-4" onSubmit={handleUpsertLabour}>
              <h4 className="font-semibold">Record / Update Labour &amp; Delivery Outcome</h4>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                <label className="text-sm">
                  Labour onset *
                  <select
                    aria-label="Labour onset"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={labOnset}
                    onChange={(e) => setLabOnset(e.target.value)}
                    required
                  >
                    <option value="spontaneous">Spontaneous</option>
                    <option value="induced">Induced</option>
                    <option value="elective_caesarean">Elective Caesarean</option>
                    <option value="emergency_caesarean">Emergency Caesarean</option>
                    <option value="precipitate">Precipitate</option>
                  </select>
                </label>
                <label className="text-sm">
                  Labour started at
                  <input
                    aria-label="Labour started at"
                    type="datetime-local"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={labStartedAt}
                    onChange={(e) => setLabStartedAt(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Membranes ruptured at
                  <input
                    aria-label="Membranes ruptured at"
                    type="datetime-local"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={labMembranesAt}
                    onChange={(e) => setLabMembranesAt(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Full dilation at
                  <input
                    aria-label="Full dilation at"
                    type="datetime-local"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={labDilationAt}
                    onChange={(e) => setLabDilationAt(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Delivery completed at
                  <input
                    aria-label="Delivery completed at"
                    type="datetime-local"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={labCompletedAt}
                    onChange={(e) => setLabCompletedAt(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Delivery mode {labCompletedAt ? "*" : ""}
                  <select
                    aria-label="Delivery mode"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={labMode}
                    onChange={(e) => setLabMode(e.target.value)}
                    required={Boolean(labCompletedAt)}
                  >
                    <option value="">In progress / select mode…</option>
                    <option value="normal_vaginal">Normal Vaginal (NVD)</option>
                    <option value="assisted_vaginal_vacuum">Assisted Vaginal (Vacuum)</option>
                    <option value="assisted_vaginal_forceps">Assisted Vaginal (Forceps)</option>
                    <option value="lscs_elective">Elective LSCS</option>
                    <option value="lscs_emergency">Emergency LSCS</option>
                    <option value="vbac">VBAC</option>
                  </select>
                </label>
                <label className="text-sm">
                  Maternal outcome *
                  <select
                    aria-label="Maternal outcome"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={labOutcome}
                    onChange={(e) => setLabOutcome(e.target.value)}
                    required
                  >
                    <option value="stable">Stable</option>
                    <option value="postpartum_hemorrhage">Postpartum Hemorrhage (PPH)</option>
                    <option value="preeclampsia_escalation">Severe Pre-eclampsia / Eclampsia</option>
                    <option value="icu_transfer_needed">ICU Transfer Indicated</option>
                    <option value="expired">Maternal Mortality</option>
                  </select>
                </label>
                <label className="text-sm">
                  Placenta delivered complete *
                  <select
                    aria-label="Placenta delivered complete"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={labPlacentaComplete}
                    onChange={(e) => setLabPlacentaComplete(e.target.value as "" | "true" | "false")}
                    required
                  >
                    <option value="">Confirm placenta status…</option>
                    <option value="true">Yes — Placenta delivered complete</option>
                    <option value="false">No — Retained / incomplete</option>
                  </select>
                </label>
                <label className="text-sm">
                  Estimated blood loss (mL)
                  <input
                    aria-label="Estimated blood loss (mL)"
                    type="number"
                    min={0}
                    max={15000}
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={labEbl}
                    onChange={(e) => setLabEbl(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Delivered by (Obstetrician)
                  {!doctorLookupUnavailable && doctors.length > 0 ? (
                    <select
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={labDeliveredById}
                      onChange={(e) => setLabDeliveredById(e.target.value)}
                    >
                      <option value="">Attending obstetrician ({detail.obstetrician_name})</option>
                      {doctors.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      placeholder={doctorLookupError ? `Doctor lookup restricted (${doctorLookupError})` : "Optional Doctor UUID"}
                      value={labDeliveredById}
                      onChange={(e) => setLabDeliveredById(e.target.value)}
                    />
                  )}
                </label>
                <label className="text-sm">
                  Analgesia type
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={labAnalgesia}
                    onChange={(e) => setLabAnalgesia(e.target.value)}
                  />
                </label>
              </div>
              <div className="flex flex-wrap gap-4 text-sm">
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={labOxytocin} onChange={(e) => setLabOxytocin(e.target.checked)} />
                  Oxytocin administered
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={labEpisiotomy} onChange={(e) => setLabEpisiotomy(e.target.checked)} />
                  Episiotomy performed
                </label>
              </div>
              <label className="block text-sm">
                Third-stage notes
                <textarea
                  className="mt-1 min-h-20 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  value={labThirdStageNotes}
                  onChange={(e) => setLabThirdStageNotes(e.target.value)}
                />
              </label>
              <Button type="submit" disabled={busy}>
                {busy ? "Saving labour record…" : "Save labour & delivery record"}
              </Button>
            </form>
          )}
        </div>
      )}

      {section === "newborns" && (
        <div className="space-y-4">
          {!canViewNewborn ? (
            <EmptyState
              title="Newborn access restricted"
              description="Your active FR-MAT role grant separates maternal care from newborn records."
            />
          ) : detail.newborns.length === 0 ? (
            <EmptyState
              title="No newborns registered on this episode"
              description="Register newborns linked to this maternal delivery below."
            />
          ) : (
            <div className="space-y-2">
              {detail.newborns.map((nb) => (
                <Card key={nb.id} className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm">
                  <div>
                    <p className="font-semibold">
                      {nb.newborn_record_number} · {nb.newborn_name} (UHID <span className="font-mono">{nb.newborn_uhid}</span>)
                    </p>
                    <p className="text-xs text-muted">
                      Order #{nb.birth_order}/{nb.plurality_total} · Outcome: {nb.delivery_outcome} · Weight:{" "}
                      {nb.birth_weight_grams ? `${nb.birth_weight_grams} g` : "—"} · APGAR: {nb.apgar_1_min ?? "—"}/{nb.apgar_5_min ?? "—"}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge label={nb.care_status} tone={nb.care_status === "nicu_admitted" ? "warn" : "ok"} />
                    <Button type="button" variant="secondary" onClick={() => onSelectNewborn(nb.id)}>
                      Open newborn detail
                    </Button>
                  </div>
                </Card>
              ))}
            </div>
          )}

          {canCreateNewborn && !isTerminal && (
            <form className="space-y-3 rounded-xl border border-line p-4" onSubmit={handleRegisterNewborn}>
              <h4 className="font-semibold">Atomically Register Newborn &amp; Allocate UHID</h4>
              {bedLookupUnavailable && bedLookupError && (
                <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-300 bg-amber-50 p-2 text-xs text-amber-950">
                  <span>Crib bed lookup restricted/failed (`/beds/`): {bedLookupError}</span>
                  <Button type="button" variant="secondary" className="px-2 py-1 text-xs" onClick={onRetryBedLookup}>
                    Retry bed lookup
                  </Button>
                </div>
              )}
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <label className="text-sm">
                  Birth order *
                  <input
                    aria-label="Newborn birth order"
                    type="number"
                    min={1}
                    max={8}
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={nbBirthOrder}
                    onChange={(e) => setNbBirthOrder(e.target.value)}
                    required
                  />
                </label>
                <label className="text-sm">
                  Total plurality *
                  <input
                    aria-label="Total plurality"
                    type="number"
                    min={1}
                    max={8}
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={nbPlurality}
                    onChange={(e) => setNbPlurality(e.target.value)}
                    required
                  />
                </label>
                <label className="text-sm">
                  Baby first name
                  <input
                    aria-label="Baby first name"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    placeholder="Auto-named Baby of Mother if blank"
                    value={nbFirstName}
                    onChange={(e) => setNbFirstName(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Delivery outcome *
                  <select
                    aria-label="Newborn delivery outcome"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={nbOutcome}
                    onChange={(e) => setNbOutcome(e.target.value)}
                  >
                    <option value="live_birth">Live Birth</option>
                    <option value="neonatal_resuscitation_required">Live Birth (Resuscitation Required)</option>
                    <option value="stillbirth_fresh">Fresh Stillbirth</option>
                    <option value="stillbirth_macerated">Macerated Stillbirth</option>
                  </select>
                </label>
                <label className="text-sm">
                  Sex
                  <select
                    aria-label="Newborn sex"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={nbSex}
                    onChange={(e) => setNbSex(e.target.value)}
                  >
                    <option value="unspecified">Unspecified</option>
                    <option value="female">Female</option>
                    <option value="male">Male</option>
                    <option value="other">Other</option>
                  </select>
                </label>
                <label className="text-sm">
                  Birth weight (g)
                  <input
                    aria-label="Birth weight (grams)"
                    type="number"
                    min={200}
                    max={8000}
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={nbWeightG}
                    onChange={(e) => setNbWeightG(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  APGAR 1 min (0–10)
                  <input
                    aria-label="APGAR 1 minute"
                    type="number"
                    min={0}
                    max={10}
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={nbApgar1}
                    onChange={(e) => setNbApgar1(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  APGAR 5 min (0–10)
                  <input
                    aria-label="APGAR 5 minute"
                    type="number"
                    min={0}
                    max={10}
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={nbApgar5}
                    onChange={(e) => setNbApgar5(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Length (cm)
                  <input
                    type="number"
                    step="0.1"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={nbLengthCm}
                    onChange={(e) => setNbLengthCm(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Head circumference (cm)
                  <input
                    type="number"
                    step="0.1"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={nbHcCm}
                    onChange={(e) => setNbHcCm(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Delivered at
                  <input
                    type="datetime-local"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={nbDeliveredAt}
                    onChange={(e) => setNbDeliveredAt(e.target.value)}
                  />
                </label>
                <label className="text-sm">
                  Crib bed
                  {!bedLookupUnavailable && beds.length > 0 ? (
                    <select
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={nbCribBedId}
                      onChange={(e) => setNbCribBedId(e.target.value)}
                    >
                      <option value="">No crib bed assigned</option>
                      {beds.map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      placeholder="Clean crib bed UUID (optional)"
                      value={nbCribBedId}
                      onChange={(e) => setNbCribBedId(e.target.value)}
                    />
                  )}
                </label>
                <label className="text-sm">
                  Feeding initiated
                  <select
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={nbFeeding}
                    onChange={(e) => setNbFeeding(e.target.value)}
                  >
                    <option value="breastfeeding">Breastfeeding</option>
                    <option value="expressed_breastmilk">Expressed breast milk</option>
                    <option value="formula_medically_indicated">Formula (medically indicated)</option>
                    <option value="npo_nicu">NPO / NICU support</option>
                  </select>
                </label>
                <label className="text-sm">
                  Initial care status
                  <select
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={nbCareStatus}
                    onChange={(e) => setNbCareStatus(e.target.value as NewbornCareStatusValue)}
                  >
                    <option value="rooming_in_stable">Rooming-in stable</option>
                    <option value="observation_nursery">Observation nursery</option>
                    <option value="nicu_admitted">NICU admitted</option>
                  </select>
                </label>
                <label className="text-sm">
                  Approved birth care service code
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    placeholder="Optional (e.g. MAT-NB-CARE)"
                    value={nbServiceCode}
                    onChange={(e) => setNbServiceCode(e.target.value)}
                  />
                </label>
              </div>
              <div className="flex flex-wrap gap-4 text-sm">
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={nbVitK} onChange={(e) => setNbVitK(e.target.checked)} />
                  Vitamin K administered
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={nbBcg} onChange={(e) => setNbBcg(e.target.checked)} />
                  BCG administered
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={nbOpv0} onChange={(e) => setNbOpv0(e.target.checked)} />
                  OPV zero administered
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={nbHepB0} onChange={(e) => setNbHepB0(e.target.checked)} />
                  Hep B birth dose administered
                </label>
              </div>
              <label className="block text-sm">
                Resuscitation / clinical notes
                <textarea
                  className="mt-1 min-h-16 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  value={nbResuscNotes}
                  onChange={(e) => setNbResuscNotes(e.target.value)}
                />
              </label>
              <Button type="submit" disabled={busy}>
                {busy ? "Registering newborn…" : "Register newborn UHID"}
              </Button>
            </form>
          )}
        </div>
      )}

      {section === "postnatal" && (
        <div className="space-y-4">
          {!canViewPostnatal ? (
            <EmptyState
              title="Postnatal checks restricted"
              description="Your active FR-MAT role grant lacks postnatal check view permission."
            />
          ) : detail.postnatal_checks.length === 0 ? (
            <EmptyState
              title="No postnatal checkups recorded for this episode"
              description="Record maternal or newborn postnatal observations below."
            />
          ) : (
            <div className="space-y-2">
              {detail.postnatal_checks.map((chk) => (
                <Card key={chk.id} className="p-3 text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold">
                      {chk.check_number} · {chk.subject_type}
                      {chk.newborn_record_number ? ` (${chk.newborn_record_number})` : ""}
                    </span>
                    <div className="flex gap-2">
                      {chk.escalation_needed && <StatusBadge label="Escalation" tone="error" />}
                      <span className="text-xs text-muted">{new Date(chk.recorded_at).toLocaleString()}</span>
                    </div>
                  </div>
                  <p className="mt-1 text-xs text-muted">
                    Temp: {chk.temperature_c ?? "—"} °C · Pulse: {chk.pulse_bpm ?? "—"} · BP:{" "}
                    {chk.systolic_bp_mmhg ?? "—"}/{chk.diastolic_bp_mmhg ?? "—"} · SpO₂: {chk.spo2_percent ?? "—"}%
                    {chk.nursing_assessment ? ` · Nursing Assessment: ${chk.nursing_assessment}` : ""}
                  </p>
                  {chk.clinical_observations && <p className="mt-1 text-xs">{chk.clinical_observations}</p>}
                </Card>
              ))}
            </div>
          )}

          {canCreatePostnatal && !isTerminal && (
            <form className="space-y-3 rounded-xl border border-line p-4" onSubmit={handleRecordPostnatal}>
              <h4 className="font-semibold">Record Postnatal Checkup</h4>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <label className="text-sm">
                  Assessed subject *
                  <select
                    aria-label="Postnatal subject"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={pnSubjectType}
                    onChange={(e) => setPnSubjectType(e.target.value as "maternal" | "newborn")}
                  >
                    <option value="maternal">Mother</option>
                    {canViewNewborn && <option value="newborn">Newborn</option>}
                  </select>
                </label>
                {pnSubjectType === "newborn" && (
                  <label className="text-sm">
                    Registered newborn *
                    <select
                      aria-label="Postnatal newborn selector"
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={pnNewbornId}
                      onChange={(e) => setPnNewbornId(e.target.value)}
                      required
                    >
                      <option value="">Select registered newborn…</option>
                      {detail.newborns.map((nb) => (
                        <option key={nb.id} value={nb.id}>
                          {nb.newborn_record_number} · {nb.newborn_uhid} (#{nb.birth_order})
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                <label className="text-sm">
                  Temp (°C)
                  <input type="number" step="0.1" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={pnTemp} onChange={(e) => setPnTemp(e.target.value)} />
                </label>
                <label className="text-sm">
                  Pulse (bpm)
                  <input type="number" min={20} max={300} className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={pnPulse} onChange={(e) => setPnPulse(e.target.value)} />
                </label>
                <label className="text-sm">
                  Resp rate
                  <input type="number" min={4} max={80} className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={pnRr} onChange={(e) => setPnRr(e.target.value)} />
                </label>
                <label className="text-sm">
                  Systolic BP
                  <input type="number" min={30} max={300} className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={pnSbp} onChange={(e) => setPnSbp(e.target.value)} />
                </label>
                <label className="text-sm">
                  Diastolic BP
                  <input type="number" min={10} max={250} className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={pnDbp} onChange={(e) => setPnDbp(e.target.value)} />
                </label>
                <label className="text-sm">
                  SpO₂ (%)
                  <input type="number" step="0.1" min={0} max={100} className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={pnSpo2} onChange={(e) => setPnSpo2(e.target.value)} />
                </label>
                {pnSubjectType === "maternal" ? (
                  <>
                    <label className="text-sm">
                      Fundus status
                      <input className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={pnFundus} onChange={(e) => setPnFundus(e.target.value)} />
                    </label>
                    <label className="text-sm">
                      Lochia status
                      <input className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={pnLochia} onChange={(e) => setPnLochia(e.target.value)} />
                    </label>
                    <label className="text-sm">
                      Wound status
                      <input className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={pnWound} onChange={(e) => setPnWound(e.target.value)} />
                    </label>
                  </>
                ) : (
                  <label className="text-sm">
                    Umbilical cord status *
                    <select
                      aria-label="Newborn cord clean status"
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={pnCordClean}
                      onChange={(e) => setPnCordClean(e.target.value as "" | "true" | "false")}
                      required
                    >
                      <option value="">Select cord status…</option>
                      <option value="true">Cord clean &amp; dry</option>
                      <option value="false">Cord discharge / needs review</option>
                    </select>
                  </label>
                )}
                <label className="text-sm">
                  Sync to Nursing assessments *
                  <select
                    aria-label="Sync postnatal check to nursing"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={pnSyncNursing}
                    onChange={(e) => setPnSyncNursing(e.target.value as "" | "true" | "false")}
                    required
                  >
                    <option value="">Select nursing sync…</option>
                    <option value="true">Yes — Create NursingAssessment record</option>
                    <option value="false">No — Keep inside Maternity check log only</option>
                  </select>
                </label>
              </div>
              <div className="flex flex-wrap gap-4 text-sm">
                {pnSubjectType === "newborn" && (
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={pnJaundiceChecked} onChange={(e) => setPnJaundiceChecked(e.target.checked)} />
                    Newborn jaundice assessed
                  </label>
                )}
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={pnEscalation} onChange={(e) => setPnEscalation(e.target.checked)} />
                  Flag urgent clinical escalation
                </label>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="text-sm">
                  Feeding adequacy notes
                  <textarea className="mt-1 min-h-16 w-full rounded-lg border border-line bg-surface px-3 py-2" value={pnFeedingNotes} onChange={(e) => setPnFeedingNotes(e.target.value)} />
                </label>
                <label className="text-sm">
                  Clinical observations
                  <textarea className="mt-1 min-h-16 w-full rounded-lg border border-line bg-surface px-3 py-2" value={pnObservations} onChange={(e) => setPnObservations(e.target.value)} />
                </label>
              </div>
              <Button type="submit" disabled={busy}>
                {busy ? "Recording checkup…" : "Record postnatal check"}
              </Button>
            </form>
          )}
        </div>
      )}

      {section === "blood" && (
        <div className="space-y-4">
          <div role="status" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
            <strong>Blood Bank Governance Boundary:</strong> Cross-matching and unit issue remain blocked (`424 BBK_FULFILLMENT_UNAVAILABLE`) pending clinical transfusion approval. Blood requests submitted via FR-BBK intake link here as `pending_review`.
          </div>
          {!canViewBlood ? (
            <EmptyState title="Blood requests restricted" description="FR-MAT:blood_request:view is required." />
          ) : detail.blood_requests.length === 0 ? (
            <EmptyState title="No obstetric blood requests linked" description="Submit or link a blood request below." />
          ) : (
            <div className="space-y-2">
              {detail.blood_requests.map((br) => (
                <Card key={br.id} className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm">
                  <div>
                    <p className="font-semibold">
                      {br.component} × {br.quantity} ({br.indication_category})
                    </p>
                    <p className="text-xs text-muted">
                      Indication: {br.indication} · Submission UUID: <span className="font-mono">{br.submission_id}</span>
                    </p>
                  </div>
                  <div className="flex gap-2">
                    <StatusBadge label={br.priority} tone={br.priority === "urgent" ? "warn" : "neutral"} />
                    <StatusBadge label={br.status} tone="warn" />
                  </div>
                </Card>
              ))}
            </div>
          )}

          {canCreateBlood && !isTerminal && (
            <form className="space-y-3 rounded-xl border border-line p-4" onSubmit={handleBloodRequest}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="font-semibold">Obstetric Blood Bank Request Intake &amp; Link</h4>
                <select
                  aria-label="Blood request submission mode"
                  className="rounded-lg border border-line bg-surface px-3 py-1.5 text-xs"
                  value={brMode}
                  onChange={(e) => setBrMode(e.target.value as "intake_and_link" | "link_existing")}
                >
                  <option value="intake_and_link">Submit to BBK intake &amp; link to episode (2-step)</option>
                  <option value="link_existing">Link existing BBK submission UUID</option>
                </select>
              </div>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                <label className="text-sm">
                  Component *
                  <input aria-label="Blood component" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={brComponent} onChange={(e) => setBrComponent(e.target.value)} required />
                </label>
                <label className="text-sm">
                  Units requested *
                  <input aria-label="Blood units requested" type="number" min={1} max={20} className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={brQuantity} onChange={(e) => setBrQuantity(e.target.value)} required />
                </label>
                <label className="text-sm">
                  Priority *
                  <select aria-label="Blood priority" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={brPriority} onChange={(e) => setBrPriority(e.target.value as "routine" | "urgent")}>
                    <option value="routine">Routine</option>
                    <option value="urgent">Urgent</option>
                  </select>
                </label>
                <label className="text-sm">
                  Obstetric indication category *
                  <select className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={brIndCat} onChange={(e) => setBrIndCat(e.target.value)}>
                    <option value="surgical_standby">Surgical standby</option>
                    <option value="pph">Postpartum hemorrhage</option>
                    <option value="placenta_previa">Placenta previa / abruption</option>
                    <option value="anaemia_severe">Severe anaemia</option>
                    <option value="other">Other</option>
                  </select>
                </label>
                {brMode === "link_existing" && (
                  <label className="text-sm sm:col-span-2">
                    Existing BBK submission UUID *
                    <input
                      aria-label="Existing BBK submission UUID"
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      placeholder="Exact submission_id UUID returned by FR-BBK intake"
                      value={brExistingSubId}
                      onChange={(e) => setBrExistingSubId(e.target.value)}
                      required
                    />
                  </label>
                )}
              </div>
              <label className="block text-sm">
                Clinical indication *
                <textarea aria-label="Blood clinical indication" className="mt-1 min-h-16 w-full rounded-lg border border-line bg-surface px-3 py-2" value={brIndication} onChange={(e) => setBrIndication(e.target.value)} required />
              </label>
              <label className="block text-sm">
                Maternity notes
                <input className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={brNotes} onChange={(e) => setBrNotes(e.target.value)} />
              </label>
              <Button type="submit" disabled={busy}>
                {busy
                  ? "Submitting blood request…"
                  : brMode === "intake_and_link"
                    ? "Submit to BBK & link to episode"
                    : "Link existing BBK request"}
              </Button>
            </form>
          )}
        </div>
      )}

      {section === "billing" && (
        <div className="space-y-4">
          {subErrors.charges && (
            <p role="alert" className="rounded-lg border border-red-300 bg-red-50 p-2 text-sm text-red-900">
              {subErrors.charges}
            </p>
          )}
          {charges.length === 0 ? (
            <EmptyState title="No maternity billing traces recorded" description="Post an approved tariff charge below." />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[640px] text-left text-sm">
                <thead>
                  <tr className="border-b border-line text-xs uppercase text-muted">
                    <th className="p-2">Charge Key</th>
                    <th className="p-2">Service</th>
                    <th className="p-2">Qty</th>
                    <th className="p-2">Subject</th>
                    <th className="p-2">Description</th>
                    <th className="p-2">Outbox ID</th>
                  </tr>
                </thead>
                <tbody>
                  {charges.map((ch) => (
                    <tr key={ch.id} className="border-b border-line/70">
                      <td className="p-2 font-mono text-xs">{ch.charge_key}</td>
                      <td className="p-2 font-mono text-xs">{ch.service_code}</td>
                      <td className="p-2">{ch.quantity}</td>
                      <td className="p-2 text-xs">{ch.newborn_record_number || "Mother"}</td>
                      <td className="p-2 text-xs">{ch.description}</td>
                      <td className="p-2 font-mono text-xs">{ch.outbox_event_id}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {canCreateCharge && !isTerminal && (
            <form className="space-y-3 rounded-xl border border-line p-4" onSubmit={handlePostCharge}>
              <h4 className="font-semibold">Post Approved Maternity / Newborn Charge</h4>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <label className="text-sm">
                  Service code *
                  <input aria-label="Billing service code" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={chgServiceCode} onChange={(e) => setChgServiceCode(e.target.value)} required />
                </label>
                <label className="text-sm">
                  Unique charge key *
                  <input aria-label="Unique charge key" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={chgKey} onChange={(e) => setChgKey(e.target.value)} required />
                </label>
                <label className="text-sm">
                  Quantity *
                  <input type="number" step="0.001" min="0.001" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={chgQty} onChange={(e) => setChgQty(e.target.value)} required />
                </label>
                <label className="text-sm">
                  Newborn (if applicable)
                  <select className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={chgNewbornId} onChange={(e) => setChgNewbornId(e.target.value)}>
                    <option value="">Mother episode charge</option>
                    {detail.newborns.map((nb) => (
                      <option key={nb.id} value={nb.id}>
                        {nb.newborn_record_number} · {nb.newborn_uhid}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <label className="block text-sm">
                Charge description *
                <input aria-label="Charge description" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={chgDesc} onChange={(e) => setChgDesc(e.target.value)} required />
              </label>
              <Button type="submit" disabled={busy}>
                {busy ? "Posting charge…" : "Post approved charge"}
              </Button>
            </form>
          )}
        </div>
      )}

      {section === "discharge" && (
        <div className="space-y-4">
          {isTerminal ? (
            <EmptyState
              title={`Episode already ${detail.status}`}
              description={`Discharged at ${detail.discharged_at ? new Date(detail.discharged_at).toLocaleString() : "—"}. ${detail.discharge_notes}`}
            />
          ) : !canDischarge ? (
            <EmptyState
              title="Maternity discharge permission restricted"
              description="FR-MAT:postnatal:release is required to finalize maternal and newborn discharge."
            />
          ) : (
            <form className="space-y-3 rounded-xl border border-line p-4" onSubmit={handleDischarge}>
              <h4 className="font-semibold">Discharge Mother &amp; Rooming-In Newborns</h4>
              <p className="text-xs text-muted">
                Atomically completes IPD inpatient discharge, generates IPD DischargeSummary + EMR summary, releases maternity bed &amp; rooming-in newborn cribs into cleaning, and completes newborn encounters.
              </p>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                <label className="text-sm">
                  Discharge type *
                  <select className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={dischType} onChange={(e) => setDischType(e.target.value)}>
                    <option value="routine">Routine</option>
                    <option value="lama">LAMA</option>
                    <option value="referred">Referred</option>
                    <option value="absconded">Absconded</option>
                    <option value="expired">Expired</option>
                    <option value="transfer_out">Transfer out</option>
                  </select>
                </label>
                <label className="text-sm">
                  Condition at discharge
                  <input className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={dischCondition} onChange={(e) => setDischCondition(e.target.value)} />
                </label>
                <label className="text-sm">
                  Follow-up date
                  <input type="date" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={dischFollowUpDate} onChange={(e) => setDischFollowUpDate(e.target.value)} />
                </label>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="text-sm">
                  Final diagnosis *
                  <textarea aria-label="Final diagnosis" className="mt-1 min-h-16 w-full rounded-lg border border-line bg-surface px-3 py-2" value={dischDx} onChange={(e) => setDischDx(e.target.value)} required />
                </label>
                <label className="text-sm">
                  Hospital course *
                  <textarea aria-label="Hospital course" className="mt-1 min-h-16 w-full rounded-lg border border-line bg-surface px-3 py-2" value={dischCourse} onChange={(e) => setDischCourse(e.target.value)} required />
                </label>
                <label className="text-sm">
                  Procedures performed
                  <textarea className="mt-1 min-h-16 w-full rounded-lg border border-line bg-surface px-3 py-2" value={dischProcedures} onChange={(e) => setDischProcedures(e.target.value)} />
                </label>
                <label className="text-sm">
                  Discharge medication instructions (note only)
                  <textarea className="mt-1 min-h-16 w-full rounded-lg border border-line bg-surface px-3 py-2" value={dischMeds} onChange={(e) => setDischMeds(e.target.value)} />
                </label>
                <label className="text-sm">
                  Follow-up instructions
                  <textarea className="mt-1 min-h-16 w-full rounded-lg border border-line bg-surface px-3 py-2" value={dischFollowUpInst} onChange={(e) => setDischFollowUpInst(e.target.value)} />
                </label>
                <label className="text-sm">
                  Discharge &amp; newborn notes
                  <textarea className="mt-1 min-h-16 w-full rounded-lg border border-line bg-surface px-3 py-2" value={dischNotes} onChange={(e) => { setDischNotes(e.target.value); setDischNbNotes(e.target.value); }} />
                </label>
              </div>
              <Button type="submit" disabled={busy}>
                {busy ? "Finalizing discharge…" : "Finalize maternal & newborn discharge"}
              </Button>
            </form>
          )}
        </div>
      )}
    </Card>
  );
}
