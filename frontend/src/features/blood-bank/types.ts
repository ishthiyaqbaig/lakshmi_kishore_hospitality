import type { ApiErrorEnvelope } from "@/lib/api/client";

export type BloodRequestPriority = "routine" | "urgent";

export type BloodRequestTracking = {
  current_stage: string;
  intake_recorded_at: string;
  fulfillment_blocked: boolean;
  next_gate: string;
  blocked_gates: string[];
};

export type BloodRequest = {
  id: string;
  encounter_id?: string;
  patient_uhid: string;
  encounter_number: string;
  encounter_status?: string;
  department_code?: string;
  department_name?: string;
  clinician: string;
  component: string;
  quantity: number;
  indication: string;
  priority: BloodRequestPriority;
  status?: string;
  tracking?: BloodRequestTracking;
  created_at: string;
  updated_at?: string;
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

export const BLOOD_COMPONENT_OPTIONS = [
  "Packed Red Blood Cells (PRBC)",
  "Fresh Frozen Plasma (FFP)",
  "Platelets",
  "Single Donor Platelets (SDP)",
  "Cryoprecipitate",
  "Whole Blood",
] as const;

const UUID_REGEX =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export function isValidUuid(value: string): boolean {
  return UUID_REGEX.test(value.trim());
}

export function formatBloodRequestStatus(
  status: string | undefined,
  pendingLabel: string,
): string {
  if (!status || status === "pending_review") {
    return pendingLabel;
  }
  return status;
}

export function formatTrackingGateLabel(gate: string): string {
  switch (gate) {
    case "inventory_custody_unavailable":
      return "Inventory unit custody & FR-INV / BBK storage contract unavailable";
    case "fr_lab_screening_contract_unavailable":
      return "FR-LAB infectious screening & compatibility contract unavailable";
    case "transfusion_release_policy_pending":
      return "Clinical crossmatch, reservation & blood release policy pending governance approval";
    case "clinical_governance_and_lab_screening":
      return "Awaiting clinical governance & FR-LAB verification contracts";
    default:
      return gate.replace(/_/g, " ");
  }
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
  status?: "all" | "pending_review";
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
  if (params.status && params.status !== "all") {
    query.set("status", params.status);
  }
  return query.toString();
}
