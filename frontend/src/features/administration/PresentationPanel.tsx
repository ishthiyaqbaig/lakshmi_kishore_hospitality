import { useEffect, useState, type FormEvent } from "react";
import { Palette, FileText, History } from "lucide-react";
import { apiRequest, apiUrl } from "@/lib/api/client";
import { useAuth, extractApiErrorMessage } from "@/features/iam/authContextHelpers";
import { Button } from "@/components/ui/button";
import { GovernanceCard as Card } from "./GovernanceCard";

type Kind = "branding" | "prescription" | "invoice" | "report";
type Version = { id: string; kind: Kind; language: string; version: number; enabled: boolean; display_name: string;
  primary_color: string; accent_color: string; contact_line: string; header: string; footer: string; reason: string; has_logo: boolean };
const empty = { enabled: true, display_name: "", primary_color: "#102D43", accent_color: "#087F80",
  contact_line: "", header: "", footer: "", reason: "" };

export function PresentationPanel() {
  const { user } = useAuth();
  const canEdit = !!user?.effective_permissions?.some(p => p.module_code === "FR-ADM" && p.resource_code === "master_data" && p.action === "configure");
  const [kind, setKind] = useState<Kind>("branding");
  const [language, setLanguage] = useState("en");
  const [rows, setRows] = useState<Version[]>([]);
  const [draft, setDraft] = useState(empty);
  const [logo, setLogo] = useState<File | null>(null);
  const [removeLogo, setRemoveLogo] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState("");
  const [loading, setLoading] = useState(true);
  async function load() {
    setLoading(true);
    try { setRows((await apiRequest<Version[]>("/admin/presentation/")).data); }
    catch (e) { setError(extractApiErrorMessage(e)); } finally { setLoading(false); }
  }
  useEffect(() => { void load(); }, []);
  useEffect(() => {
    return () => { if (preview) URL.revokeObjectURL(preview); };
  }, [preview]);
  function edit(row?: Version) {
    setDraft(row ? { enabled: row.enabled, display_name: row.display_name, primary_color: row.primary_color,
      accent_color: row.accent_color, contact_line: row.contact_line, header: row.header, footer: row.footer, reason: "" } : empty);
    setLogo(null); setRemoveLogo(false); setMessage(""); setError(""); setPreview("");
  }
  function form() {
    const body = new FormData();
    Object.entries({ ...draft, kind, language: kind === "branding" ? "en" : language, remove_logo: removeLogo })
      .forEach(([k, v]) => body.append(k, String(v)));
    if (logo) body.append("logo", logo);
    return body;
  }
  async function save(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError(""); setMessage("");
    try { await apiRequest("/admin/presentation/", { method: "POST", body: form() }); await load(); edit(); setMessage("New version saved."); }
    catch (e) { setError(extractApiErrorMessage(e)); } finally { setBusy(false); }
  }
  async function showPreview() {
    setBusy(true); setError("");
    try {
      const csrf = document.cookie.split("; ").find(c => c.startsWith("csrftoken="))?.split("=")[1] ?? "";
      const response = await fetch(apiUrl("/admin/presentation/preview/"), { method: "POST", credentials: "include",
        headers: { "X-CSRFToken": decodeURIComponent(csrf) }, body: form() });
      if (!response.ok) throw new Error("Unable to preview this template.");
      setPreview(URL.createObjectURL(await response.blob()));
    } catch (e) { setError(e instanceof Error ? e.message : "Preview failed."); } finally { setBusy(false); }
  }
  const versions = rows.filter(r => r.kind === kind && r.language === (kind === "branding" ? "en" : language));
  const names: Record<Kind, string> = { branding: "Hospital branding", prescription: "Prescription", invoice: "Invoice", report: "Report" };
  const update = (field: keyof typeof draft, value: string | boolean) => setDraft(d => ({ ...d, [field]: value }));
  return <div className="admin-policy-panel">
    <header className="governance-heading">
      <div className="governance-heading-icon"><Palette size={22} aria-hidden="true"/></div>
      <div className="governance-heading-copy"><p className="governance-eyebrow">Presentation settings</p>
        <h2>Hospital branding &amp; templates</h2>
        <p className="governance-description">Manage hospital identity and document layouts. Publishing creates a new version. Finalized documents keep their original presentation.</p>
      </div>
    </header>
    {error && <div role="alert" className="governance-card"><p>{error}</p><Button variant="secondary" onClick={() => {setError(""); void load();}}>Reload versions</Button></div>}
    {message && <p role="status" className="text-sm text-muted">{message}</p>}
    <Card className="admin-policy-section">
      <div className="account-section-heading"><span className="account-section-icon"><FileText size={19} aria-hidden="true"/></span>
        <div><h2>Choose a template</h2><p>Select the presentation you want to manage.</p></div></div>
      <div className="admin-policy-form">
        <label>Document type<select value={kind} onChange={e => {setKind(e.target.value as Kind); edit();}}>
          {(Object.keys(names) as Kind[]).map(k => <option key={k} value={k}>{names[k]}</option>)}</select></label>
        {kind !== "branding" && <label>Document language<select value={language} onChange={e => {setLanguage(e.target.value); edit();}}>
          { [["en","English"],["te","Telugu"],["hi","Hindi"],["ur","Urdu"]].map(([v,l]) => <option key={v} value={v}>{l}</option>)}</select></label>}
      </div>
    </Card>
    {canEdit && <Card className="admin-policy-section">
      <div className="account-section-heading"><div><h2>Prepare new version</h2>
        <p>Enter the desired settings and a reason for the change.</p></div></div>
      <form onSubmit={save} className="admin-policy-form">
        {kind === "branding" ? <>
          <label className="admin-policy-wide">Hospital display name<input maxLength={200} value={draft.display_name} onChange={e => update("display_name", e.target.value)}/></label>
          {(["primary_color", "accent_color"] as const).map(field => <label key={field}>{field === "primary_color" ? "Primary color" : "Accent color"}
            <span className="admin-color-field"><input type="color" aria-label={field === "primary_color" ? "Choose primary color" : "Choose accent color"}
              value={/^#[0-9a-fA-F]{6}$/.test(draft[field]) ? draft[field] : "#000000"} onChange={e => update(field, e.target.value)}/>
              <input required pattern="#[0-9a-fA-F]{6}" maxLength={7} value={draft[field]} onChange={e => update(field, e.target.value)}/></span>
          </label>)}
          <label className="admin-policy-wide">Contact information<input maxLength={250} value={draft.contact_line} onChange={e => update("contact_line", e.target.value)}/></label>
        </> : <p className="admin-policy-wide text-sm text-muted">Available placeholders {"{hospital_name}, {document_title}, {document_number}"}.</p>}
        <label className="admin-policy-wide">Document header<input maxLength={250} value={draft.header} onChange={e => update("header", e.target.value)}/></label>
        <label className="admin-policy-wide">Document footer<input maxLength={250} value={draft.footer} onChange={e => update("footer", e.target.value)}/></label>
        {kind === "branding" && <div className="admin-policy-wide admin-logo-controls">
          <label>Hospital logo<input type="file" accept="image/png,image/jpeg" onChange={e => {setLogo(e.target.files?.[0] ?? null); setRemoveLogo(false);}}/></label>
          <p className="text-xs text-muted">PNG or JPEG, up to 1 MB and 1600 × 1600 pixels. Leave empty to retain the current logo.</p>
          <label className="admin-closure-active"><input type="checkbox" checked={removeLogo} onChange={e => setRemoveLogo(e.target.checked)}/> Remove current logo</label>
        </div>}
        <label className="admin-policy-wide">Reason for change<input required maxLength={500} value={draft.reason} onChange={e => update("reason", e.target.value)}/></label>
        <label className="admin-closure-active"><input type="checkbox" checked={draft.enabled} onChange={e => update("enabled", e.target.checked)}/> Enable this version</label>
        <div className="admin-policy-wide flex flex-wrap gap-2"><Button disabled={busy} type="submit">Publish new version</Button>
          <Button type="button" variant="secondary" disabled={busy || !draft.reason.trim()} onClick={() => void showPreview()}>Preview PDF</Button></div>
      </form>
      {preview && <iframe title="Document preview" src={preview} className="h-96 w-full rounded-lg border border-line"/>}
    </Card>}
    <Card className="admin-policy-section">
      <div className="account-section-heading"><span className="account-section-icon"><History size={19} aria-hidden="true"/></span>
        <div><h2>Version history</h2><p>Review previous versions for the selected template.</p></div></div>
      {loading ? <p role="status">Loading versions…</p> : !versions.length ? <p className="text-sm text-muted">No versions configured for this template.</p> :
        versions.map(r => <div className="admin-policy-item" key={r.id}><div><strong>Version {r.version}</strong>
          <p>{r.enabled ? "Enabled" : "Disabled"} · {r.reason}</p></div>
          {canEdit && <Button type="button" variant="secondary" onClick={() => edit(r)}>Use as draft</Button>}</div>)}
    </Card>
  </div>;
}
