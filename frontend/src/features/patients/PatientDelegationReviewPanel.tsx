import { useState } from "react";

import { ErrorState } from "@/components/shared/StateViews";
import { Button } from "@/components/ui/button";
import type { ApiErrorEnvelope } from "@/lib/api/client";

import { listPendingPatientDelegationsApi, verifyPatientDelegationApi, type PatientDelegationReviewItem } from "./api";
import type { PatientGuardianItem } from "./types";

function messageOf(error: unknown): string {
  return (error as ApiErrorEnvelope)?.error?.message ?? "The delegation action was not completed.";
}

export function PatientDelegationReviewPanel({
  patientId,
  guardians,
  onUpdated,
}: {
  patientId: string;
  guardians: PatientGuardianItem[];
  onUpdated: () => Promise<void>;
}) {
  const [items, setItems] = useState<PatientDelegationReviewItem[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [guardianByDelegation, setGuardianByDelegation] = useState<Record<string, string>>({});
  const [witnessByDelegation, setWitnessByDelegation] = useState<Record<string, string>>({});
  const [reasonByDelegation, setReasonByDelegation] = useState<Record<string, string>>({});

  const load = async () => {
    setBusy(true);
    setError(null);
    try {
      const response = await listPendingPatientDelegationsApi(patientId);
      setItems(response.data);
      setLoaded(true);
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  };

  const decide = async (item: PatientDelegationReviewItem, decision: "approve" | "reject") => {
    if (decision === "reject" && !reasonByDelegation[item.id]?.trim()) {
      setError("Enter a reason before rejecting this request.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await verifyPatientDelegationApi(item.id, {
        decision,
        guardian_record_id: guardianByDelegation[item.id] || undefined,
        witness_name: witnessByDelegation[item.id]?.trim() || undefined,
        reason: reasonByDelegation[item.id]?.trim() || undefined,
      });
      await onUpdated();
      await load();
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="space-y-3 rounded-xl border border-line bg-canvas/60 p-4" aria-labelledby="pat-delegations-heading">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 id="pat-delegations-heading" className="font-bold text-ink">Guardian portal access requests</h4>
          <p className="text-xs text-muted">Approval requires the existing FR-POR grant and records consent, verifier and audit history.</p>
        </div>
        <Button type="button" variant="secondary" disabled={busy} onClick={() => void load()}>
          {busy ? "Loading…" : loaded ? "Refresh requests" : "Load pending requests"}
        </Button>
      </div>
      {error && <ErrorState title="Delegation review unavailable" message={error} />}
      {loaded && items.length === 0 && !error && <p className="text-sm text-muted">No pending requests for this patient.</p>}
      <ul className="space-y-3">
        {items.map((item) => <li key={item.id} className="space-y-3 rounded-lg border border-line bg-surface p-3">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <strong>{item.guardian_username}</strong>
              <p className="text-xs text-muted">{item.relationship} · requested {new Date(item.created_at).toLocaleString()}</p>
              <p className="text-xs text-muted">Requested access: {[
                item.scope_clinical && "clinical",
                item.scope_appointments && "appointments",
                item.scope_billing && "billing",
              ].filter(Boolean).join(", ") || "no scopes"}</p>
              {item.valid_until && <p className="text-xs text-muted">Expires {new Date(item.valid_until).toLocaleString()}</p>}
            </div>
            <span className="text-xs font-semibold">{item.verification_status} · {item.status}</span>
          </div>
          <p className="text-xs text-muted">Confirm the submitted relationship information before using the existing approval action. Guardian linkage alone does not grant access.</p>
          {guardians.some((guardian) => guardian.is_active) && <label className="block text-xs font-medium text-ink">
            Match to an existing active guardian (optional)
            <select className="mt-1 w-full rounded-lg border border-line bg-canvas px-3 py-2" value={guardianByDelegation[item.id] ?? ""} onChange={(event) => setGuardianByDelegation((current) => ({ ...current, [item.id]: event.target.value }))}>
              <option value="">No guardian record selected</option>
              {guardians.filter((guardian) => guardian.is_active).map((guardian) => <option key={guardian.id} value={guardian.id}>{guardian.full_name} · {guardian.relationship || "relationship unspecified"}</option>)}
            </select>
          </label>}
          <label className="block text-xs font-medium text-ink">Witness name (if applicable)
            <input className="mt-1 w-full rounded-lg border border-line bg-canvas px-3 py-2" value={witnessByDelegation[item.id] ?? ""} onChange={(event) => setWitnessByDelegation((current) => ({ ...current, [item.id]: event.target.value }))} />
          </label>
          <label className="block text-xs font-medium text-ink">Rejection reason
            <input className="mt-1 w-full rounded-lg border border-line bg-canvas px-3 py-2" value={reasonByDelegation[item.id] ?? ""} onChange={(event) => setReasonByDelegation((current) => ({ ...current, [item.id]: event.target.value }))} />
          </label>
          <div className="flex flex-wrap gap-2">
            <Button type="button" disabled={busy} onClick={() => void decide(item, "approve")}>Verify and approve</Button>
            <Button type="button" variant="secondary" disabled={busy} onClick={() => void decide(item, "reject")}>Reject request</Button>
          </div>
        </li>)}
      </ul>
    </section>
  );
}
