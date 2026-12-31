import { useEffect, useRef, useState, type FormEvent } from "react";
import { PackageCheck, Plus, RefreshCw } from "lucide-react";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";

type Permission = { module_code: string; resource_code: string; action: string };
type Order = { id: string; po_number: string; supplier_name: string; receipt_status: string; target_store_id: string | null;
  lines: { id: string; description: string; quantity: string; unit_of_measure: string; inventory_item_id: string | null }[] };
type Store = { id: string; store_code: string; name: string };
type ReceiptLine = { id: string; purchase_order_line_id: string; inventory_item_id: string | null; description: string;
  quantity_received: string; accepted_quantity: string; rejected_quantity: string; quarantined_quantity: string;
  inspection_status: string; inspection_note: string; batch_number: string; expiry_date: string | null;
  inventory_posted: boolean; inventory_movement_number: string | null };
type Receipt = { id: string; grn_number: string; purchase_order_id: string; po_number: string; supplier_name: string;
  target_store_id: string | null; target_store_name: string | null; delivery_reference: string; received_at: string; lines: ReceiptLine[] };
type Entry = { id: string; description: string; unit: string; remaining: number; quantity: string; batch: string; expiry: string };
type Result = { result: string; accepted: string; rejected: string; quarantined: string; note: string };
const resultOptions = ["passed", "partially_accepted", "quarantined", "rejected"];
const label = (s: string) => s.replaceAll("_", " ").replace(/^./, c => c.toUpperCase());
const date = (v: string) => v ? new Date(v).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : "—";
const localNow = () => { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0,16); };
const errorText = (e: unknown) => (e as ApiErrorEnvelope)?.error?.message || (e instanceof Error ? e.message : "The goods receipt request could not be completed.");
const state = (r: Receipt) => r.lines.every(l => l.inventory_posted || Number(l.accepted_quantity) === 0 && l.inspection_status !== "pending") && r.lines.some(l => l.inventory_posted) ? "Posted"
  : r.lines.some(l => l.inspection_status === "pending") ? (r.lines.some(l => l.inspection_status !== "pending") ? "Partly inspected" : "Awaiting inspection")
  : r.lines.some(l => Number(l.accepted_quantity) > 0 && !l.inventory_posted) ? "Awaiting inventory posting" : "Inspected";

async function allPages<T>(path: string, signal: AbortSignal): Promise<T[]> {
  const rows: T[] = []; let page = 1, pages = 1;
  do {
    const r = await apiRequestLive<T[]>(path + (path.includes("?") ? "&" : "?") + "page=" + page + "&page_size=100", { signal });
    if (Array.isArray(r.data)) rows.push(...r.data);
    pages = Number(r.meta.pagination?.total_pages || 1); page++;
  } while (page <= pages && !signal.aborted);
  return rows;
}

export function GoodsReceiptsWorkspace({ permissions }: { permissions: readonly Permission[] }) {
  const can = (resource: string, action: string) => permissions.some(p => p.module_code === "FR-PRO" && p.resource_code === resource && p.action === action);
  const view = can("goods_receipts", "view"), create = can("goods_receipts", "create"), inspect = can("inspections", "create");
  const orderView = can("purchase_orders", "view");
  const [rows, setRows] = useState<Receipt[]>([]), [page, setPage] = useState(1), [pages, setPages] = useState(1), [count, setCount] = useState(0);
  const [filter, setFilter] = useState(""), [revision, setRevision] = useState(0), [loading, setLoading] = useState(false), [error, setError] = useState("");
  const [editing, setEditing] = useState(false), [selected, setSelected] = useState<Receipt | null>(null), [mode, setMode] = useState<"inspect" | "post" | null>(null);
  const [orders, setOrders] = useState<Order[]>([]), [stores, setStores] = useState<Store[]>([]), [orderId, setOrderId] = useState(""), [store, setStore] = useState("");
  const [reference, setReference] = useState(""), [received, setReceived] = useState(""), [entries, setEntries] = useState<Entry[]>([]);
  const [results, setResults] = useState<Record<string, Result>>({}), [optionsLoading, setOptionsLoading] = useState(false), [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState(""), [notice, setNotice] = useState("");
  const key = useRef(crypto.randomUUID()), actionKey = useRef(crypto.randomUUID());
  const orderRequest = useRef<AbortController | null>(null);
  useEffect(() => () => orderRequest.current?.abort(), []);

  useEffect(() => {
    if (!view) return;
    const c = new AbortController(), q = new URLSearchParams({ page: String(page), page_size: "25" });
    if (filter) q.set("inspection_status", filter);
    setLoading(true); setError(""); setRows([]);
    void apiRequestLive<Receipt[]>("/procurement/goods-receipts/?" + q, { signal: c.signal }).then(r => {
      if (c.signal.aborted) return;
      const data = Array.isArray(r.data) ? r.data : [];
      setRows(data); setPages(Number(r.meta.pagination?.total_pages || 1)); setCount(Number(r.meta.pagination?.count ?? data.length));
    }).catch(e => { if (!c.signal.aborted) setError(errorText(e)); }).finally(() => { if (!c.signal.aborted) setLoading(false); });
    return () => c.abort();
  }, [view, page, filter, revision]);

  useEffect(() => {
    if (!editing) return;
    const c = new AbortController(); setOptionsLoading(true); setFormError(""); setOrders([]); setStores([]);
    const tasks = [
      orderView ? allPages<Order>("/procurement/orders/?status=approved", c.signal).then(v => { if (!c.signal.aborted) setOrders(v.filter(o => o.receipt_status !== "received")); }) : Promise.reject(new Error("Purchase order viewing permission is required.")),
      apiRequestLive<Store[]>("/procurement/goods-receipt-stores/", { signal: c.signal }).then(r => { if (!c.signal.aborted) setStores(r.data); }),
    ];
    void Promise.allSettled(tasks).then(v => {
      if (c.signal.aborted) return;
      setFormError(v.filter((x): x is PromiseRejectedResult => x.status === "rejected").map(x => errorText(x.reason)).join(" ")); setOptionsLoading(false);
    });
    return () => c.abort();
  }, [editing, orderView]);

  function openNew() {
    orderRequest.current?.abort();
    setEditing(true); setSelected(null); setMode(null); setNotice(""); setFormError(""); setOrderId(""); setStore(""); setReference(""); setReceived(localNow()); setEntries([]);
    key.current = crypto.randomUUID();
  }
  async function chooseOrder(id: string) {
    orderRequest.current?.abort();
    const controller = new AbortController();
    orderRequest.current = controller;
    setOptionsLoading(false);
    setOrderId(id); setEntries([]); setFormError(""); setStore(orders.find(o => o.id === id)?.target_store_id || "");
    if (!id) return;
    setOptionsLoading(true);
    const order = orders.find(o => o.id === id);
    try {
      const previous = await allPages<Receipt>("/procurement/goods-receipts/?purchase_order_id=" + id, controller.signal);
      if (controller.signal.aborted) return;
      const amounts = new Map<string, number>();
      previous.flatMap(r => r.lines).forEach(l => amounts.set(l.purchase_order_line_id, (amounts.get(l.purchase_order_line_id) || 0) + Number(l.quantity_received)));
      setEntries((order?.lines || []).map(l => {
        const remaining = Math.max(0, Number(l.quantity) - (amounts.get(l.id) || 0));
        return { id: l.id, description: l.description, unit: l.unit_of_measure, remaining, quantity: "", batch: "", expiry: "" };
      }).filter(l => l.remaining > 0));
    } catch (e) { if (!controller.signal.aborted) setFormError(errorText(e)); } finally { if (!controller.signal.aborted) setOptionsLoading(false); }
  }
  function updateEntry(id: string, patch: Partial<Entry>) { setEntries(v => v.map(l => l.id === id ? { ...l, ...patch } : l)); }
  async function save(e: FormEvent) {
    e.preventDefault(); const included = entries.filter(l => Number(l.quantity) > 0);
    if (busy || !orderId || !included.length || included.some(l => Number(l.quantity) > l.remaining + 0.000001)) { setFormError("Enter received quantities within the remaining order quantities."); return; }
    setBusy(true); setFormError("");
    try {
      await apiRequestLive("/procurement/goods-receipts/", { method: "POST", headers: { "Idempotency-Key": key.current },
        body: JSON.stringify({ purchase_order_id: orderId, target_store_id: store || null, delivery_reference: reference.trim(),
          received_at: new Date(received).toISOString(), lines: included.map(l => ({ purchase_order_line_id: l.id, quantity_received: l.quantity, batch_number: l.batch, expiry_date: l.expiry || null })) }) });
      setEditing(false); setNotice("Goods receipt recorded. Inspection is pending."); setFilter(""); setPage(1); setRevision(v => v + 1);
    } catch (e) { setFormError(errorText(e)); } finally { setBusy(false); }
  }
  function detail(r: Receipt) { setSelected(r); setEditing(false); setMode(null); setFormError(""); setNotice(""); }
  function start(m: "inspect" | "post") {
    setMode(m); setFormError(""); actionKey.current = crypto.randomUUID();
    setResults(Object.fromEntries((selected?.lines || []).filter(l => l.inspection_status === "pending").map(l => [l.id, { result: "", accepted: "", rejected: "", quarantined: "", note: "" }])));
  }
  function updateResult(id: string, patch: Partial<Result>) { setResults(v => ({ ...v, [id]: { ...v[id], ...patch } })); }
  async function perform(e: FormEvent) {
    e.preventDefault(); if (!selected || !mode || busy) return;
    const lines = Object.entries(results).filter(([,v]) => v.result).map(([id,v]) => ({ receipt_line_id: id, result: v.result, note: v.note,
      ...(v.result === "partially_accepted" ? { accepted_quantity: v.accepted || "0", rejected_quantity: v.rejected || "0", quarantined_quantity: v.quarantined || "0" } : {}) }));
    if (mode === "inspect" && !lines.length) { setFormError("Choose at least one inspection result."); return; }
    setBusy(true); setFormError("");
    try {
      const r = await apiRequestLive<Receipt>("/procurement/goods-receipts/" + selected.id + "/" + (mode === "inspect" ? "inspect" : "post-inventory") + "/", {
        method: "POST", headers: { "Idempotency-Key": actionKey.current }, body: JSON.stringify(mode === "inspect" ? { lines, post_to_inventory: false } : {}) });
      setSelected(r.data); setNotice(mode === "inspect" ? "Inspection recorded." : "Accepted quantities posted to Inventory."); setMode(null); setRevision(v => v + 1);
    } catch (e) { setFormError(errorText(e)); } finally { setBusy(false); }
  }
  const pending = selected?.lines.some(l => l.inspection_status === "pending");
  const unposted = selected?.lines.filter(l => Number(l.accepted_quantity) > 0 && !l.inventory_posted) || [];
  const canPost = !!selected?.target_store_id && unposted.length > 0 && unposted.every(l => !!l.inventory_item_id);
  return <section className="inv-requests grn-workspace" aria-label="Goods receipts">
    <header className="inv-overview-header"><div className="inv-header-title"><span className="inv-header-icon"><PackageCheck size={23} aria-hidden="true" /></span>
      <div><div className="inv-eyebrow">Supply chain / Procurement</div><h2>Goods receipts</h2><p>Record deliveries, inspect items and track inventory posting.</p></div></div>
      {view && create && <button className="inv-primary" onClick={openNew}><Plus size={16} /> Record receipt</button>}</header>
    {!view ? <div className="inv-request-empty">Goods receipt viewing permission is required.</div> : <>
      {notice && <p role="status" className="inv-notice">{notice}</p>}
      {editing && <section className="inv-panel supplier-editor" aria-label="Record receipt">
        <div className="inv-request-section-heading"><div><h3>Record goods receipt</h3><p>Select an approved order and enter actual delivered quantities.</p></div>
          <button className="inv-secondary" disabled={busy} onClick={() => setEditing(false)}>Close</button></div>
        <form className="supplier-form" onSubmit={save}>
          <fieldset><legend>Delivery details</legend>
            <label>Purchase order<select required value={orderId} disabled={busy} onChange={e => void chooseOrder(e.target.value)}><option value="">Select approved order</option>
              {orders.map(o => <option key={o.id} value={o.id}>{o.po_number} · {o.supplier_name}</option>)}</select></label>
            <label>Target store<select value={store} onChange={e => setStore(e.target.value)}><option value="">No store selected</option>
              {stores.map(s => <option key={s.id} value={s.id}>{s.store_code} · {s.name}</option>)}</select></label>
            <label>Delivery reference<input maxLength={100} value={reference} onChange={e => setReference(e.target.value)} /></label>
            <label>Received at<input required type="datetime-local" value={received} onChange={e => setReceived(e.target.value)} /></label>
          </fieldset>
          <fieldset><legend>Received items</legend>{!orderId && <p>Select an order to view outstanding quantities.</p>}
            {orderId && !optionsLoading && !entries.length && <p>No outstanding quantities available.</p>}
            {entries.map(l => <div key={l.id} className="grn-line-editor"><strong>{l.description}</strong><span>Remaining {l.remaining.toFixed(3)} {l.unit}</span>
              <label>Received quantity<input type="number" min="0" max={l.remaining} step="0.001" value={l.quantity} onChange={e => updateEntry(l.id, { quantity: e.target.value })} /></label>
              <label>Batch number<input maxLength={80} value={l.batch} onChange={e => updateEntry(l.id, { batch: e.target.value })} /></label>
              <label>Expiry date<input type="date" value={l.expiry} onChange={e => updateEntry(l.id, { expiry: e.target.value })} /></label></div>)}</fieldset>
          {optionsLoading && <p role="status">Loading order references...</p>}
          {formError && <p role="alert" className="inv-error">{formError}</p>}
          <div className="inv-filter-actions"><button className="inv-primary" disabled={busy || optionsLoading || !entries.some(l => Number(l.quantity) > 0)}>Save receipt</button>
            <button type="button" className="inv-secondary" disabled={busy} onClick={() => setEditing(false)}>Cancel</button></div>
        </form>
      </section>}
      {selected && <section className="inv-panel supplier-editor" aria-label="Goods receipt details">
        <div className="inv-request-section-heading"><div><h3>{selected.grn_number}</h3><p>{state(selected)}</p></div>
          <button className="inv-secondary" disabled={busy} onClick={() => { setSelected(null); setMode(null); }}>Close details</button></div>
        <dl className="supplier-details">{[["Purchase order", selected.po_number], ["Supplier", selected.supplier_name], ["Store", selected.target_store_name || "—"],
          ["Received", date(selected.received_at)], ["Delivery reference", selected.delivery_reference || "—"]].map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        <div className="inv-table-scroll"><table className="inv-request-table"><thead><tr><th>Item</th><th>Received</th><th>Inspection</th><th>Accepted</th><th>Inventory</th></tr></thead>
          <tbody>{selected.lines.map(l => <tr key={l.id}><td>{l.description}</td><td>{l.quantity_received}</td><td>{label(l.inspection_status)}</td>
            <td>{l.accepted_quantity}</td><td>{l.inventory_posted ? l.inventory_movement_number || "Posted" : "Not posted"}</td></tr>)}</tbody></table></div>
        {!mode && <div className="inv-filter-actions">
          {inspect && pending && <button className="inv-primary" onClick={() => start("inspect")}>Record inspection</button>}
          {create && unposted.length > 0 && <button className="inv-secondary" disabled={!canPost} onClick={() => start("post")}>Post to Inventory</button>}
          {create && unposted.length > 0 && !canPost && <p>Posting requires a target store and inventory-linked order lines.</p>}
        </div>}
        {mode && <form className="supplier-form" onSubmit={perform}>
          {mode === "inspect" ? <><h4>Inspection results</h4><p>Record results for the lines inspected. Inventory posting is a separate step.</p>
            {selected.lines.filter(l => l.inspection_status === "pending").map(l => <fieldset key={l.id}><legend>{l.description} · {l.quantity_received} received</legend>
              <label>Result<select value={results[l.id]?.result || ""} onChange={e => updateResult(l.id, { result: e.target.value })}><option value="">Leave pending</option>
                {resultOptions.map(v => <option key={v} value={v}>{label(v)}</option>)}</select></label>
              {results[l.id]?.result === "partially_accepted" && (["accepted", "rejected", "quarantined"] as const).map(k =>
                <label key={k}>{label(k)} quantity<input type="number" min="0" max={l.quantity_received} step="0.001" value={results[l.id][k]} onChange={e => updateResult(l.id, { [k]: e.target.value })} /></label>)}
              <label>Inspection note<input value={results[l.id]?.note || ""} onChange={e => updateResult(l.id, { note: e.target.value })} /></label>
            </fieldset>)}</> : <p>Post accepted quantities to the linked inventory store? This records stock movements.</p>}
          <div className="inv-filter-actions"><button className="inv-primary" disabled={busy}>Confirm {mode === "inspect" ? "inspection" : "posting"}</button>
            <button type="button" className="inv-secondary" disabled={busy} onClick={() => setMode(null)}>Back</button></div>
        </form>}
        {formError && <p role="alert" className="inv-error">{formError}</p>}
      </section>}
      <section className="inv-panel supplier-directory"><div className="inv-request-section-heading"><div><h3>Receipt register</h3><p>{count} receipts in the authorized scope.</p></div>
        <button className="inv-secondary" onClick={() => setRevision(v => v + 1)}><RefreshCw size={14} /> Refresh</button></div>
        <div className="supplier-filter-form"><label>Line inspection<select value={filter} onChange={e => { setFilter(e.target.value); setPage(1); setSelected(null); }}>
          <option value="">All results</option>{["pending", ...resultOptions].map(v => <option key={v} value={v}>{label(v)}</option>)}</select></label></div>
        {loading ? <p role="status">Loading receipts...</p> : error ? <p role="alert" className="inv-error">{error}</p>
          : !rows.length ? <div className="inv-request-empty"><PackageCheck size={22} /><strong>No receipts found</strong><p>Change the filter or record a delivery.</p></div>
          : <div className="inv-table-scroll"><table className="inv-request-table grn-register"><thead><tr><th>Receipt</th><th>Order / supplier</th><th>Received</th><th>Progress</th><th>Action</th></tr></thead>
            <tbody>{rows.map(r => <tr key={r.id}><td data-label="Receipt"><strong>{r.grn_number}</strong></td><td data-label="Order / supplier">{r.po_number}<small>{r.supplier_name}</small></td>
              <td data-label="Received">{date(r.received_at)}</td><td data-label="Progress"><span className="inv-status">{state(r)}</span></td>
              <td data-label="Action"><button className="inv-secondary" onClick={() => detail(r)}>Details</button></td></tr>)}</tbody></table></div>}
        {!loading && !error && pages > 1 && <div className="inv-report-pagination"><span>Page {page} of {pages}</span><div className="inv-filter-actions">
          <button className="inv-secondary" disabled={page <= 1} onClick={() => { setPage(p => p - 1); setSelected(null); }}>Previous</button>
          <button className="inv-secondary" disabled={page >= pages} onClick={() => { setPage(p => p + 1); setSelected(null); }}>Next</button></div></div>}
      </section>
    </>}
  </section>;
}
