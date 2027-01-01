import { apiRequest } from "@/lib/api/client";

export type PaymentMethod = "cash" | "card" | "upi" | "bank_transfer" | "cheque";
export type PaymentStatus =
  | "completed"
  | "pending"
  | "reversed"
  | "refunded"
  | "failed";
export type RefundStatus = "requested" | "approved" | "rejected" | "completed";

export interface PaymentRecord {
  id: string;
  payment_number: string;
  receipt_number: string;
  invoice_id: string;
  invoice_number: string;
  invoice_status: string;
  invoice_balance_due: string;
  patient_id: string;
  uhid_label: string | null;
  payment_method: PaymentMethod;
  amount: string;
  currency: string;
  transaction_reference: string;
  status: PaymentStatus;
  invoice_net_amount_snapshot: string;
  invoice_balance_before: string;
  invoice_balance_after: string;
  refunded_amount: string;
  pending_refund_amount: string;
  refundable_remaining: string;
  notes: string;
  recorded_by_id: string;
  recorded_by_name: string;
  paid_at: string;
  created_at: string;
}

export interface RefundRecord {
  id: string;
  refund_number: string;
  payment_id: string;
  payment_number: string;
  receipt_number: string;
  payment_amount: string;
  payment_method: PaymentMethod;
  payment_status: PaymentStatus;
  invoice_id: string;
  invoice_number: string;
  invoice_status: string;
  invoice_balance_due: string;
  patient_id: string;
  uhid_label: string | null;
  amount: string;
  currency: string;
  reason: string;
  status: RefundStatus;
  requested_by_id: string;
  requested_by_name: string;
  requested_at: string;
  approved_by_id: string | null;
  approved_by_name: string;
  approved_at: string | null;
  rejected_by_id: string | null;
  rejected_by_name: string;
  rejected_at: string | null;
  rejection_reason: string;
  completed_by_id: string | null;
  completed_by_name: string;
  completed_at: string | null;
  refund_method: PaymentMethod | "";
  transaction_reference: string;
  completion_confirmed: boolean;
  notes: string;
  created_at: string;
}

export interface MethodCollectionTotal {
  amount: string;
  count: number;
}

export interface CollectionsSummary {
  timezone: string;
  from_date: string;
  to_date: string;
  currency: string;
  gross_collected: string;
  refunded_total: string;
  net_collected: string;
  total_collected: string;
  payment_count: number;
  refund_count: number;
  methods: {
    cash: MethodCollectionTotal;
    card: MethodCollectionTotal;
    upi: MethodCollectionTotal;
    bank_transfer?: MethodCollectionTotal;
    cheque?: MethodCollectionTotal;
  };
  refund_methods: {
    cash: MethodCollectionTotal;
    card: MethodCollectionTotal;
    upi: MethodCollectionTotal;
    bank_transfer?: MethodCollectionTotal;
    cheque?: MethodCollectionTotal;
  };
  net_methods: {
    cash: MethodCollectionTotal;
    card: MethodCollectionTotal;
    upi: MethodCollectionTotal;
    bank_transfer?: MethodCollectionTotal;
    cheque?: MethodCollectionTotal;
  };
  refund_adjusted: boolean;
  note: string;
}

export interface PaginatedPaymentResult {
  items: PaymentRecord[];
  totalCount: number;
}

export interface PaginatedRefundResult {
  items: RefundRecord[];
  totalCount: number;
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

async function fetchPdfBlob(path: string, errorLabel: string): Promise<Blob> {
  const base = import.meta.env.VITE_API_BASE_URL || "/api/v1";
  const response = await fetch(`${base}${path}`, {
    method: "GET",
    headers: { Accept: "application/pdf" },
    credentials: "include",
  });
  if (!response.ok) {
    const errPayload = await response.json().catch(() => ({
      error: { message: `Unable to download ${errorLabel} (HTTP ${response.status}).` },
    }));
    throw errPayload;
  }
  return await response.blob();
}

export async function listPaymentsPage(filters?: {
  invoice_id?: string;
  invoice_number?: string;
  patient_id?: string;
  uhid?: string;
  payment_number?: string;
  payment_method?: string;
  status?: string;
  from?: string;
  to?: string;
  search?: string;
  page?: string;
  page_size?: string;
}): Promise<PaginatedPaymentResult> {
  const qs = makeQuery({
    invoice_id: filters?.invoice_id,
    invoice_number: filters?.invoice_number,
    patient_id: filters?.patient_id,
    uhid: filters?.uhid,
    payment_number: filters?.payment_number,
    payment_method: filters?.payment_method,
    status: filters?.status,
    from: filters?.from,
    to: filters?.to,
    search: filters?.search,
    page: filters?.page,
    page_size: filters?.page_size ?? "50",
  });
  const res = await apiRequest<PaymentRecord[]>(`/payments/${qs}`);
  const pagination = res.meta?.pagination;
  const totalCount =
    pagination && typeof pagination.count === "number"
      ? pagination.count
      : res.data.length;
  return { items: res.data, totalCount };
}

export async function recordPayment(
  payload: {
    invoice_id: string;
    amount: string;
    payment_method: PaymentMethod;
    transaction_reference?: string;
    notes?: string;
    patient_id?: string;
  },
  idempotencyKey: string,
): Promise<PaymentRecord> {
  const res = await apiRequest<PaymentRecord>("/payments/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function getCollectionsSummary(params?: {
  date?: string;
  from?: string;
  to?: string;
}): Promise<CollectionsSummary> {
  const qs = makeQuery({
    date: params?.date,
    from: params?.from,
    to: params?.to,
  });
  const res = await apiRequest<CollectionsSummary>(
    `/payments/collections/summary/${qs}`,
  );
  return res.data;
}

export async function downloadPaymentReceiptPdf(
  paymentId: string,
  download = true,
): Promise<Blob> {
  const qs = download ? "?download=1" : "";
  return await fetchPdfBlob(`/payments/${paymentId}/receipt/pdf/${qs}`, "receipt PDF");
}

export async function listRefundsPage(filters?: {
  refund_number?: string;
  payment_id?: string;
  invoice_id?: string;
  invoice_number?: string;
  patient_id?: string;
  status?: string;
  requested_from?: string;
  requested_to?: string;
  completed_from?: string;
  completed_to?: string;
  search?: string;
  page?: string;
  page_size?: string;
}): Promise<PaginatedRefundResult> {
  const qs = makeQuery({
    refund_number: filters?.refund_number,
    payment_id: filters?.payment_id,
    invoice_id: filters?.invoice_id,
    invoice_number: filters?.invoice_number,
    patient_id: filters?.patient_id,
    status: filters?.status,
    requested_from: filters?.requested_from,
    requested_to: filters?.requested_to,
    completed_from: filters?.completed_from,
    completed_to: filters?.completed_to,
    search: filters?.search,
    page: filters?.page,
    page_size: filters?.page_size ?? "50",
  });
  const res = await apiRequest<RefundRecord[]>(`/payments/refunds/${qs}`);
  const pagination = res.meta?.pagination;
  const totalCount =
    pagination && typeof pagination.count === "number"
      ? pagination.count
      : res.data.length;
  return { items: res.data, totalCount };
}

export async function getRefundDetail(refundId: string): Promise<RefundRecord> {
  const res = await apiRequest<RefundRecord>(`/payments/refunds/${refundId}/`);
  return res.data;
}

export async function requestRefund(
  payload: {
    payment_id: string;
    amount: string;
    reason: string;
    notes?: string;
  },
  idempotencyKey: string,
): Promise<RefundRecord> {
  const res = await apiRequest<RefundRecord>("/payments/refunds/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function approveRefund(
  refundId: string,
  payload: { notes?: string },
  idempotencyKey: string,
): Promise<RefundRecord> {
  const res = await apiRequest<RefundRecord>(`/payments/refunds/${refundId}/approve/`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function rejectRefund(
  refundId: string,
  payload: { rejection_reason: string },
  idempotencyKey: string,
): Promise<RefundRecord> {
  const res = await apiRequest<RefundRecord>(`/payments/refunds/${refundId}/reject/`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function completeRefund(
  refundId: string,
  payload: {
    completion_confirmed: boolean;
    refund_method: PaymentMethod;
    transaction_reference?: string;
    notes?: string;
  },
  idempotencyKey: string,
): Promise<RefundRecord> {
  const res = await apiRequest<RefundRecord>(`/payments/refunds/${refundId}/complete/`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function downloadRefundAcknowledgementPdf(
  refundId: string,
  download = true,
): Promise<Blob> {
  const qs = download ? "?download=1" : "";
  return await fetchPdfBlob(
    `/payments/refunds/${refundId}/acknowledgement/pdf/${qs}`,
    "refund acknowledgement PDF",
  );
}

export async function recordSplitPayment(
  invoice_id: string, tenders: Omit<Parameters<typeof recordPayment>[0], "invoice_id">[], key: string,
): Promise<PaymentRecord[]> {
  return (await apiRequest<PaymentRecord[]>("/payments/split/", {
    method: "POST", headers: { "Idempotency-Key": key },
    body: JSON.stringify({invoice_id, tenders}),
  })).data;
}

export async function reversePayment(id: string, reason: string) {
  return (await apiRequest<PaymentRecord>(`/payments/${id}/reverse/`, {
    method: "POST", body: JSON.stringify({reason}),
  })).data;
}
