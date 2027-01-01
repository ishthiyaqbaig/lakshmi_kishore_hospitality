import { apiRequest, apiRequestLive } from "@/lib/api/client";
import { isMockMode } from "@/services/mock/provider";

export interface PatientPortalProfile {
  id: string;
  uhid: string;
  first_name: string | null;
  middle_name: string | null;
  last_name: string | null;
  full_name: string;
  date_of_birth: string | null;
  approximate_age: number | null;
  sex: string | null;
  blood_group: string | null;
  phone: string | null;
  email: string | null;
  preferred_language: string;
  address_line: string | null;
  village: string | null;
  mandal: string | null;
  district: string | null;
  state: string | null;
  pin_code: string | null;
  identity_status: string;
  registered_at: string;
  registered_at_ist: string;
}

export interface PatientPortalAppointment {
  id: string;
  appointment_number: string;
  doctor_id: string;
  appointment_date: string;
  start_at: string;
  end_at: string;
  start_at_ist: string;
  end_at_ist: string;
  visit_type: string;
  booking_source?: string;
  status: string;
  remarks?: string;
  reject_reason?: string;
  cancel_reason?: string;
  department_name: string;
  doctor_name: string;
  consultation_room_label: string;
}

export interface MyFirstVisitVerification {
  id: string;
  appointment_id: string;
  appointment_number: string;
  state: "requested" | "verified" | "rejected";
  account_owner_confirmed: boolean;
  account_owner_confirmed_at: string | null;
}

export async function listMyFirstVisitVerifications() {
  return apiRequest<MyFirstVisitVerification[]>("/patients/first-visit-verifications/mine/");
}

export async function confirmMyFirstVisitAccountOwnership(verificationId: string) {
  return apiRequest<MyFirstVisitVerification>(
    `/patients/first-visit-verifications/${encodeURIComponent(verificationId)}/confirm-account-ownership/`,
    { method: "POST", body: JSON.stringify({}) },
  );
}

export interface PatientPortalDoctorOption {
  id: string;
  display_name: string;
  department_id: string;
  department_name: string;
  specialization_name: string | null;
  consultation_duration_minutes: number;
  consultation_room_label: string | null;
}

export interface PatientPortalAvailabilitySlot {
  schedule_id: string;
  start_at: string;
  end_at: string;
  start_ist: string;
  end_ist: string;
  status: "available" | "booked" | "blocked";
  remaining_capacity: number;
}

export interface PatientPortalAvailability {
  doctor_id: string;
  doctor_name: string;
  department_id: string;
  department_name: string;
  date_ist: string;
  timezone: string;
  slots: PatientPortalAvailabilitySlot[];
}

export interface PatientEnrollmentStatus {
  status: "linked" | "restricted" | "unlinked";
  access_class: "clinical" | "restricted";
  clinical_linked: boolean;
  verified: boolean;
  grant_active: boolean;
}

export interface RestrictedPatientDepartment {
  id: string;
  code: string;
  name: string;
}

export interface RestrictedPatientDoctor {
  id: string;
  display_name: string;
  department_id: string;
  department_name: string;
  specialization_name: string | null;
}

export interface RestrictedPatientAppointment {
  id: string;
  appointment_number: string;
  doctor_id: string;
  doctor_name: string;
  department_name: string;
  appointment_date: string;
  start_at: string;
  end_at: string;
  status: string;
  remarks: string;
  created_at: string;
  approved_at: string | null;
}

export interface RestrictedPatientAppointmentCreated {
  id: string;
  appointment_number: string;
  status: string;
}

export interface PatientPortalRescheduleRequest {
  id: string;
  request_number: string;
  appointment: string;
  appointment_number: string;
  patient: string | null;
  portal_user_id: string | null;
  requested_doctor: string | null;
  requested_department: string | null;
  requested_department_name: string | null;
  requested_start_at: string;
  requested_end_at: string;
  reason: string;
  status: "pending" | "approved" | "rejected";
  requested_at: string;
  decided_at: string | null;
  decision_remarks: string;
}

export type RestrictedPatientAvailability = PatientPortalAvailability;

export async function getPatientEnrollmentStatus(): Promise<PatientEnrollmentStatus> {
  const response = await apiRequestLive<PatientEnrollmentStatus>(
    "/auth/patient/enrollment-status/",
  );
  return response.data;
}

async function listRestrictedPatientItems<T>(path: string): Promise<PaginatedResult<T>> {
  const response = await apiRequestLive<T[]>(path);
  const pagination = response.meta?.pagination as { count?: unknown } | null;
  return {
    items: response.data ?? [],
    totalCount: typeof pagination?.count === "number" ? pagination.count : (response.data?.length ?? 0),
  };
}

export function listRestrictedPatientDepartments() {
  return listRestrictedPatientItems<RestrictedPatientDepartment>(
    "/appointments/patient/departments/",
  );
}

export function listRestrictedPatientDoctors(departmentId?: string) {
  const query = departmentId ? `?department_id=${encodeURIComponent(departmentId)}` : "";
  return listRestrictedPatientItems<RestrictedPatientDoctor>(
    `/appointments/patient/doctors/${query}`,
  );
}

export async function getRestrictedPatientAvailability(
  doctorId: string,
  dateIst: string,
  departmentId: string,
): Promise<RestrictedPatientAvailability> {
  const query = new URLSearchParams({
    doctor_id: doctorId,
    date: dateIst,
    department_id: departmentId,
  });
  const response = await apiRequestLive<RestrictedPatientAvailability>(
    `/appointments/patient/availability/?${query.toString()}`,
  );
  return response.data;
}

export async function requestRestrictedPatientAppointment(
  payload: {
    doctor_id: string;
    department_id: string;
    start_at: string;
    end_at?: string;
    visit_type?: "new" | "follow_up" | "urgent";
    remarks?: string;
    service_code?: string;
  },
  idempotencyKey: string,
): Promise<RestrictedPatientAppointmentCreated> {
  const response = await apiRequestLive<RestrictedPatientAppointmentCreated>(
    "/appointments/patient/requests/",
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
  return response.data;
}

export function listRestrictedPatientAppointmentStatus() {
  return listRestrictedPatientItems<RestrictedPatientAppointment>(
    "/appointments/patient/requests/status/",
  );
}

export function listRestrictedPatientRescheduleRequests() {
  return listRestrictedPatientItems<PatientPortalRescheduleRequest>(
    "/appointments/patient/reschedule-requests/",
  );
}

export async function cancelRestrictedPatientAppointment(
  appointmentId: string,
  reason: string,
  idempotencyKey: string,
): Promise<RestrictedPatientAppointment> {
  const response = await apiRequestLive<RestrictedPatientAppointment>(
    `/appointments/patient/requests/${encodeURIComponent(appointmentId)}/cancel/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({ reason }),
    },
  );
  return response.data;
}

export async function requestRestrictedPatientReschedule(
  appointmentId: string,
  payload: {
    new_doctor_id?: string;
    new_department_id?: string;
    new_start_at: string;
    new_end_at?: string;
    reason: string;
  },
  idempotencyKey: string,
): Promise<PatientPortalRescheduleRequest> {
  const response = await apiRequestLive<PatientPortalRescheduleRequest>(
    `/appointments/patient/requests/${encodeURIComponent(appointmentId)}/reschedule/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
  return response.data;
}

export interface PatientPortalQueueToken {
  id: string;
  token_number: string;
  sequence_number: number;
  queue_date: string;
  department_name: string;
  doctor_name: string;
  counter_label: string;
  status: string;
  called_at: string | null;
  called_at_ist: string | null;
  started_at: string | null;
  started_at_ist: string | null;
  completed_at: string | null;
  completed_at_ist: string | null;
}

export interface PatientPortalPrescriptionItem {
  id: string;
  line_number: number;
  is_non_formulary?: boolean;
  non_formulary_reason?: string;
  medicine_name_snapshot: string;
  generic_name_snapshot: string;
  strength_snapshot: string;
  dosage_form_snapshot: string;
  dose: string;
  dose_unit: string;
  route: string;
  frequency: string;
  duration: number;
  duration_unit: string;
  instructions: string;
}

export interface PatientPortalPrescription {
  id: string;
  prescription_number: string;
  status: string;
  prescriber_name_snapshot: string;
  department_name_snapshot: string;
  clinical_instructions: string;
  valid_until: string | null;
  finalized_at: string | null;
  finalized_at_ist: string | null;
  non_formulary_review_confirmed?: boolean;
  items: PatientPortalPrescriptionItem[];
}

export interface PatientPortalLabResult {
  result_id: string;
  test_code: string;
  test_name: string;
  result_value: string;
  numeric_value: string | null;
  unit: string;
  reference_range: Record<string, unknown>;
  abnormal_flag: string;
  is_critical: boolean;
  entered_at: string;
}

export interface PatientPortalLabReport {
  id: string;
  report_number: string;
  order_number: string;
  encounter_id: string | null;
  status: string;
  released_at: string;
  release_date_ist: string | null;
  results: PatientPortalLabResult[];
}

export interface PatientPortalRadiologyReport {
  id: string;
  report_number: string;
  order_number: string;
  procedure: string;
  modality: string;
  released_at: string;
  version: number;
}
export interface PatientPortalInvoiceItem {
  id: string;
  line_number: number;
  service_code: string;
  description: string;
  quantity: string;
  unit_price: string;
  discount_amount: string;
  tax_amount: string;
  net_amount: string;
}

export interface PatientPortalInvoice {
  id: string;
  invoice_number: string;
  invoice_type: string;
  gross_amount: string;
  discount_amount: string;
  tax_amount: string;
  net_amount: string;
  balance_due: string;
  currency: string;
  status: string;
  finalized_at: string | null;
  finalized_at_ist: string | null;
  items: PatientPortalInvoiceItem[];
}

export interface PatientPortalPayment {
  id: string;
  payment_number: string;
  receipt_number: string;
  invoice_id: string;
  invoice_number: string;
  payment_method: string;
  amount: string;
  currency: string;
  status: string;
  paid_at: string;
  paid_at_ist: string;
  notes: string;
}

export type PatientContactCategory =
  "appointment" | "profile" | "records" | "billing" | "other";
export type PatientContactRequest = {
  id: string;
  reference: string;
  patient_uhid: string;
  patient_name: string;
  category: PatientContactCategory;
  message: string;
  status: "received" | "under_review" | "resolved";
  created_at: string;
  created_at_ist: string;
};
export type PatientPortalCoverage = {
  payer_name: string;
  plan_name: string;
  policy_number: string;
  member_id: string;
  status: string;
  valid_from: string;
  valid_to: string;
  coverage_limit_inr: string;
  note: string;
};
export type PatientHealthProgressEvent = {
  id: string;
  occurred_at: string;
  category: string;
  title: string;
  summary: string;
  provider: string;
  status: string;
};

export interface PatientPortalOverview {
  profile: PatientPortalProfile;
  upcoming_appointments_count: number;
  active_queue_tokens_count: number;
  finalized_prescriptions_count: number;
  finalized_invoices_count: number;
  outstanding_balance_inr: string;
  payments_count: number;
  total_paid_inr: string;
  latest_appointment: PatientPortalAppointment | null;
  active_queue_token: PatientPortalQueueToken | null;
}

export interface PatientPortalClinicalRecord {
  patient_id: string;
  uhid: string;
  has_active_allergies: boolean;
  allergies: Array<{
    id: string;
    substance: string;
    reaction: string;
    severity: string;
    status: string;
  }>;
  completed_encounters: Array<{
    id: string;
    encounter_number: string;
    department_name: string;
    doctor_name: string | null;
    visit_type: string;
    reason: string;
    follow_up: string;
    completed_at_ist: string | null;
    diagnoses: Array<{
      id: string;
      diagnosis_code: string;
      diagnosis_text: string;
      diagnosis_type: string;
      is_primary: boolean;
    }>;
    clinical_notes: Array<{
      id: string;
      note_type: string;
      note_status: string;
      current_version: number;
      finalized_at_ist: string | null;
      content: string;
    }>;
    follow_up_plan: {
      follow_up_date: string;
      follow_up_department_name: string | null;
      instructions: string;
      warning_signs: string;
      status: string;
    } | null;
  }>;
  follow_up_history: Array<{
    id: string;
    encounter_id: string;
    encounter_number: string;
    follow_up_date: string;
    follow_up_department_name: string | null;
    instructions: string;
    warning_signs: string;
    status: string;
  }>;
  referrals: Array<{
    id: string;
    referral_number: string;
    encounter_number: string;
    referral_type: string;
    target_department_name: string | null;
    target_doctor_name: string | null;
    external_facility_name: string;
    urgency: string;
    status: string;
  }>;
  certificates: Array<{
    id: string;
    certificate_number: string;
    encounter_number: string;
    certificate_type: string;
    valid_from: string;
    valid_to: string | null;
    status: string;
    issued_at_ist: string;
  }>;
}

export interface PatientPortalConsultations {
  patient_id: string;
  uhid: string;
  opd_consultations: Array<{
    id: string;
    encounter_number: string;
    department_name: string;
    doctor_name: string | null;
    visit_type: string;
    reason: string;
    follow_up: string;
    completed_at_ist: string | null;
    finalized_notes_count: number;
    finalized_prescriptions_count: number;
  }>;
  ipd_admissions: Array<{
    id: string;
    admission_number: string;
    admission_category: string;
    department_name: string;
    attending_doctor_name: string | null;
    status: string;
    admitted_at: string | null;
    discharged_at: string | null;
    discharge_summary_id: string | null;
  }>;
}

export interface PatientPortalDischargeSummary {
  id: string;
  summary_number: string;
  admission: string;
  admission_number: string;
  encounter: string | null;
  department_name: string;
  discharge_type: string;
  final_diagnosis: string;
  hospital_course: string;
  procedures_performed: string;
  discharge_medications_note: string;
  follow_up_instructions: string;
  follow_up_date: string | null;
  condition_at_discharge: string;
  approved_at: string;
  approved_at_ist: string;
}

export interface PatientPortalFollowUpReminder {
  source: string;
  reference_id: string;
  reference_number: string;
  due_date: string;
  department_name: string | null;
  doctor_name: string | null;
  status: string;
  instructions: string;
  overdue: boolean;
}

export type PatientPortalFeedbackCategory =
  | "consultation"
  | "nursing"
  | "diagnostics"
  | "billing"
  | "facility"
  | "general";

export interface PatientPortalFeedback {
  id: string;
  feedback_number: string;
  patient: string;
  encounter: string | null;
  doctor: string | null;
  rating: number;
  category: PatientPortalFeedbackCategory;
  comments: string;
  submitted_at: string;
}

export interface PaginatedResult<T> {
  items: T[];
  totalCount: number;
}

export interface PatientPortalDelegation {
  id: string;
  patient: string;
  patient_uhid: string;
  patient_name: string;
  guardian_user: string;
  guardian_username: string;
  guardian_record: string | null;
  consent_record: string | null;
  consent_status: string | null;
  relationship: "parent" | "legal_guardian" | "spouse" | "child" | "caregiver";
  verification_status: "pending" | "verified" | "rejected" | string;
  status: "pending_consent" | "active" | "revoked" | "expired" | string;
  scope_clinical: boolean;
  scope_appointments: boolean;
  scope_billing: boolean;
  valid_from: string;
  valid_until: string | null;
  verified_at: string | null;
  revoked_at: string | null;
  revocation_reason: string;
  created_at: string;
}

export interface PatientPortalDelegationLists {
  as_guardian: PatientPortalDelegation[];
  as_grantor: PatientPortalDelegation[];
}

export interface PatientPortalContextSelection {
  patientId: string | null;
  validUntil?: string | null;
  patientName?: string;
  patientUhid?: string;
  scopeClinical: boolean;
  scopeAppointments: boolean;
  scopeBilling: boolean;
}

function contextHeaders(patientContextId?: string): HeadersInit | undefined {
  return patientContextId
    ? { "X-Patient-Context": patientContextId }
    : undefined;
}

function patientContextRequest<T>(path: string, patientContextId?: string) {
  return patientContextId
    ? apiRequest<T>(path, { headers: contextHeaders(patientContextId) })
    : apiRequest<T>(path);
}

async function listPaginated<T>(
  path: string,
  page = 1,
  patientContextId?: string,
): Promise<PaginatedResult<T>> {
  const res = await patientContextRequest<T[]>(
    `${path}?page=${page}&page_size=25`,
    patientContextId,
  );
  const pagination = res.meta?.pagination as { count?: unknown } | undefined;
  const rawCount = pagination?.count;
  const totalCount =
    typeof rawCount === "number" ? rawCount : (res.data?.length ?? 0);
  return {
    items: res.data ?? [],
    totalCount,
  };
}

function makeDemoPdf(): Blob {
  const stream =
    "BT /F1 14 Tf 50 740 Td (NextCare demo document - no patient report data) Tj ET";
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`,
  ];
  let pdf = "%PDF-1.4\n";
  const offsets = [0];
  objects.forEach((object, index) => {
    offsets.push(pdf.length);
    pdf += `${index + 1} 0 obj\n${object}\nendobj\n`;
  });
  const xref = pdf.length;
  pdf += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (const offset of offsets.slice(1))
    pdf += `${String(offset).padStart(10, "0")} 00000 n \n`;
  pdf += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF`;
  return new Blob([pdf], { type: "application/pdf" });
}

async function downloadProtectedPdf(
  relativePath: string,
  download = true,
  patientContextId?: string,
): Promise<Blob> {
  if (isMockMode) {
    await apiRequest<{ allowed: boolean }>(relativePath);
    return makeDemoPdf();
  }
  const base = import.meta.env.VITE_API_BASE_URL || "/api/v1";
  const qs = download ? "?download=1" : "";
  const response = await fetch(`${base}${relativePath}${qs}`, {
    method: "GET",
    headers: {
      Accept: "application/pdf",
      ...(patientContextId ? { "X-Patient-Context": patientContextId } : {}),
    },
    credentials: "include",
  });
  if (!response.ok) {
    const errPayload = await response.json().catch(() => ({
      error: { message: `Unable to download PDF (HTTP ${response.status}).` },
    }));
    throw errPayload;
  }
  return await response.blob();
}

export async function getPatientPortalOverview(
  patientContextId?: string,
): Promise<PatientPortalOverview> {
  const res = await patientContextRequest<PatientPortalOverview>(
    "/patient/overview/",
    patientContextId,
  );
  return res.data;
}

export async function getPatientPortalMe(
  patientContextId?: string,
): Promise<PatientPortalProfile> {
  const res = await patientContextRequest<PatientPortalProfile>(
    "/patient/me/",
    patientContextId,
  );
  return res.data;
}

export async function getPatientPortalClinicalRecords(
  patientContextId?: string,
): Promise<PatientPortalClinicalRecord> {
  const res = await patientContextRequest<PatientPortalClinicalRecord>(
    "/patient/clinical-records/",
    patientContextId,
  );
  return res.data;
}

export async function getPatientPortalConsultations(
  patientContextId?: string,
): Promise<PatientPortalConsultations> {
  const res = await patientContextRequest<PatientPortalConsultations>(
    "/patient/consultations/",
    patientContextId,
  );
  return res.data;
}

export function listPatientPortalDischargeSummaries(
  page = 1,
  patientContextId?: string,
) {
  return listPaginated<PatientPortalDischargeSummary>(
    "/patient/discharge-summaries/",
    page,
    patientContextId,
  );
}

export function listPatientPortalFollowUpReminders(patientContextId?: string) {
  return patientContextRequest<PatientPortalFollowUpReminder[]>(
    "/patient/follow-up-reminders/",
    patientContextId,
  ).then((res) => res.data);
}

export function listPatientPortalFeedback(page = 1, patientContextId?: string) {
  return listPaginated<PatientPortalFeedback>(
    "/patient/feedback/",
    page,
    patientContextId,
  );
}

export async function submitPatientPortalFeedback(
  payload: {
    rating: number;
    category: PatientPortalFeedbackCategory;
    comments?: string;
  },
  idempotencyKey: string,
  patientContextId?: string,
): Promise<PatientPortalFeedback> {
  const res = await apiRequest<PatientPortalFeedback>("/patient/feedback/", {
    method: "POST",
    headers: {
      "Idempotency-Key": idempotencyKey,
      ...(patientContextId ? { "X-Patient-Context": patientContextId } : {}),
    },
    body: JSON.stringify(payload),
  });
  return res.data;
}

export function listPatientPortalAppointments(
  page = 1,
  patientContextId?: string,
) {
  return listPaginated<PatientPortalAppointment>(
    "/patient/appointments/",
    page,
    patientContextId,
  );
}

export function listPatientPortalDoctors(page = 1, patientContextId?: string) {
  return listPaginated<PatientPortalDoctorOption>(
    "/patient/doctors/",
    page,
    patientContextId,
  );
}

export async function getPatientPortalAvailability(
  doctorId: string,
  dateIst: string,
  patientContextId?: string,
): Promise<PatientPortalAvailability> {
  const sp = new URLSearchParams({ doctor_id: doctorId, date: dateIst });
  const res = await apiRequest<PatientPortalAvailability>(
    `/patient/availability/?${sp.toString()}`,
    { headers: contextHeaders(patientContextId) },
  );
  return res.data;
}

export async function requestPatientPortalAppointment(
  payload: {
    doctor_id: string;
    department_id?: string;
    start_at: string;
    end_at?: string;
    visit_type: "new" | "follow_up" | "urgent";
    remarks?: string;
  },
  idempotencyKey: string,
  patientContextId?: string,
): Promise<PatientPortalAppointment> {
  const res = await apiRequest<PatientPortalAppointment>(
    "/patient/appointments/",
    {
      method: "POST",
      headers: {
        "Idempotency-Key": idempotencyKey,
        ...(patientContextId ? { "X-Patient-Context": patientContextId } : {}),
      },
      body: JSON.stringify(payload),
    },
  );
  return res.data;
}

export async function cancelPatientPortalAppointment(
  appointmentId: string,
  reason: string,
  idempotencyKey: string,
  patientContextId?: string,
): Promise<PatientPortalAppointment> {
  const res = await apiRequest<PatientPortalAppointment>(
    `/patient/appointments/${encodeURIComponent(appointmentId)}/cancel/`,
    {
      method: "POST",
      headers: {
        "Idempotency-Key": idempotencyKey,
        ...(patientContextId ? { "X-Patient-Context": patientContextId } : {}),
      },
      body: JSON.stringify({ reason }),
    },
  );
  return res.data;
}

export function listPatientPortalRescheduleRequests(
  page = 1,
  patientContextId?: string,
) {
  return listPaginated<PatientPortalRescheduleRequest>(
    "/patient/reschedule-requests/",
    page,
    patientContextId,
  );
}

export async function requestPatientPortalReschedule(
  appointmentId: string,
  payload: {
    new_doctor_id?: string;
    new_department_id?: string;
    new_start_at: string;
    new_end_at?: string;
    reason: string;
  },
  idempotencyKey: string,
  patientContextId?: string,
): Promise<PatientPortalRescheduleRequest> {
  const response = await apiRequest<PatientPortalRescheduleRequest>(
    `/patient/appointments/${encodeURIComponent(appointmentId)}/reschedule/`,
    {
      method: "POST",
      headers: {
        "Idempotency-Key": idempotencyKey,
        ...(patientContextId ? { "X-Patient-Context": patientContextId } : {}),
      },
      body: JSON.stringify(payload),
    },
  );
  return response.data;
}

export function createPatientAppointmentIdempotencyKey(action: string): string {
  if (
    typeof crypto !== "undefined" &&
    typeof crypto.randomUUID === "function"
  ) {
    return `pat-${action}-${crypto.randomUUID()}`;
  }
  return `pat-${action}-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

export function listPatientPortalQueueStatus(
  page = 1,
  patientContextId?: string,
) {
  return listPaginated<PatientPortalQueueToken>(
    "/patient/queue-status/",
    page,
    patientContextId,
  );
}

export function listPatientPortalPrescriptions(
  page = 1,
  patientContextId?: string,
) {
  return listPaginated<PatientPortalPrescription>(
    "/patient/prescriptions/",
    page,
    patientContextId,
  );
}

export function listPatientPortalRadiologyReports(
  page = 1,
  patientContextId?: string,
) {
  return listPaginated<PatientPortalRadiologyReport>(
    "/patient/radiology-reports/",
    page,
    patientContextId,
  );
}

export function listPatientPortalLabReports(
  page = 1,
  patientContextId?: string,
) {
  return listPaginated<PatientPortalLabReport>(
    "/patient/lab-reports/",
    page,
    patientContextId,
  );
}

export function listPatientPortalInvoices(page = 1, patientContextId?: string) {
  return listPaginated<PatientPortalInvoice>(
    "/patient/invoices/",
    page,
    patientContextId,
  );
}

export function listPatientPortalPayments(page = 1, patientContextId?: string) {
  return listPaginated<PatientPortalPayment>(
    "/patient/payments/",
    page,
    patientContextId,
  );
}

export async function listPatientPortalDependents(): Promise<
  PatientPortalDelegation[]
> {
  const response = await apiRequest<PatientPortalDelegation[]>(
    "/patient/dependents/",
  );
  return response.data;
}

export async function listPatientPortalDelegations(): Promise<PatientPortalDelegationLists> {
  const response = await apiRequest<PatientPortalDelegationLists>(
    "/patient/delegations/",
  );
  return response.data;
}

export async function requestPatientPortalDelegation(
  payload: {
    patient_id: string;
    relationship: PatientPortalDelegation["relationship"];
    scope_clinical: boolean;
    scope_appointments: boolean;
    scope_billing: boolean;
    valid_until?: string | null;
  },
  idempotencyKey: string,
): Promise<PatientPortalDelegation> {
  const response = await apiRequest<PatientPortalDelegation>(
    "/patient/delegations/",
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
  return response.data;
}

export async function verifyPatientPortalDelegation(
  delegationId: string,
  decision: "approve" | "reject",
  idempotencyKey: string,
): Promise<PatientPortalDelegation> {
  const response = await apiRequest<PatientPortalDelegation>(
    `/patient/delegations/${encodeURIComponent(delegationId)}/verify/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({ decision }),
    },
  );
  return response.data;
}

export async function revokePatientPortalDelegation(
  delegationId: string,
  reason: string,
  idempotencyKey: string,
): Promise<PatientPortalDelegation> {
  const response = await apiRequest<PatientPortalDelegation>(
    `/patient/delegations/${encodeURIComponent(delegationId)}/revoke/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({ reason }),
    },
  );
  return response.data;
}

export function listPatientPortalContactRequests(page = 1) {
  return listPaginated<PatientContactRequest>(
    "/patient/contact-requests/",
    page,
  );
}

export async function getPatientPortalCoverage() {
  if (!isMockMode)
    throw new Error(
      "Demo coverage details are available only in mock preview mode.",
    );
  return (await apiRequest<PatientPortalCoverage>("/patient/insurance/")).data;
}

export async function listPatientPortalHealthProgress() {
  if (!isMockMode)
    throw new Error(
      "Demo health progress is available only in mock preview mode.",
    );
  return (
    await apiRequest<PatientHealthProgressEvent[]>("/patient/health-progress/")
  ).data;
}

export async function createPatientContactRequest(payload: {
  category: PatientContactCategory;
  message: string;
}) {
  if (!isMockMode)
    throw new Error(
      "Reception contact requests are available only in the connected demo preview.",
    );
  const response = await apiRequest<PatientContactRequest>(
    "/patient/contact-requests/",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
  return response.data;
}

export async function listReceptionPatientContactRequests() {
  if (!isMockMode) return [] as PatientContactRequest[];
  return (
    await apiRequest<PatientContactRequest[]>(
      "/reception/patient-contact-requests/",
    )
  ).data;
}

export async function acknowledgeReceptionPatientContactRequest(
  requestId: string,
) {
  if (!isMockMode)
    throw new Error(
      "Reception demo inbox is available only in mock preview mode.",
    );
  return (
    await apiRequest<PatientContactRequest>(
      `/reception/patient-contact-requests/${encodeURIComponent(requestId)}/acknowledge/`,
      { method: "POST", body: JSON.stringify({}) },
    )
  ).data;
}

export function downloadPatientPrescriptionPdf(
  prescriptionId: string,
  download = true,
  patientContextId?: string,
) {
  return downloadProtectedPdf(
    `/patient/prescriptions/${prescriptionId}/pdf/`,
    download,
    patientContextId,
  );
}

export function downloadPatientLabReportPdf(
  reportId: string,
  download = true,
  patientContextId?: string,
) {
  return downloadProtectedPdf(
    `/patient/lab-reports/${reportId}/pdf/`,
    download,
    patientContextId,
  );
}

export function downloadPatientInvoicePdf(
  invoiceId: string,
  download = true,
  patientContextId?: string,
) {
  return downloadProtectedPdf(
    `/patient/invoices/${invoiceId}/pdf/`,
    download,
    patientContextId,
  );
}

export function downloadPatientPaymentPdf(
  paymentId: string,
  download = true,
  patientContextId?: string,
) {
  return downloadProtectedPdf(
    `/patient/payments/${paymentId}/pdf/`,
    download,
    patientContextId,
  );
}

export function downloadPatientRadiologyReportPdf(
  reportId: string,
  download = true,
  patientContextId?: string,
) {
  return downloadProtectedPdf(
    `/patient/radiology-reports/${encodeURIComponent(reportId)}/pdf/`,
    download,
    patientContextId,
  );
}

export function downloadPatientDischargeSummaryPdf(
  summaryId: string,
  download = true,
  patientContextId?: string,
) {
  return downloadProtectedPdf(
    `/patient/discharge-summaries/${encodeURIComponent(summaryId)}/pdf/`,
    download,
    patientContextId,
  );
}

export function downloadPatientEncounterSummaryPdf(
  encounterId: string,
  download = true,
  patientContextId?: string,
) {
  return downloadProtectedPdf(
    `/patient/encounters/${encodeURIComponent(encounterId)}/discharge-summary-pdf/`,
    download,
    patientContextId,
  );
}

export function downloadPatientCertificatePdf(
  certificateId: string,
  download = true,
  patientContextId?: string,
) {
  return downloadProtectedPdf(
    `/patient/certificates/${encodeURIComponent(certificateId)}/pdf/`,
    download,
    patientContextId,
  );
}
