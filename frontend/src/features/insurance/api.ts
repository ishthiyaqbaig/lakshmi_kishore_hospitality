import { apiRequest } from "@/lib/api/client";
import type {
  InsuranceClaim,
  InsuranceClaimReconciliation,
  InsuranceClaimStatusReport,
  InsuranceEligibility,
  InsuranceEligibilityCreatePayload,
  InsurancePreAuthorization,
  InsuranceReceivableSummary,
  InsurerMaster,
  InsurerUpsertPayload,
  PatientInsurancePolicyCreatePayload,
  PatientInsurancePolicy,
  TpaMaster,
  TpaUpsertPayload,
} from "./types";

const PAGE_SIZE = "100";

export async function listInsuranceClaims(): Promise<InsuranceClaim[]> {
  const response = await apiRequest<InsuranceClaim[]>(
    `/insurance/claims/?page_size=${PAGE_SIZE}`,
  );
  return response.data;
}

export async function getInsuranceClaim(id: string): Promise<InsuranceClaim> {
  const response = await apiRequest<InsuranceClaim>(
    `/insurance/claims/${encodeURIComponent(id)}/`,
  );
  return response.data;
}

export async function createInsuranceClaim(
  payload: Record<string, unknown>,
  idempotencyKey: string,
): Promise<InsuranceClaim> {
  const response = await apiRequest<InsuranceClaim>("/insurance/claims/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
  return response.data;
}

export async function getInsuranceClaimReconciliation(
  id: string,
): Promise<InsuranceClaimReconciliation> {
  const response = await apiRequest<InsuranceClaimReconciliation>(
    `/insurance/claims/${encodeURIComponent(id)}/reconcile/`,
  );
  return response.data;
}

export async function listInsuranceReceivables(): Promise<
  InsuranceReceivableSummary[]
> {
  const response = await apiRequest<InsuranceReceivableSummary[]>(
    "/insurance/receivables/",
  );
  return response.data;
}

export async function getInsuranceClaimStatusReport(
  filters: {
    insurer_id?: string;
    tpa_id?: string;
    status?: string;
    created_from?: string;
    created_to?: string;
    policy_valid_to_from?: string;
    policy_valid_to_to?: string;
  } = {},
): Promise<InsuranceClaimStatusReport> {
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  const query = params.size ? `?${params.toString()}` : "";
  const response = await apiRequest<InsuranceClaimStatusReport>(
    `/insurance/reports/claims/${query}`,
  );
  return response.data;
}

export async function listInsurancePreAuthorizations(): Promise<
  InsurancePreAuthorization[]
> {
  const response = await apiRequest<InsurancePreAuthorization[]>(
    `/insurance/preauths/?page_size=${PAGE_SIZE}`,
  );
  return response.data;
}

export async function createInsurancePreAuthorization(
  payload: Record<string, unknown>,
  idempotencyKey: string,
): Promise<InsurancePreAuthorization> {
  const response = await apiRequest<InsurancePreAuthorization>(
    "/insurance/preauths/",
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
  return response.data;
}

export async function listInsurers(): Promise<InsurerMaster[]> {
  const response = await apiRequest<InsurerMaster[]>(
    `/insurance/insurers/?page_size=${PAGE_SIZE}`,
  );
  return response.data;
}

export async function createInsurer(
  payload: InsurerUpsertPayload,
  idempotencyKey: string,
): Promise<InsurerMaster> {
  const response = await apiRequest<InsurerMaster>("/insurance/insurers/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
  return response.data;
}

export async function listTpas(): Promise<TpaMaster[]> {
  const response = await apiRequest<TpaMaster[]>(
    `/insurance/tpas/?page_size=${PAGE_SIZE}`,
  );
  return response.data;
}

export async function createTpa(
  payload: TpaUpsertPayload,
  idempotencyKey: string,
): Promise<TpaMaster> {
  const response = await apiRequest<TpaMaster>("/insurance/tpas/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
  return response.data;
}

export async function listInsurancePolicies(): Promise<
  PatientInsurancePolicy[]
> {
  const response = await apiRequest<PatientInsurancePolicy[]>(
    `/insurance/policies/?page_size=${PAGE_SIZE}`,
  );
  return response.data;
}

export async function createInsurancePolicy(
  payload: PatientInsurancePolicyCreatePayload,
  idempotencyKey: string,
): Promise<PatientInsurancePolicy> {
  const response = await apiRequest<PatientInsurancePolicy>(
    "/insurance/policies/",
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
  return response.data;
}

export async function listInsuranceEligibility(): Promise<
  InsuranceEligibility[]
> {
  const response = await apiRequest<InsuranceEligibility[]>(
    `/insurance/eligibilities/?page_size=${PAGE_SIZE}`,
  );
  return response.data;
}

export async function createInsuranceEligibility(
  payload: InsuranceEligibilityCreatePayload,
  idempotencyKey: string,
): Promise<InsuranceEligibility> {
  const response = await apiRequest<InsuranceEligibility>(
    "/insurance/eligibilities/",
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
  return response.data;
}

export async function runInsuranceAction(
  path: string,
  payload: Record<string, unknown> = {},
) {
  const response = await apiRequest<unknown>(path, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return response.data;
}
