import "../inventory/inventoryDashboard.css";
import "./suppliersWorkspace.css";
import { SuppliersWorkspace } from "./SuppliersWorkspace";
import { useCallback, useEffect, useState } from "react";

import { Card } from "@/components/ui/card";
import { apiRequest, apiUrl } from "@/lib/api/client";
import type { PreferredLanguage } from "@/features/patients/types";
import {
  procurementApi, rowsOf, type ApHandoff, type ApprovalPolicy, type GoodsReceipt,
  type PurchaseOrder, type PurchaseReturn, type Quotation, type Requisition,
  type Rfq, type Supplier, type SupplierInvoice,
} from "./api";

type ResourceRow = Supplier | ApprovalPolicy | Requisition | Rfq | Quotation | PurchaseOrder | GoodsReceipt | PurchaseReturn | SupplierInvoice | ApHandoff;
const TABS = ["Overview", "Suppliers", "Approval policies", "Requisitions", "RFQs", "Quotations", "Purchase orders", "Goods receipts", "Purchase returns", "Invoices", "AP handoffs", "Reports"] as const;
const RESOURCE_ENDPOINT: Record<string, string> = {
  Suppliers: "suppliers/", "Approval policies": "approval-policies/", Requisitions: "requisitions/",
  RFQs: "rfqs/", Quotations: "quotations/", "Purchase orders": "orders/",
  "Goods receipts": "goods-receipts/", "Purchase returns": "returns/", Invoices: "supplier-invoices/",
  "AP handoffs": "ap-handoffs/",
};
const CREATE_LABEL: Record<string, string> = {
  Suppliers: "Record supplier", "Approval policies": "Create approval policy", Requisitions: "Create requisition",
  RFQs: "Create RFQ", Quotations: "Record quotation", "Purchase orders": "Create draft order",
  "Goods receipts": "Record receipt", "Purchase returns": "Create purchase return", Invoices: "Record supplier invoice",
};

function errorMessage(error: unknown): string {
  if (typeof error === "object" && error && "error" in error) {
    const envelope = error as { error?: { message?: string } };
    return envelope.error?.message || "The procurement request could not be completed.";
  }
  return error instanceof Error ? error.message : "The procurement request could not be completed.";
}

const inputCls = "w-full rounded-lg border border-line bg-background px-3 py-2 text-sm text-foreground";
const readable = (value: string) => value.replaceAll("_", " ");

function formatSummaryValue(val: unknown) {
  if (val == null) return "—";
  if (Array.isArray(val)) return `${val.length} item${val.length === 1 ? "" : "s"}`;
  if (typeof val === "object") {
    const entries = Object.entries(val as Record<string, unknown>);
    if (!entries.length) return "—";
    return (
      <dl className="mt-2 space-y-1 text-xs font-normal">
        {entries.map(([k, v]) => (
          <div key={k} className="flex items-center justify-between gap-2">
            <dt className="capitalize text-muted-foreground">{readable(k)}</dt>
            <dd className="font-semibold text-foreground">{v == null ? "—" : typeof v === "object" ? `${Object.keys(v as object).length} entries` : String(v)}</dd>
          </div>
        ))}
      </dl>
    );
  }
  return String(val);
}

function formatCellValue(val: unknown) {
  if (val == null) return "—";
  if (Array.isArray(val)) {
    if (val.length === 0) return "0 items";
    return (
      <div className="space-y-1">
        <span className="text-xs font-medium">{val.length} line{val.length === 1 ? "" : "s"}</span>
        <ul className="space-y-0.5 text-xs text-muted-foreground">
          {val.slice(0, 3).map((entry, i) => {
            if (entry && typeof entry === "object") {
              const obj = entry as Record<string, unknown>;
              const label = obj.description || obj.item_code || obj.quotation_reference || `Line ${i + 1}`;
              const qty = obj.quantity ?? obj.quantity_received ?? obj.invoiced_quantity;
              const uom = obj.unit_of_measure ? ` ${obj.unit_of_measure}` : "";
              const price = obj.unit_price ? ` @ ₹${obj.unit_price}` : "";
              return <li key={i}>{String(label)}{qty != null ? ` · ${qty}${uom}` : ""}{price}</li>;
            }
            return <li key={i}>{String(entry)}</li>;
          })}
          {val.length > 3 && <li>+{val.length - 3} more</li>}
        </ul>
      </div>
    );
  }
  if (typeof val === "object") {
    return (
      <dl className="space-y-0.5 text-xs">
        {Object.entries(val as Record<string, unknown>).map(([k, v]) => (
          <div key={k} className="flex gap-2">
            <dt className="capitalize text-muted-foreground">{readable(k)}:</dt>
            <dd>{v == null ? "—" : String(v)}</dd>
          </div>
        ))}
      </dl>
    );
  }
  return String(val);
}

export function ProcurementWorkspace({ activeTab, language = "en", permissions = [], onNavigateTab }: { activeTab: string; language?: PreferredLanguage; permissions?: readonly { module_code: string; resource_code: string; action: string }[]; onNavigateTab?: (tab: string) => void }) {
  const [tab, setTab] = useState<string>(TABS.some(t => t === activeTab) ? activeTab : "Requisitions");
  const [rows, setRows] = useState<ResourceRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [targetId, setTargetId] = useState("");
  const [reason, setReason] = useState("");
  const [comparison, setComparison] = useState<unknown>(null);
  const [reportData, setReportData] = useState<{ summary?: Record<string, unknown>; reconciliation?: Record<string, unknown> } | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [departments, setDepartments] = useState<{ id: string; name?: string; code?: string }[]>([]);
  const [catalogItems, setCatalogItems] = useState<{ id: string; item_name?: string; item_code?: string; unit_of_measure?: string }[]>([]);
  const [suppliers, setSuppliers] = useState<Supplier[]>([]);
  const [requisitions, setRequisitions] = useState<Requisition[]>([]);
  const [orders, setOrders] = useState<PurchaseOrder[]>([]);
  const [receipts, setReceipts] = useState<GoodsReceipt[]>([]);
  const isTe = language === "te";

  useEffect(() => { setTab(TABS.some(t => t === activeTab) ? activeTab : "Requisitions"); }, [activeTab]);

  const refresh = useCallback(async () => {
    if (tab === "Suppliers") { setLoading(false); return; }
      if (tab === "Overview" || tab === "Reports") {
      setLoading(true); setError("");
      try {
        const [summary, rec] = await Promise.all([
          procurementApi.reportSummary().catch(() => ({})),
          procurementApi.reconciliation().catch(() => ({})),
        ]);
        setReportData({
          summary: ((summary as { data?: Record<string, unknown> }).data ?? summary) as Record<string, unknown>,
          reconciliation: ((rec as { data?: Record<string, unknown> }).data ?? rec) as Record<string, unknown>,
        });
        setRows([]);
      } catch (cause) { setError(errorMessage(cause)); }
      finally { setLoading(false); }
      return;
    }
    const endpoint = RESOURCE_ENDPOINT[tab];
    if (!endpoint) { setRows([]); setLoading(false); return; }
    setLoading(true); setError("");
    try {
      const result = await apiRequest<ResourceRow[] | { data: ResourceRow[]; handoffs?: ApHandoff[] }>(`/procurement/${endpoint}`);
      const inner = result.data as unknown;
      if (tab === "AP handoffs" && inner && typeof inner === "object" && !Array.isArray(inner) && Array.isArray((inner as { handoffs?: ApHandoff[] }).handoffs)) {
        setRows((inner as { handoffs: ApHandoff[] }).handoffs);
      } else {
        setRows(rowsOf(result.data as ResourceRow[] | { data: ResourceRow[] }));
      }
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setLoading(false); }
  }, [tab]);

  useEffect(() => { void refresh(); setNotice(""); setComparison(null); setTargetId(""); setReason(""); setForm({}); }, [tab, refresh]);

  useEffect(() => {
    if (tab === "Suppliers") return;
    let live = true;
    void Promise.all([
      apiRequest<{ id: string; name?: string; code?: string }[] | { data: { id: string; name?: string; code?: string }[] }>("/admin/departments/?page_size=100").catch(() => ({ data: [] })),
      apiRequest<{ id: string; item_name?: string; item_code?: string; unit_of_measure?: string }[] | { data: { id: string; item_name?: string; item_code?: string; unit_of_measure?: string }[] }>("/inventory/items/?page_size=100").catch(() => ({ data: [] })),
      procurementApi.suppliers().catch(() => ({ data: [] })),
      procurementApi.requisitions().catch(() => ({ data: [] })),
      procurementApi.orders().catch(() => ({ data: [] })),
      procurementApi.receipts().catch(() => ({ data: [] })),
    ]).then(([deptRes, itemRes, supRes, reqRes, ordRes, recRes]) => {
      if (!live) return;
      setDepartments(rowsOf(deptRes.data as { id: string; name?: string; code?: string }[]));
      setCatalogItems(rowsOf(itemRes.data as { id: string; item_name?: string; item_code?: string; unit_of_measure?: string }[]));
      setSuppliers(rowsOf(supRes.data as Supplier[]));
      setRequisitions(rowsOf(reqRes.data as Requisition[]));
      setOrders(rowsOf(ordRes.data as PurchaseOrder[]));
      setReceipts(rowsOf(recRes.data as GoodsReceipt[]));
    });
    return () => { live = false; };
  }, [tab]);

  const setField = (k: string, v: string) => setForm((prev) => ({ ...prev, [k]: v }));

  const createGuided = async () => {
    setBusy(true); setNotice(""); setError("");
    try {
      if (tab === "Suppliers") {
        await procurementApi.createSupplier({ supplier_code: form.supplier_code, name: form.name, contact_name: form.contact_name || "", email: form.email || "", phone: form.phone || "" });
      } else if (tab === "Approval policies") {
        await procurementApi.createApprovalPolicy({ policy_code: form.policy_code, name: form.name, requisition_approval_limit: form.requisition_approval_limit || "50000.00", po_approval_limit: form.po_approval_limit || "100000.00", require_maker_checker: form.require_maker_checker !== "false" });
      } else if (tab === "Requisitions") {
        await procurementApi.createRequisition({ department_id: form.department_id, justification: form.justification, lines: [{ description: form.description, quantity: form.quantity || "1.000", unit_of_measure: form.unit_of_measure || "each" }] });
      } else if (tab === "RFQs") {
        await procurementApi.createRfq({ requisition_id: form.requisition_id, title: form.title, supplier_ids: form.supplier_id ? [form.supplier_id] : [] });
      } else if (tab === "Quotations") {
        const req = requisitions.find((r) => r.id === form.requisition_id);
        const lineId = form.requisition_line_id || req?.lines?.[0]?.id || "";
        await procurementApi.createQuotation({ requisition_id: form.requisition_id, supplier_id: form.supplier_id, quotation_reference: form.quotation_reference, quoted_at: new Date().toISOString(), lines: [{ requisition_line_id: lineId, quantity: form.quantity || "1.000", unit_price: form.unit_price || "0.00" }] });
      } else if (tab === "Purchase orders") {
        const req = requisitions.find((r) => r.id === form.requisition_id);
        const lineId = form.requisition_line_id || req?.lines?.[0]?.id || "";
        await procurementApi.createOrder({ supplier_id: form.supplier_id, requisition_id: form.requisition_id || undefined, lines: [{ requisition_line_id: lineId || undefined, description: form.description || req?.lines?.[0]?.description || "Item", quantity: form.quantity || "1.000", unit_of_measure: form.unit_of_measure || "each", unit_price: form.unit_price || "0.00" }] });
      } else if (tab === "Goods receipts") {
        const ord = orders.find((o) => o.id === form.purchase_order_id);
        const lineId = form.purchase_order_line_id || ord?.lines?.[0]?.id || "";
        await procurementApi.createReceipt({ purchase_order_id: form.purchase_order_id, delivery_reference: form.delivery_reference || "", received_at: new Date().toISOString(), lines: [{ purchase_order_line_id: lineId, quantity_received: form.quantity_received || "1.000" }] });
      } else if (tab === "Purchase returns") {
        const rec = receipts.find((r) => r.id === form.goods_receipt_id);
        const lineId = form.goods_receipt_line_id || rec?.lines?.[0]?.id || "";
        await procurementApi.createReturn({ purchase_order_id: form.purchase_order_id, goods_receipt_id: form.goods_receipt_id, reason: form.reason || "Damaged or non-conforming goods", lines: [{ goods_receipt_line_id: lineId, return_source: form.return_source || "accepted", quantity: form.quantity || "1.000", reason: form.reason || "Damaged" }] });
      } else if (tab === "Invoices") {
        const ord = orders.find((o) => o.id === form.purchase_order_id);
        const lineId = form.purchase_order_line_id || ord?.lines?.[0]?.id || "";
        await procurementApi.createInvoice({ purchase_order_id: form.purchase_order_id, invoice_number: form.invoice_number, invoice_date: form.invoice_date || new Date().toISOString().slice(0, 10), submitted_amount: form.submitted_amount || "0.00", lines: [{ purchase_order_line_id: lineId, invoiced_quantity: form.invoiced_quantity || "1.000", unit_price: form.unit_price || "0.00" }] });
      }
      setNotice("Record saved."); setForm({}); await refresh();
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const mutate = async (operation: () => Promise<unknown>, success: string) => {
    setBusy(true); setError(""); setNotice("");
    try {
      const res = await operation();
      setNotice(success);
      if (res && typeof res === "object") setComparison(res);
      await refresh();
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const downloadExport = async (resource: string, fileType: "pdf" | "xlsx") => {
    setBusy(true); setError("");
    try {
      const response = await fetch(apiUrl(`/procurement/reports/${resource}/export/?file_type=${fileType}`), { credentials: "include", headers: { Accept: "application/json" } });
      if (!response.ok) throw new Error("Export was rejected.");
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a"); link.href = url; link.download = `procurement-${resource}.${fileType}`; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const navBar = (
    <nav aria-label="Procurement sections" className="inv-navigation flex flex-wrap gap-2">
      {TABS.map((item) => {
        const active = tab === item;
        return (
          <button
            key={item}
            type="button"
            aria-current={active ? "page" : undefined}
            onClick={() => { setTab(item); onNavigateTab?.(item); }}
            className={`rounded-lg border px-4 py-2 text-sm font-medium focus-visible:ring-2 ${active ? "bg-teal-700 text-white" : "bg-background text-foreground hover:bg-accent"}`}
          >
            {item}
          </button>
        );
      })}
    </nav>
  );

  if (tab === "Suppliers") return <section className="inv-workspace inv-request-screen" aria-label="Procurement management">{navBar}<SuppliersWorkspace permissions={permissions} /></section>;

  if (tab === "Overview" || tab === "Reports") {
    const summaryEntries = Object.entries(reportData?.summary || {});
    const recEntries = Object.entries(reportData?.reconciliation || {}).filter(([k]) => k !== "summary" && k !== "ap_handoffs");
    return (
      <section className="inv-workspace" aria-label="Procurement management">
        {navBar}
        <Card className="inv-scope space-y-4 p-5">
          <div className="inv-heading">
            <div>
              <div className="inv-eyebrow">{tab === "Reports" ? "PROCUREMENT REPORTS" : "PROCUREMENT OVERVIEW"}</div>
              <h2>{tab === "Reports" ? "Procurement reports & reconciliation" : "Procurement at a glance"}</h2>
              <p>End-to-end PO → GRN → FR-INV stock posting → Supplier invoice matching → Finance AP handoff.</p>
            </div>
            <button type="button" className="inv-secondary" onClick={() => void refresh()}>
              {isTe ? "రిఫ్రెష్" : "Refresh"}
            </button>
          </div>
        </Card>

        {error && <Card className="inv-error" role="alert">{error}</Card>}
        {loading ? (
          <Card className="p-6" role="status">Loading procurement summary…</Card>
        ) : (
          <>
            {summaryEntries.length > 0 && (
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                {summaryEntries.slice(0, 8).map(([key, val]) => (
                  <Card key={key} className="inv-metric p-5">
                    <span className="text-sm capitalize text-muted-foreground">{readable(key)}</span>
                    {val != null && typeof val === "object" ? (
                      formatSummaryValue(val)
                    ) : (
                      <strong className="mt-2 block text-2xl">{String(val ?? "—")}</strong>
                    )}
                  </Card>
                ))}
              </div>
            )}
            {recEntries.length > 0 && (
              <Card className="inv-panel space-y-3 p-5">
                <h3 className="text-base font-semibold">End-to-end reconciliation</h3>
                <div className="grid gap-3 sm:grid-cols-3">
                  {recEntries.map(([key, val]) => (
                    <div key={key} className="rounded-lg border border-line p-3">
                      <span className="text-xs font-semibold uppercase text-muted-foreground">{readable(key)}</span>
                      <p className="mt-1 text-lg font-semibold">{String(val ?? "—")}</p>
                    </div>
                  ))}
                </div>
              </Card>
            )}
          </>
        )}

        {tab === "Reports" && (
          <Card className="inv-panel space-y-3 p-5">
            <h3 className="text-base font-semibold">Export procurement reports</h3>
            <div className="flex flex-wrap gap-3 text-sm">
              {(["requisitions", "orders", "goods-receipts", "returns", "supplier-invoices"] as const).map((res) => (
                <div key={res} className="flex items-center gap-2 rounded-lg border border-line px-3 py-2">
                  <span className="font-medium capitalize">{res.replace("-", " ")}</span>
                  <button type="button" disabled={busy} onClick={() => void downloadExport(res, "pdf")} className="inv-secondary">PDF</button>
                  <button type="button" disabled={busy} onClick={() => void downloadExport(res, "xlsx")} className="inv-secondary">Excel</button>
                </div>
              ))}
            </div>
          </Card>
        )}
      </section>
    );
  }

  const selectedRequisition = requisitions.find((r) => r.id === form.requisition_id);
  const selectedOrder = orders.find((o) => o.id === form.purchase_order_id);
  const selectedReceipt = receipts.find((r) => r.id === (targetId || form.goods_receipt_id));
  const rowKeys = Object.keys(rows[0] || {}).filter((key) => key !== "id" && !key.endsWith("_id")).slice(0, 5);

  return (
    <section className="inv-workspace" aria-label="Procurement management">
      {navBar}
      <div className="grid gap-5 xl:grid-cols-[1.45fr_1fr]">
        <Card className="inv-panel min-h-[28rem] space-y-4 p-6">
          <div className="inv-heading">
            <div>
              <div className="inv-eyebrow">PROCUREMENT OPERATIONS</div>
              <h2>{tab}</h2>
              <p>Procurement records are access controlled and changes are audit logged.</p>
            </div>
            <button type="button" className="inv-secondary" onClick={() => void refresh()}>
              {isTe ? "రిఫ్రెష్" : "Refresh"}
            </button>
          </div>
          {notice && <p role="status" className="inv-notice">{notice}</p>}
          {error && <p role="alert" className="inv-error">{error}</p>}
          {loading ? (
            <div role="status" className="inv-empty">Loading procurement records…</div>
          ) : rows.length === 0 ? (
            <div className="inv-empty">No records yet. Use the form panel to create one.</div>
          ) : (
            <div className="inv-table-panel">
              <div className="inv-table-scroll">
                <table>
                  <thead>
                    <tr>
                      {rowKeys.map((k) => <th key={k}>{readable(k)}</th>)}
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row, idx) => {
                      const rec = row as unknown as Record<string, unknown>;
                      const id = String(rec.id || idx);
                      return (
                        <tr key={id}>
                          {rowKeys.map((k) => {
                            const val = rec[k];
                            if (k === "status" || k === "receipt_status" || k === "match_status" || k === "comparison_result") {
                              const s = String(val ?? "—");
                              const tone = ["approved", "completed", "posted", "matched", "active"].includes(s) ? "inv-status-ok" : s.includes("pending") || s === "submitted" ? "inv-status-warn" : "";
                              return <td key={k}><span className={`inv-status ${tone}`}>{readable(s)}</span></td>;
                            }
                            return <td key={k}>{formatCellValue(val)}</td>;
                          })}
                          <td>
                            <button type="button" onClick={() => setTargetId(id)} className="inv-secondary">
                              {targetId === id ? "Selected" : "Select"}
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </Card>

        <Card className="inv-panel space-y-4 p-5">
          {CREATE_LABEL[tab] ? (
            <>
              <div>
                <div className="inv-eyebrow">AUTHORIZED WORKFLOW</div>
                <h3 className="text-base font-semibold">{CREATE_LABEL[tab]}</h3>
                <p className="mt-1 text-xs text-muted-foreground">Submit new records to the canonical procurement service.</p>
              </div>
              <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); void createGuided(); }}>
                {tab === "Suppliers" && <>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Supplier code *</span><input required className={inputCls} value={form.supplier_code || ""} onChange={(e) => setField("supplier_code", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Supplier name *</span><input required className={inputCls} value={form.name || ""} onChange={(e) => setField("name", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Contact person</span><input className={inputCls} value={form.contact_name || ""} onChange={(e) => setField("contact_name", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Email</span><input type="email" className={inputCls} value={form.email || ""} onChange={(e) => setField("email", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Phone</span><input className={inputCls} value={form.phone || ""} onChange={(e) => setField("phone", e.target.value)} /></label>
                </>}
                {tab === "Approval policies" && <>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Policy code *</span><input required className={inputCls} value={form.policy_code || ""} onChange={(e) => setField("policy_code", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Policy name *</span><input required className={inputCls} value={form.name || ""} onChange={(e) => setField("name", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Requisition limit (INR)</span><input type="number" step="0.01" className={inputCls} value={form.requisition_approval_limit || "50000.00"} onChange={(e) => setField("requisition_approval_limit", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>PO limit (INR)</span><input type="number" step="0.01" className={inputCls} value={form.po_approval_limit || "100000.00"} onChange={(e) => setField("po_approval_limit", e.target.value)} /></label>
                </>}
                {tab === "Requisitions" && <>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Requesting department *</span><select required aria-label="Requesting department" value={form.department_id || ""} onChange={(e) => setField("department_id", e.target.value)} className={inputCls}><option value="">Select department</option>{departments.map((d) => <option key={d.id} value={d.id}>{d.code ? `${d.code} — ` : ""}{d.name || d.id}</option>)}</select></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Catalog item *</span><select required aria-label="Catalog item" value={form.description || ""} onChange={(e) => { const item = catalogItems.find((entry) => entry.id === e.target.value); setField("description", item ? `${item.item_code ? `${item.item_code} — ` : ""}${item.item_name || item.id}` : e.target.value); }} className={inputCls}><option value="">Select catalog item</option>{catalogItems.map((item) => <option key={item.id} value={item.id}>{item.item_code ? `${item.item_code} — ` : ""}{item.item_name || item.id}</option>)}</select></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Quantity *</span><input required aria-label="Quantity" type="number" min="0.001" step="0.001" value={form.quantity || "1.000"} onChange={(e) => setField("quantity", e.target.value)} className={inputCls} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Unit of measure</span><input value={form.unit_of_measure || "each"} onChange={(e) => setField("unit_of_measure", e.target.value)} className={inputCls} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Justification *</span><textarea required aria-label="Justification" value={form.justification || ""} onChange={(e) => setField("justification", e.target.value)} placeholder="Explain the operational need" className={`min-h-20 ${inputCls}`} /></label>
                </>}
                {tab === "RFQs" && <>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Requisition *</span><select required className={inputCls} value={form.requisition_id || ""} onChange={(e) => setField("requisition_id", e.target.value)}><option value="">Select requisition</option>{requisitions.map((r) => <option key={r.id} value={r.id}>{r.requisition_number || r.id} ({r.status})</option>)}</select></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>RFQ title *</span><input required className={inputCls} value={form.title || ""} onChange={(e) => setField("title", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Supplier *</span><select required className={inputCls} value={form.supplier_id || ""} onChange={(e) => setField("supplier_id", e.target.value)}><option value="">Select supplier</option>{suppliers.map((s) => <option key={s.id} value={s.id}>{s.supplier_code} — {s.name}</option>)}</select></label>
                </>}
                {tab === "Quotations" && <>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Requisition *</span><select required className={inputCls} value={form.requisition_id || ""} onChange={(e) => setField("requisition_id", e.target.value)}><option value="">Select requisition</option>{requisitions.map((r) => <option key={r.id} value={r.id}>{r.requisition_number || r.id}</option>)}</select></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Supplier *</span><select required className={inputCls} value={form.supplier_id || ""} onChange={(e) => setField("supplier_id", e.target.value)}><option value="">Select supplier</option>{suppliers.map((s) => <option key={s.id} value={s.id}>{s.supplier_code} — {s.name}</option>)}</select></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Quotation reference *</span><input required className={inputCls} value={form.quotation_reference || ""} onChange={(e) => setField("quotation_reference", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Requisition line</span><select className={inputCls} value={form.requisition_line_id || ""} onChange={(e) => setField("requisition_line_id", e.target.value)}><option value="">First line</option>{(selectedRequisition?.lines || []).map((l) => <option key={l.id} value={l.id}>{l.description} ({l.quantity})</option>)}</select></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Quantity *</span><input required type="number" step="0.001" className={inputCls} value={form.quantity || "1.000"} onChange={(e) => setField("quantity", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Unit price (INR) *</span><input required type="number" step="0.01" className={inputCls} value={form.unit_price || "0.00"} onChange={(e) => setField("unit_price", e.target.value)} /></label>
                </>}
                {tab === "Purchase orders" && <>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Supplier *</span><select required className={inputCls} value={form.supplier_id || ""} onChange={(e) => setField("supplier_id", e.target.value)}><option value="">Select supplier</option>{suppliers.map((s) => <option key={s.id} value={s.id}>{s.supplier_code} — {s.name}</option>)}</select></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Requisition</span><select className={inputCls} value={form.requisition_id || ""} onChange={(e) => setField("requisition_id", e.target.value)}><option value="">Optional requisition</option>{requisitions.map((r) => <option key={r.id} value={r.id}>{r.requisition_number || r.id}</option>)}</select></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Item description *</span><input required className={inputCls} value={form.description || ""} onChange={(e) => setField("description", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Quantity *</span><input required type="number" step="0.001" className={inputCls} value={form.quantity || "1.000"} onChange={(e) => setField("quantity", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Unit of measure</span><input className={inputCls} value={form.unit_of_measure || "each"} onChange={(e) => setField("unit_of_measure", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Unit price (INR) *</span><input required type="number" step="0.01" className={inputCls} value={form.unit_price || "0.00"} onChange={(e) => setField("unit_price", e.target.value)} /></label>
                </>}
                {tab === "Goods receipts" && <>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Purchase order *</span><select required className={inputCls} value={form.purchase_order_id || ""} onChange={(e) => setField("purchase_order_id", e.target.value)}><option value="">Select purchase order</option>{orders.map((o) => <option key={o.id} value={o.id}>{o.po_number || o.id} ({o.status})</option>)}</select></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>PO line</span><select className={inputCls} value={form.purchase_order_line_id || ""} onChange={(e) => setField("purchase_order_line_id", e.target.value)}><option value="">First line</option>{(selectedOrder?.lines || []).map((l) => <option key={l.id} value={l.id}>{l.description} ({l.quantity})</option>)}</select></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Quantity received *</span><input required type="number" step="0.001" className={inputCls} value={form.quantity_received || "1.000"} onChange={(e) => setField("quantity_received", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Delivery reference</span><input className={inputCls} value={form.delivery_reference || ""} onChange={(e) => setField("delivery_reference", e.target.value)} /></label>
                </>}
                {tab === "Purchase returns" && <>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Purchase order *</span><select required className={inputCls} value={form.purchase_order_id || ""} onChange={(e) => setField("purchase_order_id", e.target.value)}><option value="">Select purchase order</option>{orders.map((o) => <option key={o.id} value={o.id}>{o.po_number || o.id}</option>)}</select></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Goods receipt *</span><select required className={inputCls} value={form.goods_receipt_id || ""} onChange={(e) => setField("goods_receipt_id", e.target.value)}><option value="">Select goods receipt</option>{receipts.map((r) => <option key={r.id} value={r.id}>{r.grn_number || r.id}</option>)}</select></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Return source</span><select className={inputCls} value={form.return_source || "accepted"} onChange={(e) => setField("return_source", e.target.value)}><option value="accepted">Accepted stock</option><option value="rejected">Rejected stock</option></select></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Return quantity *</span><input required type="number" step="0.001" className={inputCls} value={form.quantity || "1.000"} onChange={(e) => setField("quantity", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Return reason *</span><input required className={inputCls} value={form.reason || ""} onChange={(e) => setField("reason", e.target.value)} /></label>
                </>}
                {tab === "Invoices" && <>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Purchase order *</span><select required className={inputCls} value={form.purchase_order_id || ""} onChange={(e) => setField("purchase_order_id", e.target.value)}><option value="">Select purchase order</option>{orders.map((o) => <option key={o.id} value={o.id}>{o.po_number || o.id}</option>)}</select></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Invoice number *</span><input required className={inputCls} value={form.invoice_number || ""} onChange={(e) => setField("invoice_number", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Invoice date *</span><input required type="date" className={inputCls} value={form.invoice_date || ""} onChange={(e) => setField("invoice_date", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Submitted amount (INR) *</span><input required type="number" step="0.01" className={inputCls} value={form.submitted_amount || ""} onChange={(e) => setField("submitted_amount", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Invoiced quantity *</span><input required type="number" step="0.001" className={inputCls} value={form.invoiced_quantity || "1.000"} onChange={(e) => setField("invoiced_quantity", e.target.value)} /></label>
                  <label className="space-y-1 text-xs font-semibold text-muted-foreground"><span>Unit price (INR) *</span><input required type="number" step="0.01" className={inputCls} value={form.unit_price || "0.00"} onChange={(e) => setField("unit_price", e.target.value)} /></label>
                </>}
                <button type="submit" disabled={busy} className="inv-primary w-full">{busy ? "Saving…" : CREATE_LABEL[tab]}</button>
              </form>

              {tab === "Approval policies" && <div className="flex flex-wrap gap-2 border-t border-line pt-3"><input aria-label="Policy ID" className={inputCls} placeholder="Approval policy UUID" value={targetId} onChange={(e) => setTargetId(e.target.value)} /><button type="button" className="inv-secondary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.requestPolicyApproval(targetId), "Policy submitted for approval.")}>Request approval</button><button type="button" className="inv-primary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.approvePolicy(targetId), "Approval policy activated.")}>Approve policy</button></div>}

              {tab === "Requisitions" && <div className="space-y-2 border-t border-line pt-3"><input aria-label="Requisition ID" className={inputCls} placeholder="Select a requisition to continue" value={targetId} onChange={(e) => setTargetId(e.target.value)} /><input aria-label="Decision note or reason" className={inputCls} placeholder="Note or reason" value={reason} onChange={(e) => setReason(e.target.value)} /><div className="flex flex-wrap gap-2"><button type="button" className="inv-secondary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.submitRequisition(targetId), "Requisition submitted.")}>Submit requisition</button><button type="button" className="inv-primary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.approveRequisition(targetId, reason), "Requisition approved.")}>Approve requisition</button><button type="button" className="inv-secondary" disabled={!targetId || !reason.trim() || busy} onClick={() => void mutate(() => procurementApi.rejectRequisition(targetId, reason), "Requisition rejected.")}>Reject requisition</button><button type="button" className="inv-secondary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.cancelRequisition(targetId, reason), "Requisition cancelled.")}>Cancel requisition</button><button type="button" className="inv-secondary" disabled={!targetId || busy} onClick={async () => { try { setComparison(await procurementApi.compareQuotations(targetId)); } catch (cause) { setError(errorMessage(cause)); } }}>Compare quotations</button></div></div>}

              {tab === "RFQs" && <div className="flex flex-wrap gap-2 border-t border-line pt-3"><input aria-label="RFQ ID" className={inputCls} placeholder="RFQ UUID" value={targetId} onChange={(e) => setTargetId(e.target.value)} /><button type="button" className="inv-secondary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.closeRfq(targetId), "RFQ closed.")}>Close RFQ</button></div>}

              {tab === "Quotations" && <div className="flex flex-wrap gap-2 border-t border-line pt-3"><input aria-label="Quotation ID" className={inputCls} placeholder="Quotation UUID" value={targetId} onChange={(e) => setTargetId(e.target.value)} /><button type="button" className="inv-primary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.selectQuotation(targetId), "Winning quotation selected.")}>Select quotation</button></div>}

              {tab === "Purchase orders" && <div className="space-y-2 border-t border-line pt-3"><input aria-label="Purchase order ID" className={inputCls} placeholder="Purchase order UUID" value={targetId} onChange={(e) => setTargetId(e.target.value)} /><input aria-label="Order decision note or reason" className={inputCls} placeholder="Note or reason" value={reason} onChange={(e) => setReason(e.target.value)} /><div className="flex flex-wrap gap-2"><button type="button" className="inv-secondary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.submitOrder(targetId), "Purchase order submitted.")}>Submit draft order</button><button type="button" className="inv-primary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.approveOrder(targetId, reason), "Purchase order approved.")}>Approve order</button><button type="button" className="inv-secondary" disabled={!targetId || !reason.trim() || busy} onClick={() => void mutate(() => procurementApi.rejectOrder(targetId, reason), "Purchase order rejected.")}>Reject order</button><button type="button" className="inv-secondary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.cancelOrder(targetId, reason), "Purchase order cancelled.")}>Cancel order</button></div></div>}

              {tab === "Goods receipts" && <div className="space-y-3 border-t border-line pt-3"><input aria-label="Goods receipt ID" className={inputCls} placeholder="Goods receipt UUID" value={targetId} onChange={(e) => setTargetId(e.target.value)} /><select aria-label="Inspection result" className={inputCls} value={form.inspection_result || "passed"} onChange={(e) => setField("inspection_result", e.target.value)}><option value="passed">Passed</option><option value="partial">Partial</option><option value="rejected">Rejected</option></select><input aria-label="Inspection note" className={inputCls} placeholder="Inspection notes" value={form.inspection_note || ""} onChange={(e) => setField("inspection_note", e.target.value)} /><div className="flex flex-wrap gap-2"><button type="button" className="inv-secondary" disabled={!targetId || busy} onClick={() => { const lineId = selectedReceipt?.lines?.[0]?.id || ""; void mutate(() => procurementApi.inspectReceipt(targetId, { lines: [{ receipt_line_id: lineId, result: form.inspection_result || "passed", inspection_note: form.inspection_note || "" }] }), "Inspection recorded and accepted lines posted to Inventory."); }}>Record inspection</button><button type="button" className="inv-primary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.postReceiptToInventory(targetId), "Accepted receipt quantities posted to Inventory.")}>Post to Inventory</button></div></div>}

              {tab === "Purchase returns" && <div className="space-y-2 border-t border-line pt-3"><input aria-label="Purchase return ID" className={inputCls} placeholder="Purchase return UUID" value={targetId} onChange={(e) => setTargetId(e.target.value)} /><input aria-label="Dispatch reference" className={inputCls} placeholder="Dispatch reference" value={reason} onChange={(e) => setReason(e.target.value)} /><button type="button" className="inv-primary w-full" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.dispatchReturn(targetId, reason), "Purchase return dispatched and Inventory reversed.")}>Dispatch return</button></div>}

              {tab === "Invoices" && <div className="space-y-2 border-t border-line pt-3"><input aria-label="Supplier invoice ID" className={inputCls} placeholder="Supplier invoice UUID" value={targetId} onChange={(e) => setTargetId(e.target.value)} /><div className="flex flex-wrap gap-2"><button type="button" className="inv-secondary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.matchInvoice(targetId), "Invoice comparison complete.")}>Compare invoice</button><button type="button" className="inv-primary" disabled={!targetId || busy} onClick={() => void mutate(() => procurementApi.handoffInvoiceToAp(targetId), "Invoice handed off to Finance AP.")}>Handoff to Finance AP</button></div></div>}

              {comparison != null && typeof comparison === "object" && (
                <div className="rounded-lg border border-line bg-background p-3">
                  <p className="mb-2 text-xs font-semibold uppercase text-muted-foreground">Action result</p>
                  {formatSummaryValue(comparison)}
                </div>
              )}
            </>
          ) : (
            <div className="inv-empty">Select a record on the left to inspect its AP handoff details.</div>
          )}
        </Card>
      </div>
    </section>
  );
}
