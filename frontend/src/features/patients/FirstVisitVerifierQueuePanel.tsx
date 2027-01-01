import { useCallback, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  createAppointmentIdempotencyKey,
  linkFirstVisitPatientApi,
  listFirstVisitVerificationQueueApi,
  reviewFirstVisitVerificationApi,
} from "@/features/appointments/api";
import type { FirstVisitVerificationQueueItem } from "@/features/appointments/types";

const DECISIONS = [
  "APPROVED",
  "REJECTED_IDENTITY_MISMATCH",
  "REJECTED_ACCOUNT_OWNERSHIP",
  "DUPLICATE_PATIENT",
  "CONFLICTING_PATIENT",
  "GUARDIAN_REVIEW_REQUIRED",
  "MINOR_REVIEW_REQUIRED",
  "EVIDENCE_INSUFFICIENT",
  "POLICY_UNAVAILABLE",
  "HOSPITAL_SCOPE_MISMATCH",
] as const;

function getLinkBlockerMessage(code: string) {
  const messages: Record<string, string> = {
    FINAL_LINKAGE_DISABLED: "Final linkage remains disabled until the required synthetic acceptance is complete.",
    IAM_TRANSITION_UNAVAILABLE: "The canonical IAM grant-transition service is unavailable.",
    LINKAGE_PRECONDITIONS_NOT_MET: "The verified Patient, account, or appointment is not currently eligible.",
    PATIENT_MERGE_CONFLICT: "A Patient identity-merge conflict requires review before linkage.",
    RESTRICTED_GRANT_UNAVAILABLE: "The Patient account does not have exactly one eligible restricted grant.",
    PATIENT_ENROLLMENT_UNAVAILABLE: "Verified Patient Portal enrollment is required before linkage.",
    ACCOUNT_OWNERSHIP_NOT_CONFIRMED: "The Patient must confirm ownership of their authenticated Portal account.",
    FINAL_LINK_POLICY_OR_PERMISSION_REQUIRED: "The active hospital policy or explicit final-link permission is unavailable.",
  };
  return messages[code] ?? "Final linkage is unavailable; review the server-reported eligibility requirements.";
}

export function FirstVisitVerifierQueuePanel({ canDecide = false }: { canDecide?: boolean }) {
  const [items, setItems] = useState<FirstVisitVerificationQueueItem[]>([]);
  const [decisionCode, setDecisionCode] = useState<(typeof DECISIONS)[number]>("APPROVED");
  const [evidenceReferences, setEvidenceReferences] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const idempotency = useRef<Record<string, { fingerprint: string; key: string }>>({});

  const load = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const response = await listFirstVisitVerificationQueueApi();
      setItems(response.data);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The authorized verification queue is unavailable.");
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const decide = async (item: FirstVisitVerificationQueueItem) => {
    const refs = (evidenceReferences[item.id] ?? "").split(/\r?\n/).map((value) => value.trim()).filter(Boolean);
    if (refs.length === 0) {
      setError("Provide the opaque evidence references used for this review.");
      return;
    }
    if (decisionCode === "APPROVED" && !item.portal_account_owner_confirmed_at) {
      setError("The Patient must first confirm control of their own Portal account.");
      return;
    }
    const payload = {
      outcome: decisionCode === "APPROVED" ? "verified" as const : "rejected" as const,
      decision_code: decisionCode,
      evidence_references: refs,
    };
    const fingerprint = JSON.stringify(payload);
    if (!idempotency.current[item.id] || idempotency.current[item.id].fingerprint !== fingerprint) {
      idempotency.current[item.id] = {
        fingerprint,
        key: createAppointmentIdempotencyKey("first-visit-review"),
      };
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await reviewFirstVisitVerificationApi(item.id, payload, idempotency.current[item.id].key);
      setNotice(`Decision ${decisionCode} recorded for ${item.appointment_number}.`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The verification decision could not be recorded.");
    } finally {
      setBusy(false);
    }
  };

  const finalize = async (item: FirstVisitVerificationQueueItem) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await linkFirstVisitPatientApi(item.id, createAppointmentIdempotencyKey("first-visit-finalize"));
      setNotice(`Patient linkage completed for ${item.appointment_number}.`);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The Patient linkage is not currently available.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="space-y-4 p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold text-ink">First-visit identity verification</h2>
          <p className="text-sm text-muted">Hospital-scoped R-01 review. Account control and clinical identity are separate checks.</p>
        </div>
        <Button type="button" variant="secondary" disabled={busy} onClick={() => void load()}>
          {busy ? "Loading..." : "Refresh queue"}
        </Button>
      </div>
      {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</p>}
      {notice && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900">{notice}</p>}
      {!busy && items.length === 0 && <p className="text-sm text-muted">No first-visit verification requests are available in this hospital.</p>}
        {items.map((item) => (
        <section key={item.id} className="space-y-3 rounded-xl border border-line p-4" aria-label={`First-visit request ${item.appointment_number}`}>
          <div>
            <h3 className="font-semibold text-ink">{item.appointment_number} · {item.candidate_patient_name}</h3>
            <p className="text-sm text-muted">UHID {item.candidate_patient_uhid} · clinical identity {item.candidate_identity_status}</p>
            <p className="break-all text-xs text-muted">Portal account {item.portal_user_id}</p>
            <p className="text-sm text-ink">
              Account owner confirmation: {item.portal_account_owner_confirmed_at ? "confirmed by authenticated Patient account" : "waiting for Patient confirmation"}
            </p>
            {item.evidence_references.length > 0 && (
              <p className="break-words text-xs text-muted">Recorded evidence references: {item.evidence_references.join(", ")}</p>
            )}
          </div>
          {item.state === "requested" ? (
            <div className="space-y-3">
              {!canDecide && <p role="status" className="text-sm text-amber-800">Your assigned verifier grant does not include the explicit decision permission.</p>}
              <label className="block text-sm font-medium text-ink" htmlFor={`enr-decision-${item.id}`}>Decision code</label>
              <select
                id={`enr-decision-${item.id}`}
                value={decisionCode}
                onChange={(event) => setDecisionCode(event.target.value as (typeof DECISIONS)[number])}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              >
                {DECISIONS.map((code) => <option key={code} value={code}>{code}</option>)}
              </select>
              <label className="block text-sm font-medium text-ink" htmlFor={`enr-evidence-${item.id}`}>Opaque evidence references, one per line</label>
              <textarea
                id={`enr-evidence-${item.id}`}
                value={evidenceReferences[item.id] ?? ""}
                onChange={(event) => setEvidenceReferences((current) => ({ ...current, [item.id]: event.target.value }))}
                rows={3}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
              <Button
                type="button"
                disabled={!canDecide || busy || (decisionCode === "APPROVED" && !item.portal_account_owner_confirmed_at)}
                onClick={() => void decide(item)}
              >
                Record {decisionCode} decision
              </Button>
            </div>
          ) : (
            <div className="space-y-2">
              <p className="text-sm text-muted">Verifier decision: {item.decision_code} · policy {item.policy_version}</p>
              {item.link_available ? (
                <Button type="button" disabled={busy} onClick={() => void finalize(item)}>Finalize approved Patient linkage</Button>
              ) : (
                <p role="status" className="text-sm text-amber-800">{getLinkBlockerMessage(item.link_blocker)}</p>
              )}
            </div>
          )}
        </section>
      ))}
    </Card>
  );
}
