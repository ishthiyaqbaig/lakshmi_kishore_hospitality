import { useEffect, useRef, useState, type FormEvent } from "react";
import { FileSearch, Plus, RefreshCw } from "lucide-react";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";
import type { Requisition } from "./api";

type Permission = { module_code: string; resource_code: string; action: string };
type Supplier = { id: string; supplier_code: string; name: string; is_active: boolean };
type Rfq = { id: string; rfq_number: string; requisition_id: string; requisition_number: string; title: string; status: string;
  invited_supplier_ids: string[]; invited_suppliers: Supplier[]; issued_at: string | null; response_deadline: string | null;
  closed_at: string | null; notes: string };
const statuses = ["draft", "issued", "closed", "cancelled"];
const label = (v: string) => v ? v[0].toUpperCase() + v.slice(1) : "—";
const date = (v: string | null) => v ? new Date(v + (v.length === 10 ? "T12:00:00" : "")).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : "—";
const errorText = (e: unknown) => (e as ApiErrorEnvelope)?.error?.message || (e instanceof Error ? e.message : "The RFQ request could not be completed.");

async function allPages<T>(path: string, signal: AbortSignal): Promise<T[]> {
  const result: T[] = [];
  let page = 1, pages = 1;
  do {
    const sep = path.includes("?") ? "&" : "?";
    const r = await apiRequestLive<T[]>(path + sep + "page=" + page + "&page_size=100", { signal });
    if (Array.isArray(r.data)) result.push(...r.data);
    pages = Number(r.meta.pagination?.total_pages || 1);
    page++;
  } while (page <= pages && !signal.aborted);
  return result;
}

export function RfqsWorkspace({ permissions }: { permissions: readonly Permission[] }) {
  const can = (resource: string, action: string, module = "FR-PRO") =>
    permissions.some(p => p.module_code === module && p.resource_code === resource && p.action === action);
  const view = can("quotations", "view"), create = can("quotations", "create");
  const reqView = can("requisitions", "view"), supplierView = can("suppliers", "view");
  const [rows, setRows] = useState<Rfq[]>([]), [status, setStatus] = useState("");
  const [page, setPage] = useState(1), [pages, setPages] = useState(1), [count, setCount] = useState(0);
  const [revision, setRevision] = useState(0), [loading, setLoading] = useState(false), [error, setError] = useState("");
  const [editing, setEditing] = useState(false), [selected, setSelected] = useState<Rfq | null>(null);
  const [requisitions, setRequisitions] = useState<Requisition[]>([]), [suppliers, setSuppliers] = useState<Supplier[]>([]);
  const [optionError, setOptionError] = useState(""), [optionsLoading, setOptionsLoading] = useState(false);
  const [title, setTitle] = useState(""), [req, setReq] = useState(""), [deadline, setDeadline] = useState("");
  const [notes, setNotes] = useState(""), [invited, setInvited] = useState<string[]>([]), [search, setSearch] = useState("");
  const [closing, setClosing] = useState(false), [busy, setBusy] = useState(false), [formError, setFormError] = useState(""), [notice, setNotice] = useState("");
  const key = useRef(crypto.randomUUID());

  useEffect(() => {
    if (!view) return;
    const controller = new AbortController();
    const q = new URLSearchParams({ page: String(page), page_size: "25" });
    if (status) q.set("status", status);
    setLoading(true); setError(""); setRows([]);
    void apiRequestLive<Rfq[]>("/procurement/rfqs/?" + q, { signal: controller.signal }).then(r => {
      if (controller.signal.aborted) return;
      const data = Array.isArray(r.data) ? r.data : [];
      setRows(data); setPages(Number(r.meta.pagination?.total_pages || 1)); setCount(Number(r.meta.pagination?.count ?? data.length));
    }).catch(e => { if (!controller.signal.aborted) setError(errorText(e)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [view, page, status, revision]);

  useEffect(() => {
    if (!editing) return;
    const controller = new AbortController();
    setOptionsLoading(true); setOptionError(""); setRequisitions([]); setSuppliers([]);
    const requests = [
      reqView ? Promise.all(["submitted", "approved"].map(s => allPages<Requisition>("/procurement/requisitions/?status=" + s, controller.signal))).then(parts => setRequisitions(parts.flat()))
        : Promise.reject(new Error("Requisition viewing permission is required to select a source request.")),
      supplierView ? allPages<Supplier>("/procurement/suppliers/?active_only=true", controller.signal).then(setSuppliers) : Promise.resolve(),
    ];
    void Promise.allSettled(requests).then(results => {
      if (controller.signal.aborted) return;
      const failures = results.filter((r): r is PromiseRejectedResult => r.status === "rejected");
      if (failures.length) setOptionError(failures.map(r => errorText(r.reason)).join(" "));
      setOptionsLoading(false);
    });
    return () => controller.abort();
  }, [editing, reqView, supplierView]);

  function openNew() {
    setEditing(true); setSelected(null); setClosing(false); setTitle(""); setReq(""); setDeadline(""); setNotes("");
    setInvited([]); setSearch(""); setFormError(""); setNotice(""); key.current = crypto.randomUUID();
  }
  function select(row: Rfq) { setSelected(row); setEditing(false); setClosing(false); setFormError(""); setNotice(""); }
  async function save(e: FormEvent) {
    e.preventDefault(); if (busy || !req) return;
    setBusy(true); setFormError("");
    try {
      await apiRequestLive("/procurement/rfqs/", { method: "POST", headers: { "Idempotency-Key": key.current },
        body: JSON.stringify({ requisition_id: req, title: title.trim(), invited_supplier_ids: invited, response_deadline: deadline || null, notes: notes.trim() }) });
      setEditing(false); setNotice("RFQ issued."); setStatus(""); setPage(1); setRevision(v => v + 1);
    } catch (e) { setFormError(errorText(e)); } finally { setBusy(false); }
  }
  async function close(e: FormEvent) {
    e.preventDefault(); if (!selected || busy) return;
    setBusy(true); setFormError("");
    try {
      await apiRequestLive("/procurement/rfqs/" + selected.id + "/close/", { method: "POST", body: "{}" });
      setSelected(null); setClosing(false); setNotice("RFQ closed."); setRevision(v => v + 1);
    } catch (e) { setFormError(errorText(e)); } finally { setBusy(false); }
  }
  const visibleSuppliers = suppliers.filter(s => (s.supplier_code + " " + s.name).toLowerCase().includes(search.toLowerCase().trim()));
  return <section className="inv-requests rfqs-workspace" aria-label="Request for quotations">
    <header className="inv-overview-header"><div className="inv-header-title"><span className="inv-header-icon"><FileSearch size={23} aria-hidden="true" /></span>
      <div><div className="inv-eyebrow">Supply chain / Procurement</div><h2>Requests for quotation</h2><p>Invite suppliers to quote against submitted or approved requisitions.</p></div></div>
      {view && create && <button className="inv-primary" onClick={openNew}><Plus size={16} /> New RFQ</button>}
    </header>
    {!view ? <div className="inv-request-empty">Quotation viewing permission is required.</div> : <>
      {notice && <p className="inv-notice" role="status">{notice}</p>}
      {editing && <section className="inv-panel supplier-editor" aria-label="New RFQ">
        <div className="inv-request-section-heading"><div><h3>New RFQ</h3><p>Choose a source requisition and the suppliers to invite.</p></div>
          <button className="inv-secondary" disabled={busy} onClick={() => setEditing(false)}>Close</button></div>
        <form className="supplier-form" onSubmit={save}>
          <fieldset><legend>Request details</legend>
            <label>Requisition<select required value={req} onChange={e => setReq(e.target.value)}><option value="">Select a requisition</option>
              {requisitions.map(r => <option key={r.id} value={r.id}>{r.requisition_number || r.id.slice(0,8)} · {label(r.status)}</option>)}</select></label>
            <label>RFQ title<input required maxLength={180} value={title} onChange={e => setTitle(e.target.value)} /></label>
            <label>Response deadline<input type="date" value={deadline} onChange={e => setDeadline(e.target.value)} /></label>
          </fieldset>
          <fieldset className="rfq-supplier-picker"><legend>Invited suppliers · {invited.length} selected</legend>
            {!supplierView && <p>Supplier viewing permission is required to select suppliers.</p>}
            {supplierView && <><label>Search suppliers<input placeholder="Code or name" value={search} onChange={e => setSearch(e.target.value)} /></label>
              <div className="rfq-supplier-list">{visibleSuppliers.map(s => <label className="inv-check-label" key={s.id}>
                <input type="checkbox" checked={invited.includes(s.id)} onChange={e => setInvited(prev => e.target.checked ? [...prev, s.id] : prev.filter(id => id !== s.id))} />
                {s.supplier_code} · {s.name}</label>)}
                {!optionsLoading && !visibleSuppliers.length && <p>No active suppliers found.</p>}</div></>}
          </fieldset>
          <label>Notes<textarea maxLength={2000} value={notes} onChange={e => setNotes(e.target.value)} /></label>
          {optionsLoading && <p role="status">Loading available references...</p>}
          {optionError && <p className="inv-error" role="alert">{optionError}</p>}
          {formError && <p className="inv-error" role="alert">{formError}</p>}
          <div className="inv-filter-actions"><button className="inv-primary" disabled={busy || optionsLoading || !requisitions.length}>Issue RFQ</button>
            <button type="button" className="inv-secondary" disabled={busy} onClick={() => setEditing(false)}>Cancel</button></div>
        </form>
      </section>}
      {selected && <section className="inv-panel supplier-editor" aria-label="RFQ details">
        <div className="inv-request-section-heading"><div><h3>{selected.rfq_number}</h3><p>{selected.title} · {label(selected.status)}</p></div>
          <button className="inv-secondary" disabled={busy} onClick={() => { setSelected(null); setClosing(false); }}>Close details</button></div>
        <dl className="supplier-details">{[["Requisition", selected.requisition_number || selected.requisition_id.slice(0,8)],
          ["Issued", date(selected.issued_at)], ["Response deadline", date(selected.response_deadline)], ["Closed", date(selected.closed_at)],
          ["Invited suppliers", selected.invited_suppliers?.map(s => s.supplier_code + " · " + s.name).join(", ") || "None recorded"],
          ["Notes", selected.notes || "—"]].map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        {create && selected.status === "issued" && !closing && <div><button className="inv-secondary" onClick={() => { setClosing(true); setFormError(""); }}>Close RFQ</button></div>}
        {closing && <form className="supplier-form" onSubmit={close}><p>Close this issued RFQ? Its status will change to closed.</p>
          {formError && <p className="inv-error" role="alert">{formError}</p>}
          <div className="inv-filter-actions"><button className="inv-primary" disabled={busy}>Confirm close</button>
            <button type="button" className="inv-secondary" disabled={busy} onClick={() => setClosing(false)}>Back</button></div></form>}
      </section>}
      <section className="inv-panel supplier-directory">
        <div className="inv-request-section-heading"><div><h3>RFQ register</h3><p>{count} {count === 1 ? "request" : "requests"} in the authorized scope.</p></div>
          <button className="inv-secondary" onClick={() => setRevision(v => v + 1)}><RefreshCw size={14} /> Refresh</button></div>
        <div className="supplier-filter-form"><label>Status<select value={status} onChange={e => { setStatus(e.target.value); setPage(1); setSelected(null); setClosing(false); }}>
          <option value="">All statuses</option>{statuses.map(s => <option key={s} value={s}>{label(s)}</option>)}</select></label></div>
        {loading ? <p role="status">Loading RFQs...</p> : error ? <p className="inv-error" role="alert">{error}</p>
          : !rows.length ? <div className="inv-request-empty"><FileSearch size={22} /><strong>No RFQs found</strong><p>Try another status or issue an RFQ if authorized.</p></div>
          : <div className="inv-table-scroll"><table className="inv-request-table rfq-register-table"><thead><tr><th>RFQ</th><th>Requisition</th><th>Deadline</th><th>Suppliers</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>{rows.map(r => <tr key={r.id}><td data-label="RFQ"><strong>{r.rfq_number}</strong><small>{r.title}</small></td>
              <td data-label="Requisition">{r.requisition_number || r.requisition_id.slice(0,8)}</td><td data-label="Deadline">{date(r.response_deadline)}</td>
              <td data-label="Suppliers">{r.invited_supplier_ids.length}</td><td data-label="Status"><span className={"inv-status " + (r.status === "issued" ? "inv-status-warn" : r.status === "closed" ? "inv-status-ok" : "")}>{label(r.status)}</span></td>
              <td data-label="Action"><button className="inv-secondary" onClick={() => select(r)}>Details</button></td></tr>)}</tbody></table></div>}
        {!loading && !error && pages > 1 && <div className="inv-report-pagination"><span>Page {page} of {pages}</span><div className="inv-filter-actions">
          <button className="inv-secondary" disabled={page <= 1} onClick={() => { setPage(p => p - 1); setSelected(null); }}>Previous</button>
          <button className="inv-secondary" disabled={page >= pages} onClick={() => { setPage(p => p + 1); setSelected(null); }}>Next</button></div></div>}
      </section>
    </>}
  </section>;
}
