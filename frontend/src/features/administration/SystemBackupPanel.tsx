import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { GovernanceCard as Card } from "./GovernanceCard";
import { apiRequest } from "@/lib/api/client";
import { useAuth, extractApiErrorMessage } from "@/features/iam/authContextHelpers";

type Backup = { id: string; status: string; source_database?: string; storage_alias?: string; document_count?: number; file_storage_status?: string; failure_code?: string; created_at?: string; verification_status?: string; retention_expires_at?: string | null };
type Restore = { id: string; backup_id: string; target_key: string; status: string };
type Schedule = { enabled: boolean; interval_seconds: number | null; retention_days: number | null };

export function SystemBackupPanel() {
  const { user } = useAuth();
  const can = (resource: string, action: string) => !!user?.effective_permissions?.some(
    p => p.module_code === "FR-SYS" && p.resource_code === resource && p.action === action);
  const [backups, setBackups] = useState<Backup[]>([]);
  const [restores, setRestores] = useState<Restore[]>([]);
  const [schedule, setSchedule] = useState<Schedule | null>(null);
  const [interval, setIntervalValue] = useState("86400");
  const [retention, setRetention] = useState("30");
  const [target, setTarget] = useState("");
  const [retirementEnabled, setRetirementEnabled] = useState(false);
  const [retirementReason, setRetirementReason] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(async () => {
    setError("");
    try {
      if (can("backup", "configure")) {
        const policy = await apiRequest<{enabled: boolean}>("/audit/backups/retirement-policy/");
        setRetirementEnabled(policy.data.enabled);
      }
      const results = await Promise.allSettled([
        apiRequest<Backup[]>("/audit/backups/"), apiRequest<Restore[]>("/audit/restores/"),
        apiRequest<Schedule>("/audit/backups/schedule/"),
      ]);
      if (results[0].status === "fulfilled") setBackups(results[0].value.data);
      if (results[1].status === "fulfilled") setRestores(results[1].value.data);
      if (results[2].status === "fulfilled") {
        const s = results[2].value.data; setSchedule(s);
        setIntervalValue(String(s.interval_seconds ?? 86400)); setRetention(String(s.retention_days ?? 30));
      }
    } catch (e) { setError(extractApiErrorMessage(e)); }
  }, []);
  useEffect(() => { void refresh(); }, [refresh]);
  async function action(path: string, body: object, method = "POST", idempotent = false) {
    if (!window.confirm("Confirm this system operation?")) return;
    setBusy(true); setError("");
    try {
      await apiRequest(path, { method, body: JSON.stringify(body),
        ...(idempotent ? { headers: { "Idempotency-Key": crypto.randomUUID() } } : {}) });
      await refresh(); setReason("");
    } catch (e) { setError(extractApiErrorMessage(e)); } finally { setBusy(false); }
  }
  function saveSchedule(e: FormEvent) {
    e.preventDefault();
    void action("/audit/backups/schedule/", { enabled: !schedule?.enabled,
      interval_seconds: Number(interval), retention_days: Number(retention) }, "PUT");
  }
  return <Card className="space-y-4 p-5">
    <div className="flex flex-wrap justify-between"><h2 className="font-semibold">Backup and restore</h2>
      <Button variant="secondary" onClick={() => void refresh()}>Refresh</Button></div>
    {error && <p role="alert">{error}</p>}
    {can("backup", "create") && <Button disabled={busy} onClick={() => void action("/audit/backups/", {}, "POST", true)}>Request encrypted backup</Button>}
    {can("backup", "configure") && schedule && <form onSubmit={saveSchedule} className="flex flex-wrap gap-3">
      <label>Interval in seconds<input type="number" min="60" required value={interval} onChange={e => setIntervalValue(e.target.value)} className="block border p-2" /></label>
      <label>Retention days<input type="number" min="1" required value={retention} onChange={e => setRetention(e.target.value)} className="block border p-2" /></label>
      <Button disabled={busy}>{schedule.enabled ? "Disable schedule" : "Enable schedule"}</Button>
    </form>}
    <h3 className="font-medium">Backup history</h3>
    {backups.length ? backups.map(b => <div key={b.id} className="rounded border border-line p-3">
      <p>{b.id} · DB: {b.status} · File storage: {b.file_storage_status ?? "unknown"} ({b.document_count ?? 0} files) · Verification {b.verification_status ?? "unknown"}</p>
      {b.failure_code && <p className="text-sm text-red-600">Failure: {b.failure_code}</p>}
      {can("backup", "create") && b.status === "failed" && <Button disabled={busy} variant="secondary" onClick={() => void action("/audit/backups/" + b.id + "/retry/", {})}>Retry backup</Button>}
      {b.retention_expires_at && <p className="text-sm text-muted">Retention expires {new Date(b.retention_expires_at).toLocaleString()}</p>}
      {retirementEnabled && can("backup", "configure") && b.retention_expires_at &&
        new Date(b.retention_expires_at) <= new Date() && ["verified", "retirement_failed", "retiring"].includes(b.verification_status ?? "") &&
        <div className="mt-2 flex flex-wrap gap-2"><input aria-label="Retirement reason" placeholder="Retirement reason" value={retirementReason}
          onChange={e => setRetirementReason(e.target.value)} className="border border-line bg-canvas p-2" />
          <Button disabled={busy || !retirementReason.trim()} variant="secondary" onClick={() => void action("/audit/backups/" + b.id + "/retire/", {reason: retirementReason})}>Retire expired artifact</Button></div>}
      {can("backup", "update") && b.status === "succeeded" && <Button disabled={busy} variant="secondary" onClick={() => void action("/audit/backups/" + b.id + "/verify/", {})}>Verify artifact</Button>}
      {can("restore", "create") && b.status === "succeeded" && <div className="mt-2 flex gap-2">
        <input aria-label="Allowlisted isolated target key" placeholder="Isolated target key" value={target} onChange={e => setTarget(e.target.value)} className="border p-2" />
        <Button disabled={busy || !target} onClick={() => void action("/audit/restores/", { backup_id: b.id, target_key: target }, "POST", true)}>Request restore</Button>
      </div>}
    </div>) : <p className="text-muted">No accessible backup runs.</p>}
    <h3 className="font-medium">Restore requests</h3>
    {restores.length ? restores.map(r => <div key={r.id} className="rounded border border-line p-3">
      <p>{r.target_key} · {r.status}</p>
      {can("restore", "approve") && r.status === "pending_approval" && <div className="flex flex-wrap gap-2">
        <input aria-label="Decision reason" placeholder="Decision reason" value={reason} onChange={e => setReason(e.target.value)} className="border p-2" />
        {(["approve", "reject"] as const).map(a => <Button key={a} disabled={busy || !reason.trim()} variant="secondary" onClick={() => void action("/audit/restores/" + r.id + "/" + a + "/", { reason })}>{a}</Button>)}
      </div>}
    </div>) : <p className="text-muted">No accessible restore requests.</p>}
  </Card>;
}
