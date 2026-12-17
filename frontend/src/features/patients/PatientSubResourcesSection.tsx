import { useRef, useState, type FormEvent } from "react";
import { CheckCircle2, FileCheck2, PhoneCall, ShieldAlert, ShieldCheck, Users } from "lucide-react";

import { FormField } from "@/components/shared/FormControls";
import { EmptyState, ErrorState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import type { ApiErrorEnvelope } from "@/lib/api/client";

import {
  capturePatientConsentApi,
  createIdempotencyKey,
  createPatientEmergencyContactApi,
  createPatientGuardianApi,
  createPatientIdentifierApi,
  patchPatientEmergencyContactApi,
  patchPatientGuardianApi,
  patchPatientIdentifierApi,
  withdrawPatientConsentApi,
} from "./api";
import type { PatientDetail, PreferredLanguage } from "./types";

function formatSubError(err: unknown, fallback: string): string {
  const env = err as ApiErrorEnvelope;
  if (env?.error?.code && env?.error?.message) {
    return `${env.error.code}: ${env.error.message}`;
  }
  return fallback;
}

const trimOrNull = (v: string): string | null => {
  const cleaned = v.trim();
  return cleaned.length > 0 ? cleaned : null;
};

function toIstEndOfDayIso(dateStr: string): string {
  return `${dateStr.trim()}T23:59:59+05:30`;
}

export function PatientSubResourcesSection({
  patient,
  language = "en",
  onUpdated,
}: {
  patient: PatientDetail;
  language?: PreferredLanguage;
  onUpdated: () => Promise<void>;
}) {
  const isTe = language === "te";
  const isMerged = patient.identity_status === "merged";
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [showAddGuardian, setShowAddGuardian] = useState(false);
  const [gName, setGName] = useState("");
  const [gRel, setGRel] = useState("");
  const [gPhone, setGPhone] = useState("");
  const [gEmail, setGEmail] = useState("");
  const [gAddress, setGAddress] = useState("");
  const [gPrimary, setGPrimary] = useState(false);
  const [gLegal, setGLegal] = useState(false);

  const [showAddEc, setShowAddEc] = useState(false);
  const [ecName, setEcName] = useState("");
  const [ecRel, setEcRel] = useState("");
  const [ecPhone, setEcPhone] = useState("");
  const [ecPriority, setEcPriority] = useState("2");

  const [showAddIdentifier, setShowAddIdentifier] = useState(false);
  const [idType, setIdType] = useState("abha_number");
  const [idValue, setIdValue] = useState("");
  const [idAuthority, setIdAuthority] = useState("");
  const [idVerified, setIdVerified] = useState(false);

  const [showAddConsent, setShowAddConsent] = useState(false);
  const [cType, setCType] = useState("TREATMENT_GENERAL");
  const [cStatus, setCStatus] = useState<"granted" | "denied">("granted");
  const [cWitness, setCWitness] = useState("");
  const [cValidUntil, setCValidUntil] = useState("");

  const [withdrawTargetId, setWithdrawTargetId] = useState<string | null>(null);
  const [withdrawReason, setWithdrawReason] = useState("");

  // Preserve the same Idempotency-Key across identical POST retries; rotate only when signature changes.
  const idempotencyRef = useRef<{ signature: string | null; key: string }>({
    signature: null,
    key: createIdempotencyKey(),
  });

  const getStableIdempotencyKey = (scope: string, payload: unknown): string => {
    const signature = `${scope}:${patient.id}:${JSON.stringify(payload)}`;
    if (idempotencyRef.current.signature !== signature) {
      idempotencyRef.current = {
        signature,
        key: createIdempotencyKey(),
      };
    }
    return idempotencyRef.current.key;
  };

  const resetIdempotencyKey = () => {
    idempotencyRef.current = {
      signature: null,
      key: createIdempotencyKey(),
    };
  };

  const runAction = async (
    fn: () => Promise<void>,
    successMessage: string,
    { rotateKeyOnSuccess = false } = {},
  ) => {
    setBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      await fn();
      if (rotateKeyOnSuccess) {
        resetIdempotencyKey();
      }
      await onUpdated();
      setFeedback(successMessage);
    } catch (err) {
      setErrorMsg(formatSubError(err, "Action failed. Verify input and permissions."));
    } finally {
      setBusy(false);
    }
  };

  const handleAddGuardian = async (e: FormEvent) => {
    e.preventDefault();
    if (!gName.trim()) {
      setErrorMsg(
        isTe ? "సంరక్షకుడి పూర్తి పేరు తప్పనిసరి." : "Guardian full name is required.",
      );
      return;
    }
    const payload = {
      full_name: gName.trim(),
      relationship: trimOrNull(gRel),
      phone: trimOrNull(gPhone),
      email: trimOrNull(gEmail),
      address: trimOrNull(gAddress),
      is_primary: gPrimary,
      is_legal_guardian: gLegal,
    };
    const key = getStableIdempotencyKey("guardian", payload);
    await runAction(
      async () => {
        await createPatientGuardianApi(patient.id, payload, key);
        setShowAddGuardian(false);
        setGName("");
        setGRel("");
        setGPhone("");
        setGEmail("");
        setGAddress("");
        setGPrimary(false);
        setGLegal(false);
      },
      isTe ? "సంరక్షకుడి వివరాలు జోడించబడ్డాయి." : "Guardian added to patient record.",
      { rotateKeyOnSuccess: true },
    );
  };

  const handleAddEc = async (e: FormEvent) => {
    e.preventDefault();
    if (!ecName.trim()) {
      setErrorMsg(
        isTe ? "అత్యవసర సంప్రదింపు పేరు తప్పనిసరి." : "Emergency contact name is required.",
      );
      return;
    }
    const prio = Number(ecPriority) || 1;
    const payload = {
      contact_name: ecName.trim(),
      relationship: trimOrNull(ecRel),
      phone: trimOrNull(ecPhone),
      priority_order: Math.min(20, Math.max(1, prio)),
    };
    const key = getStableIdempotencyKey("ec", payload);
    await runAction(
      async () => {
        await createPatientEmergencyContactApi(patient.id, payload, key);
        setShowAddEc(false);
        setEcName("");
        setEcRel("");
        setEcPhone("");
        setEcPriority("2");
      },
      isTe ? "అత్యవసర సంప్రదింపు జోడించబడింది." : "Prioritized emergency contact added.",
      { rotateKeyOnSuccess: true },
    );
  };

  const handleAddIdentifier = async (e: FormEvent) => {
    e.preventDefault();
    if (!idType.trim() || !idValue.trim()) {
      setErrorMsg(
        isTe ? "గుర్తింపు రకం మరియు విలువ తప్పనిసరి." : "Identifier type and value are required.",
      );
      return;
    }
    const payload = {
      identifier_type: idType,
      identifier_value: idValue.trim(),
      issuing_authority: trimOrNull(idAuthority),
      is_verified: idVerified,
    };
    const key = getStableIdempotencyKey("identifier", payload);
    await runAction(
      async () => {
        await createPatientIdentifierApi(patient.id, payload, key);
        setShowAddIdentifier(false);
        setIdValue("");
        setIdAuthority("");
        setIdVerified(false);
      },
      isTe ? "రోగి గుర్తింపు సంఖ్య జోడించబడింది." : "Patient identifier added.",
      { rotateKeyOnSuccess: true },
    );
  };

  const handleAddConsent = async (e: FormEvent) => {
    e.preventDefault();
    if (!cType.trim()) {
      setErrorMsg(isTe ? "సమ్మతి రకం తప్పనిసరి." : "Consent type is required.");
      return;
    }
    const payload = {
      consent_type: cType.trim(),
      consent_status: cStatus,
      witness_name: trimOrNull(cWitness),
      valid_until: cValidUntil ? toIstEndOfDayIso(cValidUntil) : null,
    };
    const key = getStableIdempotencyKey("consent", payload);
    await runAction(
      async () => {
        await capturePatientConsentApi(patient.id, payload, key);
        setShowAddConsent(false);
        setCWitness("");
        setCValidUntil("");
      },
      isTe ? "సమ్మతి నమోదు చేయబడింది." : "Consent captured cleanly.",
      { rotateKeyOnSuccess: true },
    );
  };

  const handleConfirmWithdraw = async () => {
    if (!withdrawTargetId || !withdrawReason.trim()) {
      setErrorMsg(isTe ? "ఉపసంహరణ కారణం తప్పనిసరి." : "Withdrawal reason is required.");
      return;
    }
    const target = withdrawTargetId;
    const reason = withdrawReason.trim();
    const key = getStableIdempotencyKey(`withdraw:${target}`, { reason });
    await runAction(
      async () => {
        await withdrawPatientConsentApi(patient.id, target, reason, key);
        setWithdrawTargetId(null);
        setWithdrawReason("");
      },
      isTe ? "సమ్మతి ఉపసంహరించబడింది." : "Consent withdrawn and audited.",
      { rotateKeyOnSuccess: true },
    );
  };

  return (
    <div className="space-y-5 border-t border-line pt-5">
      {feedback && (
        <div
          role="status"
          className="flex items-center gap-2 rounded-lg border border-emerald-300 bg-emerald-50 px-4 py-2 text-xs text-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{feedback}</span>
        </div>
      )}
      {errorMsg && (
        <ErrorState
          title={isTe ? "చర్య విఫలమైంది (Action failed)" : "Sub-resource action failed"}
          message={errorMsg}
        />
      )}

      {/* 1. Multiple Guardians */}
      <section className="space-y-2 rounded-xl border border-line bg-canvas/50 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-sm font-bold text-ink flex items-center gap-2">
            <Users className="h-4 w-4 text-primary" aria-hidden="true" />
            <span>
              {isTe
                ? `సంరక్షకులు (Guardians: ${patient.guardians.length})`
                : `Guardians (${patient.guardians.length})`}
            </span>
          </h4>
          {!isMerged && (
            <Button
              type="button"
              variant="secondary"
              disabled={busy}
              onClick={() => setShowAddGuardian((s) => !s)}
            >
              {showAddGuardian
                ? isTe
                  ? "రద్దు చేయండి"
                  : "Cancel guardian"
                : isTe
                  ? "+ సంరక్షకుడిని జోడించండి (+ Add guardian)"
                  : "+ Add guardian"}
            </Button>
          )}
        </div>

        {patient.guardians.length === 0 ? (
          <EmptyState
            title={isTe ? "సంరక్షకులు నమోదు కాలేదు" : "No active guardians recorded"}
            description="Guardians are recorded only when explicitly supplied."
          />
        ) : (
          <ul className="space-y-2 text-xs">
            {patient.guardians.map((g) => (
              <li
                key={g.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line bg-surface px-3 py-2"
              >
                <div className="space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2 font-semibold text-ink">
                    <span>{g.full_name}</span>
                    {g.relationship && <span className="text-muted">({g.relationship})</span>}
                    {g.is_primary && <StatusBadge label="Primary" tone="ok" />}
                    {g.is_legal_guardian && <StatusBadge label="Legal guardian" tone="neutral" />}
                  </div>
                  <div className="text-muted">
                    {g.phone || "No phone"}
                    {g.email ? ` · ${g.email}` : ""}
                    {g.address ? ` · ${g.address}` : ""}
                  </div>
                </div>
                {!isMerged && (
                  <div className="flex flex-wrap gap-1.5">
                    {!g.is_primary && (
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={busy}
                        onClick={() =>
                          void runAction(
                            () =>
                              patchPatientGuardianApi(patient.id, g.id, { is_primary: true }).then(
                                () => undefined,
                              ),
                            "Updated primary guardian.",
                          )
                        }
                      >
                        Set primary
                      </Button>
                    )}
                    <Button
                      type="button"
                      variant="secondary"
                      disabled={busy}
                      onClick={() =>
                        void runAction(
                          () =>
                            patchPatientGuardianApi(patient.id, g.id, {
                              is_legal_guardian: !g.is_legal_guardian,
                            }).then(() => undefined),
                          "Updated legal guardian verification flag.",
                        )
                      }
                    >
                      {g.is_legal_guardian ? "Unmark legal" : "Mark legal"}
                    </Button>
                    <Button
                      type="button"
                      variant="secondary"
                      disabled={busy}
                      onClick={() =>
                        void runAction(
                          () =>
                            patchPatientGuardianApi(patient.id, g.id, { is_active: false }).then(
                              () => undefined,
                            ),
                          "Guardian deactivated cleanly.",
                        )
                      }
                    >
                      Deactivate
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}

        {showAddGuardian && !isMerged && (
          <form onSubmit={handleAddGuardian} className="grid grid-cols-1 gap-4 border-t border-line pt-3 sm:grid-cols-2 xl:grid-cols-3">
            <FormField id="sub-g-name" label="New guardian name" required>
              <input
                id="sub-g-name"
                type="text"
                maxLength={160}
                value={gName}
                onChange={(e) => setGName(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              />
            </FormField>
            <FormField id="sub-g-rel" label="Guardian relationship">
              <input
                id="sub-g-rel"
                type="text"
                maxLength={40}
                value={gRel}
                onChange={(e) => setGRel(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              />
            </FormField>
            <FormField id="sub-g-phone" label="Guardian contact phone">
              <input
                id="sub-g-phone"
                type="tel"
                maxLength={20}
                value={gPhone}
                onChange={(e) => setGPhone(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              />
            </FormField>
            <FormField id="sub-g-email" label="Guardian email (optional)">
              <input
                id="sub-g-email"
                type="email"
                maxLength={254}
                value={gEmail}
                onChange={(e) => setGEmail(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              />
            </FormField>
            <FormField id="sub-g-addr" label="Guardian address (optional)">
              <input
                id="sub-g-addr"
                type="text"
                value={gAddress}
                onChange={(e) => setGAddress(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              />
            </FormField>
            <div className="flex flex-col justify-center gap-2 sm:col-span-2 xl:col-span-1">
              <label className="flex w-full cursor-pointer items-center gap-3 rounded-lg border border-line bg-canvas px-3 py-2.5 text-sm text-ink">
                <input
                  type="checkbox"
                  className="h-4 w-4 shrink-0 accent-primary"
                  checked={gPrimary}
                  onChange={(e) => setGPrimary(e.target.checked)}
                />
                <span>Make primary guardian</span>
              </label>
              <label className="flex w-full cursor-pointer items-center gap-3 rounded-lg border border-line bg-canvas px-3 py-2.5 text-sm text-ink">
                <input
                  type="checkbox"
                  className="h-4 w-4 shrink-0 accent-primary"
                  checked={gLegal}
                  onChange={(e) => setGLegal(e.target.checked)}
                />
                <span>Legal guardian verified</span>
              </label>
            </div>
            <div className="sm:col-span-2 xl:col-span-3">
              <Button type="submit" disabled={busy}>
                Save guardian
              </Button>
            </div>
          </form>
        )}
      </section>

      {/* 2. Multiple Prioritized Emergency Contacts */}
      <section className="space-y-2 rounded-xl border border-line bg-canvas/50 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-sm font-bold text-ink flex items-center gap-2">
            <PhoneCall className="h-4 w-4 text-primary" aria-hidden="true" />
            <span>
              {isTe
                ? `అత్యవసర సంప్రదింపులు (${patient.emergency_contacts.length})`
                : `Prioritized emergency contacts (${patient.emergency_contacts.length})`}
            </span>
          </h4>
          {!isMerged && (
            <Button
              type="button"
              variant="secondary"
              disabled={busy}
              onClick={() => setShowAddEc((s) => !s)}
            >
              {showAddEc ? "Cancel emergency contact" : "+ Add emergency contact"}
            </Button>
          )}
        </div>

        {patient.emergency_contacts.length === 0 ? (
          <EmptyState
            title="No active emergency contacts recorded"
            description="Emergency contacts are for notification only and never imply clinical consent."
          />
        ) : (
          <ul className="space-y-2 text-xs">
            {patient.emergency_contacts.map((ec) => (
              <li
                key={ec.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line bg-surface px-3 py-2"
              >
                <div>
                  <span className="font-mono font-bold text-primary mr-2">
                    #{ec.priority_order}
                  </span>
                  <span className="font-semibold text-ink">{ec.contact_name}</span>
                  {ec.relationship && <span className="text-muted"> ({ec.relationship})</span>}
                  <span className="text-muted"> · {ec.phone || "No phone"}</span>
                </div>
                {!isMerged && (
                  <div className="flex flex-wrap gap-1.5">
                    {ec.priority_order > 1 && (
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={busy}
                        onClick={() =>
                          void runAction(
                            () =>
                              patchPatientEmergencyContactApi(patient.id, ec.id, {
                                priority_order: ec.priority_order - 1,
                              }).then(() => undefined),
                            "Increased contact priority.",
                          )
                        }
                      >
                        Higher priority
                      </Button>
                    )}
                    <Button
                      type="button"
                      variant="secondary"
                      disabled={busy}
                      onClick={() =>
                        void runAction(
                          () =>
                            patchPatientEmergencyContactApi(patient.id, ec.id, {
                              is_active: false,
                            }).then(() => undefined),
                          "Emergency contact deactivated cleanly.",
                        )
                      }
                    >
                      Deactivate
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}

        {showAddEc && !isMerged && (
          <form onSubmit={handleAddEc} className="grid grid-cols-1 md:grid-cols-4 gap-3 border-t border-line pt-3">
            <FormField id="sub-ec-name" label="New emergency contact" required>
              <input
                id="sub-ec-name"
                type="text"
                maxLength={160}
                value={ecName}
                onChange={(e) => setEcName(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              />
            </FormField>
            <FormField id="sub-ec-rel" label="Contact relationship">
              <input
                id="sub-ec-rel"
                type="text"
                maxLength={40}
                value={ecRel}
                onChange={(e) => setEcRel(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              />
            </FormField>
            <FormField id="sub-ec-phone" label="Emergency phone number">
              <input
                id="sub-ec-phone"
                type="tel"
                maxLength={20}
                value={ecPhone}
                onChange={(e) => setEcPhone(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              />
            </FormField>
            <FormField id="sub-ec-prio" label="Priority order (1–20)">
              <input
                id="sub-ec-prio"
                type="number"
                min={1}
                max={20}
                value={ecPriority}
                onChange={(e) => setEcPriority(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              />
            </FormField>
            <div className="md:col-span-4">
              <Button type="submit" disabled={busy}>
                Save emergency contact
              </Button>
            </div>
          </form>
        )}
      </section>

      {/* 3. External Identifiers */}
      <section className="space-y-2 rounded-xl border border-line bg-canvas/50 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-sm font-bold text-ink flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-primary" aria-hidden="true" />
            <span>
              {isTe
                ? `గుర్తింపు పత్రాలు (${patient.identifiers.length})`
                : `External identifiers (${patient.identifiers.length})`}
            </span>
          </h4>
          {!isMerged && (
            <Button
              type="button"
              variant="secondary"
              disabled={busy}
              onClick={() => setShowAddIdentifier((s) => !s)}
            >
              {showAddIdentifier ? "Cancel identifier" : "+ Add identifier"}
            </Button>
          )}
        </div>

        {patient.identifiers.length === 0 ? (
          <EmptyState
            title="No external identifiers recorded"
            description="Record local ABHA format references, masked Aadhaar, or government IDs."
          />
        ) : (
          <ul className="space-y-2 text-xs">
            {patient.identifiers.map((ident) => {
              const isExternalAbdm = ident.verification_source === "external_abdm";
              const badgeLabel = isExternalAbdm
                ? "ABDM Verified"
                : ident.is_verified
                  ? "Staff sighted (not ABDM)"
                  : "Unverified";
              return (
                <li
                  key={ident.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line bg-surface px-3 py-2"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold uppercase text-ink">{ident.identifier_type}</span>
                    <span className="font-mono text-ink">{ident.identifier_value}</span>
                    {ident.issuing_authority && (
                      <span className="text-muted">({ident.issuing_authority})</span>
                    )}
                    <StatusBadge label={badgeLabel} tone={ident.is_verified ? "ok" : "warn"} />
                  </div>
                  {!isMerged && (
                    <div className="flex flex-wrap gap-1.5">
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={busy}
                        onClick={() =>
                          void runAction(
                            () =>
                              patchPatientIdentifierApi(patient.id, ident.id, {
                                is_verified: !ident.is_verified,
                              }).then(() => undefined),
                            ident.is_verified
                              ? "Identifier marked unverified."
                              : "Identifier verified locally (staff check — not ABDM).",
                          )
                        }
                      >
                        {ident.is_verified ? "Unverify" : "Verify identifier"}
                      </Button>
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={busy}
                        onClick={() =>
                          void runAction(
                            () =>
                              patchPatientIdentifierApi(patient.id, ident.id, {
                                is_active: false,
                              }).then(() => undefined),
                            "Identifier deactivated cleanly.",
                          )
                        }
                      >
                        Deactivate
                      </Button>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}

        {showAddIdentifier && !isMerged && (
          <form onSubmit={handleAddIdentifier} className="grid grid-cols-1 md:grid-cols-3 gap-3 border-t border-line pt-3">
            <FormField id="sub-id-type" label="Identifier type" required>
              <select
                id="sub-id-type"
                value={idType}
                onChange={(e) => setIdType(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              >
                <option value="abha_number">ABHA Number (14-digit format check only)</option>
                <option value="abha_address">ABHA Address (format check only)</option>
                <option value="aadhaar_masked">Masked Aadhaar (last 4 digits)</option>
                <option value="ration_card">Ration / BPL Card</option>
                <option value="voter_id">Voter ID</option>
                <option value="passport">Passport</option>
                <option value="other">Other</option>
              </select>
            </FormField>
            <FormField id="sub-id-val" label="Identifier value" required>
              <input
                id="sub-id-val"
                type="text"
                maxLength={100}
                value={idValue}
                onChange={(e) => setIdValue(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              />
            </FormField>
            <FormField id="sub-id-auth" label="Issuing authority (optional)">
              <input
                id="sub-id-auth"
                type="text"
                maxLength={100}
                value={idAuthority}
                onChange={(e) => setIdAuthority(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              />
            </FormField>
            <label className="flex items-center gap-2 text-xs md:col-span-3">
              <input
                type="checkbox"
                checked={idVerified}
                onChange={(e) => setIdVerified(e.target.checked)}
              />
              <span>Staff sighted physical/printed ID locally (external ABDM verification not performed)</span>
            </label>
            <div className="md:col-span-3">
              <Button type="submit" disabled={busy}>
                Save identifier
              </Button>
            </div>
          </form>
        )}
      </section>

      {/* 4. Consent Ledger & Withdrawal */}
      <section className="space-y-2 rounded-xl border border-line bg-canvas/50 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-sm font-bold text-ink flex items-center gap-2">
            <FileCheck2 className="h-4 w-4 text-primary" aria-hidden="true" />
            <span>
              {isTe
                ? `సమ్మతి రికార్డులు (${patient.consents.length})`
                : `Consent ledger (${patient.consents.length})`}
            </span>
          </h4>
          {!isMerged && (
            <Button
              type="button"
              variant="secondary"
              disabled={busy}
              onClick={() => setShowAddConsent((s) => !s)}
            >
              {showAddConsent ? "Cancel consent" : "+ Capture consent"}
            </Button>
          )}
        </div>

        {patient.consents.length === 0 ? (
          <EmptyState
            title="No consents recorded"
            description="Consents must always be captured explicitly and are never inferred from contacts."
          />
        ) : (
          <ul className="space-y-2 text-xs">
            {patient.consents.map((c) => (
              <li
                key={c.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line bg-surface px-3 py-2"
              >
                <div className="space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-ink">{c.consent_type}</span>
                    <StatusBadge
                      label={c.consent_status}
                      tone={
                        c.consent_status === "granted"
                          ? "ok"
                          : c.consent_status === "withdrawn"
                            ? "warn"
                            : "error"
                      }
                    />
                    {c.witness_name && <span className="text-muted">Witness: {c.witness_name}</span>}
                  </div>
                  <div className="text-muted">
                    Captured: {new Date(c.captured_at).toLocaleString()}
                    {c.valid_until
                      ? ` · Valid until (IST): ${new Date(c.valid_until).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })}`
                      : ""}
                    {c.withdrawn_at ? ` · Withdrawn: ${new Date(c.withdrawn_at).toLocaleString()}` : ""}
                    {c.withdrawal_reason ? ` · Reason: ${c.withdrawal_reason}` : ""}
                  </div>
                </div>
                {!isMerged && c.consent_status === "granted" && (
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={busy}
                    onClick={() => {
                      setWithdrawTargetId(c.id);
                      setWithdrawReason("");
                    }}
                  >
                    <ShieldAlert className="h-3.5 w-3.5 mr-1" aria-hidden="true" />
                    Withdraw consent
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}

        {showAddConsent && !isMerged && (
          <form onSubmit={handleAddConsent} className="grid grid-cols-1 md:grid-cols-4 gap-3 border-t border-line pt-3">
            <FormField id="sub-c-type" label="Consent type" required>
              <input
                id="sub-c-type"
                type="text"
                maxLength={50}
                value={cType}
                onChange={(e) => setCType(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              />
            </FormField>
            <FormField id="sub-c-status" label="Explicit consent decision">
              <select
                id="sub-c-status"
                value={cStatus}
                onChange={(e) => setCStatus(e.target.value as "granted" | "denied")}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              >
                <option value="granted">Granted</option>
                <option value="denied">Denied</option>
              </select>
            </FormField>
            <FormField id="sub-c-witness" label="Witness name (optional)">
              <input
                id="sub-c-witness"
                type="text"
                maxLength={160}
                value={cWitness}
                onChange={(e) => setCWitness(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              />
            </FormField>
            <FormField id="sub-c-valid" label="Valid until (IST, optional)">
              <input
                id="sub-c-valid"
                type="date"
                value={cValidUntil}
                onChange={(e) => setCValidUntil(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              />
            </FormField>
            <div className="md:col-span-4">
              <Button type="submit" disabled={busy}>
                Record consent
              </Button>
            </div>
          </form>
        )}

        {withdrawTargetId && !isMerged && (
          <div
            role="dialog"
            aria-label="Withdraw granted consent"
            className="space-y-3 rounded-lg border border-amber-400 bg-amber-50/70 dark:bg-amber-950/30 p-3"
          >
            <div className="text-xs font-semibold text-ink">
              {isTe
                ? "సమ్మతి ఉపసంహరణను నిర్ధారించండి (Confirm consent withdrawal)"
                : "Confirm consent withdrawal (non-deletable audit record)"}
            </div>
            <FormField id="consent-withdraw-reason" label="Withdrawal reason" required>
              <input
                id="consent-withdraw-reason"
                type="text"
                maxLength={500}
                value={withdrawReason}
                onChange={(e) => setWithdrawReason(e.target.value)}
                placeholder="Patient / legal guardian withdrew consent"
                className="w-full rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
              />
            </FormField>
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                disabled={busy}
                onClick={() => void handleConfirmWithdraw()}
              >
                Confirm withdrawal
              </Button>
              <Button
                type="button"
                variant="secondary"
                disabled={busy}
                onClick={() => {
                  setWithdrawTargetId(null);
                  setWithdrawReason("");
                }}
              >
                Cancel withdrawal
              </Button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
