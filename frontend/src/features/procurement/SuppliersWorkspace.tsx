import { useEffect, useState, type FormEvent } from "react";
import { Building2, Plus, RefreshCw, Search } from "lucide-react";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";
import type { Supplier } from "./api";

type Permission = { module_code: string; resource_code: string; action: string };
type SupplierRecord = Supplier & { gstin?: string; pan_number?: string; address?: string; payment_terms_days?: number | null };
type Fields = { supplier_code: string; name: string; contact_name: string; email: string; phone: string; gstin: string; pan_number: string; address: string; payment_terms_days: string; is_active: boolean };
const empty: Fields = { supplier_code: "", name: "", contact_name: "", email: "", phone: "", gstin: "", pan_number: "", address: "", payment_terms_days: "", is_active: true };
const fieldsFor = (s: SupplierRecord): Fields => ({ supplier_code: s.supplier_code, name: s.name, contact_name: s.contact_name || "", email: s.email || "", phone: s.phone || "", gstin: s.gstin || "", pan_number: s.pan_number || "", address: s.address || "", payment_terms_days: s.payment_terms_days == null ? "" : String(s.payment_terms_days), is_active: s.is_active });
const message = (e: unknown) => (e as ApiErrorEnvelope)?.error?.message || (e instanceof Error ? e.message : "Supplier request could not be completed.");

export function SuppliersWorkspace({ permissions }: { permissions: readonly Permission[] }) {
  const can = (action: string) => permissions.some(p => p.module_code === "FR-PRO" && p.resource_code === "suppliers" && p.action === action);
  const canView = can("view"), canCreate = can("create"), canEdit = can("update") || canCreate;
  const [draft, setDraft] = useState({ search: "", active: "all" });
  const [scope, setScope] = useState(draft);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [count, setCount] = useState(0);
  const [records, setRecords] = useState<SupplierRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState<SupplierRecord | null>(null);
  const [editor, setEditor] = useState<"new" | SupplierRecord | null>(null);
  const [form, setForm] = useState<Fields>(empty);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");
  const [confirmInactive, setConfirmInactive] = useState(false);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (!canView) return;
    const controller = new AbortController();
    const q = new URLSearchParams({ page: String(page), page_size: "25" });
    if (scope.search) q.set("search", scope.search);
    if (scope.active !== "all") q.set("active_only", scope.active);
    setLoading(true); setError("");
    void apiRequestLive<SupplierRecord[]>("/procurement/suppliers/?" + q, { signal: controller.signal }).then(r => {
      if (controller.signal.aborted) return;
      setRecords(Array.isArray(r.data) ? r.data : []);
      setPages(Number(r.meta.pagination?.total_pages || 1));
      setCount(Number(r.meta.pagination?.count ?? (Array.isArray(r.data) ? r.data.length : 0)));
    }).catch(e => { if (!controller.signal.aborted) { setError(message(e)); setRecords([]); } })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [canView, scope, page, revision]);

  function openNew() { setForm({ ...empty }); setFormError(""); setConfirmInactive(false); setEditor("new"); setSelected(null); setNotice(""); }
  function openEdit(row: SupplierRecord) { setForm(fieldsFor(row)); setFormError(""); setConfirmInactive(false); setEditor(row); setSelected(null); setNotice(""); }
  function change<K extends keyof Fields>(key: K, value: Fields[K]) { setForm(f => ({ ...f, [key]: value })); }
  async function save(e: FormEvent) {
    e.preventDefault();
    if (!editor || saving || (editor !== "new" && editor.is_active && !form.is_active && !confirmInactive)) return;
    setSaving(true); setFormError("");
    const { supplier_code, is_active, payment_terms_days, ...rest } = form;
    const payload = { ...rest, name: rest.name.trim(), payment_terms_days: payment_terms_days === "" ? null : Number(payment_terms_days) };
    try {
      if (editor === "new") await apiRequestLive("/procurement/suppliers/", { method: "POST", body: JSON.stringify({ ...payload, supplier_code: supplier_code.trim() }) });
      else await apiRequestLive("/procurement/suppliers/" + editor.id + "/", { method: "PATCH", body: JSON.stringify({ ...payload, is_active }) });
      setEditor(null); setSelected(null); setNotice("Supplier saved."); setRevision(v => v + 1); setPage(1);
    } catch (cause) { setFormError(message(cause)); }
    finally { setSaving(false); }
  }
  return <section className="inv-requests supplier-workspace" aria-label="Supplier workspace">
    <header className="inv-overview-header"><div className="inv-header-title"><span className="inv-header-icon"><Building2 size={23} aria-hidden="true" /></span>
      <div><div className="inv-eyebrow">Supply chain / Procurement</div><h2>Suppliers</h2><p>Manage the hospital supplier directory and contact details.</p></div></div>
      {canView && canCreate && <button className="inv-primary" onClick={openNew}><Plus size={16} /> New supplier</button>}
    </header>
    {!canView ? <div className="inv-request-empty"><strong>Supplier directory unavailable</strong><p>Supplier viewing permission is required.</p></div> : <>
      <section className="inv-panel supplier-filter"><form className="supplier-filter-form" onSubmit={e => {
        e.preventDefault(); setScope({ ...draft, search: draft.search.trim() }); setPage(1);
      }}><label>Search suppliers<input value={draft.search} placeholder="Code, name or contact" onChange={e => setDraft({ ...draft, search: e.target.value })} /></label>
        <label>Status<select value={draft.active} onChange={e => setDraft({ ...draft, active: e.target.value })}>
          <option value="all">All statuses</option><option value="true">Active</option><option value="false">Inactive</option></select></label>
        <button className="inv-primary"><Search size={14} /> Apply filters</button>
        <button type="button" className="inv-secondary" onClick={() => { const clear = { search: "", active: "all" }; setDraft(clear); setScope(clear); setPage(1); }}>Reset</button>
      </form></section>
      {notice && <p className="inv-notice" role="status">{notice}</p>}
      {selected && <section className="inv-panel supplier-editor" aria-label="Supplier details">
        <div className="inv-request-section-heading"><div><h3>{selected.name}</h3><p>{selected.supplier_code} · {selected.is_active ? "Active" : "Inactive"}</p></div>
          <button className="inv-secondary" onClick={() => setSelected(null)}>Close details</button></div>
        <dl className="supplier-details">{[["Contact person", selected.contact_name], ["Email", selected.email], ["Phone", selected.phone],
          ["Address", selected.address], ["GSTIN", selected.gstin], ["PAN", selected.pan_number],
          ["Payment terms", selected.payment_terms_days == null ? "" : selected.payment_terms_days + " days"]].map(([key, value]) =>
          <div key={String(key)}><dt>{key}</dt><dd>{value || "—"}</dd></div>)}</dl>
      </section>}
      {editor && <section className="inv-panel supplier-editor" aria-label={editor === "new" ? "New supplier" : "Edit supplier"}>
        <div className="inv-request-section-heading"><div><h3>{editor === "new" ? "New supplier" : "Edit supplier"}</h3><p>Enter supplier identity, contact and payment terms.</p></div>
          <button className="inv-secondary" disabled={saving} onClick={() => setEditor(null)}>Close</button></div>
        <form onSubmit={save} className="supplier-form">
          <fieldset><legend>Supplier details</legend>
            <label>Supplier code<input required maxLength={40} disabled={editor !== "new"} value={form.supplier_code} onChange={e => change("supplier_code", e.target.value)} /></label>
            <label>Supplier name<input required maxLength={180} value={form.name} onChange={e => change("name", e.target.value)} /></label>
            <label>Contact person<input maxLength={120} value={form.contact_name} onChange={e => change("contact_name", e.target.value)} /></label>
            <label>Email<input type="email" value={form.email} onChange={e => change("email", e.target.value)} /></label>
            <label>Phone<input maxLength={30} value={form.phone} onChange={e => change("phone", e.target.value)} /></label>
            <label>Address<input maxLength={255} value={form.address} onChange={e => change("address", e.target.value)} /></label>
          </fieldset>
          <fieldset><legend>Tax and payment details</legend>
            <label>GSTIN<input maxLength={20} value={form.gstin} onChange={e => change("gstin", e.target.value)} /></label>
            <label>PAN<input maxLength={16} value={form.pan_number} onChange={e => change("pan_number", e.target.value)} /></label>
            <label>Payment terms (days)<input type="number" min="0" max="365" step="1" value={form.payment_terms_days} onChange={e => change("payment_terms_days", e.target.value)} /></label>
          </fieldset>
          {editor !== "new" && <fieldset><legend>Supplier status</legend>
            <label>Status<select value={form.is_active ? "active" : "inactive"} onChange={e => { change("is_active", e.target.value === "active"); setConfirmInactive(false); }}>
              <option value="active">Active</option><option value="inactive">Inactive</option></select></label>
            {editor.is_active && !form.is_active && <label className="inv-check-label"><input type="checkbox" required checked={confirmInactive} onChange={e => setConfirmInactive(e.target.checked)} /> Confirm deactivation</label>}
          </fieldset>}
          {formError && <p className="inv-error" role="alert">{formError}</p>}
          <div className="inv-filter-actions"><button className="inv-primary" disabled={saving}>{saving ? "Saving..." : "Save supplier"}</button>
            <button type="button" className="inv-secondary" disabled={saving} onClick={() => setEditor(null)}>Cancel</button></div>
        </form>
      </section>}
      <section className="inv-panel supplier-directory"><div className="inv-request-section-heading"><div><h3>Supplier directory</h3><p>{count} {count === 1 ? "supplier" : "suppliers"} in the current scope.</p></div>
        <button className="inv-secondary" onClick={() => setRevision(v => v + 1)}><RefreshCw size={14} /> Refresh</button></div>
        {loading ? <p className="inv-request-empty" role="status">Loading suppliers...</p> : error ? <p className="inv-error" role="alert">{error}</p>
          : !records.length ? <div className="inv-request-empty"><Building2 size={22} /><strong>No suppliers found</strong><p>Adjust the filters or add a supplier if authorized.</p></div>
          : <div className="inv-table-scroll"><table className="inv-request-table"><thead><tr>
            <th>Supplier</th><th>Contact</th><th>Payment terms</th><th>Status</th><th>Actions</th>
          </tr></thead><tbody>{records.map(row => <tr key={row.id}>
            <td><strong>{row.name}</strong><small>{row.supplier_code}</small></td>
            <td>{row.contact_name || "—"}<small>{row.email || row.phone || "—"}</small></td>
            <td>{row.payment_terms_days == null ? "—" : row.payment_terms_days + " days"}</td>
            <td><span className={"inv-status " + (row.is_active ? "inv-status-ok" : "")}>{row.is_active ? "Active" : "Inactive"}</span></td>
            <td><div className="inv-row-actions"><button onClick={() => { setSelected(row); setEditor(null); }}>Details</button>
              {canEdit && <button onClick={() => openEdit(row)}>Edit</button>}</div></td>
          </tr>)}</tbody></table></div>}
        {!loading && !error && pages > 1 && <div className="inv-report-pagination"><span>Page {page} of {pages}</span>
          <div className="inv-filter-actions"><button className="inv-secondary" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>Previous</button>
            <button className="inv-secondary" disabled={page >= pages} onClick={() => setPage(p => p + 1)}>Next</button></div></div>}
      </section>
    </>}
  </section>;
}
