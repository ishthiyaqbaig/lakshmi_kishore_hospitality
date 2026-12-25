import { useCallback, useEffect, useMemo, useState } from "react";

import { DataTable } from "@/components/shared/DataTable";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";
import type { PreferredLanguage } from "@/features/patients/types";
import {
  procurementApi, rowsOf, type GoodsReceipt, type PurchaseOrder, type Quotation,
  type Requisition, type Supplier, type SupplierInvoice,
} from "./api";

type ResourceRow = Supplier | Requisition | Quotation | PurchaseOrder | GoodsReceipt | SupplierInvoice;
const RESOURCE_ENDPOINT: Record<string, string> = {
  Suppliers: "suppliers/", Requisitions: "requisitions/", Quotations: "quotations/",
  "Purchase orders": "orders/", "Goods receipts": "goods-receipts/", Invoices: "supplier-invoices/",
};
const CREATE_LABEL: Record<string, string> = {
  Suppliers: "Record supplier", Requisitions: "Create requisition", Quotations: "Record quotation",
  "Purchase orders": "Create draft order", "Goods receipts": "Record receipt", Invoices: "Record supplier invoice",
};
const EMPTY_PAYLOAD: Record<string, string> = {
  Suppliers: '{\n  "supplier_code": "SUP-001",\n  "name": "Supplier name"\n}',
  Requisitions: '{\n  "department_id": "<department UUID>",\n  "justification": "Operational need",\n  "lines": [{"description":"Item","quantity":"1.000","unit_of_measure":"each"}]\n}',
  Quotations: '{\n  "requisition_id": "<requisition UUID>",\n  "supplier_id": "<supplier UUID>",\n  "quotation_reference": "QUOTE-001",\n  "quoted_at": "2026-12-11T10:00:00Z",\n  "lines": [{"requisition_line_id":"<line UUID>","quantity":"1.000","unit_price":"0.00"}]\n}',
  "Purchase orders": '{\n  "supplier_id": "<supplier UUID>",\n  "requisition_id": "<requisition UUID>",\n  "lines": [{"requisition_line_id":"<line UUID>","description":"Item","quantity":"1.000","unit_of_measure":"each","unit_price":"0.00"}]\n}',
  "Goods receipts": '{\n  "purchase_order_id": "<order UUID>",\n  "received_at": "2026-12-11T10:00:00Z",\n  "lines": [{"purchase_order_line_id":"<line UUID>","quantity_received":"1.000"}]\n}',
  Invoices: '{\n  "purchase_order_id": "<order UUID>",\n  "invoice_number": "INV-001",\n  "invoice_date": "2026-12-11",\n  "submitted_amount": "0.00",\n  "lines": [{"purchase_order_line_id":"<line UUID>","invoiced_quantity":"1.000","unit_price":"0.00"}]\n}',
};

function errorMessage(error: unknown): string {
  if (typeof error === "object" && error && "error" in error) {
    const envelope = error as { error?: { message?: string } };
    return envelope.error?.message || "The procurement request could not be completed.";
  }
  return error instanceof Error ? error.message : "The procurement request could not be completed.";
}

export function ProcurementWorkspace({ activeTab, language = "en" }: { activeTab: string; language?: PreferredLanguage }) {
  const [rows, setRows] = useState<ResourceRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [payload, setPayload] = useState(EMPTY_PAYLOAD[activeTab] || "{}");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [targetId, setTargetId] = useState("");
  const [inspectionPayload, setInspectionPayload] = useState('{"lines":[{"receipt_line_id":"<receipt line UUID>","result":"passed"}]}');
  const [comparison, setComparison] = useState<unknown>(null);
  const [departmentId, setDepartmentId] = useState("");
  const [itemDescription, setItemDescription] = useState("");
  const [quantity, setQuantity] = useState("1");
  const [justification, setJustification] = useState("");
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [departments, setDepartments] = useState<{ id: string; name?: string; code?: string }[]>([]);
  const [catalogItems, setCatalogItems] = useState<{ id: string; item_name?: string; item_code?: string }[]>([]);
  const isTe = language === "te";

  const refresh = useCallback(async () => {
    const endpoint = RESOURCE_ENDPOINT[activeTab];
    if (!endpoint) { setRows([]); setLoading(false); return; }
    setLoading(true); setError("");
    try {
      const result = await apiRequest<ResourceRow[] | { data: ResourceRow[] }>(`/procurement/${endpoint}`);
      setRows(rowsOf(result.data));
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setLoading(false); }
  }, [activeTab]);

  useEffect(() => { void refresh(); setPayload(EMPTY_PAYLOAD[activeTab] || "{}"); setNotice(""); setComparison(null); }, [activeTab, refresh]);

  useEffect(() => {
    if (activeTab !== "Requisitions") return;
    let live = true;
    void Promise.all([
      apiRequest<{ id: string; name?: string; code?: string }[] | { data: { id: string; name?: string; code?: string }[] }>("/admin/departments/?page_size=100"),
      apiRequest<{ id: string; item_name?: string; item_code?: string }[] | { data: { id: string; item_name?: string; item_code?: string }[] }>("/inventory/items/?page_size=100"),
    ]).then(([departmentResult, itemResult]) => {
      if (!live) return;
      setDepartments(rowsOf(departmentResult));
      setCatalogItems(rowsOf(itemResult));
    }).catch(() => undefined);
    return () => { live = false; };
  }, [activeTab]);

  const create = async () => {
    setBusy(true); setNotice(""); setError("");
    try {
      const parsed: unknown = JSON.parse(payload);
      const submit = {
        Suppliers: procurementApi.createSupplier,
        Requisitions: procurementApi.createRequisition,
        Quotations: procurementApi.createQuotation,
        "Purchase orders": procurementApi.createOrder,
        "Goods receipts": procurementApi.createReceipt,
        Invoices: procurementApi.createInvoice,
      }[activeTab];
      if (!submit) return;
      await submit(parsed);
      setNotice("Record saved."); await refresh();
    } catch (cause) { setError(cause instanceof SyntaxError ? "Enter valid JSON matching the displayed request shape." : errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const createGuidedRequisition = async () => {
    setPayload(JSON.stringify({ department_id: departmentId, justification, lines: [{ description: itemDescription, quantity, unit_of_measure: "each" }] }, null, 2));
    setBusy(true); setNotice(""); setError("");
    try {
      await procurementApi.createRequisition({ department_id: departmentId, justification, lines: [{ description: itemDescription, quantity, unit_of_measure: "each" }] });
      setNotice("Requisition created and saved to the approval queue.");
      await refresh();
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const mutate = async (operation: () => Promise<unknown>, success: string) => {
    setBusy(true); setError(""); setNotice("");
    try { await operation(); setNotice(success); await refresh(); }
    catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const columns = useMemo(() => {
    const keys = Object.keys(rows[0] || {}).filter((key) => key !== "id" && !key.endsWith("_id"));
    return keys.slice(0, 7).map((key) => ({
      key, header: ({ requisition_number: "Requisition", requested_by: "Requested by", needed_by: "Needed by", justification: "Purpose", status: "Status" } as Record<string, string>)[key] || key.replaceAll("_", " "),
      render: (row: ResourceRow) => {
        const value = (row as unknown as Record<string, unknown>)[key];
        return key === "status" || key === "receipt_status" || key === "comparison_result"
          ? <StatusBadge label={String(value ?? "—")} tone={String(value).includes("pending") ? "warn" : "neutral"} />
          : <span className="break-all">{value == null ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value)}</span>;
      },
    }));
  }, [rows]);

  const openRequisition = activeTab === "Requisitions";
  const openOrders = activeTab === "Purchase orders";
  const openReceipts = activeTab === "Goods receipts";
  const openInvoices = activeTab === "Invoices";

  if (activeTab === "Overview") return (
    <div className="space-y-4">
      <Card className="space-y-2"><h2 className="text-xl font-semibold">Procurement workspace</h2>
        <p className="text-sm text-muted">Manage suppliers, requisitions, quotation records, draft purchase orders, receipt inspection, and invoice matching.</p>
      </Card>
      <Card className="border-amber-300 bg-amber-50/50 space-y-2">
        <h3 className="font-semibold">Policy gated actions</h3>
        <p className="text-sm text-muted">Requisition and purchase order approvals remain unavailable until approval limits and maker/checker rules are approved. Over-receipt is rejected. Invoice comparisons show variances without applying tolerances or posting payables.</p>
        <p className="text-sm text-muted">Goods receipt records and inspections do not post stock. FR-INV integration remains pending joint approval.</p>
      </Card>
    </div>
  );

  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div><h2 className="text-xl font-semibold">{activeTab}</h2><p className="text-sm text-muted">Procurement records are access controlled and changes are audit logged.</p></div>
          <Button type="button" variant="secondary" onClick={() => void refresh()}>{isTe ? "రిఫ్రెష్" : "Refresh"}</Button>
        </div>
        {notice && <p role="status" className="text-sm text-emerald-700">{notice}</p>}
        {error && <ErrorState title="Request failed" message={error} />}
        {loading ? <LoadingState message="Loading procurement records…" /> : rows.length === 0 ? <EmptyState title="No records yet" description="Create a record below when you have the required references." /> : columns.length > 0 ? <DataTable columns={columns} rows={rows} rowKey={(row) => String((row as { id?: string }).id)} /> : null}
      </Card>

      <Card className="space-y-3">
        <div><h3 className="font-semibold">{CREATE_LABEL[activeTab] || "Procurement action"}</h3><p className="text-sm text-muted">Use the guided form to create a record. The request is saved to the audit trail and approval queue.</p></div>
        {openRequisition && <div className="grid gap-3 rounded-xl border border-line bg-canvas p-4 md:grid-cols-2">
          <label className="space-y-1 text-sm"><span>Requesting department</span><select aria-label="Requesting department" value={departmentId} onChange={(e) => setDepartmentId(e.target.value)} className="w-full rounded-lg border border-line bg-surface px-3 py-2"><option value="">Select department</option>{departments.map((department) => <option key={department.id} value={department.id}>{department.code ? `${department.code} — ` : ""}{department.name || department.id}</option>)}</select></label>
          <label className="space-y-1 text-sm"><span>Catalog item</span><select aria-label="Catalog item" value={itemDescription} onChange={(e) => { const item = catalogItems.find((entry) => entry.id === e.target.value); setItemDescription(item ? `${item.item_code ? `${item.item_code} — ` : ""}${item.item_name || item.id}` : e.target.value); }} className="w-full rounded-lg border border-line bg-surface px-3 py-2"><option value="">Select catalog item</option>{catalogItems.map((item) => <option key={item.id} value={item.id}>{item.item_code ? `${item.item_code} — ` : ""}{item.item_name || item.id}</option>)}</select></label>
          <label className="space-y-1 text-sm"><span>Quantity</span><input aria-label="Quantity" type="number" min="1" value={quantity} onChange={(e) => setQuantity(e.target.value)} className="w-full rounded-lg border border-line bg-surface px-3 py-2" /></label>
          <label className="space-y-1 text-sm md:col-span-2"><span>Justification</span><textarea aria-label="Justification" value={justification} onChange={(e) => setJustification(e.target.value)} placeholder="Explain the operational need" className="min-h-20 w-full rounded-lg border border-line bg-surface px-3 py-2" /></label>
          <Button type="button" disabled={busy || !departmentId || !itemDescription || !justification} onClick={() => void createGuidedRequisition()}>Create requisition</Button>
        </div>}
        <button type="button" className="text-left text-sm font-medium text-primary" onClick={() => setShowAdvanced((shown) => !shown)}>{showAdvanced ? "Hide advanced JSON" : "Show advanced JSON"}</button>
        {showAdvanced && <>
        <label className="block space-y-1 text-sm"><span>Request JSON</span><textarea aria-label="Request JSON" className="min-h-48 w-full rounded-lg border border-line bg-canvas p-3 font-mono text-xs" value={payload} onChange={(event) => setPayload(event.target.value)} /></label>
        <Button type="button" disabled={busy} onClick={() => void create()}>{busy ? "Saving…" : "Save record"}</Button>
        </>}
        {openRequisition && <div className="flex flex-wrap gap-2 border-t border-line pt-3"><input aria-label="Requisition ID" className="rounded border border-line bg-canvas px-3 py-2 text-sm" placeholder="Requisition UUID" value={targetId} onChange={(event) => setTargetId(event.target.value)} /><Button type="button" variant="secondary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.submitRequisition(targetId), "Requisition submitted.")}>Submit requisition</Button><Button type="button" variant="secondary" disabled title="Approval rules are awaiting owner policy approval">Approval unavailable pending policy</Button><Button type="button" variant="secondary" disabled={!targetId || busy} onClick={async () => { try { setComparison(await procurementApi.compareQuotations(targetId)); } catch (cause) { setError(errorMessage(cause)); } }}>Compare quotations</Button></div>}
        {openOrders && <div className="flex flex-wrap gap-2 border-t border-line pt-3"><input aria-label="Purchase order ID" className="rounded border border-line bg-canvas px-3 py-2 text-sm" placeholder="Purchase order UUID" value={targetId} onChange={(event) => setTargetId(event.target.value)} /><Button type="button" variant="secondary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.submitOrder(targetId), "Purchase order submitted for policy governed approval.")}>Submit draft order</Button><Button type="button" variant="secondary" disabled title="Approval rules are awaiting owner policy approval">Approval unavailable pending policy</Button></div>}
        {openReceipts && <div className="border-t border-line pt-3"><label className="block space-y-1 text-sm"><span>Inspection result JSON</span><textarea aria-label="Inspection result JSON" className="min-h-24 w-full rounded-lg border border-line bg-canvas p-3 font-mono text-xs" value={inspectionPayload} onChange={(event) => setInspectionPayload(event.target.value)} /></label><div className="mt-2 flex gap-2"><input aria-label="Goods receipt ID" className="rounded border border-line bg-canvas px-3 py-2 text-sm" placeholder="Goods receipt UUID" value={targetId} onChange={(event) => setTargetId(event.target.value)} /><Button type="button" variant="secondary" disabled={!targetId || busy} onClick={() => { let parsed: unknown; try { parsed = JSON.parse(inspectionPayload); } catch { setError("Enter valid inspection JSON."); return; } void mutate(() => procurementApi.inspectReceipt(targetId, parsed), "Inspection recorded."); }}>Record inspection</Button></div></div>}
        {openInvoices && <div className="flex flex-wrap gap-2 border-t border-line pt-3"><input aria-label="Supplier invoice ID" className="rounded border border-line bg-canvas px-3 py-2 text-sm" placeholder="Supplier invoice UUID" value={targetId} onChange={(event) => setTargetId(event.target.value)} /><Button type="button" variant="secondary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.matchInvoice(targetId), "Invoice comparison complete; no posting performed.")}>Compare invoice</Button></div>}
        {comparison != null && <pre className="max-h-72 overflow-auto rounded-lg bg-canvas p-3 text-xs">{JSON.stringify(comparison, null, 2)}</pre>}
        <p className="text-xs text-muted">{openInvoices ? "Invoice matching reports exact variances; no tolerance is applied and no finance or accounts payable entry is created." : openReceipts ? "Receipts record quantities and inspection only. No inventory or stock is posted." : "Approvals and supplier awards are not inferred by creating these records."}</p>
      </Card>
    </div>
  );
}
