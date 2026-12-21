import { useCallback, useEffect, useMemo, useState } from "react";
import { Navigate, useNavigate, useParams } from "react-router-dom";

import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { apiRequestLive } from "@/lib/api/client";
import { useAuth } from "@/features/iam/authContextHelpers";

type ActiveGrant = { id: string; patient_id: string; expires_at: string; reason_code: string; justification?: string };
type BreakGlassPolicy = { version: number; duration_minutes: number; review_deadline_hours: number; allowed_record_categories: string[]; allowed_actions: string[]; reauthentication_mode: string } | null;

export function BreakGlassPage() {
  const { slug } = useParams();
  const { user, loading, activeWorkspace } = useAuth();
  const navigate = useNavigate();
  const [active, setActive] = useState<ActiveGrant | null>(null);
  const [policy, setPolicy] = useState<BreakGlassPolicy>(null);
  const [patientId, setPatientId] = useState("");
  const [reasonCode, setReasonCode] = useState("");
  const [reasonText, setReasonText] = useState("");
  const [password, setPassword] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const remaining = useMemo(() => active ? Math.max(0, Math.ceil((new Date(active.expires_at).getTime() - Date.now()) / 60000)) : 0, [active]);

  const refresh = useCallback(async () => {
    try {
      const [grantResponse, policyResponse] = await Promise.all([
        apiRequestLive<ActiveGrant[]>("/iam/break-glass/grants/active/"),
        apiRequestLive<BreakGlassPolicy>("/iam/break-glass/policies/active/"),
      ]);
      setActive(grantResponse.data[0] ?? null);
      setPolicy(policyResponse.data);
    } catch { setActive(null); setPolicy(null); }
  }, []);
  useEffect(() => {
    if (
      !loading
      && user
      && slug === "doctor"
      && activeWorkspace?.slug === "doctor"
      && activeWorkspace.role_code === "R-03"
    ) void refresh();
  }, [activeWorkspace, loading, refresh, slug, user]);

  const activate = async (event: React.FormEvent) => {
    event.preventDefault(); setError(""); setBusy(true);
    try {
      const result = await apiRequestLive<ActiveGrant>("/iam/break-glass/grants/", { method: "POST", body: JSON.stringify({ patient_id: patientId, reason_code: reasonCode, reason_text: reasonText, step_up_password: password, confirm_emergency_need: confirmed }) });
      setPassword(""); setActive(result.data);
    } catch { setError("Emergency access could not be activated. Check eligibility, patient hospital, justification, and step-up verification."); }
    finally { setBusy(false); }
  };
  const end = async () => {
    if (!active) return; setBusy(true); setError("");
    try { await apiRequestLive(`/iam/break-glass/grants/${active.id}/end/`, { method: "POST", body: JSON.stringify({ reason: "clinician_ended" }) }); setActive(null); }
    catch { setError("Emergency access could not be ended."); } finally { setBusy(false); }
  };

  if (loading) return <main className="p-6 text-muted">Verifying authenticated session…</main>;
  if (
    !user
    || slug !== "doctor"
    || activeWorkspace?.slug !== "doctor"
    || activeWorkspace.role_code !== "R-03"
  ) return <Navigate to="/login/doctor" replace />;

  return <main className="mx-auto w-full max-w-4xl space-y-6 p-6">
    <button className="text-sm font-semibold text-teal-700" onClick={() => navigate(`/portal/${slug}`)}>← Back to workspace</button>
    <Card className="border-amber-300 bg-amber-50 p-6">
      <p className="text-xs font-bold tracking-wider text-amber-800">EMERGENCY PATIENT ACCESS</p>
      <h1 className="mt-1 text-2xl font-bold">Break Glass — restricted clinical access</h1>
      <p className="mt-2 text-sm text-muted">Use only when immediate patient care requires access outside normal authorization. Every action is audited.</p>
    </Card>
    {active ? <Card className="space-y-4 border-red-400 bg-red-50 p-6">
      <div className="flex flex-wrap items-center justify-between gap-3"><div><p className="font-bold text-red-800">BREAK GLASS ACTIVE</p><p className="text-sm">Selected patient: {active.patient_id}</p></div><strong className="text-2xl text-red-800">{remaining} min</strong></div>
      <p className="text-sm">Access is restricted to the selected patient. The server remains authoritative for expiry.</p>
      <Button onClick={end} disabled={busy} variant="secondary">End emergency access</Button>
    </Card> : <Card className="p-6"><form className="space-y-5" onSubmit={activate}>
      <div><h2 className="text-xl font-bold">Request emergency access</h2><p className="text-sm text-muted">A valid R-03 Doctor session, published same-hospital policy, explicit patient, justification and fresh password verification are required.</p></div>
      {policy ? <div className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm" role="status">Policy v{policy.version}: read-only access for {policy.duration_minutes} minutes. Categories: {policy.allowed_record_categories.join(", ") || "none"}. Password reauthentication required.</div> : <div className="rounded-md border border-line bg-muted/10 p-3 text-sm" role="status">Emergency access is unavailable: no enabled published hospital policy or deployment feature gate is active.</div>}
      <label className="block text-sm font-semibold">Patient ID<input className="mt-2 w-full rounded-md border border-line px-3 py-2" value={patientId} onChange={(e) => setPatientId(e.target.value)} required placeholder="Enter the verified patient record ID" /></label>
      <label className="block text-sm font-semibold">Emergency reason<select className="mt-2 w-full rounded-md border border-line bg-surface px-3 py-2" value={reasonCode} onChange={(e) => setReasonCode(e.target.value)} required><option value="">Select an emergency reason</option><option value="life_threatening_emergency">Life-threatening emergency</option><option value="unconscious_patient">Unconscious patient</option><option value="critical_deterioration">Critical deterioration</option><option value="emergency_consultation">Emergency consultation</option></select></label>
      <label className="block text-sm font-semibold">Clinical justification<textarea className="mt-2 min-h-24 w-full rounded-md border border-line p-3" value={reasonText} onChange={(e) => setReasonText(e.target.value)} required minLength={10} /></label>
      <label className="block text-sm font-semibold">Verify identity<input className="mt-2 w-full rounded-md border border-line px-3 py-2" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
      <label className="flex gap-2 text-sm"><input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />I confirm this access is necessary for emergency patient care.</label>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}<Button type="submit" disabled={busy || !confirmed || !reasonCode || !policy}>{busy ? "Verifying…" : "Verify identity and activate"}</Button>
    </form></Card>}
  </main>;
}
