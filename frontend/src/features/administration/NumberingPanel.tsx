import { useEffect, useRef, useState, type FormEvent } from "react";
import { Hash, Plus, Pencil, RefreshCw } from "lucide-react";
import { GovernanceCard as Card } from "./GovernanceCard";
import { Button } from "@/components/ui/button";
import { useAuth, extractApiErrorMessage } from "@/features/iam/authContextHelpers";
import { listDocumentSequences, createDocumentSequence, patchDocumentSequence, type AdminDocumentSequence } from "./api";

const emptyDraft = { document_type: "", prefix: "", financial_year: "", padding_length: 6 };
const displayType = (value: string) => value.toLowerCase().replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());

export function NumberingPanel() {
  const { user } = useAuth();
  const canEdit = !!user?.effective_permissions?.some(p => p.module_code === "FR-ADM" && p.resource_code === "document_sequences" && p.action === "configure");
  const [rows, setRows] = useState<AdminDocumentSequence[]>([]);
  const [draft, setDraft] = useState(emptyDraft);
  const [editor, setEditor] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [year, setYear] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const editorRef = useRef<HTMLInputElement>(null);
  async function load() {
    setLoading(true); setError("");
    try { setRows(await listDocumentSequences()); }
    catch (e) { setError(extractApiErrorMessage(e)); }
    finally { setLoading(false); }
  }
  useEffect(() => { void load(); }, []);
  useEffect(() => { if (editor) editorRef.current?.focus(); }, [editor]);
  function open(row?: AdminDocumentSequence) {
    setDraft(row ? { document_type: row.document_type, prefix: row.prefix, financial_year: row.financial_year, padding_length: row.padding_length } : emptyDraft);
    setEditor(row?.id ?? "new"); setError(""); setMessage("");
  }
  async function save(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError(""); setMessage("");
    try {
      if (editor && editor !== "new") await patchDocumentSequence(editor, { prefix: draft.prefix, padding_length: draft.padding_length });
      else await createDocumentSequence(draft);
      setEditor(null); setDraft(emptyDraft); setMessage("Document sequence saved.");
      await load();
    } catch (e) { setError(extractApiErrorMessage(e)); } finally { setBusy(false); }
  }
  const years = [...new Set(rows.map(r => r.financial_year))].sort().reverse();
  const filtered = rows.filter(r => (!year || r.financial_year === year) &&
    [r.document_type, displayType(r.document_type), r.prefix, r.financial_year].some(v => v.toLowerCase().includes(search.trim().toLowerCase())));
  return <div className="admin-policy-panel">
    <header className="governance-heading">
      <div className="governance-heading-icon"><Hash size={22} aria-hidden="true" /></div>
      <div className="governance-heading-copy"><p className="governance-eyebrow">Document governance</p>
        <h2>Document numbering</h2><p className="governance-description">Manage document prefixes and numbering formats by financial year. Current counters are maintained by document services.</p>
      </div>
    </header>
    {error && <div role="alert" className="governance-card"><p>{error}</p><Button variant="secondary" onClick={() => void load()}>Reload sequences</Button></div>}
    {message && <p role="status" className="text-sm text-muted">{message}</p>}
    {canEdit && editor && <Card className="admin-policy-section">
      <div className="account-section-heading"><div><h2>{editor === "new" ? "Create sequence" : "Edit sequence"}</h2>
        <p>Changes apply to the numbering format. Existing counters cannot be reset here.</p></div></div>
      <form onSubmit={save} className="admin-policy-form">
        <label>Document type<input required disabled={editor !== "new"} value={draft.document_type} onChange={e => setDraft({ ...draft, document_type: e.target.value })} /></label>
        <label>Financial year<input required disabled={editor !== "new"} value={draft.financial_year} onChange={e => setDraft({ ...draft, financial_year: e.target.value })} /></label>
        <label>Prefix<input ref={editorRef} required value={draft.prefix} onChange={e => setDraft({ ...draft, prefix: e.target.value })} /></label>
        <label>Number padding<input type="number" min={4} max={10} required value={draft.padding_length} onChange={e => setDraft({ ...draft, padding_length: Number(e.target.value) })} /></label>
        <div className="admin-policy-wide flex flex-wrap gap-2"><Button type="submit" disabled={busy}>{editor === "new" ? "Create sequence" : "Save changes"}</Button>
          <Button type="button" variant="secondary" disabled={busy} onClick={() => setEditor(null)}>Cancel</Button></div>
      </form>
    </Card>}
    <Card className="admin-policy-section">
      <div className="admin-audit-header">
        <div><h2>Numbering sequences</h2><p className="text-sm text-muted">Configured document types and their current counters.</p></div>
        <div className="flex flex-wrap gap-2"><Button type="button" variant="secondary" disabled={loading} onClick={() => void load()}><RefreshCw size={15} /> Refresh</Button>
          {canEdit && <Button type="button" onClick={() => open()}><Plus size={16} /> Create sequence</Button>}</div>
      </div>
      <div className="admin-number-filters">
        <label>Search sequences<input value={search} placeholder="Document type or prefix" onChange={e => setSearch(e.target.value)} /></label>
        <label>Financial year<select value={year} onChange={e => setYear(e.target.value)}><option value="">All years</option>
          {years.map(y => <option key={y} value={y}>{y}</option>)}</select></label>
      </div>
      {loading ? <p role="status" className="text-muted">Loading sequences…</p> : error ? null : !filtered.length ?
        <p className="text-sm text-muted">{rows.length ? "No sequences match these filters." : "No document sequences configured."}</p> :
        <div className="admin-number-table-wrap"><table className="admin-number-table">
          <thead><tr><th>Document type</th><th>Prefix</th><th>Financial year</th><th>Current value</th><th>Padding</th>{canEdit && <th>Action</th>}</tr></thead>
          <tbody>{filtered.map(r => <tr key={r.id}><td><strong>{r.document_type}</strong></td><td><code>{r.prefix}</code></td>
            <td>{r.financial_year}</td><td className="tabular-nums">{r.current_value.toLocaleString()}</td><td>{r.padding_length}</td>
            {canEdit && <td><Button type="button" variant="secondary" aria-label={`Edit ${displayType(r.document_type)} ${r.financial_year}`} onClick={() => open(r)}><Pencil size={14} /> Edit</Button></td>}
          </tr>)}</tbody></table></div>}
      {!loading && !error && <p className="text-xs text-muted">{filtered.length} of {rows.length} sequences</p>}
    </Card>
  </div>;
}
