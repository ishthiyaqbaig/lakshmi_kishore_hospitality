import { useCallback, useEffect, useState } from "react";

import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  extractRxApiError,
  listPharmacyDispenseHistoryApi,
  type PharmacyDispenseLedgerRow,
} from "@/features/prescriptions/api";

function billingTone(row: PharmacyDispenseLedgerRow): "ok" | "warn" | "error" | "neutral" {
  const b = row.billing_status;
  if (!b) return "neutral";
  if (b.outbox_status === "failed" || b.outbox_status === "dead_letter" || Boolean(b.last_error_code)) {
    return "error";
  }
  if (b.charge_status) return "ok";
  if (b.outbox_status === "published" || b.outbox_status === "pending") return "warn";
  return "neutral";
}

function billingLabel(row: PharmacyDispenseLedgerRow): string {
  const b = row.billing_status;
  if (!b) return "Unknown";
  if (b.charge_status) {
    return `${b.charge_status} (${b.service_code ?? ""}${b.net_amount ? ` ₹${b.net_amount}` : ""})`;
  }
  return `outbox ${b.outbox_status}${b.last_error_code ? ` [${b.last_error_code}]` : ""}`;
}

export function PharmacyDispensingHistoryPanel({
  onOpenPrescription,
}: {
  onOpenPrescription: (prescriptionId: string, prescriptionNumber: string) => void;
}) {
  const [searchInput, setSearchInput] = useState("");
  const [committedSearch, setCommittedSearch] = useState("");
  const [dateFromInput, setDateFromInput] = useState("");
  const [dateToInput, setDateToInput] = useState("");
  const [committedFrom, setCommittedFrom] = useState("");
  const [committedTo, setCommittedTo] = useState("");
  const [returnStatus, setReturnStatus] = useState("");
  const [page, setPage] = useState(1);

  const [rows, setRows] = useState<PharmacyDispenseLedgerRow[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrevious, setHasPrevious] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadHistory = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listPharmacyDispenseHistoryApi({
        search: committedSearch || undefined,
        date_from: committedFrom || undefined,
        date_to: committedTo || undefined,
        return_status: returnStatus || undefined,
        page,
        page_size: "20",
      });
      setRows(res.items);
      setTotalCount(res.totalCount);
      setTotalPages(Math.max(1, res.totalPages));
      setHasNext(res.hasNext);
      setHasPrevious(res.hasPrevious);
    } catch (err) {
      setError(extractRxApiError(err, "Could not load pharmacy dispensing history."));
    } finally {
      setLoading(false);
    }
  }, [committedSearch, committedFrom, committedTo, returnStatus, page]);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  const applyFilters = (e: React.FormEvent) => {
    e.preventDefault();
    if (dateFromInput && dateToInput && dateFromInput > dateToInput) {
      setError("From date must be on or before To date.");
      return;
    }
    setPage(1);
    setCommittedSearch(searchInput.trim());
    setCommittedFrom(dateFromInput);
    setCommittedTo(dateToInput);
  };

  const clearFilters = () => {
    setSearchInput("");
    setDateFromInput("");
    setDateToInput("");
    setCommittedSearch("");
    setCommittedFrom("");
    setCommittedTo("");
    setReturnStatus("");
    setPage(1);
  };

  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-base font-semibold text-ink">Pharmacy Dispensing History</h3>
            <p className="text-xs text-muted">
              Audited ledger of committed FEFO stock issues, linked pharmacy returns, and Billing charge handoff status ({totalCount} record{totalCount === 1 ? "" : "s"}).
            </p>
          </div>
          <Button type="button" variant="secondary" onClick={() => void loadHistory()}>
            Refresh history
          </Button>
        </div>

        <form className="grid grid-cols-1 gap-3 md:grid-cols-4" onSubmit={applyFilters}>
          <label className="text-xs font-medium text-ink md:col-span-2">
            Search dispensing ledger
            <input
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Prescription #, patient name, UHID, medicine, batch, or movement #"
              className="mt-1 block w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            />
          </label>
          <label className="text-xs font-medium text-ink">
            From date
            <input
              type="date"
              value={dateFromInput}
              onChange={(e) => setDateFromInput(e.target.value)}
              className="mt-1 block w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            />
          </label>
          <label className="text-xs font-medium text-ink">
            To date
            <input
              type="date"
              value={dateToInput}
              onChange={(e) => setDateToInput(e.target.value)}
              className="mt-1 block w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            />
          </label>
          <label className="text-xs font-medium text-ink">
            Return status
            <select
              value={returnStatus}
              onChange={(e) => {
                setPage(1);
                setReturnStatus(e.target.value);
              }}
              className="mt-1 block w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            >
              <option value="">All dispensations</option>
              <option value="returnable">Returnable balance &gt; 0</option>
              <option value="has_returns">Has recorded returns</option>
              <option value="fully_returned">Fully returned</option>
            </select>
          </label>
          <div className="flex flex-wrap items-end gap-2 md:col-span-3">
            <Button type="submit" variant="secondary">
              Apply filters
            </Button>
            {(committedSearch || committedFrom || committedTo || returnStatus) && (
              <Button type="button" variant="secondary" onClick={clearFilters}>
                Clear filters
              </Button>
            )}
          </div>
        </form>
      </Card>

      {error && <ErrorState message={error} onRetry={() => void loadHistory()} />}
      {loading && <LoadingState message="Loading pharmacy dispensing history..." />}

      {!loading && !error && rows.length === 0 && (
        <EmptyState
          title="No dispensing history records"
          description="No committed FR-PHM dispensing movements match the current department filter."
        />
      )}

      {!loading && !error && rows.length > 0 && (
        <Card className="space-y-3">
          <div className="space-y-3">
            {rows.map((row) => (
              <div
                key={row.movement_id}
                className="space-y-2 rounded-xl border border-line bg-canvas p-4"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <p className="font-mono text-sm font-semibold text-ink">
                      {row.movement_number} · {row.item_name} ({row.item_code})
                    </p>
                    <p className="text-xs text-muted">
                      Rx {row.prescription_number || "—"}
                      {row.patient_name ? ` · ${row.patient_name}` : ""}
                      {row.patient_uhid ? ` (${row.patient_uhid})` : ""}
                      {row.store_code ? ` · Store ${row.store_code}` : ""}
                      {row.performed_by_name ? ` · By ${row.performed_by_name}` : ""}
                      {row.occurred_at ? ` · ${new Date(row.occurred_at).toLocaleString()}` : ""}
                    </p>
                  </div>
                  <StatusBadge label={`Billing: ${billingLabel(row)}`} tone={billingTone(row)} />
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
                  <span>
                    Batch <strong className="text-ink">{row.batch_number || "—"}</strong>
                    {row.expiry_date ? ` (exp ${row.expiry_date})` : ""} · Issued{" "}
                    <strong className="text-ink">{row.quantity}</strong> · Returned{" "}
                    <strong className="text-ink">{row.returned_quantity ?? "0.000"}</strong> · Returnable{" "}
                    <strong className="text-ink">{row.remaining_returnable_quantity ?? row.quantity}</strong>
                  </span>
                  {row.prescription_id && (
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => onOpenPrescription(row.prescription_id, row.prescription_number)}
                    >
                      Open in Dispensing &amp; Returns
                    </Button>
                  )}
                </div>

                {row.returns && row.returns.length > 0 && (
                  <ul className="space-y-1 rounded border border-line bg-surface p-2 text-xs text-muted">
                    {row.returns.map((ret) => (
                      <li key={ret.return_id}>
                        Return <strong>{ret.return_number}</strong>: {ret.quantity} ({ret.disposition}) — {ret.reason}
                        {ret.returned_by_name ? ` · By ${ret.returned_by_name}` : ""}
                        {ret.returned_at ? ` · ${new Date(ret.returned_at).toLocaleString()}` : ""}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3 text-xs text-muted">
            <span>
              Page {page} of {totalPages} ({totalCount} record{totalCount === 1 ? "" : "s"})
            </span>
            <div className="flex gap-2">
              <Button
                type="button"
                variant="secondary"
                disabled={!hasPrevious || loading}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                Previous
              </Button>
              <Button
                type="button"
                variant="secondary"
                disabled={!hasNext || loading}
                onClick={() => setPage((p) => p + 1)}
              >
                Next
              </Button>
            </div>
          </div>
        </Card>
      )}
    </div>
  );
}
