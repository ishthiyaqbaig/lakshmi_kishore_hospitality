import type { ApiErrorEnvelope } from "@/lib/api/client";

export type BloodRequestPriority = "routine" | "urgent";

export type BloodRequest = {
  id: string;
  patient_uhid: string;
  encounter_number: string;
  clinician: string;
  component: string;
  quantity: number;
  indication: string;
  priority: BloodRequestPriority;
  status?: string;
  created_at: string;
};

export type BloodUnit = {
  unit_reference: string;
  component: string;
  blood_group: string;
  status: string;
  screening_status: string;
  request_reference?: string;
  expires_on: string;
};

export function formatBloodRequestStatus(
  status: string | undefined,
  pendingLabel: string,
): string {
  if (!status || status === "pending_review") {
    return pendingLabel;
  }
  return status;
}

export function extractBloodBankErrorMessage(error: unknown, fallback: string): string {
  if (error && typeof error === "object" && "error" in error) {
    const envelope = error as Partial<ApiErrorEnvelope>;
    const msg = envelope.error?.message;
    if (typeof msg === "string" && msg.trim()) {
      return msg.trim();
    }
  }
  if (error instanceof Error && error.message.trim()) {
    return error.message.trim();
  }
  return fallback;
}

export function buildBloodRequestQuery(params: {
  page: number;
  pageSize?: number;
  search?: string;
  priority?: "all" | BloodRequestPriority;
}): string {
  const query = new URLSearchParams();
  query.set("page", String(params.page));
  if (params.pageSize) {
    query.set("page_size", String(params.pageSize));
  }
  const trimmedSearch = params.search?.trim();
  if (trimmedSearch) {
    query.set("search", trimmedSearch);
  }
  if (params.priority && params.priority !== "all") {
    query.set("priority", params.priority);
  }
  return query.toString();
}
