import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";

import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { FormField } from "@/components/shared/FormControls";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { PreferredLanguage } from "@/features/patients/types";
import { cancelLabOrder, createLabOrder, listLabOrders, listLabTestPackages, listLabTests } from "./api";
import type { LabOrder, LabPriority, LabTest, LabTestPackage } from "./types";

function getError(error: unknown) {
  if (error && typeof error === "object" && "error" in error) {
    return (error as { error?: { message?: string } }).error?.message || "Unable to complete the request.";
  }
  return error instanceof Error ? error.message : "Unable to complete the request.";
}

export function DoctorLabOrderPanel({
  patientId,
  encounterId,
  orderingDepartmentId,
  language,
  disabled = false,
}: {
  patientId: string;
  encounterId: string;
  orderingDepartmentId: string;
  language: PreferredLanguage;
  disabled?: boolean;
}) {
  const te = language === "te";
  const [tests, setTests] = useState<LabTest[]>([]);
  const [packages, setPackages] = useState<LabTestPackage[]>([]);
  const [encounterOrders, setEncounterOrders] = useState<LabOrder[]>([]);
  const [cancellingOrderId, setCancellingOrderId] = useState<string | null>(null);
  const [cancelReason, setCancelReason] = useState("");
  const [selectedPackages, setSelectedPackages] = useState<string[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [priority, setPriority] = useState<LabPriority>("routine");
  const [notes, setNotes] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const idempotencyKeyRef = useRef<string | null>(null);

  const loadTests = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [testRows, packageRows, orderRows] = await Promise.all([
        listLabTests(),
        listLabTestPackages(),
        listLabOrders("", encounterId),
      ]);
      setTests(testRows);
      setPackages(packageRows.filter((pkg) => pkg.is_active));
      setEncounterOrders(orderRows.filter((order) => !order.encounter || order.encounter === encounterId));
    } catch (loadError) {
      setError(getError(loadError));
    } finally {
      setLoading(false);
    }
  }, [encounterId]);

  useEffect(() => { void loadTests(); }, [loadTests]);
  useEffect(() => { idempotencyKeyRef.current = null; }, [patientId, encounterId, orderingDepartmentId, selected, selectedPackages, priority, notes]);

  function toggleTest(id: string) {
    setSelected((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id]);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (selected.length === 0 && selectedPackages.length === 0) {
      setError(te ? "కనీసం ఒక పరీక్ష లేదా ప్యాకేజీని ఎంచుకోండి." : "Select at least one investigation or package.");
      return;
    }
    setSaving(true);
    setError("");
    setSuccess("");
    try {
      const idempotencyKey = idempotencyKeyRef.current ?? crypto.randomUUID();
      idempotencyKeyRef.current = idempotencyKey;
      const order = await createLabOrder({
        patient_id: patientId,
        encounter_id: encounterId,
        ordering_department_id: orderingDepartmentId,
        test_ids: selected,
        package_ids: selectedPackages,
        priority,
        clinical_notes: notes,
      }, idempotencyKey);
      idempotencyKeyRef.current = null;
      setSuccess(`${te ? "ల్యాబ్ ఆర్డర్ సృష్టించబడింది" : "Laboratory order created"}: ${order.order_number}`);
      setSelected([]);
      setSelectedPackages([]);
      setNotes("");
      setEncounterOrders((prev) => [order, ...prev.filter((row) => row.id !== order.id)]);
    } catch (submitError) {
      setError(getError(submitError));
    } finally {
      setSaving(false);
    }
  }

  async function confirmCancelOrder(orderId: string) {
    if (!cancelReason.trim()) {
      setError(te ? "రద్దు కారణం తప్పనిసరి." : "Cancellation reason is required.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const updated = await cancelLabOrder(orderId, cancelReason.trim());
      setEncounterOrders((prev) => prev.map((row) => (row.id === orderId ? updated : row)));
      setCancellingOrderId(null);
      setCancelReason("");
      setSuccess(`${te ? "ల్యాబ్ ఆర్డర్ రద్దు చేయబడింది" : "Laboratory order cancelled"}: ${updated.order_number}`);
    } catch (cancelError) {
      setError(getError(cancelError));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card className="space-y-4" aria-label={te ? "ప్రయోగశాల పరీక్షల ఆర్డర్" : "Laboratory investigation order"}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-base font-semibold">{te ? "ప్రయోగశాల పరీక్షలు" : "Laboratory investigations"}</h3>
          <p className="text-xs text-muted">{te ? "ప్రస్తుత OPD రోగి మరియు ఎన్‌కౌంటర్‌కు అనుసంధానించబడుతుంది." : "Orders are linked to this patient and active OPD encounter."}</p>
        </div>
        <span className="rounded-full border border-line px-2 py-1 text-xs text-muted">FR-LAB</span>
      </div>
      {error && <ErrorState message={error} onRetry={() => void loadTests()} />}
      {success && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-900">{success}</p>}
      {loading ? <LoadingState message={te ? "పరీక్షల జాబితా లోడ్ అవుతోంది..." : "Loading available investigations..."} /> : tests.length === 0 ? <EmptyState title={te ? "పరీక్షలు అందుబాటులో లేవు" : "No tests configured"} description={te ? "ఆసుపత్రి ల్యాబ్ కేటలాగ్‌ను కాన్ఫిగర్ చేయాలి." : "The hospital must configure the laboratory test catalogue first."} /> : (
        <form onSubmit={(event) => void submit(event)} className="space-y-3">
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {tests.filter((test) => test.is_active).map((test) => (
              <label key={test.id} className="flex cursor-pointer items-start gap-2 rounded-lg border border-line bg-canvas p-3 text-sm">
                <input type="checkbox" checked={selected.includes(test.id)} onChange={() => toggleTest(test.id)} disabled={disabled || saving} className="mt-1" />
                <span><span className="block font-semibold">{test.test_name}</span><span className="block text-xs text-muted">{test.test_code} · {test.sample_type}</span></span>
              </label>
            ))}
          </div>
          {packages.length > 0 && <FormField id="doctor-lab-packages" label={te ? "పరీక్షల ప్యాకేజీలు" : "Investigation packages"}><select id="doctor-lab-packages" multiple value={selectedPackages} onChange={(event) => setSelectedPackages(Array.from(event.target.selectedOptions, (option) => option.value))} disabled={disabled || saving} className="min-h-24 w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm">{packages.map((pkg) => <option key={pkg.id} value={pkg.id}>{pkg.package_code} — {pkg.package_name}</option>)}</select></FormField>}
          <div className="grid gap-3 sm:grid-cols-2">
            <FormField id="doctor-lab-priority" label={te ? "ప్రాధాన్యత" : "Priority"}>
              <select id="doctor-lab-priority" value={priority} onChange={(event) => setPriority(event.target.value as LabPriority)} disabled={disabled || saving} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm">
                <option value="routine">Routine</option><option value="urgent">Urgent</option><option value="stat">STAT</option>
              </select>
            </FormField>
            <FormField id="doctor-lab-notes" label={te ? "క్లినికల్ గమనికలు" : "Clinical notes"}>
              <input id="doctor-lab-notes" value={notes} onChange={(event) => setNotes(event.target.value)} disabled={disabled || saving} maxLength={4000} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" />
            </FormField>
          </div>
          <div className="flex items-center justify-between gap-3">
            <span className="text-xs text-muted">{selected.length + selectedPackages.length} {te ? "పరీక్షలు / ప్యాకేజీలు ఎంచుకున్నారు" : "investigation(s) / package(s) selected"}</span>
            <Button type="submit" disabled={disabled || saving || (selected.length === 0 && selectedPackages.length === 0)}>{saving ? (te ? "సమర్పిస్తోంది..." : "Submitting...") : (te ? "ల్యాబ్ ఆర్డర్ చేయండి" : "Place laboratory order")}</Button>
          </div>
          {disabled && <p className="text-xs text-muted">{te ? "పూర్తయిన ఎన్‌కౌంటర్‌కు కొత్త పరీక్షలు ఆర్డర్ చేయలేరు." : "New investigations cannot be ordered on a completed encounter."}</p>}
        </form>
      )}
      {encounterOrders.length > 0 && (
        <div className="space-y-2 border-t border-line pt-3">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-muted">
            {te ? "ఈ ఎన్‌కౌంటర్ ల్యాబ్ ఆర్డర్లు" : "Encounter laboratory orders"}
          </h4>
          {encounterOrders.map((order) => (
            <div key={order.id} className="space-y-2 rounded-lg border border-line bg-canvas p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-mono font-semibold">{order.order_number}</span>
                  <span className="ml-2 text-xs text-muted">
                    {order.items.map((item) => `${item.test_name_snapshot} (${item.status})`).join(", ")}
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge label={order.priority.toUpperCase()} tone={order.priority === "stat" ? "error" : "neutral"} />
                  <StatusBadge label={order.status} tone={order.status === "cancelled" ? "error" : order.status === "released" ? "ok" : "warn"} />
                  {!disabled && order.status === "ordered" && (
                    <Button type="button" variant="secondary" disabled={saving} onClick={() => { setCancellingOrderId(order.id); setCancelReason(""); }}>
                      {te ? "రద్దు చేయండి" : "Cancel order"}
                    </Button>
                  )}
                </div>
              </div>
              {cancellingOrderId === order.id && (
                <div className="flex flex-wrap items-end gap-2 border-t border-line pt-2">
                  <FormField id={`cancel-order-${order.id}`} label={te ? "రద్దు కారణం" : "Cancellation reason"} required>
                    <input
                      id={`cancel-order-${order.id}`}
                      value={cancelReason}
                      onChange={(e) => setCancelReason(e.target.value)}
                      className="w-full rounded-lg border border-line bg-surface px-3 py-1.5 text-sm"
                    />
                  </FormField>
                  <Button type="button" variant="danger" disabled={saving || !cancelReason.trim()} onClick={() => void confirmCancelOrder(order.id)}>
                    {te ? "నిర్ధారించండి" : "Confirm cancel"}
                  </Button>
                  <Button type="button" variant="secondary" onClick={() => setCancellingOrderId(null)}>
                    {te ? "వెనుకకు" : "Close"}
                  </Button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
