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
  page_size?: string;
}): Promise<{ items: MedicineRecord[]; totalCount: number }> {
  const qs = makeQuery({
    search: filters?.search,
    dosage_form: filters?.dosage_form,
    route: filters?.route,
    include_inactive: filters?.include_inactive ? "true" : undefined,
    page_size: filters?.page_size ?? "50",
  });
  const res = await apiRequest<MedicineRecord[]>(`/prescriptions/medicines/${qs}`);
  const pagination = res.meta.pagination;
  const totalCount =
    pagination && typeof pagination.count === "number"
      ? pagination.count
      : res.data.length;
  return { items: res.data, totalCount };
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
  page_size?: string;
}): Promise<{ items: PrescriptionRecord[]; totalCount: number }> {
  const qs = makeQuery({
    encounter_id: filters?.encounter_id,
    patient_id: filters?.patient_id,
    department_id: filters?.department_id,
    status: filters?.status,
    search: filters?.search,
    page_size: filters?.page_size ?? "50",
  });
  const res = await apiRequest<PrescriptionRecord[]>(`/prescriptions/${qs}`);
  const pagination = res.meta.pagination;
  const totalCount =
    pagination && typeof pagination.count === "number"
      ? pagination.count
      : res.data.length;
  return { items: res.data, totalCount };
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

export interface PharmacyDispenseHistory {
  prescription_id: string;
  prescription_number: string;
  dispenses: Array<{
    movement_id: string;
    movement_number: string;
    prescription_item_id: string;
    item_code: string;
    item_name: string;
    batch_number: string;
    quantity: string;
    occurred_at: string;
  }>;
}

export interface PharmacyReturnResult {
  return_id: string;
  return_number: string;
  movement_number: string;
  disposition: "restock" | "quarantine" | "dispose";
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
): Promise<Blob> {
  const base = import.meta.env.VITE_API_BASE_URL || "/api/v1";
  const qs = download ? "?download=true" : "";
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
