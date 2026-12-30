import { useEffect, useRef, useState, type FormEvent } from "react";
import { FileSpreadsheet, Plus, RefreshCw } from "lucide-react";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";
import type { Requisition } from "./api";

type Permission = { module_code: string; resource_code: string; action: string };
type Supplier = { id: string; supplier_code: string; name: string };
type Rfq = { id: string; rfq_number: string; status: string; invited_supplier_ids: string[] };
type QuoteLine = { id: string; requisition_line_id: string; description: string; quantity: string; unit_price: string };
type Quote = { id: string; requisition_id: string; requisition_number: string; supplier_id: string; supplier_name: string; supplier_code: string;
  rfq_id: string | null; rfq_number: string | null; quotation_reference: string; quoted_at: string; valid_until: string | null;
  is_selected: boolean; notes: string; lines: QuoteLine[] };
type Comparison = { comparison_basis: string; quotations: { quotation_id: string; supplier_name: string; quotation_reference: string;
  quoted_total: string; is_selected: boolean; lines: { requisition_line_id: string; description: string; unit_price: string | null; extended_amount: string | null }[] }[] };
type EntryLine = { id: string; description: string; included: boolean; quantity: string; price: string };
const money = (v: string | null) => v == null ? "—" : new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(v));
const date = (v: string | null) => v ? new Date(v + (v.length === 10 ? "T12:00:00" : "")).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : "—";
const localNow = () => { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0,16); };
const errorText = (e: unknown) => (e as ApiErrorEnvelope)?.error?.message || (e instanceof Error ? e.message : "The quotation request could not be completed.");
async function allPages<T>(path: string, signal: AbortSignal): Promise<T[]> {
  const result: T[] = []; let page = 1, pages = 1;
  do {
    const r = await apiRequestLive<T[]>(path + (path.includes("?") ? "&" : "?") + "page=" + page + "&page_size=100", { signal });
    if (Array.isArray(r.data)) result.push(...r.data);
    pages = Number(r.meta.pagination?.total_pages || 1); page++;
  } while (page <= pages && !signal.aborted);
  return result;
}

export function QuotationsWorkspace({ permissions }: { permissions: readonly Permission[] }) {
  const can = (resource: string, action: string) => permissions.some(p => p.module_code === "FR-PRO" && p.resource_code === resource && p.action === action);
  const view = can("quotations", "view"), create = can("quotations", "create");
  const reqView = can("requisitions", "view"), supplierView = can("suppliers", "view");
  const [rows, setRows] = useState<Quote[]>([]), [filter, setFilter] = useState("");
  const [page, setPage] = useState(1), [pages, setPages] = useState(1), [count, setCount] = useState(0);
  const [revision, setRevision] = useState(0), [loading, setLoading] = useState(false), [error, setError] = useState("");
  const [editing, setEditing] = useState(false), [selected, setSelected] = useState<Quote | null>(null);
  const [reqs, setReqs] = useState<Requisition[]>([]), [suppliers, setSuppliers] = useState<Supplier[]>([]), [rfqs, setRfqs] = useState<Rfq[]>([]);
  const [req, setReq] = useState(""), [supplier, setSupplier] = useState(""), [rfq, setRfq] = useState("");
  const [reference, setReference] = useState(""), [quotedAt, setQuotedAt] = useState(""), [validUntil, setValidUntil] = useState(""), [notes, setNotes] = useState("");
  const [lines, setLines] = useState<EntryLine[]>([]);
  const [optionsLoading, setOptionsLoading] = useState(false), [optionError, setOptionError] = useState("");
  const [busy, setBusy] = useState(false), [formError, setFormError] = useState(""), [notice, setNotice] = useState("");
  const [confirm, setConfirm] = useState(false), [comparison, setComparison] = useState<Comparison | null>(null), [comparing, setComparing] = useState(false);
  const key = useRef(crypto.randomUUID());

  useEffect(() => {
    if (!view) return;
    const controller = new AbortController(), q = new URLSearchParams({ page: String(page), page_size: "25" });
    if (filter) q.set("selected", filter);
    setLoading(true); setError(""); setRows([]);
    void apiRequestLive<Quote[]>("/procurement/quotations/?" + q, { signal: controller.signal }).then(r => {
      if (controller.signal.aborted) return;
      const data = Array.isArray(r.data) ? r.data : [];
      setRows(data); setPages(Number(r.meta.pagination?.total_pages || 1)); setCount(Number(r.meta.pagination?.count ?? data.length));
    }).catch(e => { if (!controller.signal.aborted) setError(errorText(e)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [view, page, filter, revision]);

  useEffect(() => {
    if (!editing) return;
    const controller = new AbortController();
    setOptionsLoading(true); setOptionError(""); setReqs([]); setSuppliers([]);
    const requests = [
      reqView ? Promise.all(["submitted", "approved"].map(s => allPages<Requisition>("/procurement/requisitions/?status=" + s, controller.signal)))
        .then(parts => { if (!controller.signal.aborted) setReqs(parts.flat()); })
        : Promise.reject(new Error("Requisition viewing permission is required.")),
      supplierView ? allPages<Supplier>("/procurement/suppliers/?active_only=true", controller.signal)
        .then(data => { if (!controller.signal.aborted) setSuppliers(data); })
        : Promise.reject(new Error("Supplier viewing permission is required.")),
    ];
    void Promise.allSettled(requests).then(results => {
      if (controller.signal.aborted) return;
      setOptionError(results.filter((r): r is PromiseRejectedResult => r.status === "rejected").map(r => errorText(r.reason)).join(" "));
      setOptionsLoading(false);
    });
    return () => controller.abort();
  }, [editing, reqView, supplierView]);

  useEffect(() => {
    setRfqs([]);
    if (!editing || !req) return;
    const controller = new AbortController();
    void allPages<Rfq>("/procurement/rfqs/?requisition_id=" + req + "&status=issued", controller.signal)
      .then(data => { if (!controller.signal.aborted) setRfqs(data); })
      .catch(e => { if (!controller.signal.aborted) setOptionError(errorText(e)); });
    return () => controller.abort();
  }, [editing, req]);

  function openNew() {
    setEditing(true); setSelected(null); setConfirm(false); setComparison(null); setFormError(""); setNotice("");
    setReq(""); setSupplier(""); setRfq(""); setReference(""); setQuotedAt(localNow()); setValidUntil(""); setNotes(""); setLines([]);
    key.current = crypto.randomUUID();
  }
  function changeReq(id: string) {
    setReq(id); setRfq(""); setSupplier("");
    const r = reqs.find(x => x.id === id);
    setLines((r?.lines || []).map(l => ({ id: l.id, description: l.description, included: true, quantity: l.quantity, price: "" })));
  }
  function changeRfq(id: string) { setRfq(id); setSupplier(""); }
  function lineChange(id: string, change: Partial<EntryLine>) { setLines(prev => prev.map(l => l.id === id ? { ...l, ...change } : l)); }
  const invited = rfqs.find(r => r.id === rfq)?.invited_supplier_ids || [];
  const availableSuppliers = invited.length ? suppliers.filter(s => invited.includes(s.id)) : suppliers;
  async function save(e: FormEvent) {
    e.preventDefault(); if (busy || !req || !supplier || !lines.some(l => l.included)) return;
    setBusy(true); setFormError("");
    try {
      await apiRequestLive("/procurement/quotations/", { method: "POST", headers: { "Idempotency-Key": key.current },
        body: JSON.stringify({ requisition_id: req, supplier_id: supplier, rfq_id: rfq || null, quotation_reference: reference.trim(),
          quoted_at: new Date(quotedAt).toISOString(), valid_until: validUntil || null, notes: notes.trim(),
          lines: lines.filter(l => l.included).map(l => ({ requisition_line_id: l.id, quantity: l.quantity, unit_price: l.price })) }) });
      setEditing(false); setNotice("Quotation recorded."); setFilter(""); setPage(1); setRevision(v => v + 1);
    } catch (e) { setFormError(errorText(e)); } finally { setBusy(false); }
  }
  function select(row: Quote) { setSelected(row); setEditing(false); setConfirm(false); setComparison(null); setFormError(""); setNotice(""); }
  async function choose(e: FormEvent) {
    e.preventDefault(); if (!selected || busy) return;
    setBusy(true); setFormError("");
    try {
      await apiRequestLive("/procurement/quotations/" + selected.id + "/select/", { method: "POST", body: "{}" });
      setSelected(null); setConfirm(false); setComparison(null); setNotice("Quotation selected."); setRevision(v => v + 1);
    } catch (e) { setFormError(errorText(e)); } finally { setBusy(false); }
  }
  async function compare() {
    if (!selected) return;
    setComparing(true); setFormError("");
    try { const r = await apiRequestLive<Comparison>("/procurement/quotations/compare/" + selected.requisition_id + "/"); setComparison(r.data); }
    catch (e) { setFormError(errorText(e)); } finally { setComparing(false); }
  }
  return <section className="inv-requests quotations-workspace" aria-label="Supplier quotations">
    <header className="inv-overview-header"><div className="inv-header-title"><span className="inv-header-icon"><FileSpreadsheet size={23} aria-hidden="true" /></span>
      <div><div className="inv-eyebrow">Supply chain / Procurement</div><h2>Quotations</h2><p>Record supplier responses, compare prices and select a quotation.</p></div></div>
      {view && create && <button className="inv-primary" onClick={openNew}><Plus size={16} /> Record quotation</button>}
    </header>
    {!view ? <div className="inv-request-empty">Quotation viewing permission is required.</div> : <>
      {notice && <p className="inv-notice" role="status">{notice}</p>}
      {editing && <section className="inv-panel supplier-editor" aria-label="Record quotation">
        <div className="inv-request-section-heading"><div><h3>Record quotation</h3><p>Enter the supplier's quoted quantities and unit prices.</p></div>
          <button className="inv-secondary" disabled={busy} onClick={() => setEditing(false)}>Close</button></div>
        <form className="supplier-form" onSubmit={save}>
          <fieldset><legend>Source and supplier</legend>
            <label>Requisition<select required value={req} onChange={e => changeReq(e.target.value)}><option value="">Select requisition</option>
              {reqs.map(r => <option key={r.id} value={r.id}>{r.requisition_number || r.id.slice(0,8)} · {r.status}</option>)}</select></label>
            <label>RFQ (optional)<select value={rfq} disabled={!req} onChange={e => changeRfq(e.target.value)}><option value="">No linked RFQ</option>
              {rfqs.map(r => <option key={r.id} value={r.id}>{r.rfq_number}</option>)}</select></label>
            <label>Supplier<select required value={supplier} disabled={!req} onChange={e => setSupplier(e.target.value)}><option value="">Select supplier</option>
              {availableSuppliers.map(s => <option key={s.id} value={s.id}>{s.supplier_code} · {s.name}</option>)}</select></label>
          </fieldset>
          <fieldset><legend>Quotation details</legend>
            <label>Quotation reference<input required maxLength={100} value={reference} onChange={e => setReference(e.target.value)} /></label>
            <label>Quoted at<input required type="datetime-local" value={quotedAt} onChange={e => setQuotedAt(e.target.value)} /></label>
            <label>Valid until<input type="date" value={validUntil} onChange={e => setValidUntil(e.target.value)} /></label>
          </fieldset>
          <fieldset><legend>Quoted items</legend>
            {!req && <p>Select a requisition to load its items.</p>}
            {lines.map(l => <div key={l.id} className="quotation-line-editor">
              <label className="inv-check-label"><input type="checkbox" checked={l.included} onChange={e => lineChange(l.id, { included: e.target.checked })} /> {l.description}</label>
              <label>Quoted quantity<input required={l.included} disabled={!l.included} type="number" min="0.001" step="0.001" value={l.quantity} onChange={e => lineChange(l.id, { quantity: e.target.value })} /></label>
              <label>Unit price (INR)<input required={l.included} disabled={!l.included} type="number" min="0" step="0.01" value={l.price} onChange={e => lineChange(l.id, { price: e.target.value })} /></label>
            </div>)}
          </fieldset>
          <label>Notes<textarea value={notes} onChange={e => setNotes(e.target.value)} /></label>
          {optionsLoading && <p role="status">Loading references...</p>}
          {optionError && <p role="alert" className="inv-error">{optionError}</p>}
          {formError && <p role="alert" className="inv-error">{formError}</p>}
          <div className="inv-filter-actions"><button className="inv-primary" disabled={busy || optionsLoading || !lines.some(l => l.included)}>Save quotation</button>
            <button type="button" className="inv-secondary" disabled={busy} onClick={() => setEditing(false)}>Cancel</button></div>
        </form>
      </section>}
      {selected && <section className="inv-panel supplier-editor" aria-label="Quotation details">
        <div className="inv-request-section-heading"><div><h3>{selected.quotation_reference}</h3><p>{selected.supplier_code} · {selected.supplier_name}</p></div>
          <button className="inv-secondary" disabled={busy} onClick={() => { setSelected(null); setComparison(null); }}>Close details</button></div>
        <dl className="supplier-details">{[["Requisition", selected.requisition_number], ["RFQ", selected.rfq_number || "—"],
          ["Quoted", date(selected.quoted_at)], ["Valid until", date(selected.valid_until)], ["Selection", selected.is_selected ? "Selected" : "Not selected"],
          ["Notes", selected.notes || "—"]].map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        <div className="inv-table-scroll"><table className="inv-request-table"><thead><tr><th>Item</th><th>Quantity</th><th>Unit price</th></tr></thead>
          <tbody>{selected.lines.map(l => <tr key={l.id}><td>{l.description}</td><td>{l.quantity}</td><td>{money(l.unit_price)}</td></tr>)}</tbody></table></div>
        <div className="inv-filter-actions">
          <button className="inv-secondary" disabled={comparing} onClick={() => void compare()}>{comparing ? "Loading..." : "Compare quotations"}</button>
          {create && !selected.is_selected && !confirm && <button className="inv-primary" onClick={() => setConfirm(true)}>Select quotation</button>}
        </div>
        {confirm && <form className="supplier-form" onSubmit={choose}><p>Confirm selection? Any previous selection for this requisition will be replaced.</p>
          <div className="inv-filter-actions"><button className="inv-primary" disabled={busy}>Confirm selection</button>
            <button type="button" className="inv-secondary" onClick={() => setConfirm(false)}>Cancel</button></div></form>}
        {formError && <p className="inv-error" role="alert">{formError}</p>}
        {comparison && <section className="supplier-form"><h4>Quotation comparison</h4><p>{comparison.comparison_basis}</p>
          {!comparison.quotations.length ? <p>No quotations recorded.</p> : comparison.quotations.map(q => <div className="inv-panel supplier-editor" key={q.quotation_id}>
            <strong>{q.supplier_name} · {q.quotation_reference}{q.is_selected ? " · Selected" : ""}</strong><span>Quoted total {money(q.quoted_total)}</span>
            {q.lines.map(l => <div key={l.requisition_line_id}>{l.description} · {money(l.unit_price)} per unit · {money(l.extended_amount)}</div>)}
          </div>)}</section>}
      </section>}
      <section className="inv-panel supplier-directory">
        <div className="inv-request-section-heading"><div><h3>Quotation register</h3><p>{count} {count === 1 ? "quotation" : "quotations"} in the authorized scope.</p></div>
          <button className="inv-secondary" onClick={() => setRevision(v => v + 1)}><RefreshCw size={14} /> Refresh</button></div>
        <div className="supplier-filter-form"><label>Selection<select value={filter} onChange={e => { setFilter(e.target.value); setPage(1); setSelected(null); }}>
          <option value="">All quotations</option><option value="true">Selected</option><option value="false">Not selected</option></select></label></div>
        {loading ? <p role="status">Loading quotations...</p> : error ? <p className="inv-error" role="alert">{error}</p>
          : !rows.length ? <div className="inv-request-empty"><FileSpreadsheet size={22} /><strong>No quotations found</strong><p>Try another filter or record a quotation.</p></div>
          : <div className="inv-table-scroll"><table className="inv-request-table quotation-register-table"><thead><tr><th>Reference</th><th>Supplier</th><th>Requisition</th><th>Quoted</th><th>Selection</th><th>Action</th></tr></thead>
            <tbody>{rows.map(r => <tr key={r.id}><td data-label="Reference"><strong>{r.quotation_reference}</strong><small>{r.rfq_number || "Direct quotation"}</small></td>
              <td data-label="Supplier">{r.supplier_code} · {r.supplier_name}</td><td data-label="Requisition">{r.requisition_number}</td>
              <td data-label="Quoted">{date(r.quoted_at)}</td><td data-label="Selection"><span className={"inv-status " + (r.is_selected ? "inv-status-ok" : "")}>{r.is_selected ? "Selected" : "Not selected"}</span></td>
              <td data-label="Action"><button className="inv-secondary" onClick={() => select(r)}>Details</button></td></tr>)}</tbody></table></div>}
        {!loading && !error && pages > 1 && <div className="inv-report-pagination"><span>Page {page} of {pages}</span><div className="inv-filter-actions">
          <button className="inv-secondary" disabled={page <= 1} onClick={() => { setPage(p => p - 1); setSelected(null); }}>Previous</button>
          <button className="inv-secondary" disabled={page >= pages} onClick={() => { setPage(p => p + 1); setSelected(null); }}>Next</button></div></div>}
      </section>
    </>}
  </section>;
}
