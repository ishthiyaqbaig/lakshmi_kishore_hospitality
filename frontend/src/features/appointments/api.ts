import { apiRequest, type ApiSuccessEnvelope } from "@/lib/api/client";

import type {
  AppointmentBookingPayload,
  AppointmentCancelPayload,
  AppointmentHistoryResponse,
  AppointmentItem,
  AppointmentReminderResponse,
  AppointmentRescheduleRequest,
  AppointmentReschedulePayload,
  FirstVisitVerificationStatus,
  FirstVisitVerificationQueueItem,
  DoctorAvailabilityResponse,
  DoctorProfileCreatePayload,
  DoctorProfileItem,
  DoctorProfileUpdatePayload,
  DoctorScheduleCreatePayload,
  DoctorScheduleSummary,
  DoctorScheduleUpdatePayload,
  EligibleStaffUser,
} from "./types";
import type { AppointmentCheckInResponse } from "@/features/queue/types";

function extractTotalCount(
  envelope: ApiSuccessEnvelope<unknown[]>,
): number {
  const pag = envelope.meta?.pagination;
  if (pag && typeof pag.count === "number") {
    return pag.count;
  }
  return envelope.data.length;
}

export async function listAppointmentDoctorsApi(params: {
  search?: string;
  department_id?: string;
  available_only?: boolean;
  include_inactive_schedules?: boolean;
  page?: number;
  page_size?: number;
} = {}): Promise<{ items: DoctorProfileItem[]; totalCount: number }> {
  const query = new URLSearchParams();
  if (params.search?.trim()) query.set("search", params.search.trim());
  if (params.department_id) query.set("department_id", params.department_id);
  if (params.available_only !== undefined) {
    query.set("available_only", String(params.available_only));
  }
  if (params.include_inactive_schedules !== undefined) {
    query.set("include_inactive_schedules", String(params.include_inactive_schedules));
  }
  if (params.page) query.set("page", String(params.page));
  if (params.page_size) query.set("page_size", String(params.page_size));
  const qs = query.toString();
  const res = await apiRequest<DoctorProfileItem[]>(
    qs ? `/appointments/doctors/?${qs}` : "/appointments/doctors/",
  );
  return { items: res.data, totalCount: extractTotalCount(res) };
}

export async function listEligibleDoctorStaffApi(
  search = "",
): Promise<EligibleStaffUser[]> {
  const qs = search.trim()
    ? `?search=${encodeURIComponent(search.trim())}&page_size=100`
    : "?page_size=100";
  const res = await apiRequest<EligibleStaffUser[]>(
    `/appointments/doctors/eligible-staff/${qs}`,
  );
  return res.data;
}

export async function createDoctorProfileApi(
  payload: DoctorProfileCreatePayload,
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<DoctorProfileItem>> {
  return apiRequest<DoctorProfileItem>("/appointments/doctors/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export async function updateDoctorProfileApi(
  doctorId: string,
  payload: DoctorProfileUpdatePayload,
): Promise<ApiSuccessEnvelope<DoctorProfileItem>> {
  return apiRequest<DoctorProfileItem>(
    `/appointments/doctors/${encodeURIComponent(doctorId)}/`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export async function listDoctorSchedulesApi(
  doctorId: string,
): Promise<DoctorScheduleSummary[]> {
  const res = await apiRequest<DoctorScheduleSummary[]>(
    `/appointments/doctors/${encodeURIComponent(doctorId)}/schedules/?page_size=100`,
  );
  return res.data;
}

export async function createDoctorScheduleApi(
  doctorId: string,
  payload: DoctorScheduleCreatePayload,
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<DoctorScheduleSummary>> {
  return apiRequest<DoctorScheduleSummary>(
    `/appointments/doctors/${encodeURIComponent(doctorId)}/schedules/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export async function updateDoctorScheduleApi(
  scheduleId: string,
  payload: DoctorScheduleUpdatePayload,
): Promise<ApiSuccessEnvelope<DoctorScheduleSummary>> {
  return apiRequest<DoctorScheduleSummary>(
    `/appointments/schedules/${encodeURIComponent(scheduleId)}/`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export async function getDoctorAvailabilityApi(params: {
  doctor_id: string;
  date: string;
  department_id?: string;
}): Promise<ApiSuccessEnvelope<DoctorAvailabilityResponse>> {
  const query = new URLSearchParams({
    doctor_id: params.doctor_id,
    date: params.date,
  });
  if (params.department_id) query.set("department_id", params.department_id);
  return apiRequest<DoctorAvailabilityResponse>(
    `/appointments/availability/?${query.toString()}`,
  );
}

export async function listAppointmentsApi(params: {
  date?: string;
  doctor_id?: string;
  department_id?: string;
  patient_id?: string;
  status?: string;
  search?: string;
  ordering?: string;
  page?: number;
  page_size?: number;
} = {}): Promise<{ items: AppointmentItem[]; totalCount: number }> {
  const query = new URLSearchParams();
  if (params.date) query.set("date", params.date);
  if (params.doctor_id) query.set("doctor_id", params.doctor_id);
  if (params.department_id) query.set("department_id", params.department_id);
  if (params.patient_id) query.set("patient_id", params.patient_id);
  if (params.status) query.set("status", params.status);
  if (params.search?.trim()) query.set("search", params.search.trim());
  if (params.ordering) query.set("ordering", params.ordering);
  if (params.page) query.set("page", String(params.page));
  if (params.page_size) query.set("page_size", String(params.page_size));
  const qs = query.toString();
  const res = await apiRequest<AppointmentItem[]>(
    qs ? `/appointments/?${qs}` : "/appointments/",
  );
  return { items: res.data, totalCount: extractTotalCount(res) };
}

export async function getAppointmentDetailApi(
  appointmentId: string,
): Promise<ApiSuccessEnvelope<AppointmentItem>> {
  return apiRequest<AppointmentItem>(
    `/appointments/${encodeURIComponent(appointmentId)}/`,
  );
}

export async function bookAppointmentApi(
  payload: AppointmentBookingPayload,
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<AppointmentItem>> {
  return apiRequest<AppointmentItem>("/appointments/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export async function rescheduleAppointmentApi(
  appointmentId: string,
  payload: AppointmentReschedulePayload,
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<AppointmentItem>> {
  return apiRequest<AppointmentItem>(
    `/appointments/${encodeURIComponent(appointmentId)}/reschedule/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export async function cancelAppointmentApi(
  appointmentId: string,
  payload: AppointmentCancelPayload,
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<AppointmentItem>> {
  return apiRequest<AppointmentItem>(
    `/appointments/${encodeURIComponent(appointmentId)}/cancel/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export async function checkInAppointmentApi(
  appointmentId: string,
  payload: { counter_label?: string } = {},
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<AppointmentCheckInResponse>> {
  return apiRequest<AppointmentCheckInResponse>(
    `/appointments/${encodeURIComponent(appointmentId)}/check-in/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export async function approveAppointmentApi(
  appointmentId: string,
  payload: { remarks?: string } = {},
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<AppointmentItem>> {
  return apiRequest<AppointmentItem>(
    `/appointments/${encodeURIComponent(appointmentId)}/approve/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export async function rejectAppointmentApi(
  appointmentId: string,
  payload: { reason: string },
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<AppointmentItem>> {
  return apiRequest<AppointmentItem>(
    `/appointments/${encodeURIComponent(appointmentId)}/reject/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export async function markAppointmentNoShowApi(
  appointmentId: string,
  payload: { reason?: string } = {},
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<AppointmentItem>> {
  return apiRequest<AppointmentItem>(
    `/appointments/${encodeURIComponent(appointmentId)}/no-show/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export async function queueAppointmentReminderApi(
  appointmentId: string,
  payload: { channel?: "in_app"; note?: string } = {},
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<AppointmentReminderResponse>> {
  return apiRequest<AppointmentReminderResponse>(
    `/appointments/${encodeURIComponent(appointmentId)}/remind/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export async function getAppointmentHistoryApi(
  appointmentId: string,
): Promise<ApiSuccessEnvelope<AppointmentHistoryResponse>> {
  return apiRequest<AppointmentHistoryResponse>(
    `/appointments/${encodeURIComponent(appointmentId)}/history/`,
  );
}

export async function listReceptionRescheduleRequestsApi(): Promise<{
  items: AppointmentRescheduleRequest[];
  totalCount: number;
}> {
  const res = await apiRequest<AppointmentRescheduleRequest[]>(
    "/appointments/reschedule-requests/?page_size=100",
  );
  return { items: res.data, totalCount: extractTotalCount(res) };
}

export async function decideAppointmentRescheduleRequestApi(
  requestId: string,
  payload: { decision: "approve" | "reject"; remarks?: string },
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<AppointmentRescheduleRequest>> {
  return apiRequest<AppointmentRescheduleRequest>(
    `/appointments/reschedule-requests/${encodeURIComponent(requestId)}/decide/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export async function getFirstVisitVerificationStatusApi(
  appointmentId: string,
): Promise<FirstVisitVerificationStatus> {
  const response = await apiRequest<FirstVisitVerificationStatus>(
    `/patients/first-visit-appointments/${encodeURIComponent(appointmentId)}/verification/`,
  );
  return response.data;
}

export async function requestFirstVisitVerificationApi(
  appointmentId: string,
  candidatePatientId: string,
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<FirstVisitVerificationStatus>> {
  return apiRequest<FirstVisitVerificationStatus>(
    `/patients/first-visit-appointments/${encodeURIComponent(appointmentId)}/verification/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({ candidate_patient_id: candidatePatientId }),
    },
  );
}

export async function linkFirstVisitPatientApi(
  verificationId: string,
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<FirstVisitVerificationStatus>> {
  return apiRequest<FirstVisitVerificationStatus>(
    `/patients/first-visit-verifications/${encodeURIComponent(verificationId)}/link/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
    },
  );
}

export async function listFirstVisitVerificationQueueApi(): Promise<
  ApiSuccessEnvelope<FirstVisitVerificationQueueItem[]>
> {
  return apiRequest<FirstVisitVerificationQueueItem[]>(
    "/patients/first-visit-verifications/pending/",
  );
}

export async function reviewFirstVisitVerificationApi(
  verificationId: string,
  payload: {
    outcome: "verified" | "rejected";
    decision_code: string;
    evidence_references: string[];
  },
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<FirstVisitVerificationStatus>> {
  return apiRequest<FirstVisitVerificationStatus>(
    `/patients/first-visit-verifications/${encodeURIComponent(verificationId)}/review/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export function createAppointmentIdempotencyKey(action: string): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `${action}-${crypto.randomUUID()}`;
  }
  return `nc-apt-${action}-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}
