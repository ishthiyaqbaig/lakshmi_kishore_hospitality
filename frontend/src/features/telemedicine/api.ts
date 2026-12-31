import { apiRequestLive, type ApiSuccessEnvelope } from "@/lib/api/client";
import type { DoctorProfileItem } from "@/features/appointments/types";
import type { PatientSummary } from "@/features/patients/types";

export interface TelemedicineSlot {
  schedule_id: string;
  start_at: string;
  end_at: string;
  start_ist: string;
  end_ist: string;
  status: "available" | "booked" | "blocked" | string;
  remaining_capacity: number;
}

export interface TelemedicineAvailability {
  doctor_id: string;
  doctor_name: string;
  department_id: string;
  department_name: string;
  date_ist: string;
  timezone: string;
  slots: TelemedicineSlot[];
}

export interface TelemedicineConsent {
  id: string;
  patient: string;
  consent_type: "telemedicine" | "telemedicine_assisted" | string;
  consent_status: "granted" | "denied" | "withdrawn" | string;
  captured_at: string;
  witness_name: string | null;
  valid_until: string | null;
  withdrawn_at: string | null;
  withdrawal_reason: string | null;
}

export interface TelemedicineConsultation {
  id: string;
  consultation_number: string;
  patient: string;
  patient_uhid: string;
  patient_name: string;
  /** Returned by the assigned Doctor detail endpoint only; omitted from lists and other roles. */
  patient_phone?: string | null;
  doctor: string;
  doctor_registration_number: string;
  department: string;
  department_name: string;
  appointment: string;
  appointment_number: string;
  appointment_start_at: string;
  appointment_end_at: string | null;
  encounter: string | null;
  encounter_number: string | null;
  rural_request?: string | null;
  consent_record: string;
  consent_status: string;
  status: string;
  modality: string;
  provider_adapter_key: string;
  external_room_ref: string;
  chief_complaint: string;
  clinical_summary: string;
  started_at: string | null;
  ended_at: string | null;
  charge_trace?: {
    id: string;
    charge_key: string;
    amount_snapshot: string;
    is_reversed: boolean;
  } | null;
}

export interface TelemedicineJoinToken {
  consultation_id: string;
  consultation_number: string;
  role_type: string;
  adapter_key: string;
  external_room_ref: string;
  participant_token: string;
  participant_join_endpoint: string | null;
  expires_at: string;
}

export interface TelemedicineFollowUpPlan {
  id: string;
  encounter: string;
  patient: string;
  doctor: string;
  department: string;
  follow_up_date: string;
  instructions: string;
  warning_signs: string;
  status: string;
  created_at: string;
}

function listQuery(params: Record<string, string | undefined>): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value?.trim()) query.set(key, value.trim());
  }
  const encoded = query.toString();
  return encoded ? `?${encoded}` : "";
}

export function createTelemedicineIdempotencyKey(action: string): string {
  const key =
    typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `tel-${action}-${key}`.slice(0, 120);
}

export function getTelemedicineAvailability(params: {
  doctor_id: string;
  date: string;
  department_id?: string;
}) {
  return apiRequestLive<TelemedicineAvailability>(
    `/telemedicine/availability/${listQuery(params)}`,
  );
}

export function listTelemedicineConsents(params: { patient_id?: string } = {}) {
  return apiRequestLive<TelemedicineConsent[]>(
    `/telemedicine/consents/${listQuery({ ...params, page_size: "100" })}`,
  );
}

export function captureTelemedicineConsent(
  payload: {
    patient_id?: string;
    consent_type: "telemedicine" | "telemedicine_assisted";
    witness_name?: string;
    valid_until?: string | null;
  },
  idempotencyKey: string,
) {
  return apiRequestLive<TelemedicineConsent>("/telemedicine/consents/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export function withdrawTelemedicineConsent(
  consentId: string,
  withdrawal_reason: string,
) {
  return apiRequestLive<TelemedicineConsent>(
    `/telemedicine/consents/${encodeURIComponent(consentId)}/withdraw/`,
    { method: "POST", body: JSON.stringify({ withdrawal_reason }) },
  );
}

export function createTelemedicineBooking(
  payload: {
    patient_id?: string;
    doctor_id: string;
    department_id: string;
    consent_record_id: string;
    start_at: string;
    end_at?: string;
    modality: "video" | "audio_fallback";
    chief_complaint?: string;
  },
  idempotencyKey: string,
) {
  return apiRequestLive<TelemedicineConsultation>("/telemedicine/bookings/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export function approveTelemedicineBooking(consultationId: string) {
  return apiRequestLive<TelemedicineConsultation>(
    `/telemedicine/bookings/${encodeURIComponent(consultationId)}/approve/`,
    { method: "POST", body: JSON.stringify({}) },
  );
}

export function listTelemedicineSessions(
  params: {
    patient_id?: string;
    status?: string;
  } = {},
) {
  return apiRequestLive<TelemedicineConsultation[]>(
    `/telemedicine/sessions/${listQuery({ ...params, page_size: "100" })}`,
  );
}

export function getTelemedicineSession(consultationId: string) {
  return apiRequestLive<TelemedicineConsultation>(
    `/telemedicine/sessions/${encodeURIComponent(consultationId)}/`,
  );
}

export function startTelemedicineSession(consultationId: string) {
  return apiRequestLive<TelemedicineConsultation>(
    `/telemedicine/sessions/${encodeURIComponent(consultationId)}/start/`,
    { method: "POST", body: JSON.stringify({}) },
  );
}

export function requestTelemedicineJoinToken(consultationId: string) {
  return apiRequestLive<TelemedicineJoinToken>(
    `/telemedicine/sessions/${encodeURIComponent(consultationId)}/join-token/`,
    { method: "POST", body: JSON.stringify({}) },
  );
}

export function recordTelemedicineClinicalNote(
  consultationId: string,
  payload: {
    note_type: "consultation" | "progress" | "discharge";
    note_status: "draft" | "final";
    content: Record<string, unknown>;
  },
  idempotencyKey: string,
) {
  return apiRequestLive<Record<string, unknown>>(
    `/telemedicine/sessions/${encodeURIComponent(consultationId)}/clinical-note/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export function createTelemedicinePrescription(
  consultationId: string,
  payload: {
    clinical_instructions?: string;
    valid_until?: string | null;
    items: Record<string, unknown>[];
  },
  idempotencyKey: string,
) {
  return apiRequestLive<Record<string, unknown>>(
    `/telemedicine/sessions/${encodeURIComponent(consultationId)}/prescription/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export function completeTelemedicineSession(
  consultationId: string,
  payload: {
    clinical_summary: string;
    follow_up_date?: string | null;
    follow_up_instructions?: string;
    follow_up_warning_signs?: string;
    issue_billing_charge: boolean;
  },
  idempotencyKey: string,
) {
  return apiRequestLive<TelemedicineConsultation>(
    `/telemedicine/sessions/${encodeURIComponent(consultationId)}/complete/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export function cancelTelemedicineSession(
  consultationId: string,
  reason: string,
) {
  return apiRequestLive<TelemedicineConsultation>(
    `/telemedicine/sessions/${encodeURIComponent(consultationId)}/cancel/`,
    { method: "POST", body: JSON.stringify({ reason }) },
  );
}

export function scheduleTelemedicineFollowUp(
  consultationId: string,
  payload: {
    follow_up_date: string;
    instructions: string;
    warning_signs?: string;
  },
) {
  return apiRequestLive<TelemedicineFollowUpPlan>(
    `/telemedicine/sessions/${encodeURIComponent(consultationId)}/follow-up/`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function getTelemedicineHistory(params: { patient_id?: string } = {}) {
  return apiRequestLive<TelemedicineConsultation[]>(
    `/telemedicine/history/${listQuery({ ...params, page_size: "100" })}`,
  );
}

export type TelemedicineResponse<T> = ApiSuccessEnvelope<T>;

export function listTelemedicinePatients(search?: string) {
  const query = new URLSearchParams({ page_size: "100" });
  if (search?.trim()) query.set("search", search.trim());
  return apiRequestLive<PatientSummary[]>("/patients/?" + query.toString());
}

export function listTelemedicineDoctors(forPatient = false) {
  return apiRequestLive<DoctorProfileItem[]>(
    forPatient
      ? "/patient/doctors/?page_size=100"
      : "/appointments/doctors/?available_only=true&page_size=100",
  );
}
