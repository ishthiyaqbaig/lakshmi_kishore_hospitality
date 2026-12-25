import { useEffect, useMemo, useState } from "react";

import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  createRxIdempotencyKey,
  dispensePrescriptionItemApi,
  extractRxApiError,
  getPharmacyDispenseHistoryApi,
  listPrescriptionsApi,
  returnPharmacyDispenseApi,
  type PharmacyDispenseHistory,
} from "@/features/prescriptions/api";
import type { PrescriptionRecord } from "@/features/prescriptions/types";
import type { PreferredLanguage } from "@/features/patients/types";

export function PharmacyQueue({
  language,
  onOpenPrescriptions,
}: {
  language: PreferredLanguage;
  onOpenPrescriptions: () => void;
}) {
  const te = language === "te";
  const [search, setSearch] = useState("");
  const [rows, setRows] = useState<PrescriptionRecord[]>();
  const [failed, setFailed] = useState(false);
  const [selectedId, setSelectedId] = useState("");
  const [history, setHistory] = useState<PharmacyDispenseHistory>();
  const [historyFailed, setHistoryFailed] = useState(false);
  const [quantities, setQuantities] = useState<Record<string, string>>({});
  const [dispensingItemId, setDispensingItemId] = useState("");
  const [actionError, setActionError] = useState("");
  const [actionMessage, setActionMessage] = useState("");
  const [returnQuantities, setReturnQuantities] = useState<Record<string, string>>({});
  const [returnReasons, setReturnReasons] = useState<Record<string, string>>({});
  const [returnDispositions, setReturnDispositions] = useState<Record<string, "restock" | "quarantine" | "dispose">>({});
  const [returningMovementId, setReturningMovementId] = useState("");

  useEffect(() => {
    let active = true;
    listPrescriptionsApi({ status: "finalized", page_size: "50" })
      .then((result) => { if (active) setRows(result.items); })
      .catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    setHistory(undefined);
    setHistoryFailed(false);
    setActionError("");
    setActionMessage("");
    if (!selectedId) return () => { active = false; };
    getPharmacyDispenseHistoryApi(selectedId)
      .then((result) => { if (active) setHistory(result); })
      .catch(() => { if (active) setHistoryFailed(true); });
    return () => { active = false; };
  }, [selectedId]);

  const filtered = useMemo(() => (rows ?? []).filter((rx) => {
    const term = search.trim().toLowerCase();
    return !term || [rx.prescription_number, rx.patient_name, rx.patient_uhid].some((value) => value.toLowerCase().includes(term));
  }), [rows, search]);
  const selected = rows?.find((rx) => rx.id === selectedId) ?? null;

  const dispensedForItem = (itemId: string) => (history?.dispenses ?? [])
    .filter((dispense) => dispense.prescription_item_id === itemId)
    .reduce((total, dispense) => total + Number(dispense.quantity), 0);

  const dispenseItem = async (prescription: PrescriptionRecord, itemId: string) => {
    const quantity = quantities[itemId] ?? prescription.items.find((item) => item.id === itemId)?.quantity ?? "";
    if (!quantity || Number(quantity) <= 0) {
      setActionError("Enter a quantity greater than zero.");
      return;
    }
    setDispensingItemId(itemId);
    setActionError("");
    setActionMessage("");
    try {
      const result = await dispensePrescriptionItemApi(
        prescription.id,
        itemId,
        quantity,
        createRxIdempotencyKey("pharmacy-dispense"),
      );
      const dispensed = Number(result.dispensed_quantity);
      const backorder = Number(result.backorder_quantity);
      setActionMessage(
        dispensed > 0
          ? `Dispensed ${result.dispensed_quantity}. ${backorder > 0 ? `${result.backorder_quantity} remains on backorder. ` : ""}Inventory movements and the billing handoff were recorded by the backend.`
          : `No stock was issued. ${result.backorder_quantity} remains on backorder.`,
      );
      const [nextHistory, nextQueue] = await Promise.all([
        getPharmacyDispenseHistoryApi(prescription.id),
        listPrescriptionsApi({ status: "finalized", page_size: "50" }),
      ]);
      setHistory(nextHistory);
      setRows(nextQueue.items);
    } catch (error) {
      setActionError(extractRxApiError(error, "Dispensing could not be completed."));
    } finally {
      setDispensingItemId("");
    }
  };

  const returnDispense = async (movementId: string, quantity: string, disposition: "restock" | "quarantine" | "dispose") => {
    const reason = returnReasons[movementId]?.trim() ?? "";
    if (!quantity || Number(quantity) <= 0 || !reason) {
      setActionError("Enter a positive return quantity and a reason.");
      return;
    }
    setReturningMovementId(movementId);
    setActionError("");
    setActionMessage("");
    try {
      const result = await returnPharmacyDispenseApi(movementId, { quantity, disposition, reason }, createRxIdempotencyKey("pharmacy-return"));
      setActionMessage(`Recorded ${quantity} returned (${result.return_number}) with ${result.disposition} disposition. Inventory and audit records were updated by the backend.`);
      if (selectedId) setHistory(await getPharmacyDispenseHistoryApi(selectedId));
    } catch (error) {
      setActionError(extractRxApiError(error, "The pharmacy return could not be completed."));
    } finally {
      setReturningMovementId("");
    }
  };

  if (failed) return <ErrorState message="Could not load prescriptions for the pharmacy queue." />;
  if (!rows) return <LoadingState message="Loading pharmacy prescriptions..." />;

  return <div className="space-y-5">
    <Card className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold text-ink">{te ? "ఫార్మసీ డిస్పెన్సింగ్" : "Pharmacy dispensing"}</h2>
          <p className="text-sm text-muted">{te ? "ఫైనలైజ్ చేసిన ప్రిస్క్రిప్షన్‌ను ఎంచుకుని, జారీ చేయాల్సిన పరిమాణాన్ని నమోదు చేయండి." : "Select a finalized prescription and enter the amount to dispense from approved FEFO stock."}</p>
        </div>
        <Button type="button" variant="secondary" onClick={onOpenPrescriptions}>{te ? "ప్రిస్క్రిప్షన్లు" : "View prescriptions"}</Button>
      </div>
      <p className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950" role="note">
        The backend validates prescription scope, available pharmacy stock, payer context and medicine billing mapping. A successful issue is audited and creates the configured billing handoff; failed prerequisites remain visible as errors.
      </p>
    </Card>

    {actionError && <p role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-900">{actionError}</p>}
    {actionMessage && <p role="status" className="rounded-lg border border-emerald-300 bg-emerald-50 p-3 text-sm text-emerald-900">{actionMessage}</p>}

    <Card className="space-y-3">
      <label className="block text-sm font-medium text-ink">
        {te ? "రోగి లేదా ప్రిస్క్రిప్షన్ కోసం వెతకండి" : "Search patient, hospital ID or prescription"}
        <input value={search} onChange={(event) => setSearch(event.target.value)} className="mt-1 block w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink" placeholder="Name, hospital ID or prescription number" />
      </label>
      {filtered.length === 0 ? <EmptyState title="No eligible prescriptions" description="There are no finalized prescriptions matching this search." /> : <div className="grid grid-cols-1 gap-3 md:grid-cols-2">{filtered.map((rx) => <button key={rx.id} type="button" onClick={() => setSelectedId(rx.id)} aria-pressed={selectedId === rx.id} className={`rounded-xl border p-4 text-left transition ${selectedId === rx.id ? "border-primary bg-primary/5" : "border-line bg-canvas hover:border-primary"}`}><p className="font-mono text-sm font-semibold text-ink">{rx.prescription_number}</p><p className="mt-1 font-medium text-ink">{rx.patient_name}</p><p className="text-sm text-muted">{rx.patient_uhid} · {rx.items.length} medicine{rx.items.length === 1 ? "" : "s"}</p></button>)}</div>}
    </Card>

    {selected && <Card className="space-y-4 border-primary/40" aria-label="Selected prescription for dispensing">
      <div>
        <p className="text-sm font-semibold text-primary">Authorized pharmacy worklist</p>
        <h3 className="text-lg font-bold text-ink">{selected.patient_name} · {selected.patient_uhid}</h3>
        <p className="text-sm text-muted">{selected.prescription_number} · {selected.items.length} medicine{selected.items.length === 1 ? "" : "s"}</p>
      </div>
      {historyFailed && <p role="alert" className="text-sm text-red-800">Dispense history could not be confirmed. Refresh this prescription before recording another issue.</p>}
      {!history && !historyFailed && <p role="status" className="text-sm text-muted">Loading inventory issue history...</p>}
      <div className="space-y-3">{selected.items.map((item) => {
        const prescribed = Number(item.quantity ?? 0);
        const alreadyDispensed = dispensedForItem(item.id);
        const remaining = Math.max(0, prescribed - alreadyDispensed);
        const nonDispensable = item.is_non_formulary || !item.medicine_id || prescribed <= 0;
        return <section key={item.id} className="space-y-3 rounded-xl border border-line p-4" aria-label={`${item.medicine_name_snapshot} dispense item`}>
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div><h4 className="font-semibold text-ink">{item.medicine_name_snapshot}</h4><p className="text-sm text-muted">{item.strength_snapshot} · {item.dosage_form_snapshot} · {item.frequency} · {item.duration} {item.duration_unit}</p></div>
            <p className="text-sm text-muted">Prescribed {item.quantity ?? "—"} · Issued {alreadyDispensed.toFixed(3)} · Remaining {remaining.toFixed(3)}</p>
          </div>
          <p className="text-sm text-muted">{item.instructions || "No additional instructions."}</p>
          {history?.dispenses.filter((movement) => movement.prescription_item_id === item.id).map((movement) => <div className="space-y-2 rounded-lg border border-line p-3" key={movement.movement_id}>
            <p className="text-xs text-muted">Batch {movement.batch_number} · {movement.quantity} issued · {movement.movement_number}</p>
            <div className="flex flex-wrap items-end gap-2">
              <label className="text-xs font-medium text-ink">Return quantity<input aria-label={`Return quantity for ${movement.movement_number}`} type="number" min="0.001" max={movement.quantity} step="0.001" value={returnQuantities[movement.movement_id] ?? movement.quantity} onChange={(event) => setReturnQuantities((current) => ({ ...current, [movement.movement_id]: event.target.value }))} className="mt-1 block w-32 rounded-lg border border-line bg-canvas px-2 py-1.5 text-ink" disabled={returningMovementId !== ""} /></label>
              <label className="text-xs font-medium text-ink">Disposition<select aria-label={`Return disposition for ${movement.movement_number}`} className="mt-1 block rounded-lg border border-line bg-canvas px-2 py-1.5 text-ink" value={returnDispositions[movement.movement_id] ?? "quarantine"} onChange={(event) => { const value = event.target.value; if (value === "restock" || value === "quarantine" || value === "dispose") setReturnDispositions((current) => ({ ...current, [movement.movement_id]: value })); }} disabled={returningMovementId !== ""}><option value="quarantine">Quarantine</option><option value="restock">Restock</option><option value="dispose">Dispose</option></select></label>
              <label className="min-w-40 flex-1 text-xs font-medium text-ink">Return reason<input aria-label={`Return reason for ${movement.movement_number}`} value={returnReasons[movement.movement_id] ?? ""} onChange={(event) => setReturnReasons((current) => ({ ...current, [movement.movement_id]: event.target.value }))} className="mt-1 block w-full rounded-lg border border-line bg-canvas px-2 py-1.5 text-ink" disabled={returningMovementId !== ""} /></label>
              <Button type="button" variant="secondary" disabled={returningMovementId !== ""} onClick={() => void returnDispense(movement.movement_id, returnQuantities[movement.movement_id] ?? movement.quantity, returnDispositions[movement.movement_id] ?? "quarantine")}>{returningMovementId === movement.movement_id ? "Recording return…" : "Record return"}</Button>
            </div>
          </div>)}
          {nonDispensable ? <p className="text-sm text-amber-900">This item has no eligible formulary quantity and cannot be issued through the inventory workflow.</p> : <div className="flex flex-wrap items-end gap-3">
            <label className="text-sm font-medium text-ink">Quantity to dispense<input aria-label={`Quantity for ${item.medicine_name_snapshot}`} type="number" min="0.001" max={remaining} step="0.001" value={quantities[item.id] ?? (remaining > 0 ? remaining.toString() : "")} onChange={(event) => setQuantities((current) => ({ ...current, [item.id]: event.target.value }))} className="mt-1 block w-40 rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink" disabled={!history || historyFailed || remaining <= 0 || dispensingItemId !== ""} /></label>
            <Button type="button" disabled={!history || historyFailed || remaining <= 0 || dispensingItemId !== ""} onClick={() => void dispenseItem(selected, item.id)}>{dispensingItemId === item.id ? "Recording issue…" : "Confirm dispense"}</Button>
          </div>}
        </section>;
      })}</div>
      <Button type="button" variant="secondary" onClick={() => setSelectedId("")}>Choose another prescription</Button>
    </Card>}
  </div>;
}
