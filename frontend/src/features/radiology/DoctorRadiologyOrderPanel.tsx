import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Download } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { triggerBlobDownload } from "@/features/payments/paymentUtils";

import {
  cancelRadiologyOrder,
  createRadiologyOrder,
  downloadRadiologyReportPdf,
  listRadiologyOrders,
  listRadiologyProcedures,
  listRadiologyReports,
  radErrorText,
} from "./api";
import type {
  ImagingOrder,
  ImagingPriority,
  ImagingProcedure,
  ImagingReport,
} from "./types";

export function DoctorRadiologyOrderPanel({
  patientId,
  encounterId,
  disabled,
}: {
  patientId: string;
  encounterId: string;
  disabled?: boolean;
}) {
  const [procedures, setProcedures] = useState<ImagingProcedure[] | null>(null);
  const [orders, setOrders] = useState<ImagingOrder[]>([]);
  const [reports, setReports] = useState<ImagingReport[]>([]);
  const [procedureId, setProcedureId] = useState("");
  const [indication, setIndication] = useState("");
  const [instructions, setInstructions] = useState("");
  const [priority, setPriority] = useState<ImagingPriority>("routine");
  const [cancellingOrderId, setCancellingOrderId] = useState<string | null>(null);
  const [cancelReason, setCancelReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const idempotencyKeyRef = useRef<string | null>(null);

  const loadData = useCallback(async () => {
    try {
      const reportsPromise = listRadiologyReports({ encounterId }).catch((reportErr: unknown) => {
        if (reportErr && typeof reportErr === "object" && "error" in reportErr) {
          const code = (reportErr as { error?: { code?: string } }).error?.code;
          if (
            code === "AUTH_PERMISSION_DENIED" ||
            code === "PERMISSION_DENIED" ||
            code === "FORBIDDEN" ||
            code === "permission_denied"
          ) {
            return { items: [], pagination: null };
          }
        }
        throw reportErr;
      });
      const [procRows, orderPage, reportPage] = await Promise.all([
        listRadiologyProcedures(),
        listRadiologyOrders({ encounterId }),
        reportsPromise,
      ]);
      setProcedures(procRows);
      setOrders(orderPage.items.filter((row) => row.encounter === encounterId));
      setReports(reportPage.items.filter((row) => row.encounter_id === encounterId));
    } catch (loadErr) {
      setError(radErrorText(loadErr, "Unable to load imaging procedures."));
      setProcedures([]);
    }
  }, [encounterId]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    idempotencyKeyRef.current = null;
  }, [patientId, encounterId, procedureId, priority, indication, instructions]);

  const selectedProcedure = procedures?.find((p) => p.id === procedureId) ?? null;

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    setNotice("");
    setSaving(true);
    try {
      const key = idempotencyKeyRef.current ?? crypto.randomUUID();
      idempotencyKeyRef.current = key;
      const created = await createRadiologyOrder({
        patient_id: patientId,
        encounter_id: encounterId,
        procedure_id: procedureId,
        priority,
        clinical_indication: indication,
        instructions,
        idempotency_key: key,
      });
      idempotencyKeyRef.current = null;
      setNotice(`Radiology order created: ${created.order_number}`);
      setOrders((prev) => [created, ...prev.filter((row) => row.id !== created.id)]);
      setProcedureId("");
      setIndication("");
      setInstructions("");
    } catch (submitErr) {
      setError(radErrorText(submitErr, "Unable to create imaging order."));
    } finally {
      setSaving(false);
    }
  }

  async function handleCancelOrder(orderId: string) {
    if (!cancelReason.trim()) {
      setError("Cancellation reason is required.");
      return;
    }
    setError("");
    setNotice("");
    setSaving(true);
    try {
      const updated = await cancelRadiologyOrder(orderId, cancelReason.trim());
      setOrders((prev) => prev.map((row) => (row.id === orderId ? updated : row)));
      setCancellingOrderId(null);
      setCancelReason("");
      setNotice(`Radiology order cancelled: ${updated.order_number}`);
    } catch (cancelErr) {
      setError(radErrorText(cancelErr, "Unable to cancel imaging order."));
    } finally {
      setSaving(false);
    }
  }

  async function handleDownloadPdf(report: ImagingReport) {
    setError("");
    try {
      const blob = await downloadRadiologyReportPdf(report.id);
      triggerBlobDownload(blob, `${report.report_number}.pdf`);
    } catch (dlErr) {
      setError(radErrorText(dlErr, "Unable to download radiology report PDF."));
    }
  }

  return (
    <Card className="space-y-4">
      <div>
        <h3 className="text-base font-semibold">Radiology investigation</h3>
        <p className="text-xs text-muted">Orders are linked to this patient and consultation.</p>
      </div>
      {error && <ErrorState message={error} />}
      {notice && <p role="status" className="text-sm text-emerald-700">{notice}</p>}
      {procedures === null ? (
        <LoadingState />
      ) : procedures.length === 0 ? (
        <EmptyState
          title="No imaging procedures"
          description="Radiology must configure active procedures first."
        />
      ) : (
        <form onSubmit={(e) => void submit(e)} className="space-y-3">
          <select
            aria-label="Imaging procedure"
            required
            value={procedureId}
            onChange={(e) => setProcedureId(e.target.value)}
            disabled={disabled || saving}
            className="w-full rounded-lg border border-line bg-canvas p-2 text-sm"
          >
            <option value="">Select imaging procedure</option>
            {procedures
              .filter((p) => p.is_active)
              .map((p) => (
                <option key={p.id} value={p.id}>
                  {p.modality_name} · {p.code} — {p.name}
                  {p.tariff_options?.length
                    ? ` (${p.tariff_options.map((t) => `${t.payer_category}: ₹${t.unit_price}`).join(", ")})`
                    : ""}
                </option>
              ))}
          </select>
          {selectedProcedure?.preparation_instructions && (
            <p className="rounded-lg border border-line bg-canvas px-3 py-2 text-xs text-muted">
              <strong>Preparation instructions:</strong> {selectedProcedure.preparation_instructions}
            </p>
          )}
          <select
            aria-label="Imaging priority"
            value={priority}
            onChange={(e) => setPriority(e.target.value as ImagingPriority)}
            disabled={disabled || saving}
            className="rounded-lg border border-line bg-canvas p-2 text-sm"
          >
            <option value="routine">Routine</option>
            <option value="urgent">Urgent</option>
            <option value="stat">STAT</option>
          </select>
          <input
            aria-label="Clinical indication"
            required
            value={indication}
            onChange={(e) => setIndication(e.target.value)}
            placeholder="Clinical indication"
            disabled={disabled || saving}
            className="w-full rounded-lg border border-line bg-canvas p-2 text-sm"
          />
          <input
            aria-label="Clinical instructions"
            value={instructions}
            onChange={(e) => setInstructions(e.target.value)}
            placeholder="Clinical instructions"
            disabled={disabled || saving}
            className="w-full rounded-lg border border-line bg-canvas p-2 text-sm"
          />
          <Button type="submit" disabled={disabled || saving || !procedureId || !indication.trim()}>
            {saving ? "Submitting..." : "Place imaging order"}
          </Button>
        </form>
      )}

      {orders.length > 0 && (
        <div className="space-y-2 border-t border-line pt-3">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-muted">
            Encounter imaging orders
          </h4>
          {orders.map((order) => (
            <div key={order.id} className="space-y-2 rounded-lg border border-line bg-canvas p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-mono font-semibold">{order.order_number}</span>{" "}
                  <span>{order.procedure_name}</span>
                  {order.scheduled_for && (
                    <span className="ml-2 text-xs text-muted">
                      Scheduled: {new Date(order.scheduled_for).toLocaleString()}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge label={order.priority.toUpperCase()} tone={order.priority === "stat" ? "error" : "neutral"} />
                  <StatusBadge label={order.status} tone={order.status === "cancelled" ? "error" : order.status === "released" ? "ok" : "warn"} />
                  {!disabled && ["ordered", "scheduled", "prepared", "in_progress"].includes(order.status) && (
                    <Button
                      type="button"
                      variant="secondary"
                      disabled={saving}
                      onClick={() => {
                        setCancellingOrderId(order.id);
                        setCancelReason("");
                      }}
                    >
                      Cancel order
                    </Button>
                  )}
                </div>
              </div>
              {order.preparation_instructions && (
                <p className="text-xs text-muted">
                  Prep ({order.preparation_status}): {order.preparation_instructions}
                </p>
              )}
              {cancellingOrderId === order.id && (
                <div className="flex flex-wrap items-end gap-2 border-t border-line pt-2">
                  <input
                    aria-label="Imaging cancellation reason"
                    value={cancelReason}
                    onChange={(e) => setCancelReason(e.target.value)}
                    placeholder="Cancellation reason"
                    className="flex-1 rounded-lg border border-line bg-surface px-3 py-1.5 text-sm"
                  />
                  <Button
                    type="button"
                    variant="danger"
                    disabled={saving || !cancelReason.trim()}
                    onClick={() => void handleCancelOrder(order.id)}
                  >
                    Confirm cancel
                  </Button>
                  <Button type="button" variant="secondary" onClick={() => setCancellingOrderId(null)}>
                    Close
                  </Button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {reports.length > 0 && (
        <div className="space-y-2 border-t border-line pt-3">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-muted">
            Released radiology reports
          </h4>
          {reports.map((report) => (
            <div key={report.id} className="space-y-1.5 rounded-lg border border-line bg-canvas p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-mono font-semibold">{report.report_number}</span> ·{" "}
                  <span>{report.procedure_name}</span>{" "}
                  <span className="text-xs text-muted">
                    ({report.order_number} · v{report.current_version_detail?.version ?? report.current_version})
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge label={report.status} tone="ok" />
                  <Button type="button" variant="secondary" onClick={() => void handleDownloadPdf(report)}>
                    <Download className="mr-1 h-3.5 w-3.5" />
                    Download PDF
                  </Button>
                </div>
              </div>
              {report.current_version_detail && (
                <p className="text-xs text-muted">
                  <strong>Impression:</strong> {report.current_version_detail.impression}
                </p>
              )}
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
