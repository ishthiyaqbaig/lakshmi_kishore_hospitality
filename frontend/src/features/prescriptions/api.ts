import { apiRequest, type ApiErrorEnvelope } from "@/lib/api/client";

import type {
  CreatePrescriptionPayload,
  MedicineRecord,
  PrescriptionEncounterSummary,
  PrescriptionRecord,
  UpdatePrescriptionPayload,
} from "./types";

function makeQuery(params: Record<string, string | undefined>): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v.trim() !== "") {
      qs.set(k, v.trim());
    }
  }
  const encoded = qs.toString();
  return encoded ? `?${encoded}` : "";
}

export function createRxIdempotencyKey(prefix: string): string {
  const randomPart =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `${prefix}-${randomPart}`.slice(0, 120);
}

export function extractRxApiError(
  err: unknown,
  fallback = "Unable to complete prescription request.",
): string {
  if (err && typeof err === "object" && "error" in err) {
    const apiErr = err as ApiErrorEnvelope;
    if (apiErr.error?.field_errors) {
      const firstEntry = Object.entries(apiErr.error.field_errors)[0];
      if (firstEntry && firstEntry[1]?.length) {
        return `${firstEntry[0]}: ${firstEntry[1][0]}`;
      }
    }
    if (apiErr.error?.message) {
      return apiErr.error.message;
    }
  }
  if (err instanceof Error && err.message) {
    return err.message;
  }
  return fallback;
}

export async function listMedicinesApi(filters?: {
  search?: string;
  dosage_form?: string;
  route?: string;
  include_inactive?: boolean;
  page?: number;
  page_size?: string;
}): Promise<{
  items: MedicineRecord[];
  totalCount: number;
  page?: number;
  pageSize?: number;
  totalPages?: number;
  hasNext?: boolean;
  hasPrevious?: boolean;
}> {
  const qs = makeQuery({
    search: filters?.search,
    dosage_form: filters?.dosage_form,
    route: filters?.route,
    include_inactive: filters?.include_inactive ? "true" : undefined,
    page: filters?.page && filters.page > 1 ? String(filters.page) : undefined,
    page_size: filters?.page_size ?? "50",
  });
  const res = await apiRequest<MedicineRecord[]>(`/prescriptions/medicines/${qs}`);
  const pagination = res.meta.pagination ?? {};
  const totalCount =
    typeof pagination.count === "number" ? pagination.count : res.data.length;
  const page = typeof pagination.page === "number" ? pagination.page : 1;
  const pageSize =
    typeof pagination.page_size === "number" ? pagination.page_size : res.data.length || 50;
  const totalPages =
    typeof pagination.total_pages === "number" ? pagination.total_pages : 1;
  return {
    items: res.data,
    totalCount,
    page,
    pageSize,
    totalPages,
    hasNext: Boolean(pagination.next),
    hasPrevious: Boolean(pagination.previous),
  };
}

export async function listPrescriptionEncountersApi(filters?: {
  status?: string;
  search?: string;
}): Promise<PrescriptionEncounterSummary[]> {
  const qs = makeQuery({
    status: filters?.status,
    search: filters?.search,
  });
  const res = await apiRequest<PrescriptionEncounterSummary[]>(
    `/prescriptions/encounters/${qs}`,
  );
  return res.data;
}

export async function listPrescriptionsApi(filters?: {
  encounter_id?: string;
  patient_id?: string;
  department_id?: string;
  status?: string;
  search?: string;
  page?: number;
  page_size?: string;
}): Promise<{
  items: PrescriptionRecord[];
  totalCount: number;
  page?: number;
  pageSize?: number;
  totalPages?: number;
  hasNext?: boolean;
  hasPrevious?: boolean;
}> {
  const qs = makeQuery({
    encounter_id: filters?.encounter_id,
    patient_id: filters?.patient_id,
    department_id: filters?.department_id,
    status: filters?.status,
    search: filters?.search,
    page: filters?.page && filters.page > 1 ? String(filters.page) : undefined,
    page_size: filters?.page_size ?? "50",
  });
  const res = await apiRequest<PrescriptionRecord[]>(`/prescriptions/${qs}`);
  const pagination = res.meta.pagination ?? {};
  const totalCount =
    typeof pagination.count === "number"
      ? pagination.count
      : res.data.length;
  const page = typeof pagination.page === "number" ? pagination.page : 1;
  const pageSize =
    typeof pagination.page_size === "number"
      ? pagination.page_size
      : res.data.length || 50;
  const totalPages =
    typeof pagination.total_pages === "number" ? pagination.total_pages : 1;
  return {
    items: res.data,
    totalCount,
    page,
    pageSize,
    totalPages,
    hasNext: Boolean(pagination.next),
    hasPrevious: Boolean(pagination.previous),
  };
}

export interface PharmacyQueuePage {
  items: PrescriptionRecord[];
  totalCount: number;
  page: number;
  pageSize: number;
  totalPages: number;
  hasNext: boolean;
  hasPrevious: boolean;
}

export async function listPharmacyQueueApi(filters?: {
  search?: string;
  page?: number;
  page_size?: string;
}): Promise<PharmacyQueuePage> {
  const qs = makeQuery({
    search: filters?.search,
    page: filters?.page && filters.page > 1 ? String(filters.page) : undefined,
    page_size: filters?.page_size ?? "20",
  });
  const res = await apiRequest<PrescriptionRecord[]>(`/pharmacy/queue/${qs}`);
  const pagination = res.meta.pagination ?? {};
  const totalCount =
    typeof pagination.count === "number" ? pagination.count : res.data.length;
  const page = typeof pagination.page === "number" ? pagination.page : 1;
  const pageSize =
    typeof pagination.page_size === "number" ? pagination.page_size : res.data.length || 20;
  const totalPages =
    typeof pagination.total_pages === "number" ? pagination.total_pages : 1;
  return {
    items: res.data,
    totalCount,
    page,
    pageSize,
    totalPages,
    hasNext: Boolean(pagination.next),
    hasPrevious: Boolean(pagination.previous),
  };
}

export interface PharmacyDispenseResult {
  prescription_id: string;
  item_id: string;
  requested_quantity: string;
  dispensed_quantity: string;
  backorder_quantity: string;
  issue_movements: Array<{
    movement_id: string;
    movement_number: string;
    quantity_issued: string;
    batch_id: string;
  }>;
  billing_handoff: string;
  billing_event_ids?: string[];
}

export interface PharmacyDispenseReturnRecord {
  return_id: string;
  return_number: string;
  quantity: string;
  disposition: "restock" | "quarantine" | "dispose";
  reason: string;
  returned_by_name?: string;
  returned_at: string;
}

export interface PharmacyPrescriptionReturnRecord extends PharmacyDispenseReturnRecord {
  original_movement_id: string;
  original_movement_number: string;
  prescription_item_id: string;
  item_code: string;
  item_name: string;
  batch_number: string | null;
}

export interface PharmacyDispenseBillingStatus {
  outbox_status: string;
  charge_status: string | null;
  service_code: string | null;
  payer_category: string | null;
  net_amount: string | null;
  last_error_code: string | null;
}

export interface PharmacyDispenseLedgerRow {
  movement_id: string;
  movement_number: string;
  prescription_id: string;
  prescription_number: string;
  patient_uhid: string;
  patient_name: string;
  prescription_item_id: string;
  item_code: string;
  item_name: string;
  batch_number: string | null;
  expiry_date?: string | null;
  store_code?: string;
  store_name?: string;
  performed_by_name?: string;
  quantity: string;
  returned_quantity?: string;
  remaining_returnable_quantity?: string;
  returns?: PharmacyDispenseReturnRecord[];
  billing_status?: PharmacyDispenseBillingStatus;
  occurred_at: string;
}

export interface PharmacyDispenseLedgerPage {
  items: PharmacyDispenseLedgerRow[];
  totalCount: number;
  page: number;
  pageSize: number;
  totalPages: number;
  hasNext: boolean;
  hasPrevious: boolean;
}

export interface PharmacyDispenseHistory {
  prescription_id: string;
  prescription_number: string;
  dispenses: Array<{
    movement_id: string;
    movement_number: string;
    prescription_item_id: string;
    item_code: string;
    item_name: string;
    batch_number: string | null;
    expiry_date?: string | null;
    store_code?: string;
    store_name?: string;
    performed_by_name?: string;
    quantity: string;
    returned_quantity?: string;
    remaining_returnable_quantity?: string;
    returns?: PharmacyDispenseReturnRecord[];
    billing_status?: PharmacyDispenseBillingStatus;
    occurred_at: string;
  }>;
  returns?: PharmacyPrescriptionReturnRecord[];
}

export interface PharmacyReturnResult {
  return_id: string;
  return_number: string;
  movement_number: string;
  disposition: "restock" | "quarantine" | "dispose";
}

export interface PharmacyStockBatchEligibility {
  batch_id: string;
  store_id: string;
  store_code: string;
  batch_number: string | null;
  expiry_date: string | null;
  available_quantity: string;
}

export interface PharmacyStockItemSummary {
  item_id: string | null;
  item_code: string;
  item_name: string;
  unit_of_measure: string;
  reorder_level: string;
  is_low_stock: boolean;
  registered_in_inventory: boolean;
  medicine_active?: boolean;
  expired_batch_count?: number;
  quarantined_batch_count?: number;
  blocked_batch_count?: number;
  has_billing_mapping?: boolean;
  billing_service_code?: string | null;
  total_available_quantity: string;
  batches: PharmacyStockBatchEligibility[];
}

export interface PharmacyStockBatchRecord {
  batch_id: string;
  store_id: string;
  store_code: string;
  store_name: string;
  item_code: string;
  item_name: string;
  unit_of_measure: string;
  batch_number: string | null;
  expiry_date: string | null;
  quantity_on_hand: string;
  reserved_quantity: string;
  available_quantity: string;
  status: string;
  is_expired: boolean;
  is_near_expiry: boolean;
  quarantine_reason: string;
}

export interface PharmacyStockResponse {
  store_configured: boolean;
  store: { id: string; store_code: string; name: string } | null;
  as_of_date: string;
  items: PharmacyStockItemSummary[];
  batches: PharmacyStockBatchRecord[];
  summary: {
    total_batches: number;
    available_batches: number;
    near_expiry_batches: number;
    expired_batches: number;
    quarantined_batches: number;
    blocked_batches?: number;
    low_stock_items: number;
    unmapped_billing_items?: number;
  };
}

export interface PharmacyStockReport {
  report_key: string;
  hospital_code: string;
  department_code: string | null;
  date_from: string;
  date_to: string;
  source_status: string;
  medicine_catalog: {
    scope_level: string;
    total_medicines: number;
    active_medicines: number;
    by_dosage_form: Record<string, number>;
  };
  prescription_metrics: {
    prescriptions_created_in_period: number;
    by_status_created_in_period: Record<string, number>;
    finalized_prescriptions_in_period: number;
    finalized_line_items_in_period: number;
    non_formulary_items_in_period: number;
    top_prescribed_medicines: Array<{
      medicine_code: string;
      medicine_name: string;
      prescription_line_count: number;
      total_quantity_prescribed: string;
    }>;
  };
  procurement_summary: Record<string, unknown> | null;
  stock_and_dispensing_metrics: {
    status: string;
    as_of_date: string | null;
    total_skus_in_stock: number | null;
    low_stock_alerts_count: number | null;
    near_expiry_batches_count: number | null;
    quarantined_batches_count: number | null;
    dispensed_prescriptions_count: number | null;
    stock_valuation_inr: string | null;
    unavailable_sources: Array<{
      module_code: string;
      app_label: string;
      status: string;
      reason: string;
    }>;
    note: string;
  };
}

export async function getPharmacyStockApi(filters?: {
  item_codes?: string[];
  search?: string;
  status?: string;
}): Promise<PharmacyStockResponse> {
  const qs = makeQuery({
    item_codes: filters?.item_codes?.length ? filters.item_codes.join(",") : undefined,
    search: filters?.search,
    status: filters?.status,
  });
  const res = await apiRequest<PharmacyStockResponse>(`/pharmacy/stock/${qs}`);
  return res.data;
}

export async function getPharmacyStockReportApi(filters?: {
  date_from?: string;
  date_to?: string;
}): Promise<PharmacyStockReport> {
  const qs = makeQuery({
    date_from: filters?.date_from,
    date_to: filters?.date_to,
  });
  const res = await apiRequest<PharmacyStockReport>(`/reports/pharmacy-stock/${qs}`);
  return res.data;
}

export async function dispensePrescriptionItemApi(
  prescriptionId: string,
  itemId: string,
  quantity: string,
  idempotencyKey: string,
): Promise<PharmacyDispenseResult> {
  const res = await apiRequest<PharmacyDispenseResult>(
    `/pharmacy/prescriptions/${prescriptionId}/dispense/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({ item_id: itemId, quantity }),
    },
  );
  return res.data;
}

export async function getPharmacyDispenseHistoryApi(
  prescriptionId: string,
): Promise<PharmacyDispenseHistory> {
  const res = await apiRequest<PharmacyDispenseHistory>(
    `/pharmacy/prescriptions/${prescriptionId}/history/`,
  );
  return res.data;
}

export async function listPharmacyDispenseHistoryApi(filters?: {
  search?: string;
  date_from?: string;
  date_to?: string;
  return_status?: string;
  page?: number;
  page_size?: string;
}): Promise<PharmacyDispenseLedgerPage> {
  const qs = makeQuery({
    search: filters?.search,
    date_from: filters?.date_from,
    date_to: filters?.date_to,
    return_status: filters?.return_status,
    page: filters?.page && filters.page > 1 ? String(filters.page) : undefined,
    page_size: filters?.page_size ?? "20",
  });
  const res = await apiRequest<PharmacyDispenseLedgerRow[]>(`/pharmacy/dispensations/${qs}`);
  const pagination = res.meta.pagination ?? {};
  const totalCount =
    typeof pagination.count === "number" ? pagination.count : res.data.length;
  const page = typeof pagination.page === "number" ? pagination.page : 1;
  const pageSize =
    typeof pagination.page_size === "number" ? pagination.page_size : res.data.length || 20;
  const totalPages =
    typeof pagination.total_pages === "number" ? pagination.total_pages : 1;
  return {
    items: res.data,
    totalCount,
    page,
    pageSize,
    totalPages,
    hasNext: Boolean(pagination.next),
    hasPrevious: Boolean(pagination.previous),
  };
}

export async function returnPharmacyDispenseApi(
  movementId: string,
  payload: { quantity: string; disposition: PharmacyReturnResult["disposition"]; reason: string },
  idempotencyKey: string,
): Promise<PharmacyReturnResult> {
  const res = await apiRequest<PharmacyReturnResult>(
    `/pharmacy/dispensations/${movementId}/returns/`,
    { method: "POST", headers: { "Idempotency-Key": idempotencyKey }, body: JSON.stringify(payload) },
  );
  return res.data;
}

export async function getPrescriptionDetailApi(
  prescriptionId: string,
): Promise<PrescriptionRecord> {
  const res = await apiRequest<PrescriptionRecord>(
    `/prescriptions/${prescriptionId}/`,
  );
  return res.data;
}

export async function createPrescriptionApi(
  payload: CreatePrescriptionPayload,
  idempotencyKey: string,
): Promise<PrescriptionRecord> {
  const res = await apiRequest<PrescriptionRecord>("/prescriptions/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function updatePrescriptionApi(
  prescriptionId: string,
  payload: UpdatePrescriptionPayload,
  idempotencyKey: string,
): Promise<PrescriptionRecord> {
  const res = await apiRequest<PrescriptionRecord>(
    `/prescriptions/${prescriptionId}/`,
    {
      method: "PATCH",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
  return res.data;
}

export async function finalizePrescriptionApi(
  prescriptionId: string,
  expectedVersion: number | undefined,
  idempotencyKey: string,
  options?: { nonFormularyReviewed?: boolean },
): Promise<PrescriptionRecord> {
  const payload: {
    expected_version?: number;
    non_formulary_reviewed?: boolean;
  } = {};
  if (expectedVersion !== undefined) {
    payload.expected_version = expectedVersion;
  }
  if (options?.nonFormularyReviewed) {
    payload.non_formulary_reviewed = true;
  }
  const res = await apiRequest<PrescriptionRecord>(
    `/prescriptions/${prescriptionId}/finalize/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
  return res.data;
}

export async function cancelPrescriptionApi(
  prescriptionId: string,
  payload: { cancellation_reason: string; expected_version?: number },
  idempotencyKey: string,
): Promise<PrescriptionRecord> {
  const res = await apiRequest<PrescriptionRecord>(
    `/prescriptions/${prescriptionId}/cancel/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
  return res.data;
}

export async function amendPrescriptionApi(
  prescriptionId: string,
  payload: { amendment_reason: string; expected_version?: number },
  idempotencyKey: string,
): Promise<PrescriptionRecord> {
  const res = await apiRequest<PrescriptionRecord>(
    `/prescriptions/${prescriptionId}/amend/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
  return res.data;
}

export async function downloadPrescriptionPdfApi(
  prescriptionId: string,
  download = false,
  language = "en",
): Promise<Blob> {
  const base = import.meta.env.VITE_API_BASE_URL || "/api/v1";
  const query = new URLSearchParams();
  if (download) query.set("download", "true");
  if (language !== "en") query.set("language", language);
  const qs = query.size ? "?" + query.toString() : "";
  const response = await fetch(
    `${base}/prescriptions/${prescriptionId}/pdf/${qs}`,
    {
      method: "GET",
      headers: { Accept: "application/pdf" },
      credentials: "include",
    },
  );
  if (!response.ok) {
    const errPayload = await response.json().catch(() => ({
      error: {
        message: `Unable to load prescription PDF (HTTP ${response.status}).`,
      },
    }));
    throw errPayload;
  }
  return await response.blob();
}
