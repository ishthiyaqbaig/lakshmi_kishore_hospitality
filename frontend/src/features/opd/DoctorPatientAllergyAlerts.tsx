import { useCallback, useEffect, useRef, useState } from "react";

import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { Card } from "@/components/ui/card";
import { listPatientAllergiesApi } from "@/features/emr/api";
import type { PatientAllergyItem } from "@/features/emr/types";
import type { PreferredLanguage } from "@/features/patients/types";

function errorMessage(error: unknown): string {
  if (error && typeof error === "object" && "error" in error) {
    return (error as { error?: { message?: string } }).error?.message || "Unable to load allergy information.";
  }
  return error instanceof Error ? error.message : "Unable to load allergy information.";
}

export function DoctorPatientAllergyAlerts({
  patientId,
  language = "en",
}: {
  patientId: string;
  language?: PreferredLanguage;
}) {
  const [allergies, setAllergies] = useState<PatientAllergyItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const requestId = useRef(0);
  const te = language === "te";

  const loadAllergies = useCallback(async () => {
    const currentRequest = ++requestId.current;
    setLoading(true);
    setError("");
    try {
      const result = await listPatientAllergiesApi(patientId, {
        status: "active",
        page_size: 50,
      });
      if (currentRequest === requestId.current) {
        setAllergies(result.items.filter((item) => item.patient_id === patientId && item.status === "active"));
      }
    } catch (err) {
      if (currentRequest === requestId.current) setError(errorMessage(err));
    } finally {
      if (currentRequest === requestId.current) setLoading(false);
    }
  }, [patientId]);

  useEffect(() => {
    void loadAllergies();
    return () => {
      requestId.current += 1;
    };
  }, [loadAllergies]);

  return (
    <Card aria-label={te ? "రోగి అలర్జీ హెచ్చరికలు" : "Patient allergy alerts"} className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold text-ink">{te ? "అలర్జీ హెచ్చరికలు" : "Allergy alerts"}</h3>
        <span className="text-xs text-muted">FR-EMR · {te ? "అధీకృత రీడ్" : "authorized read"}</span>
      </div>
      {loading ? (
        <LoadingState message={te ? "అలర్జీ సమాచారం లోడ్ అవుతోంది..." : "Loading active allergy information..."} />
      ) : error ? (
        <ErrorState message={error} onRetry={() => void loadAllergies()} />
      ) : allergies.length === 0 ? (
        <p className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-muted">
          {te ? "ఈ రోగికి క్రియాశీల అలర్జీ హెచ్చరికలు నమోదు కాలేదు." : "No active allergy alerts are recorded for this patient."}
        </p>
      ) : (
        <ul className="grid gap-2 sm:grid-cols-2">
          {allergies.map((allergy) => (
            <li key={allergy.id} className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-950">
              <p className="font-semibold">{allergy.substance}</p>
              <p>{allergy.reaction || (te ? "ప్రతిచర్య నమోదు కాలేదు" : "Reaction not recorded")}</p>
              <p className="mt-1 text-xs font-medium uppercase">
                {allergy.severity || (te ? "తీవ్రత పేర్కొనలేదు" : "Severity not specified")}
              </p>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
