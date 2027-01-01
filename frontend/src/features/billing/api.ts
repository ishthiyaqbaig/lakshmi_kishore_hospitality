import { apiRequest } from "@/lib/api/client";

export type BillingChargeStatus =
  | "pending"
  | "invoiced"
  | "reversed"
  | "on_hold_tariff";

export type BillingInvoiceType = "OPD" | "IPD" | "ER" | "OTHER";

export type BillingInvoiceStatus =
  | "draft"
  | "final"
  | "part_paid"
  | "paid"
  | "cancelled"
  | "adjusted";

export interface BillingChargeRequest {
  id: string;
  patient_id: string;
  uhid_label: string | null;
  encounter_id: string | null;
  admission_id: string | null;
  source_module: string;
  source_record_id: string;
  charge_key: string;
  service_code: string;
  payer_category: string;
  description: string;
  quantity: string;
  unit_price: string;
  discount_amount: string;
  tax_amount: string;
  net_amount: string;
  currency: string;
  status: BillingChargeStatus;
  performed_at: string;
  inbox_record_id: string | null;
  created_at: string;
}

export interface RejectedInboxItem {
  inbox_id: string;
  event_id: string;
  event_type: string;
  consumer_name: string;
  status?: string;
  attempt_count: number;
  reason_code: string;
  failure_reason: string;
  payload: Record<string, unknown> | null;
  received_at: string;
  last_attempt_at: string | null;
  replayed_from_inbox_id: string | null;
}

export interface ReplayInboxResult {
  replayed_inbox_id: string;
  new_event_id: string;
  replayed_from_inbox_id: string;
  charge_request: BillingChargeRequest | null;
}

export interface BillingInvoiceItem {
  id: string;
  line_number: number;
  charge_request_id: string | null;
  service_code: string;
  description: string;
  quantity: string;
  unit_price: string;
  discount_amount: string;
  tax_amount: string;
  net_amount: string;
  source_event_id: string | null;
  is_active?: boolean;
}

export interface BillingInvoice {
  id: string;
  invoice_number: string;
  patient_id: string;
  encounter_id: string | null;
  admission_id: string | null;
  billing_date?: string;
  corrections?: {invoice_id: string; number: string; status: string}[];
  pricing?: {
    packages?: Record<string, {price:string; actual:string; difference:string; replacement?:boolean; split?:boolean}>;
    breakdown?: {component: string; rate: string; treatment: string; amount: string}[];
    ready: boolean;
    message?: string;
    revision?: string;
    tax?: string;
    net?: string;
    lines?: Record<string, { payer: string; treatment: string; basis?: string; reverse_tax?: string; withheld?: string; payable?: string; tax: string; net: string; discount: string; allocation?: { kind: string; reference: string; package_id?: string; version?: string } | null }>;
  } | null;
  settlement?: {
    patient_due?: string|null; payer_due?:string; allocation_review?:boolean;
    claims?: {source:string;settlement?:string|null;journal?:string|null;offset?:string|null;id:string; version:number; payer:string; reference:string; claim:string; status:string; eligibility:string|null;
      authorization:string|null; preapproved:string|null; claimed:string; approved:string; contribution:string;
      disallowed:string; settled:string; receivable:string}[];
    advance: string;
    credit: string;
    debit: string;
    collected: string;
    refunded: string;
    paid: string;
    payer_credit: string;
    outstanding: string;
    reconciled: boolean;
  } | null;
  invoice_type: BillingInvoiceType;
  gross_amount: string;
  discount_amount: string;
  tax_amount: string;
  net_amount: string;
  balance_due: string;
  currency: string;
  status: BillingInvoiceStatus;
  finalized_at?: string | null;
  finalized_by_id?: string | null;
  cancelled_at?: string | null;
  cancelled_by_id?: string | null;
  cancel_reason?: string;
  created_at: string;
  items?: BillingInvoiceItem[];
}

export interface BillingFinanceHandoff {
  invoice_id: string;
  state: "not_emitted" | "pending" | "processing" | "published" | "dead";
  finance_acknowledged: boolean;
  ledger_match?: string;
  balance_review_required?: boolean;
  message: string;
  event: null | {
    event_id: string;
    event_type: string;
    schema_version: number;
    source_invoice_version: number | null;
    status: "pending" | "processing" | "published" | "dead";
    last_error_code: string | null;
    occurred_at: string;
    published_at: string | null;
  };
}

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

export function generateIdempotencyKey(prefix: string): string {
  const randomPart =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `${prefix}-${randomPart}`.slice(0, 120);
}

export interface PaginatedResult<T> {
  items: T[];
  totalCount: number;
}

function extractTotalCount<T>(data: T[], pagination: Record<string, unknown> | null): number {
  if (pagination && typeof pagination.count === "number") {
    return pagination.count;
  }
  return data.length;
}

export async function listBillingChargesPage(filters?: {
  search?: string;
  status?: string;
  source_module?: string;
  patient_id?: string;
  page_size?: string;
}): Promise<PaginatedResult<BillingChargeRequest>> {
  const qs = makeQuery({
    search: filters?.search,
    status: filters?.status,
    source_module: filters?.source_module,
    patient_id: filters?.patient_id,
    page_size: filters?.page_size ?? "50",
  });
  const res = await apiRequest<BillingChargeRequest[]>(`/billing/charges/${qs}`);
  return {
    items: res.data,
    totalCount: extractTotalCount(res.data, res.meta.pagination),
  };
}

export async function listBillingCharges(filters?: {
  search?: string;
  status?: string;
  source_module?: string;
  patient_id?: string;
}): Promise<BillingChargeRequest[]> {
  const page = await listBillingChargesPage(filters);
  return page.items;
}

export async function createBillingCharge(
  payload: {
    patient_id: string;
    source_module: string;
    source_record_id: string;
    charge_key: string;
    service_code: string;
    quantity: string;
    performed_at: string;
    discount_amount?: string;
    description?: string;
  },
  idempotencyKey: string,
): Promise<BillingChargeRequest> {
  const res = await apiRequest<BillingChargeRequest>("/billing/charges/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function listRejectedReconciliationPage(filters?: {
  consumer_name?: string;
  source_module?: string;
  page_size?: string;
}): Promise<PaginatedResult<RejectedInboxItem>> {
  const qs = makeQuery({
    consumer_name: filters?.consumer_name,
    source_module: filters?.source_module,
    page_size: filters?.page_size ?? "50",
  });
  const res = await apiRequest<RejectedInboxItem[]>(
    `/billing/reconciliation/rejected/${qs}`,
  );
  return {
    items: res.data,
    totalCount: extractTotalCount(res.data, res.meta.pagination),
  };
}

export async function listRejectedReconciliation(filters?: {
  consumer_name?: string;
  source_module?: string;
}): Promise<RejectedInboxItem[]> {
  const page = await listRejectedReconciliationPage(filters);
  return page.items;
}

export async function replayRejectedInbox(
  inboxId: string,
  payload: { override_service_code?: string },
  idempotencyKey: string,
): Promise<ReplayInboxResult> {
  const res = await apiRequest<ReplayInboxResult>(
    `/billing/reconciliation/inbox/${inboxId}/replay/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
  return res.data;
}

export async function listBillingInvoicesPage(filters?: {
  patient_id?: string;
  status?: string;
  invoice_type?: string;
  page_size?: string;
}): Promise<PaginatedResult<BillingInvoice>> {
  const qs = makeQuery({
    patient_id: filters?.patient_id,
    status: filters?.status,
    invoice_type: filters?.invoice_type,
    page_size: filters?.page_size ?? "50",
  });
  const res = await apiRequest<BillingInvoice[]>(`/billing/invoices/${qs}`);
  return {
    items: res.data,
    totalCount: extractTotalCount(res.data, res.meta.pagination),
  };
}

export async function listBillingInvoices(filters?: {
  patient_id?: string;
  status?: string;
  invoice_type?: string;
}): Promise<BillingInvoice[]> {
  const page = await listBillingInvoicesPage(filters);
  return page.items;
}

export async function getBillingInvoiceDetail(
  invoiceId: string,
): Promise<BillingInvoice> {
  const res = await apiRequest<BillingInvoice>(`/billing/invoices/${invoiceId}/`);
  return res.data;
}

export async function getBillingFinanceHandoff(
  invoiceId: string,
): Promise<BillingFinanceHandoff> {
  const res = await apiRequest<BillingFinanceHandoff>(
    `/billing/invoices/${invoiceId}/finance-handoff/`,
  );
  return res.data;
}

export async function createDraftBillingInvoice(
  payload: {
    patient_id: string;
    invoice_type: BillingInvoiceType;
    charge_request_ids: string[];
    consolidation_reason?: string;
    admission_id?: string | null;
    encounter_id?: string | null;
  },
  idempotencyKey: string,
): Promise<BillingInvoice> {
  const res = await apiRequest<BillingInvoice>("/billing/invoices/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
  return res.data;
}

export type DraftCandidate = {id:string; episode:string|null; description:string; amount:string; currency:string; performed:string; reason:string};
export async function draftCandidates(invoiceId: string, offset: number) {
  return (await apiRequest<DraftCandidate[]>(`/billing/invoices/${invoiceId}/draft-charges/?offset=${offset}`)).data;
}
export async function releaseDraftLine(invoiceId:string, item:string, reason:string) {
  await apiRequest(`/billing/invoices/${invoiceId}/draft-charges/`, {
    method: "POST", body: JSON.stringify({item, reason}),
  });
}

export async function appendBillingCharge(invoiceId: string, chargeId: string, key: string, reason: string) {
  await apiRequest<unknown>(`/billing/invoices/${invoiceId}/items/`, {
    method: "POST",
    headers: { "Idempotency-Key": key },
    body: JSON.stringify({ charge_request_id: chargeId, consolidation_reason: reason }),
  });
}

export async function finalizeBillingInvoice(
  invoiceId: string,
  idempotencyKey: string,
  pricingRevision?: string,
): Promise<BillingInvoice> {
  const res = await apiRequest<BillingInvoice>(
    `/billing/invoices/${invoiceId}/finalize/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({ pricing_revision: pricingRevision }),
    },
  );
  return res.data;
}

export async function cancelBillingInvoice(
  invoiceId: string,
  payload: { cancel_reason: string },
  idempotencyKey: string,
): Promise<BillingInvoice> {
  const res = await apiRequest<BillingInvoice>(
    `/billing/invoices/${invoiceId}/cancel/`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
  );
  return res.data;
}

export async function downloadBillingInvoicePdf(
  invoiceId: string,
  download = true,
  language = "en",
): Promise<Blob> {
  const base = import.meta.env.VITE_API_BASE_URL || "/api/v1";
  const query = new URLSearchParams();
  if (download) query.set("download", "1");
  if (language !== "en") query.set("language", language);
  const qs = query.size ? "?" + query.toString() : "";
  const response = await fetch(`${base}/billing/invoices/${invoiceId}/pdf/${qs}`, {
    method: "GET",
    headers: { Accept: "application/pdf" },
    credentials: "include",
  });
  if (!response.ok) {
    const errPayload = await response.json().catch(() => ({
      error: { message: `Unable to download invoice PDF (HTTP ${response.status}).` },
    }));
    throw errPayload;
  }
  return await response.blob();
}

export async function getOutpatientPayerSelection(encounterId: string) {
  const res = await apiRequest<{ data: Record<string, unknown> }>(
    `/billing/encounters/${encounterId}/payer-selection/`,
    { method: "GET" },
  );
  return res.data;
}

export async function saveOutpatientPayerSelection(
  encounterId: string,
  payload: { payer_category: string; insurance_policy_id?: string | null },
) {
  const res = await apiRequest<{ data: Record<string, unknown> }>(
    `/billing/encounters/${encounterId}/payer-selection/`,
    { method: "PUT", body: JSON.stringify(payload) },
  );
  return res.data;
}

export async function listBillingPackages() {
  const res = await apiRequest<{ data: Array<Record<string, unknown>> }>(
    "/billing/packages/",
    { method: "GET" },
  );
  return res.data;
}

export async function applyBillingPackageToInvoice(invoiceId: string, packageId: string) {
  const res = await apiRequest<{ data: BillingInvoice }>(
    `/billing/invoices/${invoiceId}/apply-package/`,
    { method: "POST", body: JSON.stringify({ package_id: packageId }) },
  );
  return res.data;
}

export async function listInvoiceAdjustmentNotes(invoiceId: string) {
  const res = await apiRequest<{ data: Array<Record<string, unknown>> }>(
    `/billing/invoices/${invoiceId}/adjustment-notes/`,
    { method: "GET" },
  );
  return res.data;
}

export async function createInvoiceAdjustmentNote(
  invoiceId: string,
  payload: { note_type: "credit" | "debit"; amount: string; reason: string },
) {
  const res = await apiRequest<{ data: Record<string, unknown> }>(
    `/billing/invoices/${invoiceId}/adjustment-notes/`,
    { method: "POST", body: JSON.stringify(payload) },
  );
  return res.data;
}

export async function approveAdjustmentNote(noteId: string) {
  const res = await apiRequest<{ data: Record<string, unknown> }>(
    `/billing/adjustment-notes/${noteId}/approve/`,
    { method: "POST", body: JSON.stringify({}) },
  );
  return res.data;
}
