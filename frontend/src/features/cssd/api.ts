import { apiRequest, type ApiErrorEnvelope } from "@/lib/api/client";

import type {
  CssdBatch,
  CssdCategory,
  CssdDecontaminationOrder,
  CssdDistribution,
  CssdEquipment,
  CssdInstrument,
  CssdInstrumentSet,
  CssdOverviewMetrics,
  CssdPackage,
  CssdRecall,
  CssdReceipt,
  CssdReturn,
  CssdTraceabilityRow,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api/v1";

export function extractCssdError(err: unknown): string {
  if (err && typeof err === "object" && "error" in err) {
    const apiErr = err as ApiErrorEnvelope;
    if (apiErr.error.field_errors) {
      const first = Object.entries(apiErr.error.field_errors)[0];
      if (first?.[1]?.length) return `${first[0]}: ${first[1][0]}`;
    }
    return apiErr.error.message;
  }
  return err instanceof Error ? err.message : "An unexpected CSSD error occurred.";
}

export async function fetchCssdOverview(): Promise<CssdOverviewMetrics> {
  const res = await apiRequest<CssdOverviewMetrics>("/cssd/overview/");
  return res.data;
}

export async function fetchCssdCategories(): Promise<CssdCategory[]> {
  const res = await apiRequest<CssdCategory[]>("/cssd/categories/?page_size=100");
  return res.data;
}

export async function createCssdCategory(payload: Record<string, unknown>): Promise<CssdCategory> {
  const res = await apiRequest<CssdCategory>("/cssd/categories/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchCssdInstruments(): Promise<CssdInstrument[]> {
  const res = await apiRequest<CssdInstrument[]>("/cssd/instruments/?page_size=100");
  return res.data;
}

export async function createCssdInstrument(payload: Record<string, unknown>): Promise<CssdInstrument> {
  const res = await apiRequest<CssdInstrument>("/cssd/instruments/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function updateCssdInstrument(
  id: string,
  payload: Record<string, unknown>,
): Promise<CssdInstrument> {
  const res = await apiRequest<CssdInstrument>(`/cssd/instruments/${id}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchCssdSets(): Promise<CssdInstrumentSet[]> {
  const res = await apiRequest<CssdInstrumentSet[]>("/cssd/instrument-sets/?page_size=100");
  return res.data;
}

export async function createCssdSet(payload: Record<string, unknown>): Promise<CssdInstrumentSet> {
  const res = await apiRequest<CssdInstrumentSet>("/cssd/instrument-sets/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function updateCssdSet(
  id: string,
  payload: Record<string, unknown>,
): Promise<CssdInstrumentSet> {
  const res = await apiRequest<CssdInstrumentSet>(`/cssd/instrument-sets/${id}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchCssdEquipment(): Promise<CssdEquipment[]> {
  const res = await apiRequest<CssdEquipment[]>("/cssd/equipment/?page_size=100");
  return res.data;
}

export async function createCssdEquipment(payload: Record<string, unknown>): Promise<CssdEquipment> {
  const res = await apiRequest<CssdEquipment>("/cssd/equipment/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function updateCssdEquipment(
  id: string,
  payload: Record<string, unknown>,
): Promise<CssdEquipment> {
  const res = await apiRequest<CssdEquipment>(`/cssd/equipment/${id}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchCssdReceipts(): Promise<CssdReceipt[]> {
  const res = await apiRequest<CssdReceipt[]>("/cssd/receipts/?page_size=50");
  return res.data;
}

export async function createCssdReceipt(payload: Record<string, unknown>): Promise<CssdReceipt> {
  const res = await apiRequest<CssdReceipt>("/cssd/receipts/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchDecontaminationOrders(): Promise<CssdDecontaminationOrder[]> {
  const res = await apiRequest<CssdDecontaminationOrder[]>("/cssd/decontamination/?page_size=50");
  return res.data;
}

export async function advanceDecontamination(
  id: string,
  payload: Record<string, unknown>,
): Promise<CssdDecontaminationOrder> {
  const res = await apiRequest<CssdDecontaminationOrder>(`/cssd/decontamination/${id}/advance/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchCssdPackages(): Promise<CssdPackage[]> {
  const res = await apiRequest<CssdPackage[]>("/cssd/packages/?page_size=50");
  return res.data;
}

export async function createCssdPackage(payload: Record<string, unknown>): Promise<CssdPackage> {
  const res = await apiRequest<CssdPackage>("/cssd/packages/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function expireCssdPackage(id: string): Promise<CssdPackage> {
  const res = await apiRequest<CssdPackage>(`/cssd/packages/${id}/expire/`, {
    method: "POST",
    body: JSON.stringify({}),
  });
  return res.data;
}

export async function fetchCssdBatches(): Promise<CssdBatch[]> {
  const res = await apiRequest<CssdBatch[]>("/cssd/batches/?page_size=50");
  return res.data;
}

export async function createCssdBatch(payload: Record<string, unknown>): Promise<CssdBatch> {
  const res = await apiRequest<CssdBatch>("/cssd/batches/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function advanceCssdBatch(
  id: string,
  payload: Record<string, unknown>,
): Promise<CssdBatch> {
  const res = await apiRequest<CssdBatch>(`/cssd/batches/${id}/advance/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function releaseCssdBatch(
  id: string,
  payload: Record<string, unknown>,
): Promise<CssdBatch> {
  const res = await apiRequest<CssdBatch>(`/cssd/batches/${id}/release/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchCssdDistributions(): Promise<CssdDistribution[]> {
  const res = await apiRequest<CssdDistribution[]>("/cssd/distributions/?page_size=50");
  return res.data;
}

export async function createCssdDistribution(
  payload: Record<string, unknown>,
): Promise<CssdDistribution> {
  const res = await apiRequest<CssdDistribution>("/cssd/distributions/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function acknowledgeCssdDistribution(
  id: string,
  payload: Record<string, unknown> = {},
): Promise<CssdDistribution> {
  const res = await apiRequest<CssdDistribution>(`/cssd/distributions/${id}/acknowledge/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchCssdReturns(): Promise<CssdReturn[]> {
  const res = await apiRequest<CssdReturn[]>("/cssd/returns/?page_size=50");
  return res.data;
}

export async function createCssdReturn(payload: Record<string, unknown>): Promise<CssdReturn> {
  const res = await apiRequest<CssdReturn>("/cssd/returns/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchCssdRecalls(): Promise<CssdRecall[]> {
  const res = await apiRequest<CssdRecall[]>("/cssd/recalls/?page_size=50");
  return res.data;
}

export async function createCssdRecall(payload: Record<string, unknown>): Promise<CssdRecall> {
  const res = await apiRequest<CssdRecall>("/cssd/recalls/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function advanceCssdRecall(
  id: string,
  payload: Record<string, unknown>,
): Promise<CssdRecall> {
  const res = await apiRequest<CssdRecall>(`/cssd/recalls/${id}/advance/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchCssdTraceability(q: string): Promise<CssdTraceabilityRow[]> {
  const res = await apiRequest<CssdTraceabilityRow[]>(
    `/cssd/traceability/?q=${encodeURIComponent(q)}`,
  );
  return res.data;
}

export async function downloadCssdCsv(): Promise<void> {
  const response = await fetch(`${API_BASE}/cssd/reports/export/`, {
    method: "GET",
    credentials: "include",
  });
  if (!response.ok) throw new Error("Unable to export CSSD report.");
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "cssd_sterilization_batches.csv";
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
