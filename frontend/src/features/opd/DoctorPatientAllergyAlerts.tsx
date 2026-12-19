import { useCallback, useEffect, useRef, useState } from "react";

import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { Card } from "@/components/ui/card";
import { listPatientAllergiesApi } from "@/features/emr/api";
import type { PatientAllergyItem } from "@/features/emr/types";
import type { DashboardLanguage } from "@/lib/i18n/translations";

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
  language?: DashboardLanguage;
}) {
  const [allergies, setAllergies] = useState<PatientAllergyItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const requestId = useRef(0);
  const te = language === "te";
  const copy = language === "hi"
    ? { title: "एलर्जी चेतावनियाँ", authorized: "अधिकृत पठन", loading: "सक्रिय एलर्जी जानकारी लोड हो रही है...", empty: "इस मरीज़ के लिए कोई सक्रिय एलर्जी चेतावनी दर्ज नहीं है।", noReaction: "प्रतिक्रिया दर्ज नहीं", noSeverity: "गंभीरता निर्दिष्ट नहीं" }
    : language === "ur"
      ? { title: "الرجی کی تنبیہات", authorized: "مجاز مطالعہ", loading: "فعال الرجی کی معلومات لوڈ ہو رہی ہیں...", empty: "اس مریض کے لیے کوئی فعال الرجی درج نہیں۔", noReaction: "ردِعمل درج نہیں", noSeverity: "شدت متعین نہیں" }
      : te
        ? { title: "అలర్జీ హెచ్చరికలు", authorized: "అధీకృత రీడ్", loading: "క్రియాశీల అలర్జీ సమాచారం లోడ్ అవుతోంది...", empty: "ఈ రోగికి క్రియాశీల అలర్జీ హెచ్చరికలు నమోదు కాలేదు.", noReaction: "ప్రతిచర్య నమోదు కాలేదు", noSeverity: "తీవ్రత పేర్కొనలేదు" }
        : { title: "Allergy alerts", authorized: "authorized read", loading: "Loading active allergy information...", empty: "No active allergy alerts are recorded for this patient.", noReaction: "Reaction not recorded", noSeverity: "Severity not specified" };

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
    <Card aria-label={copy.title} className="space-y-3" lang={language} dir={language === "ur" ? "rtl" : "ltr"}>
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold text-ink">{copy.title}</h3>
        <span className="text-xs text-muted">FR-EMR · {copy.authorized}</span>
      </div>
      {loading ? (
        <LoadingState message={copy.loading} />
      ) : error ? (
        <ErrorState message={error} onRetry={() => void loadAllergies()} />
      ) : allergies.length === 0 ? (
        <p className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-muted">
          {copy.empty}
        </p>
      ) : (
        <ul className="grid gap-2 sm:grid-cols-2">
          {allergies.map((allergy) => (
            <li key={allergy.id} className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-950">
              <p className="font-semibold">{allergy.substance}</p>
              <p>{allergy.reaction || copy.noReaction}</p>
              <p className="mt-1 text-xs font-medium uppercase">
                {allergy.severity || copy.noSeverity}
              </p>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
