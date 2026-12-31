import { useEffect, useRef, useState, type FormEvent } from "react";
import { FileText, Plus, RefreshCw } from "lucide-react";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";

type Permission = { module_code: string; resource_code: string; action: string };
type Line = { id: string; description: string; quantity: string; unit_price: string; unit_of_measure: string };
type Order = { id: string; po_number: string; supplier_name: string; lines: Line[] };
type Invoice = { id: string; invoice_number: string; invoice_date: string; supplier_name: string; po_number: string; purchase_order_id: string; submitted_amount: string; match_status: string; ap_handoff_status: string; lines: { id: string; description: string; invoiced_quantity: string; unit_price: string }[] };
type Match = { comparison_result: string; invoice_total: string; line_total: string; variances: string[]; lines: { purchase_order_line_id: string; description: string; ordered_quantity: string; received_quantity: string; net_accepted_quantity: string; invoiced_quantity: string; ordered_unit_price: string; invoiced_unit_price: string; line_variances: string[] }[] };
const label = (v: string) => v.replaceAll("_", " ").replace(/^./, c => c.toUpperCase());
const err = (e: unknown) => (e as ApiErrorEnvelope)?.error?.message || (e instanceof Error ? e.message : "The invoice request could not be completed.");

export function SupplierInvoicesWorkspace({ permissions }: { permissions: readonly Permission[] }) {
  const can = (resource: string, action: string) => permissions.some(p => p.module_code === "FR-PRO" && p.resource_code === resource && p.action === action);
  const view = can("supplier_invoices", "view"), create = can("supplier_invoices", "create"), handoff = create && can("supplier_invoices", "approve");
  const [rows, setRows] = useState<Invoice[]>([]), [page, setPage] = useState(1), [pages, setPages] = useState(1), [count, setCount] = useState(0), [revision, refresh] = useState(0);
  const [loading, setLoading] = useState(false), [error, setError] = useState(""), [notice, setNotice] = useState("");
  const [editing, setEditing] = useState(false), [orders, setOrders] = useState<Order[]>([]), [orderId, setOrderId] = useState(""), [orderLoading, setOrderLoading] = useState(false);
  const [number, setNumber] = useState(""), [date, setDate] = useState(""), [amount, setAmount] = useState("");
  const [entries, setEntries] = useState<Record<string, { quantity: string; price: string }>>({});
  const [selected, setSelected] = useState<Invoice | null>(null), [match, setMatch] = useState<Match | null>(null), [matching, setMatching] = useState(false);
  const [formError, setFormError] = useState(""), [busy, setBusy] = useState(false), [confirm, setConfirm] = useState(false), [notes, setNotes] = useState("");
  const key = useRef(crypto.randomUUID());
  const order = orders.find(o => o.id === orderId);
  useEffect(() => {
    if (!view) return;
    const c = new AbortController(); setLoading(true); setError(""); setRows([]);
    void apiRequestLive<Invoice[]>("/procurement/supplier-invoices/?page=" + page + "&page_size=25", { signal: c.signal }).then(r => {
      if (c.signal.aborted) return;
      const data = Array.isArray(r.data) ? r.data : []; setRows(data);
      setPages(Number(r.meta.pagination?.total_pages || 1)); setCount(Number(r.meta.pagination?.count ?? data.length));
    }).catch(e => { if (!c.signal.aborted) setError(err(e)); }).finally(() => { if (!c.signal.aborted) setLoading(false); });
    return () => c.abort();
  }, [view, page, revision]);
  useEffect(() => {
    if (!editing) return;
    const c = new AbortController(); setOrderLoading(true); setOrders([]);
    async function load() {
      const all: Order[] = []; let p = 1, total = 1;
      do {
        const r = await apiRequestLive<Order[]>("/procurement/orders/?page=" + p + "&page_size=100", { signal: c.signal });
        if (Array.isArray(r.data)) all.push(...r.data);
        total = Number(r.meta.pagination?.total_pages || 1); p++;
      } while (p <= total && !c.signal.aborted);
      if (!c.signal.aborted) setOrders(all);
    }
    void load().catch(e => { if (!c.signal.aborted) setFormError(err(e)); }).finally(() => { if (!c.signal.aborted) setOrderLoading(false); });
    return () => c.abort();
  }, [editing]);
  useEffect(() => {
    setMatch(null); setConfirm(false); setMatching(false);
    if (!selected) return;
    const c = new AbortController(); setMatching(true);
    void apiRequestLive<Match>("/procurement/supplier-invoices/" + selected.id + "/match/", { signal: c.signal })
      .then(r => { if (!c.signal.aborted) setMatch(r.data); })
      .catch(e => { if (!c.signal.aborted) setFormError(err(e)); })
      .finally(() => { if (!c.signal.aborted) setMatching(false); });
    return () => c.abort();
  }, [selected]);
  function openNew() {
    setEditing(true); setSelected(null); setOrderId(""); setEntries({}); setNumber(""); setDate(""); setAmount(""); setFormError(""); setNotice(""); key.current = crypto.randomUUID();
  }
  function changeOrder(id: string) {
    setOrderId(id); setEntries({}); setFormError("");
  }
  function update(id: string, patch: Partial<{ quantity: string; price: string }>) {
    setEntries(old => ({ ...old, [id]: { ...(old[id] || { quantity: "", price: "" }), ...patch } }));
  }
  async function save(e: FormEvent) {
    e.preventDefault(); if (busy) return;
    const lines = Object.entries(entries).filter(([,v]) => Number(v.quantity) > 0 && v.price !== "" && Number(v.price) >= 0);
    if (!orderId || !number.trim() || !date || amount === "" || !lines.length) { setFormError("Complete the invoice details and at least one item."); return; }
    setBusy(true); setFormError("");
    try {
      const r = await apiRequestLive<Invoice>("/procurement/supplier-invoices/", { method: "POST", headers: { "Idempotency-Key": key.current },
        body: JSON.stringify({ purchase_order_id: orderId, invoice_number: number.trim(), invoice_date: date, submitted_amount: amount,
          lines: lines.map(([id,v]) => ({ purchase_order_line_id: id, invoiced_quantity: v.quantity, unit_price: v.price })) }) });
      setEditing(false); setSelected(r.data); setNotice("Supplier invoice recorded."); setPage(1); refresh(x => x + 1);
    } catch (e) { setFormError(err(e)); } finally { setBusy(false); }
  }
  async function send(e: FormEvent) {
    e.preventDefault(); if (!selected || busy) return;
    setBusy(true); setFormError("");
    try {
      await apiRequestLive("/procurement/supplier-invoices/" + selected.id + "/handoff-ap/", { method: "POST",
        headers: { "Idempotency-Key": key.current }, body: JSON.stringify({ notes: notes.trim() }) });
      setSelected(null); setConfirm(false); setNotice("Invoice handed off for Finance AP integration."); refresh(x => x + 1);
    } catch (e) { setFormError(err(e)); } finally { setBusy(false); }
  }
  return <section className="inv-requests sinv-workspace" aria-label="Supplier invoices">
    <header className="inv-overview-header"><div className="inv-header-title"><span className="inv-header-icon"><FileText size={23} /></span>
      <div><div className="inv-eyebrow">Supply chain / Procurement</div><h2>Supplier invoices</h2><p>Record invoices, review three-way matching and track Finance AP handoff.</p></div></div>
      {view && create && <button className="inv-primary" onClick={openNew}><Plus size={16} /> Record invoice</button>}</header>
    {!view ? <div className="inv-request-empty">Supplier invoice viewing permission is required.</div> : <>
      {notice && <p role="status" className="inv-notice">{notice}</p>}
      {editing && <section className="inv-panel supplier-editor"><div className="inv-request-section-heading"><div><h3>Record supplier invoice</h3><p>Enter the supplier document details against a purchase order.</p></div>
        <button className="inv-secondary" disabled={busy} onClick={() => setEditing(false)}>Close</button></div>
        <form className="supplier-form" onSubmit={save}><fieldset><legend>Invoice details</legend><div className="sinv-fields">
          <label>Purchase order<select required value={orderId} onChange={e => changeOrder(e.target.value)}><option value="">{orderLoading ? "Loading orders…" : "Select purchase order"}</option>
            {orders.map(o => <option key={o.id} value={o.id}>{o.po_number} · {o.supplier_name}</option>)}</select></label>
          <label>Supplier invoice number<input required maxLength={100} value={number} onChange={e => setNumber(e.target.value)} /></label>
          <label>Invoice date<input required type="date" value={date} onChange={e => setDate(e.target.value)} /></label>
          <label>Submitted amount<input required type="number" min="0" step="0.01" value={amount} onChange={e => setAmount(e.target.value)} /></label></div>
          {!orderLoading && !orders.length && <p>No purchase orders are available in your authorized scope.</p>}</fieldset>
          <fieldset><legend>Invoice items</legend>{!order ? <p>Select a purchase order to view its items.</p> : order.lines.map(l => <div className="sinv-line" key={l.id}>
            <div><strong>{l.description}</strong><small>Ordered {l.quantity} {l.unit_of_measure} · Unit price {l.unit_price}</small></div>
            <div className="sinv-fields"><label>Invoiced quantity<input type="number" min="0.001" step="0.001" value={entries[l.id]?.quantity || ""} onChange={e => update(l.id, { quantity: e.target.value })} /></label>
            <label>Invoice unit price<input type="number" min="0" step="0.01" value={entries[l.id]?.price || ""} onChange={e => update(l.id, { price: e.target.value })} /></label></div></div>)}</fieldset>
          {formError && <p role="alert" className="inv-error">{formError}</p>}
          <div className="inv-filter-actions"><button className="inv-primary" disabled={busy || !order}>Record invoice</button><button type="button" className="inv-secondary" disabled={busy} onClick={() => setEditing(false)}>Cancel</button></div>
        </form></section>}
      {selected && <section className="inv-panel supplier-editor"><div className="inv-request-section-heading"><div><h3>{selected.invoice_number}</h3><p>{selected.supplier_name} · {selected.po_number}</p></div>
        <button className="inv-secondary" disabled={busy} onClick={() => { setSelected(null); setFormError(""); }}>Close details</button></div>
        <dl className="supplier-details">{[["Invoice date", selected.invoice_date], ["Submitted amount", selected.submitted_amount], ["AP status", label(selected.ap_handoff_status)]].map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        <h4>Three-way comparison</h4>{matching ? <p role="status">Checking order and receipt values…</p> : match && <>
          <p><span className="inv-status">{label(match.comparison_result)}</span> · Line total {match.line_total}</p>
          {!!match.variances.length && <ul>{match.variances.map((v,i) => <li key={i}>{label(v)}</li>)}</ul>}
          <div className="inv-table-scroll"><table className="inv-request-table"><thead><tr><th>Item</th><th>Ordered</th><th>Received</th><th>Net accepted</th><th>Invoiced</th><th>Unit price</th></tr></thead>
            <tbody>{match.lines.map(l => <tr key={l.purchase_order_line_id}><td>{l.description}</td><td>{l.ordered_quantity}</td><td>{l.received_quantity}</td><td>{l.net_accepted_quantity}</td><td>{l.invoiced_quantity}</td><td>{l.invoiced_unit_price} / {l.ordered_unit_price} ordered</td></tr>)}</tbody></table></div></>}
        {formError && <p role="alert" className="inv-error">{formError}</p>}
        {handoff && match?.comparison_result === "exact_match" && selected.ap_handoff_status === "not_posted" && (!confirm ?
          <div className="inv-filter-actions"><button className="inv-primary" onClick={() => { setConfirm(true); setNotes(""); key.current = crypto.randomUUID(); }}>Handoff to Finance AP</button></div> :
          <form className="supplier-form" onSubmit={send}><p>Confirm the exact-match invoice handoff. Finance integration processes the resulting record.</p>
            <label>Handoff notes<input value={notes} onChange={e => setNotes(e.target.value)} /></label>
            <div className="inv-filter-actions"><button className="inv-primary" disabled={busy}>Confirm handoff</button><button type="button" className="inv-secondary" onClick={() => setConfirm(false)}>Cancel</button></div></form>)}
      </section>}
      <section className="inv-panel supplier-directory"><div className="inv-request-section-heading"><div><h3>Invoice register</h3><p>{count} invoices in the authorized scope.</p></div>
        <button className="inv-secondary" onClick={() => refresh(x => x + 1)}><RefreshCw size={14} /> Refresh</button></div>
        {loading ? <p role="status">Loading invoices…</p> : error ? <p role="alert" className="inv-error">{error}</p> : !rows.length ?
          <div className="inv-request-empty"><FileText size={22} /><strong>No supplier invoices found</strong><p>Recorded invoices will appear here.</p></div> :
          <div className="inv-table-scroll"><table className="inv-request-table sinv-register"><thead><tr><th>Invoice</th><th>Supplier</th><th>Order</th><th>Amount</th><th>AP status</th><th>Action</th></tr></thead>
            <tbody>{rows.map(r => <tr key={r.id}><td><strong>{r.invoice_number}</strong><small>{r.invoice_date}</small></td><td>{r.supplier_name}</td><td>{r.po_number}</td><td>{r.submitted_amount}</td>
              <td><span className="inv-status">{label(r.ap_handoff_status)}</span></td><td><button className="inv-secondary" onClick={() => { setSelected(r); setEditing(false); setFormError(""); setNotice(""); }}>Review</button></td></tr>)}</tbody></table></div>}
        {!loading && !error && pages > 1 && <div className="inv-report-pagination"><span>Page {page} of {pages}</span><div className="inv-filter-actions">
          <button className="inv-secondary" disabled={page <= 1} onClick={() => { setPage(p => p - 1); setSelected(null); }}>Previous</button>
          <button className="inv-secondary" disabled={page >= pages} onClick={() => { setPage(p => p + 1); setSelected(null); }}>Next</button></div></div>}
      </section>
    </>}
  </section>;
}
