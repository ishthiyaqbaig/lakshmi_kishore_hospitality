import { useCallback, useEffect, useState } from "react";

import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  extractRxApiError,
  getPharmacyStockApi,
  type PharmacyStockResponse,
} from "@/features/prescriptions/api";

function batchTone(status: string, isExpired: boolean, isNearExpiry: boolean): "ok" | "warn" | "error" | "neutral" {
  if (isExpired || status === "expired" || status === "disposed" || status === "blocked") return "error";
  if (status === "quarantined" || isNearExpiry) return "warn";
  if (status === "available") return "ok";
  return "neutral";
}

export function PharmacyStockPanel() {
  const [search, setSearch] = useState("");
  const [committedSearch, setCommittedSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [stock, setStock] = useState<PharmacyStockResponse | null>(null);

  const loadStock = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await getPharmacyStockApi({
        search: committedSearch || undefined,
        status: statusFilter || undefined,
      });
      setStock(res);
    } catch (err) {
      setError(extractRxApiError(err, "Could not load pharmacy store stock."));
    } finally {
      setLoading(false);
    }
  }, [committedSearch, statusFilter]);

  useEffect(() => {
    void loadStock();
  }, [loadStock]);

  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-base font-semibold text-ink">Pharmacy Store Stock & Batches</h3>
            <p className="text-xs text-muted">
              {stock?.store
                ? `Store: ${stock.store.store_code} — ${stock.store.name} (FEFO order as of ${stock.as_of_date})`
                : "Read-only INT-04A stock visibility for your assigned hospital pharmacy store."}
            </p>
          </div>
          <Button type="button" variant="secondary" onClick={() => void loadStock()}>
            Refresh stock
          </Button>
        </div>

        <form
          className="grid grid-cols-1 gap-3 md:grid-cols-3"
          onSubmit={(e) => {
            e.preventDefault();
            setCommittedSearch(search.trim());
          }}
        >
          <label className="text-xs font-medium text-ink md:col-span-2">
            Search SKU or batch number
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Medicine code, item name, or batch number"
              className="mt-1 block w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            />
          </label>
          <label className="text-xs font-medium text-ink">
            Batch status
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="mt-1 block w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            >
              <option value="">All statuses</option>
              <option value="available">Available</option>
              <option value="quarantined">Quarantined</option>
              <option value="expired">Expired</option>
              <option value="blocked">Blocked</option>
              <option value="disposed">Disposed</option>
            </select>
          </label>
          <div className="flex gap-2 md:col-span-3">
            <Button type="submit" variant="secondary">
              Filter stock
            </Button>
            {(committedSearch || statusFilter) && (
              <Button
                type="button"
                variant="secondary"
                onClick={() => {
                  setSearch("");
                  setCommittedSearch("");
                  setStatusFilter("");
                }}
              >
                Clear
              </Button>
            )}
          </div>
        </form>
      </Card>

      {error && <ErrorState message={error} onRetry={() => void loadStock()} />}
      {loading && <LoadingState message="Loading pharmacy store batches..." />}

      {!loading && !error && stock && !stock.store_configured && (
        <Card className="border-amber-300 bg-amber-50/70">
          <p className="text-sm text-amber-950" role="note">
            No active pharmacy store (`StoreType.PHARMACY`) is assigned to your pharmacy department. Store setup and inventory receipts are managed by Supply Chain / Inventory (Intern 4).
          </p>
        </Card>
      )}

      {!loading && !error && stock && stock.store_configured && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            <Card className="space-y-1">
              <p className="text-xs text-muted">Total Batches</p>
              <p className="text-xl font-bold text-ink">{stock.summary.total_batches}</p>
            </Card>
            <Card className="space-y-1">
              <p className="text-xs text-muted">Available Batches</p>
              <p className="text-xl font-bold text-ink">{stock.summary.available_batches}</p>
            </Card>
            <Card className="space-y-1">
              <p className="text-xs text-muted">Near Expiry (30d)</p>
              <p className="text-xl font-bold text-amber-700">{stock.summary.near_expiry_batches}</p>
            </Card>
            <Card className="space-y-1">
              <p className="text-xs text-muted">Expired In-Hand</p>
              <p className="text-xl font-bold text-red-700">{stock.summary.expired_batches}</p>
            </Card>
            <Card className="space-y-1">
              <p className="text-xs text-muted">Quarantined / Blocked</p>
              <p className="text-xl font-bold text-amber-700">
                {stock.summary.quarantined_batches} / {stock.summary.blocked_batches ?? 0}
              </p>
            </Card>
            <Card className="space-y-1">
              <p className="text-xs text-muted">Low-Stock SKUs</p>
              <p className="text-xl font-bold text-red-700">{stock.summary.low_stock_items}</p>
            </Card>
          </div>

          {stock.items.length > 0 && (
            <Card className="space-y-2">
              <h4 className="text-sm font-semibold text-ink">SKU Availability Summary</h4>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-line text-xs uppercase text-muted">
                    <tr>
                      <th className="px-2 py-2">Code</th>
                      <th className="px-2 py-2">Item</th>
                      <th className="px-2 py-2">Available</th>
                      <th className="px-2 py-2">Reorder Level</th>
                      <th className="px-2 py-2">Indicator</th>
                      <th className="px-2 py-2">Billing Mapping</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {stock.items.map((item) => (
                      <tr key={item.item_code}>
                        <td className="px-2 py-2 font-mono text-xs">{item.item_code}</td>
                        <td className="px-2 py-2">{item.item_name}</td>
                        <td className="px-2 py-2 font-mono text-xs">
                          {item.total_available_quantity} {item.unit_of_measure}
                        </td>
                        <td className="px-2 py-2 font-mono text-xs">{item.reorder_level}</td>
                        <td className="px-2 py-2">
                          {item.is_low_stock ? (
                            <StatusBadge label="Low stock" tone="warn" />
                          ) : Number(item.total_available_quantity) <= 0 ? (
                            <StatusBadge label="Out of stock" tone="error" />
                          ) : (
                            <StatusBadge label="In stock" tone="ok" />
                          )}
                        </td>
                        <td className="px-2 py-2 text-xs">
                          {item.has_billing_mapping ? (
                            <StatusBadge
                              label={item.billing_service_code ?? "Mapped"}
                              tone="ok"
                            />
                          ) : (
                            <StatusBadge label="Mapping missing" tone="warn" />
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}

          {stock.batches.length === 0 ? (
            <EmptyState
              title="No pharmacy batches found"
              description="No batches in this pharmacy store match the current filter."
            />
          ) : (
            <Card className="space-y-2">
              <h4 className="text-sm font-semibold text-ink">Batch Ledger (FEFO Order)</h4>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-line text-xs uppercase text-muted">
                    <tr>
                      <th className="px-2 py-2">SKU</th>
                      <th className="px-2 py-2">Batch</th>
                      <th className="px-2 py-2">Expiry Date</th>
                      <th className="px-2 py-2">Available</th>
                      <th className="px-2 py-2">On Hand / Reserved</th>
                      <th className="px-2 py-2">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {stock.batches.map((b) => (
                      <tr key={b.batch_id}>
                        <td className="px-2 py-2">
                          <div className="font-mono text-xs font-semibold">{b.item_code}</div>
                          <div className="text-xs text-muted">{b.item_name}</div>
                        </td>
                        <td className="px-2 py-2 font-mono text-xs">{b.batch_number || "—"}</td>
                        <td className="px-2 py-2 text-xs">
                          {b.expiry_date || "No expiry"}
                          {b.is_near_expiry && !b.is_expired && (
                            <span className="ml-1 text-amber-700 font-semibold">(Near expiry)</span>
                          )}
                        </td>
                        <td className="px-2 py-2 font-mono text-xs font-semibold">
                          {b.available_quantity} {b.unit_of_measure}
                        </td>
                        <td className="px-2 py-2 font-mono text-xs text-muted">
                          {b.quantity_on_hand} / {b.reserved_quantity}
                        </td>
                        <td className="px-2 py-2">
                          <StatusBadge
                            label={b.status}
                            tone={batchTone(b.status, b.is_expired, b.is_near_expiry)}
                          />
                          {b.quarantine_reason && (
                            <p className="mt-1 text-xs text-muted">{b.quarantine_reason}</p>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
