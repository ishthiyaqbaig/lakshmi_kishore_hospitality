import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Download, Eye, RefreshCw, X } from "lucide-react";

import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { getEmrPatientTimelineApi } from "@/features/emr/api";
import type { EmrPatientTimelineResponse } from "@/features/emr/types";
import { downloadPrescriptionPdfApi } from "@/features/prescriptions/api";
import type { PrescriptionRecord } from "@/features/prescriptions/types";
import type { PreferredLanguage } from "@/features/patients/types";

const TIMELINE_PAGE_SIZE = 100;

function errorMessage(error: unknown): string {
  if (error && typeof error === "object" && "error" in error) {
    return (error as { error?: { message?: string } }).error?.message || "Unable to load prescription history.";
  }
  return error instanceof Error ? error.message : "Unable to load prescription history.";
}

function savePrivatePdf(blob: Blob, filename: string) {
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  anchor.rel = "noreferrer";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

function prescriptionDate(prescription: PrescriptionRecord): string {
  return prescription.finalized_at || prescription.created_at;
}

export function DoctorPatientHistoryPanel({
  patientId,
  activeEncounterId,
  refreshTrigger = 0,
  language = "en",
}: {
  patientId: string;
  activeEncounterId?: string;
  refreshTrigger?: number;
  language?: PreferredLanguage;
}) {
  const te = language === "te";
  const [prescriptions, setPrescriptions] = useState<PrescriptionRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [pdfError, setPdfError] = useState("");
  const [busyPdf, setBusyPdf] = useState<string | null>(null);
  const [preview, setPreview] = useState<{ url: string; title: string } | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const currentPatientId = useRef(patientId);
  currentPatientId.current = patientId;

  const loadHistory = useCallback(async (): Promise<{
    items: PrescriptionRecord[];
    error: string;
  }> => {
    try {
      const first = await getEmrPatientTimelineApi(patientId, {
        page: 1,
        page_size: TIMELINE_PAGE_SIZE,
      });
      const timelines: EmrPatientTimelineResponse[] = [first.timeline];
      for (let page = 2; page <= first.totalPages; page += 1) {
        const result = await getEmrPatientTimelineApi(patientId, {
          page,
          page_size: TIMELINE_PAGE_SIZE,
        });
        timelines.push(result.timeline);
      }

      const deniedFeed = timelines
        .map((timeline) => timeline.prescription_integration)
        .find((feed) => feed.integration_status !== "integrated");
      if (deniedFeed) {
        return {
          items: [],
          error:
            deniedFeed.dependency ||
            (te
              ? "ఈ రోగి ప్రిస్క్రిప్షన్ చరిత్రకు అనుమతి లేదు."
              : "Prescription history is not available under the current authorization."),
        };
      }

      const authorizedEncounterIds = new Set(
        timelines.flatMap((timeline) => timeline.encounters.map((encounter) => encounter.id)),
      );
      const unique = new Map<string, PrescriptionRecord>();
      for (const timeline of timelines) {
        for (const prescription of timeline.prescription_integration.items) {
          if (
            prescription.patient_id === patientId &&
            authorizedEncounterIds.has(prescription.encounter_id)
          ) {
            unique.set(prescription.id, prescription);
          }
        }
      }
      return {
        items: [...unique.values()].sort((a, b) =>
          prescriptionDate(b).localeCompare(prescriptionDate(a)),
        ),
        error: "",
      };
    } catch (err) {
      return { items: [], error: errorMessage(err) };
    }
  }, [patientId, te]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    setPdfError("");
    void loadHistory().then((result) => {
      if (!active) return;
      setPrescriptions(result.items);
      setError(result.error);
      setLoading(false);
    });
    return () => {
      active = false;
    };
  }, [loadHistory, refreshTrigger, reloadKey]);

  useEffect(() => {
    setPreview(null);
    setPdfError("");
    setBusyPdf(null);
  }, [patientId]);

  useEffect(() => () => {
    if (preview?.url) URL.revokeObjectURL(preview.url);
  }, [preview?.url]);

  const groupedPrescriptions = useMemo(() => {
    const groups = new Map<string, PrescriptionRecord[]>();
    for (const prescription of prescriptions) {
      const group = groups.get(prescription.encounter_id) || [];
      group.push(prescription);
      groups.set(prescription.encounter_id, group);
    }
    return [...groups.values()];
  }, [prescriptions]);

  async function retrievePdf(prescription: PrescriptionRecord, mode: "view" | "download") {
    const requestPatientId = patientId;
    setBusyPdf(`${prescription.id}:${mode}`);
    setPdfError("");
    try {
      if (prescription.patient_id !== patientId || prescription.status !== "finalized") {
        throw new Error("Only finalized prescriptions for this authorized patient can open a PDF.");
      }
      const blob = await downloadPrescriptionPdfApi(prescription.id, mode === "download");
      if (currentPatientId.current !== requestPatientId) return;
      if (mode === "view") {
        const url = URL.createObjectURL(blob);
        setPreview({ url, title: prescription.prescription_number });
      } else {
        savePrivatePdf(blob, `${prescription.prescription_number}.pdf`);
      }
    } catch (err) {
      setPdfError(errorMessage(err));
    } finally {
      setBusyPdf(null);
    }
  }

  function closePreview() {
    setPreview(null);
  }

  const refresh = () => setReloadKey((current) => current + 1);

  return (
    <Card className="space-y-4" aria-label={te ? "మునుపటి ప్రిస్క్రిప్షన్ PDFలు" : "Previous prescription PDFs"}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold text-ink">{te ? "మునుపటి ప్రిస్క్రిప్షన్‌లు మరియు PDFలు" : "Previous Prescriptions & PDFs"}</h3>
          <p className="mt-1 text-sm text-muted">
            {te
              ? "అధీకృత EMR చరిత్రలోని ప్రిస్క్రిప్షన్‌లు. PDFలు ప్రైవేట్ FR-RX ఎండ్‌పాయింట్ ద్వారా మాత్రమే తెరవబడతాయి."
              : "Prescription metadata comes from the authorized EMR timeline. PDFs are retrieved only through the authenticated private FR-RX endpoint."}
          </p>
        </div>
        <Button type="button" variant="secondary" onClick={refresh} disabled={loading}>
          <RefreshCw className="mr-1.5 h-4 w-4" aria-hidden="true" />
          {te ? "చరిత్రను రిఫ్రెష్ చేయండి" : "Refresh history"}
        </Button>
      </div>

      {pdfError && <ErrorState message={pdfError} />}
      {loading ? (
        <LoadingState message={te ? "ప్రిస్క్రిప్షన్ చరిత్ర లోడ్ అవుతోంది..." : "Loading authorized prescription history..."} />
      ) : error ? (
        <ErrorState message={error} onRetry={refresh} />
      ) : prescriptions.length === 0 ? (
        <EmptyState
          title={te ? "మునుపటి ప్రిస్క్రిప్షన్‌లు లేవు" : "No previous prescriptions"}
          description={te ? "ఈ రోగి యొక్క అధీకృత చరిత్రలో ప్రిస్క్రిప్షన్‌లు కనుగొనబడలేదు." : "No prescription records were returned in this patient's authorized history."}
        />
      ) : (
        <div className="space-y-3">
          {groupedPrescriptions.map((group) => {
            const first = group[0];
            const date = new Date(prescriptionDate(first));
            return (
              <section key={first.encounter_id} className="rounded-xl border border-line bg-canvas p-3">
                <header className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h4 className="font-semibold text-ink">
                      {first.encounter_number}{first.encounter_id === activeEncounterId ? (te ? " · ప్రస్తుత సందర్శన" : " · Current visit") : ""}
                    </h4>
                    <p className="text-xs text-muted">{first.department_name_snapshot} · {date.toLocaleDateString(te ? "te-IN" : "en-IN")}</p>
                  </div>
                </header>
                <ul className="space-y-3">
                  {group.map((prescription) => (
                    <li key={prescription.id} className="rounded-lg border border-line bg-surface p-3 text-sm">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono font-semibold text-ink">{prescription.prescription_number}</span>
                          <StatusBadge
                            label={prescription.status}
                            tone={prescription.status === "finalized" ? "ok" : prescription.status === "cancelled" ? "neutral" : "warn"}
                          />
                        </div>
                        <span className="text-xs text-muted">
                          {new Date(prescriptionDate(prescription)).toLocaleString(te ? "te-IN" : "en-IN")}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-muted">{prescription.prescriber_name_snapshot || prescription.prescribed_by_name}</p>
                      {prescription.status === "finalized" && (
                        <div className="mt-3 flex flex-wrap gap-2">
                          <Button
                            type="button"
                            variant="secondary"
                            onClick={() => void retrievePdf(prescription, "view")}
                            disabled={busyPdf !== null}
                          >
                            <Eye className="mr-1.5 h-4 w-4" aria-hidden="true" />
                            {busyPdf === `${prescription.id}:view` ? (te ? "లోడ్ అవుతోంది..." : "Loading...") : (te ? "PDF చూడండి" : "View PDF")}
                          </Button>
                          <Button
                            type="button"
                            variant="secondary"
                            onClick={() => void retrievePdf(prescription, "download")}
                            disabled={busyPdf !== null}
                          >
                            <Download className="mr-1.5 h-4 w-4" aria-hidden="true" />
                            {busyPdf === `${prescription.id}:download` ? (te ? "లోడ్ అవుతోంది..." : "Loading...") : (te ? "PDF డౌన్‌లోడ్ చేయండి" : "Download PDF")}
                          </Button>
                        </div>
                      )}
                      {prescription.status !== "finalized" && (
                        <p className="mt-2 text-xs text-muted">
                          {prescription.status === "draft"
                            ? (te ? "డ్రాఫ్ట్ PDF అందుబాటులో లేదు." : "Draft prescriptions do not have an available PDF.")
                            : (te ? "రద్దు చేసిన ప్రిస్క్రిప్షన్ PDF అందుబాటులో లేదు." : "Cancelled prescriptions do not have an available PDF.")}
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
              </section>
            );
          })}
        </div>
      )}

      {preview && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-3" role="presentation" onMouseDown={(event) => {
          if (event.target === event.currentTarget) closePreview();
        }}>
          <section role="dialog" aria-modal="true" aria-labelledby="rx-history-pdf-title" className="flex h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-xl border border-line bg-canvas shadow-xl">
            <header className="flex items-center justify-between gap-3 border-b border-line p-3">
              <h3 id="rx-history-pdf-title" className="font-semibold text-ink">{preview.title}</h3>
              <Button type="button" variant="secondary" onClick={closePreview} aria-label={te ? "PDF వీక్షణ మూసివేయండి" : "Close PDF preview"}>
                <X className="h-4 w-4" aria-hidden="true" />
              </Button>
            </header>
            <iframe title={`${preview.title} PDF`} src={preview.url} className="min-h-0 flex-1 bg-white" />
          </section>
        </div>
      )}
    </Card>
  );
}
