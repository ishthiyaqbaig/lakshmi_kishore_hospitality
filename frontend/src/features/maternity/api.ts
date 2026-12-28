import { apiRequestLive, type ApiErrorEnvelope, type ApiSuccessEnvelope } from "@/lib/api/client";
import type {
  LabourDeliveryRecord,
  MatLookupResult,
  MaternityBillingTraceRecord,
  MaternityBloodBankLinkRecord,
  MaternityDashboardSummary,
  MaternityEpisodeDetailRecord,
  MaternityEpisodeRecord,
  MaternityPostnatalCheckRecord,
  NewbornRecord,
  PaginationMeta,
} from "./types";

export interface PaginatedResult<T> {
  items: T[];
  pagination: PaginationMeta | null;
}

export function extractMatErrorMessage(err: unknown): string {
  if (err && typeof err === "object") {
    if ("error" in err) {
      const envelope = err as ApiErrorEnvelope;
      const base = envelope.error?.message || "Maternity API request failed.";
      const code = envelope.error?.code ? `[${envelope.error.code}] ` : "";
      const fields = envelope.error?.field_errors;
      if (fields && typeof fields === "object") {
        const details = Object.entries(fields)
          .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(", ") : String(v)}`)
          .filter(Boolean);
        if (details.length) {
          return `${code}${base} (${details.join("; ")})`;
        }
      }
      return `${code}${base}`;
    }
    if (err instanceof Error && err.message) {
      return err.message;
    }
  }
  return "Unexpected network or server response in Maternity workspace.";
}

export function extractMatErrorCode(err: unknown): string | null {
  if (err && typeof err === "object" && "error" in err) {
    const code = (err as ApiErrorEnvelope).error?.code;
    return code || null;
  }
  return null;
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
    if (Array.isArray(record.items)) {
      return {
        items: record.items as T[],
        pagination: normalizePagination(env.meta?.pagination ?? null),
      };
    }
    if (Array.isArray(record.results)) {
      return {
        items: record.results as T[],
        pagination: normalizePagination(env.meta?.pagination ?? null),
      };
    }
  }
  throw new Error(`Unexpected list format returned for ${label}.`);
}

export async function fetchMatDashboard(): Promise<MaternityDashboardSummary> {
  const res = assertEnvelope(
    await apiRequestLive<MaternityDashboardSummary>("/maternity/dashboard/"),
    "maternity dashboard",
  );
  if (!res.data || typeof res.data !== "object") {
    throw new Error("Malformed maternity dashboard response.");
  }
  return res.data;
}

export async function fetchMatEpisodes(params: {
  page?: number;
  page_size?: number;
  search?: string;
  status?: string;
  risk_category?: string;
}): Promise<PaginatedResult<MaternityEpisodeRecord>> {
  const qs = new URLSearchParams();
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  if (params.search?.trim()) qs.set("search", params.search.trim());
  if (params.status) qs.set("status", params.status);
  if (params.risk_category) qs.set("risk_category", params.risk_category);
  const query = qs.toString();
  const res = await apiRequestLive<unknown>(`/maternity/episodes/${query ? `?${query}` : ""}`);
  return normalizeArrayEnvelope<MaternityEpisodeRecord>(res, "maternity episodes");
}

export async function fetchMatEpisodeDetail(episodeId: string): Promise<MaternityEpisodeDetailRecord> {
  const res = assertEnvelope(
    await apiRequestLive<MaternityEpisodeDetailRecord>(`/maternity/episodes/${encodeURIComponent(episodeId)}/`),
    "maternity episode detail",
  );
  if (!res.data || typeof res.data !== "object") {
    throw new Error("Malformed maternity episode detail response.");
  }
  return res.data;
}

export async function createMatEpisode(
  payload: Record<string, unknown>,
  idempotencyKey: string,
): Promise<MaternityEpisodeDetailRecord> {
  const res = assertEnvelope(
    await apiRequestLive<MaternityEpisodeDetailRecord>("/maternity/episodes/", {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    }),
    "create maternity episode",
  );
  return res.data;
}

export async function updateMatEpisode(
  episodeId: string,
  payload: Record<string, unknown>,
): Promise<MaternityEpisodeDetailRecord> {
  const res = assertEnvelope(
    await apiRequestLive<MaternityEpisodeDetailRecord>(`/maternity/episodes/${encodeURIComponent(episodeId)}/`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
    "update maternity episode",
  );
  return res.data;
}

export async function fetchMatLabourDelivery(episodeId: string): Promise<LabourDeliveryRecord | null> {
  const res = assertEnvelope(
    await apiRequestLive<LabourDeliveryRecord | null>(`/maternity/episodes/${encodeURIComponent(episodeId)}/labour-delivery/`),
    "labour and delivery record",
  );
  return res.data ?? null;
}

export async function upsertMatLabourDelivery(
  episodeId: string,
  payload: Record<string, unknown>,
): Promise<LabourDeliveryRecord> {
  const res = assertEnvelope(
    await apiRequestLive<LabourDeliveryRecord>(`/maternity/episodes/${encodeURIComponent(episodeId)}/labour-delivery/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
    "record labour and delivery",
  );
  return res.data;
}

export async function fetchMatNewborns(params: {
  page?: number;
  page_size?: number;
  search?: string;
  care_status?: string;
  episode_id?: string;
} = {}): Promise<PaginatedResult<NewbornRecord>> {
  const qs = new URLSearchParams();
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  if (params.search?.trim()) qs.set("search", params.search.trim());
  if (params.care_status) qs.set("care_status", params.care_status);
  if (params.episode_id) qs.set("episode_id", params.episode_id);
  const query = qs.toString();
  const res = await apiRequestLive<unknown>(`/maternity/newborns/${query ? `?${query}` : ""}`);
  return normalizeArrayEnvelope<NewbornRecord>(res, "newborn records");
}

export async function fetchMatNewbornDetail(newbornId: string): Promise<NewbornRecord> {
  const res = assertEnvelope(
    await apiRequestLive<NewbornRecord>(`/maternity/newborns/${encodeURIComponent(newbornId)}/`),
    "newborn detail",
  );
  if (!res.data || typeof res.data !== "object") {
    throw new Error("Malformed newborn detail response.");
  }
  return res.data;
}

export async function registerMatNewborn(
  episodeId: string,
  payload: Record<string, unknown>,
  idempotencyKey: string,
): Promise<NewbornRecord> {
  const res = assertEnvelope(
    await apiRequestLive<NewbornRecord>(`/maternity/episodes/${encodeURIComponent(episodeId)}/newborns/`, {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    }),
    "register newborn",
  );
  return res.data;
}

export async function updateMatNewborn(
  newbornId: string,
  payload: Record<string, unknown>,
): Promise<NewbornRecord> {
  const res = assertEnvelope(
    await apiRequestLive<NewbornRecord>(`/maternity/newborns/${encodeURIComponent(newbornId)}/`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
    "update newborn record",
  );
  return res.data;
}

export async function fetchMatPostnatalChecks(params: {
  page?: number;
  page_size?: number;
  search?: string;
  subject_type?: string;
  escalation_needed?: string;
  episode_id?: string;
} = {}): Promise<PaginatedResult<MaternityPostnatalCheckRecord>> {
  const qs = new URLSearchParams();
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  if (params.search?.trim()) qs.set("search", params.search.trim());
  if (params.subject_type) qs.set("subject_type", params.subject_type);
  if (params.escalation_needed) qs.set("escalation_needed", params.escalation_needed);
  if (params.episode_id) qs.set("episode_id", params.episode_id);
  const query = qs.toString();
  const res = await apiRequestLive<unknown>(`/maternity/postnatal-checks/${query ? `?${query}` : ""}`);
  return normalizeArrayEnvelope<MaternityPostnatalCheckRecord>(res, "postnatal checks");
}

export async function recordMatPostnatalCheck(
  episodeId: string,
  payload: Record<string, unknown>,
): Promise<MaternityPostnatalCheckRecord> {
  const res = assertEnvelope(
    await apiRequestLive<MaternityPostnatalCheckRecord>(
      `/maternity/episodes/${encodeURIComponent(episodeId)}/postnatal-checks/`,
      { method: "POST", body: JSON.stringify(payload) },
    ),
    "record postnatal check",
  );
  return res.data;
}

export async function fetchMatBloodRequests(params: {
  page?: number;
  page_size?: number;
  search?: string;
  priority?: string;
  indication_category?: string;
  episode_id?: string;
} = {}): Promise<PaginatedResult<MaternityBloodBankLinkRecord>> {
  const qs = new URLSearchParams();
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  if (params.search?.trim()) qs.set("search", params.search.trim());
  if (params.priority) qs.set("priority", params.priority);
  if (params.indication_category) qs.set("indication_category", params.indication_category);
  if (params.episode_id) qs.set("episode_id", params.episode_id);
  const query = qs.toString();
  const res = await apiRequestLive<unknown>(`/maternity/blood-requests/${query ? `?${query}` : ""}`);
  return normalizeArrayEnvelope<MaternityBloodBankLinkRecord>(res, "maternity blood requests");
}

export async function submitBbkEncounterBloodRequest(
  encounterId: string,
  payload: {
    component: string;
    quantity: number;
    indication: string;
    priority: "routine" | "urgent";
    submission_id: string;
  },
): Promise<Record<string, unknown>> {
  const res = assertEnvelope(
    await apiRequestLive<Record<string, unknown>>(
      `/blood-bank/encounters/${encodeURIComponent(encounterId)}/requests/`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    ),
    "Blood Bank encounter request intake",
  );
  return res.data;
}

export async function linkMatBloodRequest(
  episodeId: string,
  payload: Record<string, unknown>,
  idempotencyKey: string,
): Promise<MaternityBloodBankLinkRecord> {
  const res = assertEnvelope(
    await apiRequestLive<MaternityBloodBankLinkRecord>(
      `/maternity/episodes/${encodeURIComponent(episodeId)}/blood-requests/`,
      {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyKey },
        body: JSON.stringify(payload),
      },
    ),
    "link maternity blood request",
  );
  return res.data;
}

export async function fetchMatEpisodeCharges(episodeId: string): Promise<MaternityBillingTraceRecord[]> {
  const res = await apiRequestLive<unknown>(`/maternity/episodes/${encodeURIComponent(episodeId)}/charges/`);
  return normalizeArrayEnvelope<MaternityBillingTraceRecord>(res, "maternity billing traces").items;
}

export async function postMatCharge(
  episodeId: string,
  payload: Record<string, unknown>,
  idempotencyKey: string,
): Promise<MaternityBillingTraceRecord> {
  const res = assertEnvelope(
    await apiRequestLive<MaternityBillingTraceRecord>(
      `/maternity/episodes/${encodeURIComponent(episodeId)}/charges/`,
      {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyKey },
        body: JSON.stringify(payload),
      },
    ),
    "post maternity charge",
  );
  return res.data;
}

export async function dischargeMatEpisode(
  episodeId: string,
  payload: Record<string, unknown>,
  idempotencyKey: string,
): Promise<MaternityEpisodeDetailRecord> {
  const res = assertEnvelope(
    await apiRequestLive<MaternityEpisodeDetailRecord>(
      `/maternity/episodes/${encodeURIComponent(episodeId)}/discharge/`,
      {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyKey },
        body: JSON.stringify(payload),
      },
    ),
    "discharge maternity episode",
  );
  return res.data;
}

async function tryLinkedLookup(
  path: string,
  labelFn: (row: Record<string, unknown>) => string,
): Promise<MatLookupResult> {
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
    return { items: [], unavailable: true, errorMessage: extractMatErrorMessage(err) };
  }
}

export function tryFetchMatPatientsLookup() {
  return tryLinkedLookup("/patients/?page_size=100", (r) =>
    [r.uhid, r.full_name, r.patient_name].filter(Boolean).join(" · ") || String(r.id),
  );
}

export function tryFetchMatAdmissionsLookup() {
  return tryLinkedLookup("/ipd/admissions/?page_size=100", (r) =>
    [r.admission_number, r.patient_name, r.admission_status].filter(Boolean).join(" · ") || String(r.id),
  );
}

export function tryFetchMatDoctorsLookup() {
  return tryLinkedLookup("/appointments/doctors/?page_size=100", (r) =>
    [r.display_name, r.doctor_name, r.department_name].filter(Boolean).join(" · ") || String(r.id),
  );
}

export function tryFetchMatBedsLookup() {
  return tryLinkedLookup("/beds/?page_size=100", (r) =>
    [r.bed_code, r.bed_label, r.ward_name, r.status].filter(Boolean).join(" · ") || String(r.id),
  );
}

export function tryFetchMatDepartmentsLookup() {
  return tryLinkedLookup("/admin/departments/?page_size=100", (r) =>
    [r.code, r.name].filter(Boolean).join(" · ") || String(r.id),
  );
}
