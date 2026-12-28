import { apiRequestLive, type ApiErrorEnvelope, type ApiSuccessEnvelope } from "@/lib/api/client";
import type {
  OtAnaesthesiaRecord,
  OtAvailabilityResult,
  OtBillingTraceRecord,
  OtConsumableUsageRecord,
  OtLookupResult,
  OtOperativeNoteRecord,
  OtPostopRecoveryRecord,
  OtPreopAssessmentRecord,
  OtRoomRecord,
  OtRoomStatusHistoryRecord,
  OtSafetyChecklistRecord,
  OtSterileBatchValidationRecord,
  OtSurgeryDetailRecord,
  OtSurgeryRecord,
  OtUtilizationReport,
  PaginationMeta,
} from "./types";

export interface PaginatedResult<T> {
  items: T[];
  pagination: PaginationMeta | null;
}

export function extractOtErrorMessage(err: unknown): string {
  if (err && typeof err === "object") {
    if ("error" in err) {
      const envelope = err as ApiErrorEnvelope;
      const base = envelope.error?.message || "Operation Theatre API request failed.";
      const fields = envelope.error?.field_errors;
      if (fields && typeof fields === "object") {
        const details = Object.entries(fields)
          .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(", ") : String(v)}`)
          .filter(Boolean);
        if (details.length) {
          return `${base} (${details.join("; ")})`;
        }
      }
      return base;
    }
    if (err instanceof Error && err.message) {
      return err.message;
    }
  }
  return "Unexpected network or server response in Operation Theatre workspace.";
}

function assertEnvelope<T>(response: ApiSuccessEnvelope<T>, label: string): ApiSuccessEnvelope<T> {
  if (!response || typeof response !== "object" || !("data" in response)) {
    throw new Error(`Malformed API response received for ${label}.`);
  }
  return response;
}

function normalizePagination(meta: Record<string, unknown> | null | undefined): PaginationMeta | null {
  if (!meta || typeof meta !== "object") return null;
  const page = Number(meta.page);
  const pageSize = Number(meta.page_size);
  const rawTotal = meta.total_count ?? meta.count;
  const totalCount = Number(rawTotal);
  const totalPages = Number(meta.total_pages);
  if (Number.isNaN(page) || rawTotal === undefined || rawTotal === null || Number.isNaN(totalCount)) {
    return null;
  }
  const hasNext =
    typeof meta.has_next === "boolean"
      ? meta.has_next
      : meta.next !== undefined
        ? Boolean(meta.next)
        : !Number.isNaN(totalPages) && page < totalPages;
  const hasPrevious =
    typeof meta.has_previous === "boolean"
      ? meta.has_previous
      : meta.previous !== undefined
        ? Boolean(meta.previous)
        : page > 1;
  return {
    page,
    page_size: Number.isNaN(pageSize) ? 20 : pageSize,
    total_count: totalCount,
    total_pages: Number.isNaN(totalPages) ? 1 : totalPages,
    has_next: hasNext,
    has_previous: hasPrevious,
  };
}

function normalizeArrayEnvelope<T>(response: ApiSuccessEnvelope<unknown>, label: string): PaginatedResult<T> {
  const env = assertEnvelope(response, label);
  const raw = env.data;
  if (Array.isArray(raw)) {
    return {
      items: raw as T[],
      pagination: normalizePagination(env.meta?.pagination ?? null),
    };
  }
  if (raw && typeof raw === "object") {
    const record = raw as Record<string, unknown>;
    if (Array.isArray(record.results)) {
      return {
        items: record.results as T[],
        pagination: normalizePagination(env.meta?.pagination ?? null),
      };
    }
  }
  throw new Error(`Unexpected list format returned for ${label}.`);
}

export async function fetchOtSurgeries(params: {
  page?: number;
  page_size?: number;
  search?: string;
  status?: string;
  urgency?: string;
  ot_room_id?: string;
}): Promise<PaginatedResult<OtSurgeryRecord>> {
  const qs = new URLSearchParams();
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  if (params.search?.trim()) qs.set("search", params.search.trim());
  if (params.status) qs.set("status", params.status);
  if (params.urgency) qs.set("urgency", params.urgency);
  if (params.ot_room_id) qs.set("ot_room_id", params.ot_room_id);
  const query = qs.toString();
  const res = await apiRequestLive<unknown>(`/ot/surgeries/${query ? `?${query}` : ""}`);
  return normalizeArrayEnvelope<OtSurgeryRecord>(res, "OT surgeries");
}

export async function fetchOtSurgeryDetail(surgeryId: string): Promise<OtSurgeryDetailRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtSurgeryDetailRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/`),
    "OT surgery detail",
  );
  if (!res.data || typeof res.data !== "object") {
    throw new Error("Malformed surgery detail response.");
  }
  return res.data;
}

export async function fetchOtPreopAssessment(surgeryId: string): Promise<OtPreopAssessmentRecord | null> {
  const res = assertEnvelope(
    await apiRequestLive<OtPreopAssessmentRecord | null>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/preop-assessment/`),
    "pre-op assessment",
  );
  return res.data ?? null;
}

export async function fetchOtSafetyChecklist(surgeryId: string): Promise<OtSafetyChecklistRecord | null> {
  const res = assertEnvelope(
    await apiRequestLive<OtSafetyChecklistRecord | null>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/checklist/`),
    "WHO safety checklist",
  );
  return res.data ?? null;
}

export async function fetchOtAnaesthesiaRecord(surgeryId: string): Promise<OtAnaesthesiaRecord | null> {
  const res = assertEnvelope(
    await apiRequestLive<OtAnaesthesiaRecord | null>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/anaesthesia/`),
    "anaesthesia record",
  );
  return res.data ?? null;
}

export async function fetchOtOperativeNote(surgeryId: string): Promise<OtOperativeNoteRecord | null> {
  const res = assertEnvelope(
    await apiRequestLive<OtOperativeNoteRecord | null>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/operative-note/`),
    "operative note",
  );
  return res.data ?? null;
}

export async function fetchOtPostopRecovery(surgeryId: string): Promise<OtPostopRecoveryRecord | null> {
  const res = assertEnvelope(
    await apiRequestLive<OtPostopRecoveryRecord | null>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/recovery/`),
    "PACU recovery",
  );
  return res.data ?? null;
}

export async function fetchOtRooms(params: {
  page?: number;
  page_size?: number;
  status?: string;
  room_type?: string;
  is_active?: string;
} = {}): Promise<PaginatedResult<OtRoomRecord>> {
  const qs = new URLSearchParams();
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  if (params.status) qs.set("status", params.status);
  if (params.room_type) qs.set("room_type", params.room_type);
  if (params.is_active) qs.set("is_active", params.is_active);
  const query = qs.toString();
  const res = await apiRequestLive<unknown>(`/ot/rooms/${query ? `?${query}` : ""}`);
  return normalizeArrayEnvelope<OtRoomRecord>(res, "OT rooms");
}

export async function createOtRoom(payload: Record<string, unknown>): Promise<OtRoomRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtRoomRecord>("/ot/rooms/", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
    "create OT room",
  );
  return res.data;
}

export async function updateOtRoom(
  roomId: string,
  payload: Record<string, unknown>,
  idempotencyKey?: string,
): Promise<OtRoomRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtRoomRecord>(`/ot/rooms/${encodeURIComponent(roomId)}/`, {
      method: "PATCH",
      headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
      body: JSON.stringify(payload),
    }),
    "update OT room",
  );
  return res.data;
}

export async function markOtRoomCleaned(
  roomId: string,
  idempotencyKey?: string,
): Promise<OtRoomRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtRoomRecord>(`/ot/rooms/${encodeURIComponent(roomId)}/mark-cleaned/`, {
      method: "POST",
      headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
    }),
    "mark OT room cleaned",
  );
  return res.data;
}

export async function fetchOtRoomHistory(
  roomId: string,
  params: {
    page?: number;
    page_size?: number;
    date_from?: string;
    date_to?: string;
    status?: string;
  } = {},
): Promise<PaginatedResult<OtRoomStatusHistoryRecord>> {
  const qs = new URLSearchParams();
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  if (params.status) qs.set("status", params.status);
  const query = qs.toString();
  const res = await apiRequestLive<unknown>(
    `/ot/rooms/${encodeURIComponent(roomId)}/history/${query ? `?${query}` : ""}`,
  );
  return normalizeArrayEnvelope<OtRoomStatusHistoryRecord>(res, "OT room status history");
}

export async function checkOtAvailability(
  params: { start_at: string; end_at: string; ot_room_id?: string; doctor_id?: string },
  signal?: AbortSignal,
): Promise<OtAvailabilityResult> {
  const qs = new URLSearchParams({
    start_at: params.start_at,
    end_at: params.end_at,
  });
  if (params.ot_room_id) qs.set("ot_room_id", params.ot_room_id);
  if (params.doctor_id) qs.set("doctor_id", params.doctor_id);
  const res = assertEnvelope(
    await apiRequestLive<OtAvailabilityResult>(`/ot/availability/?${qs.toString()}`, { signal }),
    "OT availability",
  );
  if (
    !res.data ||
    typeof res.data !== "object" ||
    typeof res.data.room_available !== "boolean" ||
    typeof res.data.surgeon_available !== "boolean"
  ) {
    throw new Error("Malformed OT availability payload returned by server.");
  }
  return res.data;
}

export async function fetchOtUtilizationReport(params: {
  date_from?: string;
  date_to?: string;
  ot_room_id?: string;
}): Promise<OtUtilizationReport> {
  const qs = new URLSearchParams();
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  if (params.ot_room_id) qs.set("ot_room_id", params.ot_room_id);
  const query = qs.toString();
  const res = assertEnvelope(
    await apiRequestLive<OtUtilizationReport>(`/ot/utilization/${query ? `?${query}` : ""}`),
    "OT utilization report",
  );
  if (!res.data || typeof res.data !== "object" || !res.data.summary || !Array.isArray(res.data.rooms)) {
    throw new Error("Malformed OT utilization report returned by server.");
  }
  return res.data;
}

export async function scheduleOtSurgery(
  payload: Record<string, unknown>,
  idempotencyKey: string,
): Promise<OtSurgeryDetailRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtSurgeryDetailRecord>("/ot/surgeries/", {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    }),
    "schedule OT surgery",
  );
  return res.data;
}

export async function rescheduleOtSurgery(
  surgeryId: string,
  payload: Record<string, unknown>,
  idempotencyKey: string,
): Promise<OtSurgeryDetailRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtSurgeryDetailRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/reschedule/`, {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    }),
    "reschedule OT surgery",
  );
  return res.data;
}

export async function reassignOtSurgery(
  surgeryId: string,
  payload: Record<string, unknown>,
  idempotencyKey: string,
): Promise<OtSurgeryDetailRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtSurgeryDetailRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/reassign/`, {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    }),
    "reassign OT team",
  );
  return res.data;
}

export async function cancelOtSurgery(
  surgeryId: string,
  reason: string,
  idempotencyKey: string,
): Promise<OtSurgeryDetailRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtSurgeryDetailRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/cancel/`, {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({ reason }),
    }),
    "cancel OT surgery",
  );
  return res.data;
}

export async function verifyOtConsent(
  surgeryId: string,
  payload: Record<string, unknown>,
): Promise<OtSurgeryDetailRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtSurgeryDetailRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/verify-consent/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
    "verify surgical consent",
  );
  return res.data;
}

export async function recordOtPreopAssessment(
  surgeryId: string,
  payload: Record<string, unknown>,
): Promise<OtPreopAssessmentRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtPreopAssessmentRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/preop-assessment/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
    "record pre-op assessment",
  );
  return res.data;
}

export async function verifyOtSterileBatch(
  surgeryId: string,
  payload: { batch_number: string; instrument_pack_code: string },
): Promise<OtSterileBatchValidationRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtSterileBatchValidationRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/verify-sterile-batch/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
    "verify CSSD sterile batch",
  );
  return res.data;
}

export async function updateOtSafetyChecklist(
  surgeryId: string,
  payload: Record<string, unknown>,
): Promise<OtSafetyChecklistRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtSafetyChecklistRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/checklist/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
    "update WHO safety checklist",
  );
  return res.data;
}

export async function startOtSurgery(
  surgeryId: string,
  idempotencyKey: string,
): Promise<OtSurgeryDetailRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtSurgeryDetailRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/start/`, {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
    }),
    "start OT surgery",
  );
  return res.data;
}

export async function recordOtAnaesthesia(
  surgeryId: string,
  payload: Record<string, unknown>,
): Promise<OtAnaesthesiaRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtAnaesthesiaRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/anaesthesia/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
    "record anaesthesia",
  );
  return res.data;
}

export async function createOtOperativeNote(
  surgeryId: string,
  payload: Record<string, unknown>,
): Promise<OtOperativeNoteRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtOperativeNoteRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/operative-note/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
    "finalize operative note",
  );
  return res.data;
}

export async function consumeOtConsumable(
  surgeryId: string,
  payload: Record<string, unknown>,
  idempotencyKey: string,
): Promise<OtConsumableUsageRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtConsumableUsageRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/consumables/`, {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    }),
    "record OT consumable",
  );
  return res.data;
}

export async function postOtCharge(
  surgeryId: string,
  payload: Record<string, unknown>,
  idempotencyKey: string,
): Promise<OtBillingTraceRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtBillingTraceRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/charges/`, {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    }),
    "post OT charge",
  );
  return res.data;
}

export async function completeOtSurgery(
  surgeryId: string,
  payload: Record<string, unknown>,
  idempotencyKey: string,
): Promise<OtSurgeryDetailRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtSurgeryDetailRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/complete/`, {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    }),
    "complete OT surgery",
  );
  return res.data;
}

export async function recordOtRecovery(
  surgeryId: string,
  payload: Record<string, unknown>,
): Promise<OtPostopRecoveryRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtPostopRecoveryRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/recovery/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
    "record PACU recovery",
  );
  return res.data;
}

export async function dischargeOtRecovery(
  surgeryId: string,
  payload: Record<string, unknown>,
): Promise<OtSurgeryDetailRecord> {
  const res = assertEnvelope(
    await apiRequestLive<OtSurgeryDetailRecord>(`/ot/surgeries/${encodeURIComponent(surgeryId)}/recovery/discharge-to-ward/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
    "discharge from PACU",
  );
  return res.data;
}

async function tryLinkedLookup(
  path: string,
  labelFn: (row: Record<string, unknown>) => string,
): Promise<OtLookupResult> {
  try {
    const res = assertEnvelope(await apiRequestLive<unknown>(path), path);
    const rows = Array.isArray(res.data)
      ? (res.data as Record<string, unknown>[])
      : res.data && typeof res.data === "object" && Array.isArray((res.data as Record<string, unknown>).results)
        ? ((res.data as Record<string, unknown>).results as Record<string, unknown>[])
        : [];
    const items = rows
      .filter((r) => r && (r.id || r.uuid))
      .map((r) => ({
        id: String(r.id ?? r.uuid),
        label: labelFn(r),
        extra: r,
      }));
    return { items, unavailable: false, errorMessage: null };
  } catch (err) {
    return { items: [], unavailable: true, errorMessage: extractOtErrorMessage(err) };
  }
}

export function tryFetchPatientsLookup() {
  return tryLinkedLookup("/patients/?page_size=100", (r) =>
    [r.uhid, r.full_name, r.patient_name].filter(Boolean).join(" · ") || String(r.id),
  );
}

export function tryFetchAdmissionsLookup() {
  return tryLinkedLookup("/ipd/admissions/?page_size=100", (r) =>
    [r.admission_number, r.patient_name, r.admission_status].filter(Boolean).join(" · ") || String(r.id),
  );
}

export function tryFetchDoctorsLookup() {
  return tryLinkedLookup("/appointments/doctors/?page_size=100", (r) =>
    [r.display_name, r.doctor_name, r.department_name].filter(Boolean).join(" · ") || String(r.id),
  );
}

export function tryFetchPatientConsentsLookup(patientId: string) {
  return tryLinkedLookup(`/patients/${encodeURIComponent(patientId)}/consents/`, (r) =>
    [r.consent_type, r.consent_status, r.captured_at].filter(Boolean).join(" · ") || String(r.id),
  );
}

export function tryFetchDepartmentsLookup() {
  return tryLinkedLookup("/admin/departments/?page_size=100", (r) =>
    [r.code, r.name].filter(Boolean).join(" · ") || String(r.id),
  );
}
