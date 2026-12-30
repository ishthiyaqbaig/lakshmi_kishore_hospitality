import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { AuthContext, type AuthContextValue, type EffectivePermission } from "./authContextHelpers";
import { WorkspaceView } from "./WorkspaceView";

vi.mock("@/components/shared/AppShell", () => ({
  AppShell: ({ portal, activeTab, additionalTabs = [], onSelectTab, children }: {
    portal: { tabs: string[] };
    activeTab: string;
    additionalTabs?: string[];
    onSelectTab: (tab: string) => void;
    children: ReactNode;
  }) => <div><nav aria-label="workspace navigation">{[...portal.tabs, ...additionalTabs].map((tab) => <button key={tab} type="button" aria-current={tab === activeTab ? "page" : undefined} onClick={() => onSelectTab(tab)}>{tab}</button>)}</nav>{children}</div>,
}));
vi.mock("@/features/modules/ModuleDashboards", () => ({
  ModuleDashboard: ({ module }: { module: { code: string } }) => <div data-testid="module-dashboard">{module.code}</div>,
  ModuleDirectory: () => <div>Module directory</div>,
}));
vi.mock("@/features/patients/ReceptionOverviewPanel", () => ({ ReceptionOverviewPanel: () => <div data-testid="reception-overview">Reception Overview</div> }));
vi.mock("@/features/patients/ReceptionEmergencyHandoff", () => ({
  ReceptionEmergencyHandoff: ({ view, storageKey }: { view: string; storageKey: string }) => <div data-testid="reception-handoff" data-view={view} data-storage-key={storageKey}>Reception {view}</div>,
}));
vi.mock("@/features/opd/DoctorEmergencyCasesPanel", () => ({
  DoctorEmergencyCasesPanel: ({ initialVisitId }: { initialVisitId?: string | null }) => <div data-testid="doctor-emergency-cases" data-visit-id={initialVisitId ?? ""}>Emergency Cases</div>,
}));
vi.mock("@/features/opd/DoctorWorkspace", () => ({
  DoctorWorkspace: ({
    onOpenConsultation,
    consultationId,
  }: {
    onOpenConsultation?: (id: string) => void;
    consultationId?: string;
  }) => (
    <div data-testid="doctor-workspace" data-consultation-id={consultationId ?? ""}>
      Doctor Workspace
      {onOpenConsultation && (
        <button type="button" onClick={() => onOpenConsultation("enc-syn-1")}>
          Open consultation
        </button>
      )}
    </div>
  ),
}));

function renderWorkspace(path: string, workspace: "emergency" | "reception" | "doctor", roleCode: string, permissions: EffectivePermission[]) {
  const grant = { grant_id: `${workspace}-grant`, workspace_slug: workspace, workspace_name: workspace, portal_index: 1, role_code: roleCode, department_id: "department-1" };
  const auth = {
    loading: false,
    user: { id: "user-1", username: "synthetic", full_name: "Synthetic User", identity_type: "staff" as const, effective_permissions: permissions },
    activeWorkspace: { grant_id: grant.grant_id, slug: workspace, name: workspace, portal_index: 1, audience: "staff" as const, role_code: roleCode, department_id: "department-1" },
    grants: [grant], refreshSession: vi.fn(), loginToPortal: vi.fn(), unifiedLogin: vi.fn(), switchWorkspace: vi.fn(), logout: vi.fn(),
  } satisfies AuthContextValue;
  function LocationProbe() {
    const location = useLocation();
    const navigate = useNavigate();
    return <div><output data-testid="current-location">{location.pathname}{location.search}</output><button type="button" onClick={() => navigate(-1)}>Back</button><button type="button" onClick={() => navigate(1)}>Forward</button></div>;
  }
  return render(<AuthContext.Provider value={auth}><MemoryRouter initialEntries={[path]}><Routes><Route path="/portal/:slug" element={<WorkspaceView />} /><Route path="/portal/:slug/consultation/:encounterId" element={<WorkspaceView />} /><Route path="/portal/doctor/emergency-access" element={<div>Break-Glass page</div>} /></Routes><LocationProbe /></MemoryRouter></AuthContext.Provider>);
}

describe("WorkspaceView emergency integration", () => {
  it("mounts the registered ER module at the Emergency workspace root", () => {
    renderWorkspace("/portal/emergency", "emergency", "R-06", [{ module_code: "FR-ER", resource_code: "visit", action: "view", scope_type: "department" }]);
    expect(screen.getByTestId("module-dashboard")).toHaveTextContent("ER");
  });

  it("shows Reception emergency links only for R-05 with the required effective actions", () => {
    renderWorkspace("/portal/reception", "reception", "R-05", [
      { module_code: "FR-PAT", resource_code: "patient", action: "view", scope_type: "hospital" },
      { module_code: "FR-ER", resource_code: "visit", action: "view", scope_type: "hospital" },
      { module_code: "FR-ER", resource_code: "visit", action: "create", scope_type: "hospital" },
    ]);
    expect(screen.getByRole("button", { name: "Emergency Intake" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Emergency Status" })).toBeVisible();
  });

  it("keeps Emergency panels off Reception Overview and restores direct Emergency URLs", () => {
    renderWorkspace("/portal/reception", "reception", "R-05", [
      { module_code: "FR-PAT", resource_code: "patient", action: "view", scope_type: "hospital" },
      { module_code: "FR-ER", resource_code: "visit", action: "view", scope_type: "hospital" },
      { module_code: "FR-ER", resource_code: "visit", action: "create", scope_type: "hospital" },
    ]);
    expect(screen.getByTestId("reception-overview")).toBeVisible();
    expect(screen.queryByTestId("reception-handoff")).not.toBeInTheDocument();
    expect(screen.queryByTestId("doctor-emergency-cases")).not.toBeInTheDocument();
  });

  it("loads direct Reception Status and Doctor Emergency Cases routes after refresh", () => {
    renderWorkspace("/portal/reception?emergency_view=status", "reception", "R-05", [
      { module_code: "FR-ER", resource_code: "visit", action: "view", scope_type: "hospital" },
    ]);
    expect(screen.getByTestId("reception-handoff")).toHaveAttribute("data-view", "status");
    expect(screen.queryByTestId("reception-overview")).not.toBeInTheDocument();
  });

  it("opens Reception intake and status as dedicated pages with grant-scoped saved visit context", () => {
    renderWorkspace("/portal/reception", "reception", "R-05", [
      { module_code: "FR-PAT", resource_code: "patient", action: "view", scope_type: "hospital" },
      { module_code: "FR-ER", resource_code: "visit", action: "view", scope_type: "hospital" },
      { module_code: "FR-ER", resource_code: "visit", action: "create", scope_type: "hospital" },
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Emergency Intake" }));
    expect(screen.getByTestId("current-location")).toHaveTextContent("/portal/reception?emergency_view=intake");
    expect(screen.getByTestId("reception-handoff")).toHaveAttribute("data-view", "intake");
    expect(screen.getByTestId("reception-handoff")).toHaveAttribute("data-storage-key", "nextcare:reception-emergency-visit:reception-grant");
    expect(screen.queryByTestId("reception-overview")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Emergency Status" }));
    expect(screen.getByTestId("current-location")).toHaveTextContent("/portal/reception?emergency_view=status");
    expect(screen.getByTestId("reception-handoff")).toHaveAttribute("data-view", "status");
    expect(screen.queryByTestId("reception-overview")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByTestId("current-location")).toHaveTextContent("/portal/reception?emergency_view=intake");
    fireEvent.click(screen.getByRole("button", { name: "Forward" }));
    expect(screen.getByTestId("current-location")).toHaveTextContent("/portal/reception?emergency_view=status");
  });

  it("does not show emergency links to a Reception role without effective permissions", () => {
    renderWorkspace("/portal/reception", "reception", "R-05", []);
    expect(screen.queryByRole("button", { name: "Emergency Intake" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Emergency Status" })).not.toBeInTheDocument();
  });

  it("routes Doctor emergency cases and access through the existing Doctor workspace routes", () => {
    renderWorkspace("/portal/doctor", "doctor", "R-03", [
      { module_code: "FR-ER", resource_code: "visit", action: "view", scope_type: "department" },
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Emergency Cases" }));
    expect(screen.getByTestId("current-location")).toHaveTextContent("/portal/doctor?emergency_cases=1");
    expect(screen.getByTestId("doctor-emergency-cases")).toBeVisible();
    expect(screen.getByRole("button", { name: "Emergency Cases" })).toHaveAttribute("aria-current", "page");
    fireEvent.click(screen.getByRole("button", { name: "Emergency Access" }));
    expect(screen.getByTestId("current-location")).toHaveTextContent("/portal/doctor/emergency-access");
    expect(screen.getByText("Break-Glass page")).toBeVisible();
  });

  it("restores a Doctor Emergency Cases deep link with its real visit ID", () => {
    renderWorkspace("/portal/doctor?emergency_cases=1&visit_id=visit-syn-1", "doctor", "R-03", [
      { module_code: "FR-ER", resource_code: "visit", action: "view", scope_type: "department" },
    ]);
    expect(screen.getByTestId("doctor-emergency-cases")).toHaveAttribute("data-visit-id", "visit-syn-1");
  });

  it("updates Doctor sidebar indicator from Patients to Consultations when clicking Open consultation", () => {
    renderWorkspace("/portal/doctor", "doctor", "R-03", []);
    fireEvent.click(screen.getByRole("button", { name: "Patients" }));
    expect(screen.getByRole("button", { name: "Patients" })).toHaveAttribute("aria-current", "page");
    fireEvent.click(screen.getByRole("button", { name: "Open consultation" }));
    expect(screen.getByTestId("current-location")).toHaveTextContent("/portal/doctor/consultation/enc-syn-1");
    expect(screen.getByRole("button", { name: "Consultations" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("button", { name: "Patients" })).not.toHaveAttribute("aria-current", "page");
  });
});
