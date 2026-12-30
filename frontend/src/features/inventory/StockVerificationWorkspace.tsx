import { useEffect, useState, type FormEvent } from "react";
import { ClipboardCheck, Plus, RefreshCw } from "lucide-react";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";
import { activateVerification, createVerification, requestVerificationRecount, reviewVerification, submitVerification } from "./api";

type Permission = { module_code: string; resource_code: string; action: string };
type Line = { stock_batch_id: string; system_quantity: string; counted_quantity: string; variance_quantity: string; recount_quantity: string | null; expected_quantity: string };
type Verification = { id: string; verification_number: string; store_id: string; status: string; verification_type: string; counted_by_id: string; scheduled_for: string | null; created_at: string; lines: Line[] };
type Adjustment = { id: string; adjustment_number: string; store_id: string; stock_batch_id: string; adjustment_type: string; quantity_delta: string; status: string; reason: string; requested_by_id: string };
type Store = { id: string; store_code: string; name: string };
type Batch = { id: string; batch_number: string; item_name: string; quantity_on_hand: string };
type DraftLine = { stock_batch_id: string; counted_quantity: string; remarks: string };
type Action = "details" | "create" | "activate" | "count" | "recount" | "request-recount" | "approve" | "adjustment" | "approve-adjustment" | "reject-adjustment";
const labels: Record<Action, string> = {
  details: "Verification details", create: "New verification", activate: "Activate verification", count: "Submit count", recount: "Submit recount",
  "request-recount": "Request recount", approve: "Approve verification", adjustment: "Request adjustment",
  "approve-adjustment": "Approve adjustment", "reject-adjustment": "Reject adjustment",
};
const readable = (s: string) => s.replaceAll("_", " ");
const errorMessage = (e: unknown) => (e as ApiErrorEnvelope)?.error?.message || "The operation could not be completed.";
const emptyLine = (): DraftLine => ({ stock_batch_id: "", counted_quantity: "", remarks: "" });

export function StockVerificationWorkspace({ permissions, currentUserId }: {
  permissions: readonly Permission[]; currentUserId?: string;
}) {
  const can = (resource: string, action: string) => permissions.some(p => p.module_code === "FR-INV" && p.resource_code === resource && p.action === action);
  const [view, setView] = useState<"Verifications" | "Adjustments">("Verifications");
  const [rows, setRows] = useState<Verification[]>([]);
  const [adjustments, setAdjustments] = useState<Adjustment[]>([]);
  const [stores, setStores] = useState<Store[]>([]);
  const [batches, setBatches] = useState<Batch[]>([]);
  const [store, setStore] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [action, setAction] = useState<Action | null>(null);
  const [target, setTarget] = useState<Verification | null>(null);
  const [adjustment, setAdjustment] = useState<Adjustment | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [lines, setLines] = useState<DraftLine[]>([emptyLine()]);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [key, setKey] = useState(() => crypto.randomUUID());
  const formStore = action === "create" || action === "adjustment" ? values.store_id : target?.store_id;

  useEffect(() => {
    const controller = new AbortController();
    void apiRequestLive<Store[]>("/inventory/stores/?page_size=100", { signal: controller.signal })
      .then(r => { if (Array.isArray(r.data)) setStores(r.data); }).catch(() => {});
    return () => controller.abort();
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ page: String(page), page_size: "50" });
    if (store) params.set("store_id", store);
    if (view === "Adjustments" && status) params.set("status", status);
    setLoading(true); setError(""); setRows([]); setAdjustments([]);
    const endpoint = view === "Verifications" ? "/inventory/verifications/?" : "/inventory/adjustments/?";
    void apiRequestLive<Verification[] | Adjustment[]>(endpoint + params, { signal: controller.signal }).then(r => {
      if (controller.signal.aborted) return;
      if (view === "Verifications") setRows(Array.isArray(r.data) ? r.data as Verification[] : []);
      else setAdjustments(Array.isArray(r.data) ? r.data as Adjustment[] : []);
      setPages(Number(r.meta.pagination?.total_pages || 1));
    }).catch(e => { if (!controller.signal.aborted) setError(errorMessage(e)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [view, store, status, page, revision]);
  useEffect(() => {
    const controller = new AbortController();
    setBatches([]);
    if (!formStore) return () => controller.abort();
    const params = new URLSearchParams({ store_id: formStore, page_size: "100" });
    void apiRequestLive<Batch[]>("/inventory/batches/?" + params, { signal: controller.signal })
      .then(r => { if (!controller.signal.aborted && Array.isArray(r.data)) setBatches(r.data); }).catch(() => {});
    return () => controller.abort();
  }, [formStore]);

  const storeName = (id: string) => { const s = stores.find(x => x.id === id); return s ? s.store_code + " - " + s.name : id.slice(0, 8); };
  const batchName = (id: string) => { const b = batches.find(x => x.id === id); return b ? (b.batch_number || b.id.slice(0, 8)) + " - " + b.item_name : id.slice(0, 8); };
  function open(next: Action, row?: Verification, adj?: Adjustment) {
    setAction(next); setTarget(row || null); setAdjustment(adj || null); setValues(next === "create" ? { verification_type: "ad_hoc" } : {}); setNotice("");
    setKey(crypto.randomUUID());
    setLines(row?.lines?.length ? row.lines.map(l => ({ ...emptyLine(), stock_batch_id: l.stock_batch_id })) : [emptyLine()]);
  }
  function changeView(next: "Verifications" | "Adjustments") {
    setView(next); setStore(""); setStatus(""); setPage(1); setAction(null); setNotice("");
  }
  function field(name: string, value: string) {
    setValues(v => ({ ...v, [name]: value }));
    if (name === "store_id") setLines([emptyLine()]);
  }
  function lineField(index: number, name: keyof DraftLine, value: string) {
    setLines(previous => previous.map((l, i) => i === index ? { ...l, [name]: value } : l));
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!action || busy) return;
    if (["create", "count", "recount"].includes(action) && new Set(lines.map(l => l.stock_batch_id)).size !== lines.length) {
      setNotice("Each batch may appear only once."); return;
    }
    if (action === "adjustment" && ((values.adjustment_type === "gain" && Number(values.quantity_delta) <= 0) || (["loss", "write_off"].includes(values.adjustment_type) && Number(values.quantity_delta) >= 0))) {
      setNotice("Gains require a positive delta. Losses and write-offs require a negative delta."); return;
    }
    setBusy(true); setNotice("");
    try {
      const payload = lines.map(l => ({ ...l }));
      if (action === "create") {
        const scheduled = values.verification_type === "scheduled";
        await createVerification({
          store_id: values.store_id, verification_type: scheduled ? "scheduled" : "ad_hoc",
          ...(scheduled ? { scheduled_for: new Date(values.scheduled_for).toISOString() } : {}),
          ...(values.counted_by_id ? { counted_by_id: values.counted_by_id } : {}),
          notes: values.notes || "", lines: payload, submit_immediately: !scheduled && values.submit_immediately !== "no",
        }, key);
      } else if (action === "activate" && target) await activateVerification(target.id, key);
      else if ((action === "count" || action === "recount") && target) await submitVerification(target.id, payload, key, action === "recount");
      else if (action === "request-recount" && target) await requestVerificationRecount(target.id, values.notes || "", key);
      else if (action === "approve" && target) await reviewVerification(target.id, { approve: true, notes: values.notes || "" }, key);
      else if (action === "adjustment") await apiRequestLive("/inventory/adjustments/", {
        method: "POST", headers: { "Idempotency-Key": key }, body: JSON.stringify({
          store_id: values.store_id, stock_batch_id: values.stock_batch_id, adjustment_type: values.adjustment_type,
          quantity_delta: values.quantity_delta, reason: values.notes,
        }),
      });
      else if ((action === "approve-adjustment" || action === "reject-adjustment") && adjustment) {
        const decision = action === "approve-adjustment" ? "approve" : "reject";
        await apiRequestLive("/inventory/adjustments/" + adjustment.id + "/" + decision + "/", {
          method: "POST", headers: { "Idempotency-Key": key }, body: JSON.stringify({ decision_notes: values.notes || "" }),
        });
      }
      setAction(null); setNotice("Operation completed. Records refreshed."); setRevision(r => r + 1);
    } catch (e) { setNotice(errorMessage(e)); }
    finally { setBusy(false); }
  }
  const input = (label: string, name: string, type = "text", required = false) => <label>{label}
    <input type={type} required={required} step={type === "number" ? "0.001" : undefined}
      value={values[name] || ""} onChange={e => field(name, e.target.value)} /></label>;
  const select = (label: string, name: string, options: { id: string; label: string }[]) => <label>{label}
    <select required value={values[name] || ""} onChange={e => field(name, e.target.value)}>
      <option value="">Select an option</option>{options.map(o => <option key={o.id} value={o.id}>{o.label}</option>)}
    </select></label>;
  const storeOptions = stores.map(s => ({ id: s.id, label: s.store_code + " - " + s.name }));
  const batchOptions = batches.map(b => ({ id: b.id, label: batchName(b.id) }));
  const counting = action === "create" || action === "count" || action === "recount";
  return <section className="inv-requests inv-verification-workspace" aria-label="Stock verification workspace">
    <header className="inv-overview-header"><div className="inv-header-title">
      <span className="inv-header-icon"><ClipboardCheck size={23} aria-hidden="true" /></span>
      <div><div className="inv-eyebrow">Supply chain / Inventory</div><h2>Stock Verification</h2>
        <p>Manage physical counts, independent reviews and stock adjustments.</p></div></div>
      {!action && view === "Verifications" && can("verification", "create") && <button className="inv-primary" onClick={() => open("create")}><Plus size={16} /> New verification</button>}
      {!action && view === "Adjustments" && can("adjustment", "create") && <button className="inv-primary" onClick={() => open("adjustment")}><Plus size={16} /> Request adjustment</button>}
    </header>
    <nav className="inv-transfer-tabs" aria-label="Verification record types">
      {(["Verifications", "Adjustments"] as const).map(v => <button key={v} aria-current={view === v ? "page" : undefined} onClick={() => changeView(v)}>{v}</button>)}
    </nav>
    {action && <section className="inv-request-confirm" aria-label={labels[action]}>
      <div className="inv-request-section-heading"><div><h3>{labels[action]}</h3>
        {target && <p>{target.verification_number} - {storeName(target.store_id)}</p>}
        {adjustment && <p>{adjustment.adjustment_number}</p>}</div>
        <button className="inv-secondary" onClick={() => { setAction(null); setNotice(""); }}>Close</button></div>
      {target && ["details", "approve", "request-recount", "count", "recount"].includes(action) && <div className="inv-table-scroll">
        <table className="inv-request-table"><thead><tr><th>Batch</th><th>System</th><th>Expected</th><th>Counted</th><th>Recount</th><th>Variance</th></tr></thead>
          <tbody>{(target.lines || []).map(l => <tr key={l.stock_batch_id}><td>{l.stock_batch_id.slice(0, 8)}</td>
            <td>{l.system_quantity}</td><td>{l.expected_quantity}</td><td>{l.counted_quantity}</td>
            <td>{l.recount_quantity ?? "Not recorded"}</td><td>{l.variance_quantity}</td></tr>)}</tbody></table>
      </div>}
      {action !== "details" && <form onSubmit={submit} className="inv-verification-form">
        {(action === "create" || action === "adjustment") && select("Store", "store_id", storeOptions)}
        {action === "create" && <>
          {select("Verification type", "verification_type", [{ id: "ad_hoc", label: "Ad hoc" }, { id: "scheduled", label: "Scheduled" }])}
          {values.verification_type === "scheduled" && input("Scheduled time", "scheduled_for", "datetime-local", true)}
          {input("Assigned counter user ID (optional)", "counted_by_id")}
          {values.verification_type !== "scheduled" && <label className="inv-check-label"><input type="checkbox" checked={values.submit_immediately !== "no"} onChange={e => field("submit_immediately", e.target.checked ? "yes" : "no")} /> Submit immediately</label>}
        </>}
        {counting && <div className="inv-count-lines"><h4>Batch counts</h4>
          <p>{values.verification_type === "scheduled" ? "The current API requires initial quantities for scheduled sheets. Enter the intended recorded values; the assigned counter can submit the physical count after activation." : "Enter the physical quantity counted for each batch."}</p>
          {lines.map((line, index) => <div className="inv-count-line" key={index}>
            {action === "create" ? <label>Batch
              <select required value={line.stock_batch_id} onChange={e => lineField(index, "stock_batch_id", e.target.value)}>
                <option value="">Select a batch</option>{batchOptions.map(b => <option key={b.id} value={b.id}>{b.label}</option>)}
              </select></label> : <div className="inv-count-reference"><strong>Batch {line.stock_batch_id.slice(0, 8)}</strong>
                <small>System quantity {target?.lines[index]?.expected_quantity}</small></div>}
            <label>Counted quantity<input type="number" required min="0" step="0.001" value={line.counted_quantity} onChange={e => lineField(index, "counted_quantity", e.target.value)} /></label>
            <label>Remarks<input value={line.remarks} maxLength={255} onChange={e => lineField(index, "remarks", e.target.value)} /></label>
            {action === "create" && lines.length > 1 && <button type="button" className="inv-secondary" onClick={() => setLines(ls => ls.filter((_, i) => i !== index))}>Remove</button>}
          </div>)}
          {action === "create" && <button type="button" className="inv-secondary" onClick={() => setLines(ls => [...ls, emptyLine()])}>Add batch</button>}
        </div>}
        {action === "adjustment" && <>
          {select("Stock batch", "stock_batch_id", batchOptions)}
          {select("Adjustment type", "adjustment_type", ["gain", "loss", "write_off"].map(v => ({ id: v, label: readable(v) })))}
          {input("Quantity delta (signed)", "quantity_delta", "number", true)}
        </>}
        {action !== "activate" && input(action === "request-recount" || action === "adjustment" || action === "reject-adjustment" ? "Reason" : "Notes", "notes", "text", ["request-recount", "adjustment", "reject-adjustment"].includes(action))}
        <div className="inv-filter-actions"><button className="inv-primary" type="submit" disabled={busy}>{busy ? "Submitting..." : labels[action]}</button>
          <button className="inv-secondary" type="button" onClick={() => setAction(null)}>Cancel</button></div>
      </form>}
    </section>}
    {notice && <p className="inv-notice" role="status">{notice}</p>}
    <div className="inv-panel inv-transfer-panel">
      <div className="inv-request-section-heading"><div><h3>{view}</h3><p>Records within your authorized store scope.</p></div>
        <button className="inv-secondary" onClick={() => setRevision(v => v + 1)}><RefreshCw size={14} /> Refresh</button></div>
      <div className="inv-request-filters"><label>Store<select value={store} onChange={e => { setStore(e.target.value); setPage(1); }}>
        <option value="">All authorized stores</option>{storeOptions.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}</select></label>
        {view === "Adjustments" && <label>Status<select value={status} onChange={e => { setStatus(e.target.value); setPage(1); }}>
          <option value="">All statuses</option>{["pending_approval", "approved", "rejected"].map(s => <option key={s} value={s}>{readable(s)}</option>)}</select></label>}
      </div>
      {loading ? <p role="status" className="inv-request-empty">Loading records...</p> : error ? <p role="alert" className="inv-error">{error}</p>
        : !(view === "Verifications" ? rows.length : adjustments.length) ? <div className="inv-request-empty"><ClipboardCheck size={23} /><strong>No {view.toLowerCase()} recorded</strong><p>No records match your authorized scope.</p></div>
        : <div className="inv-table-scroll"><table className="inv-request-table"><thead><tr>
          {(view === "Verifications" ? ["Verification", "Store", "Type", "Batches", "Status", "Actions"] : ["Adjustment", "Store", "Type", "Delta", "Status", "Actions"]).map(h => <th key={h}>{h}</th>)}
        </tr></thead><tbody>{view === "Verifications" ? rows.map(r => <tr key={r.id}>
          <td><strong>{r.verification_number}</strong><small>{r.created_at?.slice(0, 10)}</small></td><td>{storeName(r.store_id)}</td>
          <td>{readable(r.verification_type)}</td><td>{r.lines?.length || 0}</td><td><span className="inv-status">{readable(r.status)}</span></td>
          <td><div className="inv-row-actions">
            <button onClick={() => open("details", r)}>Details</button>
            {["in_progress", "recount_required"].includes(r.status) && currentUserId === r.counted_by_id && !can("verification", "update") && <small>Update permission required</small>}
            {["submitted", "under_review"].includes(r.status) && currentUserId === r.counted_by_id && <small>Independent review required</small>}
            {r.status === "scheduled" && can("verification", "update") && <button onClick={() => open("activate", r)}>Activate</button>}
            {currentUserId && r.counted_by_id === currentUserId && can("verification", "update") && ["in_progress", "recount_required"].includes(r.status) &&
              <button onClick={() => open(r.status === "recount_required" ? "recount" : "count", r)}>{r.status === "recount_required" ? "Enter recount" : "Enter count"}</button>}
            {currentUserId && r.counted_by_id !== currentUserId && can("verification", "approve") && ["submitted", "under_review"].includes(r.status) && <>
              <button onClick={() => open("approve", r)}>Review</button><button onClick={() => open("request-recount", r)}>Request recount</button></>}
          </div></td>
        </tr>) : adjustments.map(r => <tr key={r.id}><td><strong>{r.adjustment_number}</strong></td><td>{storeName(r.store_id)}</td>
          <td>{readable(r.adjustment_type)}</td><td>{r.quantity_delta}</td><td><span className="inv-status">{readable(r.status)}</span></td>
          <td><div className="inv-row-actions">{r.status === "pending_approval" && can("adjustment", "approve") && currentUserId && r.requested_by_id !== currentUserId && <>
            <button onClick={() => open("approve-adjustment", undefined, r)}>Approve</button>
            <button onClick={() => open("reject-adjustment", undefined, r)}>Reject</button></>}</div></td></tr>)}</tbody></table></div>}
      {pages > 1 && <div className="inv-filter-actions"><button className="inv-secondary" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>Previous</button>
        <span>Page {page} of {pages}</span><button className="inv-secondary" disabled={page >= pages} onClick={() => setPage(p => p + 1)}>Next</button></div>}
    </div>
  </section>;
}
