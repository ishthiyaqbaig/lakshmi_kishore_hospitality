import { apiRequest } from "@/lib/api/client";
import type { InsuranceClaim, InsurancePreAuthorization } from "./types";

const PAGE_SIZE = "100";

export async function listInsuranceClaims(): Promise<InsuranceClaim[]> {
  const response = await apiRequest<InsuranceClaim[]>(`/insurance/claims/?page_size=${PAGE_SIZE}`);
  return response.data;
}

export async function getInsuranceClaim(id: string): Promise<InsuranceClaim> {
  const response = await apiRequest<InsuranceClaim>(`/insurance/claims/${encodeURIComponent(id)}/`);
  return response.data;
}

export async function listInsurancePreAuthorizations(): Promise<InsurancePreAuthorization[]> {
  const response = await apiRequest<InsurancePreAuthorization[]>(`/insurance/preauths/?page_size=${PAGE_SIZE}`);
  return response.data;
}

export async function runInsuranceAction(path: string, payload: Record<string, unknown> = {}) {
  const response = await apiRequest<unknown>(path, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return response.data;
}
