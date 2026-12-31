import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { findPortalBySlug } from "@/features/iam/portals";
import * as apiClient from "@/lib/api/client";
import { ModuleDashboard, ModuleDirectory } from "./ModuleDashboards";
import { MODULE_BY_CODE } from "./moduleRegistry";

vi.mock("@/features/telemedicine/TelemedicineWorkspace", () => ({
  TelemedicineWorkspace: ({
    roleCode,
    effectivePermissions,
  }: {
    roleCode: string;
    effectivePermissions: readonly { module_code: string; action: string }[];
  }) => (
    <div
      data-testid="doctor-telemedicine-workspace"
      data-permission-count={effectivePermissions.length}
    >
      {roleCode}
    </div>
  ),
}));

const emergency = findPortalBySlug("emergency")!;
const emergencyModule = MODULE_BY_CODE.get("ER")!;
const doctor = findPortalBySlug("doctor")!;
const reception = findPortalBySlug("reception")!;
const telemedicineModule = MODULE_BY_CODE.get("TEL")!;
const medicalRecordsPortal = findPortalBySlug("medical-records")!;
const medicalRecordsModule = MODULE_BY_CODE.get("MRD")!;
const insurancePortal = findPortalBySlug("insurance")!;
const governmentModule = MODULE_BY_CODE.get("GOV")!;
const inpatientPortal = findPortalBySlug("ipd")!;
const inpatientModule = MODULE_BY_CODE.get("IPD")!;
const bedsModule = MODULE_BY_CODE.get("BED")!;
const qualityPortal = findPortalBySlug("quality")!;
const qualityModule = MODULE_BY_CODE.get("QLT")!;
const supplyChainPortal = findPortalBySlug("supply-chain")!;
const inventoryModule = MODULE_BY_CODE.get("INV")!;
const maternityPortal = findPortalBySlug("maternity")!;
const maternityModule = MODULE_BY_CODE.get("MAT")!;
const operationTheatrePortal = findPortalBySlug("operation-theatre")!;
const operationTheatreModule = MODULE_BY_CODE.get("OT")!;

describe("module dashboard access", () => {
  afterEach(() => vi.restoreAllMocks());

  it("renders the dedicated workspace on the authorized Doctor TEL route", () => {
    render(
      <ModuleDashboard
        module={telemedicineModule}
        portal={doctor}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-TEL", resource_code: "session", action: "view", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );

    expect(screen.getByTestId("doctor-telemedicine-workspace")).toHaveTextContent("R-03");
  });

  it("keeps the dedicated TEL workspace unavailable to non-Doctor roles", () => {
    render(
      <ModuleDashboard
        module={telemedicineModule}
        portal={doctor}
        roleCode="R-05"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-TEL", resource_code: "session", action: "view", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );

    expect(screen.queryByTestId("doctor-telemedicine-workspace")).not.toBeInTheDocument();
    expect(screen.getByText("Doctor Telemedicine access is restricted.")).toBeInTheDocument();
  });

  it("uses the canonical API for the ER workspace instead of local demo rows", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockResolvedValue({
      data: [],
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    });
    render(
      <ModuleDashboard
        module={emergencyModule}
        portal={emergency}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[{ module_code: "FR-ER", resource_code: "visit", action: "view", scope_type: "hospital" }]}
        onNavigatePath={() => {}}
      />,
    );
    expect(await screen.findByRole("heading", { name: "Emergency visits" })).toBeInTheDocument();
    expect(apiRequest).toHaveBeenCalledWith("/emergency/visits/?page_size=50&page=1");
    expect(screen.getByText(/does not replace them with demo rows/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Submit to live API" })).not.toBeInTheDocument();
  });

  it("submits an ER visit through the live API only when its effective create permission exists", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/patients/?page_size=100"
        ? [{ id: "patient-uuid", uhid: "UHID-DEMO-1001", full_name: "Demo Patient" }]
        : { visit_number: "ER-DEMO-001" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={emergencyModule}
        portal={emergency}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-ER", resource_code: "visit", action: "view", scope_type: "hospital" },
          { module_code: "FR-ER", resource_code: "visit", action: "create", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    await screen.findByRole("option", { name: /UHID-DEMO-1001/ });
    fireEvent.change(screen.getByLabelText(/Patient ID/), { target: { value: "patient-uuid" } });
    fireEvent.change(screen.getByLabelText(/Presenting complaint/), { target: { value: "Chest discomfort" } });
    fireEvent.click(screen.getByRole("button", { name: "Submit to live API" }));
    await screen.findByText("Saved successfully (ER-DEMO-001).");
    await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/emergency/visits/", {
      method: "POST",
      body: JSON.stringify({ patient_id: "patient-uuid", chief_complaint: "Chest discomfort" }),
    }));
  });

  it("records emergency triage with the required idempotency header after explicit confirmation", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path.startsWith("/emergency/visits/?") ? [{ id: "visit-uuid", visit_number: "ER-001", status: "active" }] : { id: "triage-uuid" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={emergencyModule}
        portal={emergency}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-ER", resource_code: "visit", action: "view", scope_type: "hospital" },
          { module_code: "FR-ER", resource_code: "triage", action: "create", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    await screen.findByText("ER-001");
    fireEvent.click(screen.getByRole("button", { name: "Record triage" }));
    fireEvent.change(screen.getByLabelText("Triage category *"), { target: { value: "red" } });
    fireEvent.change(screen.getByLabelText("Pulse (bpm)"), { target: { value: "110" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Record triage" }));
    await screen.findByText("Record triage completed (triage-uuid).");
    await waitFor(() => {
      const call = apiRequest.mock.calls.find(([path]) => path === "/emergency/visits/visit-uuid/triage/");
      expect(call?.[1]).toMatchObject({
        method: "POST",
        body: JSON.stringify({ triage_category: "red", pulse_bpm: 110 }),
      });
      expect(new Headers(call?.[1]?.headers).get("Idempotency-Key")).toBeTruthy();
    });
  });

  it("records clinician assessment to the canonical ER assessment endpoint", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path.startsWith("/emergency/visits/?") ? [{ id: "visit-uuid", visit_number: "ER-002", status: "under_observation" }] : { id: "assessment-uuid" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(<ModuleDashboard module={emergencyModule} portal={emergency} roleCode="R-03" departmentId={null} language="en" grants={[]} effectivePermissions={[
      { module_code: "FR-ER", resource_code: "visit", action: "view", scope_type: "hospital" },
      { module_code: "FR-ER", resource_code: "assessment", action: "create", scope_type: "hospital" },
    ]} onNavigatePath={() => {}} />);
    await screen.findByText("ER-002");
    fireEvent.click(screen.getByRole("button", { name: "Record clinical assessment" }));
    fireEvent.change(screen.getByLabelText("Assessment *"), { target: { value: "Airway patent; clinician assessment recorded." } });
    fireEvent.change(screen.getByLabelText("Treatment given"), { target: { value: "Oxygen by mask" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Record clinical assessment" }));
    await screen.findByText("Record clinical assessment completed (assessment-uuid).");
    expect(apiRequest).toHaveBeenCalledWith("/emergency/visits/visit-uuid/assessments/", {
      method: "POST",
      body: JSON.stringify({ assessment_summary: "Airway patent; clinician assessment recorded.", treatment_given: "Oxygen by mask" }),
    });
  });

  it("reserves a bed through the guarded API with patient identity and idempotency", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/beds/?page_size=50" ? [{ id: "bed-uuid", bed_code: "W1-02", status: "available", version: 1 }]
        : path === "/patients/?page_size=100" ? [{ id: "patient-uuid", uhid: "UHID-DEMO-1001", full_name: "Demo Patient" }]
          : { id: "bed-uuid", allocation_status: "reserved" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(<ModuleDashboard module={bedsModule} portal={inpatientPortal} roleCode="R-04" departmentId={null} language="en" grants={[]} effectivePermissions={[
      { module_code: "FR-BED", resource_code: "bed", action: "view", scope_type: "hospital" },
      { module_code: "FR-BED", resource_code: "bed", action: "allocate", scope_type: "hospital" },
    ]} onNavigatePath={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Beds" }));
    await screen.findByText("W1-02");
    fireEvent.click(screen.getByRole("button", { name: "Reserve for patient" }));
    await screen.findByRole("option", { name: /UHID-DEMO-1001/ });
    fireEvent.change(screen.getByLabelText("Patient UUID *"), { target: { value: "patient-uuid" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Reserve for patient" }));
    await screen.findByText("Reserve for patient completed (bed-uuid).");
    const call = apiRequest.mock.calls.find(([path]) => path === "/beds/bed-uuid/reserve/");
    expect(call?.[1]).toMatchObject({ method: "POST", body: JSON.stringify({ patient_id: "patient-uuid" }) });
    expect(new Headers(call?.[1]?.headers).get("Idempotency-Key")).toBeTruthy();
  });

  it("transfers an inpatient only through the clean-bed transfer endpoint", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/ipd/admissions/?page_size=50" ? [{ id: "admission-uuid", admission_number: "IPD-002", admission_status: "admitted", bed_code: "W1-01" }]
        : path === "/beds/?page_size=100" ? [{ id: "bed-2", bed_code: "W1-02", status: "available" }]
          : { id: "admission-uuid", current_bed_id: "bed-2" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(<ModuleDashboard module={inpatientModule} portal={inpatientPortal} roleCode="R-04" departmentId={null} language="en" grants={[]} effectivePermissions={[
      { module_code: "FR-IPD", resource_code: "admission", action: "view", scope_type: "hospital" },
      { module_code: "FR-IPD", resource_code: "bed_transfer", action: "create", scope_type: "hospital" },
    ]} onNavigatePath={() => {}} />);
    await screen.findByText("IPD-002");
    fireEvent.click(screen.getByRole("button", { name: "Transfer to clean bed" }));
    await screen.findByRole("option", { name: /W1-02/ });
    fireEvent.change(screen.getByLabelText("Destination bed UUID *"), { target: { value: "bed-2" } });
    fireEvent.change(screen.getByLabelText("Transfer reason *"), { target: { value: "Higher observation level" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Transfer to clean bed" }));
    await screen.findByText("Transfer to clean bed completed (admission-uuid).");
    const call = apiRequest.mock.calls.find(([path]) => path === "/ipd/admissions/admission-uuid/transfer-bed/");
    expect(call?.[1]).toMatchObject({ method: "POST", body: JSON.stringify({ to_bed_id: "bed-2", reason: "Higher observation level" }) });
    expect(new Headers(call?.[1]?.headers).get("Idempotency-Key")).toBeTruthy();
  });

  it("passes the Doctor TEL permission context into TelemedicineWorkspace", () => {
    render(
      <ModuleDashboard
        module={telemedicineModule}
        portal={doctor}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-TEL", resource_code: "session", action: "view", scope_type: "hospital" },
          { module_code: "FR-TEL", resource_code: "booking", action: "approve", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );

    expect(screen.getByTestId("doctor-telemedicine-workspace")).toHaveTextContent("R-03");
    expect(screen.getByTestId("doctor-telemedicine-workspace")).toHaveAttribute(
      "data-permission-count",
      "2",
    );
  });

  it("renders the canonical TEL workspace on the authorized Reception TEL route", () => {
    render(
      <ModuleDashboard
        module={telemedicineModule}
        portal={reception}
        roleCode="R-05"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-TEL", resource_code: "booking", action: "view", scope_type: "hospital" },
          { module_code: "FR-TEL", resource_code: "booking", action: "create", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );

    expect(screen.getByTestId("doctor-telemedicine-workspace")).toHaveTextContent("R-05");
  });

  it("keeps Reception TEL restricted when FR-TEL view permission or R-05 role is absent", () => {
    const { rerender } = render(
      <ModuleDashboard
        module={telemedicineModule}
        portal={reception}
        roleCode="R-05"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[]}
        onNavigatePath={() => {}}
      />,
    );

    expect(screen.queryByTestId("doctor-telemedicine-workspace")).not.toBeInTheDocument();
    expect(screen.getByText("Module access restricted")).toBeInTheDocument();

    rerender(
      <ModuleDashboard
        module={telemedicineModule}
        portal={reception}
        roleCode="R-04"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-TEL", resource_code: "booking", action: "view", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );

    expect(screen.queryByTestId("doctor-telemedicine-workspace")).not.toBeInTheDocument();
    expect(screen.getByText("Reception Telemedicine access is restricted.")).toBeInTheDocument();
  });

  it("requires both backend decision permissions before showing MRD review actions", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/mrd/requests/?page_size=50" ? [{ id: "request-uuid", request_number: "MRD-001", status: "submitted" }] : [],
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={medicalRecordsModule}
        portal={medicalRecordsPortal}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-MRD", resource_code: "record_index", action: "view", scope_type: "hospital" },
          { module_code: "FR-MRD", resource_code: "record_request", action: "view", scope_type: "hospital" },
          { module_code: "FR-MRD", resource_code: "access_audit", action: "view", scope_type: "hospital" },
          { module_code: "FR-MRD", resource_code: "record_request", action: "approve", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Record requests" }));
    await screen.findByText("MRD-001");
    expect(screen.queryByRole("button", { name: "Decide request" })).not.toBeInTheDocument();
    expect(apiRequest).toHaveBeenCalledWith("/mrd/requests/?page_size=50");
  });

  it("records an MRD decision only after collecting a choice and explicit confirmation", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/mrd/requests/?page_size=50" ? [{ id: "request-uuid", request_number: "MRD-001", status: "submitted" }] : { request_number: "MRD-001" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={medicalRecordsModule}
        portal={medicalRecordsPortal}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-MRD", resource_code: "record_index", action: "view", scope_type: "hospital" },
          { module_code: "FR-MRD", resource_code: "record_request", action: "view", scope_type: "hospital" },
          { module_code: "FR-MRD", resource_code: "access_audit", action: "view", scope_type: "hospital" },
          { module_code: "FR-MRD", resource_code: "record_request", action: "approve", scope_type: "hospital" },
          { module_code: "FR-MRD", resource_code: "record_request", action: "reject", scope_type: "hospital" },
          { module_code: "FR-MRD", resource_code: "record_request", action: "release", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Record requests" }));
    await screen.findByText("MRD-001");
    fireEvent.click(screen.getByRole("button", { name: "Decide request" }));
    fireEvent.change(screen.getByLabelText("Decision *"), { target: { value: "approve" } });
    fireEvent.click(screen.getByLabelText("Requester identity verified"));
    fireEvent.change(screen.getByLabelText("Decision notes"), { target: { value: "Verified against signed authority." } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Decide request" }));
    await screen.findByText("Decide request completed (MRD-001).");
    await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/mrd/requests/request-uuid/decide/", {
      method: "POST",
      body: JSON.stringify({ decision: "approve", identity_verified: true, decision_notes: "Verified against signed authority." }),
    }));
  });

  it("records a permission-gated government authorization decision through its canonical API", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path.startsWith("/government-schemes/authorizations/?") ? [{ id: "authorization-uuid", authorization_number: "GOV-001", status: "submitted" }] : { authorization_number: "GOV-001" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={governmentModule}
        portal={insurancePortal}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-GOV", resource_code: "scheme_rule", action: "view", scope_type: "hospital" },
          { module_code: "FR-GOV", resource_code: "beneficiary", action: "view", scope_type: "hospital" },
          { module_code: "FR-GOV", resource_code: "authorization", action: "view", scope_type: "hospital" },
          { module_code: "FR-GOV", resource_code: "authorization", action: "approve", scope_type: "hospital" },
          { module_code: "FR-GOV", resource_code: "claim", action: "view", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Authorization requests and local decisions" }));
    fireEvent.click(screen.getByRole("button", { name: "Filter authorizations" }));
    await screen.findByText("GOV-001");
    fireEvent.click(screen.getByRole("button", { name: "Record local decision" }));
    fireEvent.change(screen.getByLabelText("Local decision *"), { target: { value: "partially_approved" } });
    fireEvent.change(screen.getByLabelText("Amount supported by approved package"), { target: { value: "1234.56" } });
    fireEvent.change(screen.getByLabelText("Decision notes"), { target: { value: "Approved within policy." } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Record local decision" }));
    await screen.findByText("Record local decision completed (GOV-001).");
    await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/government-schemes/authorizations/authorization-uuid/decide/", {
      method: "POST",
      body: JSON.stringify({ decision: "partially_approved", approved_amount: 1234.56, decision_notes: "Approved within policy." }),
    }));
  });

  it("finalizes IPD discharge through the release API with a stable idempotency key", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/ipd/admissions/?page_size=50" ? [{ id: "admission-uuid", admission_number: "IPD-001", admission_status: "discharge_initiated" }] : { admission_number: "IPD-001" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={inpatientModule}
        portal={inpatientPortal}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-IPD", resource_code: "admission", action: "view", scope_type: "hospital" },
          { module_code: "FR-IPD", resource_code: "admission", action: "release", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    await screen.findByText("IPD-001");
    fireEvent.click(screen.getByRole("button", { name: "Complete discharge" }));
    fireEvent.change(screen.getByLabelText("Discharge type *"), { target: { value: "routine" } });
    fireEvent.change(screen.getByLabelText("Final diagnosis *"), { target: { value: "Community acquired pneumonia" } });
    fireEvent.change(screen.getByLabelText("Hospital course *"), { target: { value: "Completed five days of inpatient antibiotic therapy." } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Complete discharge" }));
    await screen.findByText("Complete discharge completed (IPD-001).");
    await waitFor(() => {
      const call = apiRequest.mock.calls.find(([path]) => path === "/ipd/admissions/admission-uuid/discharge/");
      expect(call?.[1]).toMatchObject({
        method: "POST",
        body: JSON.stringify({ discharge_type: "routine", final_diagnosis: "Community acquired pneumonia", hospital_course: "Completed five days of inpatient antibiotic therapy." }),
      });
      expect(new Headers(call?.[1]?.headers).get("Idempotency-Key")).toBeTruthy();
    });
  });

  it("transitions bed cleaning status using the displayed version and an idempotency key", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/beds/?page_size=50" ? [{ id: "bed-uuid", bed_code: "W1-01", status: "cleaning_required", version: 4 }] : { id: "bed-uuid", status: "available", version: 5 },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={bedsModule}
        portal={inpatientPortal}
        roleCode="R-04"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-BED", resource_code: "bed", action: "view", scope_type: "hospital" },
          { module_code: "FR-BED", resource_code: "bed", action: "update", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Beds" }));
    await screen.findByText("W1-01");
    fireEvent.click(screen.getByRole("button", { name: "Transition bed status" }));
    expect(screen.getByLabelText("Current record version *")).toHaveValue(4);
    fireEvent.change(screen.getByLabelText("Transition *"), { target: { value: "complete_cleaning" } });
    fireEvent.change(screen.getByLabelText("Reason / audit note"), { target: { value: "Terminal cleaning completed and checked." } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Transition bed status" }));
    await screen.findByText("Transition bed status completed (bed-uuid).");
    await waitFor(() => {
      const call = apiRequest.mock.calls.find(([path]) => path === "/beds/bed-uuid/status/");
      expect(call?.[1]).toMatchObject({
        method: "POST",
        body: JSON.stringify({ action: "complete_cleaning", reason: "Terminal cleaning completed and checked.", expected_version: 4 }),
      });
      expect(new Headers(call?.[1]?.headers).get("Idempotency-Key")).toBeTruthy();
    });
  });

  it("records a quality incident investigation only with both review grants", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/quality/incidents/?page_size=50" ? [{ id: "incident-uuid", incident_number: "QLT-001", status: "under_review" }] : { id: "incident-uuid" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    const basePermissions = [
      { module_code: "FR-QLT", resource_code: "incident", action: "view", scope_type: "hospital" },
      { module_code: "FR-QLT", resource_code: "incident", action: "update", scope_type: "hospital" },
    ];
    const view = (permissions: typeof basePermissions) => render(
      <ModuleDashboard
        module={qualityModule}
        portal={qualityPortal}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={permissions}
        onNavigatePath={() => {}}
      />,
    );
    const first = view(basePermissions);
    await screen.findByText("QLT-001");
    expect(screen.queryByRole("button", { name: "Record investigation" })).not.toBeInTheDocument();
    first.unmount();

    view([...basePermissions, { module_code: "FR-QLT", resource_code: "incident", action: "approve", scope_type: "hospital" }]);
    await screen.findByText("QLT-001");
    fireEvent.click(screen.getByRole("button", { name: "Record investigation" }));
    fireEvent.change(screen.getByLabelText("Root-cause analysis *"), { target: { value: "Medication reconciliation omission." } });
    fireEvent.change(screen.getByLabelText("Investigation findings *"), { target: { value: "Discharge list did not include the home medicine." } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Record investigation" }));
    await screen.findByText("Record investigation completed (incident-uuid).");
    await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/quality/incidents/incident-uuid/investigate/", {
      method: "POST",
      body: JSON.stringify({ root_cause_analysis: "Medication reconciliation omission.", investigation_findings: "Discharge list did not include the home medicine." }),
    }));
  });

  it("issues stock against a requisition only with both stock and approval grants", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path.startsWith("/inventory/requests/?page_size=50") ? [{ id: "request-uuid", request_number: "INV-001", status: "submitted", store_id: "store-uuid", requesting_department_id: "dept-uuid", inventory_item_id: "item-uuid", requested_quantity: "2.500", issued_quantity: "0" }]
        : path === "/inventory/stores/?page_size=100" ? [{ id: "store-uuid", store_code: "STORE-1", name: "Main Store" }]
          : path === "/inventory/items/?page_size=100" ? [{ id: "item-uuid", item_code: "ITEM-1", name: "Demo item" }]
            : path.startsWith("/admin/departments/") ? [{ id: "dept-uuid", name: "Demo department" }]
            : { id: "movement-uuid" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={inventoryModule}
        portal={supplyChainPortal}
        roleCode="R-13"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-INV", resource_code: "issue_request", action: "view", scope_type: "hospital" },
          { module_code: "FR-INV", resource_code: "stock", action: "update", scope_type: "hospital" },
          { module_code: "FR-INV", resource_code: "issue_request", action: "approve", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Department requests" }));
    await screen.findByText("INV-001");
    fireEvent.click(screen.getByRole("button", { name: "Issue stock" }));
    expect(screen.getByRole("heading", { name: "Issue requested stock" })).toBeInTheDocument();
    expect(screen.getByLabelText("Quantity to issue *")).toHaveValue(2.5);
    fireEvent.change(screen.getByLabelText("Issue notes"), { target: { value: "Issued against approved request." } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Issue requested stock" }));
    await screen.findByText("Issue requested stock completed (movement-uuid).");
    await waitFor(() => {
      const call = apiRequest.mock.calls.find(([path]) => path === "/inventory/issues/");
      expect(call?.[1]).toMatchObject({
        method: "POST",
        body: JSON.stringify({ issue_request_id: "request-uuid", store_id: "store-uuid", inventory_item_id: "item-uuid", quantity: 2.5, reason: "Issued against approved request." }),
      });
      expect(new Headers(call?.[1]?.headers).get("Idempotency-Key")).toBeTruthy();
    });
  });

  it("records clinician-confirmed maternity delivery details with both labour grants", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/maternity/episodes/?page_size=50" ? [{ id: "episode-uuid", episode_number: "MAT-001", status: "in_labour" }] : { id: "delivery-uuid" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={maternityModule}
        portal={maternityPortal}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-MAT", resource_code: "admission", action: "view", scope_type: "hospital" },
          { module_code: "FR-MAT", resource_code: "labour", action: "create", scope_type: "hospital" },
          { module_code: "FR-MAT", resource_code: "labour", action: "update", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    await screen.findByText("MAT-001");
    fireEvent.click(screen.getByRole("button", { name: "Record delivery outcome" }));
    fireEvent.change(screen.getByLabelText("Labour onset *"), { target: { value: "spontaneous" } });
    fireEvent.change(screen.getByLabelText("Delivery mode *"), { target: { value: "normal_vaginal" } });
    fireEvent.change(screen.getByLabelText("Delivery completed at *"), { target: { value: "2026-12-14T14:30" } });
    fireEvent.change(screen.getByLabelText("Maternal outcome *"), { target: { value: "stable" } });
    fireEvent.change(screen.getByLabelText("Estimated blood loss (mL)"), { target: { value: "350" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Record delivery outcome" }));
    await screen.findByText("Record delivery outcome completed (delivery-uuid).");
    await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/maternity/episodes/episode-uuid/labour-delivery/", {
      method: "POST",
      body: JSON.stringify({ labour_onset_type: "spontaneous", delivery_mode: "normal_vaginal", delivery_completed_at: "2026-12-14T14:30", maternal_outcome: "stable", estimated_blood_loss_ml: 350, placenta_delivered_complete: false }),
    }));
  });

  it("verifies existing patient consent for a scheduled surgery through the OT API", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/ot/surgeries/?page_size=50" ? [{ id: "surgery-uuid", surgery_number: "OT-001", procedure_name: "Demo procedure", status: "scheduled" }] : { id: "surgery-uuid" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={operationTheatreModule}
        portal={operationTheatrePortal}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-OT", resource_code: "surgery", action: "view", scope_type: "hospital" },
          { module_code: "FR-OT", resource_code: "consent", action: "approve", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    await screen.findByText("OT-001");
    fireEvent.click(screen.getByRole("button", { name: "Verify surgical consent" }));
    fireEvent.change(screen.getByLabelText("Patient consent ID (UUID) *"), { target: { value: "consent-uuid" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Verify surgical consent" }));
    await screen.findByText("Verify surgical consent completed (surgery-uuid).");
    await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/ot/surgeries/surgery-uuid/verify-consent/", {
      method: "POST",
      body: JSON.stringify({ consent_id: "consent-uuid" }),
    }));
  });

  it("submits CSSD batch verification details through the surgery workflow API", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/ot/surgeries/?page_size=50" ? [{ id: "surgery-uuid", surgery_number: "OT-002", procedure_name: "Demo procedure", status: "scheduled" }] : { id: "validation-uuid" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={operationTheatreModule}
        portal={operationTheatrePortal}
        roleCode="R-04"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-OT", resource_code: "surgery", action: "view", scope_type: "hospital" },
          { module_code: "FR-OT", resource_code: "sterile_batch", action: "approve", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    await screen.findByText("OT-002");
    fireEvent.click(screen.getByRole("button", { name: "Verify CSSD sterile batch" }));
    fireEvent.change(screen.getByLabelText("CSSD batch number *"), { target: { value: "CSSD-2026-009" } });
    fireEvent.change(screen.getByLabelText("Instrument pack code *"), { target: { value: "ORTHO-SET-04" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Verify CSSD sterile batch" }));
    await screen.findByText("Verify CSSD sterile batch completed (validation-uuid).");
    await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/ot/surgeries/surgery-uuid/verify-sterile-batch/", {
      method: "POST",
      body: JSON.stringify({ batch_number: "CSSD-2026-009", instrument_pack_code: "ORTHO-SET-04" }),
    }));
  });

  it("starts surgery with the backend safety gates and an idempotency key", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/ot/surgeries/?page_size=50" ? [{ id: "surgery-uuid", surgery_number: "OT-003", procedure_name: "Demo procedure", status: "preop_ready" }] : { id: "surgery-uuid" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={operationTheatreModule}
        portal={operationTheatrePortal}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-OT", resource_code: "surgery", action: "view", scope_type: "hospital" },
          { module_code: "FR-OT", resource_code: "surgery", action: "update", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    await screen.findByText("OT-003");
    fireEvent.click(screen.getByRole("button", { name: "Start surgery" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm Start surgery" }));
    await screen.findByText("Start surgery completed (surgery-uuid).");
    await waitFor(() => {
      const call = apiRequest.mock.calls.find(([path]) => path === "/ot/surgeries/surgery-uuid/start/");
      expect(call?.[1]?.method).toBe("POST");
      expect(new Headers(call?.[1]?.headers).get("Idempotency-Key")).toBeTruthy();
    });
  });

  it("records anaesthesia details through the protected OT endpoint", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/ot/surgeries/?page_size=50" ? [{ id: "surgery-uuid", surgery_number: "OT-004", procedure_name: "Demo procedure", status: "in_theatre" }] : { id: "anaesthesia-uuid" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={operationTheatreModule}
        portal={operationTheatrePortal}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-OT", resource_code: "surgery", action: "view", scope_type: "hospital" },
          { module_code: "FR-OT", resource_code: "anaesthesia", action: "create", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    await screen.findByText("OT-004");
    fireEvent.click(screen.getByRole("button", { name: "Record anaesthesia" }));
    fireEvent.change(screen.getByLabelText("Anaesthesia type *"), { target: { value: "general" } });
    fireEvent.change(screen.getByLabelText("Monitoring summary *"), { target: { value: "Vitals monitored continuously" } });
    fireEvent.change(screen.getByLabelText("Estimated blood loss (mL)"), { target: { value: "180" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Record anaesthesia" }));
    await screen.findByText("Record anaesthesia completed (anaesthesia-uuid).");
    await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/ot/surgeries/surgery-uuid/anaesthesia/", {
      method: "POST",
      body: JSON.stringify({ anaesthesia_type: "general", monitoring_summary: "Vitals monitored continuously", estimated_blood_loss_ml: 180 }),
    }));
  });

  it("finalizes an operative note through the API handoff to EMR and IPD", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/ot/surgeries/?page_size=50" ? [{ id: "surgery-uuid", surgery_number: "OT-005", procedure_name: "Demo procedure", status: "recovery" }] : { id: "operative-note-uuid" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={operationTheatreModule}
        portal={operationTheatrePortal}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-OT", resource_code: "surgery", action: "view", scope_type: "hospital" },
          { module_code: "FR-OT", resource_code: "operative_note", action: "create", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    await screen.findByText("OT-005");
    fireEvent.click(screen.getByRole("button", { name: "Finalize operative note" }));
    fireEvent.change(screen.getByLabelText("Post-operative diagnosis *"), { target: { value: "Clinical assessment entered by surgeon" } });
    fireEvent.change(screen.getByLabelText("Procedure performed *"), { target: { value: "Procedure details recorded" } });
    fireEvent.change(screen.getByLabelText("Operative findings *"), { target: { value: "Findings documented by surgeon" } });
    fireEvent.change(screen.getByLabelText("Post-operative orders"), { target: { value: "Recovery monitoring" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Finalize operative note" }));
    await screen.findByText("Finalize operative note completed (operative-note-uuid).");
    await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/ot/surgeries/surgery-uuid/operative-note/", {
      method: "POST",
      body: JSON.stringify({ postop_diagnosis: "Clinical assessment entered by surgeon", procedure_performed: "Procedure details recorded", operative_findings: "Findings documented by surgeon", postop_orders: "Recovery monitoring" }),
    }));
  });

  it("completes a procedure into PACU with sign-out backend gate and idempotency", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/ot/surgeries/?page_size=50" ? [{ id: "surgery-uuid", surgery_number: "OT-006", procedure_name: "Demo procedure", status: "in_theatre" }] : { id: "surgery-uuid" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={operationTheatreModule}
        portal={operationTheatrePortal}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-OT", resource_code: "surgery", action: "view", scope_type: "hospital" },
          { module_code: "FR-OT", resource_code: "surgery", action: "update", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    await screen.findByText("OT-006");
    fireEvent.click(screen.getByRole("button", { name: "Complete procedure to PACU" }));
    fireEvent.change(screen.getByLabelText("Handoff notes"), { target: { value: "Counts reconciled; transfer to PACU" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Complete procedure to PACU" }));
    await screen.findByText("Complete procedure to PACU completed (surgery-uuid).");
    await waitFor(() => {
      const call = apiRequest.mock.calls.find(([path]) => path === "/ot/surgeries/surgery-uuid/complete/");
      expect(call?.[1]).toMatchObject({ method: "POST", body: JSON.stringify({ notes: "Counts reconciled; transfer to PACU" }) });
      expect(new Headers(call?.[1]?.headers).get("Idempotency-Key")).toBeTruthy();
    });
  });

  it("records PACU observations through the recovery workflow", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/ot/surgeries/?page_size=50" ? [{ id: "surgery-uuid", surgery_number: "OT-007", procedure_name: "Demo procedure", status: "recovery" }] : { id: "recovery-uuid" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={operationTheatreModule}
        portal={operationTheatrePortal}
        roleCode="R-04"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-OT", resource_code: "surgery", action: "view", scope_type: "hospital" },
          { module_code: "FR-OT", resource_code: "recovery", action: "update", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    await screen.findByText("OT-007");
    fireEvent.click(screen.getByRole("button", { name: "Record PACU recovery" }));
    fireEvent.change(screen.getByLabelText("Aldrete score (0–10)"), { target: { value: "9" } });
    fireEvent.change(screen.getByLabelText("Vital signs snapshot (JSON)"), { target: { value: "{\"pulse_bpm\": 82}" } });
    fireEvent.click(screen.getByLabelText("Bleeding checked"));
    fireEvent.change(screen.getByLabelText("Recovery notes"), { target: { value: "Stable in PACU" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Record PACU recovery" }));
    await screen.findByText("Record PACU recovery completed (recovery-uuid).");
    await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/ot/surgeries/surgery-uuid/recovery/", {
      method: "POST",
      body: JSON.stringify({ aldrete_score: 9, vital_signs_snapshot: { pulse_bpm: 82 }, bleeding_checked: true, recovery_notes: "Stable in PACU" }),
    }));
  });

  it("submits an authorized PACU discharge disposition", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/ot/surgeries/?page_size=50" ? [{ id: "surgery-uuid", surgery_number: "OT-008", procedure_name: "Demo procedure", status: "recovery" }] : { id: "surgery-uuid" },
      meta: { request_id: null, timestamp: "2026-12-14T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={operationTheatreModule}
        portal={operationTheatrePortal}
        roleCode="R-03"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-OT", resource_code: "surgery", action: "view", scope_type: "hospital" },
          { module_code: "FR-OT", resource_code: "recovery", action: "release", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    await screen.findByText("OT-008");
    fireEvent.click(screen.getByRole("button", { name: "Discharge from PACU" }));
    fireEvent.change(screen.getByLabelText("Disposition *"), { target: { value: "ward_return" } });
    fireEvent.change(screen.getByLabelText("Aldrete score (0–10)"), { target: { value: "10" } });
    fireEvent.change(screen.getByLabelText("Discharge notes"), { target: { value: "Cleared for return to ward" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Discharge from PACU" }));
    await screen.findByText("Discharge from PACU completed (surgery-uuid).");
    await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/ot/surgeries/surgery-uuid/recovery/discharge-to-ward/", {
      method: "POST",
      body: JSON.stringify({ disposition: "ward_return", aldrete_score: 10, recovery_notes: "Cleared for return to ward" }),
    }));
  });

  it("uses effective backend view permission for module directory access", () => {
    render(
      <MemoryRouter>
        <ModuleDirectory portal={emergency} effectivePermissions={[{ module_code: "FR-ER", resource_code: "visit", action: "view", scope_type: "hospital" }]} />
      </MemoryRouter>,
    );
    expect(
      screen.getByText("Emergency & Casualty Management"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /open workspace/i }),
    ).toBeEnabled();
  });

  it("renders RUR assisted telemedicine panel when FR-RUR telemedicine_assist permission exists", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockResolvedValue({
      data: [],
      meta: { request_id: null, timestamp: "2026-12-29T00:00:00Z", pagination: null },
      links: null,
    } as never);
    render(
      <ModuleDashboard
        module={MODULE_BY_CODE.get("RUR")!}
        portal={reception}
        roleCode="R-05"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-RUR", resource_code: "camp", action: "view", scope_type: "hospital" },
          { module_code: "FR-RUR", resource_code: "telemedicine_assist", action: "create", scope_type: "department" },
        ]}
        onNavigatePath={() => {}}
      />,
    );
    expect(await screen.findByText("Assisted Telemedicine Intake & Dispatch (RUR to TEL)")).toBeInTheDocument();
  });

  it("enrolls an existing canonical Patient in a rural camp through the authorized idempotent endpoint", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path === "/patients/?page_size=100"
        ? [{ id: "patient-uuid", uhid: "NC-000042", full_name: "Synthetic Patient" }]
        : path.startsWith("/rural/camps/?")
          ? [{ id: "camp-uuid", camp_number: "CAMP-001", title_en: "Village screening", status: "scheduled" }]
          : { id: "registration-uuid", registration_number: "CRG-000001" },
      meta: { request_id: null, timestamp: "2026-12-30T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={MODULE_BY_CODE.get("RUR")!}
        portal={reception}
        roleCode="R-05"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-RUR", resource_code: "camp", action: "view", scope_type: "hospital" },
          { module_code: "FR-RUR", resource_code: "camp", action: "create", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );

    await screen.findByText("CAMP-001");
    fireEvent.click(screen.getByRole("button", { name: "Enroll existing patient" }));
    fireEvent.change(await screen.findByLabelText("Existing Patient *"), { target: { value: "patient-uuid" } });
    fireEvent.change(screen.getByLabelText("Screening complaint"), { target: { value: "Synthetic screening intake" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Enroll existing patient" }));
    await screen.findByText("Enroll existing patient completed (registration-uuid).");

    const call = apiRequest.mock.calls.find(([path]) => path === "/rural/camps/camp-uuid/enroll/");
    expect(call?.[1]).toMatchObject({
      method: "POST",
      body: JSON.stringify({ patient_id: "patient-uuid", chief_complaint: "Synthetic screening intake" }),
    });
    expect(new Headers(call?.[1]?.headers).get("Idempotency-Key")).toBeTruthy();
  });

  it("updates rural referral status only through the permission-gated scoped endpoint", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path.startsWith("/rural/referrals/?")
        ? [{ id: "referral-uuid", referral_number: "RREF-001", patient_name: "Synthetic Patient", status: "pending_arrival" }]
        : { id: "referral-uuid" },
      meta: { request_id: null, timestamp: "2026-12-30T00:00:00Z", pagination: null },
      links: null,
    } as never));
    render(
      <ModuleDashboard
        module={MODULE_BY_CODE.get("RUR")!}
        portal={reception}
        roleCode="R-05"
        departmentId={null}
        language="en"
        grants={[]}
        effectivePermissions={[
          { module_code: "FR-RUR", resource_code: "referral", action: "view", scope_type: "hospital" },
          { module_code: "FR-RUR", resource_code: "referral", action: "update", scope_type: "hospital" },
        ]}
        onNavigatePath={() => {}}
      />,
    );

    await screen.findByText("RREF-001");
    fireEvent.click(screen.getByRole("button", { name: "Update referral status" }));
    fireEvent.change(screen.getByLabelText("Referral status *"), { target: { value: "arrived_checked_in" } });
    fireEvent.change(screen.getByLabelText("Outcome notes"), { target: { value: "Synthetic arrival recorded" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Update referral status" }));
    await screen.findByText("Update referral status completed (referral-uuid).");
    expect(apiRequest).toHaveBeenCalledWith("/rural/referrals/referral-uuid/", {
      method: "PATCH",
      body: JSON.stringify({ status: "arrived_checked_in", outcome_notes: "Synthetic arrival recorded" }),
    });
  });
});
