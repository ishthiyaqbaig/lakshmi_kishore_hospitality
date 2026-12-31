import { useEffect, useRef, useState, type FormEvent } from "react";
import { ClipboardCheck, RefreshCw, Plus, ShieldCheck } from "lucide-react";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";

type Permission = { module_code: string; resource_code: string; action: string };
type Policy = { id: string; policy_code: string; name: string; max_requisition_amount: string | null; max_po_amount: string | null;
  require_maker_checker: boolean; is_approved: boolean; is_active: boolean; managed_by_administration: boolean;
  configured_by_id: string; approved_by_id: string | null; approved_at: string | null; notes: string };
type Fields = { policy_code: string; name: string; req: string; po: string; checker: boolean; notes: string; active: boolean };
const empty: Fields = { policy_code: "", name: "", req: "", po: "", checker: true, notes: "", active: true };
const fromPolicy = (p: Policy): Fields => ({ policy_code: p.policy_code, name: p.name, req: p.max_requisition_amount ?? "", po: p.max_po_amount ?? "", checker: p.require_maker_checker, notes: p.notes || "", active: p.is_active });
const message = (e: unknown) => (e as ApiErrorEnvelope)?.error?.message || (e instanceof Error ? e.message : "Policy request could not be completed.");
const money = (v: string | null) => v == null || v === "" ? "Not set" : new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(v));
const status = (p: Policy) => !p.is_active ? "Inactive" : p.is_approved ? "Approved" : "Pending approval";

export function ApprovalPoliciesWorkspace({ permissions, currentUserId }: { permissions: readonly Permission[]; currentUserId?: string }) {
  const can = (action: string) => permissions.some(p => p.module_code === "FR-PRO" && p.resource_code === "approval_policies" && p.action === action);
  const view = can("view"), configure = can("configure"), approve = can("approve");
  const [records, setRecords] = useState<Policy[]>([]);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [count, setCount] = useState(0);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [selected, setSelected] = useState<Policy | null>(null);
  const [editor, setEditor] = useState<Policy | "new" | null>(null);
  const [form, setForm] = useState<Fields>(empty);
  const [formError, setFormError] = useState("");
  const [busy, setBusy] = useState(false);
  const [transition, setTransition] = useState<"approve" | "request-approval" | "deactivate" | null>(null);
  const [notes, setNotes] = useState("");
  const createKey = useRef(crypto.randomUUID());
  const actionKey = useRef(crypto.randomUUID());

  useEffect(() => {
    if (!view) return;
    const controller = new AbortController();
    setLoading(true); setError("");
    void apiRequestLive<Policy[]>("/procurement/approval-policies/?page=" + page + "&page_size=25", { signal: controller.signal }).then(r => {
      if (controller.signal.aborted) return;
      setRecords(Array.isArray(r.data) ? r.data : []);
      setPages(Number(r.meta.pagination?.total_pages || 1));
      setCount(Number(r.meta.pagination?.count ?? (Array.isArray(r.data) ? r.data.length : 0)));
    }).catch(e => { if (!controller.signal.aborted) { setError(message(e)); setRecords([]); } })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [view, page, revision]);

  function openNew() { setForm({ ...empty }); setEditor("new"); setSelected(null); setTransition(null); setFormError(""); setNotice(""); createKey.current = crypto.randomUUID(); }
  function openEdit(p: Policy) { setForm(fromPolicy(p)); setEditor(p); setSelected(null); setTransition(null); setFormError(""); setNotice(""); }
  function change<K extends keyof Fields>(key: K, value: Fields[K]) { setForm(f => ({ ...f, [key]: value })); }
  function choose(p: Policy) { setSelected(p); setEditor(null); setTransition(null); setNotice(""); setFormError(""); }
  async function save(e: FormEvent) {
    e.preventDefault();
    if (!editor || busy) return;
    setBusy(true); setFormError("");
    const payload = { name: form.name.trim(), max_requisition_amount: form.req || null, max_po_amount: form.po || null,
      require_maker_checker: form.checker, notes: form.notes, is_active: form.active };
    try {
      if (editor === "new") await apiRequestLive("/procurement/approval-policies/", {
        method: "POST", headers: { "Idempotency-Key": createKey.current }, body: JSON.stringify({ ...payload, policy_code: form.policy_code.trim() }),
      });
      else await apiRequestLive("/procurement/approval-policies/" + editor.id + "/", { method: "PATCH", body: JSON.stringify(payload) });
      setEditor(null); setNotice(form.active ? "Policy saved as pending approval." : "Policy saved as inactive."); setPage(1); setRevision(v => v + 1);
    } catch (e) { setFormError(message(e)); } finally { setBusy(false); }
  }
  function startAction(action: "approve" | "request-approval" | "deactivate") {
    setTransition(action); setNotes(""); setFormError(""); actionKey.current = crypto.randomUUID();
  }
  async function act(e: FormEvent) {
    e.preventDefault();
    if (!selected || !transition || busy) return;
    setBusy(true); setFormError("");
    try {
      const base = "/procurement/approval-policies/" + selected.id + "/";
      if (transition === "deactivate") await apiRequestLive(base, { method: "DELETE" });
      else await apiRequestLive(base + transition + "/", { method: "POST",
        headers: transition === "approve" ? { "Idempotency-Key": actionKey.current } : undefined,
        body: JSON.stringify(transition === "approve" ? { notes } : {}) });
      setNotice(transition === "approve" ? "Policy approved." : transition === "deactivate" ? "Policy deactivated." : "Approval requested.");
      setSelected(null); setTransition(null); setRevision(v => v + 1);
    } catch (e) { setFormError(message(e)); } finally { setBusy(false); }
  }
  return <section className="inv-requests policy-workspace" aria-label="Procurement approval policies">
    <header className="inv-overview-header"><div className="inv-header-title"><span className="inv-header-icon"><ShieldCheck size={23} aria-hidden="true" /></span>
      <div><div className="inv-eyebrow">Supply chain / Procurement</div><h2>Approval policies</h2><p>Review hospital purchase approval limits and policy decisions.</p></div></div>
      {view && configure && <button className="inv-primary" onClick={openNew}><Plus size={16} /> New policy</button>}
    </header>
    {!view ? <div className="inv-request-empty"><strong>Policy directory unavailable</strong><p>Hospital-scoped viewing permission is required.</p></div> : <>
      {notice && <p className="inv-notice" role="status">{notice}</p>}
      {editor && <section className="inv-panel supplier-editor" aria-label={editor === "new" ? "New policy" : "Edit policy"}>
        <div className="inv-request-section-heading"><div><h3>{editor === "new" ? "New policy" : "Edit policy"}</h3>
          <p>{editor === "new" ? "Configure limits for an authorized approval decision." : "Saving returns this policy to pending approval."}</p></div>
          <button className="inv-secondary" disabled={busy} onClick={() => setEditor(null)}>Close</button></div>
        <form className="supplier-form" onSubmit={save}>
          <fieldset><legend>Policy details</legend>
            <label>Policy code<input required maxLength={40} disabled={editor !== "new"} value={form.policy_code} onChange={e => change("policy_code", e.target.value)} /></label>
            <label>Policy name<input required maxLength={160} value={form.name} onChange={e => change("name", e.target.value)} /></label>
          </fieldset>
          <fieldset><legend>Approval limits</legend>
            <label>Requisition limit (INR)<input type="number" min="0" step="0.01" value={form.req} onChange={e => change("req", e.target.value)} /></label>
            <label>Purchase order limit (INR)<input type="number" min="0" step="0.01" value={form.po} onChange={e => change("po", e.target.value)} /></label>
            <label className="inv-check-label"><input type="checkbox" checked={form.checker} onChange={e => change("checker", e.target.checked)} /> Require maker-checker for execution</label>
          </fieldset>
          {editor !== "new" && !editor.is_active && <label className="inv-check-label"><input type="checkbox" checked={form.active} onChange={e => change("active", e.target.checked)} /> Reactivate after saving</label>}
          <label>Notes<input maxLength={255} value={form.notes} onChange={e => change("notes", e.target.value)} /></label>
          {formError && <p role="alert" className="inv-error">{formError}</p>}
          <div className="inv-filter-actions"><button className="inv-primary" disabled={busy}>{busy ? "Saving..." : "Save policy"}</button>
            <button type="button" className="inv-secondary" disabled={busy} onClick={() => setEditor(null)}>Cancel</button></div>
        </form>
      </section>}
      {selected && <section className="inv-panel supplier-editor" aria-label="Policy details">
        <div className="inv-request-section-heading"><div><h3>{selected.name}</h3><p>{selected.policy_code} · {status(selected)}</p></div>
          <button className="inv-secondary" disabled={busy} onClick={() => { setSelected(null); setTransition(null); }}>Close details</button></div>
        <dl className="supplier-details">{[["Requisition limit", money(selected.max_requisition_amount)], ["Purchase order limit", money(selected.max_po_amount)],
          ["Maker-checker", selected.require_maker_checker ? "Required" : "Not required for execution"], ["Managed by", selected.managed_by_administration ? "Administration" : "Procurement"],
          ["Approval date", selected.approved_at ? new Date(selected.approved_at).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) : "—"], ["Notes", selected.notes || "—"]]
          .map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        {selected.managed_by_administration ? <p className="inv-alert-scope">Manage this version in Administration → Configuration → Approval policies.</p> :
          selected.managed_by_administration === false && <div className="inv-filter-actions">
            {configure && <button className="inv-secondary" onClick={() => openEdit(selected)}>Edit policy</button>}
            {configure && selected.is_active && !selected.is_approved && <button className="inv-secondary" onClick={() => startAction("request-approval")}>Request approval</button>}
            {approve && currentUserId && selected.configured_by_id !== currentUserId && selected.is_active && !selected.is_approved &&
              <button className="inv-primary" onClick={() => startAction("approve")}>Approve policy</button>}
            {configure && selected.is_active && <button className="inv-secondary" onClick={() => startAction("deactivate")}>Deactivate</button>}
          </div>}
        {transition && <form className="supplier-form" onSubmit={act}>
          <p>{transition === "deactivate" ? "Deactivate this policy? Its approval will be cleared." : transition === "approve" ? "Confirm approval of this policy." : "Notify authorized approvers of this pending policy."}</p>
          {transition === "approve" && <label>Decision notes<input maxLength={255} value={notes} onChange={e => setNotes(e.target.value)} /></label>}
          {formError && <p className="inv-error" role="alert">{formError}</p>}
          <div className="inv-filter-actions"><button className="inv-primary" disabled={busy}>Confirm</button>
            <button type="button" className="inv-secondary" disabled={busy} onClick={() => setTransition(null)}>Cancel</button></div>
        </form>}
      </section>}
      <section className="inv-panel supplier-directory"><div className="inv-request-section-heading"><div><h3>Policy register</h3><p>{count} {count === 1 ? "policy" : "policies"} in the authorized scope.</p></div>
        <button className="inv-secondary" onClick={() => setRevision(v => v + 1)}><RefreshCw size={14} /> Refresh</button></div>
        {loading ? <p className="inv-request-empty" role="status">Loading policies...</p> : error ? <p className="inv-error" role="alert">{error}</p>
          : !records.length ? <div className="inv-request-empty"><ClipboardCheck size={22} /><strong>No policies found</strong><p>Configured policies will appear here.</p></div>
          : <div className="inv-table-scroll"><table className="inv-request-table"><thead><tr><th>Policy</th><th>Requisition limit</th><th>PO limit</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>{records.map(p => <tr key={p.id}><td><strong>{p.name}</strong><small>{p.policy_code}</small></td><td>{money(p.max_requisition_amount)}</td>
              <td>{money(p.max_po_amount)}</td><td><span className={"inv-status " + (p.is_active && p.is_approved ? "inv-status-ok" : p.is_active ? "inv-status-warn" : "")}>{status(p)}</span>
                {p.managed_by_administration && <small>Administration managed</small>}</td>
              <td><button className="inv-secondary" onClick={() => choose(p)}>Details</button></td></tr>)}</tbody></table></div>}
        {!loading && !error && pages > 1 && <div className="inv-report-pagination"><span>Page {page} of {pages}</span>
          <div className="inv-filter-actions"><button className="inv-secondary" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>Previous</button>
            <button className="inv-secondary" disabled={page >= pages} onClick={() => setPage(p => p + 1)}>Next</button></div></div>}
      </section>
    </>}
  </section>;
}
