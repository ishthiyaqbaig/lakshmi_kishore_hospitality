import { fireEvent, render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as apiClient from "@/lib/api/client";
import { AuthContext, type AuthContextValue, type EffectivePermission } from "./authContextHelpers";
import { WorkspaceView } from "./WorkspaceView";

vi.mock("@/components/shared/AppShell", () => ({
  AppShell: ({
    portal,
    activeTab,
    onSelectTab,
    children,
  }: {
    portal: { tabs: string[] };
    activeTab: string;
    onSelectTab: (tab: string) => void;
    children: ReactNode;
  }) => (
    <div>
      <h1>{activeTab}</h1>
      <nav aria-label="Operation Theatre sidebar navigation">
        {portal.tabs.map((tab) => (
          <button
            key={tab}
            type="button"
            aria-current={tab === activeTab ? "page" : undefined}
            onClick={() => onSelectTab(tab)}
          >
            {tab}
          </button>
        ))}
      </nav>
      {children}
    </div>
  ),
}));

const OT_PERMS: EffectivePermission[] = [
  { module_code: "FR-OT", resource_code: "room", action: "view", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "surgery", action: "view", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "checklist", action: "view", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "checklist", action: "update", scope_type: "hospital" },
];

function renderOtWorkspace(initialPath = "/portal/operation-theatre") {
  const grant = {
    grant_id: "ot-grant-1",
    workspace_slug: "operation-theatre",
    workspace_name: "Operation Theatre",
    portal_index: 8,
    role_code: "R-04",
    department_id: "dept-ot",
  };
  const matGrant = {
    grant_id: "mat-grant-1",
    workspace_slug: "maternity",
    workspace_name: "Maternity",
    portal_index: 9,
    role_code: "R-04",
    department_id: "dept-mat",
  };
  const isMaternity = initialPath.includes("/portal/maternity");
  const activeGrant = isMaternity ? matGrant : grant;
  const auth = {
    loading: false,
    user: {
      id: "user-ot",
      username: "ot.nurse",
      full_name: "OT Nurse",
      identity_type: "staff" as const,
      effective_permissions: [
        ...OT_PERMS,
        { module_code: "FR-MAT", resource_code: "admission", action: "view", scope_type: "hospital" as const },
        { module_code: "FR-MAT", resource_code: "newborn", action: "view", scope_type: "hospital" as const },
      ],
    },
    activeWorkspace: {
      grant_id: activeGrant.grant_id,
      slug: activeGrant.workspace_slug,
      name: activeGrant.workspace_name,
      portal_index: activeGrant.portal_index,
      audience: "staff" as const,
      role_code: activeGrant.role_code,
      department_id: activeGrant.department_id,
    },
    grants: [grant, matGrant],
    refreshSession: vi.fn(),
    loginToPortal: vi.fn(),
    unifiedLogin: vi.fn(),
    switchWorkspace: vi.fn(),
    logout: vi.fn(),
  } satisfies AuthContextValue;

  function LocationProbe() {
    const location = useLocation();
    const navigate = useNavigate();
    return (
      <div>
        <output data-testid="current-location">
          {location.pathname}
          {location.search}
        </output>
        <button type="button" onClick={() => navigate(-1)}>
          Back
        </button>
        <button type="button" onClick={() => navigate(1)}>
          Forward
        </button>
      </div>
    );
  }

  return render(
    <AuthContext.Provider value={auth}>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route path="/portal/:slug" element={<WorkspaceView />} />
        </Routes>
        <LocationProbe />
      </MemoryRouter>
    </AuthContext.Provider>,
  );
}

describe("WorkspaceView Operation Theatre navigation", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("opens OT dashboard on Overview, Surgery Worklist on Schedule, Checklists on Checklists, and supports Back/Forward + secondary OT panels", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path.startsWith("/ot/surgeries/?")) {
        return {
          data: [
            {
              id: "surg-1",
              surgery_number: "OT-2026-000101",
              hospital: "hosp-1",
              patient: "pat-1",
              patient_uhid: "NC-00101",
              patient_name: "Ananya Rao",
              admission: "adm-1",
              encounter: "enc-1",
              inpatient_order: null,
              department: "dept-ot",
              department_code: "OT",
              ot_room: "room-1",
              ot_room_code: "OT-MAJ-01",
              ot_room_name: "Major Laminar OT 1",
              primary_surgeon: "doc-1",
              primary_surgeon_name: "Dr. Meera Krishnan",
              anaesthetist: null,
              anaesthetist_name: null,
              service: null,
              procedure_name: "Appendectomy",
              procedure_code: "APP-01",
              urgency: "elective",
              laterality: "not_applicable",
              preop_diagnosis: "Appendicitis",
              scheduled_start_at: "2026-12-17T09:00:00Z",
              scheduled_end_at: "2026-12-17T11:00:00Z",
              actual_start_at: null,
              actual_end_at: null,
              status: "scheduled",
              consent_verified: false,
              preop_assessment_completed: false,
              who_checklist_completed: false,
              cssd_sterile_verified: false,
              cancellation_reason: "",
              version: 1,
              created_at: "2026-12-17T08:00:00Z",
              updated_at: "2026-12-17T08:00:00Z",
            },
          ],
          meta: {
            request_id: null,
            timestamp: "",
            pagination: {
              page: 1,
              page_size: 20,
              total_count: 1,
              total_pages: 1,
              has_next: false,
              has_previous: false,
            },
          },
          links: null,
        } as never;
      }
      if (path.startsWith("/ot/rooms/?")) {
        return {
          data: [
            {
              id: "room-1",
              hospital: "hosp-1",
              department: "dept-ot",
              department_code: "OT",
              department_name: "Operation Theatre",
              room_code: "OT-MAJ-01",
              name: "Major Laminar OT 1",
              room_type: "modular_laminar",
              floor_label: "1F",
              sterile_zone_certified: true,
              status: "available",
              status_reason: "",
              last_cleaned_at: null,
              last_cleaned_by: null,
              is_active: true,
              version: 1,
              created_at: "2026-12-14T08:00:00Z",
              updated_at: "2026-12-14T08:00:00Z",
            },
          ],
          meta: { request_id: null, timestamp: "", pagination: null },
          links: null,
        } as never;
      }
      if (path === "/ot/surgeries/surg-1/") {
        return {
          data: {
            id: "surg-1",
            surgery_number: "OT-2026-000101",
            sterile_validations: [],
            safety_checklist: null,
          },
          meta: { request_id: null, timestamp: "", pagination: null },
          links: null,
        } as never;
      }
      if (path === "/ot/surgeries/surg-1/checklist/") {
        return { data: null, meta: { request_id: null, timestamp: "", pagination: null }, links: null } as never;
      }
      return { data: [], meta: { request_id: null, timestamp: "", pagination: null }, links: null } as never;
    });

    renderOtWorkspace("/portal/operation-theatre");

    const sidebarNav = () =>
      screen.getByRole("navigation", { name: "Operation Theatre sidebar navigation" });
    const workspaceTabs = () =>
      screen.getByRole("navigation", { name: "Operation Theatre workspace tabs" });

    // 1. Overview opens OT Dashboard (not Surgery Worklist) and highlights Overview in both menus
    expect(await screen.findByText("Operation Theatre Dashboard")).toBeInTheDocument();
    expect(screen.queryByText("Surgical Case Schedule")).toBeNull();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Overview");
    expect(within(sidebarNav()).getByRole("button", { name: "Overview" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(workspaceTabs()).getByRole("button", { name: "OT Dashboard" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(workspaceTabs()).getByRole("button", { name: "OT Dashboard" })).toHaveClass(
      "bg-primary",
    );

    // 2. Schedule opens Surgery Worklist and highlights Schedule / Surgery Worklist
    fireEvent.click(within(sidebarNav()).getByRole("button", { name: "Schedule" }));
    expect(await screen.findByText("Surgical Case Schedule")).toBeInTheDocument();
    expect(screen.queryByText("Operation Theatre Dashboard")).toBeNull();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Schedule");
    expect(within(sidebarNav()).getByRole("button", { name: "Schedule" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(
      within(workspaceTabs()).getByRole("button", { name: "Surgery Worklist" }),
    ).toHaveAttribute("aria-current", "page");
    expect(screen.getByTestId("current-location")).toHaveTextContent(
      "/portal/operation-theatre?tab=Schedule",
    );

    // 3. Checklists opens actual OT Checklist page and highlights Checklists
    fireEvent.click(within(sidebarNav()).getByRole("button", { name: "Checklists" }));
    expect(await screen.findByText("WHO Surgical Safety Checklists")).toBeInTheDocument();
    expect(screen.queryByText("Surgical Case Schedule")).toBeNull();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Checklists");
    expect(within(sidebarNav()).getByRole("button", { name: "Checklists" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(workspaceTabs()).getByRole("button", { name: "OT Checklists" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByTestId("current-location")).toHaveTextContent(
      "/portal/operation-theatre?tab=Checklists",
    );

    // 4. Theatre Rooms highlights Theatre Rooms in BOTH top/sidebar & OT tab bar (Checklists unselected)
    fireEvent.click(within(workspaceTabs()).getByRole("button", { name: "Theatre Rooms" }));
    expect(await screen.findByText("OT-MAJ-01")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Theatre Rooms");
    expect(within(sidebarNav()).getByRole("button", { name: "Checklists" })).not.toHaveAttribute(
      "aria-current",
    );
    expect(within(sidebarNav()).getByRole("button", { name: "Theatre Rooms" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(workspaceTabs()).getByRole("button", { name: "Theatre Rooms" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(workspaceTabs()).getByRole("button", { name: "Theatre Rooms" })).toHaveClass(
      "bg-primary",
    );
    expect(screen.getByTestId("current-location")).toHaveTextContent(
      "/portal/operation-theatre?tab=Theatre%20Rooms",
    );

    // 5. Availability Check highlights Availability Check in both menus
    fireEvent.click(within(workspaceTabs()).getByRole("button", { name: "Availability Check" }));
    expect(await screen.findByText("OT Room & Clinician Availability Check")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Availability Check");
    expect(within(sidebarNav()).getByRole("button", { name: "Availability Check" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(
      within(workspaceTabs()).getByRole("button", { name: "Availability Check" }),
    ).toHaveAttribute("aria-current", "page");

    // 6. Utilization Report highlights Utilization Report in both menus
    fireEvent.click(within(workspaceTabs()).getByRole("button", { name: "Utilization Report" }));
    expect(await screen.findByText("OT Utilization Report")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Utilization Report");
    expect(within(sidebarNav()).getByRole("button", { name: "Utilization Report" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(
      within(workspaceTabs()).getByRole("button", { name: "Utilization Report" }),
    ).toHaveAttribute("aria-current", "page");

    // 7. Browser Back steps cleanly Utilization Report -> Availability Check -> Theatre Rooms -> Checklists -> Schedule -> Overview
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByText("OT Room & Clinician Availability Check")).toBeInTheDocument();
    expect(within(sidebarNav()).getByRole("button", { name: "Availability Check" })).toHaveAttribute(
      "aria-current",
      "page",
    );

    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByText("OT-MAJ-01")).toBeInTheDocument();
    expect(within(sidebarNav()).getByRole("button", { name: "Theatre Rooms" })).toHaveAttribute(
      "aria-current",
      "page",
    );

    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByText("WHO Surgical Safety Checklists")).toBeInTheDocument();
    expect(within(sidebarNav()).getByRole("button", { name: "Checklists" })).toHaveAttribute(
      "aria-current",
      "page",
    );

    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByText("Surgical Case Schedule")).toBeInTheDocument();
    expect(within(sidebarNav()).getByRole("button", { name: "Schedule" })).toHaveAttribute(
      "aria-current",
      "page",
    );

    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByText("Operation Theatre Dashboard")).toBeInTheDocument();
    expect(within(sidebarNav()).getByRole("button", { name: "Overview" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByTestId("current-location")).toHaveTextContent(
      "/portal/operation-theatre",
    );

    // 8. Browser Forward returns cleanly to Schedule
    fireEvent.click(screen.getByRole("button", { name: "Forward" }));
    expect(await screen.findByText("Surgical Case Schedule")).toBeInTheDocument();
    expect(within(sidebarNav()).getByRole("button", { name: "Schedule" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  it("synchronizes Maternity sidebar tabs, workspace pills, active highlights, and browser Back/Forward", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path === "/maternity/dashboard/") {
        return {
          data: {
            active_episodes_count: 1,
            antenatal_admitted_count: 1,
            in_labour_count: 0,
            delivered_postnatal_count: 0,
            discharged_count: 0,
            high_risk_active_count: 0,
            total_newborns_count: 0,
            rooming_in_newborns_count: 0,
            nicu_admitted_newborns_count: 0,
            postnatal_escalations_count: 0,
            blood_requests_count: 0,
            bbk_fulfillment_available: false,
          },
          meta: { request_id: null, timestamp: "", pagination: null },
          links: null,
        } as never;
      }
      return { data: [], meta: { request_id: null, timestamp: "", pagination: null }, links: null } as never;
    });

    renderOtWorkspace("/portal/maternity");
    const sidebarNav = () =>
      screen.getByRole("navigation", { name: "Operation Theatre sidebar navigation" });
    const matTabs = () =>
      screen.getByRole("navigation", { name: "Maternity workspace tabs" });

    expect(await screen.findByText("Maternity & Newborn Operational Census")).toBeInTheDocument();
    expect(within(sidebarNav()).getByRole("button", { name: "Overview" })).toHaveAttribute(
      "aria-current",
      "page",
    );

    fireEvent.click(within(sidebarNav()).getByRole("button", { name: "Maternity Episodes" }));
    expect(await screen.findByText("Maternity Episodes & Antenatal Census")).toBeInTheDocument();
    expect(within(sidebarNav()).getByRole("button", { name: "Maternity Episodes" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(matTabs()).getByRole("button", { name: "Maternity Episodes" })).toHaveClass(
      "bg-primary",
    );

    fireEvent.click(within(matTabs()).getByRole("button", { name: "Newborn Register" }));
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Newborn Register");
    expect(within(sidebarNav()).getByRole("button", { name: "Newborn Register" })).toHaveAttribute(
      "aria-current",
      "page",
    );

    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByText("Maternity Episodes & Antenatal Census")).toBeInTheDocument();
    expect(within(sidebarNav()).getByRole("button", { name: "Maternity Episodes" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });
});
