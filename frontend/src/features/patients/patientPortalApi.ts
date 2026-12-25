import { apiRequest } from "@/lib/api/client";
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

export type PatientContactCategory = "appointment" | "profile" | "records" | "billing" | "other";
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

export interface PaginatedResult<T> {
  items: T[];
  totalCount: number;
}

async function listPaginated<T>(path: string, page = 1): Promise<PaginatedResult<T>> {
  const res = await apiRequest<T[]>(`${path}?page=${page}&page_size=25`);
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
  const stream = "BT /F1 14 Tf 50 740 Td (NextCare demo document - no patient report data) Tj ET";
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`,
  ];
  let pdf = "%PDF-1.4\n";
  const offsets = [0];
  objects.forEach((object, index) => { offsets.push(pdf.length); pdf += `${index + 1} 0 obj\n${object}\nendobj\n`; });
  const xref = pdf.length;
  pdf += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (const offset of offsets.slice(1)) pdf += `${String(offset).padStart(10, "0")} 00000 n \n`;
  pdf += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF`;
  return new Blob([pdf], { type: "application/pdf" });
}

async function downloadProtectedPdf(relativePath: string, download = true): Promise<Blob> {
  if (isMockMode) {
    await apiRequest<{ allowed: boolean }>(relativePath);
    return makeDemoPdf();
  }
  const base = import.meta.env.VITE_API_BASE_URL || "/api/v1";
  const qs = download ? "?download=1" : "";
  const response = await fetch(`${base}${relativePath}${qs}`, {
    method: "GET",
    headers: { Accept: "application/pdf" },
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

export async function getPatientPortalOverview(): Promise<PatientPortalOverview> {
  const res = await apiRequest<PatientPortalOverview>("/patient/overview/");
  return res.data;
}

export async function getPatientPortalMe(): Promise<PatientPortalProfile> {
  const res = await apiRequest<PatientPortalProfile>("/patient/me/");
  return res.data;
}

export function listPatientPortalAppointments(page = 1) {
  return listPaginated<PatientPortalAppointment>("/patient/appointments/", page);
}

export function listPatientPortalDoctors(page = 1) {
  return listPaginated<PatientPortalDoctorOption>("/patient/doctors/", page);
}

export async function getPatientPortalAvailability(
  doctorId: string,
  dateIst: string,
): Promise<PatientPortalAvailability> {
  const sp = new URLSearchParams({ doctor_id: doctorId, date: dateIst });
  const res = await apiRequest<PatientPortalAvailability>(
    `/patient/availability/?${sp.toString()}`,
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
): Promise<PatientPortalAppointment> {
  const res = await apiRequest<PatientPortalAppointment>("/patient/appointments/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function cancelPatientPortalAppointment(
  appointmentId: string,
  reason: string,
  idempotencyKey: string,
): Promise<PatientPortalAppointment> {
  const res = await apiRequest<PatientPortalAppointment>(
    `/patient/appointments/${encodeURIComponent(appointmentId)}/cancel/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({ reason }),
    },
  );
  return res.data;
}

export function createPatientAppointmentIdempotencyKey(action: string): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `pat-${action}-${crypto.randomUUID()}`;
  }
  return `pat-${action}-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

export function listPatientPortalQueueStatus(page = 1) {
  return listPaginated<PatientPortalQueueToken>("/patient/queue-status/", page);
}

export function listPatientPortalPrescriptions(page = 1) {
  return listPaginated<PatientPortalPrescription>("/patient/prescriptions/", page);
}

export function listPatientPortalRadiologyReports(page = 1) {
  return listPaginated<PatientPortalRadiologyReport>("/patient/radiology-reports/", page);
}

export function listPatientPortalLabReports(page = 1) {
  return listPaginated<PatientPortalLabReport>("/patient/lab-reports/", page);
}

export function listPatientPortalInvoices(page = 1) {
  return listPaginated<PatientPortalInvoice>("/patient/invoices/", page);
}

export function listPatientPortalPayments(page = 1) {
  return listPaginated<PatientPortalPayment>("/patient/payments/", page);
}

export function listPatientPortalContactRequests(page = 1) {
  return listPaginated<PatientContactRequest>("/patient/contact-requests/", page);
}

export async function getPatientPortalCoverage() {
  if (!isMockMode) throw new Error("Demo coverage details are available only in mock preview mode.");
  return (await apiRequest<PatientPortalCoverage>("/patient/insurance/")).data;
}

export async function listPatientPortalHealthProgress() {
  if (!isMockMode) throw new Error("Demo health progress is available only in mock preview mode.");
  return (await apiRequest<PatientHealthProgressEvent[]>("/patient/health-progress/")).data;
}

export async function createPatientContactRequest(payload: { category: PatientContactCategory; message: string }) {
  if (!isMockMode) throw new Error("Reception contact requests are available only in the connected demo preview.");
  const response = await apiRequest<PatientContactRequest>("/patient/contact-requests/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return response.data;
}

export async function listReceptionPatientContactRequests() {
  if (!isMockMode) return [] as PatientContactRequest[];
  return (await apiRequest<PatientContactRequest[]>("/reception/patient-contact-requests/")).data;
}

export async function acknowledgeReceptionPatientContactRequest(requestId: string) {
  if (!isMockMode) throw new Error("Reception demo inbox is available only in mock preview mode.");
  return (await apiRequest<PatientContactRequest>(`/reception/patient-contact-requests/${encodeURIComponent(requestId)}/acknowledge/`, { method: "POST", body: JSON.stringify({}) })).data;
}

export function downloadPatientPrescriptionPdf(prescriptionId: string, download = true) {
  return downloadProtectedPdf(`/patient/prescriptions/${prescriptionId}/pdf/`, download);
}

export function downloadPatientLabReportPdf(reportId: string, download = true) {
  return downloadProtectedPdf(`/patient/lab-reports/${reportId}/pdf/`, download);
}

export function downloadPatientInvoicePdf(invoiceId: string, download = true) {
  return downloadProtectedPdf(`/patient/invoices/${invoiceId}/pdf/`, download);
}

export function downloadPatientPaymentPdf(paymentId: string, download = true) {
  return downloadProtectedPdf(`/patient/payments/${paymentId}/pdf/`, download);
}

export function downloadPatientRadiologyReportPdf(reportId: string, download = true) {
  return downloadProtectedPdf(`/patient/radiology-reports/${encodeURIComponent(reportId)}/pdf/`, download);
}
