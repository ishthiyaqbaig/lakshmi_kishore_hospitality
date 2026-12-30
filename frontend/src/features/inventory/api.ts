import { apiRequestLive } from "@/lib/api/client";

export type IssueRequestStatus = "submitted" | "approved" | "partially_issued" | "issued" | "rejected" | "cancelled";

export interface DepartmentIssueRequestRecord {
  id: string;
  request_number: string;
  store_id: string;
  requesting_department_id: string;
  inventory_item_id: string;
  requested_quantity: string;
  issued_quantity: string;
  status: IssueRequestStatus;
  priority?: "normal" | "urgent";
  justification: string;
  reviewed_by_id: string | null;
  reviewed_at: string | null;
  rejection_reason: string;
  created_at: string;
}

export interface IssueRequestDecision { note?: string; }
export interface VerificationLineInput { stock_batch_id: string; counted_quantity: string; remarks?: string; }
export interface VerificationCreateInput { store_id: string; verification_type: "scheduled" | "ad_hoc"; scheduled_for?: string; counted_by_id?: string; notes?: string; submit_immediately?: boolean; lines: VerificationLineInput[]; }
export interface VerificationReviewInput { approve: boolean; notes?: string; }

/** Canonical, idempotency-aware departmental requisition decision APIs. */
export function approveIssueRequest(id: string, body: IssueRequestDecision, idempotencyKey: string) {
  return apiRequestLive<DepartmentIssueRequestRecord>(`/inventory/requests/${id}/approve/`, {
    method: "POST", headers: { "Idempotency-Key": idempotencyKey }, body: JSON.stringify(body),
  });
}

export function rejectIssueRequest(id: string, reason: string, idempotencyKey: string) {
  return apiRequestLive<DepartmentIssueRequestRecord>(`/inventory/requests/${id}/reject/`, {
    method: "POST", headers: { "Idempotency-Key": idempotencyKey }, body: JSON.stringify({ reason }),
  });
}

export function cancelIssueRequest(id: string, reason: string, idempotencyKey: string) {
  return apiRequestLive<DepartmentIssueRequestRecord>(`/inventory/requests/${id}/cancel/`, {
    method: "POST", headers: { "Idempotency-Key": idempotencyKey }, body: JSON.stringify({ reason }),
  });
}

export const createVerification = (body: VerificationCreateInput, key: string) => apiRequestLive("/inventory/verifications/", { method: "POST", headers: { "Idempotency-Key": key }, body: JSON.stringify(body) });
export const activateVerification = (id: string, key: string) => apiRequestLive(`/inventory/verifications/${id}/activate/`, { method: "POST", headers: { "Idempotency-Key": key } });
export const submitVerification = (id: string, lines: VerificationLineInput[], key: string, recount = false) => apiRequestLive(`/inventory/verifications/${id}/${recount ? "recount" : "submit"}/`, { method: "POST", headers: { "Idempotency-Key": key }, body: JSON.stringify({ lines }) });
export const requestVerificationRecount = (id: string, reason: string, key: string) => apiRequestLive(`/inventory/verifications/${id}/request-recount/`, { method: "POST", headers: { "Idempotency-Key": key }, body: JSON.stringify({ reason }) });
export const reviewVerification = (id: string, body: VerificationReviewInput, key: string) => apiRequestLive(`/inventory/verifications/${id}/review/`, { method: "POST", headers: { "Idempotency-Key": key }, body: JSON.stringify(body) });
