import { useEffect, useRef, useState, type FormEvent } from "react";
import { ClipboardList, Plus, RefreshCw } from "lucide-react";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";
import type { Requisition } from "./api";

type Permission = { module_code: string; resource_code: string; action: string };
type Supplier = { id: string; supplier_code: string; name: string };
type Quote = { id: string; supplier_id: string; requisition_id: string; quotation_reference: string; is_selected: boolean;
  lines: { requisition_line_id: string; quantity: string; unit_price: string }[] };
type Line = { id: string; requisition_line_id?: string; description: string; quantity: string; unit_of_measure: string; unit_price: string };
type Order = { id: string; po_number: string; supplier_id: string; supplier_name?: string; requisition_id: string | null;
  requisition_number?: string | null; quotation_id: string | null; quotation_reference?: string | null;
  status: string; receipt_status: string; decision_notes: string; created_at: string; lines: Line[] };
type Action = "submit" | "approve" | "reject" | "cancel";
const statuses = ["draft", "pending_approval", "approved", "rejected", "cancelled"];
const label = (s: string) => s.replaceAll("_", " ").replace(/^./, c => c.toUpperCase());
const money = (n: number) => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(n);
const total = (lines: Line[]) => lines.reduce((sum, l) => sum + Number(l.quantity || 0) * Number(l.unit_price || 0), 0);
const errorText = (e: unknown) => (e as ApiErrorEnvelope)?.error?.message || (e instanceof Error ? e.message : "The purchase order request could not be completed.");
const date = (v: string) => v ? new Date(v).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : "—";
const blankLine = (): Line => ({ id: crypto.randomUUID(), description: "", quantity: "1.000", unit_of_measure: "each", unit_price: "" });

async function allPages<T>(path: string, signal: AbortSignal): Promise<T[]> {
  const rows: T[] = []; let page = 1, pages = 1;
  do {
    const r = await apiRequestLive<T[]>(path + (path.includes("?") ? "&" : "?") + "page=" + page + "&page_size=100", { signal });
    if (Array.isArray(r.data)) rows.push(...r.data);
    pages = Number(r.meta.pagination?.total_pages || 1); page++;
  } while (page <= pages && !signal.aborted);
  return rows;
}

export function PurchaseOrdersWorkspace({ permissions }: { permissions: readonly Permission[] }) {
  const can = (resource: string, action: string) => permissions.some(p => p.module_code === "FR-PRO" && p.resource_code === resource && p.action === action);
  const view = can("purchase_orders", "view"), create = can("purchase_orders", "create");
  const [rows, setRows] = useState<Order[]>([]), [status, setStatus] = useState(""), [page, setPage] = useState(1);
  const [pages, setPages] = useState(1), [count, setCount] = useState(0), [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(false), [error, setError] = useState(""), [notice, setNotice] = useState("");
  const [editing, setEditing] = useState(false), [selected, setSelected] = useState<Order | null>(null);
  const [suppliers, setSuppliers] = useState<Supplier[]>([]), [reqs, setReqs] = useState<Requisition[]>([]), [quotes, setQuotes] = useState<Quote[]>([]);
  const [supplier, setSupplier] = useState(""), [req, setReq] = useState(""), [quote, setQuote] = useState("");
  const [lines, setLines] = useState<Line[]>([]), [optionsLoading, setOptionsLoading] = useState(false), [optionsError, setOptionsError] = useState("");
  const [action, setAction] = useState<Action | null>(null), [note, setNote] = useState("");
  const [busy, setBusy] = useState(false), [formError, setFormError] = useState("");
  const key = useRef(crypto.randomUUID());
  useEffect(() => {
    if (!view) return;
    const c = new AbortController(), q = new URLSearchParams({ page: String(page), page_size: "25" });
    if (status) q.set("status", status);
    setLoading(true); setError(""); setRows([]);
    void apiRequestLive<Order[]>("/procurement/orders/?" + q, { signal: c.signal }).then(r => {
      if (c.signal.aborted) return;
      const data = Array.isArray(r.data) ? r.data : [];
      setRows(data); setPages(Number(r.meta.pagination?.total_pages || 1)); setCount(Number(r.meta.pagination?.count ?? data.length));
    }).catch(e => { if (!c.signal.aborted) setError(errorText(e)); }).finally(() => { if (!c.signal.aborted) setLoading(false); });
    return () => c.abort();
  }, [view, page, status, revision]);
  const supplierView = can("suppliers", "view"), reqView = can("requisitions", "view"), quoteView = can("quotations", "view");
  useEffect(() => {
    if (!editing) return;
    const c = new AbortController(); setOptionsLoading(true); setOptionsError("");
    const tasks = [
      supplierView ? allPages<Supplier>("/procurement/suppliers/?active_only=true", c.signal).then(v => { if (!c.signal.aborted) setSuppliers(v); }) : Promise.reject(new Error("Supplier viewing permission is required.")),
      reqView ? Promise.all(["submitted", "approved"].map(s => allPages<Requisition>("/procurement/requisitions/?status=" + s, c.signal))).then(v => { if (!c.signal.aborted) setReqs(v.flat()); }) : Promise.resolve(),
      quoteView ? allPages<Quote>("/procurement/quotations/?selected=true", c.signal).then(v => { if (!c.signal.aborted) setQuotes(v); }) : Promise.resolve(),
    ];
    void Promise.allSettled(tasks).then(v => {
      if (c.signal.aborted) return;
      setOptionsError(v.filter((x): x is PromiseRejectedResult => x.status === "rejected").map(x => errorText(x.reason)).join(" "));
      setOptionsLoading(false);
    });
    return () => c.abort();
  }, [editing, supplierView, reqView, quoteView]);
  function openNew() {
    setEditing(true); setSelected(null); setAction(null); setFormError(""); setNotice("");
    setSupplier(""); setReq(""); setQuote(""); setLines([blankLine()]); key.current = crypto.randomUUID();
  }
  function changeReq(id: string) {
    setReq(id); setQuote("");
    const r = reqs.find(x => x.id === id);
    setLines(r?.lines.map(l => ({ id: l.id, requisition_line_id: l.id, description: l.description, quantity: l.quantity, unit_of_measure: l.unit_of_measure, unit_price: "" })) || [blankLine()]);
  }
  function changeQuote(id: string) {
    setQuote(id); const q = quotes.find(x => x.id === id);
    if (!q) { if (req) changeReq(req); return; }
    setReq(q.requisition_id); setSupplier(q.supplier_id);
    const r = reqs.find(x => x.id === q.requisition_id);
    setLines(q.lines.map(l => {
      const source = r?.lines.find(x => x.id === l.requisition_line_id);
      return { id: l.requisition_line_id, requisition_line_id: l.requisition_line_id, description: source?.description || "", unit_of_measure: source?.unit_of_measure || "", quantity: l.quantity, unit_price: l.unit_price };
    }));
  }
  function updateLine(id: string, patch: Partial<Line>) { setLines(v => v.map(l => l.id === id ? { ...l, ...patch } : l)); }
  async function save(e: FormEvent) {
    e.preventDefault(); if (busy || !supplier || !lines.length) return;
    setBusy(true); setFormError("");
    try {
      await apiRequestLive("/procurement/orders/", { method: "POST", headers: { "Idempotency-Key": key.current },
        body: JSON.stringify({ supplier_id: supplier, requisition_id: req || null, quotation_id: quote || null,
          lines: lines.map(l => ({ requisition_line_id: l.requisition_line_id || null, description: l.description.trim(),
            quantity: l.quantity, unit_of_measure: l.unit_of_measure.trim(), unit_price: l.unit_price })) }) });
      setEditing(false); setNotice("Draft purchase order created."); setStatus(""); setPage(1); setRevision(v => v + 1);
    } catch (e) { setFormError(errorText(e)); } finally { setBusy(false); }
  }
  async function perform(e: FormEvent) {
    e.preventDefault(); if (!selected || !action || busy) return;
    setBusy(true); setFormError("");
    try {
      const payload = action === "reject" ? { reason: note.trim() } : { notes: note.trim() };
      const r = await apiRequestLive<Order>("/procurement/orders/" + selected.id + "/" + action + "/", {
        method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() }, body: JSON.stringify(payload) });
      setSelected(r.data); setAction(null); setNote(""); setNotice("Purchase order updated."); setRevision(v => v + 1);
    } catch (e) { setFormError(errorText(e)); } finally { setBusy(false); }
  }
  function detail(o: Order) { setSelected(o); setEditing(false); setAction(null); setNote(""); setFormError(""); setNotice(""); }
  function startAction(a: Action) { setAction(a); setNote(""); setFormError(""); }
  const actions: Action[] = selected ? [
    ...(selected.status === "draft" && can("purchase_orders", "update") ? ["submit" as const] : []),
    ...(selected.status === "pending_approval" && can("purchase_orders", "approve") ? ["approve" as const] : []),
    ...(selected.status === "pending_approval" && can("purchase_orders", "approve") && can("purchase_orders", "reject") ? ["reject" as const] : []),
    ...(!["cancelled", "rejected"].includes(selected.status) && selected.receipt_status === "not_received" && can("purchase_orders", "update") ? ["cancel" as const] : []),
  ] : [];
  const supplierName = (id: string) => suppliers.find(s => s.id === id)?.name || id.slice(0, 8);
  return <section className="inv-requests po-workspace" aria-label="Purchase orders">
    <header className="inv-overview-header"><div className="inv-header-title"><span className="inv-header-icon"><ClipboardList size={23} aria-hidden="true" /></span>
      <div><div className="inv-eyebrow">Supply chain / Procurement</div><h2>Purchase orders</h2><p>Manage draft orders, approvals and receipt status.</p></div></div>
      {view && create && <button className="inv-primary" onClick={openNew}><Plus size={16} /> Create draft order</button>}
    </header>
    {!view ? <div className="inv-request-empty">Purchase order viewing permission is required.</div> : <>
      {notice && <p role="status" className="inv-notice">{notice}</p>}
      {editing && <section className="inv-panel supplier-editor" aria-label="Create draft order">
        <div className="inv-request-section-heading"><div><h3>Create draft order</h3><p>Choose the supplier and enter order lines. Approval is a separate step.</p></div>
          <button className="inv-secondary" disabled={busy} onClick={() => setEditing(false)}>Close</button></div>
        <form className="supplier-form" onSubmit={save}>
          <fieldset><legend>Order source</legend>
            <label>Requisition (optional)<select value={req} disabled={!!quote} onChange={e => changeReq(e.target.value)}><option value="">Direct order</option>
              {reqs.map(r => <option key={r.id} value={r.id}>{r.requisition_number} · {label(r.status)}</option>)}</select></label>
            <label>Selected quotation (optional)<select value={quote} onChange={e => changeQuote(e.target.value)}><option value="">No linked quotation</option>
              {quotes.filter(q => !req || q.requisition_id === req).map(q => <option key={q.id} value={q.id}>{q.quotation_reference}</option>)}</select></label>
            <label>Supplier<select required value={supplier} disabled={!!quote} onChange={e => setSupplier(e.target.value)}><option value="">Select supplier</option>
              {suppliers.map(s => <option key={s.id} value={s.id}>{s.supplier_code} · {s.name}</option>)}</select></label>
            {quote && <button type="button" className="inv-secondary" onClick={() => { setQuote(""); changeReq(req); setSupplier(""); }}>Clear quotation</button>}
          </fieldset>
          <fieldset><legend>Order lines</legend>
            {lines.map((l, i) => <div className="po-line-editor" key={l.id}>
              <strong>Item {i + 1}</strong>
              <label>Description<input required maxLength={240} readOnly={!!l.requisition_line_id} value={l.description} onChange={e => updateLine(l.id, { description: e.target.value })} /></label>
              <label>Quantity<input required type="number" min="0.001" step="0.001" readOnly={!!quote} value={l.quantity} onChange={e => updateLine(l.id, { quantity: e.target.value })} /></label>
              <label>Unit of measure<input required maxLength={30} readOnly={!!l.requisition_line_id} value={l.unit_of_measure} onChange={e => updateLine(l.id, { unit_of_measure: e.target.value })} /></label>
              <label>Unit price (INR)<input required type="number" min="0" step="0.01" readOnly={!!quote} value={l.unit_price} onChange={e => updateLine(l.id, { unit_price: e.target.value })} /></label>
              {!req && lines.length > 1 && <button type="button" className="inv-secondary" onClick={() => setLines(v => v.filter(x => x.id !== l.id))}>Remove item</button>}
            </div>)}
            {!req && <button type="button" className="inv-secondary" onClick={() => setLines(v => [...v, blankLine()])}>Add item</button>}
          </fieldset>
          <p className="po-total">Order total <strong>{money(total(lines))}</strong></p>
          {optionsLoading && <p role="status">Loading order references...</p>}
          {optionsError && <p role="alert" className="inv-error">{optionsError}</p>}
          {formError && <p role="alert" className="inv-error">{formError}</p>}
          <div className="inv-filter-actions"><button className="inv-primary" disabled={busy || optionsLoading || !lines.length}>Save draft order</button>
            <button type="button" className="inv-secondary" disabled={busy} onClick={() => setEditing(false)}>Cancel</button></div>
        </form>
      </section>}
      {selected && <section className="inv-panel supplier-editor" aria-label="Purchase order details">
        <div className="inv-request-section-heading"><div><h3>{selected.po_number}</h3><p>Purchase order details</p></div>
          <button className="inv-secondary" disabled={busy} onClick={() => { setSelected(null); setAction(null); }}>Close details</button></div>
        <dl className="supplier-details">{[["Supplier", selected.supplier_name || supplierName(selected.supplier_id)],
          ["Requisition", selected.requisition_number || "—"], ["Quotation", selected.quotation_reference || "—"],
          ["Status", label(selected.status)], ["Receipt status", label(selected.receipt_status)], ["Created", date(selected.created_at)],
          ["Decision notes", selected.decision_notes || "—"]].map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        <div className="inv-table-scroll"><table className="inv-request-table"><thead><tr><th>Item</th><th>Quantity</th><th>Unit price</th><th>Amount</th></tr></thead>
          <tbody>{selected.lines.map(l => <tr key={l.id}><td>{l.description}</td><td>{l.quantity} {l.unit_of_measure}</td><td>{money(Number(l.unit_price))}</td><td>{money(Number(l.quantity) * Number(l.unit_price))}</td></tr>)}</tbody></table></div>
        <p className="po-total">Order total <strong>{money(total(selected.lines))}</strong></p>
        {!action && <div className="inv-filter-actions">{actions.map(a => <button key={a} className={a === "submit" || a === "approve" ? "inv-primary" : "inv-secondary"} onClick={() => startAction(a)}>{label(a)} order</button>)}</div>}
        {action && <form className="supplier-form" onSubmit={perform}><p>{label(action)} this purchase order?</p>
          {action !== "submit" && <label>{action === "reject" ? "Rejection reason" : "Decision notes (optional)"}<input required={action === "reject"} maxLength={255} value={note} onChange={e => setNote(e.target.value)} /></label>}
          <div className="inv-filter-actions"><button className="inv-primary" disabled={busy || (action === "reject" && !note.trim())}>Confirm {action}</button>
            <button type="button" className="inv-secondary" disabled={busy} onClick={() => setAction(null)}>Back</button></div></form>}
        {formError && <p role="alert" className="inv-error">{formError}</p>}
      </section>}
      <section className="inv-panel supplier-directory"><div className="inv-request-section-heading"><div><h3>Purchase order register</h3><p>{count} orders in the authorized scope.</p></div>
        <button className="inv-secondary" onClick={() => setRevision(v => v + 1)}><RefreshCw size={14} /> Refresh</button></div>
        <div className="supplier-filter-form"><label>Status<select value={status} onChange={e => { setStatus(e.target.value); setPage(1); setSelected(null); }}>
          <option value="">All statuses</option>{statuses.map(s => <option key={s} value={s}>{label(s)}</option>)}</select></label></div>
        {loading ? <p role="status">Loading purchase orders...</p> : error ? <p role="alert" className="inv-error">{error}</p>
          : !rows.length ? <div className="inv-request-empty"><ClipboardList size={22} /><strong>No purchase orders found</strong><p>Change the filter or create a draft order.</p></div>
          : <div className="inv-table-scroll"><table className="inv-request-table po-register"><thead><tr><th>Order</th><th>Supplier</th><th>Status</th><th>Receipt</th><th>Created</th><th>Action</th></tr></thead>
            <tbody>{rows.map(o => <tr key={o.id}><td data-label="Order"><strong>{o.po_number}</strong></td>
              <td data-label="Supplier">{o.supplier_name || supplierName(o.supplier_id)}</td><td data-label="Status"><span className={"inv-status " + (o.status === "approved" ? "inv-status-ok" : "")}>{label(o.status)}</span></td>
              <td data-label="Receipt">{label(o.receipt_status)}</td><td data-label="Created">{date(o.created_at)}</td>
              <td data-label="Action"><button className="inv-secondary" onClick={() => detail(o)}>Details</button></td></tr>)}</tbody></table></div>}
        {!loading && !error && pages > 1 && <div className="inv-report-pagination"><span>Page {page} of {pages}</span><div className="inv-filter-actions">
          <button className="inv-secondary" disabled={page <= 1} onClick={() => { setPage(p => p - 1); setSelected(null); }}>Previous</button>
          <button className="inv-secondary" disabled={page >= pages} onClick={() => { setPage(p => p + 1); setSelected(null); }}>Next</button></div></div>}
      </section>
    </>}
  </section>;
}
