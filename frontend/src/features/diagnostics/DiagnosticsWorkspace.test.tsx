import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import { DiagnosticsWorkspace } from "./DiagnosticsWorkspace";
import { DoctorLabCriticalResultsPanel } from "./DoctorLabCriticalResultsPanel";
import { DoctorLabOrderPanel } from "./DoctorLabOrderPanel";
import { DoctorLabReportsPanel } from "./DoctorLabReportsPanel";
import * as labApi from "./api";
import type { LabOrder, LabReport, LabResult, LabSample, LabTest } from "./types";

vi.mock("./api", () => ({
  getLabDashboard: vi.fn(),
  listLabTests: vi.fn(),
  listLabTestsPage: vi.fn(),
  createLabTest: vi.fn(),
  updateLabTest: vi.fn(),
  listLabCategories: vi.fn(),
  listLabBillingServices: vi.fn(),
  listLabTestPackages: vi.fn(),
  createLabTestPackage: vi.fn(),
  createLabCategory: vi.fn(),
  listLabOrders: vi.fn(),
  listLabOrdersPage: vi.fn(),
  createLabOrder: vi.fn(),
  cancelLabOrder: vi.fn(),
  listLabSamples: vi.fn(),
  listLabSamplesPage: vi.fn(),
  collectLabSample: vi.fn(),
  receiveLabSample: vi.fn(),
  acceptLabSample: vi.fn(),
  rejectLabSample: vi.fn(),
  recollectLabSample: vi.fn(),
  startLabProcessing: vi.fn(),
  getLabProcessingWorklist: vi.fn(),
  getLabProcessingWorklistPage: vi.fn(),
  listLabResults: vi.fn(),
  listLabResultsPage: vi.fn(),
  createLabResult: vi.fn(),
  updateLabResult: vi.fn(),
  verifyLabResult: vi.fn(),
  approveLabResult: vi.fn(),
  amendLabResult: vi.fn(),
  listLabResultHistory: vi.fn(),
  listLabSampleHistory: vi.fn(),
  listLabReports: vi.fn(),
  listLabReportsPage: vi.fn(),
  approveLabReport: vi.fn(),
  releaseLabReport: vi.fn(),
  correctLabReport: vi.fn(),
  downloadLabReportPdf: vi.fn(),
  downloadLabSampleLabel: vi.fn(),
  listCriticalLabResults: vi.fn(),
  listCriticalLabResultsPage: vi.fn(),
  acknowledgeCriticalLabResult: vi.fn(),
  getLabTurnaround: vi.fn(),
  getLabWorkload: vi.fn(),
}));

const dashboard = {
  total_orders: 14,
  pending_orders: 4,
  samples_awaiting_collection: 3,
  samples_awaiting_processing: 2,
  samples_rejected: 1,
  results_awaiting_verification: 2,
  results_awaiting_approval: 1,
  reports_awaiting_approval: 1,
  released_reports: 8,
  critical_results: 1,
  average_turnaround_minutes: 76.5,
};

const testRow: LabTest = {
  id: "test-1", category: "category-1", category_name: "Haematology", service: "service-1", service_code: "LAB-CBC", service_name: "CBC Billing", tariff_options: [{ payer_category: "SELF_PAY", unit_price: "350.00" }],
  test_code: "CBC", test_name: "Complete Blood Count", description: "", sample_type: "EDTA blood",
  container_requirement: "EDTA tube", preparation_instructions: "", processing_instructions: "", unit: "g/L",
  result_type: "numeric", result_options: [], reference_range: {}, is_critical_capable: false, turnaround_minutes: 90, samples_required: 1, is_active: true,
};

const resultRow: LabResult = {
  id: "result-1", order_item: "item-1", sample: "sample-1", order_number: "LAB-001", encounter_id: "encounter-1", test_name: "CBC", patient_uhid: "NC-001",
  result_value: "14", numeric_value: "14", unit: "g/L", reference_range_snapshot: {}, abnormal_flag: "normal", is_critical: false,
  status: "submitted" as const, entered_by: "tech-1", updated_by: null, verified_by: null, verified_at: null,
  entered_at: "2026-12-10T10:00:00Z", processing_notes: "", result_version: 1,
};

beforeEach(() => vi.clearAllMocks());

describe("DiagnosticsWorkspace", () => {
  it("renders live dashboard counts from the API", async () => {
    vi.mocked(labApi.getLabDashboard).mockResolvedValue(dashboard);
    render(<DiagnosticsWorkspace activeTab="Overview" roleCode="R-07" language="en" />);
    expect(await screen.findByText("14")).toBeInTheDocument();
    expect(screen.getByText("Total orders")).toBeInTheDocument();
    expect(screen.getByText("Average turnaround (min)")).toBeInTheDocument();
  });

  it("shows a useful error when dashboard loading fails", async () => {
    vi.mocked(labApi.getLabDashboard).mockRejectedValue(new Error("API unavailable"));
    render(<DiagnosticsWorkspace activeTab="Overview" roleCode="R-07" language="en" />);
    expect(await screen.findByText("API unavailable")).toBeInTheDocument();
  });

  it("does not expose verification controls to a laboratory technician", async () => {
    vi.mocked(labApi.listLabResultsPage).mockResolvedValue({ items: [resultRow], pagination: null });
    render(<DiagnosticsWorkspace activeTab="Verification" roleCode="R-07" language="en" />);
    expect(await screen.findByText("CBC")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Verify" })).not.toBeInTheDocument();
  });

  it("shows verification controls to the laboratory approver", async () => {
    vi.mocked(labApi.listLabResultsPage).mockResolvedValue({ items: [resultRow], pagination: null });
    render(<DiagnosticsWorkspace activeTab="Verification" roleCode="R-08" language="en" />);
    expect(await screen.findByRole("button", { name: "Verify" })).toBeInTheDocument();
  });

  it("renders the configured test catalogue for R-07 without requesting R-08 billing services", async () => {
    vi.mocked(labApi.listLabTestsPage).mockResolvedValue({ items: [testRow], pagination: null });
    vi.mocked(labApi.listLabCategories).mockResolvedValue([{ id: "category-1", code: "HAEM", name: "Haematology", description: "", is_active: true }]);
    vi.mocked(labApi.listLabTestPackages).mockResolvedValue([]);
    render(<DiagnosticsWorkspace activeTab="Test Catalog" roleCode="R-07" language="en" />);
    expect(await screen.findByText("Complete Blood Count")).toBeInTheDocument();
    expect(screen.getByText("CBC")).toBeInTheDocument();
    expect(labApi.listLabBillingServices).not.toHaveBeenCalled();
  });

  it("loads billing services on Test Catalog for R-08 approver and reads critical results read-only for R-07", async () => {
    vi.mocked(labApi.listLabTestsPage).mockResolvedValue({ items: [testRow], pagination: null });
    vi.mocked(labApi.listLabCategories).mockResolvedValue([{ id: "category-1", code: "HAEM", name: "Haematology", description: "", is_active: true }]);
    vi.mocked(labApi.listLabBillingServices).mockResolvedValue([{ id: "service-1", service_code: "LAB-CBC", name: "CBC Billing", tax_code: "", tariff_options: [{ payer_category: "SELF_PAY", unit_price: "350.00" }] }]);
    vi.mocked(labApi.listLabTestPackages).mockResolvedValue([]);
    const catalogView = render(<DiagnosticsWorkspace activeTab="Test Catalog" roleCode="R-08" language="en" />);
    expect(await screen.findByText("Complete Blood Count")).toBeInTheDocument();
    expect(labApi.listLabBillingServices).toHaveBeenCalledTimes(1);
    catalogView.unmount();

    vi.mocked(labApi.listCriticalLabResultsPage).mockResolvedValue({
      items: [{ ...resultRow, is_critical: true, result_value: "35", numeric_value: "35" }],
      pagination: null,
    });
    render(<DiagnosticsWorkspace activeTab="Critical Results" roleCode="R-07" language="en" />);
    expect(await screen.findByText("Awaiting clinician acknowledgement")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /acknowledge|approve|verify/i })).not.toBeInTheDocument();
  });
});

describe("DoctorLabOrderPanel", () => {
  it("loads available tests and submits an encounter-linked order", async () => {
    vi.mocked(labApi.listLabTests).mockResolvedValue([testRow]);
    vi.mocked(labApi.listLabTestPackages).mockResolvedValue([]);
    vi.mocked(labApi.listLabOrders).mockResolvedValue([]);
    vi.mocked(labApi.createLabOrder).mockResolvedValue({
      id: "order-1", order_number: "LAB-20261210-001", patient: "patient-1", patient_uhid: "NC-001", patient_name: "Test Patient",
      encounter: "encounter-1", ordered_by: "doctor-1", ordering_clinician: "Doctor", ordering_department: "dept-1",
      lab_department: "lab-dept", lab_department_name: "Laboratory", priority: "routine", status: "ordered", ordered_at: "2026-12-10T10:00:00Z", clinical_notes: "", items: [],
    });
    render(<DoctorLabOrderPanel patientId="patient-1" encounterId="encounter-1" orderingDepartmentId="dept-1" language="en" />);
    fireEvent.click(await screen.findByLabelText(/Complete Blood Count/));
    fireEvent.click(screen.getByRole("button", { name: "Place laboratory order" }));
    await waitFor(() => expect(labApi.createLabOrder).toHaveBeenCalledWith(expect.objectContaining({
      patient_id: "patient-1", encounter_id: "encounter-1", ordering_department_id: "dept-1", test_ids: ["test-1"],
    }), expect.any(String)));
    expect(await screen.findByText(/Laboratory order created/)).toBeInTheDocument();
  });

  it("displays existing encounter orders and supports guarded order cancellation", async () => {
    const existingOrder: LabOrder = {
      id: "order-2", order_number: "LAB-20261210-002", patient: "patient-1", patient_uhid: "NC-001", patient_name: "Test Patient",
      encounter: "encounter-1", ordered_by: "doctor-1", ordering_clinician: "Doctor", ordering_department: "dept-1",
      lab_department: "lab-dept", lab_department_name: "Laboratory", priority: "urgent", status: "ordered", ordered_at: "2026-12-10T10:00:00Z", clinical_notes: "",
      items: [{ id: "item-1", test_id: "test-1", sequence: 1, test_code_snapshot: "CBC", test_name_snapshot: "Complete Blood Count", sample_type_snapshot: "EDTA blood", status: "ordered", assigned_technician: null, processing_started_at: null }],
    };
    vi.mocked(labApi.listLabTests).mockResolvedValue([testRow]);
    vi.mocked(labApi.listLabTestPackages).mockResolvedValue([]);
    vi.mocked(labApi.listLabOrders).mockResolvedValue([existingOrder]);
    vi.mocked(labApi.cancelLabOrder).mockResolvedValue({ ...existingOrder, status: "cancelled" });

    render(<DoctorLabOrderPanel patientId="patient-1" encounterId="encounter-1" orderingDepartmentId="dept-1" language="en" />);
    expect(await screen.findByText("LAB-20261210-002")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel order" }));
    fireEvent.change(screen.getByLabelText(/Cancellation reason/), { target: { value: "Ordered in error" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm cancel" }));
    await waitFor(() => expect(labApi.cancelLabOrder).toHaveBeenCalledWith("order-2", "Ordered in error"));
    expect(await screen.findByText(/Laboratory order cancelled/)).toBeInTheDocument();
  });
});

describe("DiagnosticsWorkspace & Doctor Lab Workflows", () => {
  it("supports accessible sample collection, rejection, and draft result editing modals", async () => {
    const sampleRow: LabSample = {
      id: "sample-1", order_item: "item-1", order_number: "LAB-001", patient_uhid: "NC-001", test_name: "CBC",
      assigned_technician_id: null, assigned_technician_name: null, processing_started_at: null,
      result_type: "numeric", result_options: [], unit: "g/L", sample_number: "SMP-001", barcode: "SMP-001",
      specimen_type: "EDTA blood", container_requirement: "EDTA tube", status: "pending_collection",
      collected_at: null, collected_by: null, collected_by_name: null, received_at: null, received_by: null,
      accepted_at: null, accepted_by: null, rejected_at: null, rejected_by: null, rejection_reason: "",
      collection_notes: "", recollects_sample: null,
    };
    vi.mocked(labApi.listLabSamplesPage).mockResolvedValue({ items: [sampleRow], pagination: null });
    vi.mocked(labApi.collectLabSample).mockResolvedValue({ ...sampleRow, status: "collected" });

    const { unmount } = render(<DiagnosticsWorkspace activeTab="Samples" roleCode="R-07" language="en" />);
    fireEvent.click(await screen.findByRole("button", { name: "Collect" }));
    expect(screen.getByRole("dialog", { name: "Collect" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm collection" }));
    await waitFor(() => expect(labApi.collectLabSample).toHaveBeenCalledWith("sample-1", "NC-001", "LAB-001", ""));
    unmount();

    // Technician edits returned draft result
    vi.mocked(labApi.listLabResultsPage).mockResolvedValue({
      items: [{ ...resultRow, status: "draft", result_type: "numeric", result_options: [] }],
      pagination: null,
    });
    vi.mocked(labApi.updateLabResult).mockResolvedValue({ ...resultRow, result_value: "15", numeric_value: "15", status: "submitted" });

    render(<DiagnosticsWorkspace activeTab="Results" roleCode="R-07" language="en" />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit result" }));
    const editDialog = screen.getByRole("dialog", { name: "Edit result" });
    fireEvent.change(within(editDialog).getByLabelText(/Result value/i), { target: { value: "15" } });
    fireEvent.change(within(editDialog).getByLabelText(/Numeric value/i), { target: { value: "15" } });
    fireEvent.click(within(editDialog).getByRole("button", { name: "Save & resubmit result" }));
    await waitFor(() => expect(labApi.updateLabResult).toHaveBeenCalledWith("result-1", {
      result_value: "15",
      numeric_value: "15",
      unit: "g/L",
      processing_notes: "",
    }));
  });

  it("renders turnaround/workload reporting for approvers and persists critical result acknowledgement", async () => {
    const releasedReport: LabReport = {
      id: "report-1", report_number: "LR-20261210-001", order: "order-1", encounter_id: "encounter-1",
      order_number: "LAB-001", patient_uhid: "NC-001", status: "released", current_version: 1,
      current_version_detail: {
        id: "ver-1", version: 1, status: "released",
        snapshot: { results: [{ result_id: "r-1", test_name: "CBC", result_value: "14", unit: "g/L", is_critical: false }] },
        correction_reason: "", created_at: "2026-12-10T10:00:00Z", approved_at: "2026-12-10T10:30:00Z", released_at: "2026-12-10T11:00:00Z",
      },
      versions: [], approved_at: "2026-12-10T10:30:00Z", released_at: "2026-12-10T11:00:00Z", created_at: "2026-12-10T10:00:00Z",
    };
    vi.mocked(labApi.listLabReportsPage).mockResolvedValue({ items: [releasedReport], pagination: null });
    vi.mocked(labApi.getLabTurnaround).mockResolvedValue([{ report_number: "LR-20261210-001", order_number: "LAB-001", released_at: "2026-12-10T11:00:00Z", turnaround_minutes: 60 }]);
    vi.mocked(labApi.getLabWorkload).mockResolvedValue([{ assigned_technician_id: "t-1", assigned_technician__first_name: "Lab", assigned_technician__last_name: "Tech", total_items: 3, pending_items: 1, completed_items: 2 }]);

    const { unmount } = render(<DiagnosticsWorkspace activeTab="Reports" roleCode="R-08" language="en" />);
    expect(await screen.findByText("Turnaround & Workload Reporting")).toBeInTheDocument();
    expect(screen.getByText("60")).toBeInTheDocument();
    unmount();

    // DoctorLabReportsPanel renders results inside report
    vi.mocked(labApi.listLabReports).mockResolvedValue([releasedReport]);
    const reportsMount = render(<DoctorLabReportsPanel encounterId="encounter-1" language="en" />);
    expect(await screen.findByText("LR-20261210-001")).toBeInTheDocument();
    expect(screen.getByText(/14 g\/L/)).toBeInTheDocument();
    reportsMount.unmount();

    // DoctorLabCriticalResultsPanel honors persisted backend acknowledgement
    vi.mocked(labApi.listCriticalLabResults).mockResolvedValue([
      { ...resultRow, is_critical: true, abnormal_flag: "critical", is_acknowledged: true, acknowledged_at: "2026-12-10T12:00:00Z", acknowledged_by_name: "Dr. Rao" },
    ]);
    render(<DoctorLabCriticalResultsPanel encounterId="encounter-1" language="en" />);
    expect(await screen.findByRole("button", { name: "Acknowledged" })).toBeDisabled();
    expect(screen.getByText(/Dr. Rao/)).toBeInTheDocument();
  });
});
