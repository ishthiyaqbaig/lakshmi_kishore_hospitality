import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { DoctorProfileItem } from "@/features/appointments/types";
import type { PatientSummary } from "@/features/patients/types";
import { Card } from "@/components/ui/card";
import { getOpdEncounterDetailApi } from "@/features/opd/api";
import type { OpdEncounterItem } from "@/features/opd/types";
import type { EffectivePermission } from "@/features/modules/moduleRegistry";
import type { PreferredLanguage } from "@/features/patients/types";
import { PrescriptionPanel } from "@/features/prescriptions/PrescriptionPanel";
import type { PrescriptionEncounterSummary } from "@/features/prescriptions/types";
import type { ApiErrorEnvelope } from "@/lib/api/client";
import {
  approveTelemedicineBooking,
  cancelTelemedicineSession,
  captureTelemedicineConsent,
  completeTelemedicineSession,
  createTelemedicineBooking,
  createTelemedicineIdempotencyKey,
  getTelemedicineAvailability,
  getTelemedicineHistory,
  getTelemedicineSession,
  listTelemedicineConsents,
  listTelemedicineDoctors,
  listTelemedicinePatients,
  listTelemedicineSessions,
  recordTelemedicineClinicalNote,
  requestTelemedicineJoinToken,
  scheduleTelemedicineFollowUp,
  withdrawTelemedicineConsent,
  type TelemedicineAvailability,
  type TelemedicineConsent,
  type TelemedicineConsultation,
} from "./api";

type Tab = "booking" | "sessions" | "history";
type Props = {
  roleCode: string;
  language: PreferredLanguage;
  effectivePermissions: readonly EffectivePermission[];
};

function localDate() {
  const value = new Date();
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, "0")}-${String(value.getDate()).padStart(2, "0")}`;
}

function getTelemedicineErrorMessage(cause: unknown, fallback: string) {
  if (cause instanceof Error) return cause.message;
  if (typeof cause !== "object" || cause === null || !("error" in cause))
    return fallback;

  const apiError = (cause as ApiErrorEnvelope).error;
  if (apiError.message.includes("No active patient profile is linked to this account.")) {
    return "Patient account linkage required. Contact hospital registration support to link your verified patient account.";
  }
  if (
    apiError.code === "APPOINTMENT_SLOT_UNAVAILABLE" ||
    apiError.code === "TELEMEDICINE_DISPATCH_CONFLICT"
  ) {
    return "This time slot is already booked. Please choose another available slot.";
  }
  if (
    apiError.code === "TELEMEDICINE_PROVIDER_UNAVAILABLE" ||
    apiError.code === "TELEMEDICINE_REGULATORY_APPROVAL_REQUIRED"
  ) {
    return "Video service is not configured or approved. The consultation was not started.";
  }
  return apiError.message || fallback;
}

export function TelemedicineWorkspace({
  roleCode,
  language,
  effectivePermissions,
}: Props) {
  const can = useCallback(
    (resource: string, action: string) =>
      effectivePermissions.some(
        (permission) =>
          permission.module_code === "FR-TEL" &&
          permission.resource_code === resource &&
          permission.action === action,
      ),
    [effectivePermissions],
  );
  const isPatient = roleCode === "R-14";
  const isDoctor = roleCode === "R-03";
  const canCreateBooking = !isDoctor && can("booking", "create");
  const canSearchPatients = canCreateBooking && !isPatient;
  const canJoinSession =
    can("session", "view") &&
    ["R-03", "R-14", "R-04", "R-05"].includes(roleCode);
  const [tab, setTab] = useState<Tab>(isDoctor ? "sessions" : "booking");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [patients, setPatients] = useState<PatientSummary[]>([]);
  const [doctors, setDoctors] = useState<DoctorProfileItem[]>([]);
  const [patientId, setPatientId] = useState("");
  const [patientSearch, setPatientSearch] = useState("");
  const [doctorId, setDoctorId] = useState("");
  const [date, setDate] = useState(localDate());
  const [availability, setAvailability] =
    useState<TelemedicineAvailability | null>(null);
  const [slotIndex, setSlotIndex] = useState("");
  const [consents, setConsents] = useState<TelemedicineConsent[]>([]);
  const [consentId, setConsentId] = useState("");
  const [sessions, setSessions] = useState<TelemedicineConsultation[]>([]);
  const [history, setHistory] = useState<TelemedicineConsultation[]>([]);
  const [selectedSession, setSelectedSession] = useState("");
  const [consentType, setConsentType] = useState<
    "telemedicine" | "telemedicine_assisted"
  >("telemedicine");
  const [witness, setWitness] = useState("");
  const [complaint, setComplaint] = useState("");
  const [modality, setModality] = useState<"video" | "audio_fallback">("video");
  const [note, setNote] = useState("");
  const [prescriptionEncounter, setPrescriptionEncounter] =
    useState<OpdEncounterItem | null>(null);
  const [prescriptionEncounterLoading, setPrescriptionEncounterLoading] =
    useState(false);
  const [prescriptionEncounterError, setPrescriptionEncounterError] =
    useState("");
  const [summary, setSummary] = useState("");
  const [followUpDate, setFollowUpDate] = useState("");
  const [followUpInstructions, setFollowUpInstructions] = useState("");
  const [followUpResult, setFollowUpResult] = useState("");
  const [warningSigns, setWarningSigns] = useState("");
  const [cancelReason, setCancelReason] = useState("");
  const [withdrawId, setWithdrawId] = useState("");
  const [withdrawReason, setWithdrawReason] = useState("");
  const [joinTokenAvailable, setJoinTokenAvailable] = useState(false);
  const [issueBillingCharge, setIssueBillingCharge] = useState(true);
  const patientGeneration = useRef(0);
  const availabilityGeneration = useRef(0);
  const detailGeneration = useRef(0);
  const idempotencyKeys = useRef(
    new Map<string, { signature: string; key: string }>(),
  );

  const selected = useMemo(
    () => sessions.find((session) => session.id === selectedSession) ?? null,
    [sessions, selectedSession],
  );
  const selectedConsultationId = selected?.id;
  const selectedPatientId = selected?.patient;
  const prescriptionEncounterSummary = useMemo<PrescriptionEncounterSummary | null>(
    () => {
      const encounter = prescriptionEncounter;
      if (!encounter || encounter.id !== selected?.encounter) return null;
      return {
        encounter_id: encounter.id,
        encounter_number: encounter.encounter_number,
        encounter_status: encounter.status,
        visit_type: encounter.visit_type,
        reason: encounter.reason,
        department_id: encounter.department_id,
        department_code: encounter.department_code,
        department_name: encounter.department_name,
        patient_id: encounter.patient_id,
        patient_uhid: encounter.uhid,
        patient_name: encounter.patient_name,
        patient_date_of_birth: null,
        patient_approximate_age: null,
        patient_sex: null,
        doctor_id: encounter.doctor_id,
        doctor_name: encounter.doctor_name,
        created_at: encounter.created_at,
      };
    },
    [prescriptionEncounter, selected?.encounter],
  );
  const loadReference = useCallback(async () => {
    const generation = patientGeneration.current;
    setError("");
    try {
      if (canCreateBooking || (!isDoctor && can("consent", "create"))) {
        const [patientResponse, doctorResponse] = await Promise.all([
          canSearchPatients ? listTelemedicinePatients() : Promise.resolve(null),
          canCreateBooking
            ? listTelemedicineDoctors()
            : Promise.resolve(null),
        ]);
        if (generation !== patientGeneration.current) return;
        if (patientResponse) setPatients(patientResponse.data);
        setDoctors(doctorResponse?.data ?? []);
      }
      if (can("consent", "view")) {
        const response = await listTelemedicineConsents(
          isPatient ? {} : patientId ? { patient_id: patientId } : {},
        );
        if (generation === patientGeneration.current)
          setConsents(response.data);
      }
    } catch (cause) {
      if (generation === patientGeneration.current)
        setError(getTelemedicineErrorMessage(cause, "Unable to load patient, doctor or consent data."));
    }
  }, [can, canCreateBooking, canSearchPatients, isDoctor, isPatient, patientId]);

  const loadSessions = useCallback(async () => {
    if (!can("session", "view")) return;
    const generation = patientGeneration.current;
    try {
      const response = await listTelemedicineSessions(
        isPatient ? {} : patientId ? { patient_id: patientId } : {},
      );
      if (generation !== patientGeneration.current) return;
      setSessions(response.data);
      setSelectedSession((current) =>
        current && !response.data.some((item) => item.id === current)
          ? ""
          : current,
      );
    } catch (cause) {
      if (generation === patientGeneration.current)
        setError(getTelemedicineErrorMessage(cause, "Unable to load teleconsultations."));
    }
  }, [can, isPatient, patientId]);

  useEffect(() => {
    void loadReference();
  }, [loadReference]);
  useEffect(() => {
    void loadSessions();
  }, [loadSessions]);
  useEffect(() => {
    patientGeneration.current += 1;
    availabilityGeneration.current += 1;
    setBusy(false);
    setAvailability(null);
    setSlotIndex("");
    setSessions([]);
    setHistory([]);
    setConsents([]);
    setConsentId("");
    setSelectedSession("");
    setJoinTokenAvailable(false);
    setFollowUpResult("");
    setNote("");
    setSummary("");
    setFollowUpDate("");
    setFollowUpInstructions("");
    setWarningSigns("");
    setCancelReason("");
    setWithdrawId("");
    setWithdrawReason("");
    setWitness("");
    setPrescriptionEncounter(null);
    setPrescriptionEncounterError("");
    idempotencyKeys.current.clear();
    void loadReference();
    void loadSessions();
  }, [patientId, loadReference, loadSessions]); // Patient filter changes must not retain data from the prior patient.

  useEffect(() => {
    let active = true;
    const encounterId = selected?.status === "in_progress" ? selected.encounter : null;
    setPrescriptionEncounter(null);
    setPrescriptionEncounterError("");
    if (!encounterId) {
      setPrescriptionEncounterLoading(false);
      return () => { active = false; };
    }
    setPrescriptionEncounterLoading(true);
    getOpdEncounterDetailApi(encounterId)
      .then((response) => {
        if (active) setPrescriptionEncounter(response.data);
      })
      .catch((cause: unknown) => {
        if (active) {
          setPrescriptionEncounterError(
            getTelemedicineErrorMessage(cause, "The linked OPD encounter could not be loaded."),
          );
        }
      })
      .finally(() => {
        if (active) setPrescriptionEncounterLoading(false);
      });
    return () => { active = false; };
  }, [selected?.encounter, selected?.status]);

  useEffect(() => {
    let active = true;
    setConsents([]);
    if (!isDoctor || !selectedConsultationId || !selectedPatientId || !can("consent", "view")) {
      return () => { active = false; };
    }
    listTelemedicineConsents({ patient_id: selectedPatientId })
      .then((response) => {
        if (active) setConsents(response.data);
      })
      .catch((cause: unknown) => {
        if (active)
          setError(getTelemedicineErrorMessage(cause, "Consent details could not be loaded."));
      });
    return () => { active = false; };
  }, [can, isDoctor, selectedConsultationId, selectedPatientId]);

  const run = async (
    action: () => Promise<unknown>,
    success: string,
    refresh = true,
  ) => {
    const generation = patientGeneration.current;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
      if (generation !== patientGeneration.current) return;
      setNotice(success);
      if (refresh) {
        await loadReference();
        await loadSessions();
      }
    } catch (cause) {
      if (generation !== patientGeneration.current) return;
      setError(getTelemedicineErrorMessage(cause, "The request was not completed."));
    } finally {
      setBusy(false);
    }
  };

  const runIdempotent = async (
    keyName: string,
    operation: unknown,
    action: (key: string) => Promise<unknown>,
    success: string,
  ) => {
    const generation = patientGeneration.current;
    const signature = JSON.stringify(operation);
    const previous = idempotencyKeys.current.get(keyName);
    const key =
      previous?.signature === signature
        ? previous.key
        : createTelemedicineIdempotencyKey(keyName);
    idempotencyKeys.current.set(keyName, { signature, key });
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await action(key);
      if (generation !== patientGeneration.current) return;
      idempotencyKeys.current.delete(keyName);
      const responseData = (response as { data?: unknown } | null)?.data;
      const savedConsultation =
        keyName === "booking" && responseData && typeof responseData === "object"
          ? (responseData as { consultation_number?: unknown; status?: unknown })
          : null;
      const bookingNotice =
        typeof savedConsultation?.consultation_number === "string" &&
        typeof savedConsultation.status === "string"
          ? success + " " + savedConsultation.consultation_number + " | " + savedConsultation.status.toUpperCase()
          : success;
      setNotice(bookingNotice);
      await loadReference();
      await loadSessions();
    } catch (cause) {
      if (generation !== patientGeneration.current) return;
      setError(getTelemedicineErrorMessage(cause, "The request was not completed."));
    } finally {
      setBusy(false);
    }
  };

  const searchPatients = async () => {
    if (isPatient || !can("booking", "create") || !patientSearch.trim()) return;
    setBusy(true);
    setError("");
    try {
      const response = await listTelemedicinePatients(patientSearch.trim());
      setPatients(response.data);
      setPatientId("");
    } catch (cause) {
      setError(getTelemedicineErrorMessage(cause, "Patients could not be searched."));
    } finally {
      setBusy(false);
    }
  };

  const findAvailability = async () => {
    if (!doctorId || !date) return;
    const generation = ++availabilityGeneration.current;
    setBusy(true);
    setError("");
    setAvailability(null);
    setSlotIndex("");
    try {
      const response = await getTelemedicineAvailability({ doctor_id: doctorId, date });
      if (generation === availabilityGeneration.current) setAvailability(response.data);
    } catch (cause) {
      if (generation === availabilityGeneration.current)
        setError(getTelemedicineErrorMessage(cause, "Availability could not be loaded."));
    } finally {
      if (generation === availabilityGeneration.current) setBusy(false);
    }
  };

  const loadHistory = async () => {
    const generation = patientGeneration.current;
    setBusy(true);
    setError("");
    try {
      const response = isDoctor
        ? await listTelemedicineSessions({ status: "completed" })
        : await getTelemedicineHistory(
            isPatient ? {} : patientId ? { patient_id: patientId } : {},
          );
      if (generation === patientGeneration.current) setHistory(response.data);
    } catch (cause) {
      if (generation === patientGeneration.current)
        setError(getTelemedicineErrorMessage(cause, "Telemedicine history could not be loaded."));
    } finally {
      setBusy(false);
    }
  };

  const chosenSlot = availability?.slots[Number(slotIndex)];
  const chosenConsent = consents.find((item) => item.id === consentId);
  const selectedConsent = consents.find((item) => item.id === selected?.consent_record);
  const selectedDoctor = doctors.find((doctor) => doctor.id === doctorId);
  const activeConsent = (item: TelemedicineConsent) =>
    item.consent_status === "granted" &&
    (!item.valid_until || new Date(item.valid_until).getTime() > Date.now());
  const visibleSessions = isDoctor
    ? sessions.filter((item) =>
        ["confirmed", "scheduled", "ready", "in_progress"].includes(item.status),
      )
    : sessions;

  const saveNote = () => {
    const payload = {
      note_type: "consultation" as const,
      note_status: "draft" as const,
      content: { clinical_note: note },
    };
    return runIdempotent(
      "clinical-note",
      { session: selectedSession, payload },
      (key) => recordTelemedicineClinicalNote(selectedSession, payload, key),
      "Clinical note saved.",
    );
  };
  return (
    <div className="space-y-5">
      <Card className="space-y-2">
        <h2 className="text-xl font-semibold">Telemedicine</h2>
        <p className="text-sm text-muted">
          Appointments, consent, consultation records and history use the
          authorized telemedicine APIs. Provider access fails closed until a
          real approved vendor adapter is available.
        </p>
      </Card>
      {!isDoctor && (can("booking", "view") ||
        can("booking", "create") ||
        can("consent", "view")) && (
        <Card className="grid gap-3 md:grid-cols-2">
          {!isPatient && can("booking", "create") && (
            <div className="grid gap-2">
              <label className="grid gap-1 text-sm">
                Search patient by UHID
                <input
                  aria-label="Search patient by UHID"
                  className="rounded border p-2"
                  value={patientSearch}
                  onChange={(event) => setPatientSearch(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      event.preventDefault();
                      void searchPatients();
                    }
                  }}
                />
              </label>
              <button
                className="w-fit rounded border px-3 py-2 text-sm"
                disabled={busy || !patientSearch.trim()}
                onClick={() => void searchPatients()}
                type="button"
              >
                Search patients
              </button>
              <label className="grid gap-1 text-sm">
                Patient
                <select
                  aria-label="Patient"
                  className="rounded border p-2"
                  value={patientId}
                  disabled={busy}
                  onChange={(event) => setPatientId(event.target.value)}
                >
                  <option value="">Select patient</option>
                  {patients.map((patient) => (
                    <option key={patient.id} value={patient.id}>
                      {patient.uhid} | {patient.full_name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          )}
          <label className="grid gap-1 text-sm">
            Doctor
            <select
              aria-label="Doctor"
              className="rounded border p-2"
              value={doctorId}
                disabled={busy}
              onChange={(event) => {
                  availabilityGeneration.current += 1;
                setDoctorId(event.target.value);
                setAvailability(null);
                  setSlotIndex("");
              }}
            >
              <option value="">Select doctor</option>
              {doctors.map((doctor) => (
                <option key={doctor.id} value={doctor.id}>
                  {doctor.display_name} · {doctor.department_name}
                </option>
              ))}
            </select>
          </label>
        </Card>
      )}
      <nav aria-label="Telemedicine sections" className="flex flex-wrap gap-2">
        {(isDoctor
          ? (["sessions", "history"] as const)
          : (["booking", "sessions", "history"] as const)
        ).map((name) => (
          <button
            className={`rounded-lg border px-3 py-2 text-sm ${tab === name ? "bg-teal/10 font-semibold" : ""}`}
            key={name}
            onClick={() => {
              setTab(name);
              if (name === "history") void loadHistory();
              if (name === "sessions") void loadSessions();
            }}
            type="button"
          >
            {
              {
                booking: "Availability & booking",
                sessions: "Consultations",
                history: "Telemedicine history",
              }[name]
            }
          </button>
        ))}
      </nav>
      {error && (
        <p
          role="alert"
          className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-900"
        >
          {error}
        </p>
      )}
      {notice && (
        <p
          role="status"
          className="rounded border border-emerald-300 bg-emerald-50 p-3 text-sm text-emerald-900"
        >
          {notice}
        </p>
      )}
      {busy && (
        <p role="status" className="text-sm text-muted">
          Working…
        </p>
      )}

      {tab === "booking" && !isDoctor && (
        <div className="grid gap-4 xl:grid-cols-2">
          <Card className="space-y-3">
            <h3 className="font-semibold">Doctor availability</h3>
            <label className="grid gap-1 text-sm">
              Date
              <input
                aria-label="Availability date"
                className="rounded border p-2"
                type="date"
                min={localDate()}
                disabled={busy}
                value={date}
                onChange={(event) => {
                  availabilityGeneration.current += 1;
                  setDate(event.target.value);
                  setAvailability(null);
                  setSlotIndex("");
                }}
              />
            </label>
            <button
              className="rounded border px-3 py-2 text-sm"
              disabled={
                busy || !doctorId || !date || !can("availability", "view")
              }
              onClick={() => void findAvailability()}
              type="button"
            >
              Check availability
            </button>
            {availability && (
              <div className="space-y-2">
                <p className="text-sm">
                  {availability.doctor_name} · {availability.department_name} ·{" "}
                  {availability.timezone}
                </p>
                <label className="grid gap-1 text-sm">
                  Available slot
                  <select
                    aria-label="Available slot"
                    className="rounded border p-2"
                    value={slotIndex}
                    onChange={(event) => setSlotIndex(event.target.value)}
                  >
                    <option value="">Select an available slot</option>
                    {availability.slots.map((slot, index) =>
                      slot.status === "available" &&
                      slot.remaining_capacity > 0 ? (
                        <option
                          key={`${slot.schedule_id}-${slot.start_at}`}
                          value={index}
                        >
                          {slot.start_ist} – {slot.end_ist}
                        </option>
                      ) : null,
                    )}
                  </select>
                </label>
                {availability.slots.length === 0 && (
                  <p className="text-sm text-muted">
                    No slots are available for this date.
                  </p>
                )}
              </div>
            )}
            {availability && can("booking", "create") && (
              <div className="space-y-2 border-t pt-3">
                <h4 className="font-medium">Request teleconsultation</h4>
                <label className="grid gap-1 text-sm">
                  Granted consent
                  <select
                    aria-label="Granted consent"
                    className="rounded border p-2"
                    value={consentId}
                    onChange={(event) => setConsentId(event.target.value)}
                  >
                    <option value="">Select active consent</option>
                    {consents.filter(activeConsent).map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.consent_type} · {item.id.slice(0, 8)}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="grid gap-1 text-sm">
                  Modality
                  <select
                    className="rounded border p-2"
                    value={modality}
                    onChange={(event) =>
                      setModality(event.target.value as typeof modality)
                    }
                  >
                    <option value="video">Video</option>
                    <option value="audio_fallback">Audio fallback</option>
                  </select>
                </label>
                <label className="grid gap-1 text-sm">
                  Reason for consultation
                  <textarea
                    className="rounded border p-2"
                    value={complaint}
                    onChange={(event) => setComplaint(event.target.value)}
                  />
                </label>
                <button
                  className="rounded bg-teal px-3 py-2 text-sm font-semibold text-white disabled:opacity-50"
                  disabled={
                    busy ||
                    !chosenSlot ||
                  (!isPatient && !patientId) ||
                  !chosenConsent ||
                  !activeConsent(chosenConsent) ||
                    !selectedDoctor
                  }
                  onClick={() => {
                    if (
                      !chosenSlot ||
                      !selectedDoctor ||
                      !chosenConsent ||
                      !activeConsent(chosenConsent)
                    )
                      return;
                    void runIdempotent(
                      "booking",
                      {
                        patient_id: isPatient ? undefined : patientId,
                        doctor_id: doctorId,
                        department_id: selectedDoctor.department_id,
                        consent_record_id: chosenConsent.id,
                        start_at: chosenSlot.start_at,
                        end_at: chosenSlot.end_at,
                        modality,
                        chief_complaint: complaint,
                      },
                      (key) =>
                        createTelemedicineBooking(
                          {
                            patient_id: isPatient ? undefined : patientId,
                            doctor_id: doctorId,
                            department_id: selectedDoctor.department_id,
                            consent_record_id: chosenConsent.id,
                            start_at: chosenSlot.start_at,
                            end_at: chosenSlot.end_at,
                            modality,
                            chief_complaint: complaint,
                          },
                          key,
                        ),
                      "Booking request submitted.",
                    );
                  }}
                  type="button"
                >
                  Request appointment
                </button>
              </div>
            )}
          </Card>
          <Card className="space-y-3">
            <h3 className="font-semibold">Patient consent</h3>
            <p className="text-sm text-muted">
              Consent is a distinct, explicit record. Booking never creates
              consent implicitly.
            </p>
            {can("consent", "create") && (
              <div className="space-y-2">
                <label className="grid gap-1 text-sm">
                  Consent type
                  <select
                    className="rounded border p-2"
                    value={consentType}
                    onChange={(event) =>
                      setConsentType(event.target.value as typeof consentType)
                    }
                  >
                    <option value="telemedicine">Telemedicine</option>
                    <option value="telemedicine_assisted">
                      Assisted telemedicine
                    </option>
                  </select>
                </label>
                <label className="grid gap-1 text-sm">
                  Witness name (if assisted)
                  <input
                    className="rounded border p-2"
                    value={witness}
                    onChange={(event) => setWitness(event.target.value)}
                  />
                </label>
                <button
                  className="rounded border px-3 py-2 text-sm"
                  disabled={
                    busy ||
                    (!isPatient && !patientId) ||
                    (consentType === "telemedicine_assisted" && !witness.trim())
                  }
                  onClick={() =>
                    void runIdempotent(
                      "consent",
                      {
                        patient_id: isPatient ? undefined : patientId,
                        consent_type: consentType,
                        witness_name: witness || undefined,
                      },
                      (key) =>
                        captureTelemedicineConsent(
                          {
                            patient_id: isPatient ? undefined : patientId,
                            consent_type: consentType,
                            witness_name: witness || undefined,
                          },
                          key,
                        ),
                      "Consent recorded.",
                    )
                  }
                  type="button"
                >
                  Record consent
                </button>
              </div>
            )}
            {can("consent", "view") && (
              <div className="space-y-2">
                <h4 className="font-medium">Consent records</h4>
                {consents.length === 0 ? (
                  <p className="text-sm text-muted">
                    No consent records found.
                  </p>
                ) : (
                  consents.map((item) => (
                    <div
                      className="flex flex-wrap items-center justify-between gap-2 rounded border p-2 text-sm"
                      key={item.id}
                    >
                      <span>
                        {item.consent_type} · {item.consent_status}
                        {item.valid_until
                          ? ` · expires ${new Date(item.valid_until).toLocaleString()}`
                          : ""}
                      </span>
                      {activeConsent(item) && can("consent", "create") && (
                        <button
                          className="rounded border px-2 py-1"
                          onClick={() => {
                            setWithdrawId(item.id);
                            setWithdrawReason("");
                          }}
                          type="button"
                        >
                          Withdraw
                        </button>
                      )}
                    </div>
                  ))
                )}
              </div>
            )}
            {withdrawId && (
              <div className="space-y-2 border-t pt-2">
                <label className="grid gap-1 text-sm">
                  Withdrawal reason
                  <input
                    className="rounded border p-2"
                    value={withdrawReason}
                    onChange={(event) => setWithdrawReason(event.target.value)}
                  />
                </label>
                <button
                  className="rounded border px-3 py-2 text-sm"
                  disabled={busy || withdrawReason.trim().length < 3}
                  onClick={() =>
                    void run(
                      () =>
                        withdrawTelemedicineConsent(
                          withdrawId,
                          withdrawReason.trim(),
                        ),
                      "Consent withdrawn.",
                    ).then(() => setWithdrawId(""))
                  }
                  type="button"
                >
                  Confirm withdrawal
                </button>
              </div>
            )}
          </Card>
        </div>
      )}

      {tab === "sessions" && (
        <div className="grid gap-4 xl:grid-cols-2">
          <Card className="space-y-3">
            <h3 className="font-semibold">Consultations</h3>
            {visibleSessions.length === 0 ? (
              <p className="text-sm text-muted">No consultations available.</p>
            ) : (
              <ul className="space-y-2">
                {visibleSessions.map((item) => (
                  <li key={item.id}>
                    <button
                      aria-pressed={selectedSession === item.id}
                      className="w-full rounded border p-3 text-left text-sm"
                      onClick={() => {
                        setSelectedSession(item.id);
                        setJoinTokenAvailable(false);
                        if (isDoctor) {
                          const generation = ++detailGeneration.current;
                          void getTelemedicineSession(item.id)
                            .then((response) => {
                              if (generation !== detailGeneration.current) return;
                              setSessions((current) =>
                                current.map((session) =>
                                  session.id === item.id ? response.data : session,
                                ),
                              );
                            })
                            .catch((cause: unknown) => {
                              if (generation === detailGeneration.current)
                                setError(getTelemedicineErrorMessage(cause, "Consultation details could not be loaded."));
                            });
                        }
                      }}
                      type="button"
                    >
                      <span className="font-semibold">
                        {item.consultation_number}
                      </span>{" "}
                      · {item.patient_name} · {item.appointment_start_at} ·{" "}
                      {item.status}
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {!isDoctor && can("booking", "approve") &&
              sessions
                .filter((item) =>
                  ["requested", "scheduled"].includes(item.status),
                )
                .map((item) => (
                  <button
                    className="mr-2 rounded border px-3 py-2 text-sm"
                    key={`approve-${item.id}`}
                    disabled={busy}
                    onClick={() =>
                      void run(
                        () => approveTelemedicineBooking(item.id),
                        `Approval submitted for ${item.consultation_number}.`,
                      )
                    }
                    type="button"
                  >
                    Approve {item.consultation_number}
                  </button>
                ))}
          </Card>
          <Card className="space-y-3">
            <h3 className="font-semibold">Selected consultation</h3>
            {!selected && (
              <p className="text-sm text-muted">
                Select a consultation to view its authorized details and
                actions.
              </p>
            )}
            {selected && (
              <>
                <dl className="grid gap-1 text-sm">
                  <div>
                    Patient: {selected.patient_name} ({selected.patient_uhid})
                  </div>
                  {isDoctor && (
                    <div>
                      Patient phone: {selected.patient_phone ? (
                        <a className="underline" href={`tel:${selected.patient_phone}`}>
                          {selected.patient_phone}
                        </a>
                      ) : "No phone number is available on this patient record."}
                    </div>
                  )}
                  <div>Doctor: {selected.doctor_registration_number}</div>
                  <div>Department: {selected.department_name}</div>
                  <div>
                    Appointment: {selected.appointment_number} ·{" "}
                    {selected.appointment_start_at}
                  </div>
                  <div>Reason for consultation: {selected.chief_complaint || "Not provided"}</div>
                  <div>Status: {selected.status}</div>
                  <div>Consent: {selected.consent_status}</div>
                  {isDoctor && selectedConsent && (
                    <div>
                      Consent type: {selectedConsent.consent_type} · captured {new Date(selectedConsent.captured_at).toLocaleString()}
                      {selectedConsent.valid_until
                        ? ` · ${activeConsent(selectedConsent) ? "valid until" : "expired at"} ${new Date(selectedConsent.valid_until).toLocaleString()}`
                        : " · no expiry recorded"}
                    </div>
                  )}
                </dl>
                {isDoctor &&
                  ["confirmed", "scheduled"].includes(selected.status) && (
                    <div className="space-y-2 rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
                      <button
                        className="rounded border px-3 py-2 font-medium disabled:cursor-not-allowed disabled:opacity-60"
                        disabled
                        type="button"
                      >
                        Start Telemedicine
                      </button>
                      <p>
                        Manual telephone start is awaiting hospital approval and an approved backend contract. The current session-start API requires an approved video provider. Before any future start, patient identity and current consent must be verified. This action will not start or record a consultation.
                      </p>
                    </div>
                  )}
                {!isDoctor && canJoinSession &&
                  ["confirmed", "scheduled", "in_progress"].includes(
                    selected.status,
                  ) && (
                    <button
                      className="ml-2 rounded border px-3 py-2 text-sm"
                      disabled={busy}
                      onClick={() =>
                        void run(
                          async () => {
                            const response = await requestTelemedicineJoinToken(
                              selected.id,
                            );
                            setJoinTokenAvailable(
                              Boolean(response.data.participant_token),
                            );
                          },
                          "Provider credential request completed; this workspace has no vendor session client.",
                          false,
                        )
                      }
                      type="button"
                    >
                      Request secure session access
                    </button>
                  )}
                {!isDoctor && joinTokenAvailable && (
                  <p role="status" className="rounded border p-2 text-sm">
                    The provider returned a participant credential, but no
                    approved vendor session client is available here to join the
                    call. The credential is not displayed or persisted by this
                    interface.
                  </p>
                )}
                {can("booking", "update") &&
                  ["requested", "scheduled", "confirmed"].includes(
                    selected.status,
                  ) && (
                    <div className="flex gap-2">
                      <input
                        aria-label="Cancellation reason"
                        className="min-w-0 flex-1 rounded border p-2 text-sm"
                        placeholder="Cancellation reason"
                        value={cancelReason}
                        onChange={(event) =>
                          setCancelReason(event.target.value)
                        }
                      />
                      <button
                        className="rounded border px-3 py-2 text-sm"
                        disabled={busy || cancelReason.trim().length < 3}
                        onClick={() =>
                          void run(
                            () =>
                              cancelTelemedicineSession(
                                selected.id,
                                cancelReason.trim(),
                              ),
                            "Consultation cancelled.",
                          )
                        }
                        type="button"
                      >
                        Cancel consultation
                      </button>
                    </div>
                  )}
                {isDoctor && selected.status === "in_progress" && can("clinical_note", "create") && (
                  <div className="space-y-2 border-t pt-3">
                    <h4 className="font-medium">Clinical documentation</h4>
                    <label className="grid gap-1 text-sm">
                      Consultation note
                      <textarea
                        className="min-h-24 rounded border p-2"
                        value={note}
                        onChange={(event) => setNote(event.target.value)}
                      />
                    </label>
                    <button
                      className="rounded border px-3 py-2 text-sm"
                      disabled={busy || !note.trim()}
                      onClick={() => void saveNote()}
                      type="button"
                    >
                      Save draft note
                    </button>
                  </div>
                )}
                {isDoctor && selected.status === "in_progress" && can("prescription", "create") && (
                  <div className="space-y-2 border-t pt-3">
                    <h4 className="font-medium">Prescription</h4>
                    {!selected.encounter && (
                      <p className="text-sm text-muted">
                        Prescription entry is available after an OPD encounter is linked to this consultation.
                      </p>
                    )}
                    {selected.encounter && prescriptionEncounterLoading && (
                      <p role="status" className="text-sm text-muted">
                        Loading linked OPD encounter…
                      </p>
                    )}
                    {prescriptionEncounterError && (
                      <p role="alert" className="text-sm text-red-800">
                        {prescriptionEncounterError}
                      </p>
                    )}
                    {selected.encounter && prescriptionEncounterSummary && (
                      <PrescriptionPanel
                        roleCode={roleCode}
                        language={language}
                        encounterId={selected.encounter}
                        encounterSummary={prescriptionEncounterSummary}
                      />
                    )}
                  </div>
                )}
                {selected.charge_trace && (
                  <p className="rounded border border-blue-200 bg-blue-50 p-2 text-sm text-blue-950">
                    Billing charge trace: {selected.charge_trace.charge_key} ·{" "}
                    {selected.charge_trace.amount_snapshot}
                    {selected.charge_trace.is_reversed
                      ? " · reversed"
                      : " · outbox recorded"}
                  </p>
                )}
                {selected.status === "completed" && !selected.charge_trace && (
                  <p className="rounded border p-2 text-sm text-muted">
                    No billing charge trace was returned by the consultation
                    API. This screen does not represent invoice settlement or
                    payment status.
                  </p>
                )}
                {isDoctor && selected.status === "in_progress" && can("follow_up", "create") && (
                  <div className="space-y-2 border-t pt-3">
                    <h4 className="font-medium">Follow-up</h4>
                    <input
                      aria-label="Follow-up date"
                      className="rounded border p-2 text-sm"
                      type="date"
                      min={localDate()}
                      value={followUpDate}
                      onChange={(event) => setFollowUpDate(event.target.value)}
                    />
                    <textarea
                      aria-label="Follow-up instructions"
                      className="w-full rounded border p-2 text-sm"
                      value={followUpInstructions}
                      onChange={(event) =>
                        setFollowUpInstructions(event.target.value)
                      }
                      placeholder="Instructions"
                    />
                    <textarea
                      aria-label="Warning signs"
                      className="w-full rounded border p-2 text-sm"
                      value={warningSigns}
                      onChange={(event) => setWarningSigns(event.target.value)}
                      placeholder="Warning signs"
                    />
                    <button
                      className="rounded border px-3 py-2 text-sm"
                      disabled={
                        busy || !followUpDate || !followUpInstructions.trim()
                      }
                      onClick={() =>
                        void run(async () => {
                          const result = await scheduleTelemedicineFollowUp(
                            selected.id,
                            {
                              follow_up_date: followUpDate,
                              instructions: followUpInstructions,
                              warning_signs: warningSigns,
                            },
                          );
                          setFollowUpResult(
                            `${result.data.follow_up_date} · ${result.data.status}`,
                          );
                        }, "Follow-up plan saved.")
                      }
                      type="button"
                    >
                      Save follow-up
                    </button>
                    {followUpResult && (
                      <p role="status" className="text-sm">
                        Persisted follow-up: {followUpResult}
                      </p>
                    )}
                  </div>
                )}
                {isDoctor && can("session", "create") && (
                  <div className="space-y-2 border-t pt-3">
                    <h4 className="font-medium">Complete consultation</h4>
                    <textarea
                      aria-label="Clinical summary"
                      className="w-full rounded border p-2 text-sm"
                      value={summary}
                      onChange={(event) => setSummary(event.target.value)}
                      placeholder="Clinical summary"
                    />
                    <label className="flex items-center gap-2 text-sm">
                      <input
                        checked={issueBillingCharge}
                        onChange={(event) =>
                          setIssueBillingCharge(event.target.checked)
                        }
                        type="checkbox"
                      />
                      Issue billing charge (SELF_PAY contract only)
                    </label>
                    <button
                      className="rounded border px-3 py-2 text-sm"
                      disabled={
                        busy ||
                        !summary.trim() ||
                        selected.status !== "in_progress"
                      }
                      onClick={() =>
                        void runIdempotent(
                          "complete",
                          {
                            session: selected.id,
                            clinical_summary: summary,
                            follow_up_date: followUpDate || null,
                            follow_up_instructions: followUpInstructions,
                            follow_up_warning_signs: warningSigns,
                            issue_billing_charge: issueBillingCharge,
                          },
                          (key) =>
                            completeTelemedicineSession(
                              selected.id,
                              {
                                clinical_summary: summary,
                                follow_up_date: followUpDate || null,
                                follow_up_instructions: followUpInstructions,
                                follow_up_warning_signs: warningSigns,
                                issue_billing_charge: issueBillingCharge,
                              },
                              key,
                            ),
                          "Consultation completion submitted.",
                        )
                      }
                      type="button"
                    >
                      Complete consultation
                    </button>
                  </div>
                )}
              </>
            )}
          </Card>
        </div>
      )}

      {tab === "history" && (
        <Card className="space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold">Telemedicine history</h3>
            <button
              className="rounded border px-3 py-2 text-sm"
              disabled={busy}
              onClick={() => void loadHistory()}
              type="button"
            >
              Refresh history
            </button>
          </div>
          {history.length === 0 ? (
            <p className="text-sm text-muted">No telemedicine history found.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr>
                    <th className="p-2">Consultation</th>
                    <th className="p-2">Patient</th>
                    <th className="p-2">Doctor</th>
                    <th className="p-2">Appointment</th>
                    <th className="p-2">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {history.map((item) => (
                    <tr className="border-t" key={item.id}>
                      <td className="p-2">{item.consultation_number}</td>
                      <td className="p-2">
                        {item.patient_name} · {item.patient_uhid}
                      </td>
                      <td className="p-2">{item.doctor_registration_number}</td>
                      <td className="p-2">{item.appointment_start_at}</td>
                      <td className="p-2">{item.status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
