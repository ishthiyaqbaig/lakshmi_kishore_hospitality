import { apiRequest } from "@/lib/api/client";

export interface Supplier {
  id: string; supplier_code: string; name: string; contact_name: string;
  email: string; phone: string; is_active: boolean;
}
export interface ApprovalPolicy {
  id: string; policy_code: string; name: string; status: string;
  requisition_approval_limit: string; po_approval_limit: string;
  require_maker_checker: boolean; is_active: boolean;
}
export interface RequisitionLine { id: string; description: string; quantity: string; unit_of_measure: string; estimated_unit_price?: string | null }
export interface Requisition {
  id: string; requisition_number?: string; department_id: string; requested_by_id: string;
  needed_by: string | null; justification: string; status: string; lines: RequisitionLine[];
  created_at?: string; decision_notes?: string;
}
export interface Rfq { id: string; rfq_number: string; requisition_id: string; title: string; status: string; response_deadline: string | null }
export interface Quotation { id: string; requisition_id: string; supplier_id: string; quotation_reference: string; quoted_at: string; valid_until: string | null; is_selected?: boolean; lines: { id: string; requisition_line_id: string; description: string; quantity: string; unit_price: string }[] }
export interface PurchaseOrder {
  id: string; po_number?: string; supplier_id: string; requisition_id: string | null; quotation_id: string | null;
  status: string; receipt_status: string; version: number;
  lines: { id: string; description: string; quantity: string; unit_of_measure: string; unit_price: string }[];
}
export interface GoodsReceipt { id: string; grn_number?: string; purchase_order_id: string; delivery_reference: string; status?: string; received_at: string; lines: { id: string; description: string; quantity_received: string; inspection_status: string; inspection_note: string }[] }
export interface PurchaseReturn { id: string; return_number: string; purchase_order_id: string; goods_receipt_id: string; supplier_id: string; status: string; reason: string }
export interface SupplierInvoice { id: string; supplier_id: string; purchase_order_id: string; invoice_number: string; invoice_date: string; submitted_amount: string; match_status?: string }
export interface InvoiceMatch { invoice_id: string; comparison_result: string; variance_tolerance_applied: boolean; variances: string[]; posting_status: string }
export interface ApHandoff { id: string; handoff_number: string; supplier_invoice_id: string; amount: string; status: string }
export interface Page<T> { data: T[] }

const request = <T>(path: string, options?: RequestInit) => apiRequest<T>(`/procurement/${path}`, options);
const body = (payload: unknown, method: "POST" | "PATCH" = "POST"): RequestInit => ({ method, body: JSON.stringify(payload) });
const mutationBody = (payload: unknown, idempotencyKey?: string): RequestInit => ({
  method: "POST",
  headers: { "Idempotency-Key": idempotencyKey || crypto.randomUUID() },
  body: JSON.stringify(payload),
});
export const procurementApi = {
  approvalPolicies: () => request<ApprovalPolicy[] | Page<ApprovalPolicy>>("approval-policies/"),
  createApprovalPolicy: (payload: unknown) => request<ApprovalPolicy>("approval-policies/", body(payload)),
  requestPolicyApproval: (id: string) => request<ApprovalPolicy>(`approval-policies/${id}/request-approval/`, body({})),
  approvePolicy: (id: string) => request<ApprovalPolicy>(`approval-policies/${id}/approve/`, body({})),
  suppliers: () => request<Supplier[] | Page<Supplier>>("suppliers/"),
  createSupplier: (payload: unknown) => request<Supplier>("suppliers/", body(payload)),
  updateSupplier: (id: string, payload: unknown) => request<Supplier>(`suppliers/${id}/`, body(payload, "PATCH")),
  requisitions: () => request<Requisition[] | Page<Requisition>>("requisitions/"),
  createRequisition: (payload: unknown) => request<Requisition>("requisitions/", body(payload)),
  submitRequisition: (id: string) => request<Requisition>(`requisitions/${id}/submit/`, body({})),
  approveRequisition: (id: string, note = "") => request<Requisition>(`requisitions/${id}/approve/`, body({ decision_notes: note })),
  rejectRequisition: (id: string, reason: string) => request<Requisition>(`requisitions/${id}/reject/`, body({ reason })),
  cancelRequisition: (id: string, reason = "") => request<Requisition>(`requisitions/${id}/cancel/`, body({ reason })),
  rfqs: () => request<Rfq[] | Page<Rfq>>("rfqs/"),
  createRfq: (payload: unknown) => request<Rfq>("rfqs/", body(payload)),
  closeRfq: (id: string) => request<Rfq>(`rfqs/${id}/close/`, body({})),
  quotations: () => request<Quotation[] | Page<Quotation>>("quotations/"),
  createQuotation: (payload: unknown) => request<Quotation>("quotations/", body(payload)),
  selectQuotation: (id: string) => request<Quotation>(`quotations/${id}/select/`, body({})),
  compareQuotations: (id: string) => request<{ quotations: unknown[] }>(`quotations/compare/${id}/`),
  orders: () => request<PurchaseOrder[] | Page<PurchaseOrder>>("orders/"),
  createOrder: (payload: unknown) => request<PurchaseOrder>("orders/", body(payload)),
  submitOrder: (id: string) => request<PurchaseOrder>(`orders/${id}/submit/`, body({})),
  approveOrder: (id: string, note = "") => request<PurchaseOrder>(`orders/${id}/approve/`, body({ decision_notes: note })),
  rejectOrder: (id: string, reason: string) => request<PurchaseOrder>(`orders/${id}/reject/`, body({ reason })),
  cancelOrder: (id: string, reason = "") => request<PurchaseOrder>(`orders/${id}/cancel/`, body({ reason })),
  receipts: () => request<GoodsReceipt[] | Page<GoodsReceipt>>("goods-receipts/"),
  createReceipt: (payload: unknown, idempotencyKey?: string) => request<GoodsReceipt>("goods-receipts/", mutationBody(payload, idempotencyKey)),
  inspectReceipt: (id: string, payload: unknown, idempotencyKey?: string) => request<GoodsReceipt>(`goods-receipts/${id}/inspect/`, mutationBody(payload, idempotencyKey)),
  postReceiptToInventory: (id: string, idempotencyKey?: string) => request<GoodsReceipt>(`goods-receipts/${id}/post-inventory/`, mutationBody({}, idempotencyKey)),
  returns: () => request<PurchaseReturn[] | Page<PurchaseReturn>>("returns/"),
  createReturn: (payload: unknown, idempotencyKey?: string) => request<PurchaseReturn>("returns/", mutationBody(payload, idempotencyKey)),
  dispatchReturn: (id: string, dispatchReference = "", idempotencyKey?: string) => request<PurchaseReturn>(`returns/${id}/dispatch/`, mutationBody({ dispatch_reference: dispatchReference }, idempotencyKey)),
  invoices: () => request<SupplierInvoice[] | Page<SupplierInvoice>>("supplier-invoices/"),
  createInvoice: (payload: unknown) => request<SupplierInvoice>("supplier-invoices/", body(payload)),
  matchInvoice: (id: string) => request<InvoiceMatch>(`supplier-invoices/${id}/match/`),
  handoffInvoiceToAp: (id: string, idempotencyKey?: string) => request<ApHandoff>(`supplier-invoices/${id}/handoff-ap/`, mutationBody({}, idempotencyKey)),
  apHandoffs: () => request<{ pending_count?: number; handoffs?: ApHandoff[] } | ApHandoff[] | Page<ApHandoff>>("ap-handoffs/"),
  reportSummary: () => request<Record<string, unknown>>("reports/summary/"),
  reconciliation: () => request<Record<string, unknown>>("reconciliation/"),
};

export function rowsOf<T>(result: T[] | Page<T>): T[] {
  return Array.isArray(result) ? result : result.data;
}
