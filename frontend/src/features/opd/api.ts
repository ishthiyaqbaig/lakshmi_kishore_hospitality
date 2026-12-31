import { apiRequest, apiRequestLive, apiUrl, type ApiSuccessEnvelope } from "@/lib/api/client";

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
  OpdAdmissionRecommendation,
  OpdAdmissionRecommendationCreatePayload,
  OpdFollowUpPlan,
  OpdFollowUpPlanPayload,
  OpdMedicalCertificate,
  OpdMedicalCertificateCreatePayload,
  OpdReferral,
  OpdReferralCreatePayload,
  OpdReferralTargets,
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
  const response = await apiRequest<OpdReferralTargets>("/opd/referral-targets/");
  return response.data;
}

export async function listOpdEncounterReferralsApi(
  encounterId: string,
): Promise<OpdReferral[]> {
  const response = await apiRequest<OpdReferral[]>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/referrals/`,
  );
  return response.data;
}

export async function listOpdDoctorReferralsApi(
  direction: "all" | "incoming" | "outgoing" = "all",
): Promise<OpdReferral[]> {
  const response = await apiRequest<OpdReferral[]>(
    `/opd/referrals/?direction=${encodeURIComponent(direction)}`,
  );
  return response.data;
}

export async function createOpdReferralApi(
  encounterId: string,
  payload: OpdReferralCreatePayload,
  idempotencyKey: string,
): Promise<OpdReferral> {
  const response = await apiRequest<OpdReferral>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/referrals/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
  return response.data;
}

export async function acknowledgeOpdReferralApi(
  referralId: string,
  status: "accepted" | "completed",
  note = "",
): Promise<OpdReferral> {
  const response = await apiRequest<OpdReferral>(
    `/opd/referrals/${encodeURIComponent(referralId)}/acknowledge/`,
    { method: "POST", body: JSON.stringify({ status, note }) },
  );
  return response.data;
}

export async function cancelOpdReferralApi(
  referralId: string,
  reason: string,
): Promise<OpdReferral> {
  const response = await apiRequest<OpdReferral>(
    `/opd/referrals/${encodeURIComponent(referralId)}/cancel/`,
    { method: "POST", body: JSON.stringify({ reason }) },
  );
  return response.data;
}

export async function listOpdAdmissionRecommendationsApi(
  encounterId: string,
): Promise<OpdAdmissionRecommendation[]> {
  const response = await apiRequest<OpdAdmissionRecommendation[]>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/admission-recommendation/`,
  );
  return response.data;
}

export async function createOpdAdmissionRecommendationApi(
  encounterId: string,
  payload: OpdAdmissionRecommendationCreatePayload,
  idempotencyKey: string,
): Promise<OpdAdmissionRecommendation> {
  const response = await apiRequest<OpdAdmissionRecommendation>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/admission-recommendation/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
  return response.data;
}

export async function cancelOpdAdmissionRecommendationApi(
  recommendationId: string,
  reason: string,
): Promise<OpdAdmissionRecommendation> {
  const response = await apiRequest<OpdAdmissionRecommendation>(
    `/opd/admission-recommendations/${encodeURIComponent(recommendationId)}/cancel/`,
    { method: "POST", body: JSON.stringify({ reason }) },
  );
  return response.data;
}

export async function listOpdCertificatesApi(
  encounterId: string,
): Promise<OpdMedicalCertificate[]> {
  const response = await apiRequest<OpdMedicalCertificate[]>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/certificates/`,
  );
  return response.data;
}

export async function createOpdCertificateApi(
  encounterId: string,
  payload: OpdMedicalCertificateCreatePayload,
  idempotencyKey: string,
): Promise<OpdMedicalCertificate> {
  const response = await apiRequest<OpdMedicalCertificate>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/certificates/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
  return response.data;
}

export async function cancelOpdCertificateApi(
  certificateId: string,
  reason: string,
): Promise<OpdMedicalCertificate> {
  const response = await apiRequest<OpdMedicalCertificate>(
    `/opd/certificates/${encodeURIComponent(certificateId)}/cancel/`,
    { method: "POST", body: JSON.stringify({ reason }) },
  );
  return response.data;
}

export async function getOpdFollowUpPlanApi(
  encounterId: string,
): Promise<OpdFollowUpPlan | null> {
  const response = await apiRequest<OpdFollowUpPlan | null>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/follow-up-plan/`,
  );
  return response.data;
}

export async function saveOpdFollowUpPlanApi(
  encounterId: string,
  payload: OpdFollowUpPlanPayload,
): Promise<OpdFollowUpPlan> {
  const response = await apiRequest<OpdFollowUpPlan>(
    `/opd/encounters/${encodeURIComponent(encounterId)}/follow-up-plan/`,
    { method: "PUT", body: JSON.stringify(payload) },
  );
  return response.data;
}

async function downloadOpdPdf(path: string): Promise<Blob> {
  const response = await fetch(apiUrl(path), {
    method: "GET",
    headers: { Accept: "application/pdf" },
    credentials: "include",
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw error ?? new Error(`Unable to download OPD PDF (HTTP ${response.status}).`);
  }
  return response.blob();
}

export function downloadOpdConsultationSummaryApi(encounterId: string): Promise<Blob> {
  return downloadOpdPdf(
    `/opd/encounters/${encodeURIComponent(encounterId)}/summary-pdf/`,
  );
}

export function downloadOpdCertificatePdfApi(certificateId: string): Promise<Blob> {
  return downloadOpdPdf(
    `/opd/certificates/${encodeURIComponent(certificateId)}/pdf/?download=true`,
  );
}
