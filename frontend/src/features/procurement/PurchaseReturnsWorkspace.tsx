import { useEffect, useRef, useState, type FormEvent } from "react";
import { PackageMinus, Plus, RefreshCw } from "lucide-react";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";

type Permission = { module_code: string; resource_code: string; action: string };
type ReturnLine = { id: string; goods_receipt_line_id: string; description: string; return_source: string; quantity_returned: string; unit_price: string; reason: string; inventory_reversed: boolean; inventory_movement_number: string | null };
type ReturnRecord = { id: string; return_number: string; grn_number: string; po_number: string; supplier_name: string; status: string; reason: string; dispatch_reference: string; dispatched_at: string | null; created_at: string; lines: ReturnLine[] };
type Receipt = { id: string; grn_number: string; po_number: string; supplier_name: string; lines: { inspection_status: string }[] };
type Option = { id: string; description: string; unit_of_measure: string; sources: Record<string, string> };
type Entry = { source: string; quantity: string; reason: string };
const label = (s: string) => s.replaceAll("_", " ").replace(/^./, c => c.toUpperCase());
const date = (v: string | null) => v ? new Date(v).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : "—";
const errorText = (e: unknown) => (e as ApiErrorEnvelope)?.error?.message || (e instanceof Error ? e.message : "The purchase return request could not be completed.");

async function allReceipts(signal: AbortSignal): Promise<Receipt[]> {
  const rows: Receipt[] = []; let page = 1, pages = 1;
  do {
    const r = await apiRequestLive<Receipt[]>(`/procurement/goods-receipts/?page=${page}&page_size=100`, { signal });
    if (Array.isArray(r.data)) rows.push(...r.data.filter(x => x.lines.some(l => l.inspection_status !== "pending")));
    pages = Number(r.meta.pagination?.total_pages || 1); page++;
  } while (page <= pages && !signal.aborted);
  return rows;
}

export function PurchaseReturnsWorkspace({ permissions }: { permissions: readonly Permission[] }) {
  const can = (resource: string, action: string) => permissions.some(p => p.module_code === "FR-PRO" && p.resource_code === resource && p.action === action);
  const view = can("returns", "view"), create = (can("returns", "create") || can("goods_receipts", "create")) && can("goods_receipts", "view");
  const dispatch = can("returns", "update") || can("goods_receipts", "create");
  const [rows, setRows] = useState<ReturnRecord[]>([]), [status, setStatus] = useState(""), [page, setPage] = useState(1), [pages, setPages] = useState(1), [count, setCount] = useState(0), [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(false), [error, setError] = useState(""), [notice, setNotice] = useState("");
  const [editing, setEditing] = useState(false), [selected, setSelected] = useState<ReturnRecord | null>(null), [confirm, setConfirm] = useState(false), [reference, setReference] = useState("");
  const [receipts, setReceipts] = useState<Receipt[]>([]), [receiptId, setReceiptId] = useState(""), [options, setOptions] = useState<Option[]>([]), [entries, setEntries] = useState<Record<string, Entry>>({});
  const [reason, setReason] = useState(""), [formError, setFormError] = useState(""), [optionsLoading, setOptionsLoading] = useState(false), [busy, setBusy] = useState(false);
  const key = useRef(crypto.randomUUID());
  useEffect(() => {
    if (!view) return;
    const c = new AbortController(), q = new URLSearchParams({ page: String(page), page_size: "25" });
    if (status) q.set("status", status);
    setLoading(true); setError(""); setRows([]);
    void apiRequestLive<ReturnRecord[]>("/procurement/returns/?" + q, { signal: c.signal }).then(r => {
      if (c.signal.aborted) return;
      const data = Array.isArray(r.data) ? r.data : []; setRows(data);
      setPages(Number(r.meta.pagination?.total_pages || 1)); setCount(Number(r.meta.pagination?.count ?? data.length));
    }).catch(e => { if (!c.signal.aborted) setError(errorText(e)); }).finally(() => { if (!c.signal.aborted) setLoading(false); });
    return () => c.abort();
  }, [view, status, page, revision]);
  useEffect(() => {
    if (!editing) return;
    const c = new AbortController(); setOptionsLoading(true); setReceipts([]);
    void allReceipts(c.signal).then(r => { if (!c.signal.aborted) setReceipts(r); })
      .catch(e => { if (!c.signal.aborted) setFormError(errorText(e)); })
      .finally(() => { if (!c.signal.aborted) setOptionsLoading(false); });
    return () => c.abort();
  }, [editing]);
  useEffect(() => {
    setOptions([]); setEntries({});
    if (!editing || !receiptId) return;
    const c = new AbortController(); setOptionsLoading(true); setFormError("");
    void apiRequestLive<Option[]>(`/procurement/goods-receipts/${receiptId}/return-options/`, { signal: c.signal })
      .then(r => { if (!c.signal.aborted) setOptions(r.data); })
      .catch(e => { if (!c.signal.aborted) setFormError(errorText(e)); })
      .finally(() => { if (!c.signal.aborted) setOptionsLoading(false); });
    return () => c.abort();
  }, [editing, receiptId]);
  function openNew() {
    setEditing(true); setSelected(null); setConfirm(false); setReceiptId(""); setReason(""); setFormError(""); setNotice(""); key.current = crypto.randomUUID();
  }
  function update(id: string, patch: Partial<Entry>) {
    setEntries(old => ({ ...old, [id]: { ...(old[id] || { source: "", quantity: "", reason: "" }), ...patch } }));
  }
  async function save(e: FormEvent) {
    e.preventDefault(); if (busy) return;
    const lines = Object.entries(entries).filter(([, v]) => v.source && Number(v.quantity) > 0);
    if (!receiptId || !reason.trim() || !lines.length || lines.some(([id,v]) => Number(v.quantity) > Number(options.find(o => o.id === id)?.sources[v.source] || 0))) {
      setFormError("Choose a receipt, provide a reason and enter quantities within the available amounts."); return;
    }
    setBusy(true); setFormError("");
    try {
      await apiRequestLive("/procurement/returns/", { method: "POST", headers: { "Idempotency-Key": key.current },
        body: JSON.stringify({ goods_receipt_id: receiptId, reason: reason.trim(), lines: lines.map(([id,v]) => ({ goods_receipt_line_id: id, return_source: v.source, quantity_returned: v.quantity, reason: v.reason.trim() })) }) });
      setEditing(false); setNotice("Purchase return saved as a draft."); setStatus(""); setPage(1); setRevision(v => v + 1);
    } catch (e) { setFormError(errorText(e)); } finally { setBusy(false); }
  }
  async function send(e: FormEvent) {
    e.preventDefault(); if (!selected || busy) return;
    setBusy(true); setFormError("");
    try {
      const r = await apiRequestLive<ReturnRecord>(`/procurement/returns/${selected.id}/dispatch/`, { method: "POST", headers: { "Idempotency-Key": key.current }, body: JSON.stringify({ dispatch_reference: reference.trim() }) });
      setSelected(r.data); setConfirm(false); setNotice("Purchase return dispatched."); setRevision(v => v + 1);
    } catch (e) { setFormError(errorText(e)); } finally { setBusy(false); }
  }
  return <section className="inv-requests prt-workspace" aria-label="Purchase returns">
    <header className="inv-overview-header"><div className="inv-header-title"><span className="inv-header-icon"><PackageMinus size={23} aria-hidden="true" /></span>
      <div><div className="inv-eyebrow">Supply chain / Procurement</div><h2>Purchase returns</h2><p>Manage supplier returns for inspected goods and track dispatch.</p></div></div>
      {view && create && <button className="inv-primary" onClick={openNew}><Plus size={16} /> Create return</button>}</header>
    {!view ? <div className="inv-request-empty">Purchase return viewing permission is required.</div> : <>
      {notice && <p role="status" className="inv-notice">{notice}</p>}
      {editing && <section className="inv-panel supplier-editor" aria-label="Create return"><div className="inv-request-section-heading"><div><h3>Create purchase return</h3><p>Select an inspected receipt and the quantities to return.</p></div>
        <button className="inv-secondary" disabled={busy} onClick={() => setEditing(false)}>Close</button></div>
        <form className="supplier-form" onSubmit={save}><fieldset><legend>Return details</legend>
          <label>Goods receipt<select required value={receiptId} onChange={e => setReceiptId(e.target.value)}><option value="">Select inspected receipt</option>
            {receipts.map(r => <option key={r.id} value={r.id}>{r.grn_number} · {r.po_number} · {r.supplier_name}</option>)}</select>
            {!optionsLoading && !receipts.length && <small>No inspected receipts are available in your authorized scope.</small>}</label>
          <label>Return reason<input required maxLength={255} value={reason} onChange={e => setReason(e.target.value)} /></label></fieldset>
          <fieldset><legend>Returnable items</legend>{optionsLoading ? <p role="status">Loading receipt items…</p> : !receiptId ? <p>Select a receipt to view returnable items.</p> : !options.length ? <p>No returnable quantities remain on this receipt.</p> : options.map(o => <div className="prt-line" key={o.id}>
            <strong>{o.description}</strong><div className="prt-fields"><label>Return source<select value={entries[o.id]?.source || ""} onChange={e => update(o.id, { source: e.target.value, quantity: "" })}>
              <option value="">Leave out</option>{Object.keys(o.sources).map(s => <option key={s} value={s}>{label(s)} · {o.sources[s]} {o.unit_of_measure} available</option>)}</select></label>
              {entries[o.id]?.source && <><label>Return quantity<input required type="number" min="0.001" step="0.001" max={o.sources[entries[o.id].source]} value={entries[o.id].quantity} onChange={e => update(o.id, { quantity: e.target.value })} /></label>
                <label>Line reason<input maxLength={255} value={entries[o.id].reason} onChange={e => update(o.id, { reason: e.target.value })} /></label></>}</div></div>)}</fieldset>
          {formError && <p role="alert" className="inv-error">{formError}</p>}
          <div className="inv-filter-actions"><button className="inv-primary" disabled={busy || optionsLoading || !Object.values(entries).some(v => v.source && Number(v.quantity) > 0)}>Save draft</button>
            <button type="button" className="inv-secondary" disabled={busy} onClick={() => setEditing(false)}>Cancel</button></div></form></section>}
      {selected && <section className="inv-panel supplier-editor" aria-label="Purchase return details"><div className="inv-request-section-heading"><div><h3>{selected.return_number}</h3><p>{label(selected.status)}</p></div>
        <button className="inv-secondary" disabled={busy} onClick={() => { setSelected(null); setConfirm(false); }}>Close details</button></div>
        <dl className="supplier-details">{[["Supplier", selected.supplier_name], ["Purchase order", selected.po_number], ["Goods receipt", selected.grn_number], ["Reason", selected.reason], ["Dispatch reference", selected.dispatch_reference || "—"], ["Dispatched", date(selected.dispatched_at)]].map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        <div className="inv-table-scroll"><table className="inv-request-table prt-register"><thead><tr><th>Item</th><th>Source</th><th>Quantity</th><th>Inventory</th></tr></thead><tbody>
          {selected.lines.map(l => <tr key={l.id}><td>{l.description}</td><td>{label(l.return_source)}</td><td>{l.quantity_returned}</td><td>{l.inventory_reversed ? l.inventory_movement_number || "Reversed" : "No reversal recorded"}</td></tr>)}</tbody></table></div>
        {dispatch && selected.status === "draft" && (!confirm ? <div className="inv-filter-actions"><button className="inv-primary" onClick={() => { setConfirm(true); setReference(""); setFormError(""); key.current = crypto.randomUUID(); }}>Dispatch return</button></div> :
          <form className="supplier-form" onSubmit={send}><p>Confirm dispatch to the supplier. Accepted stock will be reversed through Inventory where applicable.</p>
            <label>Dispatch reference<input maxLength={100} value={reference} onChange={e => setReference(e.target.value)} /></label>
            {formError && <p role="alert" className="inv-error">{formError}</p>}
            <div className="inv-filter-actions"><button className="inv-primary" disabled={busy}>Confirm dispatch</button><button type="button" className="inv-secondary" disabled={busy} onClick={() => setConfirm(false)}>Back</button></div></form>)}
      </section>}
      <section className="inv-panel supplier-directory"><div className="inv-request-section-heading"><div><h3>Return register</h3><p>{count} returns in the authorized scope.</p></div>
        <button className="inv-secondary" onClick={() => setRevision(v => v + 1)}><RefreshCw size={14} /> Refresh</button></div>
        <div className="supplier-filter-form"><label>Status<select value={status} onChange={e => { setStatus(e.target.value); setPage(1); setSelected(null); }}>
          <option value="">All statuses</option>{["draft", "dispatched", "acknowledged"].map(s => <option key={s} value={s}>{label(s)}</option>)}</select></label></div>
        {loading ? <p role="status">Loading returns…</p> : error ? <p role="alert" className="inv-error">{error}</p> : !rows.length ? <div className="inv-request-empty"><PackageMinus size={22} /><strong>No purchase returns found</strong><p>Change the filter or create a return from an inspected receipt.</p></div> :
          <div className="inv-table-scroll"><table className="inv-request-table prt-register"><thead><tr><th>Return</th><th>Supplier</th><th>Receipt / order</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>{rows.map(r => <tr key={r.id}><td data-label="Return"><strong>{r.return_number}</strong><small>{date(r.created_at)}</small></td><td data-label="Supplier">{r.supplier_name}</td>
              <td data-label="Receipt / order">{r.grn_number}<small>{r.po_number}</small></td><td data-label="Status"><span className="inv-status">{label(r.status)}</span></td>
              <td data-label="Action"><button className="inv-secondary" onClick={() => { setSelected(r); setEditing(false); setConfirm(false); setNotice(""); setFormError(""); }}>Details</button></td></tr>)}</tbody></table></div>}
        {!loading && !error && pages > 1 && <div className="inv-report-pagination"><span>Page {page} of {pages}</span><div className="inv-filter-actions">
          <button className="inv-secondary" disabled={page <= 1} onClick={() => { setPage(p => p - 1); setSelected(null); }}>Previous</button>
          <button className="inv-secondary" disabled={page >= pages} onClick={() => { setPage(p => p + 1); setSelected(null); }}>Next</button></div></div>}
      </section>
    </>}
  </section>;
}
