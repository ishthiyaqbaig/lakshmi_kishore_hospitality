import { apiRequest, type ApiSuccessEnvelope } from "@/lib/api/client";

import type {
  EnsureWalkInEncounterResponse,
  QueueDisplayBoard,
  PublicQueueDisplayBoard,
  QueueTokenItem,
  PublicQueueDisplayBoard,
} from "./types";

function extractCount(res: ApiSuccessEnvelope<unknown[]>): number {
  const pag = res.meta?.pagination;
  if (pag && typeof pag.count === "number") return pag.count;
  return res.data.length;
}

export async function listQueueTokensApi(params: {
  department_id?: string;
  doctor_id?: string;
  queue_date?: string;
  status?: string;
  ordering?: string;
  page?: number;
  page_size?: number;
} = {}): Promise<{ items: QueueTokenItem[]; totalCount: number }> {
  const query = new URLSearchParams();
  if (params.department_id) query.set("department_id", params.department_id);
  if (params.doctor_id) query.set("doctor_id", params.doctor_id);
  if (params.queue_date) query.set("queue_date", params.queue_date);
  if (params.status) query.set("status", params.status);
  if (params.ordering) query.set("ordering", params.ordering);
  if (params.page) query.set("page", String(params.page));
  if (params.page_size) query.set("page_size", String(params.page_size));
  const qs = query.toString();
  const res = await apiRequest<QueueTokenItem[]>(
    qs ? `/queue/tokens/?${qs}` : "/queue/tokens/",
  );
  return { items: res.data, totalCount: extractCount(res) };
}

export async function createQueueTokenApi(
  payload: {
    patient_id: string;
    department_id: string;
    doctor_id?: string | null;
    appointment_id?: string | null;
    priority?: number;
    counter_label?: string;
  },
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<QueueTokenItem>> {
  return apiRequest<QueueTokenItem>("/queue/tokens/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export async function callQueueTokenApi(
  tokenId: string,
  payload: { counter_label?: string; expected_version?: number } = {},
): Promise<ApiSuccessEnvelope<QueueTokenItem>> {
  return apiRequest<QueueTokenItem>(
    `/queue/tokens/${encodeURIComponent(tokenId)}/call/`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function recallQueueTokenApi(
  tokenId: string,
  payload: { counter_label?: string; expected_version?: number } = {},
): Promise<ApiSuccessEnvelope<QueueTokenItem>> {
  return apiRequest<QueueTokenItem>(
    `/queue/tokens/${encodeURIComponent(tokenId)}/recall/`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function skipQueueTokenApi(
  tokenId: string,
  payload: { reason: string; expected_version?: number },
): Promise<ApiSuccessEnvelope<QueueTokenItem>> {
  return apiRequest<QueueTokenItem>(
    `/queue/tokens/${encodeURIComponent(tokenId)}/skip/`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function updateQueueTokenPriorityApi(
  tokenId: string,
  payload: { priority: number; expected_version: number },
): Promise<ApiSuccessEnvelope<QueueTokenItem>> {
  return apiRequest<QueueTokenItem>(
    `/queue/tokens/${encodeURIComponent(tokenId)}/priority/`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function ensureWalkInEncounterApi(
  tokenId: string,
  payload: {
    doctor_id?: string | null;
    visit_type?: "new" | "follow_up" | "urgent";
    reason?: string;
    expected_version?: number | null;
  },
  idempotencyKey: string,
): Promise<ApiSuccessEnvelope<EnsureWalkInEncounterResponse>> {
  return apiRequest<EnsureWalkInEncounterResponse>(
    `/queue/tokens/${encodeURIComponent(tokenId)}/ensure-encounter/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
}

export async function getQueueDisplayApi(params: {
  department_id?: string;
  queue_date?: string;
} = {}): Promise<ApiSuccessEnvelope<QueueDisplayBoard>> {
  const query = new URLSearchParams();
  if (params.department_id) query.set("department_id", params.department_id);
  if (params.queue_date) query.set("queue_date", params.queue_date);
  const qs = query.toString();
  return apiRequest<QueueDisplayBoard>(
    qs ? `/queue/display/?${qs}` : "/queue/display/",
  );
}

export async function getPublicQueueDisplayApi(params: {
  department_id?: string;
} = {}): Promise<ApiSuccessEnvelope<PublicQueueDisplayBoard>> {
  const query = new URLSearchParams();
  if (params.department_id) query.set("department_id", params.department_id);
  const qs = query.toString();
  return apiRequest<PublicQueueDisplayBoard>(
    qs ? `/queue/public-display/?${qs}` : "/queue/public-display/",
  );
}

export function createQueueIdempotencyKey(action: string): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `${action}-${crypto.randomUUID()}`;
  }
  return `nc-que-${action}-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}
