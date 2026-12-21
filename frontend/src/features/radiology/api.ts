import { apiRequest } from "@/lib/api/client";

import type {
  ImagingAttachment,
  ImagingModality,
  ImagingOrder,
  ImagingOrderEvent,
  ImagingPriority,
  ImagingProcedure,
  ImagingReport,
  RadPaginationMeta,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api/v1";

export interface RadPage<T> {
  items: T[];
  pagination: RadPaginationMeta | null;
}

export function radErrorText(error: unknown, fallback = "Unable to complete radiology request.") {
  if (error && typeof error === "object" && "error" in error) {
    const payload = error as { error?: { message?: string } };
    return payload.error?.message || fallback;
  }
  return error instanceof Error ? error.message : fallback;
}

export async function listRadiologyModalities(): Promise<ImagingModality[]> {
  return (await apiRequest<ImagingModality[]>("/radiology/modalities/?page_size=100")).data;
}

export async function createRadiologyModality(payload: {
  code: string;
  name: string;
  is_active?: boolean;
}): Promise<ImagingModality> {
  return (
    await apiRequest<ImagingModality>("/radiology/modalities/", {
      method: "POST",
      body: JSON.stringify(payload),
    })
  ).data;
}

export async function listRadiologyProcedures(search = ""): Promise<ImagingProcedure[]> {
  const params = new URLSearchParams({ page_size: "100" });
  if (search) params.set("search", search);
  return (await apiRequest<ImagingProcedure[]>(`/radiology/procedures/?${params}`)).data;
}

export async function createRadiologyProcedure(payload: {
  modality: string;
  service: string;
  code: string;
  name: string;
  description?: string;
  preparation_instructions?: string;
  duration_minutes?: number | null;
  is_active?: boolean;
}): Promise<ImagingProcedure> {
  return (
    await apiRequest<ImagingProcedure>("/radiology/procedures/", {
      method: "POST",
      body: JSON.stringify(payload),
    })
  ).data;
}

export async function updateRadiologyProcedure(
  procedureId: string,
  payload: Partial<{
    code: string;
    name: string;
    description: string;
    preparation_instructions: string;
    duration_minutes: number | null;
    is_active: boolean;
  }>,
): Promise<ImagingProcedure> {
  return (
    await apiRequest<ImagingProcedure>(`/radiology/procedures/${procedureId}/`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    })
  ).data;
}

export async function listRadiologyOrders(params: {
  search?: string;
  status?: string;
  priority?: string;
  encounterId?: string;
  page?: number;
  pageSize?: number;
} = {}): Promise<RadPage<ImagingOrder>> {
  const qs = new URLSearchParams({ page_size: String(params.pageSize ?? 50) });
  if (params.page) qs.set("page", String(params.page));
  if (params.search) qs.set("search", params.search);
  if (params.status) qs.set("status", params.status);
  if (params.priority) qs.set("priority", params.priority);
  if (params.encounterId) qs.set("encounter_id", params.encounterId);
  const res = await apiRequest<ImagingOrder[]>(`/radiology/orders/?${qs}`);
  return { items: res.data, pagination: res.meta.pagination as RadPaginationMeta | null };
}

export async function createRadiologyOrder(payload: {
  patient_id: string;
  encounter_id: string;
  procedure_id: string;
  priority: ImagingPriority;
  clinical_indication: string;
  instructions?: string;
  idempotency_key: string;
}): Promise<ImagingOrder> {
  return (
    await apiRequest<ImagingOrder>("/radiology/orders/", {
      method: "POST",
      body: JSON.stringify(payload),
    })
  ).data;
}

export async function getRadiologyOrderHistory(orderId: string): Promise<ImagingOrderEvent[]> {
  return (await apiRequest<ImagingOrderEvent[]>(`/radiology/orders/${orderId}/history/`)).data;
}

export async function scheduleRadiologyOrder(
  orderId: string,
  scheduledFor: string,
  reason = "",
): Promise<ImagingOrder> {
  return (
    await apiRequest<ImagingOrder>(`/radiology/orders/${orderId}/schedule/`, {
      method: "POST",
      body: JSON.stringify({ scheduled_for: scheduledFor, reason }),
    })
  ).data;
}

export async function prepareRadiologyOrder(
  orderId: string,
  status: "pending" | "complete" | "not_required",
  notes = "",
): Promise<ImagingOrder> {
  return (
    await apiRequest<ImagingOrder>(`/radiology/orders/${orderId}/prepare/`, {
      method: "POST",
      body: JSON.stringify({ status, notes }),
    })
  ).data;
}

export async function startRadiologyOrder(orderId: string): Promise<ImagingOrder> {
  return (
    await apiRequest<ImagingOrder>(`/radiology/orders/${orderId}/start/`, {
      method: "POST",
      body: "{}",
    })
  ).data;
}

export async function completeRadiologyOrder(orderId: string): Promise<ImagingOrder> {
  return (
    await apiRequest<ImagingOrder>(`/radiology/orders/${orderId}/complete/`, {
      method: "POST",
      body: "{}",
    })
  ).data;
}

export async function cancelRadiologyOrder(orderId: string, reason: string): Promise<ImagingOrder> {
  return (
    await apiRequest<ImagingOrder>(`/radiology/orders/${orderId}/cancel/`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    })
  ).data;
}

export async function listRadiologyReports(params: {
  search?: string;
  status?: string;
  encounterId?: string;
  page?: number;
} = {}): Promise<RadPage<ImagingReport>> {
  const qs = new URLSearchParams({ page_size: "50" });
  if (params.page) qs.set("page", String(params.page));
  if (params.search) qs.set("search", params.search);
  if (params.status) qs.set("status", params.status);
  if (params.encounterId) qs.set("encounter_id", params.encounterId);
  const res = await apiRequest<ImagingReport[]>(`/radiology/reports/?${qs}`);
  return { items: res.data, pagination: res.meta.pagination as RadPaginationMeta | null };
}

export async function createRadiologyReport(payload: {
  order_id: string;
  technique?: string;
  findings: string;
  impression: string;
  recommendations?: string;
}): Promise<ImagingReport> {
  return (
    await apiRequest<ImagingReport>("/radiology/reports/", {
      method: "POST",
      body: JSON.stringify(payload),
    })
  ).data;
}

export async function updateRadiologyReportDraft(
  reportId: string,
  payload: Partial<{
    technique: string;
    findings: string;
    impression: string;
    recommendations: string;
  }>,
): Promise<ImagingReport> {
  return (
    await apiRequest<ImagingReport>(`/radiology/reports/${reportId}/`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    })
  ).data;
}

export async function approveRadiologyReport(reportId: string): Promise<ImagingReport> {
  return (
    await apiRequest<ImagingReport>(`/radiology/reports/${reportId}/approve/`, {
      method: "POST",
      body: "{}",
    })
  ).data;
}

export async function releaseRadiologyReport(reportId: string): Promise<ImagingReport> {
  return (
    await apiRequest<ImagingReport>(`/radiology/reports/${reportId}/release/`, {
      method: "POST",
      body: "{}",
    })
  ).data;
}

export async function amendRadiologyReport(
  reportId: string,
  payload: {
    technique?: string;
    findings: string;
    impression: string;
    recommendations?: string;
    amendment_reason: string;
  },
): Promise<ImagingReport> {
  return (
    await apiRequest<ImagingReport>(`/radiology/reports/${reportId}/amend/`, {
      method: "POST",
      body: JSON.stringify(payload),
    })
  ).data;
}

export async function downloadRadiologyReportPdf(reportId: string, version?: number): Promise<Blob> {
  const qs = version ? `?version=${version}` : "";
  const response = await fetch(`${API_BASE}/radiology/reports/${reportId}/pdf/${qs}`, {
    credentials: "include",
  });
  if (!response.ok) {
    throw new Error("Unable to download radiology report PDF.");
  }
  return response.blob();
}

export async function listRadiologyOrderAttachments(orderId: string): Promise<ImagingAttachment[]> {
  return (await apiRequest<ImagingAttachment[]>(`/radiology/orders/${orderId}/attachments/?page_size=50`)).data;
}

export async function uploadRadiologyOrderAttachment(
  orderId: string,
  file: File,
  reportId?: string,
): Promise<ImagingAttachment> {
  const form = new FormData();
  form.append("file", file);
  if (reportId) form.append("report_id", reportId);
  return (
    await apiRequest<ImagingAttachment>(`/radiology/orders/${orderId}/attachments/`, {
      method: "POST",
      body: form,
    })
  ).data;
}

export async function downloadRadiologyAttachment(attachmentId: string): Promise<Blob> {
  const response = await fetch(`${API_BASE}/radiology/attachments/${attachmentId}/download/`, {
    credentials: "include",
  });
  if (!response.ok) {
    throw new Error("Attachment cannot be downloaded until cleared from quarantine.");
  }
  return response.blob();
}
