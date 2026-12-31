import { GovernanceHeading } from "./GovernanceCard";
import { Activity } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { apiRequest } from "@/lib/api/client";
import { Button } from "@/components/ui/button";
import { GovernanceCard as Card } from "./GovernanceCard";
import { useAuth, extractApiErrorMessage } from "@/features/iam/authContextHelpers";
import { ProviderControls } from "./ProviderControls";
import { ComplianceEvidencePanel } from "./ComplianceEvidencePanel";
import { SystemAuditPanel } from "./SystemAuditPanel";
import { SystemBackupPanel } from "./SystemBackupPanel";

type Health = { checked_at: string; checks: Record<string, string> };
type Config = { key: string; value: string; version: number };
type History = { id: string; time: string; actor_username?: string | null; reason: string; before: { value: string | null } | null; after: { key: string; value: string; version: number } };

export function SystemOperationsPanel() {
  const { user } = useAuth();
  const canConfigure = !!user?.effective_permissions?.some(p => p.module_code === "FR-SYS" && p.resource_code === "audit" && p.action === "configure");
  const [health, setHealth] = useState<Health | null>(null);
  const [configs, setConfigs] = useState<Config[]>([]);
  const [history, setHistory] = useState<History[]>([]);
  const [value, setValue] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function refresh() {
    setError("");
    try {
      const [h, c, a] = await Promise.all([apiRequest<Health>("/audit/health/"),
        apiRequest<Config[]>("/audit/configuration/"), apiRequest<History[]>("/audit/configuration/history/")]);
      setHealth(h.data); setConfigs(c.data); setHistory(a.data);
      setValue(c.data.find(x => x.key === "system.operational_notice")?.value ?? "");
    } catch (e) { setError(extractApiErrorMessage(e)); }
  }
  useEffect(() => { void refresh(); }, []);
  async function save(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError("");
    try {
      await apiRequest("/audit/configuration/", { method: "PUT", body: JSON.stringify({ key: "system.operational_notice", value, reason }) });
      setReason(""); await refresh();
    } catch (e) { setError(extractApiErrorMessage(e)); } finally { setBusy(false); }
  }
  async function rollback(id: string) {
    if (!reason.trim() || !window.confirm("Restore the previous configuration value?")) return;
    setBusy(true); setError("");
    try {
      await apiRequest("/audit/configuration/rollback/", { method: "POST", body: JSON.stringify({ event_id: id, reason }) });
      setReason(""); await refresh();
    } catch (e) { setError(extractApiErrorMessage(e)); } finally { setBusy(false); }
  }
  return <div className="governance-workspace space-y-4">
    <GovernanceHeading icon={Activity} eyebrow="FR-SYS · Operations" title="System operations"
      description="Review system health, operational configuration and backup status within your authorized scope." />
    <Card className="space-y-4 p-5">
      <div className="flex justify-between"><h2 className="font-semibold">System health</h2>
        <Button variant="secondary" onClick={() => void refresh()}>Refresh</Button></div>
      {error && <p role="alert">{error}</p>}
      {health ? <><p className="text-sm text-muted">Checked {new Date(health.checked_at).toLocaleString()}</p>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{Object.entries(health.checks).map(([key, value]) =>
          <div className="governance-health-tile" key={key}><strong>{key.replace(/_/g, " ")}</strong><p>{value.replace(/_/g, " ")}</p></div>)}</div>
      </> : <p className="text-muted">Health checks have not been loaded.</p>}
    </Card>
    <Card className="space-y-4 p-5"><h2 className="font-semibold">System configuration</h2>
      <p>Operational notice · version {configs[0]?.version ?? "not configured"}</p>
      {canConfigure ? <form onSubmit={save} className="space-y-3">
        <label>Notice<input className="block w-full border p-2" maxLength={500} value={value} onChange={e => setValue(e.target.value)} /></label>
        <label>Reason for change<input className="block w-full border p-2" required value={reason} onChange={e => setReason(e.target.value)} /></label>
        <Button disabled={busy}>Save configuration</Button>
      </form> : <p>{configs[0]?.value || "No operational notice configured."}</p>}
      <h3 className="font-semibold">Configuration history</h3>
      {history.length ? history.map(h => <div className="rounded-lg border border-line p-3" key={h.id}>
        <p>{new Date(h.time).toLocaleString()} · {h.actor_username ?? "system"} · {h.reason}</p><p>{h.after.value || "(empty)"}</p>
        {canConfigure && h.before?.value != null && <Button disabled={busy || !reason.trim()} variant="secondary" onClick={() => void rollback(h.id)}>Restore previous value</Button>}
      </div>) : <p className="text-muted">No recorded changes.</p>}
    </Card>
    <ProviderControls />
    <SystemBackupPanel />
    <ComplianceEvidencePanel />
    <SystemAuditPanel />
  </div>;
}
