import { apiRequest } from "@/lib/api/client";

export interface Supplier {
  id: string; supplier_code: string; name: string; contact_name: string;
  email: string; phone: string; is_active: boolean;
}
export interface RequisitionLine { id: string; description: string; quantity: string; unit_of_measure: string }
export interface Requisition {
  id: string; department_id: string; requested_by_id: string; needed_by: string | null;
  justification: string; status: string; lines: RequisitionLine[];
}
export interface Quotation { id: string; requisition_id: string; supplier_id: string; quotation_reference: string; quoted_at: string; valid_until: string | null; lines: { id: string; requisition_line_id: string; description: string; quantity: string; unit_price: string }[] }
export interface PurchaseOrder {
  id: string; supplier_id: string; requisition_id: string | null; quotation_id: string | null;
  status: string; receipt_status: string; version: number;
  lines: { id: string; description: string; quantity: string; unit_of_measure: string; unit_price: string }[];
}
export interface GoodsReceipt { id: string; purchase_order_id: string; delivery_reference: string; received_at: string; lines: { id: string; description: string; quantity_received: string; inspection_status: string; inspection_note: string }[] }
export interface SupplierInvoice { id: string; supplier_id: string; purchase_order_id: string; invoice_number: string; invoice_date: string; submitted_amount: string }
export interface InvoiceMatch { invoice_id: string; comparison_result: string; variance_tolerance_applied: false; variances: string[]; posting_status: "not_posted" }
export interface Page<T> { data: T[] }

const request = <T>(path: string, options?: RequestInit) => apiRequest<T>(`/procurement/${path}`, options);
const body = (payload: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(payload) });
const mutationBody = (payload: unknown, idempotencyKey?: string): RequestInit => ({
  method: "POST",
  headers: { "Idempotency-Key": idempotencyKey || crypto.randomUUID() },
  body: JSON.stringify(payload),
});
export const procurementApi = {
  suppliers: () => request<Supplier[] | Page<Supplier>>("suppliers/"),
  createSupplier: (payload: unknown) => request<Supplier>("suppliers/", body(payload)),
  requisitions: () => request<Requisition[] | Page<Requisition>>("requisitions/"),
  createRequisition: (payload: unknown) => request<Requisition>("requisitions/", body(payload)),
  submitRequisition: (id: string) => request<Requisition>(`requisitions/${id}/submit/`, body({})),
  approveRequisition: (id: string) => request<Requisition>(`requisitions/${id}/approve/`, body({})),
  quotations: () => request<Quotation[] | Page<Quotation>>("quotations/"),
  createQuotation: (payload: unknown) => request<Quotation>("quotations/", body(payload)),
  compareQuotations: (id: string) => request<{ quotations: unknown[] }>(`quotations/compare/${id}/`),
  orders: () => request<PurchaseOrder[] | Page<PurchaseOrder>>("orders/"),
  createOrder: (payload: unknown) => request<PurchaseOrder>("orders/", body(payload)),
  submitOrder: (id: string) => request<PurchaseOrder>(`orders/${id}/submit/`, body({})),
  receipts: () => request<GoodsReceipt[] | Page<GoodsReceipt>>("goods-receipts/"),
  createReceipt: (payload: unknown, idempotencyKey?: string) => request<GoodsReceipt>("goods-receipts/", mutationBody(payload, idempotencyKey)),
  inspectReceipt: (id: string, payload: unknown) => request<GoodsReceipt>(`goods-receipts/${id}/inspect/`, body(payload)),
  invoices: () => request<SupplierInvoice[] | Page<SupplierInvoice>>("supplier-invoices/"),
  createInvoice: (payload: unknown) => request<SupplierInvoice>("supplier-invoices/", body(payload)),
  matchInvoice: (id: string) => request<InvoiceMatch>(`supplier-invoices/${id}/match/`),
};

export function rowsOf<T>(result: T[] | Page<T>): T[] {
  return Array.isArray(result) ? result : result.data;
}
