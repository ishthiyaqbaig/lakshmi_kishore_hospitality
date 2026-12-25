import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import {
  createBreakGlassPolicy,
  extractApiErrorMessage,
  listBreakGlassPolicies,
  transitionBreakGlassPolicy,
  type BreakGlassPolicy,
} from "./api";

const DEFAULT_POLICY = {
  enabled: true,
  eligible_role_codes: ["R-03"],
  duration_minutes: 30,
  review_deadline_hours: 24,
  allowed_record_categories: ["clinical_summary"],
  allowed_actions: ["read"],
  reauthentication_mode: "session" as const,
  notification_recipient_groups: ["hospital_administrators"],
  escalation_after_hours: 4,
  cross_hospital_enabled: false,
};

function csv(value: string): string[] {
  return value.split(",").map((item) => item.trim()).filter(Boolean);
}

export function BreakGlassPolicyPanel() {
  const [policies, setPolicies] = useState<BreakGlassPolicy[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [duration, setDuration] = useState(String(DEFAULT_POLICY.duration_minutes));
  const [deadline, setDeadline] = useState(String(DEFAULT_POLICY.review_deadline_hours));
  const [categories, setCategories] = useState(DEFAULT_POLICY.allowed_record_categories.join(", "));
  const [groups, setGroups] = useState(DEFAULT_POLICY.notification_recipient_groups.join(", "));

  const load = useCallback(async () => {
    setLoading(true); setError(null);
    try { setPolicies(await listBreakGlassPolicies()); }
    catch (err) { setError(extractApiErrorMessage(err)); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function createPolicy(event: FormEvent) {
    event.preventDefault(); setSaving(true); setError(null); setNotice(null);
    try {
      const created = await createBreakGlassPolicy({ ...DEFAULT_POLICY, duration_minutes: Number(duration), review_deadline_hours: Number(deadline), allowed_record_categories: csv(categories), notification_recipient_groups: csv(groups) });
      setPolicies((items) => [created, ...items]); setNotice("Draft policy created. Submit it when its scope has been reviewed.");
    } catch (err) { setError(extractApiErrorMessage(err)); }
    finally { setSaving(false); }
  }

  async function advance(policy: BreakGlassPolicy, action: "submit" | "approve" | "publish") {
    setSaving(true); setError(null); setNotice(null);
    try {
      const updated = await transitionBreakGlassPolicy(policy.id, action);
      setPolicies((items) => items.map((item) => item.id === updated.id ? updated : item));
      setNotice(`Policy ${action}ted successfully.`);
    } catch (err) { setError(extractApiErrorMessage(err)); }
    finally { setSaving(false); }
  }

  return <div className="space-y-5">
    <section className="rounded-3xl bg-[#102d43] p-7 text-white">
      <p className="text-xs font-semibold uppercase tracking-wider text-[#b7f2ee]">FR-IAM-12</p>
      <h2 className="mt-2 text-2xl font-bold">Emergency access policy</h2>
      <p className="mt-2 max-w-3xl text-sm text-[#e1f6f6]">Configure the hospital-wide policy that Doctors can read before requesting patient-specific emergency access. Publishing never changes an already active clinical grant.</p>
    </section>
    {error && <ErrorState message={error} onRetry={() => void load()} />}
    {notice && <Card role="status" className="border-emerald-300 bg-emerald-50 p-3 text-sm text-emerald-950">{notice}</Card>}
    <Card className="space-y-4 p-5">
      <div><h3 className="font-semibold text-ink">Create policy draft</h3><p className="text-sm text-muted">Initial grants are deliberately read-only. Cross-hospital access and unsupported MFA cannot be enabled here.</p></div>
      <form onSubmit={(event) => void createPolicy(event)} className="grid gap-4 md:grid-cols-2">
        <label className="text-sm font-medium">Duration (minutes)<input value={duration} onChange={(e) => setDuration(e.target.value)} type="number" min="1" required className="mt-1 w-full rounded-lg border border-line bg-canvas px-3 py-2" /></label>
        <label className="text-sm font-medium">Review deadline (hours)<input value={deadline} onChange={(e) => setDeadline(e.target.value)} type="number" min="1" required className="mt-1 w-full rounded-lg border border-line bg-canvas px-3 py-2" /></label>
        <label className="text-sm font-medium">Record categories<input value={categories} onChange={(e) => setCategories(e.target.value)} required className="mt-1 w-full rounded-lg border border-line bg-canvas px-3 py-2" /></label>
        <label className="text-sm font-medium">Notification groups<input value={groups} onChange={(e) => setGroups(e.target.value)} required className="mt-1 w-full rounded-lg border border-line bg-canvas px-3 py-2" /></label>
        <div className="md:col-span-2"><Button disabled={saving} type="submit">Create draft</Button></div>
      </form>
    </Card>
    <Card className="space-y-3 p-5"><h3 className="font-semibold text-ink">Policy lifecycle</h3>
      {loading ? <LoadingState message="Loading emergency access policies..." /> : policies.length === 0 ? <p className="text-sm text-muted">No policy has been configured for this hospital.</p> : policies.map((policy) => <div key={policy.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line p-4"><div><div className="flex items-center gap-2"><strong>Version {policy.version}</strong><StatusBadge label={policy.status} tone={policy.status === "published" ? "ok" : policy.status === "draft" ? "neutral" : "warn"} /></div><p className="mt-1 text-sm text-muted">{policy.duration_minutes} minutes · Read-only · {policy.allowed_record_categories.join(", ")}</p></div><div className="flex gap-2">{policy.status === "draft" && <Button disabled={saving} variant="secondary" onClick={() => void advance(policy, "submit")}>Submit</Button>}{policy.status === "submitted" && <Button disabled={saving} variant="secondary" onClick={() => void advance(policy, "approve")}>Approve</Button>}{policy.status === "approved" && <Button disabled={saving} onClick={() => void advance(policy, "publish")}>Publish</Button>}</div></div>)}</Card>
  </div>;
}
