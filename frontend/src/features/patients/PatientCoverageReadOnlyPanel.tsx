import { useState } from "react";

import { ErrorState, EmptyState } from "@/components/shared/StateViews";
import { Button } from "@/components/ui/button";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";

interface InsuranceEligibility {
  id: string;
  eligibility_number: string;
  policy_number: string;
  verification_mode: string;
  eligibility_status: string;
  is_coverage_approved: boolean;
  checked_at: string;
}

interface GovBeneficiary {
  id: string;
  beneficiary_record_number: string;
  scheme_code: string;
  verification_status: string;
  is_eligibility_verified: boolean;
  valid_from: string;
  valid_to: string;
  checked_at: string;
}

function errorText(error: unknown): string {
  const envelope = error as ApiErrorEnvelope;
  return envelope?.error?.message ?? "This information is unavailable under the current access grant.";
}

function listFrom<T>(data: T[] | { results?: T[] }): T[] {
  if (Array.isArray(data)) return data;
  return Array.isArray(data.results) ? data.results : [];
}

export function PatientCoverageReadOnlyPanel({ patientId }: { patientId: string }) {
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [insurance, setInsurance] = useState<InsuranceEligibility[]>([]);
  const [schemes, setSchemes] = useState<GovBeneficiary[]>([]);
  const [insuranceError, setInsuranceError] = useState<string | null>(null);
  const [schemeError, setSchemeError] = useState<string | null>(null);

  const load = async () => {
    setBusy(true);
    const qs = new URLSearchParams({ patient_id: patientId, page_size: "50" });
    const [ins, gov] = await Promise.allSettled([
      apiRequestLive<InsuranceEligibility[] | { results?: InsuranceEligibility[] }>(`/insurance/eligibilities/?${qs}`),
      apiRequestLive<GovBeneficiary[] | { results?: GovBeneficiary[] }>(`/government-schemes/beneficiaries/?${qs}`),
    ]);
    if (ins.status === "fulfilled") {
      setInsurance(listFrom(ins.value.data));
      setInsuranceError(null);
    } else setInsuranceError(errorText(ins.reason));
    if (gov.status === "fulfilled") {
      setSchemes(listFrom(gov.value.data));
      setSchemeError(null);
    } else setSchemeError(errorText(gov.reason));
    setLoaded(true);
    setBusy(false);
  };

  return (
    <section className="space-y-3 rounded-xl border border-line bg-canvas/60 p-4" aria-labelledby="pat-coverage-heading">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 id="pat-coverage-heading" className="font-bold text-ink">Insurance and scheme records</h4>
          <p className="text-xs text-muted">Read-only information from INS/GOV; this is not an eligibility guarantee.</p>
        </div>
        <Button type="button" variant="secondary" disabled={busy} onClick={() => void load()}>
          {busy ? "Loading…" : loaded ? "Refresh records" : "Load records"}
        </Button>
      </div>
      {insuranceError && <ErrorState title="Insurance records unavailable" message={insuranceError} />}
      {schemeError && <ErrorState title="Government scheme records unavailable" message={schemeError} />}
      {loaded && !insuranceError && insurance.length === 0 && <EmptyState title="No insurance checks recorded" description="INS has no patient-linked eligibility records." />}
      {insurance.length > 0 && <ul className="space-y-2 text-sm" aria-label="Insurance records">
        {insurance.map((record) => <li key={record.id} className="rounded-lg border border-line bg-surface p-3">
          <strong>{record.policy_number || record.eligibility_number}</strong>
          <p className="text-xs text-muted">{record.eligibility_status} · {record.verification_mode} · checked {record.checked_at}</p>
          <p className="text-xs text-muted">Coverage approval recorded by INS: {record.is_coverage_approved ? "Yes" : "No"}</p>
        </li>)}
      </ul>}
      {loaded && !schemeError && schemes.length === 0 && <EmptyState title="No scheme beneficiary records" description="GOV has no patient-linked beneficiary records." />}
      {schemes.length > 0 && <ul className="space-y-2 text-sm" aria-label="Government scheme records">
        {schemes.map((record) => <li key={record.id} className="rounded-lg border border-line bg-surface p-3">
          <strong>{record.scheme_code || record.beneficiary_record_number}</strong>
          <p className="text-xs text-muted">{record.verification_status} · {record.is_eligibility_verified ? "Eligibility verified" : "Not externally verified"}</p>
          <p className="text-xs text-muted">Valid {record.valid_from} to {record.valid_to} · checked {record.checked_at}</p>
        </li>)}
      </ul>}
    </section>
  );
}
