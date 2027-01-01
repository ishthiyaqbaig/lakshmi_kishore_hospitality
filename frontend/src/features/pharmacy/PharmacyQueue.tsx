import { useCallback, useEffect, useRef, useState } from "react";

import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  createRxIdempotencyKey,
  dispensePrescriptionItemApi,
  extractRxApiError,
  getPharmacyDispenseHistoryApi,
  getPharmacyStockApi,
  listPharmacyQueueApi,
  returnPharmacyDispenseApi,
  type PharmacyDispenseHistory,
  type PharmacyStockItemSummary,
} from "@/features/prescriptions/api";
import type { PrescriptionRecord } from "@/features/prescriptions/types";
import type { PreferredLanguage } from "@/features/patients/types";
import { PharmacyDispensingHistoryPanel } from "./PharmacyDispensingHistoryPanel";
import { PharmacyMedicineMasterPanel } from "./PharmacyMedicineMasterPanel";
import { PharmacyReportsPanel } from "./PharmacyReportsPanel";
import { PharmacyStockPanel } from "./PharmacyStockPanel";

export type PharmacySubView = "dispense" | "history" | "stock" | "medicines" | "reports";

function toMilliUnits(value: string | number | null | undefined): number {
  const num = Number(value ?? 0);
  if (!Number.isFinite(num)) return 0;
  return Math.round(num * 1000);
}

function formatQty3(milliUnits: number): string {
  return (Math.max(0, milliUnits) / 1000).toFixed(3);
}

function todayIstIsoDate(): string {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Kolkata",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date());
  } catch {
    const now = new Date();
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, "0");
    const d = String(now.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  }
}

export function PharmacyQueue({
  language,
  onOpenPrescriptions,
  initialView = "dispense",
  navigationNonce,
}: {
  language: PreferredLanguage;
  onOpenPrescriptions: () => void;
  initialView?: PharmacySubView;
  navigationNonce?: number;
}) {
  const te = language === "te";
  const [subView, setSubView] = useState<PharmacySubView>(initialView);

  const [searchInput, setSearchInput] = useState("");
  const [committedSearch, setCommittedSearch] = useState("");
  const [page, setPage] = useState(1);
  const [totalCount, setTotalCount] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrevious, setHasPrevious] = useState(false);

  const [rows, setRows] = useState<PrescriptionRecord[]>();
  const rowsRef = useRef<PrescriptionRecord[] | undefined>(undefined);
  const [loadingQueue, setLoadingQueue] = useState(true);
  const [failed, setFailed] = useState(false);
  const [queueError, setQueueError] = useState("");
  const [queueRefreshWarning, setQueueRefreshWarning] = useState("");

  const [selectedId, setSelectedId] = useState("");
  const [history, setHistory] = useState<PharmacyDispenseHistory>();
  const [historyFailed, setHistoryFailed] = useState(false);

  const [stockByCode, setStockByCode] = useState<Record<string, PharmacyStockItemSummary>>({});
  const [stockStoreConfigured, setStockStoreConfigured] = useState<boolean | null>(null);
  const [stockNotice, setStockNotice] = useState("");

  const [quantities, setQuantities] = useState<Record<string, string>>({});
  const [dispensingItemId, setDispensingItemId] = useState("");
  const [actionError, setActionError] = useState("");
  const [actionMessage, setActionMessage] = useState("");
  const [actionWarning, setActionWarning] = useState("");

  const [returnQuantities, setReturnQuantities] = useState<Record<string, string>>({});
  const [returnReasons, setReturnReasons] = useState<Record<string, string>>({});
  const [returnDispositions, setReturnDispositions] = useState<
    Record<string, "restock" | "quarantine" | "dispose">
  >({});
  const [returningMovementId, setReturningMovementId] = useState("");

  const dispenseIdempRef = useRef<Record<string, { sig: string; key: string }>>({});
  const returnIdempRef = useRef<Record<string, { sig: string; key: string }>>({});

  useEffect(() => {
    rowsRef.current = rows;
  }, [rows]);

  useEffect(() => {
    setSubView(initialView);
  }, [initialView, navigationNonce]);

  const loadQueue = useCallback(async () => {
    setLoadingQueue(true);
    setFailed(false);
    setQueueError("");
    setQueueRefreshWarning("");
    try {
      const result = await listPharmacyQueueApi({
        search: committedSearch || undefined,
        page,
        page_size: "20",
      });
      rowsRef.current = result.items;
      setRows(result.items);
      setTotalCount(result.totalCount);
      setTotalPages(result.totalPages);
      setHasNext(result.hasNext);
      setHasPrevious(result.hasPrevious);
      return true;
    } catch (err) {
      const msg = extractRxApiError(err, "Could not load prescriptions for the pharmacy queue.");
      if (rowsRef.current !== undefined) {
        setQueueRefreshWarning(
          `Could not refresh pharmacy queue (${msg}). Existing loaded prescriptions remain visible below.`,
        );
      } else {
        setFailed(true);
        setQueueError(msg);
      }
      return false;
    } finally {
      setLoadingQueue(false);
    }
  }, [committedSearch, page]);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  const loadSelectedStock = useCallback(async (prescription: PrescriptionRecord | null) => {
    if (!prescription) {
      setStockByCode({});
      setStockStoreConfigured(null);
      setStockNotice("");
      return;
    }
    const itemCodes = Array.from(
      new Set(
        prescription.items
          .filter((item) => !item.is_non_formulary && item.medicine_code_snapshot)
          .map((item) => item.medicine_code_snapshot),
      ),
    );
    if (itemCodes.length === 0) {
      setStockByCode({});
      setStockStoreConfigured(null);
      setStockNotice("");
      return;
    }
    try {
      const stockRes = await getPharmacyStockApi({ item_codes: itemCodes });
      setStockStoreConfigured(stockRes.store_configured);
      const nextMap: Record<string, PharmacyStockItemSummary> = {};
      for (const entry of stockRes.items) {
        nextMap[entry.item_code.toUpperCase()] = entry;
      }
      setStockByCode(nextMap);
      setStockNotice(
        stockRes.store_configured
          ? ""
          : "No active pharmacy store is assigned to this department.",
      );
    } catch (err) {
      setStockByCode({});
      setStockStoreConfigured(null);
      setStockNotice(extractRxApiError(err, "Live stock availability preview could not be loaded."));
    }
  }, []);

  useEffect(() => {
    let active = true;
    setHistory(undefined);
    setHistoryFailed(false);
    setActionError("");
    setActionMessage("");
    if (!selectedId) {
      void loadSelectedStock(null);
      return () => {
        active = false;
      };
    }
    getPharmacyDispenseHistoryApi(selectedId)
      .then((result) => {
        if (active) setHistory(result);
      })
      .catch(() => {
        if (active) setHistoryFailed(true);
      });
    return () => {
      active = false;
    };
  }, [selectedId, loadSelectedStock]);

  const selected = rows?.find((rx) => rx.id === selectedId) ?? null;

  useEffect(() => {
    if (selected) {
      void loadSelectedStock(selected);
    }
  }, [selected, loadSelectedStock]);

  const dispensedMilliForItem = (itemId: string): number =>
    (history?.dispenses ?? [])
      .filter((dispense) => dispense.prescription_item_id === itemId)
      .reduce((total, dispense) => total + toMilliUnits(dispense.quantity), 0);

  const remainingMilliForItem = (item: PrescriptionRecord["items"][number]): number =>
    Math.max(0, toMilliUnits(item.quantity) - dispensedMilliForItem(item.id));

  const getStableDispenseKey = (prescriptionId: string, itemId: string, quantity: string): string => {
    const sig = `${prescriptionId}:${itemId}:${quantity}`;
    const existing = dispenseIdempRef.current[itemId];
    if (existing && existing.sig === sig) {
      return existing.key;
    }
    const key = createRxIdempotencyKey("pharmacy-dispense");
    dispenseIdempRef.current[itemId] = { sig, key };
    return key;
  };

  const getStableReturnKey = (
    movementId: string,
    quantity: string,
    disposition: string,
    reason: string,
  ): string => {
    const sig = `${movementId}:${quantity}:${disposition}:${reason}`;
    const existing = returnIdempRef.current[movementId];
    if (existing && existing.sig === sig) {
      return existing.key;
    }
    const key = createRxIdempotencyKey("pharmacy-return");
    returnIdempRef.current[movementId] = { sig, key };
    return key;
  };

  const dispenseItem = async (prescription: PrescriptionRecord, itemId: string) => {
    const item = prescription.items.find((entry) => entry.id === itemId);
    if (!item) return;

    const remainingMilli = remainingMilliForItem(item);
    const defaultQty = remainingMilli > 0 ? String(remainingMilli / 1000) : "";
    const quantity = (quantities[itemId] ?? defaultQty).trim();
    const requestedMilli = toMilliUnits(quantity);

    if (!quantity || Number.isNaN(Number(quantity)) || requestedMilli <= 0) {
      setActionError("Enter a quantity greater than zero.");
      return;
    }
    if (requestedMilli > remainingMilli) {
      setActionError(
        `Requested quantity (${quantity}) exceeds remaining prescribed quantity (${formatQty3(remainingMilli)}).`,
      );
      return;
    }
    if (prescription.valid_until && prescription.valid_until < todayIstIsoDate()) {
      setActionError("This prescription is past its valid-until date and cannot be dispensed.");
      return;
    }

    setDispensingItemId(itemId);
    setActionError("");
    setActionMessage("");
    setActionWarning("");
    try {
      const result = await dispensePrescriptionItemApi(
        prescription.id,
        itemId,
        quantity,
        getStableDispenseKey(prescription.id, itemId, quantity),
      );
      delete dispenseIdempRef.current[itemId];
      setQuantities((current) => {
        const next = { ...current };
        delete next[itemId];
        return next;
      });
      const dispensed = Number(result.dispensed_quantity);
      const backorder = Number(result.backorder_quantity);
      setActionMessage(
        dispensed > 0
          ? `Dispensed ${result.dispensed_quantity}. ${backorder > 0 ? `${result.backorder_quantity} remains on backorder. ` : ""}Inventory movements and the billing handoff were recorded by the backend.`
          : `No stock was issued. ${result.backorder_quantity} remains on backorder.`,
      );
      try {
        const [nextHistory, queueOk] = await Promise.all([
          getPharmacyDispenseHistoryApi(prescription.id),
          loadQueue(),
        ]);
        setHistory(nextHistory);
        if (!queueOk) {
          setActionWarning(
            "Dispense was saved, but queue refresh failed. Saved dispensing records remain visible.",
          );
        }
      } catch (refreshErr) {
        setActionWarning(
          `Dispense was saved, but refreshing dispense history failed (${extractRxApiError(refreshErr, "refresh error")}). Click Refresh queue to sync latest totals.`,
        );
      }
    } catch (error) {
      setActionError(extractRxApiError(error, "Dispensing could not be completed."));
    } finally {
      setDispensingItemId("");
    }
  };

  const returnDispense = async (
    movement: PharmacyDispenseHistory["dispenses"][number],
    quantityInput: string,
    disposition: "restock" | "quarantine" | "dispose",
  ) => {
    const reason = returnReasons[movement.movement_id]?.trim() ?? "";
    const remainingMilli =
      movement.remaining_returnable_quantity !== undefined
        ? toMilliUnits(movement.remaining_returnable_quantity)
        : Math.max(0, toMilliUnits(movement.quantity) - toMilliUnits(movement.returned_quantity));
    const quantity = quantityInput.trim();
    const requestedMilli = toMilliUnits(quantity);

    if (!quantity || Number.isNaN(Number(quantity)) || requestedMilli <= 0 || !reason) {
      setActionError("Enter a positive return quantity and a reason.");
      return;
    }
    if (requestedMilli > remainingMilli) {
      setActionError(
        `Return quantity (${quantity}) exceeds remaining returnable quantity (${formatQty3(remainingMilli)}).`,
      );
      return;
    }

    setReturningMovementId(movement.movement_id);
    setActionError("");
    setActionMessage("");
    setActionWarning("");
    try {
      const result = await returnPharmacyDispenseApi(
        movement.movement_id,
        { quantity, disposition, reason },
        getStableReturnKey(movement.movement_id, quantity, disposition, reason),
      );
      delete returnIdempRef.current[movement.movement_id];
      setReturnQuantities((current) => {
        const next = { ...current };
        delete next[movement.movement_id];
        return next;
      });
      setReturnReasons((current) => {
        const next = { ...current };
        delete next[movement.movement_id];
        return next;
      });
      setActionMessage(
        `Recorded ${quantity} returned (${result.return_number}) with ${result.disposition} disposition. Inventory and audit records were updated by the backend.`,
      );
      if (selectedId) {
        try {
          const [nextHistory] = await Promise.all([
            getPharmacyDispenseHistoryApi(selectedId),
            selected ? loadSelectedStock(selected) : Promise.resolve(),
          ]);
          setHistory(nextHistory);
        } catch (refreshErr) {
          setActionWarning(
            `Return was saved, but refreshing dispense history failed (${extractRxApiError(refreshErr, "refresh error")}). Click Refresh queue to sync.`,
          );
        }
      }
    } catch (error) {
      setActionError(extractRxApiError(error, "The pharmacy return could not be completed."));
    } finally {
      setReturningMovementId("");
    }
  };

  const todayStr = todayIstIsoDate();

  return (
    <div className="space-y-5">
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-lg font-semibold text-ink">
              {te ? "ఫార్మసీ డిస్పెన్సింగ్" : "Pharmacy dispensing & stock"}
            </h2>
            <p className="text-sm text-muted">
              {te
                ? "ఫైనలైజ్ చేసిన ప్రిస్క్రిప్షన్‌ను ఎంచుకుని, జారీ చేయాల్సిన పరిమాణాన్ని నమోదు చేయండి."
                : "Select a valid finalized prescription from the pharmacy queue, review FEFO stock, dispense, or record guarded returns."}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="secondary" onClick={() => void loadQueue()}>
              Refresh queue
            </Button>
            <Button type="button" variant="secondary" onClick={onOpenPrescriptions}>
              {te ? "ప్రిస్క్రిప్షన్లు" : "View prescriptions"}
            </Button>
          </div>
        </div>

        <nav className="flex flex-wrap gap-2 border-t border-line pt-3" aria-label="Pharmacy sections">
          {(
            [
              ["dispense", "Dispensing & Returns"],
              ["history", "Dispensing History"],
              ["stock", "Stock & Batches"],
              ["medicines", "Medicine Master"],
              ["reports", "Pharmacy Reports"],
            ] as const
          ).map(([key, label]) => (
            <Button
              key={key}
              type="button"
              variant={subView === key ? "default" : "secondary"}
              onClick={() => {
                setSubView(key);
                if (key === "dispense") {
                  void loadQueue();
                }
              }}
            >
              {label}
            </Button>
          ))}
        </nav>

        <p className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950" role="note">
          The backend validates prescription scope, validity dates, FEFO pharmacy stock, payer context, and medicine billing mapping. A successful issue is audited and queues the billing charge event; failed prerequisites remain visible as errors.
        </p>
      </Card>

      {subView === "history" && (
        <PharmacyDispensingHistoryPanel
          onOpenPrescription={(prescriptionId, prescriptionNumber) => {
            setSelectedId(prescriptionId);
            if (prescriptionNumber) {
              setSearchInput(prescriptionNumber);
              setCommittedSearch(prescriptionNumber);
              setPage(1);
            }
            setSubView("dispense");
          }}
        />
      )}
      {subView === "stock" && <PharmacyStockPanel />}
      {subView === "medicines" && <PharmacyMedicineMasterPanel />}
      {subView === "reports" && <PharmacyReportsPanel />}

      {subView === "dispense" && (
        <>
          {actionError && (
            <p role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-900">
              {actionError}
            </p>
          )}
          {actionMessage && (
            <p role="status" className="rounded-lg border border-emerald-300 bg-emerald-50 p-3 text-sm text-emerald-900">
              {actionMessage}
            </p>
          )}
          {(actionWarning || queueRefreshWarning) && (
            <p role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
              {actionWarning || queueRefreshWarning}
            </p>
          )}

          {failed && <ErrorState message={queueError || "Could not load prescriptions for the pharmacy queue."} onRetry={() => void loadQueue()} />}
          {!failed && loadingQueue && !rows && <LoadingState message="Loading pharmacy prescriptions..." />}

          {!failed && rows && (
            <Card className="space-y-3">
              <form
                className="flex flex-wrap items-end gap-2"
                onSubmit={(event) => {
                  event.preventDefault();
                  setPage(1);
                  setCommittedSearch(searchInput.trim());
                }}
              >
                <label className="min-w-60 flex-1 text-sm font-medium text-ink">
                  {te ? "రోగి లేదా ప్రిస్క్రిప్షన్ కోసం వెతకండి" : "Search patient, hospital ID or prescription"}
                  <input
                    value={searchInput}
                    onChange={(event) => setSearchInput(event.target.value)}
                    className="mt-1 block w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                    placeholder="Name, hospital ID or prescription number"
                  />
                </label>
                <Button type="submit" variant="secondary">
                  Search
                </Button>
                {committedSearch && (
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => {
                      setSearchInput("");
                      setCommittedSearch("");
                      setPage(1);
                    }}
                  >
                    Clear
                  </Button>
                )}
              </form>

              {rows.length === 0 ? (
                <EmptyState
                  title="No eligible prescriptions"
                  description="There are no finalized, valid prescriptions matching this search."
                />
              ) : (
                <>
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    {rows.map((rx) => (
                      <button
                        key={rx.id}
                        type="button"
                        onClick={() => setSelectedId(rx.id)}
                        aria-pressed={selectedId === rx.id}
                        className={`rounded-xl border p-4 text-left transition ${
                          selectedId === rx.id
                            ? "border-primary bg-primary/5"
                            : "border-line bg-canvas hover:border-primary"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <p className="font-mono text-sm font-semibold text-ink">{rx.prescription_number}</p>
                          {rx.valid_until && (
                            <span className="text-xs text-muted">Valid until {rx.valid_until}</span>
                          )}
                        </div>
                        <p className="mt-1 font-medium text-ink">{rx.patient_name}</p>
                        <p className="text-sm text-muted">
                          {rx.patient_uhid} · {rx.encounter_number} · {rx.items.length} medicine{rx.items.length === 1 ? "" : "s"}
                        </p>
                      </button>
                    ))}
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3 text-xs text-muted">
                    <span>
                      Page {page} of {Math.max(1, totalPages)} ({totalCount} prescription{totalCount === 1 ? "" : "s"})
                    </span>
                    <div className="flex gap-2">
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={!hasPrevious || loadingQueue}
                        onClick={() => setPage((p) => Math.max(1, p - 1))}
                      >
                        Previous
                      </Button>
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={!hasNext || loadingQueue}
                        onClick={() => setPage((p) => p + 1)}
                      >
                        Next
                      </Button>
                    </div>
                  </div>
                </>
              )}
            </Card>
          )}

          {selected && (
            <Card className="space-y-4 border-primary/40" aria-label="Selected prescription for dispensing">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <p className="text-sm font-semibold text-primary">Authorized pharmacy worklist</p>
                  <h3 className="text-lg font-bold text-ink">
                    {selected.patient_name} · {selected.patient_uhid}
                  </h3>
                  <p className="text-sm text-muted">
                    {selected.prescription_number} · Encounter {selected.encounter_number} · {selected.department_name_snapshot} · {selected.items.length} medicine{selected.items.length === 1 ? "" : "s"}
                    {selected.valid_until ? ` · Valid until ${selected.valid_until}` : ""}
                  </p>
                </div>
                {selected.valid_until && selected.valid_until < todayStr && (
                  <StatusBadge label="Expired validity" tone="error" />
                )}
              </div>

              {stockNotice && (
                <p role="note" className="rounded-lg border border-amber-300 bg-amber-50 p-2.5 text-xs text-amber-950">
                  {stockNotice}
                </p>
              )}

              {historyFailed && (
                <p role="alert" className="text-sm text-red-800">
                  Dispense history could not be confirmed. Refresh this prescription before recording another issue.
                </p>
              )}
              {!history && !historyFailed && (
                <p role="status" className="text-sm text-muted">
                  Loading inventory issue history...
                </p>
              )}

              <div className="space-y-3">
                {selected.items.map((item) => {
                  const prescribedMilli = toMilliUnits(item.quantity);
                  const alreadyDispensedMilli = dispensedMilliForItem(item.id);
                  const remainingMilli = Math.max(0, prescribedMilli - alreadyDispensedMilli);
                  const remaining = remainingMilli / 1000;
                  const nonDispensable = item.is_non_formulary || !item.medicine_id || prescribedMilli <= 0;
                  const expiredValidity = Boolean(selected.valid_until && selected.valid_until < todayStr);
                  const stockInfo = item.medicine_code_snapshot
                    ? stockByCode[item.medicine_code_snapshot.toUpperCase()]
                    : undefined;
                  const defaultQtyValue = remainingMilli > 0 ? String(remaining) : "";

                  return (
                    <section
                      key={item.id}
                      className="space-y-3 rounded-xl border border-line p-4"
                      aria-label={`${item.medicine_name_snapshot} dispense item`}
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <h4 className="font-semibold text-ink">{item.medicine_name_snapshot}</h4>
                          <p className="text-sm text-muted">
                            {item.strength_snapshot} · {item.dosage_form_snapshot} · {item.frequency} · {item.duration} {item.duration_unit}
                          </p>
                        </div>
                        <div className="text-right">
                          <p className="text-sm text-muted">
                            Prescribed {item.quantity ?? "—"} · Issued {formatQty3(alreadyDispensedMilli)} · Remaining {formatQty3(remainingMilli)}
                          </p>
                          {stockInfo && (
                            <p className="text-xs text-muted">
                              Available stock:{" "}
                              <strong className="text-ink">
                                {stockInfo.total_available_quantity} {stockInfo.unit_of_measure}
                              </strong>
                              {stockInfo.is_low_stock ? " (Low stock)" : ""}
                              {!stockInfo.registered_in_inventory ? " (Not registered in inventory)" : ""}
                            </p>
                          )}
                          {stockInfo && stockInfo.medicine_active === false && (
                            <p className="text-xs text-red-700 font-medium">
                              Medicine inactive or recalled in formulary — dispensing blocked.
                            </p>
                          )}
                          {stockInfo &&
                            stockInfo.registered_in_inventory &&
                            Number(stockInfo.total_available_quantity) <= 0 &&
                            ((stockInfo.expired_batch_count ?? 0) > 0 ||
                              (stockInfo.quarantined_batch_count ?? 0) > 0 ||
                              (stockInfo.blocked_batch_count ?? 0) > 0) && (
                              <p className="text-xs text-amber-800">
                                No eligible FEFO batches ({stockInfo.expired_batch_count ?? 0} expired,{" "}
                                {stockInfo.quarantined_batch_count ?? 0} quarantined,{" "}
                                {stockInfo.blocked_batch_count ?? 0} blocked/recalled excluded).
                              </p>
                            )}
                          {stockInfo &&
                            stockInfo.registered_in_inventory &&
                            stockInfo.has_billing_mapping === false && (
                              <p className="text-xs text-amber-800">
                                Billing mapping missing (Administration setup required before dispensing)
                              </p>
                            )}
                          {stockStoreConfigured === false && (
                            <p className="text-xs text-amber-800">Pharmacy store unavailable</p>
                          )}
                        </div>
                      </div>

                      {stockInfo && stockInfo.batches.length > 0 && (
                        <p className="text-xs text-muted">
                          FEFO batches:{" "}
                          {stockInfo.batches
                            .map(
                              (b) =>
                                `${b.batch_number || "No batch"} (${b.available_quantity}, exp ${b.expiry_date || "none"})`,
                            )
                            .join(" · ")}
                        </p>
                      )}

                      <p className="text-sm text-muted">{item.instructions || "No additional instructions."}</p>

                      {history?.dispenses
                        .filter((movement) => movement.prescription_item_id === item.id)
                        .map((movement) => {
                          const returnableMilli =
                            movement.remaining_returnable_quantity !== undefined
                              ? toMilliUnits(movement.remaining_returnable_quantity)
                              : Math.max(
                                  0,
                                  toMilliUnits(movement.quantity) - toMilliUnits(movement.returned_quantity),
                                );
                          const returnableMax = returnableMilli / 1000;
                          const returnableDefault = returnableMilli > 0 ? String(returnableMax) : "0";
                          const billing = movement.billing_status;

                          return (
                            <div className="space-y-2 rounded-lg border border-line p-3" key={movement.movement_id}>
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <p className="text-xs text-muted">
                                  Batch {movement.batch_number || "—"}
                                  {movement.expiry_date ? ` (exp ${movement.expiry_date})` : ""} · {movement.store_code ? `Store ${movement.store_code} · ` : ""}{movement.quantity} issued · Returned {movement.returned_quantity ?? "0.000"} · Returnable {formatQty3(returnableMilli)} · {movement.movement_number}
                                  {movement.performed_by_name ? ` · By ${movement.performed_by_name}` : ""}
                                  {movement.occurred_at ? ` · ${new Date(movement.occurred_at).toLocaleString()}` : ""}
                                </p>
                                {billing && (
                                  <span
                                    className={`text-xs ${
                                      billing.outbox_status === "failed" ||
                                      billing.outbox_status === "dead_letter" ||
                                      Boolean(billing.last_error_code)
                                        ? "font-semibold text-red-700"
                                        : "text-muted"
                                    }`}
                                  >
                                    Billing: {billing.charge_status ? `${billing.charge_status} (${billing.service_code ?? ""}${billing.net_amount ? ` ₹${billing.net_amount}` : ""})` : `outbox ${billing.outbox_status}`}
                                    {billing.last_error_code ? ` [${billing.last_error_code}]` : ""}
                                  </span>
                                )}
                              </div>

                              {movement.returns && movement.returns.length > 0 && (
                                <ul className="space-y-1 rounded bg-canvas p-2 text-xs text-muted">
                                  {movement.returns.map((ret) => (
                                    <li key={ret.return_id}>
                                      Return {ret.return_number}: {ret.quantity} ({ret.disposition}) — {ret.reason}
                                      {ret.returned_by_name ? ` · By ${ret.returned_by_name}` : ""}
                                      {ret.returned_at ? ` · ${new Date(ret.returned_at).toLocaleString()}` : ""}
                                    </li>
                                  ))}
                                </ul>
                              )}

                              <div className="flex flex-wrap items-end gap-2">
                                <label className="text-xs font-medium text-ink">
                                  Return quantity
                                  <input
                                    aria-label={`Return quantity for ${movement.movement_number}`}
                                    type="number"
                                    min="0.001"
                                    max={returnableMax}
                                    step="0.001"
                                    value={returnQuantities[movement.movement_id] ?? returnableDefault}
                                    onChange={(event) =>
                                      setReturnQuantities((current) => ({
                                        ...current,
                                        [movement.movement_id]: event.target.value,
                                      }))
                                    }
                                    className="mt-1 block w-32 rounded-lg border border-line bg-canvas px-2 py-1.5 text-ink"
                                    disabled={returningMovementId !== "" || returnableMilli <= 0}
                                  />
                                </label>
                                <label className="text-xs font-medium text-ink">
                                  Disposition
                                  <select
                                    aria-label={`Return disposition for ${movement.movement_number}`}
                                    className="mt-1 block rounded-lg border border-line bg-canvas px-2 py-1.5 text-ink"
                                    value={returnDispositions[movement.movement_id] ?? "quarantine"}
                                    onChange={(event) => {
                                      const value = event.target.value;
                                      if (value === "restock" || value === "quarantine" || value === "dispose") {
                                        setReturnDispositions((current) => ({
                                          ...current,
                                          [movement.movement_id]: value,
                                        }));
                                      }
                                    }}
                                    disabled={returningMovementId !== "" || returnableMilli <= 0}
                                  >
                                    <option value="quarantine">Quarantine</option>
                                    <option value="restock">Restock</option>
                                    <option value="dispose">Dispose</option>
                                  </select>
                                </label>
                                <label className="min-w-40 flex-1 text-xs font-medium text-ink">
                                  Return reason
                                  <input
                                    aria-label={`Return reason for ${movement.movement_number}`}
                                    value={returnReasons[movement.movement_id] ?? ""}
                                    onChange={(event) =>
                                      setReturnReasons((current) => ({
                                        ...current,
                                        [movement.movement_id]: event.target.value,
                                      }))
                                    }
                                    className="mt-1 block w-full rounded-lg border border-line bg-canvas px-2 py-1.5 text-ink"
                                    disabled={returningMovementId !== "" || returnableMilli <= 0}
                                  />
                                </label>
                                <Button
                                  type="button"
                                  variant="secondary"
                                  disabled={returningMovementId !== "" || returnableMilli <= 0}
                                  onClick={() =>
                                    void returnDispense(
                                      movement,
                                      returnQuantities[movement.movement_id] ?? returnableDefault,
                                      returnDispositions[movement.movement_id] ?? "quarantine",
                                    )
                                  }
                                >
                                  {returningMovementId === movement.movement_id
                                    ? "Recording return…"
                                    : returnableMilli <= 0
                                      ? "Fully returned"
                                      : "Record return"}
                                </Button>
                              </div>
                            </div>
                          );
                        })}

                      {nonDispensable ? (
                        <p className="text-sm text-amber-900">
                          {item.is_non_formulary || !item.medicine_id
                            ? "Non-formulary items cannot be issued through the hospital inventory workflow."
                            : "No authoritative total quantity was prescribed on this item (Total Quantity is empty), so it cannot be issued through the inventory workflow."}
                        </p>
                      ) : (
                        <div className="flex flex-wrap items-end gap-3">
                          <label className="text-sm font-medium text-ink">
                            Quantity to dispense
                            <input
                              aria-label={`Quantity for ${item.medicine_name_snapshot}`}
                              type="number"
                              min="0.001"
                              max={remaining}
                              step="0.001"
                              value={quantities[item.id] ?? defaultQtyValue}
                              onChange={(event) =>
                                setQuantities((current) => ({
                                  ...current,
                                  [item.id]: event.target.value,
                                }))
                              }
                              className="mt-1 block w-40 rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                              disabled={!history || historyFailed || remainingMilli <= 0 || expiredValidity || dispensingItemId !== ""}
                            />
                          </label>
                          <Button
                            type="button"
                            disabled={!history || historyFailed || remainingMilli <= 0 || expiredValidity || dispensingItemId !== ""}
                            onClick={() => void dispenseItem(selected, item.id)}
                          >
                            {dispensingItemId === item.id ? "Recording issue…" : "Confirm dispense"}
                          </Button>
                        </div>
                      )}
                    </section>
                  );
                })}
              </div>

              {history?.returns && history.returns.length > 0 && (
                <Card className="space-y-2 bg-canvas">
                  <h4 className="text-sm font-semibold text-ink">Prescription Return History</h4>
                  <ul className="space-y-1 text-xs text-muted">
                    {history.returns.map((ret) => (
                      <li key={ret.return_id}>
                        <strong>{ret.return_number}</strong> · {ret.item_name} (Batch {ret.batch_number || "—"}) · Qty {ret.quantity} · {ret.disposition} · against {ret.original_movement_number} — {ret.reason}
                        {ret.returned_by_name ? ` · By ${ret.returned_by_name}` : ""}
                        {ret.returned_at ? ` · ${new Date(ret.returned_at).toLocaleString()}` : ""}
                      </li>
                    ))}
                  </ul>
                </Card>
              )}

              <Button type="button" variant="secondary" onClick={() => setSelectedId("")}>
                Choose another prescription
              </Button>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
