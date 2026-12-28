import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BreakGlassPage } from "./BreakGlassPage";

const { apiRequestLiveMock, authContextMock } = vi.hoisted(() => ({
  apiRequestLiveMock: vi.fn(),
  authContextMock: {
    loading: false,
    user: { id: "doctor-1", username: "doctor.test", full_name: "Synthetic Doctor" },
    activeWorkspace: { grant_id: "doctor-grant", slug: "doctor", role_code: "R-03" },
    grants: [{ grant_id: "doctor-grant", workspace_slug: "doctor", workspace_name: "Doctor", portal_index: 3, role_code: "R-03", department_id: null }],
    switchWorkspace: vi.fn(),
  },
}));
vi.mock("@/lib/api/client", () => ({ apiRequestLive: apiRequestLiveMock }));
vi.mock("@/features/iam/authContextHelpers", () => ({
  useAuth: () => authContextMock,
}));

const patientUuid = "11111111-1111-4111-8111-111111111111";
const visitUuid = "22222222-2222-4222-8222-222222222222";

function renderPage(initialEntries = [`/portal/doctor/emergency-access?visit_id=${visitUuid}`]) {
  return render(
    <MemoryRouter initialEntries={initialEntries}>
      <Routes>
        <Route path="/portal/:slug/emergency-access" element={<BreakGlassPage />} />
        <Route path="/login/:slug" element={<div>Login</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("Doctor Break-Glass access UI", () => {
  beforeEach(() => {
    apiRequestLiveMock.mockReset();
    Object.assign(authContextMock, {
      loading: false,
      user: { id: "doctor-1", username: "doctor.test", full_name: "Synthetic Doctor" },
      activeWorkspace: { grant_id: "doctor-grant", slug: "doctor", role_code: "R-03" },
      grants: [{ grant_id: "doctor-grant", workspace_slug: "doctor", workspace_name: "Doctor", portal_index: 3, role_code: "R-03", department_id: null }],
      switchWorkspace: vi.fn(),
    });
    apiRequestLiveMock.mockImplementation((path: string) => {
      if (path.endsWith("/grants/active/")) return Promise.resolve({ data: [] });
      if (path.endsWith("/policies/active/")) return Promise.resolve({ data: null });
      if (path.endsWith("/grants/mine/")) return Promise.resolve({ data: [] });
      if (path === `/emergency/visits/${visitUuid}/`) return Promise.resolve({ data: {
        id: visitUuid, visit_number: "ER-SYN-1", patient_id: patientUuid, patient_name: "Synthetic Patient", patient_uhid: "UH-SYN-1", identity_status: "verified", encounter_id: "encounter-syn-1", status: "registered", arrived_at: "2026-12-23T00:00:00Z", current_triage_category: null,
      } });
      if (path.startsWith("/emr/")) return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
  });

  it("redirects an authenticated account without an active R-03 Doctor grant", async () => {
    Object.assign(authContextMock, { activeWorkspace: { slug: "doctor", role_code: "R-04" } });
    renderPage();
    expect(await screen.findByText("Login")).toBeInTheDocument();
    expect(apiRequestLiveMock).not.toHaveBeenCalled();
  });

  it("redirects Reception R-05 and does not call any Break-Glass grant endpoint", async () => {
    Object.assign(authContextMock, { activeWorkspace: { slug: "reception", role_code: "R-05" } });
    renderPage();
    expect(await screen.findByText("Login")).toBeInTheDocument();
    expect(apiRequestLiveMock).not.toHaveBeenCalled();
  });

  it("fails closed when deployment gate or hospital policy is unavailable", async () => {
    renderPage();
    expect(await screen.findByText(/no enabled published hospital policy or deployment feature gate/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /verify identity and activate/i })).toBeDisabled();
    expect(apiRequestLiveMock).toHaveBeenCalledWith("/iam/break-glass/policies/active/");
  });

  it("requires an authorized Emergency visit context before enabling patient access", async () => {
    renderPage(["/portal/doctor/emergency-access"]);
    expect(await screen.findByText(/open Break-Glass from an authorized Emergency case/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /verify identity and activate/i })).toBeDisabled();
    expect(apiRequestLiveMock).not.toHaveBeenCalledWith(expect.stringMatching(/^\/emergency\/visits\//));
  });

  it("requires confirmation, justification and step-up before posting the patient grant", async () => {
    let activated = false;
    apiRequestLiveMock.mockImplementation((path: string) => {
      if (path === `/emergency/visits/${visitUuid}/`) return Promise.resolve({ data: {
        id: visitUuid, visit_number: "ER-SYN-1", patient_id: patientUuid, patient_name: "Synthetic Patient", patient_uhid: "UH-SYN-1", identity_status: "verified", encounter_id: "encounter-syn-1", status: "registered", arrived_at: "2026-12-23T00:00:00Z", current_triage_category: null,
      } });
      if (path.endsWith("/grants/active/")) return Promise.resolve({ data: activated ? [{
        id: "grant-1", patient_id: patientUuid, expires_at: "2099-01-01T00:30:00Z", status: "active", allowed_record_categories: ["allergies"], allowed_actions: ["read"], reason_code: "life_threatening_emergency",
      }] : [] });
      if (path.endsWith("/policies/active/")) return Promise.resolve({ data: {
        version: 4, duration_minutes: 30, review_deadline_hours: 24,
        allowed_record_categories: ["allergies"], allowed_actions: ["read"],
        reauthentication_mode: "password",
      } });
      if (path === "/iam/break-glass/grants/") { activated = true; return Promise.resolve({ data: {
        id: "grant-1", patient_id: patientUuid, expires_at: "2099-01-01T00:30:00Z", status: "active", allowed_record_categories: ["allergies"], allowed_actions: ["read"],
        reason_code: "life_threatening_emergency",
      } }); }
      if (path.endsWith("/grants/mine/")) return Promise.resolve({ data: [] });
      if (path.startsWith("/emr/")) return Promise.resolve({ data: [] });
      return Promise.resolve({ data: {} });
    });
    renderPage();
    expect(await screen.findByText(/policy v4: read-only access for 30 minutes/i)).toBeInTheDocument();
    const activateButton = screen.getByRole("button", { name: /verify identity and activate/i });
    expect(activateButton).toBeDisabled();
    expect(await screen.findByText("Synthetic Patient")).toBeInTheDocument();
    expect(screen.getByLabelText(/Patient record ID/i)).toHaveValue(patientUuid);
    fireEvent.click(screen.getByLabelText(/patient shown above matches the Emergency visit/i));
    fireEvent.change(screen.getByLabelText("Emergency reason"), { target: { value: "life_threatening_emergency" } });
    fireEvent.change(screen.getByLabelText("Clinical justification"), { target: { value: "Patient cannot provide allergy information." } });
    fireEvent.change(screen.getByLabelText("Verify identity with password"), { target: { value: "doctor-password" } });
    fireEvent.click(screen.getByLabelText(/necessary for emergency patient care/i));
    fireEvent.click(activateButton);
    await waitFor(() => expect(apiRequestLiveMock).toHaveBeenCalledWith(
      "/iam/break-glass/grants/",
      expect.objectContaining({ method: "POST", body: expect.stringContaining('"patient_id":"11111111-1111-4111-8111-111111111111"') }),
    ));
    expect(await screen.findByText(/break-glass active/i)).toBeInTheDocument();
    expect(await screen.findByText("Emergency Clinical Records · read only")).toBeInTheDocument();
    expect(apiRequestLiveMock).toHaveBeenCalledWith(`/emr/patients/${patientUuid}/allergies/?page_size=50`);
    expect(apiRequestLiveMock.mock.calls.some(([path]) => String(path).startsWith("/emr/") && String(path).includes("/diagnoses/"))).toBe(false);
  });

  it("does not expose clinical records for an unverified patient identity", async () => {
    apiRequestLiveMock.mockImplementation((path: string) => {
      if (path === `/emergency/visits/${visitUuid}/`) return Promise.resolve({ data: { id: visitUuid, visit_number: "ER-SYN-1", patient_id: patientUuid, patient_name: "Synthetic Patient", patient_uhid: "UH-SYN-1", identity_status: "unverified", encounter_id: "encounter-syn-1", status: "registered", arrived_at: "2026-12-23T00:00:00Z", current_triage_category: null } });
      if (path.endsWith("/grants/active/")) return Promise.resolve({ data: [{ id: "grant-1", patient_id: patientUuid, expires_at: "2099-01-01T00:30:00Z", status: "active", allowed_record_categories: ["allergies"], allowed_actions: ["read"] }] });
      if (path.endsWith("/policies/active/")) return Promise.resolve({ data: null });
      if (path.endsWith("/grants/mine/")) return Promise.resolve({ data: [] });
      return Promise.resolve({ data: [] });
    });
    renderPage();
    expect(await screen.findByText(/open break-glass from an authorized emergency case to verify patient identity/i)).toBeInTheDocument();
    expect(apiRequestLiveMock.mock.calls.some(([path]) => String(path).startsWith("/emr/"))).toBe(false);
  });

  it("loads own grant history and event details only through the existing scoped endpoints", async () => {
    apiRequestLiveMock.mockImplementation((path: string) => {
      if (path.endsWith("/grants/active/")) return Promise.resolve({ data: [] });
      if (path.endsWith("/policies/active/")) return Promise.resolve({ data: null });
      if (path.endsWith("/grants/mine/")) return Promise.resolve({ data: [{
        id: "grant-1", patient_id: "patient-1", expires_at: "2026-12-01T00:00:00Z", started_at: "2026-11-30T23:00:00Z", status: "ended", reason_code: "emergency_consultation",
      }] });
      if (path.endsWith("/grants/grant-1/events/")) return Promise.resolve({ data: [{
        id: "audit-1", event_time: "2026-11-30T23:00:00Z", action: "break_glass.activated", outcome: "success", actor_role_code: "R-03", reason: "approved test event",
      }] });
      return Promise.resolve({ data: [] });
    });
    renderPage();
    expect(await screen.findByText(/ended · emergency_consultation/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /view event history/i }));
    expect(await screen.findByText(/break_glass.activated/i)).toBeInTheDocument();
    expect(apiRequestLiveMock).toHaveBeenCalledWith("/iam/break-glass/grants/mine/");
    expect(apiRequestLiveMock).toHaveBeenCalledWith("/iam/break-glass/grants/grant-1/events/");
  });
});
