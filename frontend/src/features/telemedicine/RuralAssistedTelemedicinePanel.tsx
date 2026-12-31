import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { DoctorProfileItem } from "@/features/appointments/types";
import type { EffectivePermission } from "@/features/modules/moduleRegistry";
import type { PatientSummary } from "@/features/patients/types";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";

import {
  createTelemedicineIdempotencyKey,
  listTelemedicineConsents,
  listTelemedicineDoctors,
  listTelemedicinePatients,
  type TelemedicineConsent,
} from "./api";

type DepartmentOption = {
  id: string;
  code: string;
  name: string;
};

type CampOption = {
  id: string;
  camp_number: string;
  title_en: string;
};

type AssistedTelemedicineRecord = {
  id: string;
  request_number: string;
  patient: string;
  patient_uhid: string;
  department: string;
  preferred_doctor: string | null;
  status: string;
  clinical_summary: string;
};

type DispatchResult = {
  status: string;
  telemedicine_consultation_id: string;
  consultation_number: string;
};

function getErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error) return error.message;
  if (typeof error === "object" && error !== null && "error" in error) {
    const apiErr = (error as ApiErrorEnvelope).error;
    if (apiErr.code === "TELEMEDICINE_PROVIDER_UNAVAILABLE" || apiErr.code === "TELEMEDICINE_REGULATORY_APPROVAL_REQUIRED") {
      return `${apiErr.message} (${apiErr.code})`;
    }
    return apiErr.message || fallback;
  }
  return fallback;
}

/**
 * Facilitated RUR -> TEL intake and dispatch panel for authorized rural/reception staff.
 * Reuses the canonical telemedicine API client for patient, doctor, and consent queries.
 */
export function RuralAssistedTelemedicinePanel({
  effectivePermissions,
}: {
  effectivePermissions: readonly EffectivePermission[];
}) {
  const canAssistTel = effectivePermissions.some(
    (permission) =>
      permission.module_code === "FR-RUR" &&
      permission.resource_code === "telemedicine_assist" &&
      permission.action === "create",
  );

  const [patients, setPatients] = useState<PatientSummary[]>([]);
  const [departments, setDepartments] = useState<DepartmentOption[]>([]);
  const [doctors, setDoctors] = useState<DoctorProfileItem[]>([]);
  const [camps, setCamps] = useState<CampOption[]>([]);
  const [consents, setConsents] = useState<TelemedicineConsent[]>([]);

  const [patientId, setPatientId] = useState("");
  const [departmentId, setDepartmentId] = useState("");
  const [doctorId, setDoctorId] = useState("");
  const [campId, setCampId] = useState("");
  const [consentId, setConsentId] = useState("");
  const [preferredLanguage, setPreferredLanguage] = useState<"en" | "te">("en");
  const [clinicalSummary, setClinicalSummary] = useState("");

  const [createdRequests, setCreatedRequests] = useState<AssistedTelemedicineRecord[]>([]);
  const [dispatchResults, setDispatchResults] = useState<Record<string, DispatchResult>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const idempotencyRef = useRef<{ signature: string; key: string } | null>(null);

  const loadReferenceData = useCallback(async () => {
    if (!canAssistTel) return;
    setError("");
    const [patRes, deptRes, docRes, campRes] = await Promise.allSettled([
      listTelemedicinePatients(),
      apiRequestLive<DepartmentOption[]>("/admin/departments/?page_size=100"),
      listTelemedicineDoctors(),
      apiRequestLive<CampOption[]>("/rural/camps/?page_size=50"),
    ]);
    if (patRes.status === "fulfilled") setPatients(patRes.value.data);
    if (deptRes.status === "fulfilled") setDepartments(deptRes.value.data);
    if (docRes.status === "fulfilled") setDoctors(docRes.value.data);
    if (campRes.status === "fulfilled") setCamps(campRes.value.data);
  }, [canAssistTel]);

  useEffect(() => {
    void loadReferenceData();
  }, [loadReferenceData]);

  useEffect(() => {
    let active = true;
    setConsentId("");
    if (!canAssistTel || !patientId) {
      setConsents([]);
      return () => {
        active = false;
      };
    }
    void listTelemedicineConsents({ patient_id: patientId })
      .then((response) => {
        if (active) {
          setConsents(response.data.filter((item) => item.consent_status === "granted"));
        }
      })
      .catch(() => {
        if (active) setConsents([]);
      });
    return () => {
      active = false;
    };
  }, [canAssistTel, patientId]);

  if (!canAssistTel) {
    return null;
  }

  async function submitAssistedRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!patientId || !departmentId || !consentId || clinicalSummary.trim().length < 3) {
      setError("Patient, department, granted consent, and clinical summary (at least 3 characters) are required.");
      return;
    }

    const payload = {
      patient_id: patientId,
      department_id: departmentId,
      consent_record_id: consentId,
      preferred_language: preferredLanguage,
      clinical_summary: clinicalSummary.trim(),
      ...(campId ? { camp_id: campId } : {}),
      ...(doctorId ? { preferred_doctor_id: doctorId } : {}),
    };
    const signature = JSON.stringify(payload);
    if (!idempotencyRef.current || idempotencyRef.current.signature !== signature) {
      idempotencyRef.current = {
        signature,
        key: createTelemedicineIdempotencyKey("rur-tel"),
      };
    }

    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await apiRequestLive<AssistedTelemedicineRecord>("/rural/telemedicine-requests/", {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyRef.current.key },
        body: JSON.stringify(payload),
      });
      idempotencyRef.current = null;
      setCreatedRequests((current) => [
        response.data,
        ...current.filter((item) => item.id !== response.data.id),
      ]);
      setClinicalSummary("");
      setNotice(`Assisted telemedicine request ${response.data.request_number} created.`);
    } catch (cause) {
      setError(getErrorMessage(cause, "Could not create assisted telemedicine request."));
    } finally {
      setBusy(false);
    }
  }

  async function dispatchRequest(requestId: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await apiRequestLive<DispatchResult>(
        `/rural/telemedicine-requests/${encodeURIComponent(requestId)}/dispatch/`,
        { method: "POST", body: JSON.stringify({}) },
      );
      setDispatchResults((current) => ({ ...current, [requestId]: response.data }));
      setCreatedRequests((current) =>
        current.map((item) =>
          item.id === requestId ? { ...item, status: response.data.status } : item,
        ),
      );
      setNotice(
        `Dispatched to Telemedicine (${response.data.consultation_number}).`,
      );
    } catch (cause) {
      setError(
        getErrorMessage(
          cause,
          "Assisted telemedicine dispatch failed; provider configuration or consent prerequisites were not met.",
        ),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="space-y-4">
      <div>
        <h3 className="font-semibold text-ink">Assisted Telemedicine Intake & Dispatch (RUR to TEL)</h3>
        <p className="mt-1 text-sm text-muted">
          Create consented assisted rural teleconsultation requests and hand them off to FR-TEL when provider policy is approved.
        </p>
      </div>

      {error && (
        <p role="alert" className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-900">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="rounded border border-emerald-300 bg-emerald-50 p-3 text-sm text-emerald-900">
          {notice}
        </p>
      )}

      <form onSubmit={(event) => void submitAssistedRequest(event)} className="grid gap-3 md:grid-cols-2">
        <label className="grid gap-1 text-sm">
          Patient *
          <select
            aria-label="Rural assisted patient"
            className="rounded border border-line bg-canvas p-2 text-ink"
            value={patientId}
            disabled={busy}
            onChange={(event) => setPatientId(event.target.value)}
            required
          >
            <option value="">Select patient</option>
            {patients.map((patient) => (
              <option key={patient.id} value={patient.id}>
                {patient.uhid} | {patient.full_name}
              </option>
            ))}
          </select>
        </label>

        <label className="grid gap-1 text-sm">
          Department *
          <select
            aria-label="Target department"
            className="rounded border border-line bg-canvas p-2 text-ink"
            value={departmentId}
            disabled={busy}
            onChange={(event) => setDepartmentId(event.target.value)}
            required
          >
            <option value="">Select department</option>
            {departments.map((department) => (
              <option key={department.id} value={department.id}>
                {department.code} · {department.name}
              </option>
            ))}
          </select>
        </label>

        <label className="grid gap-1 text-sm">
          Granted telemedicine consent *
          <select
            aria-label="Granted telemedicine consent"
            className="rounded border border-line bg-canvas p-2 text-ink"
            value={consentId}
            disabled={busy || !patientId}
            onChange={(event) => setConsentId(event.target.value)}
            required
          >
            <option value="">Select granted consent</option>
            {consents.map((consent) => (
              <option key={consent.id} value={consent.id}>
                {consent.consent_type} · {consent.id.slice(0, 8)}
              </option>
            ))}
          </select>
        </label>

        <label className="grid gap-1 text-sm">
          Preferred doctor (required for dispatch)
          <select
            aria-label="Preferred doctor"
            className="rounded border border-line bg-canvas p-2 text-ink"
            value={doctorId}
            disabled={busy}
            onChange={(event) => setDoctorId(event.target.value)}
          >
            <option value="">Optional doctor</option>
            {doctors
              .filter((doc) => !departmentId || doc.department_id === departmentId)
              .map((doctor) => (
                <option key={doctor.id} value={doctor.id}>
                  {doctor.display_name} · {doctor.department_name}
                </option>
              ))}
          </select>
        </label>

        <label className="grid gap-1 text-sm">
          Health camp (optional)
          <select
            aria-label="Health camp"
            className="rounded border border-line bg-canvas p-2 text-ink"
            value={campId}
            disabled={busy}
            onChange={(event) => setCampId(event.target.value)}
          >
            <option value="">Walk-in / clinic intake</option>
            {camps.map((camp) => (
              <option key={camp.id} value={camp.id}>
                {camp.camp_number} · {camp.title_en}
              </option>
            ))}
          </select>
        </label>

        <label className="grid gap-1 text-sm">
          Preferred language
          <select
            aria-label="Preferred language"
            className="rounded border border-line bg-canvas p-2 text-ink"
            value={preferredLanguage}
            disabled={busy}
            onChange={(event) => setPreferredLanguage(event.target.value as "en" | "te")}
          >
            <option value="en">English (en)</option>
            <option value="te">Telugu (te)</option>
          </select>
        </label>

        <label className="grid gap-1 text-sm md:col-span-2">
          Clinical summary *
          <textarea
            aria-label="Clinical summary"
            className="rounded border border-line bg-canvas p-2 text-ink"
            rows={2}
            minLength={3}
            value={clinicalSummary}
            disabled={busy}
            onChange={(event) => setClinicalSummary(event.target.value)}
            required
          />
        </label>

        <div className="md:col-span-2">
          <Button type="submit" disabled={busy}>
            {busy ? "Working..." : "Create assisted TEL request"}
          </Button>
        </div>
      </form>

      {createdRequests.length > 0 && (
        <div className="space-y-2 border-t border-line pt-3">
          <h4 className="text-sm font-semibold text-ink">Session created requests ready for dispatch</h4>
          {createdRequests.map((item) => {
            const dispatched = dispatchResults[item.id];
            return (
              <div
                key={item.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line p-3 text-sm"
              >
                <div>
                  <span className="font-semibold text-ink">{item.request_number}</span>
                  <span className="ml-2 text-muted">
                    {item.patient_uhid} · status: {item.status}
                  </span>
                  {dispatched && (
                    <span className="ml-2 font-medium text-emerald-700">
                      Consultation {dispatched.consultation_number}
                    </span>
                  )}
                </div>
                {!dispatched && (
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={busy}
                    onClick={() => void dispatchRequest(item.id)}
                  >
                    Dispatch to FR-TEL
                  </Button>
                )}
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}
