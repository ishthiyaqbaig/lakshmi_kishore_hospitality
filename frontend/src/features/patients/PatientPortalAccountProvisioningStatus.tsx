import { useEffect, useRef, useState } from "react";
import { LockKeyhole, ShieldCheck } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  createIdempotencyKey,
  getPatientPortalEnrollmentStatusApi,
  requestPatientPortalEnrollmentApi,
  type PatientPortalEnrollmentStatusResult,
} from "./api";

export function PatientPortalAccountProvisioningStatus({
  portalAccountLinked,
  patientId,
  identityStatus,
}: {
  portalAccountLinked: boolean | null | undefined;
  patientId: string;
  identityStatus: string;
}) {
  const known = typeof portalAccountLinked === "boolean";
  const [requesting, setRequesting] = useState(false);
  const [requestStatus, setRequestStatus] = useState<PatientPortalEnrollmentStatusResult | null>(null);
  const [statusLoading, setStatusLoading] = useState(portalAccountLinked === false && identityStatus === "verified");
  const [statusLoadError, setStatusLoadError] = useState<string | null>(null);
  const [requestError, setRequestError] = useState<string | null>(null);
  const [refreshVersion, setRefreshVersion] = useState(0);
  const idempotencyKey = useRef<string | null>(null);

  useEffect(() => {
    if (portalAccountLinked !== false || !patientId || identityStatus !== "verified") {
      setStatusLoading(false);
      setRequestStatus(null);
      return;
    }
    let active = true;
    setStatusLoading(true);
    setStatusLoadError(null);
    getPatientPortalEnrollmentStatusApi(patientId)
      .then((status) => {
        if (active) setRequestStatus(status);
      })
      .catch(() => {
        if (active) setStatusLoadError("Enrollment request status is unavailable. The request action stays disabled until status can be checked.");
      })
      .finally(() => {
        if (active) setStatusLoading(false);
      });
    return () => {
      active = false;
    };
  }, [patientId, portalAccountLinked, identityStatus, refreshVersion]);

  async function requestEnrollment() {
    if (requesting || statusLoading || statusLoadError || isOpenRequest(requestStatus?.state) || !patientId || portalAccountLinked !== false || identityStatus !== "verified") {
      return;
    }
    const key = idempotencyKey.current ?? createIdempotencyKey();
    idempotencyKey.current = key;
    setRequesting(true);
    setRequestError(null);
    try {
      const result = await requestPatientPortalEnrollmentApi(patientId, key);
      setRequestStatus({ state: result.state, requested_at: result.requested_at });
      idempotencyKey.current = null;
    } catch (error) {
      const envelope = error && typeof error === "object" ? Reflect.get(error, "error") : undefined;
      const message = envelope && typeof envelope === "object" ? Reflect.get(envelope, "message") : undefined;
      setRequestError(
        (error instanceof Error && error.message) || message || "The enrollment request could not be submitted.",
      );
      setRefreshVersion((version) => version + 1);
    } finally {
      setRequesting(false);
    }
  }

  const canRequestEnrollment =
    known && portalAccountLinked === false && identityStatus === "verified" &&
    !statusLoading && !statusLoadError && !isOpenRequest(requestStatus?.state);

  return (
    <Card className="space-y-3 border border-line bg-canvas p-4" aria-label="Patient Portal account status">
      <div className="flex items-start gap-3">
        {portalAccountLinked ? (
          <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-emerald-700" aria-hidden="true" />
        ) : (
          <LockKeyhole className="mt-0.5 h-5 w-5 shrink-0 text-muted" aria-hidden="true" />
        )}
        <div className="min-w-0 flex-1">
          <h3 className="font-semibold text-ink">Patient Portal account</h3>
          <p className="mt-1 text-sm text-muted" role="status" aria-label="Patient Portal account link status">
            {!known
              ? "Account link status is unavailable from this API version."
              : portalAccountLinked
                ? "An IAM account is linked to this canonical Patient record. Current sign-in status is not shown here."
                : "No IAM account is linked to this Patient record. An unlinked account is not searched by name or phone."}
          </p>
        </div>
      </div>
      <div className="space-y-2 border-t border-line pt-3">
        {requestStatus?.state && (
          <p className="text-sm text-muted" aria-label="Saved enrollment request state">
            Enrollment request state: {requestStatus.state}
            {requestStatus.requested_at ? ` · ${new Date(requestStatus.requested_at).toLocaleString()}` : ""}
          </p>
        )}
        {statusLoading && <p className="text-sm text-muted" role="status">Checking saved enrollment request...</p>}
        {statusLoadError && (
          <div className="space-y-2" role="alert">
            <p className="text-sm text-danger">{statusLoadError}</p>
            <Button type="button" variant="secondary" onClick={() => setRefreshVersion((version) => version + 1)}>
              Retry status check
            </Button>
          </div>
        )}
        <Button
          type="button"
          variant="secondary"
          disabled={!canRequestEnrollment || requesting}
          onClick={() => { void requestEnrollment(); }}
        >
          {requesting
              ? "Submitting enrollment request..."
              : statusLoading
                ? "Checking request status..."
                : statusLoadError
                  ? "Request status unavailable"
              : isOpenRequest(requestStatus?.state)
                ? `Enrollment request ${requestStatus?.state}`
              : portalAccountLinked
                ? "Account already linked"
                : identityStatus !== "verified"
                  ? "Verify Patient identity first"
                  : !known
                    ? "Account status unavailable"
                    : "Request Patient Portal enrollment"}
        </Button>
        {requestStatus?.state === "requested" && !canRequestEnrollment && (
          <p className="text-sm text-emerald-800" role="status">
            Request recorded. No IAM account has been created or linked.
          </p>
        )}
        {requestError && <p className="text-sm text-danger" role="alert">{requestError}</p>}
        {!canRequestEnrollment && !requestError && identityStatus === "verified" && (
          <p className="text-xs text-muted">An authorized staff permission and active enrollment policy are checked by the backend.</p>
        )}
        <p className="text-xs text-muted">
          Portal enrollment is optional. Patient registration and hospital treatment continue without an account. This request does not create an IAM account; staff-assisted account provisioning remains unavailable until IAM implements its authorized service. Approved activation uses a single-use in-person credential and requires the Patient to set their own password.
        </p>
      </div>
    </Card>
  );
}

function isOpenRequest(state: PatientPortalEnrollmentStatusResult["state"] | undefined) {
  return state === "requested" || state === "activation_pending" || state === "active";
}
