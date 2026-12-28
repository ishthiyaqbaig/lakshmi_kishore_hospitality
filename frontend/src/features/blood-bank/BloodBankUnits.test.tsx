import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/lib/api/client";
import { BloodBankUnits } from "./BloodBankUnits";
import { BloodBankWorkflowDependencies } from "./BloodBankWorkflowDependencies";
import { getBloodBankDemoWorkflow, isBloodBankDemoWorkflowAvailable } from "./demoWorkflowApi";

vi.mock("@/lib/api/client", () => ({ apiRequest: vi.fn() }));
vi.mock("./demoWorkflowApi", () => ({
  isBloodBankDemoWorkflowAvailable: vi.fn(() => true),
  getBloodBankDemoWorkflow: vi.fn().mockResolvedValue({
    request_reference: "DEMO-REQ-001",
    unit_reference: "DEMO-UNIT-001",
    patient_label: "Synthetic patient",
    component: "Packed red cells",
    quantity: 1,
    unit_blood_group: "O+",
    unit_status: "available",
    steps: [
      { action: "doctor_review", actor: "doctor", complete: false },
      { action: "lab_process", actor: "lab_technician", complete: false },
      { action: "lab_verify", actor: "lab_approver", complete: false },
      { action: "doctor_authorize", actor: "doctor", complete: false },
      { action: "reserve", actor: "blood_bank", complete: false },
      { action: "issue", actor: "blood_bank", complete: false },
      { action: "return", actor: "blood_bank", complete: false },
    ],
    next_action: "doctor_review",
    timeline: [],
  }),
  runBloodBankDemoAction: vi.fn(),
}));

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(isBloodBankDemoWorkflowAvailable).mockReturnValue(true);
  vi.mocked(getBloodBankDemoWorkflow).mockResolvedValue({
    request_reference: "DEMO-REQ-001",
    unit_reference: "DEMO-UNIT-001",
    patient_label: "Synthetic patient",
    component: "Packed red cells",
    quantity: 1,
    unit_blood_group: "O+",
    unit_status: "available",
    steps: [
      { action: "doctor_review", actor: "doctor", complete: false },
      { action: "lab_process", actor: "lab_technician", complete: false },
      { action: "lab_verify", actor: "lab_approver", complete: false },
      { action: "doctor_authorize", actor: "doctor", complete: false },
      { action: "reserve", actor: "blood_bank", complete: false },
      { action: "issue", actor: "blood_bank", complete: false },
      { action: "return", actor: "blood_bank", complete: false },
    ],
    next_action: "doctor_review",
    timeline: [],
  });
});

it("shows unavailable state, never calls /blood-bank/units/, displays API and policy restrictions, and keeps Reserve and Issue disabled in live mode", () => {
  vi.mocked(isBloodBankDemoWorkflowAvailable).mockReturnValue(false);
  render(<BloodBankUnits language="en" />);
  expect(screen.getByText("Unit inventory is unavailable (policy-blocked)")).toBeInTheDocument();
  expect(screen.getByText("No approved live blood-unit inventory API exists yet.")).toBeInTheDocument();
  expect(screen.getByText("Live inventory APIs")).toBeInTheDocument();
  expect(screen.getByText("Inventory custody dependency (FR-INV)")).toBeInTheDocument();
  expect(screen.getByText("Lab screening & crossmatch (FR-LAB)")).toBeInTheDocument();
  expect(screen.getByText("Role & clinical authorization")).toBeInTheDocument();
  expect(apiRequest).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Reserve" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Issue" })).toBeDisabled();
});

it("shows unavailable state when /blood-bank/units/ returns 404 and keeps Reserve and Issue disabled", async () => {
  vi.mocked(apiRequest).mockRejectedValue({ status: 404, error: { code: "NOT_FOUND", message: "Not found" } });
  render(<BloodBankUnits language="en" />);
  expect(await screen.findByText("Unit inventory is unavailable (policy-blocked)")).toBeInTheDocument();
  expect(screen.queryByText("Unable to load demo units.")).toBeNull();
  expect(screen.getByRole("button", { name: "Reserve" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Issue" })).toBeDisabled();
});

it("shows linked demo inventory states and keeps reserve/issue actions disabled in mock mode", async () => {
  vi.mocked(apiRequest).mockResolvedValue({
    data: [
      { unit_reference: "DEMO-UNIT-003", component: "Fresh frozen plasma", blood_group: "B+", status: "reserved", screening_status: "Demo scenario only", request_reference: "DEMO-REQ-002", expires_on: "2027-02-28" },
      { unit_reference: "DEMO-UNIT-004", component: "Packed red cells", blood_group: "O+", status: "available", screening_status: "Not cleared", expires_on: "2027-03-10" },
    ],
    meta: { request_id: null, timestamp: "", pagination: null },
    links: null,
  });

  render(<BloodBankUnits language="en" />);
  expect(await screen.findByText("DEMO-UNIT-003")).toBeInTheDocument();
  expect(screen.getByText("Reserved (demo)")).toBeInTheDocument();
  expect(screen.getByText("DEMO-REQ-002")).toBeInTheDocument();
  const reserveButtons = screen.getAllByRole("button", { name: "Reserve" });
  const issueButtons = screen.getAllByRole("button", { name: "Issue" });
  expect(reserveButtons.length).toBeGreaterThan(0);
  expect(issueButtons.length).toBeGreaterThan(0);
  reserveButtons.forEach((button) => expect(button).toBeDisabled());
  issueButtons.forEach((button) => expect(button).toBeDisabled());
});

it("renders localized simulated approval actions in Hindi", async () => {
  render(<BloodBankWorkflowDependencies language="hi" />);
  expect(await screen.findByText("अनुमोदन प्रक्रिया डेमो")).toBeInTheDocument();
  expect(screen.getByText("डॉक्टर की समीक्षा")).toBeInTheDocument();
});

it("does not invoke demo workflow API when in live mode", () => {
  vi.mocked(isBloodBankDemoWorkflowAvailable).mockReturnValue(false);
  render(<BloodBankWorkflowDependencies language="en" />);
  expect(
    screen.getByText("Scripted demo actions are available only in the mock preview."),
  ).toBeInTheDocument();
  expect(getBloodBankDemoWorkflow).not.toHaveBeenCalled();
});
