import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as emrApi from "@/features/emr/api";
import type { EmrPatientTimelineResponse } from "@/features/emr/types";
import * as prescriptionApi from "@/features/prescriptions/api";
import type { PrescriptionRecord } from "@/features/prescriptions/types";
import { DoctorPatientHistoryPanel } from "./DoctorPatientHistoryPanel";

function makePrescription(overrides: Partial<PrescriptionRecord> = {}): PrescriptionRecord {
  const status = overrides.status || "finalized";
  return {
    id: "rx-1",
    prescription_number: "RX-2026-0001",
    encounter_id: "enc-1",
    encounter_number: "ENC-2026-0001",
    encounter_status: "completed",
    patient_id: "patient-1",
    patient_uhid: "NC-2026-0001",
    patient_name: "Synthetic Patient",
    patient_date_of_birth: null,
    patient_approximate_age: 40,
    patient_sex: "female",
    doctor_id: "doctor-1",
    department_id: "dept-1",
    department_code: "GEN",
    department_name_snapshot: "General Medicine",
    prescribed_by_id: "doctor-1",
    prescribed_by_name: "Dr Synthetic",
    prescriber_name_snapshot: "Dr Synthetic",
    prescriber_registration_number_snapshot: "REG-1",
    status,
    clinical_instructions: "Hydration and rest",
    valid_until: null,
    finalized_by_id: status === "finalized" ? "doctor-1" : null,
    finalized_by_name: status === "finalized" ? "Dr Synthetic" : null,
    finalized_at: status === "finalized" ? "2026-12-10T10:00:00Z" : null,
    cancelled_by_id: status === "cancelled" ? "doctor-1" : null,
    cancelled_by_name: status === "cancelled" ? "Dr Synthetic" : null,
    cancelled_at: status === "cancelled" ? "2026-12-11T10:00:00Z" : null,
    cancellation_reason: status === "cancelled" ? "Duplicate draft" : "",
    version: 2,
    items: [],
    created_at: "2026-12-10T09:00:00Z",
    updated_at: "2026-12-10T10:00:00Z",
    ...overrides,
  };
}

function makeTimeline(
  items: PrescriptionRecord[],
  status: "integrated" | "pending_integration" | "permission_restricted" = "integrated",
): EmrPatientTimelineResponse {
  return {
    patient_id: "patient-1",
    uhid: "NC-2026-0001",
    patient_name: "Synthetic Patient",
    identity_status: "active",
    has_active_allergies: false,
    allergies: [],
    encounters: [{ id: "enc-1", encounter_number: "ENC-2026-0001" } as EmrPatientTimelineResponse["encounters"][number]],
    nursing_integration: { integration_status: "integrated", dependency: null, items: [] },
    prescription_integration: {
      integration_status: status,
      dependency: status === "permission_restricted" ? "FR-RX view permission is not granted." : null,
      items,
    },
  };
}

describe("DoctorPatientHistoryPanel", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(emrApi, "getEmrPatientTimelineApi").mockResolvedValue({
      timeline: makeTimeline([makePrescription()]),
      totalCount: 1,
      page: 1,
      totalPages: 1,
    });
    vi.spyOn(prescriptionApi, "downloadPrescriptionPdfApi").mockResolvedValue(
      new Blob(["%PDF-1.4 synthetic"], { type: "application/pdf" }),
    );
  });

  it("groups only the authorized patient's timeline prescriptions and labels all statuses", async () => {
    const ownFinal = makePrescription();
    const ownDraft = makePrescription({ id: "rx-draft", prescription_number: "RX-DRAFT", status: "draft", finalized_at: null });
    const ownCancelled = makePrescription({ id: "rx-cancelled", prescription_number: "RX-CANCELLED", encounter_id: "enc-2", encounter_number: "ENC-2026-0002", status: "cancelled", finalized_at: null });
    const otherPatient = makePrescription({ id: "rx-other", prescription_number: "RX-OTHER", patient_id: "patient-2" });
    const timelineApi = vi.spyOn(emrApi, "getEmrPatientTimelineApi").mockResolvedValue({
      timeline: {
        ...makeTimeline([ownFinal, ownDraft, ownCancelled, otherPatient]),
        encounters: [
          { id: "enc-1", encounter_number: "ENC-2026-0001" },
          { id: "enc-2", encounter_number: "ENC-2026-0002" },
        ] as EmrPatientTimelineResponse["encounters"],
      },
      totalCount: 2,
      page: 1,
      totalPages: 1,
    });

    render(<DoctorPatientHistoryPanel patientId="patient-1" activeEncounterId="enc-1" />);

    expect(await screen.findByText("RX-2026-0001")).toBeInTheDocument();
    expect(screen.getByText("RX-DRAFT")).toBeInTheDocument();
    expect(screen.getByText("RX-CANCELLED")).toBeInTheDocument();
    expect(screen.queryByText("RX-OTHER")).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "View PDF" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Download PDF" })).toHaveLength(1);
    expect(timelineApi).toHaveBeenCalledWith("patient-1", { page: 1, page_size: 100 });
  });

  it("retrieves finalized PDFs through the authenticated API for viewing and download", async () => {
    const createUrl = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:authorized-pdf");
    const revokeUrl = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    const clickAnchor = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    const download = vi.spyOn(prescriptionApi, "downloadPrescriptionPdfApi");

    render(<DoctorPatientHistoryPanel patientId="patient-1" />);
    fireEvent.click(await screen.findByRole("button", { name: "View PDF" }));

    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("RX-2026-0001");
    expect(screen.getByTitle("RX-2026-0001 PDF")).toHaveAttribute("src", "blob:authorized-pdf");
    expect(download).toHaveBeenCalledWith("rx-1", false);
    expect(createUrl).toHaveBeenCalledOnce();

    fireEvent.click(screen.getByRole("button", { name: "Close PDF preview" }));
    fireEvent.click(screen.getByRole("button", { name: "Download PDF" }));
    await waitFor(() => expect(download).toHaveBeenCalledWith("rx-1", true));
    expect(clickAnchor).toHaveBeenCalledOnce();
    expect(revokeUrl).toHaveBeenCalled();
  });

  it("fails closed when the EMR prescription feed is permission restricted", async () => {
    vi.spyOn(emrApi, "getEmrPatientTimelineApi").mockResolvedValue({
      timeline: makeTimeline([], "permission_restricted"),
      totalCount: 1,
      page: 1,
      totalPages: 1,
    });

    render(<DoctorPatientHistoryPanel patientId="patient-1" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("FR-RX view permission is not granted.");
    expect(screen.queryByRole("button", { name: "View PDF" })).not.toBeInTheDocument();
  });
});
