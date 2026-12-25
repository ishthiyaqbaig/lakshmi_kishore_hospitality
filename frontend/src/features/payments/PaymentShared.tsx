import type { ReactNode } from "react";

import { DataTable, type DataColumn } from "@/components/shared/DataTable";
import { CurrencyDisplay } from "@/components/shared/FormControls";
import { EmptyState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

import type { CollectionsSummary, PaymentRecord, RefundRecord } from "./api";
import {
  formatIstDateTime,
  paymentMethodLabel,
  paymentStatusTone,
  refundStatusTone,
} from "./paymentUtils";

export function PaymentCollectionsSummaryGrid({
  summary,
  loading = false,
  language = "en",
}: {
  summary: CollectionsSummary | null;
  loading?: boolean;
  language?: "en" | "te";
}) {
  const grossCollected = summary?.gross_collected ?? "0.00";
  const refundedTotal = summary?.refunded_total ?? "0.00";
  const netCollected = summary?.net_collected ?? summary?.total_collected ?? "0.00";
  const paymentCount = summary?.payment_count ?? 0;
  const refundCount = summary?.refund_count ?? 0;
  const cashNet = summary?.net_methods?.cash?.amount ?? summary?.methods?.cash?.amount ?? "0.00";
  const cardNet = summary?.net_methods?.card?.amount ?? summary?.methods?.card?.amount ?? "0.00";
  const upiNet = summary?.net_methods?.upi?.amount ?? summary?.methods?.upi?.amount ?? "0.00";
  const periodLabel = summary
    ? `${summary.from_date} to ${summary.to_date} (${summary.timezone})`
    : "Today (IST)";

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
        <span>Collections Window: {periodLabel}</span>
        <span>
          {summary?.note ||
            "IST-dated cash/card/UPI collections: gross valid payments less completed refunds."}
        </span>
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
        <Card className="p-4">
          <div className="text-xs font-medium uppercase tracking-wide text-muted">
            {language === "te" ? "మొత్తం వసూళ్లు (Gross)" : "Gross Collections"}
          </div>
          <div className="mt-1 text-xl font-bold text-ink">
            {loading ? "..." : <CurrencyDisplay amount={grossCollected} />}
          </div>
          <div className="mt-0.5 text-xs text-muted">{paymentCount} payment(s)</div>
        </Card>
        <Card className="p-4">
          <div className="text-xs font-medium uppercase tracking-wide text-muted">
            {language === "te" ? "పూర్తయిన రీఫండ్లు" : "Completed Refunds"}
          </div>
          <div className="mt-1 text-xl font-bold text-ink">
            {loading ? "..." : <CurrencyDisplay amount={refundedTotal} />}
          </div>
          <div className="mt-0.5 text-xs text-muted">{refundCount} refund(s)</div>
        </Card>
        <Card className="p-4">
          <div className="text-xs font-medium uppercase tracking-wide text-muted">
            {language === "te" ? "నికర వసూళ్లు (Net)" : "Net Collections"}
          </div>
          <div className="mt-1 text-xl font-bold text-ink">
            {loading ? "..." : <CurrencyDisplay amount={netCollected} />}
          </div>
          <div className="mt-0.5 text-xs text-muted">
            {summary?.refund_adjusted ? "Refund-adjusted" : "Gross"}
          </div>
        </Card>
        <Card className="p-4">
          <div className="text-xs font-medium uppercase tracking-wide text-muted">
            Cash (Net)
          </div>
          <div className="mt-1 text-lg font-semibold text-ink">
            {loading ? "..." : <CurrencyDisplay amount={cashNet} />}
          </div>
        </Card>
        <Card className="p-4">
          <div className="text-xs font-medium uppercase tracking-wide text-muted">
            Card (Net)
          </div>
          <div className="mt-1 text-lg font-semibold text-ink">
            {loading ? "..." : <CurrencyDisplay amount={cardNet} />}
          </div>
        </Card>
        <Card className="p-4">
          <div className="text-xs font-medium uppercase tracking-wide text-muted">
            UPI (Net)
          </div>
          <div className="mt-1 text-lg font-semibold text-ink">
            {loading ? "..." : <CurrencyDisplay amount={upiNet} />}
          </div>
        </Card>
      </div>
    </div>
  );
}

export function PaymentHistoryTable({
  payments,
  downloadingReceiptId,
  onDownloadReceipt,
  renderExtraActions,
  emptyTitle = "No payments recorded",
  emptyDescription = "Posted receipts for finalized invoices will appear here.",
  includeInvoiceColumn = true,
  includePatientColumn = true,
}: {
  payments: PaymentRecord[];
  downloadingReceiptId: string | null;
  onDownloadReceipt: (payment: PaymentRecord) => void;
  renderExtraActions?: (payment: PaymentRecord) => ReactNode;
  emptyTitle?: string;
  emptyDescription?: string;
  includeInvoiceColumn?: boolean;
  includePatientColumn?: boolean;
}) {
  if (payments.length === 0) {
    return <EmptyState title={emptyTitle} description={emptyDescription} />;
  }

  const columns: DataColumn<PaymentRecord>[] = [
    {
      key: "receipt",
      header: "Receipt #",
      render: (p) => (
        <div className="font-mono text-xs font-semibold text-ink">
          <div>{p.receipt_number}</div>
          <div className="text-[11px] font-normal text-muted">{p.payment_number}</div>
        </div>
      ),
    },
  ];

  if (includeInvoiceColumn) {
    columns.push({
      key: "invoice",
      header: "Invoice #",
      render: (p) => (
        <span className="font-mono text-xs text-ink">
          {p.invoice_number || p.invoice_id}
        </span>
      ),
    });
  }

  if (includePatientColumn) {
    columns.push({
      key: "patient",
      header: "Patient",
      render: (p) => (
        <span className="font-mono text-xs text-ink">
          {p.uhid_label || p.patient_id}
        </span>
      ),
    });
  }

  columns.push(
    {
      key: "method",
      header: "Method / Ref",
      render: (p) => (
        <div className="text-xs">
          <div className="font-medium text-ink">
            {paymentMethodLabel(p.payment_method)}
          </div>
          <div className="text-muted">
            {p.transaction_reference ? `Ref: ${p.transaction_reference}` : "Cash counter"}
          </div>
        </div>
      ),
    },
    {
      key: "amount",
      header: "Amount / Refundable",
      render: (p) => (
        <div className="text-xs">
          <div className="font-semibold text-ink">
            <CurrencyDisplay amount={p.amount} />
          </div>
          <div className="text-muted">
            Refunded: <CurrencyDisplay amount={p.refunded_amount ?? "0.00"} /> • Rem:{" "}
            <CurrencyDisplay amount={p.refundable_remaining ?? p.amount} />
          </div>
        </div>
      ),
    },
    {
      key: "paid_at",
      header: "Recorded (IST)",
      render: (p) => (
        <span className="text-xs text-muted">{formatIstDateTime(p.paid_at)}</span>
      ),
    },
    {
      key: "status",
      header: "Status",
      render: (p) => (
        <StatusBadge label={p.status} tone={paymentStatusTone(p.status)} />
      ),
    },
    {
      key: "actions",
      header: "Actions",
      render: (p) => (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="secondary"
            disabled={downloadingReceiptId === p.id}
            onClick={() => onDownloadReceipt(p)}
          >
            {downloadingReceiptId === p.id ? "Generating..." : "Receipt PDF"}
          </Button>
          {renderExtraActions ? renderExtraActions(p) : null}
        </div>
      ),
    },
  );

  return <DataTable columns={columns} rows={payments} rowKey={(p) => p.id} />;
}

export function RefundHistoryTable({
  refunds,
  downloadingRefundId,
  onDownloadAcknowledgement,
  renderActions,
  emptyTitle = "No refunds recorded",
  emptyDescription = "Refund requests, approvals, and completions appear here.",
}: {
  refunds: RefundRecord[];
  downloadingRefundId: string | null;
  onDownloadAcknowledgement: (refund: RefundRecord) => void;
  renderActions?: (refund: RefundRecord) => ReactNode;
  emptyTitle?: string;
  emptyDescription?: string;
}) {
  if (refunds.length === 0) {
    return <EmptyState title={emptyTitle} description={emptyDescription} />;
  }

  const columns: DataColumn<RefundRecord>[] = [
    {
      key: "refund_number",
      header: "Refund #",
      render: (r) => (
        <div className="font-mono text-xs font-semibold text-ink">
          <div>{r.refund_number}</div>
          <div className="text-[11px] font-normal text-muted">
            {r.payment_number} ({r.receipt_number})
          </div>
        </div>
      ),
    },
    {
      key: "invoice",
      header: "Invoice #",
      render: (r) => (
        <div className="font-mono text-xs">
          <div className="text-ink">{r.invoice_number}</div>
          <div className="text-[11px] text-muted">{r.uhid_label || r.patient_id}</div>
        </div>
      ),
    },
    {
      key: "amount",
      header: "Refund Amount",
      render: (r) => (
        <div className="text-xs">
          <div className="font-semibold text-ink">
            <CurrencyDisplay amount={r.amount} />
          </div>
          <div className="text-muted">
            Orig: <CurrencyDisplay amount={r.payment_amount} />
          </div>
        </div>
      ),
    },
    {
      key: "reason",
      header: "Reason & Trail",
      render: (r) => (
        <div className="max-w-xs text-xs">
          <div className="text-ink">{r.reason}</div>
          <div className="text-muted">
            Req: {r.requested_by_name} ({formatIstDateTime(r.requested_at)})
          </div>
          {r.approved_by_name && (
            <div className="text-muted">
              App: {r.approved_by_name} ({formatIstDateTime(r.approved_at)})
            </div>
          )}
          {r.rejected_by_name && (
            <div className="text-red-700 dark:text-red-300">
              Rej ({r.rejected_by_name}): {r.rejection_reason}
            </div>
          )}
          {r.completed_by_name && (
            <div className="text-emerald-700 dark:text-emerald-300">
              Done via {paymentMethodLabel(r.refund_method)}
              {r.transaction_reference ? ` (${r.transaction_reference})` : ""} •{" "}
              {formatIstDateTime(r.completed_at)}
            </div>
          )}
        </div>
      ),
    },
    {
      key: "status",
      header: "Status",
      render: (r) => (
        <StatusBadge label={r.status} tone={refundStatusTone(r.status)} />
      ),
    },
    {
      key: "actions",
      header: "Actions",
      render: (r) => (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="secondary"
            disabled={downloadingRefundId === r.id}
            onClick={() => onDownloadAcknowledgement(r)}
          >
            {downloadingRefundId === r.id ? "Generating..." : "Refund PDF"}
          </Button>
          {renderActions ? renderActions(r) : null}
        </div>
      ),
    },
  ];

  return <DataTable columns={columns} rows={refunds} rowKey={(r) => r.id} />;
}
