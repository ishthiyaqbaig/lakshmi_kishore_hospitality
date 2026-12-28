import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import {
  extractOtErrorMessage,
  fetchOtSafetyChecklist,
  fetchOtSurgeryDetail,
  updateOtSafetyChecklist,
} from "./api";
import type {
  OtSafetyChecklistRecord,
  OtSurgeryDetailRecord,
  OtSurgeryRecord,
} from "./types";

export function OtChecklistPanel({
  surgeries,
  loadingList,
  listError,
  selectedSurgeryId,
  onSelectSurgeryId,
  canViewSurgeries,
  canViewChecklist,
  canUpdateChecklist,
  onRefreshList,
  onOpenInWorklist,
  onUpdated,
}: {
  surgeries: OtSurgeryRecord[];
  loadingList: boolean;
  listError: string;
  selectedSurgeryId: string | null;
  onSelectSurgeryId: (surgeryId: string) => void;
  canViewSurgeries: boolean;
  canViewChecklist: boolean;
  canUpdateChecklist: boolean;
  onRefreshList: () => void;
  onOpenInWorklist: (surgeryId: string) => void;
  onUpdated: () => void;
}) {
  const effectiveSurgeryId =
    selectedSurgeryId && surgeries.some((s) => s.id === selectedSurgeryId)
      ? selectedSurgeryId
      : (surgeries[0]?.id ?? null);

  const [detail, setDetail] = useState<OtSurgeryDetailRecord | null>(null);
  const [checklist, setChecklist] = useState<OtSafetyChecklistRecord | null>(null);
  const [loadingChecklist, setLoadingChecklist] = useState(false);
  const [checklistError, setChecklistError] = useState("");
  const [submitBusy, setSubmitBusy] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const [submitSuccess, setSubmitSuccess] = useState("");

  const [phase, setPhase] = useState<"sign_in" | "time_out" | "sign_out">("sign_in");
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
  const [notes, setNotes] = useState("");

  const loadChecklistData = useCallback(async () => {
    if (!canViewChecklist || !effectiveSurgeryId) {
      setDetail(null);
      setChecklist(null);
      return;
    }
    setLoadingChecklist(true);
    setChecklistError("");
    try {
      const [detailRes, checklistRes] = await Promise.all([
        fetchOtSurgeryDetail(effectiveSurgeryId),
        fetchOtSafetyChecklist(effectiveSurgeryId),
      ]);
      setDetail(detailRes);
      setChecklist(checklistRes ?? detailRes.safety_checklist ?? null);
    } catch (err) {
      setChecklistError(extractOtErrorMessage(err));
      setDetail(null);
      setChecklist(null);
    } finally {
      setLoadingChecklist(false);
    }
  }, [canViewChecklist, effectiveSurgeryId]);

  useEffect(() => {
    void loadChecklistData();
  }, [loadChecklistData]);

  useEffect(() => {
    setSubmitError("");
    setSubmitSuccess("");
  }, [effectiveSurgeryId]);

  async function handleSubmitPhase(e: FormEvent) {
    e.preventDefault();
    if (!canUpdateChecklist || !effectiveSurgeryId) return;
    setSubmitBusy(true);
    setSubmitError("");
    setSubmitSuccess("");
    const payload: Record<string, unknown> = {
      phase,
      notes: notes.trim(),
    };
    if (phase === "sign_in") {
      payload.identity_site_confirmed = siIdentity;
      payload.consent_confirmed = siConsent;
      payload.allergy_airway_checked = siAllergy;
      payload.anaesthesia_safety_checked = siAnaesth;
    } else if (phase === "time_out") {
      payload.team_introduced = toTeam;
      payload.procedure_site_confirmed = toSite;
      payload.antibiotic_prophylaxis_confirmed = toAntibiotic;
      payload.critical_events_reviewed = toEvents;
      if (toSterileId.trim()) {
        payload.sterile_validation_id = toSterileId.trim();
      }
    } else {
      payload.procedure_recorded = soProc;
      payload.counts_reconciled = soCounts;
      payload.specimens_labelled = soSpecimens;
      payload.equipment_issues_notes = soEquipNotes.trim();
    }
    try {
      const updated = await updateOtSafetyChecklist(effectiveSurgeryId, payload);
      setChecklist(updated);
      setSubmitSuccess(`WHO checklist phase '${phase}' saved.`);
      await loadChecklistData();
      onUpdated();
    } catch (err) {
      setSubmitError(extractOtErrorMessage(err));
    } finally {
      setSubmitBusy(false);
    }
  }

  if (!canViewChecklist) {
    return (
      <EmptyState
        title="WHO safety checklists restricted"
        description="Your active FR-OT grant does not include checklist view permissions."
      />
    );
  }

  if (!canViewSurgeries) {
    return (
      <EmptyState
        title="Surgical case schedule restricted"
        description="FR-OT surgery visibility is required to select a surgical case for checklist review."
      />
    );
  }

  if (loadingList) {
    return <LoadingState message="Loading surgical cases for WHO checklist review…" />;
  }

  if (listError) {
    return <ErrorState message={listError} onRetry={onRefreshList} />;
  }

  if (surgeries.length === 0 || !effectiveSurgeryId) {
    return (
      <EmptyState
        title="No surgical cases available for checklists"
        description="Schedule an Operation Theatre case in Schedule before reviewing or updating WHO safety checklists."
      />
    );
  }

  const activeSummary = surgeries.find((s) => s.id === effectiveSurgeryId);

  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 className="text-lg font-semibold">WHO Surgical Safety Checklists</h2>
            <p className="text-sm text-muted">
              Review Sign-In, Time-Out, and Sign-Out safety gates against live surgical cases without bypassing theatre locks.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="secondary" onClick={() => void loadChecklistData()}>
              Refresh checklist
            </Button>
            <Button
              type="button"
              variant="secondary"
              onClick={() => onOpenInWorklist(effectiveSurgeryId)}
            >
              Open case in Schedule
            </Button>
          </div>
        </div>

        <label className="block text-sm">
          Select surgical case
          <select
            aria-label="Select surgery for checklist"
            className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm"
            value={effectiveSurgeryId}
            onChange={(e) => onSelectSurgeryId(e.target.value)}
          >
            {surgeries.map((s) => (
              <option key={s.id} value={s.id}>
                {s.surgery_number} · {s.patient_name} ({s.patient_uhid}) · {s.procedure_name} [
                {s.status}]
              </option>
            ))}
          </select>
        </label>

        {activeSummary && (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <StatusBadge label={`Status: ${activeSummary.status}`} tone="neutral" />
            <StatusBadge
              label={`Consent: ${activeSummary.consent_verified ? "Verified" : "Pending"}`}
              tone={activeSummary.consent_verified ? "ok" : "warn"}
            />
            <StatusBadge
              label={`Pre-Op: ${activeSummary.preop_assessment_completed ? "Completed" : "Pending"}`}
              tone={activeSummary.preop_assessment_completed ? "ok" : "warn"}
            />
            <StatusBadge
              label={`CSSD: ${activeSummary.cssd_sterile_verified ? "Verified" : "Pending"}`}
              tone={activeSummary.cssd_sterile_verified ? "ok" : "warn"}
            />
            <StatusBadge
              label={`WHO Checklist: ${activeSummary.who_checklist_completed ? "Complete" : "Incomplete"}`}
              tone={activeSummary.who_checklist_completed ? "ok" : "warn"}
            />
          </div>
        )}
      </Card>

      {loadingChecklist ? (
        <LoadingState message="Loading persisted WHO safety checklist…" />
      ) : checklistError ? (
        <ErrorState message={checklistError} onRetry={() => void loadChecklistData()} />
      ) : (
        <>
          <div className="grid gap-3 md:grid-cols-3">
            <Card className="space-y-2 text-sm">
              <div className="flex items-center justify-between gap-2">
                <h3 className="font-semibold">Phase 1 · Sign-In</h3>
                <StatusBadge
                  label={checklist?.sign_in_completed ? "Complete" : "Pending"}
                  tone={checklist?.sign_in_completed ? "ok" : "warn"}
                />
              </div>
              <ul className="space-y-1 text-xs text-muted">
                <li>
                  Identity &amp; site confirmed:{" "}
                  {checklist?.sign_in_identity_site_confirmed ? "Yes" : "No"}
                </li>
                <li>Consent confirmed: {checklist?.sign_in_consent_confirmed ? "Yes" : "No"}</li>
                <li>
                  Allergy &amp; airway checked:{" "}
                  {checklist?.sign_in_allergy_airway_checked ? "Yes" : "No"}
                </li>
                <li>
                  Anaesthesia safety checked:{" "}
                  {checklist?.sign_in_anaesthesia_safety_checked ? "Yes" : "No"}
                </li>
              </ul>
              <p className="text-xs text-muted">
                Recorded:{" "}
                {checklist?.sign_in_at
                  ? new Date(checklist.sign_in_at).toLocaleString()
                  : "Not recorded"}
              </p>
            </Card>

            <Card className="space-y-2 text-sm">
              <div className="flex items-center justify-between gap-2">
                <h3 className="font-semibold">Phase 2 · Time-Out</h3>
                <StatusBadge
                  label={checklist?.time_out_completed ? "Complete" : "Pending"}
                  tone={checklist?.time_out_completed ? "ok" : "warn"}
                />
              </div>
              <ul className="space-y-1 text-xs text-muted">
                <li>Team introduced: {checklist?.time_out_team_introduced ? "Yes" : "No"}</li>
                <li>
                  Procedure &amp; site confirmed:{" "}
                  {checklist?.time_out_procedure_site_confirmed ? "Yes" : "No"}
                </li>
                <li>
                  Antibiotic prophylaxis confirmed:{" "}
                  {checklist?.time_out_antibiotic_prophylaxis_confirmed ? "Yes" : "No"}
                </li>
                <li>
                  Critical events reviewed:{" "}
                  {checklist?.time_out_critical_events_reviewed ? "Yes" : "No"}
                </li>
                <li>
                  Sterile validation ref:{" "}
                  {checklist?.time_out_sterile_batch_verified ?? "Not linked"}
                </li>
              </ul>
              <p className="text-xs text-muted">
                Recorded:{" "}
                {checklist?.time_out_at
                  ? new Date(checklist.time_out_at).toLocaleString()
                  : "Not recorded"}
              </p>
            </Card>

            <Card className="space-y-2 text-sm">
              <div className="flex items-center justify-between gap-2">
                <h3 className="font-semibold">Phase 3 · Sign-Out</h3>
                <StatusBadge
                  label={checklist?.sign_out_completed ? "Complete" : "Pending"}
                  tone={checklist?.sign_out_completed ? "ok" : "warn"}
                />
              </div>
              <ul className="space-y-1 text-xs text-muted">
                <li>Procedure recorded: {checklist?.sign_out_procedure_recorded ? "Yes" : "No"}</li>
                <li>Counts reconciled: {checklist?.sign_out_counts_reconciled ? "Yes" : "No"}</li>
                <li>Specimens labelled: {checklist?.sign_out_specimens_labelled ? "Yes" : "No"}</li>
                <li>
                  Equipment issues: {checklist?.sign_out_equipment_issues_notes || "None noted"}
                </li>
              </ul>
              <p className="text-xs text-muted">
                Recorded:{" "}
                {checklist?.sign_out_at
                  ? new Date(checklist.sign_out_at).toLocaleString()
                  : "Not recorded"}
              </p>
            </Card>
          </div>

          {canUpdateChecklist ? (
            <Card className="space-y-3">
              <div>
                <h3 className="font-semibold">Record WHO Checklist Phase</h3>
                <p className="text-xs text-muted">
                  Only checked safety verifications are transmitted to the backend (`POST /ot/surgeries/&#123;id&#125;/checklist/`).
                </p>
              </div>
              <form className="space-y-3" onSubmit={handleSubmitPhase}>
                <label className="block max-w-xs text-sm">
                  Checklist phase
                  <select
                    aria-label="WHO checklist phase selector"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm"
                    value={phase}
                    onChange={(e) =>
                      setPhase(e.target.value as "sign_in" | "time_out" | "sign_out")
                    }
                  >
                    <option value="sign_in">Sign-In (Before Induction)</option>
                    <option value="time_out">Time-Out (Before Incision)</option>
                    <option value="sign_out">Sign-Out (Before Leaving OT)</option>
                  </select>
                </label>

                {phase === "sign_in" && (
                  <div className="grid gap-2 text-sm sm:grid-cols-2">
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={siIdentity}
                        onChange={(e) => setSiIdentity(e.target.checked)}
                      />
                      Identity &amp; surgical site confirmed
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={siConsent}
                        onChange={(e) => setSiConsent(e.target.checked)}
                      />
                      Consent verified
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={siAllergy}
                        onChange={(e) => setSiAllergy(e.target.checked)}
                      />
                      Allergy &amp; airway checked
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={siAnaesth}
                        onChange={(e) => setSiAnaesth(e.target.checked)}
                      />
                      Anaesthesia safety checked
                    </label>
                  </div>
                )}

                {phase === "time_out" && (
                  <div className="space-y-3">
                    <div className="grid gap-2 text-sm sm:grid-cols-2">
                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={toTeam}
                          onChange={(e) => setToTeam(e.target.checked)}
                        />
                        Surgical team introduced
                      </label>
                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={toSite}
                          onChange={(e) => setToSite(e.target.checked)}
                        />
                        Procedure &amp; site confirmed
                      </label>
                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={toAntibiotic}
                          onChange={(e) => setToAntibiotic(e.target.checked)}
                        />
                        Antibiotic prophylaxis confirmed
                      </label>
                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={toEvents}
                          onChange={(e) => setToEvents(e.target.checked)}
                        />
                        Critical events reviewed
                      </label>
                    </div>
                    <label className="block max-w-md text-sm">
                      Verified CSSD sterile validation (optional)
                      {detail && detail.sterile_validations.length > 0 ? (
                        <select
                          aria-label="Time-Out sterile validation selector"
                          className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm"
                          value={toSterileId}
                          onChange={(e) => setToSterileId(e.target.value)}
                        >
                          <option value="">Select verified sterile batch…</option>
                          {detail.sterile_validations.map((sv) => (
                            <option key={sv.id} value={sv.id}>
                              {sv.validation_number} · Batch {sv.batch_number} ({sv.validation_status})
                            </option>
                          ))}
                        </select>
                      ) : (
                        <input
                          aria-label="Time-Out sterile validation UUID"
                          className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm font-mono"
                          placeholder="CSSD validation UUID (optional)"
                          value={toSterileId}
                          onChange={(e) => setToSterileId(e.target.value)}
                        />
                      )}
                    </label>
                  </div>
                )}

                {phase === "sign_out" && (
                  <div className="space-y-3">
                    <div className="grid gap-2 text-sm sm:grid-cols-2">
                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={soProc}
                          onChange={(e) => setSoProc(e.target.checked)}
                        />
                        Procedure recorded
                      </label>
                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={soCounts}
                          onChange={(e) => setSoCounts(e.target.checked)}
                        />
                        Sponge, needle &amp; instrument counts reconciled
                      </label>
                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={soSpecimens}
                          onChange={(e) => setSoSpecimens(e.target.checked)}
                        />
                        Specimens labelled
                      </label>
                    </div>
                    <label className="block text-sm">
                      Equipment issues notes
                      <input
                        className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm"
                        value={soEquipNotes}
                        onChange={(e) => setSoEquipNotes(e.target.value)}
                        placeholder="Optional equipment notes"
                      />
                    </label>
                  </div>
                )}

                <label className="block text-sm">
                  Checklist notes
                  <textarea
                    rows={2}
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm"
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    placeholder="Optional WHO safety checklist observation notes"
                  />
                </label>

                {submitError && (
                  <p role="alert" className="text-sm text-red-700">
                    {submitError}
                  </p>
                )}
                {submitSuccess && (
                  <p role="status" className="text-sm text-emerald-700">
                    {submitSuccess}
                  </p>
                )}

                <Button type="submit" disabled={submitBusy}>
                  {submitBusy ? "Saving checklist…" : "Save checklist phase"}
                </Button>
              </form>
            </Card>
          ) : (
            <p role="note" className="rounded-lg border border-line bg-canvas p-3 text-sm text-muted">
              Read-only checklist view: FR-OT checklist update permission is required to record Sign-In, Time-Out, or Sign-Out phases.
            </p>
          )}
        </>
      )}
    </div>
  );
}
