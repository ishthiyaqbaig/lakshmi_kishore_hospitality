import { apiRequest } from "@/lib/api/client";

import type {
  LabBillingService,
  LabDashboardSummary,
  LabOrder,
  LabPriority,
  LabReport,
  LabResult,
  LabResultHistory,
  LabSample,
  LabSampleEvent,
  LabTest,
  LabTestPackage,
  LabTestCategory,
  LabTurnaroundRow,
  LabWorkloadRow,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api/v1";

export interface LabPaginationMeta {
  page: number;
  page_size: number;
  count: number;
  total_pages: number;
  next: string | null;
  previous: string | null;
}

export interface LabPage<T> {
  items: T[];
  pagination: LabPaginationMeta | null;
}

async function requestLabPage<T>(path: string): Promise<LabPage<T>> {
  const response = await apiRequest<T[]>(path);
  return { items: response.data, pagination: response.meta.pagination as LabPaginationMeta | null };
}

export async function getLabDashboard() {
  return (await apiRequest<LabDashboardSummary>("/lab/dashboard/")).data;
}

export async function listLabBillingServices() {
  return (await apiRequest<LabBillingService[]>("/lab/billing-services/")).data;
}

export async function listLabCategories() {
  return (await apiRequest<LabTestCategory[]>("/lab/categories/?page_size=100")).data;
}

export async function createLabCategory(payload: { code: string; name: string; description?: string }) {
  return (await apiRequest<LabTestCategory>("/lab/categories/", { method: "POST", body: JSON.stringify(payload) })).data;
}

export async function listLabTests(search = "") {
  const params = new URLSearchParams({ page_size: "100" });
  if (search) params.set("search", search);
  return (await apiRequest<LabTest[]>(`/lab/tests/?${params}`)).data;
}

export async function listLabTestsPage(search = "", page = 1) {
  const params = new URLSearchParams({ page: String(page) });
  if (search) params.set("search", search);
  return requestLabPage<LabTest>(`/lab/tests/?${params}`);
}

export async function createLabTest(payload: Partial<LabTest>) {
  return (await apiRequest<LabTest>("/lab/tests/", { method: "POST", body: JSON.stringify(payload) })).data;
}

export async function updateLabTest(
  id: string,
  payload: Partial<LabTest>
) {
  return (
    await apiRequest<LabTest>(`/lab/tests/${id}/`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    })
  ).data;
}
export async function listLabTestPackages() {
  const params = new URLSearchParams({ page_size: "100" });
  return (await apiRequest<LabTestPackage[]>(`/lab/packages/?${params}`)).data;
}

export async function createLabTestPackage(payload: {
  package_code: string;
  package_name: string;
  description?: string;
  test_ids: string[];
}) {
  return (await apiRequest<LabTestPackage>("/lab/packages/", {
    method: "POST",
    body: JSON.stringify(payload),
  })).data;
}

export async function listLabOrders(search = "", encounterId = "") {
  const params = new URLSearchParams({ page_size: "100" });
  if (search) params.set("search", search);
  if (encounterId) params.set("encounter_id", encounterId);
  return (await apiRequest<LabOrder[]>(`/lab/orders/?${params}`)).data;
}

export async function listLabOrdersPage(search = "", page = 1, status = "", encounterId = "") {
  const params = new URLSearchParams({ page: String(page) });
  if (search) params.set("search", search);
  if (status) params.set("status", status);
  if (encounterId) params.set("encounter_id", encounterId);
  return requestLabPage<LabOrder>(`/lab/orders/?${params}`);
}

export async function cancelLabOrder(id: string, reason: string) {
  return (await apiRequest<LabOrder>(`/lab/orders/${id}/cancel/`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  })).data;
}

export async function createLabOrder(payload: {
  patient_id: string;
  encounter_id?: string | null;
  ordering_department_id?: string;
  lab_department_id?: string;
  test_ids: string[];
  package_ids?: string[];
  priority: LabPriority;
  clinical_notes?: string;
}, idempotencyKey: string = crypto.randomUUID()) {
  return (await apiRequest<LabOrder>("/lab/orders/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  })).data;
}

export async function listLabSamples(search = "", status = "") {
  const params = new URLSearchParams({ page_size: "100" });
  if (search) params.set("search", search);
  if (status) params.set("status", status);
  return (await apiRequest<LabSample[]>(`/lab/samples/?${params}`)).data;
}

export async function listLabSamplesPage(search = "", status = "", page = 1) {
  const params = new URLSearchParams({ page: String(page) });
  if (search) params.set("search", search);
  if (status) params.set("status", status);
  return requestLabPage<LabSample>(`/lab/samples/?${params}`);
}

async function postSampleAction(sampleId: string, action: string, payload?: Record<string, unknown>) {
  return (await apiRequest<LabSample>(`/lab/samples/${sampleId}/${action}/`, {
    method: "POST",
    body: JSON.stringify(payload || {}),
  })).data;
}

export const collectLabSample = (id: string, verifiedPatientUhid: string, verifiedOrderNumber: string, notes = "") => postSampleAction(id, "collect", { verified_patient_uhid: verifiedPatientUhid, verified_order_number: verifiedOrderNumber, notes });
export const receiveLabSample = (id: string) => postSampleAction(id, "receive");
export const acceptLabSample = (id: string) => postSampleAction(id, "accept");
export const rejectLabSample = (id: string, reason: string) => postSampleAction(id, "reject", { reason });
export const recollectLabSample = (id: string) => postSampleAction(id, "recollect");
export const startLabProcessing = (id: string) => postSampleAction(id, "start-processing");

export async function listLabSampleHistory(sampleId: string) {
  return (await apiRequest<LabSampleEvent[]>(`/lab/samples/${sampleId}/history/`)).data;
}

export async function getLabProcessingWorklist() {
  return (await apiRequest<LabSample[]>("/lab/worklists/processing/?page_size=100")).data;
}

export async function getLabProcessingWorklistPage(page = 1) {
  return requestLabPage<LabSample>(`/lab/worklists/processing/?page=${page}`);
}

export async function listLabResults(status = "") {
  const params = new URLSearchParams({ page_size: "100" });
  if (status) params.set("status", status);
  return (await apiRequest<LabResult[]>(`/lab/results/?${params}`)).data;
}

export async function listLabResultsPage(status = "", page = 1, search = "") {
  const params = new URLSearchParams({ page: String(page) });
  if (status) params.set("status", status);
  if (search) params.set("search", search);
  return requestLabPage<LabResult>(`/lab/results/?${params}`);
}

export async function createLabResult(payload: {
  order_item_id: string;
  sample_id: string;
  result_value: string;
  numeric_value?: string | null;
  unit?: string;
  processing_notes?: string;
}) {
  return (await apiRequest<LabResult>("/lab/results/", { method: "POST", body: JSON.stringify(payload) })).data;
}

export async function updateLabResult(
  id: string,
  payload: {
    result_value?: string;
    numeric_value?: string | null;
    unit?: string;
    processing_notes?: string;
  },
) {
  return (await apiRequest<LabResult>(`/lab/results/${id}/`, { method: "PATCH", body: JSON.stringify(payload) })).data;
}

export async function listLabResultHistory(id: string) {
  return (await apiRequest<LabResultHistory>(`/lab/results/${id}/history/`)).data;
}

export async function amendLabResult(id: string, payload: { result_value?: string; numeric_value?: string | null; unit?: string; processing_notes?: string; correction_reason: string }) {
  return (await apiRequest<LabResult>(`/lab/results/${id}/amend/`, { method: "POST", body: JSON.stringify(payload) })).data;
}

export async function approveLabResult(id: string) {
  return (await apiRequest<LabResult>(`/lab/results/${id}/approve/`, { method: "POST", body: "{}" })).data;
}

export async function verifyLabResult(id: string, decision: "verified" | "rejected" = "verified", reason = "") {
  return (await apiRequest<LabResult>(`/lab/results/${id}/verify/`, {
    method: "POST",
    body: JSON.stringify({ decision, reason }),
  })).data;
}

export async function listLabReports(search = "", encounterId = "") {
  const params = new URLSearchParams({ page_size: "100" });
  if (search) params.set("search", search);
  if (encounterId) params.set("encounter_id", encounterId);
  return (await apiRequest<LabReport[]>(`/lab/reports/?${params}`)).data;
}

export async function listLabReportsPage(search = "", page = 1) {
  const params = new URLSearchParams({ page: String(page) });
  if (search) params.set("search", search);
  return requestLabPage<LabReport>(`/lab/reports/?${params}`);
}

export async function approveLabReport(id: string) {
  return (await apiRequest<LabReport>(`/lab/reports/${id}/approve/`, { method: "POST", body: "{}" })).data;
}

export async function releaseLabReport(id: string) {
  return (await apiRequest<LabReport>(`/lab/reports/${id}/release/`, { method: "POST", body: "{}" })).data;
}

export async function correctLabReport(id: string, correctionReason: string) {
  return (await apiRequest<{ report_id: string; version: number; status: string }>(`/lab/reports/${id}/correct/`, {
    method: "POST",
    body: JSON.stringify({ correction_reason: correctionReason }),
  })).data;
}

export async function listCriticalLabResults(encounterId = "") {
  const params = new URLSearchParams({ page_size: "100" });
  if (encounterId) params.set("encounter_id", encounterId);
  return (await apiRequest<LabResult[]>(`/lab/critical-results/?${params}`)).data;
}

export async function listCriticalLabResultsPage(page = 1) {
  return requestLabPage<LabResult>(`/lab/critical-results/?page=${page}`);
}

export async function getLabTurnaround(dateFrom = "", dateTo = "") {
  const params = new URLSearchParams();
  if (dateFrom) params.set("date_from", dateFrom);
  if (dateTo) params.set("date_to", dateTo);
  const qs = params.toString();
  return (await apiRequest<LabTurnaroundRow[]>(`/lab/reports/turnaround/${qs ? `?${qs}` : ""}`)).data;
}

export async function getLabWorkload() {
  return (await apiRequest<LabWorkloadRow[]>("/lab/reports/workload/")).data;
}

export async function acknowledgeCriticalLabResult(id: string, note = "") {
  return (await apiRequest<{ id: string; result_id: string; acknowledged_at: string }>(`/lab/critical-results/${id}/acknowledge/`, {
    method: "POST",
    body: JSON.stringify({ note }),
  })).data;
}

export async function downloadLabReportPdf(id: string, version?: number) {
  const query = version ? `?version=${version}` : "";
  const response = await fetch(`${API_BASE}/lab/reports/${id}/pdf/${query}`, { credentials: "include" });
  if (!response.ok) throw new Error("Unable to download the laboratory report.");
  return response.blob();
}

export async function downloadLabSampleLabel(id: string) {
  const response = await fetch(`${API_BASE}/lab/samples/${id}/label/`, { credentials: "include" });
  if (!response.ok) throw new Error("Unable to download the sample label.");
  return response.blob();
}
