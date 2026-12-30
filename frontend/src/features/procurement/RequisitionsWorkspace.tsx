import { useEffect, useRef, useState, type FormEvent } from "react";
import { ClipboardList, Plus, RefreshCw } from "lucide-react";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";
import type { Requisition, RequisitionLine } from "./api";

type Permission = { module_code: string; resource_code: string; action: string };
type Department = { id: string; code: string; name: string };
type Item = { id: string; item_code: string; item_name: string; unit_of_measure: string };
type Comparison = { comparison_basis: string; quotations: { quotation_id: string; supplier_name: string; quotation_reference: string; quoted_total: string; lines: { requisition_line_id: string; description: string; unit_price: string | null; extended_amount: string | null }[] }[] };
type Line = { inventory_item_id: string; description: string; quantity: string; unit_of_measure: string; estimated_unit_price: string };
type Action = "submit" | "approve" | "reject" | "cancel";
const states = ["draft", "submitted", "approved", "rejected", "cancelled"];
const blankLine = (): Line => ({ inventory_item_id: "", description: "", quantity: "", unit_of_measure: "", estimated_unit_price: "" });
const readable = (value: string) => value.charAt(0).toUpperCase() + value.slice(1).replaceAll("_", " ");
const message = (e: unknown) => (e as ApiErrorEnvelope)?.error?.message || (e instanceof Error ? e.message : "The requisition request could not be completed.");
const amount = (value: string | null | undefined) => value == null || value === "" ? "Not estimated" : new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(value));
const date = (value: string | null | undefined) => value ? new Date(value + (value.length === 10 ? "T12:00:00" : "")).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : "—";

export function RequisitionsWorkspace({ permissions, currentUserId }: { permissions: readonly Permission[]; currentUserId?: string }) {
  const can = (action: string) => permissions.some(p => p.module_code === "FR-PRO" && p.resource_code === "requisitions" && p.action === action);
  const view = can("view"), create = can("create"), update = can("update"), approve = can("approve");
  const catalogView = permissions.some(p => p.module_code === "FR-INV" && p.resource_code === "items" && p.action === "view");
  const [catalog, setCatalog] = useState<Item[]>([]), [catalogSearch, setCatalogSearch] = useState("");
  const [catalogError, setCatalogError] = useState("");
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [compareBusy, setCompareBusy] = useState(false);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [lookupError, setLookupError] = useState("");
  const [rows, setRows] = useState<Requisition[]>([]);
  const [filters, setFilters] = useState({ status: "", department: "" });
  const [page, setPage] = useState(1), [pages, setPages] = useState(1), [count, setCount] = useState(0);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(false), [error, setError] = useState("");
  const [selected, setSelected] = useState<Requisition | null>(null);
  const [editing, setEditing] = useState(false);
  const [department, setDepartment] = useState(""), [needed, setNeeded] = useState(""), [justification, setJustification] = useState("");
  const [lines, setLines] = useState<Line[]>([blankLine()]);
  const [action, setAction] = useState<Action | null>(null), [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false), [formError, setFormError] = useState(""), [notice, setNotice] = useState("");
  const key = useRef(crypto.randomUUID());
  useEffect(() => {
    if (!view) return;
    const controller = new AbortController();
    void apiRequestLive<Department[]>("/procurement/requisition-departments/", { signal: controller.signal })
      .then(r => { if (!controller.signal.aborted) { setDepartments(Array.isArray(r.data) ? r.data : []); setLookupError(""); } })
      .catch(e => { if (!controller.signal.aborted) setLookupError(message(e)); });
    return () => controller.abort();
  }, [view, revision]);
  useEffect(() => {
    if (!view) return;
    const controller = new AbortController();
    const q = new URLSearchParams({ page: String(page), page_size: "25" });
    if (filters.status) q.set("status", filters.status);
    if (filters.department) q.set("department_id", filters.department);
    setLoading(true); setError(""); setRows([]);
    void apiRequestLive<Requisition[]>("/procurement/requisitions/?" + q, { signal: controller.signal }).then(r => {
      if (controller.signal.aborted) return;
      const data = Array.isArray(r.data) ? r.data : [];
      setRows(data); setPages(Number(r.meta.pagination?.total_pages || 1)); setCount(Number(r.meta.pagination?.count ?? data.length));
    }).catch(e => { if (!controller.signal.aborted) setError(message(e)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [view, page, filters, revision]);
  useEffect(() => {
    if (!editing || !catalogView) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      const q = new URLSearchParams({ page_size: "100", active_only: "true", search: catalogSearch });
      void apiRequestLive<Item[]>("/inventory/items/?" + q, { signal: controller.signal }).then(r => {
        if (!controller.signal.aborted) { setCatalog(Array.isArray(r.data) ? r.data : []); setCatalogError(""); }
      }).catch(e => { if (!controller.signal.aborted) setCatalogError(message(e)); });
    }, 250);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [editing, catalogView, catalogSearch]);
  async function compare() {
    if (!selected) return;
    setCompareBusy(true); setFormError("");
    try { const r = await apiRequestLive<Comparison>("/procurement/quotations/compare/" + selected.id + "/"); setComparison(r.data); }
    catch (e) { setFormError(message(e)); } finally { setCompareBusy(false); }
  }
  const departmentName = (id: string) => { const d = departments.find(x => x.id === id); return d ? d.code + " · " + d.name : id.slice(0, 8); };
  function openNew() {
    setEditing(true); setSelected(null); setAction(null); setFormError(""); setNotice("");
    setCatalogSearch(""); setCatalogError(""); setDepartment(departments.length === 1 ? departments[0].id : ""); setNeeded(""); setJustification(""); setLines([blankLine()]);
    key.current = crypto.randomUUID();
  }
  function select(row: Requisition) { setSelected(row); setComparison(null); setEditing(false); setAction(null); setFormError(""); setNotice(""); }
  function changeLine(i: number, field: keyof Line, value: string) { setLines(prev => prev.map((l, n) => n === i ? { ...l, [field]: value } : l)); }
  async function save(e: FormEvent) {
    e.preventDefault(); if (busy) return;
    setBusy(true); setFormError("");
    try {
      await apiRequestLive("/procurement/requisitions/", { method: "POST", headers: { "Idempotency-Key": key.current },
        body: JSON.stringify({ department_id: department, needed_by: needed || null, justification: justification.trim(),
          lines: lines.map(l => ({ ...l, inventory_item_id: l.inventory_item_id || null, description: l.description.trim(), unit_of_measure: l.unit_of_measure.trim(), estimated_unit_price: l.estimated_unit_price || null })) }) });
      setEditing(false); setNotice("Requisition created as a draft."); setFilters({ status: "", department: "" }); setPage(1); setRevision(v => v + 1);
    } catch (e) { setFormError(message(e)); } finally { setBusy(false); }
  }
  function start(next: Action) { setAction(next); setNotes(""); setFormError(""); key.current = crypto.randomUUID(); }
  async function perform(e: FormEvent) {
    e.preventDefault(); if (!selected || !action || busy) return;
    setBusy(true); setFormError("");
    try {
      const payload = action === "reject" ? { reason: notes.trim() } : action === "submit" ? {} : { notes: notes.trim() };
      await apiRequestLive("/procurement/requisitions/" + selected.id + "/" + action + "/", {
        method: "POST", headers: action === "approve" ? { "Idempotency-Key": key.current } : undefined, body: JSON.stringify(payload),
      });
      setNotice("Requisition " + ({ submit: "submitted", approve: "approved", reject: "rejected", cancel: "cancelled" }[action]) + ".");
      setSelected(null); setAction(null); setRevision(v => v + 1);
    } catch (e) { setFormError(message(e)); } finally { setBusy(false); }
  }
  return <section className="inv-requests requisitions-workspace" aria-label="Procurement requisitions">
    <header className="inv-overview-header"><div className="inv-header-title"><span className="inv-header-icon"><ClipboardList size={23} aria-hidden="true" /></span>
      <div><div className="inv-eyebrow">Supply chain / Procurement</div><h2>Requisitions</h2><p>Prepare, review and manage department purchase requests.</p></div></div>
      {view && create && <button className="inv-primary" onClick={openNew}><Plus size={16} /> New requisition</button>}
    </header>
    {!view ? <div className="inv-request-empty">Requisition viewing permission is required.</div> : <>
      {notice && <p className="inv-notice" role="status">{notice}</p>}
      {editing && <section className="inv-panel supplier-editor" aria-label="New requisition">
        <div className="inv-request-section-heading"><div><h3>New requisition</h3><p>Save a draft before submitting it for approval.</p></div>
          <button className="inv-secondary" disabled={busy} onClick={() => setEditing(false)}>Close</button></div>
        <form className="supplier-form" onSubmit={save}>
          <fieldset><legend>Request details</legend>
            <label>Requesting department<select required value={department} onChange={e => setDepartment(e.target.value)}><option value="">Select department</option>
              {departments.map(d => <option key={d.id} value={d.id}>{d.code} · {d.name}</option>)}</select></label>
            <label>Needed by<input type="date" value={needed} onChange={e => setNeeded(e.target.value)} /></label>
            <label>Justification<input maxLength={2000} value={justification} onChange={e => setJustification(e.target.value)} /></label>
          </fieldset>
          {lookupError && <p className="inv-error" role="alert">{lookupError}</p>}
          <fieldset><legend>Requested items</legend>
            {catalogView && <label>Search inventory catalog (optional)<input placeholder="Item code or name" value={catalogSearch} onChange={e => setCatalogSearch(e.target.value)} /></label>}
            {catalogError && <p role="alert" className="inv-error">{catalogError} You can still enter an item description.</p>}
            {lines.map((l, i) => <div key={i} className="requisition-line-editor">
              <strong>Item {i + 1}</strong>
              {catalogView && <label>Catalog item<select value={l.inventory_item_id} onChange={e => {
                const item = catalog.find(x => x.id === e.target.value);
                setLines(prev => prev.map((line, n) => n === i ? { ...line, inventory_item_id: item?.id || "", ...(item ? { description: item.item_name, unit_of_measure: item.unit_of_measure } : {}) } : line));
              }}><option value="">Manual description</option>
                {l.inventory_item_id && !catalog.some(x => x.id === l.inventory_item_id) && <option value={l.inventory_item_id}>Linked item · {l.description}</option>}
                {catalog.map(item => <option key={item.id} value={item.id}>{item.item_code} · {item.item_name}</option>)}</select></label>}
              <label>Description<input required maxLength={240} value={l.description} onChange={e => changeLine(i, "description", e.target.value)} /></label>
              <label>Quantity<input required type="number" min="0.001" step="0.001" value={l.quantity} onChange={e => changeLine(i, "quantity", e.target.value)} /></label>
              <label>Unit of measure<input required maxLength={30} value={l.unit_of_measure} onChange={e => changeLine(i, "unit_of_measure", e.target.value)} /></label>
              <label>Estimated unit price (INR)<input type="number" min="0" step="0.01" value={l.estimated_unit_price} onChange={e => changeLine(i, "estimated_unit_price", e.target.value)} /></label>
              {lines.length > 1 && <button type="button" className="inv-secondary" onClick={() => setLines(prev => prev.filter((_, n) => n !== i))}>Remove item</button>}
            </div>)}
            <button type="button" className="inv-secondary" onClick={() => setLines(prev => [...prev, blankLine()])}><Plus size={14} /> Add item</button>
          </fieldset>
          {formError && <p className="inv-error" role="alert">{formError}</p>}
          <div className="inv-filter-actions"><button className="inv-primary" disabled={busy || !departments.length}>Save draft</button>
            <button type="button" className="inv-secondary" disabled={busy} onClick={() => setEditing(false)}>Cancel</button></div>
        </form>
      </section>}
      {selected && <section className="inv-panel supplier-editor" aria-label="Requisition details">
        <div className="inv-request-section-heading"><div><h3>{selected.requisition_number || "Requisition"}</h3><p>{readable(selected.status)} · {departmentName(selected.department_id)}</p></div>
          <button className="inv-secondary" disabled={busy} onClick={() => { setSelected(null); setAction(null); }}>Close details</button></div>
        <dl className="supplier-details">{[["Needed by", date(selected.needed_by)], ["Created", date(selected.created_at)], ["Justification", selected.justification || "—"],
          ["Decision notes", selected.decision_notes || "—"]].map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        <LineTable lines={selected.lines} />
        {permissions.some(p => p.module_code === "FR-PRO" && p.resource_code === "quotations" && p.action === "view") &&
          <button className="inv-secondary" disabled={compareBusy} onClick={() => void compare()}>{compareBusy ? "Loading..." : "Compare quotations"}</button>}
        {comparison && <section className="supplier-form"><h4>Quotation comparison</h4><p>{comparison.comparison_basis}</p>
          {!comparison.quotations.length ? <p>No quotations recorded.</p> : comparison.quotations.map(q => <div key={q.quotation_id} className="inv-panel supplier-editor">
            <strong>{q.supplier_name} · {q.quotation_reference}</strong><span>Quoted total {amount(q.quoted_total)}</span>
            {q.lines.map(l => <div key={l.requisition_line_id}>{l.description} · {amount(l.unit_price)} per unit · {amount(l.extended_amount)}</div>)}
          </div>)}</section>}
        {!action && <div className="inv-filter-actions">
          {update && selected.status === "draft" && <button className="inv-primary" onClick={() => start("submit")}>Submit requisition</button>}
          {approve && selected.status === "submitted" && currentUserId && selected.requested_by_id !== currentUserId &&
            <button className="inv-primary" onClick={() => start("approve")}>Approve</button>}
          {approve && selected.status === "submitted" && <button className="inv-secondary" onClick={() => start("reject")}>Reject</button>}
          {update && ["draft", "submitted"].includes(selected.status) && <button className="inv-secondary" onClick={() => start("cancel")}>Cancel requisition</button>}
        </div>}
        {!action && formError && <p className="inv-error" role="alert">{formError}</p>}
        {action && <form className="supplier-form" onSubmit={perform}>
          <p>Confirm {action === "submit" ? "submission" : action === "approve" ? "approval" : action === "reject" ? "rejection" : "cancellation"} of this requisition.</p>
          {action !== "submit" && <label>{action === "reject" ? "Reason" : "Decision notes"}<input required={action === "reject"} maxLength={255} value={notes} onChange={e => setNotes(e.target.value)} /></label>}
          {formError && <p className="inv-error" role="alert">{formError}</p>}
          <div className="inv-filter-actions"><button className="inv-primary" disabled={busy}>Confirm</button>
            <button type="button" className="inv-secondary" disabled={busy} onClick={() => setAction(null)}>Back</button></div>
        </form>}
      </section>}
      <section className="inv-panel supplier-directory">
        <div className="inv-request-section-heading"><div><h3>Requisition register</h3><p>{count} {count === 1 ? "request" : "requests"} in the authorized scope.</p></div>
          <button className="inv-secondary" onClick={() => setRevision(v => v + 1)}><RefreshCw size={14} /> Refresh</button></div>
        <div className="supplier-filter-form">
          <label>Status<select value={filters.status} onChange={e => { setFilters(f => ({ ...f, status: e.target.value })); setPage(1); setSelected(null); }}>
            <option value="">All statuses</option>{states.map(s => <option key={s} value={s}>{readable(s)}</option>)}</select></label>
          <label>Department<select value={filters.department} onChange={e => { setFilters(f => ({ ...f, department: e.target.value })); setPage(1); setSelected(null); }}>
            <option value="">All authorized departments</option>{departments.map(d => <option key={d.id} value={d.id}>{d.code} · {d.name}</option>)}</select></label>
        </div>
        {lookupError && <p className="inv-error" role="alert">{lookupError}</p>}
        {loading ? <p role="status">Loading requisitions...</p> : error ? <p className="inv-error" role="alert">{error}</p>
          : !rows.length ? <div className="inv-request-empty"><ClipboardList size={22} /><strong>No requisitions found</strong><p>Try another filter or create a draft if authorized.</p></div>
          : <div className="inv-table-scroll"><table className="inv-request-table requisition-register-table"><thead><tr><th>Requisition</th><th>Department</th><th>Needed by</th><th>Items</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>{rows.map(r => <tr key={r.id}><td data-label="Requisition"><strong>{r.requisition_number || r.id.slice(0, 8)}</strong><small>{date(r.created_at)}</small></td>
              <td data-label="Department">{departmentName(r.department_id)}</td><td data-label="Needed by">{date(r.needed_by)}</td><td data-label="Items">{r.lines.length}</td>
              <td data-label="Status"><span className={"inv-status " + (r.status === "approved" ? "inv-status-ok" : r.status === "submitted" ? "inv-status-warn" : "")}>{readable(r.status)}</span></td>
              <td data-label="Action"><button className="inv-secondary" onClick={() => select(r)}>Details</button></td></tr>)}</tbody></table></div>}
        {!loading && !error && pages > 1 && <div className="inv-report-pagination"><span>Page {page} of {pages}</span><div className="inv-filter-actions">
          <button className="inv-secondary" disabled={page <= 1} onClick={() => { setPage(p => p - 1); setSelected(null); }}>Previous</button>
          <button className="inv-secondary" disabled={page >= pages} onClick={() => { setPage(p => p + 1); setSelected(null); }}>Next</button></div></div>}
      </section>
    </>}
  </section>;
}

function LineTable({ lines }: { lines: RequisitionLine[] }) {
  return <div className="inv-table-scroll"><table className="inv-request-table"><thead><tr><th>Item</th><th>Quantity</th><th>Unit</th><th>Estimated unit price</th></tr></thead>
    <tbody>{lines.map(l => <tr key={l.id}><td>{l.description}</td><td>{l.quantity}</td><td>{l.unit_of_measure}</td>
      <td>{amount(l.estimated_unit_price)}</td></tr>)}</tbody></table></div>;
}
