import { GovernanceHeading } from "./GovernanceCard";
import { ShieldCheck, ClipboardList, History } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { apiRequest } from "@/lib/api/client";
import { Button } from "@/components/ui/button";
import { GovernanceCard as Card } from "./GovernanceCard";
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
  allowed_record_categories: ["demographics"],
  allowed_actions: ["read"],
  reauthentication_mode: "password" as const,
  notification_recipient_groups: [] as string[],
  escalation_after_hours: null as number | null,
};

const RECORD_CATEGORIES = ["demographics", "encounters", "allergies", "medications", "diagnoses", "observations", "results", "documents"];

type GrantRow = { id: string; patient_id: string; doctor_id: string; expires_at: string; status: string;
  review_deadline_at?: string | null; reviewed_at?: string | null; review_outcome?: string | null };
type OversightCapabilities = { monitor: boolean; detail: boolean; revoke: boolean; history: boolean; review: boolean; justification: boolean };
type GrantEvent = { id: string; action: string; event_time: string; outcome: string };

function GrantOversightPanel() {
  const [rows, setRows] = useState<GrantRow[]>([]);
  const [capabilities, setCapabilities] = useState<OversightCapabilities | null>(null);
  useEffect(() => {
    void apiRequest<OversightCapabilities>("/iam/break-glass/oversight/").then(result => setCapabilities(result.data)).catch(() => setCapabilities(null));
  }, []);
  const [events, setEvents] = useState<GrantEvent[]>([]);
  const [overdue, setOverdue] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  async function load(nextPage = 1) {
    setBusy(true); setMessage(null);
    try {
      const response = await apiRequest<GrantRow[]>("/iam/break-glass/grants/active/?page=" + nextPage + (overdue ? "&review=overdue" : ""));
      setRows(response.data); setPage(nextPage);
      setTotal(Number(response.meta?.pagination?.count ?? response.data.length));
    } catch (err) { setRows([]); setMessage(extractApiErrorMessage(err)); }
    finally { setBusy(false); }
  }
  async function history(id: string) {
    setBusy(true); setEvents([]); setMessage(null);
    try { setEvents((await apiRequest<GrantEvent[]>("/iam/break-glass/grants/" + id + "/events/")).data); }
    catch (err) { setMessage(extractApiErrorMessage(err)); }
    finally { setBusy(false); }
  }
  async function detail(id: string) {
    setBusy(true); setMessage(null);
    try {
      const result = await apiRequest<GrantRow & { justification?: string }>("/iam/break-glass/grants/" + id + "/");
      setMessage(result.data.justification ? "Justification: " + result.data.justification : "Grant " + result.data.id + " · " + result.data.status);
    } catch (err) { setMessage(extractApiErrorMessage(err)); } finally { setBusy(false); }
  }
  const [revokeId, setRevokeId] = useState("");
  const [revokeReason, setRevokeReason] = useState("");
  const [reviewId, setReviewId] = useState("");
  const [outcome, setOutcome] = useState("");
  async function review(id: string) {
    if (!outcome) return;
    setBusy(true); setMessage(null);
    try {
      await apiRequest("/iam/break-glass/grants/" + id + "/review/", { method: "POST", body: JSON.stringify({ outcome }) });
      setReviewId(""); setOutcome(""); await load(); setMessage("Review recorded.");
    } catch (err) { setMessage(extractApiErrorMessage(err)); } finally { setBusy(false); }
  }
  async function revoke(id: string, reason: string) {
    setBusy(true); setMessage(null);
    try {
      await apiRequest("/iam/break-glass/grants/" + id + "/revoke/", { method: "POST", body: JSON.stringify({ reason }) });
      setEvents([]); await load(); setMessage("Emergency grant revoked.");
    } catch (err) { setMessage(extractApiErrorMessage(err)); }
    finally { setBusy(false); }
  }
  return <Card className="admin-policy-section">
    <div className="account-section-heading"><span className="account-section-icon"><ShieldCheck size={19} aria-hidden="true"/></span>
      <div><h2>Emergency grant oversight</h2><p>Monitor hospital-scoped grants and review overdue access where authorized.</p></div></div>
    <div className="admin-oversight-toolbar">
      <label className="admin-oversight-filter">
        <input type="checkbox" checked={overdue} onChange={e => { setOverdue(e.target.checked); setRows([]); setTotal(0); setEvents([]); setMessage(null); }} />
        <span><strong>Overdue reviews only</strong><small>Show grants with a missed review deadline.</small></span>
      </label>
      <Button disabled={busy || !capabilities?.monitor} variant="secondary" onClick={() => void load()}>{busy ? "Loading…" : "Load grants"}</Button>
    </div>
    {capabilities && !capabilities.monitor && <p className="text-sm text-muted">Your current access does not include grant monitoring.</p>}
    {message && <p role="status" className="text-sm text-muted">{message}</p>}
    {rows.map(row => <div key={row.id} className="space-y-2 rounded-xl border border-line p-3">
      <p className="text-sm">Patient {row.patient_id} · Doctor {row.doctor_id} · {row.status} · Expires {row.expires_at}</p>
      <p className="text-sm text-muted">{row.reviewed_at ? "Reviewed: " + row.review_outcome : "Review due: " + (row.review_deadline_at ?? "Unavailable")}</p>
      <div className="flex flex-wrap gap-2">
        {capabilities?.detail && <Button disabled={busy} variant="secondary" onClick={() => void detail(row.id)}>Grant details</Button>}
        {capabilities?.history && <Button disabled={busy} variant="secondary" onClick={() => void history(row.id)}>View events</Button>}
        {overdue && capabilities?.review && <Button disabled={busy} variant="secondary" onClick={() => {setReviewId(row.id); setOutcome("");}}>Record review</Button>}
        {capabilities?.revoke && row.status === "active" && <Button disabled={busy} variant="secondary" onClick={() => {setRevokeId(row.id); setRevokeReason("");}}>Revoke access</Button>}
      </div>
      {revokeId === row.id && <form className="admin-policy-form" onSubmit={e => {e.preventDefault(); if (revokeReason) {setRevokeId(""); void revoke(row.id, revokeReason);}}}>
        <label>Revocation reason<select required value={revokeReason} onChange={e => setRevokeReason(e.target.value)}>
          <option value="">Select reason</option><option value="policy_review">Policy review</option>
          <option value="security_concern">Security concern</option><option value="access_no_longer_needed">Access no longer needed</option>
        </select></label>
        <div className="flex items-end gap-2"><Button disabled={busy || !revokeReason} type="submit">Confirm revocation</Button>
          <Button type="button" variant="secondary" onClick={() => setRevokeId("")}>Cancel</Button></div>
      </form>}
      {reviewId === row.id && <form className="admin-policy-form" onSubmit={e => {e.preventDefault(); void review(row.id);}}>
        <label>Review outcome<select required value={outcome} onChange={e => setOutcome(e.target.value)}>
          <option value="">Select outcome</option>
          {[["valid","Valid"],["clarification_required","Clarification required"],["policy_violation","Policy violation"],
            ["security_incident","Security incident"],["escalated","Escalated"]].map(([v,l]) => <option key={v} value={v}>{l}</option>)}
        </select></label>
        <div className="flex items-end gap-2"><Button type="submit" disabled={busy || !outcome}>Confirm review</Button>
          <Button type="button" variant="secondary" onClick={() => setReviewId("")}>Cancel</Button></div>
      </form>}
    </div>)}
    {total > rows.length && <div className="flex items-center gap-2">
      <Button disabled={busy || page === 1} variant="secondary" onClick={() => void load(page - 1)}>Previous</Button>
      <span className="text-sm">Page {page}</span>
      <Button disabled={busy || page * rows.length >= total} variant="secondary" onClick={() => void load(page + 1)}>Next</Button>
    </div>}
    {events.map(event => <p key={event.id} className="text-sm text-muted">{event.event_time} · {event.action} · {event.outcome}</p>)}
  </Card>;
}

export function BreakGlassPolicyPanel() {
  const [policies, setPolicies] = useState<BreakGlassPolicy[]>([]);
  const [governance, setGovernance] = useState<Record<string, { approved: boolean; can_approve: boolean }>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [duration, setDuration] = useState(String(DEFAULT_POLICY.duration_minutes));
  const [deadline, setDeadline] = useState(String(DEFAULT_POLICY.review_deadline_hours));
  const [categories, setCategories] = useState(DEFAULT_POLICY.allowed_record_categories);

  const load = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const items = await listBreakGlassPolicies(); setPolicies(items);
      const entries = await Promise.all(items.filter(item => item.status === "approved" || item.status === "published").map(async item => {
        try {
          const response = await apiRequest<{ approved: boolean; can_approve: boolean }>("/iam/break-glass/policies/" + item.id + "/governance/");
          return [item.id, response.data] as const;
        } catch { return [item.id, { approved: item.governance_approved, can_approve: false }] as const; }
      }));
      setGovernance(Object.fromEntries(entries));
    }
    catch (err) { setError(extractApiErrorMessage(err)); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function createPolicy(event: FormEvent) {
    event.preventDefault(); setSaving(true); setError(null); setNotice(null);
    try {
      const created = await createBreakGlassPolicy({ ...DEFAULT_POLICY, duration_minutes: Number(duration), review_deadline_hours: Number(deadline), allowed_record_categories: categories });
      setPolicies((items) => [created, ...items]); setNotice("Draft policy created. Submit it when its scope has been reviewed.");
    } catch (err) { setError(extractApiErrorMessage(err)); }
    finally { setSaving(false); }
  }

  const [decision, setDecision] = useState<{ id: string; revoke: boolean } | null>(null);
  const [decisionReason, setDecisionReason] = useState("");
  async function govern(id: string, revoke: boolean) {
    const reason = decisionReason.trim();
    if (!reason) return;
    setSaving(true); setError(null);
    try {
      await apiRequest("/iam/break-glass/policies/" + id + "/governance/", {
        method: revoke ? "DELETE" : "POST", body: JSON.stringify({ reason }),
      });
      setDecision(null); setDecisionReason(""); await load(); setNotice("Clinical governance decision recorded.");
    } catch (err) { setError(extractApiErrorMessage(err)); } finally { setSaving(false); }
  }

  async function advance(policy: BreakGlassPolicy, action: "submit" | "approve" | "publish") {
    setSaving(true); setError(null); setNotice(null);
    try {
      const updated = await transitionBreakGlassPolicy(policy.id, action);
      setPolicies((items) => items.map((item) => item.id === updated.id ? updated : item));
      setNotice(action === "submit" ? "Policy submitted." : action === "approve" ? "Policy approved." : "Policy published.");
    } catch (err) { setError(extractApiErrorMessage(err)); }
    finally { setSaving(false); }
  }

  return <div className="governance-workspace admin-policy-panel">
    <GovernanceHeading icon={ShieldCheck} eyebrow="Identity & access governance" title="Emergency access policy"
      description="Manage hospital emergency access rules for doctors. Publishing a policy does not change active patient-specific grants." />
    {error && <ErrorState message={error} onRetry={() => void load()} />}
    {notice && <p role="status" className="governance-card text-sm">{notice}</p>}
    <Card className="admin-policy-section">
      <div className="account-section-heading"><span className="account-section-icon"><ClipboardList size={19} aria-hidden="true"/></span>
        <div><h2>Create policy draft</h2><p>Set the time limits and record categories for read-only emergency access.</p></div></div>
      <form onSubmit={(event) => void createPolicy(event)} className="admin-policy-form">
        <label>Access duration (minutes)<input value={duration} onChange={e => setDuration(e.target.value)} type="number" min="1" max="60" required />
          <small>Maximum 60 minutes.</small></label>
        <label>Review deadline (hours)<input value={deadline} onChange={e => setDeadline(e.target.value)} type="number" min="1" max="24" required />
          <small>Maximum 24 hours.</small></label>
        <fieldset className="admin-policy-wide admin-category-picker"><legend>Allowed record categories</legend>
          <div>{RECORD_CATEGORIES.map(category => <label key={category}><input type="checkbox" checked={categories.includes(category)}
            onChange={e => setCategories(current => e.target.checked ? [...current, category] : current.filter(c => c !== category))}/>
            {category[0].toUpperCase() + category.slice(1)}</label>)}</div>
        </fieldset>
        <p className="admin-policy-wide text-sm text-muted">Access is limited to doctors, read-only, with password reauthentication. Cross-hospital access, notifications and escalation are unavailable.</p>
        <div className="admin-policy-wide"><Button disabled={saving || !categories.length} type="submit">Create draft</Button></div>
      </form>
    </Card>
    <GrantOversightPanel />
    <Card className="admin-policy-section"><div className="account-section-heading">
      <span className="account-section-icon"><History size={19} aria-hidden="true"/></span>
      <div><h2>Policy versions</h2><p>Review each version and its approval status before publishing.</p></div></div>
      {loading ? <LoadingState message="Loading emergency access policies..." /> : policies.length === 0 ? <p className="text-sm text-muted">No policy has been configured for this hospital.</p> : policies.map((policy) => <div key={policy.id} className="admin-policy-item"><div><div className="flex items-center gap-2"><strong>Version {policy.version}</strong><StatusBadge label={policy.status} tone={policy.status === "published" ? "ok" : policy.status === "draft" ? "neutral" : "warn"} /></div><p className="mt-1 text-sm text-muted">{policy.duration_minutes} minutes · Read-only · {policy.allowed_record_categories.join(", ")}</p></div><div className="flex flex-wrap gap-2">{policy.status === "draft" && <Button disabled={saving} variant="secondary" onClick={() => void advance(policy, "submit")}>Submit</Button>}{policy.status === "submitted" && <Button disabled={saving} variant="secondary" onClick={() => void advance(policy, "approve")}>Approve</Button>}{governance[policy.id] && <span className="text-sm text-muted">{governance[policy.id].approved ? "Clinical governance approved" : "Clinical governance pending"}</span>}
        {governance[policy.id]?.can_approve && <Button disabled={saving} variant="secondary" onClick={() => {setDecision({id: policy.id, revoke: governance[policy.id].approved}); setDecisionReason("");}}>{governance[policy.id].approved ? "Revoke governance" : "Record governance approval"}</Button>}
        {policy.status === "approved" && <Button disabled={saving || !governance[policy.id]?.approved} onClick={() => void advance(policy, "publish")}>Publish</Button>}</div>
      {decision?.id === policy.id && <form className="admin-policy-form admin-policy-wide" onSubmit={e => {e.preventDefault(); void govern(policy.id, decision.revoke);}}>
        <label className="admin-policy-wide">Clinical governance decision reason<input required maxLength={500} value={decisionReason} onChange={e => setDecisionReason(e.target.value)}/></label>
        <div className="admin-policy-wide flex gap-2"><Button disabled={saving || !decisionReason.trim()} type="submit">Confirm decision</Button>
          <Button type="button" variant="secondary" onClick={() => setDecision(null)}>Cancel</Button></div>
      </form>}
    </div>)}</Card>
  </div>;
}
