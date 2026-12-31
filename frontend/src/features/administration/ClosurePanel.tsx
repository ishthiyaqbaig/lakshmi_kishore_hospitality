import { useEffect, useState, type FormEvent } from "react";
import { CalendarDays, Plus, RefreshCw } from "lucide-react";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { apiRequest } from "@/lib/api/client";
import { useAuth, extractApiErrorMessage } from "@/features/iam/authContextHelpers";
import { Button } from "@/components/ui/button";
import { GovernanceCard as Card } from "./GovernanceCard";
import { listDepartments, type AdminDepartment } from "./api";

type Closure = { id: string; department: string | null; date: string; reason: string; active: boolean };
export function ClosurePanel() {
  const { user } = useAuth();
  const canEdit = !!user?.effective_permissions?.some(p => p.module_code === "FR-ADM" && p.resource_code === "master_data" && p.action === "configure");
  const [rows, setRows] = useState<Closure[]>([]);
  const [departments, setDepartments] = useState<AdminDepartment[]>([]);
  const [draft, setDraft] = useState({department: "", date: "", reason: "", active: true});
  const [editing, setEditing] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [message, setMessage] = useState("");
  async function load() {
    setLoading(true); setError("");
    try {
      const [closures, depts] = await Promise.all([apiRequest<Closure[]>("/admin/closures/"), listDepartments()]);
      setRows(closures.data); setDepartments(depts);
    } catch (e) { setError(extractApiErrorMessage(e)); } finally { setLoading(false); }
  }
  useEffect(() => { void load(); }, []);
  async function save(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError("");
    try {
      await apiRequest("/admin/closures/" + (editing ? editing + "/" : ""), {method: editing ? "PUT" : "POST",
        body: JSON.stringify({...draft, department: draft.department || null})});
      setEditing(""); setShowForm(false); setDraft({department: "", date: "", reason: "", active: true}); setMessage("Closure saved."); await load();
    } catch (e) { setError(extractApiErrorMessage(e)); } finally { setBusy(false); }
  }
  function open(row?: Closure) {
    setEditing(row?.id ?? "");
    setDraft(row ? { department: row.department ?? "", date: row.date, reason: row.reason, active: row.active } :
      { department: "", date: "", reason: "", active: true });
    setError(""); setMessage(""); setShowForm(true);
  }
  const scopeName = (id: string | null) => id ? departments.find(d => d.id === id)?.name ?? "Department" : "Hospital-wide";
  const filtered = rows.filter(r => (!status || String(r.active) === status) &&
    [r.date, r.reason, scopeName(r.department)].some(v => v.toLowerCase().includes(search.trim().toLowerCase())));
  return <div className="admin-policy-panel">
    <header className="governance-heading">
      <div className="governance-heading-icon"><CalendarDays size={22} aria-hidden="true" /></div>
      <div className="governance-heading-copy"><p className="governance-eyebrow">Scheduling governance</p>
        <h2>Operational closures</h2>
        <p className="governance-description">Manage dates when new appointment bookings are unavailable. Resolve existing appointments before activating a closure.</p>
      </div>
    </header>
    {error && <div role="alert" className="governance-card"><p>{error}</p>
      {!showForm && <Button variant="secondary" onClick={() => void load()}>Reload closures</Button>}</div>}
    {message && <p role="status" className="text-sm text-muted">{message}</p>}
    {canEdit && showForm && <Card className="admin-policy-section">
      <div className="account-section-heading"><div><h2>{editing ? "Edit closure" : "Add closure"}</h2>
        <p>Set the date, scope and reason for this closure.</p></div></div>
      <form onSubmit={save} className="admin-policy-form">
        <label>Scope<select value={draft.department} onChange={e => setDraft({...draft, department: e.target.value})}>
          <option value="">Hospital-wide</option>{departments.filter(d => d.is_active).map(d => <option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
        <label>Date<input type="date" required value={draft.date} onChange={e => setDraft({...draft, date: e.target.value})}/></label>
        <label className="admin-policy-wide">Reason<input required maxLength={250} value={draft.reason} onChange={e => setDraft({...draft, reason: e.target.value})}/></label>
        <label className="admin-closure-active"><input type="checkbox" checked={draft.active} onChange={e => setDraft({...draft, active: e.target.checked})}/> Active</label>
        <div className="admin-policy-wide flex flex-wrap gap-2"><Button type="submit" disabled={busy}>{editing ? "Save changes" : "Add closure"}</Button>
          <Button type="button" variant="secondary" disabled={busy} onClick={() => {setShowForm(false); setError("");}}>Cancel</Button></div>
      </form>
    </Card>}
    <Card className="admin-policy-section">
      <div className="admin-audit-header"><div><h2>Closure dates</h2><p className="text-sm text-muted">Hospital and department booking closures.</p></div>
        <div className="flex flex-wrap gap-2"><Button type="button" variant="secondary" disabled={loading} onClick={() => void load()}><RefreshCw size={15}/> Refresh</Button>
          {canEdit && <Button type="button" onClick={() => open()}><Plus size={16}/> Add closure</Button>}</div></div>
      <div className="admin-number-filters">
        <label>Search closures<input value={search} placeholder="Date, scope or reason" onChange={e => setSearch(e.target.value)}/></label>
        <label>Status<select value={status} onChange={e => setStatus(e.target.value)}><option value="">All statuses</option><option value="true">Active</option><option value="false">Inactive</option></select></label>
      </div>
      {loading ? <p role="status" className="text-muted">Loading closures…</p> : error ? null : !filtered.length ?
        <p className="text-sm text-muted">{rows.length ? "No closures match these filters." : "No closure dates configured."}</p> :
        <div className="admin-number-table-wrap"><table className="admin-number-table">
          <thead><tr><th>Date</th><th>Scope</th><th>Reason</th><th>Status</th>{canEdit && <th>Action</th>}</tr></thead>
          <tbody>{filtered.map(r => <tr key={r.id}><td>{r.date}</td><td>{scopeName(r.department)}</td><td className="admin-closure-reason">{r.reason}</td>
            <td><StatusBadge label={r.active ? "Active" : "Inactive"} tone={r.active ? "ok" : "warn"}/></td>
            {canEdit && <td><Button type="button" variant="secondary" aria-label={`Edit closure ${r.date}`} onClick={() => open(r)}>Edit</Button></td>}</tr>)}</tbody>
        </table></div>}
      {!loading && !error && <p className="text-xs text-muted">{filtered.length} of {rows.length} closures</p>}
    </Card>
  </div>;
}
