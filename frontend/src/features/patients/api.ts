import { apiRequest, apiRequestLive, type ApiSuccessEnvelope } from "@/lib/api/client";

import type {
  AdvisoryDuplicateCandidate,
  ConsentInput,
  EmergencyContactInput,
  EmergencyContactPatchPayload,
  GuardianInput,
  GuardianPatchPayload,
  IdentifierInput,
  IdentifierPatchPayload,
  PatientConsentItem,
  PatientDetail,
  PatientEmergencyContactItem,
  PatientGuardianItem,
  PatientIdentifierItem,
  PatientPatchPayload,
  PatientRegistrationPayload,
  PatientRegistrationResult,
  PatientSummary,
} from "./types";

export async function registerPatientApi(
  payload: PatientRegistrationPayload,
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<PatientRegistrationResult>> {
  return apiRequest<PatientRegistrationResult>("/patients/", {
    method: "POST",
    headers: {
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify(payload),
  });
}

export interface PatientPortalEnrollmentRequestResult {
  id: string;
  patient_id: string;
  hospital_id: string;
  state: "requested" | "activation_pending" | "active" | "denied" | "revoked";
  created: boolean;
  requested_at: string;
}

export interface PatientPortalEnrollmentStatusResult {
  enrollment_request_id: string | null;
  state: "requested" | "activation_pending" | "active" | "denied" | "revoked" | null;
  requested_at: string | null;
}

export interface PatientPortalProvisionResult {
  enrollment_request_id: string;
  patient_id: string;
  state: "activation_pending" | "active";
  username: string;
  activation_credential: string;
  created: boolean;
}

export async function getPatientPortalEnrollmentStatusApi(
  patientId: string,
): Promise<PatientPortalEnrollmentStatusResult> {
  const response = await apiRequestLive<PatientPortalEnrollmentStatusResult>(
    `/patients/enrollments/?patient_id=${encodeURIComponent(patientId)}`,
  );
  return response.data;
}

/** Request account enrollment only; this endpoint does not provision or link an IAM account. */
export async function requestPatientPortalEnrollmentApi(
  patientId: string,
  idempotencyKey: string,
): Promise<PatientPortalEnrollmentRequestResult> {
  const response = await apiRequestLive<PatientPortalEnrollmentRequestResult>(
    "/patients/enrollments/",
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({ patient_id: patientId }),
    },
  );
  return response.data;
}

/** Reception-only IAM provisioning. The activation credential is returned only once. */
export async function provisionPatientPortalAccountApi(
  enrollmentRequestId: string,
  idempotencyKey: string,
): Promise<PatientPortalProvisionResult> {
  const response = await apiRequestLive<PatientPortalProvisionResult>(
    `/patients/enrollments/${encodeURIComponent(enrollmentRequestId)}/provision/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({}),
    },
  );
  return response.data;
}

export async function listPatientsApi(params: {
  search?: string;
  identity_status?: string;
  ordering?: string;
  page?: number;
  page_size?: number;
} = {}): Promise<ApiSuccessEnvelope<PatientSummary[]>> {
  const query = new URLSearchParams();
  if (params.search?.trim()) query.set("search", params.search.trim());
  if (params.identity_status) query.set("identity_status", params.identity_status);
  if (params.ordering) query.set("ordering", params.ordering);
  if (params.page) query.set("page", String(params.page));
  if (params.page_size) query.set("page_size", String(params.page_size));
  const qs = query.toString();
  return apiRequest<PatientSummary[]>(qs ? `/patients/?${qs}` : "/patients/");
}

export async function getPatientDetailApi(
  patientId: string,
): Promise<ApiSuccessEnvelope<PatientDetail>> {
  return apiRequest<PatientDetail>(`/patients/${encodeURIComponent(patientId)}/`);
}

export async function patchPatientApi(
  patientId: string,
  payload: PatientPatchPayload,
): Promise<ApiSuccessEnvelope<PatientDetail>> {
  return apiRequest<PatientDetail>(`/patients/${encodeURIComponent(patientId)}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function getDuplicateCandidatesApi(params: {
  name?: string;
  phone?: string;
  date_of_birth?: string;
}): Promise<ApiSuccessEnvelope<AdvisoryDuplicateCandidate[]>> {
  const query = new URLSearchParams();
  if (params.name?.trim()) query.set("name", params.name.trim());
  if (params.phone?.trim()) query.set("phone", params.phone.trim());
  if (params.date_of_birth?.trim()) query.set("date_of_birth", params.date_of_birth.trim());
  const qs = query.toString();
  return apiRequest<AdvisoryDuplicateCandidate[]>(
    qs ? `/patients/duplicate-candidates/?${qs}` : "/patients/duplicate-candidates/",
  );
}

export async function listPendingPatientDelegationsApi(
  patientId: string,
): Promise<ApiSuccessEnvelope<PatientDelegationReviewItem[]>> {
  const query = new URLSearchParams({ patient_id: patientId, page_size: "50" });
  return apiRequestLive<PatientDelegationReviewItem[]>(`/patients/delegations/?${query}`);
}

export async function verifyPatientDelegationApi(
  delegationId: string,
  payload: { decision: "approve" | "reject"; guardian_record_id?: string; witness_name?: string; reason?: string },
): Promise<ApiSuccessEnvelope<PatientDelegationReviewItem>> {
  return apiRequestLive<PatientDelegationReviewItem>(
    `/patients/delegations/${encodeURIComponent(delegationId)}/verify/`,
    { method: "POST", headers: { "Idempotency-Key": createIdempotencyKey() }, body: JSON.stringify(payload) },
  );
}

export async function listPatientGuardiansApi(
  patientId: string,
  includeInactive = false,
): Promise<ApiSuccessEnvelope<PatientGuardianItem[]>> {
  const qs = includeInactive ? "?include_inactive=true" : "";
  return apiRequest<PatientGuardianItem[]>(
    `/patients/${encodeURIComponent(patientId)}/guardians/${qs}`,
  );
}

export async function createPatientGuardianApi(
  patientId: string,
  payload: GuardianInput,
  idempotencyKey?: string,
): Promise<ApiSuccessEnvelope<PatientGuardianItem>> {
  return apiRequest<PatientGuardianItem>(
    `/patients/${encodeURIComponent(patientId)}/guardians/`,
    {
      method: "POST",
      headers: {
        "Idempotency-Key": idempotencyKey ?? createIdempotencyKey(),
      },
      body: JSON.stringify(payload),
    },
  );
}

export async function patchPatientGuardianApi(
  patientId: string,
  guardianId: string,
  payload: GuardianPatchPayload,
): Promise<ApiSuccessEnvelope<PatientGuardianItem>> {
  return apiRequest<PatientGuardianItem>(
    `/patients/${encodeURIComponent(patientId)}/guardians/${encodeURIComponent(guardianId)}/`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export async function listPatientEmergencyContactsApi(
  patientId: string,
  includeInactive = false,
): Promise<ApiSuccessEnvelope<PatientEmergencyContactItem[]>> {
  const qs = includeInactive ? "?include_inactive=true" : "";
  return apiRequest<PatientEmergencyContactItem[]>(
    `/patients/${encodeURIComponent(patientId)}/emergency-contacts/${qs}`,
  );
}

export async function createPatientEmergencyContactApi(
  patientId: string,
  payload: EmergencyContactInput,
  idempotencyKey?: string,
): Promise<ApiSuccessEnvelope<PatientEmergencyContactItem>> {
  return apiRequest<PatientEmergencyContactItem>(
    `/patients/${encodeURIComponent(patientId)}/emergency-contacts/`,
    {
      method: "POST",
      headers: {
        "Idempotency-Key": idempotencyKey ?? createIdempotencyKey(),
      },
      body: JSON.stringify(payload),
    },
  );
}

export async function patchPatientEmergencyContactApi(
  patientId: string,
  contactId: string,
  payload: EmergencyContactPatchPayload,
): Promise<ApiSuccessEnvelope<PatientEmergencyContactItem>> {
  return apiRequest<PatientEmergencyContactItem>(
    `/patients/${encodeURIComponent(patientId)}/emergency-contacts/${encodeURIComponent(contactId)}/`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export async function listPatientIdentifiersApi(
  patientId: string,
  includeInactive = false,
): Promise<ApiSuccessEnvelope<PatientIdentifierItem[]>> {
  const qs = includeInactive ? "?include_inactive=true" : "";
  return apiRequest<PatientIdentifierItem[]>(
    `/patients/${encodeURIComponent(patientId)}/identifiers/${qs}`,
  );
}

export async function createPatientIdentifierApi(
  patientId: string,
  payload: IdentifierInput,
  idempotencyKey?: string,
): Promise<ApiSuccessEnvelope<PatientIdentifierItem>> {
  return apiRequest<PatientIdentifierItem>(
    `/patients/${encodeURIComponent(patientId)}/identifiers/`,
    {
      method: "POST",
      headers: {
        "Idempotency-Key": idempotencyKey ?? createIdempotencyKey(),
      },
      body: JSON.stringify(payload),
    },
  );
}

export async function patchPatientIdentifierApi(
  patientId: string,
  identifierId: string,
  payload: IdentifierPatchPayload,
): Promise<ApiSuccessEnvelope<PatientIdentifierItem>> {
  return apiRequest<PatientIdentifierItem>(
    `/patients/${encodeURIComponent(patientId)}/identifiers/${encodeURIComponent(identifierId)}/`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export async function listPatientConsentsApi(
  patientId: string,
): Promise<ApiSuccessEnvelope<PatientConsentItem[]>> {
  return apiRequest<PatientConsentItem[]>(
    `/patients/${encodeURIComponent(patientId)}/consents/`,
  );
}

export async function capturePatientConsentApi(
  patientId: string,
  payload: ConsentInput,
  idempotencyKey?: string,
): Promise<ApiSuccessEnvelope<PatientConsentItem>> {
  return apiRequest<PatientConsentItem>(
    `/patients/${encodeURIComponent(patientId)}/consents/`,
    {
      method: "POST",
      headers: {
        "Idempotency-Key": idempotencyKey ?? createIdempotencyKey(),
      },
      body: JSON.stringify(payload),
    },
  );
}

export async function withdrawPatientConsentApi(
  patientId: string,
  consentId: string,
  withdrawalReason: string,
  idempotencyKey?: string,
): Promise<ApiSuccessEnvelope<PatientConsentItem>> {
  return apiRequest<PatientConsentItem>(
    `/patients/${encodeURIComponent(patientId)}/consents/${encodeURIComponent(consentId)}/withdraw/`,
    {
      method: "POST",
      headers: {
        "Idempotency-Key": idempotencyKey ?? createIdempotencyKey(),
      },
      body: JSON.stringify({ withdrawal_reason: withdrawalReason }),
    },
  );
}

export function createIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `nc-pat-${Date.now()}-${Math.random().toString(16).slice(2, 12)}`;
}

export interface PatientDelegationReviewItem {
  id: string;
  patient: string;
  patient_uhid: string;
  patient_name: string;
  guardian_user: string;
  guardian_username: string;
  guardian_record: string | null;
  relationship: string;
  verification_status: string;
  status: string;
  scope_clinical: boolean;
  scope_appointments: boolean;
  scope_billing: boolean;
  valid_until: string | null;
  created_at: string;
}
