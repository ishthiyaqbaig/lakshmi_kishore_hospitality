import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Calendar, Download, FileText, Paperclip, RefreshCw, Search, ShieldAlert } from "lucide-react";

import { DataTable } from "@/components/shared/DataTable";
import { FormField, SearchInput } from "@/components/shared/FormControls";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { triggerBlobDownload } from "@/features/payments/paymentUtils";

import {
  amendRadiologyReport,
  approveRadiologyReport,
  cancelRadiologyOrder,
  completeRadiologyOrder,
  createRadiologyModality,
  createRadiologyProcedure,
  createRadiologyReport,
  downloadRadiologyAttachment,
  downloadRadiologyReportPdf,
  getRadiologyOrderHistory,
  listRadiologyModalities,
  listRadiologyOrderAttachments,
  listRadiologyOrders,
  listRadiologyProcedures,
  listRadiologyReports,
  prepareRadiologyOrder,
  radErrorText,
  releaseRadiologyReport,
  scheduleRadiologyOrder,
  startRadiologyOrder,
  updateRadiologyProcedure,
  updateRadiologyReportDraft,
  uploadRadiologyOrderAttachment,
} from "./api";
import type {
  ImagingAttachment,
  ImagingModality,
  ImagingOrder,
  ImagingOrderEvent,
  ImagingProcedure,
  ImagingReport,
} from "./types";

function orderTone(status: string): "ok" | "warn" | "error" | "neutral" {
  if (["released", "approved", "completed"].includes(status)) return "ok";
  if (status === "cancelled") return "error";
  if (["ordered", "scheduled", "prepared", "in_progress", "reported"].includes(status)) return "warn";
  return "neutral";
}

export function RadiologyWorkspace({ activeTab }: { activeTab: string }) {
  const [modalities, setModalities] = useState<ImagingModality[]>([]);
  const [procedures, setProcedures] = useState<ImagingProcedure[]>([]);
  const [orders, setOrders] = useState<ImagingOrder[] | null>(null);
  const [reports, setReports] = useState<ImagingReport[]>([]);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [priorityFilter, setPriorityFilter] = useState("");
  const [selectedOrderId, setSelectedOrderId] = useState("");
  const [orderHistory, setOrderHistory] = useState<ImagingOrderEvent[]>([]);
  const [attachments, setAttachments] = useState<ImagingAttachment[]>([]);
  const [reportFile, setReportFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Catalogue management forms
  const [modalityForm, setModalityForm] = useState({ code: "", name: "" });
  const [procForm, setProcForm] = useState({
    modality: "",
    service: "",
    code: "",
    name: "",
    description: "",
    preparation_instructions: "",
    duration_minutes: "30",
  });
  const [editingProcId, setEditingProcId] = useState<string | null>(null);

  // Schedule & preparation & cancellation forms
  const [scheduleAt, setScheduleAt] = useState("");
  const [scheduleReason, setScheduleReason] = useState("");
  const [prepStatus, setPrepStatus] = useState<"pending" | "complete" | "not_required">("complete");
  const [prepNotes, setPrepNotes] = useState("");
  const [cancelReason, setCancelReason] = useState("");

  // Report drafting / editing / amending
  const [draftForm, setDraftForm] = useState({
    technique: "",
    findings: "",
    impression: "",
    recommendations: "",
  });
  const [editingReportId, setEditingReportId] = useState<string | null>(null);
  const [amendingReportId, setAmendingReportId] = useState<string | null>(null);
  const [amendReason, setAmendReason] = useState("");

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [orderPage, reportPage, modRows, procRows] = await Promise.all([
        listRadiologyOrders({ search, status: statusFilter, priority: priorityFilter }),
        listRadiologyReports({ search }),
        listRadiologyModalities().catch(() => []),
        listRadiologyProcedures().catch(() => []),
      ]);
      setOrders(orderPage.items);
      setReports(reportPage.items);
      setModalities(modRows);
      setProcedures(procRows);
    } catch (loadErr) {
      setError(radErrorText(loadErr, "Unable to load radiology worklist."));
    } finally {
      setLoading(false);
    }
  }, [priorityFilter, search, statusFilter]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const effectiveSelectedOrderId =
    orders && orders.some((o) => o.id === selectedOrderId)
      ? selectedOrderId
      : (orders?.[0]?.id ?? "");

  const selectedOrder = orders?.find((o) => o.id === effectiveSelectedOrderId) ?? null;

  const loadSelectedDetails = useCallback(async (orderId: string) => {
    if (!orderId) {
      setOrderHistory([]);
      setAttachments([]);
      return;
    }
    const [histRes, attRes] = await Promise.allSettled([
      getRadiologyOrderHistory(orderId),
      listRadiologyOrderAttachments(orderId),
    ]);
    setOrderHistory(histRes.status === "fulfilled" ? histRes.value : []);
    setAttachments(attRes.status === "fulfilled" ? attRes.value : []);
  }, []);

  useEffect(() => {
    if (effectiveSelectedOrderId) {
      void loadSelectedDetails(effectiveSelectedOrderId);
    }
  }, [effectiveSelectedOrderId, loadSelectedDetails]);

  const runAction = useCallback(
    async (action: () => Promise<void>, successMessage: string) => {
      setError("");
      setNotice("");
      try {
        await action();
        setNotice(successMessage);
        await loadAll();
        if (effectiveSelectedOrderId) {
          await loadSelectedDetails(effectiveSelectedOrderId);
        }
      } catch (err) {
        setError(radErrorText(err));
      }
    },
    [effectiveSelectedOrderId, loadAll, loadSelectedDetails],
  );

  if (error && orders === null) {
    return <ErrorState title="Unable to load radiology worklist" message={error} onRetry={() => void loadAll()} />;
  }
  if (orders === null) {
    return <LoadingState message="Loading radiology worklist…" />;
  }

  async function handleSaveModality(event: FormEvent) {
    event.preventDefault();
    await runAction(async () => {
      await createRadiologyModality(modalityForm);
      setModalityForm({ code: "", name: "" });
    }, "Radiology modality created.");
  }

  async function handleSaveProcedure(event: FormEvent) {
    event.preventDefault();
    await runAction(async () => {
      if (editingProcId) {
        await updateRadiologyProcedure(editingProcId, {
          code: procForm.code,
          name: procForm.name,
          description: procForm.description,
          preparation_instructions: procForm.preparation_instructions,
          duration_minutes: procForm.duration_minutes ? Number(procForm.duration_minutes) : null,
        });
        setEditingProcId(null);
      } else {
        await createRadiologyProcedure({
          modality: procForm.modality,
          service: procForm.service,
          code: procForm.code,
          name: procForm.name,
          description: procForm.description,
          preparation_instructions: procForm.preparation_instructions,
          duration_minutes: procForm.duration_minutes ? Number(procForm.duration_minutes) : null,
          is_active: true,
        });
      }
      setProcForm({
        modality: "",
        service: "",
        code: "",
        name: "",
        description: "",
        preparation_instructions: "",
        duration_minutes: "30",
      });
    }, editingProcId ? "Procedure updated." : "Procedure created.");
  }

  async function handleScheduleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!selectedOrder || !scheduleAt) return;
    await runAction(async () => {
      await scheduleRadiologyOrder(selectedOrder.id, new Date(scheduleAt).toISOString(), scheduleReason);
      setScheduleReason("");
    }, `Imaging appointment scheduled for ${selectedOrder.order_number}.`);
  }

  async function handlePreparationSubmit(event: FormEvent) {
    event.preventDefault();
    if (!selectedOrder) return;
    await runAction(async () => {
      await prepareRadiologyOrder(selectedOrder.id, prepStatus, prepNotes);
      setPrepNotes("");
    }, `Preparation updated for ${selectedOrder.order_number}.`);
  }

  async function handleUploadAttachment(event: FormEvent) {
    event.preventDefault();
    if (!selectedOrder || !reportFile) return;
    const linkedReport = reports.find((r) => r.order === selectedOrder.id);
    await runAction(async () => {
      await uploadRadiologyOrderAttachment(selectedOrder.id, reportFile, linkedReport?.id);
      setReportFile(null);
    }, `${reportFile.name} uploaded and placed in security quarantine.`);
  }

  async function handleDraftSubmit(event: FormEvent) {
    event.preventDefault();
    if (amendingReportId) {
      await runAction(async () => {
        await amendRadiologyReport(amendingReportId, {
          ...draftForm,
          amendment_reason: amendReason,
        });
        setAmendingReportId(null);
        setAmendReason("");
        setDraftForm({ technique: "", findings: "", impression: "", recommendations: "" });
      }, "Amended report draft created (previous version superseded).");
      return;
    }
    if (editingReportId) {
      await runAction(async () => {
        await updateRadiologyReportDraft(editingReportId, draftForm);
        setEditingReportId(null);
        setDraftForm({ technique: "", findings: "", impression: "", recommendations: "" });
      }, "Draft report updated.");
      return;
    }
    if (!selectedOrder) return;
    await runAction(async () => {
      await createRadiologyReport({
        order_id: selectedOrder.id,
        ...draftForm,
      });
      setDraftForm({ technique: "", findings: "", impression: "", recommendations: "" });
    }, `Draft radiology report saved for ${selectedOrder.order_number}.`);
  }

  return (
    <div className="space-y-5">
      <section className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-line bg-surface p-5">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-muted">FR-RAD · Radiology Management</p>
          <h2 className="text-lg font-semibold text-ink">
            {activeTab === "Reports"
              ? "Radiology reports & attachments"
              : activeTab === "Schedule"
              ? "Imaging schedule & appointments"
              : activeTab === "Orders"
              ? "Radiology worklist & lifecycle"
              : "Radiology overview & service catalogue"}
          </h2>
        </div>
        <div className="flex items-center gap-2">
          <StatusBadge label="PACS: Not configured (gated)" tone="neutral" />
          <Button type="button" variant="secondary" disabled={loading} onClick={() => void loadAll()}>
            <RefreshCw className="mr-1.5 h-4 w-4" />
            Refresh
          </Button>
        </div>
      </section>

      {notice && <div role="status" className="rounded-lg border border-emerald-300 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-900">{notice}</div>}
      {error && <ErrorState message={error} onRetry={() => void loadAll()} />}

      <div className="flex flex-wrap items-center gap-3">
        <div className="flex flex-1 min-w-[220px] items-center gap-2">
          <Search className="h-4 w-4 text-muted" />
          <SearchInput value={search} onChange={setSearch} placeholder="Search order, UHID, procedure or report" />
        </div>
        <select aria-label="Filter order status" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm">
          <option value="">All statuses</option>
          {["ordered", "scheduled", "prepared", "in_progress", "completed", "reported", "approved", "released", "cancelled"].map((s) => (
            <option key={s} value={s}>{s.replaceAll("_", " ")}</option>
          ))}
        </select>
        <select aria-label="Filter priority" value={priorityFilter} onChange={(e) => setPriorityFilter(e.target.value)} className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm">
          <option value="">All priorities</option>
          <option value="routine">Routine</option>
          <option value="urgent">Urgent</option>
          <option value="stat">STAT</option>
        </select>
      </div>

      {activeTab === "Overview" && (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Card><div className="text-xs text-muted">Total orders</div><div className="text-2xl font-bold">{orders.length}</div></Card>
            <Card><div className="text-xs text-muted">Scheduled / In progress</div><div className="text-2xl font-bold">{orders.filter((o) => ["scheduled", "prepared", "in_progress"].includes(o.status)).length}</div></Card>
            <Card><div className="text-xs text-muted">Reports awaiting release</div><div className="text-2xl font-bold">{reports.filter((r) => r.status !== "released").length}</div></Card>
            <Card><div className="text-xs text-muted">Released reports</div><div className="text-2xl font-bold">{reports.filter((r) => r.status === "released").length}</div></Card>
          </div>

          <Card className="space-y-3">
            <h3 className="font-semibold">Radiology modalities &amp; service master</h3>
            <form onSubmit={(e) => void handleSaveModality(e)} className="grid gap-3 md:grid-cols-3">
              <FormField id="rad-mod-code" label="Modality code" required>
                <input id="rad-mod-code" value={modalityForm.code} onChange={(e) => setModalityForm((p) => ({ ...p, code: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />
              </FormField>
              <FormField id="rad-mod-name" label="Modality name" required>
                <input id="rad-mod-name" value={modalityForm.name} onChange={(e) => setModalityForm((p) => ({ ...p, name: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />
              </FormField>
              <div className="flex items-end"><Button type="submit">Add modality</Button></div>
            </form>

            <form onSubmit={(e) => void handleSaveProcedure(e)} className="grid gap-3 border-t border-line pt-3 md:grid-cols-3">
              {!editingProcId && (
                <>
                  <FormField id="rad-proc-mod" label="Modality" required>
                    <select id="rad-proc-mod" value={procForm.modality} onChange={(e) => setProcForm((p) => ({ ...p, modality: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required>
                      <option value="">Select modality</option>
                      {modalities.filter((m) => m.is_active).map((m) => <option key={m.id} value={m.id}>{m.code} — {m.name}</option>)}
                    </select>
                  </FormField>
                  <FormField id="rad-proc-svc" label="Billing service ID (UUID)" required>
                    <input id="rad-proc-svc" value={procForm.service} onChange={(e) => setProcForm((p) => ({ ...p, service: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />
                  </FormField>
                </>
              )}
              <FormField id="rad-proc-code" label="Procedure code" required>
                <input id="rad-proc-code" value={procForm.code} onChange={(e) => setProcForm((p) => ({ ...p, code: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />
              </FormField>
              <FormField id="rad-proc-name" label="Procedure name" required>
                <input id="rad-proc-name" value={procForm.name} onChange={(e) => setProcForm((p) => ({ ...p, name: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />
              </FormField>
              <FormField id="rad-proc-dur" label="Duration (minutes)">
                <input id="rad-proc-dur" type="number" min="1" value={procForm.duration_minutes} onChange={(e) => setProcForm((p) => ({ ...p, duration_minutes: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" />
              </FormField>
              <FormField id="rad-proc-prep" label="Preparation instructions">
                <input id="rad-proc-prep" value={procForm.preparation_instructions} onChange={(e) => setProcForm((p) => ({ ...p, preparation_instructions: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" />
              </FormField>
              <div className="md:col-span-3 flex gap-2">
                <Button type="submit">{editingProcId ? "Update procedure" : "Create procedure"}</Button>
                {editingProcId && <Button type="button" variant="secondary" onClick={() => setEditingProcId(null)}>Cancel edit</Button>}
              </div>
            </form>

            {procedures.length > 0 && (
              <DataTable
                columns={[
                  { key: "code", header: "Code", render: (row: ImagingProcedure) => <span className="font-mono font-semibold">{row.code}</span> },
                  {
                    key: "name",
                    header: "Procedure",
                    render: (row: ImagingProcedure) => (
                      <div>
                        <div className="font-medium">{row.name}</div>
                        <div className="text-xs text-muted">
                          {row.modality_name} · {row.service_code}
                          {row.tariff_options?.length ? ` · ${row.tariff_options.map((t) => `${t.payer_category}: ₹${t.unit_price}`).join(" · ")}` : ""}
                        </div>
                      </div>
                    ),
                  },
                  { key: "status", header: "Status", render: (row: ImagingProcedure) => <StatusBadge label={row.is_active ? "Active" : "Inactive"} tone={row.is_active ? "ok" : "neutral"} /> },
                  {
                    key: "actions",
                    header: "Action",
                    render: (row: ImagingProcedure) => (
                      <div className="flex gap-2">
                        <Button
                          type="button"
                          variant="secondary"
                          onClick={() => {
                            setEditingProcId(row.id);
                            setProcForm({
                              modality: row.modality,
                              service: row.service,
                              code: row.code,
                              name: row.name,
                              description: row.description,
                              preparation_instructions: row.preparation_instructions,
                              duration_minutes: row.duration_minutes ? String(row.duration_minutes) : "",
                            });
                          }}
                        >
                          Edit
                        </Button>
                        <Button
                          type="button"
                          variant="secondary"
                          onClick={() => void runAction(() => updateRadiologyProcedure(row.id, { is_active: !row.is_active }).then(() => undefined), "Procedure status updated.")}
                        >
                          {row.is_active ? "Deactivate" : "Activate"}
                        </Button>
                      </div>
                    ),
                  },
                ]}
                rows={procedures}
                rowKey={(row) => row.id}
              />
            )}
          </Card>
        </div>
      )}

      {activeTab === "Schedule" && (
        <div className="space-y-4">
          <Card className="space-y-3">
            <div className="flex items-center gap-2"><Calendar className="h-4 w-4 text-primary" /><h3 className="font-semibold">Schedule or reschedule imaging study</h3></div>
            <form onSubmit={(e) => void handleScheduleSubmit(e)} className="grid gap-3 md:grid-cols-3">
              <FormField id="rad-sched-order" label="Imaging order" required>
                <select id="rad-sched-order" value={effectiveSelectedOrderId} onChange={(e) => setSelectedOrderId(e.target.value)} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm">
                  {orders.filter((o) => ["ordered", "scheduled", "prepared"].includes(o.status)).map((o) => (
                    <option key={o.id} value={o.id}>{o.order_number} · {o.patient_name} · {o.procedure_name} ({o.status})</option>
                  ))}
                </select>
              </FormField>
              <FormField id="rad-sched-dt" label="Appointment date & time" required>
                <input id="rad-sched-dt" type="datetime-local" value={scheduleAt} onChange={(e) => setScheduleAt(e.target.value)} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />
              </FormField>
              <FormField id="rad-sched-reason" label="Scheduling / reschedule note">
                <input id="rad-sched-reason" value={scheduleReason} onChange={(e) => setScheduleReason(e.target.value)} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" />
              </FormField>
              <div className="md:col-span-3"><Button type="submit" disabled={!selectedOrder || !scheduleAt}>Save appointment slot</Button></div>
            </form>
          </Card>

          <Card className="space-y-2">
            <h3 className="font-semibold">Scheduled studies</h3>
            {orders.filter((o) => o.scheduled_for).length === 0 ? (
              <EmptyState title="No scheduled imaging appointments" description="Schedule ordered studies above to manage modality slots." />
            ) : (
              orders.filter((o) => o.scheduled_for).map((order) => (
                <div key={order.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line p-3 text-sm">
                  <div>
                    <span className="font-mono font-semibold">{order.order_number}</span> · {order.patient_name} ({order.patient_uhid}) · {order.procedure_name}
                    <div className="text-xs text-muted">Scheduled: {order.scheduled_for ? new Date(order.scheduled_for).toLocaleString() : "—"} · Modality: {order.modality_name}</div>
                  </div>
                  <StatusBadge label={order.status} tone={orderTone(order.status)} />
                </div>
              ))
            )}
          </Card>
        </div>
      )}

      {(activeTab === "Orders" || activeTab === "Overview") && (
        <div className="space-y-4">
          <Card className="space-y-3">
            <h3 className="font-semibold">Radiology worklist</h3>
            {orders.length === 0 ? (
              <EmptyState title="No imaging orders" description="New orders from authorized clinical workflows appear here." />
            ) : (
              <div className="space-y-2">
                {orders.map((order) => (
                  <div
                    key={order.id}
                    className={`rounded-lg border p-3 text-sm ${order.id === effectiveSelectedOrderId ? "border-primary bg-primary/5" : "border-line"}`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <button type="button" onClick={() => setSelectedOrderId(order.id)} className="text-left font-medium">
                        <span className="font-mono font-semibold">{order.order_number}</span> · {order.patient_name} ({order.patient_uhid}) · {order.procedure_name}
                      </button>
                      <div className="flex flex-wrap items-center gap-2">
                        <StatusBadge label={order.priority.toUpperCase()} tone={order.priority === "stat" ? "error" : "neutral"} />
                        <StatusBadge label={order.status} tone={orderTone(order.status)} />
                        {["scheduled", "prepared"].includes(order.status) && (
                          <Button type="button" variant="secondary" onClick={() => void runAction(() => startRadiologyOrder(order.id).then(() => undefined), `Started ${order.order_number}.`)}>
                            Start procedure
                          </Button>
                        )}
                        {order.status === "in_progress" && (
                          <Button type="button" onClick={() => void runAction(() => completeRadiologyOrder(order.id).then(() => undefined), `Completed ${order.order_number}.`)}>
                            Complete study
                          </Button>
                        )}
                      </div>
                    </div>
                    <p className="mt-1 text-xs text-muted">
                      Indication: {order.clinical_indication} · Prep ({order.preparation_status}): {order.preparation_instructions || "Standard"}
                      {order.scheduled_for ? ` · Scheduled: ${new Date(order.scheduled_for).toLocaleString()}` : ""}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </Card>

          {selectedOrder && activeTab === "Orders" && (
            <div className="grid gap-4 lg:grid-cols-2">
              <Card className="space-y-3">
                <h4 className="font-semibold">Patient preparation &amp; order controls ({selectedOrder.order_number})</h4>
                <form onSubmit={(e) => void handlePreparationSubmit(e)} className="space-y-2">
                  <FormField id="rad-prep-status" label="Preparation status">
                    <select id="rad-prep-status" value={prepStatus} onChange={(e) => setPrepStatus(e.target.value as "pending" | "complete" | "not_required")} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm">
                      <option value="pending">Pending</option>
                      <option value="complete">Complete</option>
                      <option value="not_required">Not required</option>
                    </select>
                  </FormField>
                  <FormField id="rad-prep-notes" label="Preparation notes">
                    <input id="rad-prep-notes" value={prepNotes} onChange={(e) => setPrepNotes(e.target.value)} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" />
                  </FormField>
                  <Button type="submit" disabled={!["scheduled", "ordered"].includes(selectedOrder.status)}>Record preparation</Button>
                </form>

                {["ordered", "scheduled", "prepared", "in_progress"].includes(selectedOrder.status) && (
                  <div className="space-y-2 border-t border-line pt-3">
                    <FormField id="rad-cancel-reason" label="Cancellation reason" required>
                      <input id="rad-cancel-reason" value={cancelReason} onChange={(e) => setCancelReason(e.target.value)} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" />
                    </FormField>
                    <Button type="button" variant="danger" disabled={!cancelReason.trim()} onClick={() => void runAction(async () => { await cancelRadiologyOrder(selectedOrder.id, cancelReason.trim()); setCancelReason(""); }, `Cancelled ${selectedOrder.order_number}.`)}>
                      Cancel order
                    </Button>
                  </div>
                )}
              </Card>

              <Card className="space-y-3">
                <h4 className="font-semibold">Audit timeline &amp; attachments</h4>
                {orderHistory.length > 0 ? (
                  <ol className="space-y-1.5 text-xs">
                    {orderHistory.map((ev) => (
                      <li key={ev.id} className="border-l-2 border-line pl-2.5">
                        <span className="font-semibold">{ev.to_status}</span> · {ev.actor_name} · {new Date(ev.occurred_at).toLocaleString()}
                        {ev.reason ? ` (${ev.reason})` : ""}
                      </li>
                    ))}
                  </ol>
                ) : (
                  <p className="text-xs text-muted">No lifecycle events recorded yet.</p>
                )}

                <div className="space-y-2 border-t border-line pt-3">
                  <div className="flex items-center gap-1.5 text-xs font-semibold"><Paperclip className="h-3.5 w-3.5" />Imaging attachments</div>
                  {attachments.map((att) => (
                    <div key={att.id} className="flex items-center justify-between gap-2 rounded border border-line px-2.5 py-1.5 text-xs">
                      <span>{att.original_filename} ({att.status})</span>
                      <Button type="button" variant="secondary" disabled={att.status !== "safe"} onClick={() => void runAction(async () => triggerBlobDownload(await downloadRadiologyAttachment(att.id), att.original_filename), "Attachment downloaded.")}>
                        Download
                      </Button>
                    </div>
                  ))}
                </div>
              </Card>
            </div>
          )}
        </div>
      )}

      {activeTab === "Reports" && (
        <div className="space-y-5">
          <Card className="space-y-4">
            <div className="flex items-center gap-2">
              <FileText className="h-4 w-4 text-primary" />
              <h3 className="font-semibold">
                {amendingReportId
                  ? "Amend released radiology report"
                  : editingReportId
                  ? "Edit draft radiology report"
                  : "Author radiology report draft"}
              </h3>
            </div>
            <form onSubmit={(e) => void handleDraftSubmit(e)} className="space-y-3">
              {!editingReportId && !amendingReportId && (
                <FormField id="rad-report-order" label="Completed imaging order" required>
                  <select id="rad-report-order" value={effectiveSelectedOrderId} onChange={(e) => setSelectedOrderId(e.target.value)} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm">
                    {orders.filter((o) => o.status === "completed").map((o) => (
                      <option key={o.id} value={o.id}>{o.order_number} — {o.patient_name} · {o.procedure_name}</option>
                    ))}
                  </select>
                </FormField>
              )}
              {amendingReportId && (
                <FormField id="rad-amend-reason" label="Amendment reason" required>
                  <input id="rad-amend-reason" value={amendReason} onChange={(e) => setAmendReason(e.target.value)} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />
                </FormField>
              )}
              <FormField id="rad-rep-tech" label="Technique">
                <input id="rad-rep-tech" value={draftForm.technique} onChange={(e) => setDraftForm((p) => ({ ...p, technique: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" />
              </FormField>
              <FormField id="rad-rep-findings" label="Findings" required>
                <textarea id="rad-rep-findings" rows={3} value={draftForm.findings} onChange={(e) => setDraftForm((p) => ({ ...p, findings: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />
              </FormField>
              <FormField id="rad-rep-impression" label="Impression" required>
                <textarea id="rad-rep-impression" rows={2} value={draftForm.impression} onChange={(e) => setDraftForm((p) => ({ ...p, impression: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" required />
              </FormField>
              <FormField id="rad-rep-recs" label="Recommendations">
                <input id="rad-rep-recs" value={draftForm.recommendations} onChange={(e) => setDraftForm((p) => ({ ...p, recommendations: e.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" />
              </FormField>
              <div className="flex gap-2">
                <Button type="submit" disabled={!draftForm.findings.trim() || !draftForm.impression.trim() || (!editingReportId && !amendingReportId && selectedOrder?.status !== "completed")}>
                  {amendingReportId ? "Submit amendment" : editingReportId ? "Save draft changes" : "Save draft report"}
                </Button>
                {(editingReportId || amendingReportId) && (
                  <Button type="button" variant="secondary" onClick={() => { setEditingReportId(null); setAmendingReportId(null); setAmendReason(""); setDraftForm({ technique: "", findings: "", impression: "", recommendations: "" }); }}>
                    Cancel
                  </Button>
                )}
              </div>
            </form>
          </Card>

          <Card className="space-y-3">
            <h3 className="font-semibold">Radiology reports &amp; version history</h3>
            {reports.length === 0 ? (
              <EmptyState title="No radiology reports" description="Draft, approved, and released radiology reports appear here." />
            ) : (
              <div className="space-y-3">
                {reports.map((report) => {
                  const currentVer = report.current_version_detail ?? report.versions[0] ?? null;
                  return (
                    <div key={report.id} className="space-y-2 rounded-lg border border-line p-3 text-sm">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <span className="font-mono font-semibold">{report.report_number}</span> · {report.procedure_name} ·{" "}
                          <span className="text-xs text-muted">{report.order_number} · {report.patient_uhid} · v{report.current_version}</span>
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          <StatusBadge label={report.status} tone={orderTone(report.status)} />
                          {report.status === "draft" && currentVer && (
                            <>
                              <Button
                                type="button"
                                variant="secondary"
                                onClick={() => {
                                  setEditingReportId(report.id);
                                  setAmendingReportId(null);
                                  setDraftForm({
                                    technique: currentVer.technique,
                                    findings: currentVer.findings,
                                    impression: currentVer.impression,
                                    recommendations: currentVer.recommendations,
                                  });
                                }}
                              >
                                Edit draft
                              </Button>
                              <Button type="button" onClick={() => void runAction(() => approveRadiologyReport(report.id).then(() => undefined), `Approved ${report.report_number}.`)}>
                                Approve report
                              </Button>
                            </>
                          )}
                          {report.status === "approved" && (
                            <Button type="button" onClick={() => void runAction(() => releaseRadiologyReport(report.id).then(() => undefined), `Released ${report.report_number}.`)}>
                              Release report
                            </Button>
                          )}
                          {report.status === "released" && currentVer && (
                            <Button
                              type="button"
                              variant="secondary"
                              onClick={() => {
                                setAmendingReportId(report.id);
                                setEditingReportId(null);
                                setAmendReason("");
                                setDraftForm({
                                  technique: currentVer.technique,
                                  findings: currentVer.findings,
                                  impression: currentVer.impression,
                                  recommendations: currentVer.recommendations,
                                });
                              }}
                            >
                              Amend report
                            </Button>
                          )}
                          <Button type="button" variant="secondary" onClick={() => void runAction(async () => triggerBlobDownload(await downloadRadiologyReportPdf(report.id), `${report.report_number}-v${report.current_version}.pdf`), "PDF downloaded.")}>
                            <Download className="mr-1 h-3.5 w-3.5" />
                            Download PDF
                          </Button>
                        </div>
                      </div>
                      {report.versions.length > 0 && (
                        <ul className="space-y-1 border-t border-line pt-2 text-xs text-muted">
                          {report.versions.map((ver) => (
                            <li key={ver.id} className="flex flex-wrap items-center justify-between gap-2">
                              <span>
                                <strong>v{ver.version}</strong> ({ver.status.toUpperCase()}) · {ver.authored_by_name} · {ver.impression}
                                {ver.amendment_reason ? ` · Reason: ${ver.amendment_reason}` : ""}
                              </span>
                              <Button type="button" variant="secondary" onClick={() => void runAction(async () => triggerBlobDownload(await downloadRadiologyReportPdf(report.id, ver.version), `${report.report_number}-v${ver.version}.pdf`), `Downloaded v${ver.version} PDF.`)}>
                                PDF v{ver.version}
                              </Button>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </Card>

          <Card className="space-y-3">
            <div className="flex items-center gap-2"><ShieldAlert className="h-4 w-4 text-primary" /><h3 className="font-semibold">Upload imaging attachment (quarantined)</h3></div>
            <form onSubmit={(e) => void handleUploadAttachment(e)} className="space-y-3">
              <FormField id="rad-att-order" label="Imaging order" required>
                <select id="rad-att-order" value={effectiveSelectedOrderId} onChange={(e) => { setSelectedOrderId(e.target.value); setReportFile(null); }} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm">
                  {orders.map((order) => (
                    <option key={order.id} value={order.id}>{order.order_number} — {order.patient_name} · {order.procedure_name}</option>
                  ))}
                </select>
              </FormField>
              <FormField id="rad-att-file" label="Upload report or image file" required>
                <input id="rad-att-file" type="file" accept="application/pdf,image/png,image/jpeg,image/webp" onChange={(e) => setReportFile(e.target.files?.[0] ?? null)} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" />
              </FormField>
              <p className="text-xs text-muted">Accepted: PDF, PNG, JPEG, WebP up to 10 MiB. Uploads are stored privately in quarantine pending security clearance.</p>
              <Button type="submit" disabled={!reportFile || !selectedOrder}>Upload attachment</Button>
            </form>
            {attachments.length > 0 && (
              <div className="space-y-1.5 border-t border-line pt-2 text-xs">
                {attachments.map((att) => (
                  <div key={att.id} className="flex items-center justify-between gap-2">
                    <span>{att.original_filename} · {att.byte_size} bytes · SHA256: {att.sha256.slice(0, 12)}… · <strong>{att.status}</strong></span>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
