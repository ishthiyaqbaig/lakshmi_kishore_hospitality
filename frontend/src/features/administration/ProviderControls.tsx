import { useEffect, useState } from "react";
import { apiRequest } from "@/lib/api/client";
import { useAuth, extractApiErrorMessage } from "@/features/iam/authContextHelpers";
import { Button } from "@/components/ui/button";
import { GovernanceCard as Card } from "./GovernanceCard";
type Provider = { channel: string; enabled: boolean; configured: boolean; provider: string };
export function ProviderControls() {
  const { user } = useAuth();
  const allowed = !!user?.effective_permissions?.some(p => p.module_code === "FR-COM" && p.resource_code === "template" && p.action === "configure");
  const [rows, setRows] = useState<Provider[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function load() {
    try { setRows((await apiRequest<Provider[]>("/notifications/providers/")).data); }
    catch (e) { setError(extractApiErrorMessage(e)); }
  }
  useEffect(() => { if (allowed) void load(); }, [allowed]);
  async function toggle(row: Provider) {
    setBusy(true); setError("");
    try { await apiRequest("/notifications/providers/", {method: "PUT", body: JSON.stringify({channel: row.channel, enabled: !row.enabled})}); await load(); }
    catch (e) { setError(extractApiErrorMessage(e)); } finally { setBusy(false); }
  }
  if (!allowed) return null;
  return <Card className="space-y-3 p-5"><h2 className="font-semibold">Communication providers</h2>
    <p className="text-sm text-muted">Provider credentials are managed in deployment settings. Channel controls use the existing Communications permissions.</p>
    {error && <p role="alert">{error}</p>}
    {rows.map(r => <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line p-3" key={r.channel}>
      <span>{r.channel} · {r.configured ? r.provider : "Not configured"} · {r.enabled ? "Enabled" : "Disabled"}</span>
      <Button variant="secondary" disabled={busy || (!r.enabled && !r.configured)} onClick={() => void toggle(r)}>{r.enabled ? "Disable" : "Enable"}</Button>
    </div>)}
  </Card>;
}
