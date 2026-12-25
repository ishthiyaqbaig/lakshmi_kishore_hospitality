import { apiRequest, apiRequestLive, type ApiSuccessEnvelope } from "@/lib/api/client";

import type {
  OpdEncounterItem,
  OpdEncounterStatus,
  OpdEncounterUpdatePayload,
  OpdAdmissionRecommendation,
  OpdFollowUpPlan,
  OpdMedicalCertificate,
  OpdReferral,
  OpdReferralTargets,
  OpdVisitType,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api/v1";

function extractCount(res: ApiSuccessEnvelope<unknown[]>): number {
  const pag = res.meta?.pagination;
  if (pag && typeof pag.count === "number") return pag.count;
  return res.data.length;
}

export interface OpdEncounterQueryParams {
  status?: OpdEncounterStatus | "";
  visit_type?: OpdVisitType | "";
  patient_id?: string;
  date?: string;
  search?: string;
  ordering?: string;
  include_completed?: boolean;
  page?: number;
  page_size?: number;
}

function buildEncounterQuery(params: OpdEncounterQueryParams): string {
  const query = new URLSearchParams();
  if (params.status) query.set("status", params.status);
  if (params.visit_type) query.set("visit_type", params.visit_type);
  if (params.patient_id) query.set("patient_id", params.patient_id);
  if (params.date) query.set("date", params.date);
  if (params.search) query.set("search", params.search);
  if (params.ordering) query.set("ordering", params.ordering);
  if (params.include_completed) query.set("include_completed", "true");
  if (params.page) query.set("page", String(params.page));
  if (params.page_size) query.set("page_size", String(params.page_size));
  return query.toString();
}

export async function listOpdWorklistApi(
  params: OpdEncounterQueryParams = {},
): Promise<{ items: OpdEncounterItem[]; totalCount: number }> {
  const qs = buildEncounterQuery(params);
  const res = await apiRequest<OpdEncounterItem[]>(
    qs ? `/opd/worklist/?${qs}` : "/opd/worklist/",
  );
  return { items: res.data, totalCount: extractCount(res) };
}

export async function listOpdEncountersApi(
  params: OpdEncounterQueryParams = {},
): Promise<{ items: OpdEncounterItem[]; totalCount: number }> {
  const qs = buildEncounterQuery(params);
  const res = await apiRequest<OpdEncounterItem[]>(
    qs ? `/opd/encounters/?${qs}` : "/opd/encounters/",
  );
  return { items: res.data, totalCount: extractCount(res) };
}

export async function getOpdEncounterDetailApi(
  encounterId: string,
): Promise<ApiSuccessEnvelope<OpdEncounterItem>> {
  return apiRequest<OpdEncounterItem>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/`,
  );
}

export async function updateOpdEncounterApi(
  encounterId: string,
  payload: OpdEncounterUpdatePayload,
): Promise<ApiSuccessEnvelope<OpdEncounterItem>> {
  return apiRequest<OpdEncounterItem>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export async function startOpdEncounterApi(
  encounterId: string,
): Promise<ApiSuccessEnvelope<OpdEncounterItem>> {
  return apiRequest<OpdEncounterItem>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/start/`,
    {
      method: "POST",
      body: JSON.stringify({}),
    },
  );
}

export async function completeOpdEncounterApi(
  encounterId: string,
): Promise<ApiSuccessEnvelope<OpdEncounterItem>> {
  return apiRequest<OpdEncounterItem>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/complete/`,
    {
      method: "POST",
      body: JSON.stringify({}),
    },
  );
}

export async function getOpdReferralTargetsApi(): Promise<OpdReferralTargets> {
  return (await apiRequestLive<OpdReferralTargets>("/opd/referral-targets/")).data;
}

export async function listOpdEncounterReferralsApi(encounterId: string): Promise<OpdReferral[]> {
  return (await apiRequestLive<OpdReferral[]>(`/opd/encounters/${encodeURIComponent(encounterId)}/referrals/`)).data;
}

export async function listOpdDoctorReferralsApi(direction: "incoming" | "outgoing" | "all" = "all"): Promise<OpdReferral[]> {
  const query = new URLSearchParams({ direction, page_size: "100" });
  return (await apiRequestLive<OpdReferral[]>(`/opd/referrals/?${query}`)).data;
}

export async function createOpdReferralApi(encounterId: string, payload: {
  referral_type: "internal_department" | "internal_doctor" | "external";
  target_department_id?: string;
  target_doctor_id?: string;
  external_specialist_name?: string;
  external_facility_name?: string;
  urgency: "routine" | "urgent" | "emergency";
  reason: string;
  clinical_summary?: string;
}, idempotencyKey: string = crypto.randomUUID()): Promise<OpdReferral> {
  return (await apiRequestLive<OpdReferral>(`/opd/encounters/${encodeURIComponent(encounterId)}/referrals/`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  })).data;
}

export async function cancelOpdReferralApi(referralId: string, reason: string): Promise<OpdReferral> {
  return (await apiRequestLive<OpdReferral>(`/opd/referrals/${encodeURIComponent(referralId)}/cancel/`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  })).data;
}

export async function acknowledgeOpdReferralApi(referralId: string, status: "accepted" | "completed", note = ""): Promise<OpdReferral> {
  return (await apiRequestLive<OpdReferral>(`/opd/referrals/${encodeURIComponent(referralId)}/acknowledge/`, {
    method: "POST",
    body: JSON.stringify({ status, note }),
  })).data;
}

export async function listOpdAdmissionRecommendationsApi(encounterId: string): Promise<OpdAdmissionRecommendation[]> {
  return (await apiRequestLive<OpdAdmissionRecommendation[]>(`/opd/encounters/${encodeURIComponent(encounterId)}/admission-recommendation/`)).data;
}

export async function createOpdAdmissionRecommendationApi(encounterId: string, payload: {
  recommended_department_id?: string;
  admission_type: "elective" | "urgent" | "emergency" | "day_care";
  preferred_ward_type: "general" | "semi_private" | "private" | "icu" | "isolation" | "maternity";
  provisional_diagnosis: string;
  clinical_indication: string;
  estimated_length_of_stay_days?: number;
  isolation_required: boolean;
}, idempotencyKey: string = crypto.randomUUID()): Promise<OpdAdmissionRecommendation> {
  return (await apiRequestLive<OpdAdmissionRecommendation>(`/opd/encounters/${encodeURIComponent(encounterId)}/admission-recommendation/`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  })).data;
}

export async function cancelOpdAdmissionRecommendationApi(recommendationId: string, reason: string): Promise<OpdAdmissionRecommendation> {
  return (await apiRequestLive<OpdAdmissionRecommendation>(`/opd/admission-recommendations/${encodeURIComponent(recommendationId)}/cancel/`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  })).data;
}

export async function listOpdCertificatesApi(encounterId: string): Promise<OpdMedicalCertificate[]> {
  return (await apiRequestLive<OpdMedicalCertificate[]>(`/opd/encounters/${encodeURIComponent(encounterId)}/certificates/`)).data;
}

export async function createOpdCertificateApi(encounterId: string, payload: {
  certificate_type: "sick_leave" | "fitness" | "attendance" | "medical_unfitness";
  valid_from: string;
  valid_to?: string;
  rest_days?: number;
  fitness_status?: string;
  clinical_remarks: string;
}, idempotencyKey: string = crypto.randomUUID()): Promise<OpdMedicalCertificate> {
  return (await apiRequestLive<OpdMedicalCertificate>(`/opd/encounters/${encodeURIComponent(encounterId)}/certificates/`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  })).data;
}

export async function cancelOpdCertificateApi(certificateId: string, reason: string): Promise<OpdMedicalCertificate> {
  return (await apiRequestLive<OpdMedicalCertificate>(`/opd/certificates/${encodeURIComponent(certificateId)}/cancel/`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  })).data;
}

export async function getOpdFollowUpPlanApi(encounterId: string): Promise<OpdFollowUpPlan | null> {
  return (await apiRequestLive<OpdFollowUpPlan | null>(`/opd/encounters/${encodeURIComponent(encounterId)}/follow-up-plan/`)).data;
}

export async function saveOpdFollowUpPlanApi(encounterId: string, payload: {
  follow_up_date: string;
  follow_up_department_id?: string;
  instructions: string;
  warning_signs?: string;
}): Promise<OpdFollowUpPlan> {
  return (await apiRequestLive<OpdFollowUpPlan>(`/opd/encounters/${encodeURIComponent(encounterId)}/follow-up-plan/`, {
    method: "PUT",
    body: JSON.stringify(payload),
  })).data;
}

async function fetchOpdPdf(path: string): Promise<Blob> {
  const url = path.startsWith("/api/") ? path : `${API_BASE}${path}`;
  const response = await fetch(url, { credentials: "include", headers: { Accept: "application/pdf" } });
  if (!response.ok) throw new Error("The authorized OPD PDF could not be retrieved.");
  return response.blob();
}

export async function downloadOpdConsultationSummaryApi(encounterId: string): Promise<Blob> {
  return fetchOpdPdf(`/opd/encounters/${encodeURIComponent(encounterId)}/summary-pdf/?download=1`);
}

export async function downloadOpdCertificatePdfApi(certificateId: string): Promise<Blob> {
  return fetchOpdPdf(`/opd/certificates/${encodeURIComponent(certificateId)}/pdf/?download=1`);
}
