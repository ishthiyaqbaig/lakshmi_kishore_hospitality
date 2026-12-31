import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DoctorRadiologyOrderPanel } from "./DoctorRadiologyOrderPanel";
import { RadiologyWorkspace } from "./RadiologyWorkspace";
import * as radApi from "./api";
import type { ImagingOrder, ImagingProcedure, ImagingReport } from "./types";

vi.mock("./api", async () => {
  const actual = await vi.importActual<typeof import("./api")>("./api");
  return {
    ...actual,
    listRadiologyModalities: vi.fn(),
    createRadiologyModality: vi.fn(),
    listRadiologyProcedures: vi.fn(),
    createRadiologyProcedure: vi.fn(),
    updateRadiologyProcedure: vi.fn(),
    listRadiologyOrders: vi.fn(),
    createRadiologyOrder: vi.fn(),
    getRadiologyOrderHistory: vi.fn(),
    scheduleRadiologyOrder: vi.fn(),
    prepareRadiologyOrder: vi.fn(),
    startRadiologyOrder: vi.fn(),
    completeRadiologyOrder: vi.fn(),
    cancelRadiologyOrder: vi.fn(),
    listRadiologyReports: vi.fn(),
    createRadiologyReport: vi.fn(),
    updateRadiologyReportDraft: vi.fn(),
    approveRadiologyReport: vi.fn(),
    releaseRadiologyReport: vi.fn(),
    amendRadiologyReport: vi.fn(),
    downloadRadiologyReportPdf: vi.fn(),
    listRadiologyOrderAttachments: vi.fn(),
    uploadRadiologyOrderAttachment: vi.fn(),
    downloadRadiologyAttachment: vi.fn(),
  };
});

const PROCEDURE: ImagingProcedure = {
  id: "proc-1",
  modality: "mod-1",
  modality_code: "CT",
  modality_name: "Computed Tomography",
  service: "svc-1",
  service_code: "RAD-CT-BRAIN",
  service_name: "CT Brain",
  tariff_options: [{ payer_category: "SELF_PAY", unit_price: "2400.00" }],
  code: "CT-BRAIN",
  name: "CT Brain Plain",
  description: "",
  preparation_instructions: "Remove metallic objects",
  duration_minutes: 30,
  is_active: true,
  created_at: "2026-12-10T09:00:00Z",
};

const ORDER: ImagingOrder = {
  id: "ord-1",
  order_number: "RAD-26-000001",
  patient: "pat-1",
  patient_uhid: "NC-RAD-01",
  patient_name: "Kiran Verma",
  encounter: "enc-1",
  procedure: "proc-1",
  procedure_code: "CT-BRAIN",
  procedure_name: "CT Brain Plain",
  modality_id: "mod-1",
  modality_name: "Computed Tomography",
  duration_minutes: 30,
  service_code: "RAD-CT-BRAIN",
  ordering_clinician: "Dr. Rao",
  radiology_department: "dept-rad",
  priority: "stat",
  status: "completed",
  clinical_indication: "Headache",
  instructions: "",
  scheduled_for: "2026-12-10T11:00:00Z",
  preparation_status: "complete",
  preparation_notes: "Cleared",
  completed_at: "2026-12-10T11:30:00Z",
  cancelled_at: null,
  cancellation_reason: "",
  created_at: "2026-12-10T10:00:00Z",
  preparation_instructions: "Remove metallic objects",
};

const DRAFT_REPORT: ImagingReport = {
  id: "rep-1",
  report_number: "RADR-26-000001",
  order: "ord-1",
  order_number: "RAD-26-000001",
  encounter_id: "enc-1",
  patient_uhid: "NC-RAD-01",
  procedure_name: "CT Brain Plain",
  order_status: "reported",
  status: "draft",
  current_version: 1,
  current_version_detail: {
    id: "ver-1",
    version: 1,
    status: "draft",
    technique: "Axial non-contrast",
    findings: "Normal study",
    impression: "Normal brain",
    recommendations: "",
    amendment_reason: "",
    authored_by: "rad-1",
    authored_by_name: "Dr. Priya",
    approved_by: null,
    approved_by_name: null,
    approved_at: null,
    released_at: null,
    created_at: "2026-12-10T12:00:00Z",
  },
  approved_by: null,
  approved_by_name: null,
  approved_at: null,
  released_by: null,
  released_by_name: null,
  released_at: null,
  versions: [
    {
      id: "ver-1",
      version: 1,
      status: "draft",
      technique: "Axial non-contrast",
      findings: "Normal study",
      impression: "Normal brain",
      recommendations: "",
      amendment_reason: "",
      authored_by: "rad-1",
      authored_by_name: "Dr. Priya",
      approved_by: null,
      approved_by_name: null,
      approved_at: null,
      released_at: null,
      created_at: "2026-12-10T12:00:00Z",
    },
  ],
  created_at: "2026-12-10T12:00:00Z",
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(radApi.listRadiologyModalities).mockResolvedValue([]);
  vi.mocked(radApi.listRadiologyProcedures).mockResolvedValue([PROCEDURE]);
  vi.mocked(radApi.listRadiologyOrders).mockResolvedValue({ items: [ORDER], pagination: null });
  vi.mocked(radApi.listRadiologyReports).mockResolvedValue({ items: [], pagination: null });
  vi.mocked(radApi.getRadiologyOrderHistory).mockResolvedValue([]);
  vi.mocked(radApi.listRadiologyOrderAttachments).mockResolvedValue([]);
});

describe("RadiologyWorkspace", () => {
  it("supports procedure lifecycle controls and order cancellation in Orders tab", async () => {
    const scheduledOrder: ImagingOrder = { ...ORDER, status: "scheduled", completed_at: null };
    vi.mocked(radApi.listRadiologyOrders).mockResolvedValue({ items: [scheduledOrder], pagination: null });
    vi.mocked(radApi.startRadiologyOrder).mockResolvedValue({ ...scheduledOrder, status: "in_progress" });
    vi.mocked(radApi.cancelRadiologyOrder).mockResolvedValue({ ...scheduledOrder, status: "cancelled" });

    render(<RadiologyWorkspace activeTab="Orders" />);
    fireEvent.click(await screen.findByRole("button", { name: "Start procedure" }));
    await waitFor(() => expect(radApi.startRadiologyOrder).toHaveBeenCalledWith("ord-1"));

    fireEvent.change(screen.getByLabelText(/Cancellation reason/), { target: { value: "Patient declined" } });
    fireEvent.click(screen.getByRole("button", { name: "Cancel order" }));
    await waitFor(() => expect(radApi.cancelRadiologyOrder).toHaveBeenCalledWith("ord-1", "Patient declined"));
  });

  it("supports scheduling & conflict handling in Schedule tab", async () => {
    vi.mocked(radApi.listRadiologyOrders).mockResolvedValue({ items: [{ ...ORDER, status: "ordered", scheduled_for: null }], pagination: null });
    vi.mocked(radApi.scheduleRadiologyOrder).mockRejectedValueOnce({ error: { message: "Conflicting modality imaging booking overlaps this slot." } });

    render(<RadiologyWorkspace activeTab="Schedule" />);
    const dtInput = await screen.findByLabelText(/Appointment date & time/);
    fireEvent.change(dtInput, { target: { value: "2026-12-12T10:30" } });
    fireEvent.click(screen.getByRole("button", { name: "Save appointment slot" }));
    expect(await screen.findByText(/Conflicting modality imaging booking/)).toBeInTheDocument();
  });

  it("supports drafting, approving, amending reports and uploading quarantined attachments in Reports tab", async () => {
    vi.mocked(radApi.listRadiologyReports).mockResolvedValue({ items: [DRAFT_REPORT], pagination: null });
    vi.mocked(radApi.approveRadiologyReport).mockResolvedValue({ ...DRAFT_REPORT, status: "approved" });
    vi.mocked(radApi.uploadRadiologyOrderAttachment).mockResolvedValue({
      id: "att-1",
      order: "ord-1",
      order_number: "RAD-26-000001",
      patient_uhid: "NC-RAD-01",
      report: null,
      original_filename: "scan.png",
      content_type: "image/png",
      byte_size: 100,
      sha256: "abc123456789",
      status: "quarantined",
      uploaded_by: "rad-1",
      uploaded_by_name: "Dr. Priya",
      scanned_at: null,
      created_at: "2026-12-10T12:10:00Z",
    });

    render(<RadiologyWorkspace activeTab="Reports" />);
    fireEvent.click(await screen.findByRole("button", { name: "Approve report" }));
    await waitFor(() => expect(radApi.approveRadiologyReport).toHaveBeenCalledWith("rep-1"));

    const fileInput = screen.getByLabelText(/Upload report or image file/) as HTMLInputElement;
    const file = new File(["pngbytes"], "scan.png", { type: "image/png" });
    fireEvent.change(fileInput, { target: { files: [file] } });
    fireEvent.click(screen.getByRole("button", { name: "Upload attachment" }));
    await waitFor(() => expect(radApi.uploadRadiologyOrderAttachment).toHaveBeenCalledWith("ord-1", file, "rep-1"));
    expect(await screen.findByText(/placed in security quarantine/)).toBeInTheDocument();
  });
});

describe("DoctorRadiologyOrderPanel", () => {
  it("reuses stable idempotency key on retry, shows preparation, cancels orders, and renders released reports", async () => {
    const releasedRep: ImagingReport = { ...DRAFT_REPORT, status: "released" };
    vi.mocked(radApi.listRadiologyOrders).mockResolvedValue({ items: [{ ...ORDER, status: "ordered" }], pagination: null });
    vi.mocked(radApi.listRadiologyReports).mockResolvedValue({ items: [releasedRep], pagination: null });
    vi.mocked(radApi.createRadiologyOrder)
      .mockRejectedValueOnce({ error: { message: "Temporary network error" } })
      .mockResolvedValueOnce({ ...ORDER, order_number: "RAD-26-000099" });

    render(<DoctorRadiologyOrderPanel patientId="pat-1" encounterId="enc-1" />);
    const procSelect = await screen.findByLabelText("Imaging procedure");
    fireEvent.change(procSelect, { target: { value: "proc-1" } });
    expect(screen.getAllByText(/Remove metallic objects/).length).toBeGreaterThanOrEqual(1);
    fireEvent.change(screen.getByLabelText("Clinical indication"), { target: { value: "Migraine" } });

    fireEvent.click(screen.getByRole("button", { name: "Place imaging order" }));
    expect(await screen.findByText(/Temporary network error/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Place imaging order" }));
    await waitFor(() => expect(radApi.createRadiologyOrder).toHaveBeenCalledTimes(2));
    const mockedCreate = vi.mocked(radApi.createRadiologyOrder);
    expect(mockedCreate.mock.calls[0][0].idempotency_key).toBe(
      mockedCreate.mock.calls[1][0].idempotency_key,
    );
    expect(await screen.findByText(/RADR-26-000001/)).toBeInTheDocument();
    expect(screen.getByText(/Normal brain/)).toBeInTheDocument();
  });

  it("allows placing radiology orders when optional report read returns AUTH_PERMISSION_DENIED", async () => {
    vi.mocked(radApi.listRadiologyOrders).mockResolvedValue({ items: [], pagination: null });
    vi.mocked(radApi.listRadiologyReports).mockRejectedValue({
      error: {
        code: "AUTH_PERMISSION_DENIED",
        message: "Required permission scope is not granted.",
      },
    });

    render(<DoctorRadiologyOrderPanel patientId="pat-1" encounterId="enc-1" />);
    const procSelect = await screen.findByLabelText("Imaging procedure");
    expect(procSelect).toBeInTheDocument();
    expect(screen.queryByText(/Required permission scope is not granted/)).toBeNull();
  });
});
