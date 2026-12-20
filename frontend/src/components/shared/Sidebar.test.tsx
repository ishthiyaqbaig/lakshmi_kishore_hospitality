import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { describe, expect, it } from "vitest";

import type { WorkspaceGrantSummary } from "@/features/iam/authContextHelpers";
import { findPortalBySlug } from "@/features/iam/portals";
import type { EffectivePermission } from "@/features/modules/moduleRegistry";
import { Sidebar } from "./Sidebar";

const portal = findPortalBySlug("doctor")!;
const grants: WorkspaceGrantSummary[] = [
  {
    grant_id: "doctor-grant",
    workspace_slug: "doctor",
    workspace_name: "Doctor",
    portal_index: 3,
    role_code: "R-03",
    department_id: "department-1",
  },
];
const telPermission: EffectivePermission = {
  module_code: "FR-TEL",
  resource_code: "session",
  action: "view",
  scope_type: "hospital",
};

function LocationProbe() {
  const { pathname } = useLocation();
  return <output data-testid="pathname">{pathname}</output>;
}

function renderSidebar({
  path = "/portal/doctor",
  permissions = [telPermission],
  collapsed = false,
  language = "en",
}: {
  path?: string;
  permissions?: readonly EffectivePermission[];
  collapsed?: boolean;
  language?: "en" | "te" | "hi" | "ur";
} = {}) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Sidebar
        portal={portal}
        userName="Dr Example"
        roleCode="R-03"
        activeTab="Overview"
        onSelectTab={() => {}}
        grants={grants}
        activeGrantId="doctor-grant"
        onSwitchGrant={() => {}}
        effectivePermissions={permissions}
        language={language}
        collapsed={collapsed}
      />
      <LocationProbe />
    </MemoryRouter>,
  );
}

describe("Doctor workspace Telemedicine sidebar item", () => {
  it("shows after existing Doctor items and navigates to the dedicated TEL route", () => {
    renderSidebar();

    expect(screen.getByRole("button", { name: "Overview" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Patients" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Consultations" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Orders" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Telemedicine" }));
    expect(screen.getByTestId("pathname")).toHaveTextContent(
      "/portal/doctor/modules/TEL",
    );
  });

  it("hides when FR-TEL view permission is missing", () => {
    renderSidebar({ permissions: [] });
    expect(screen.queryByRole("button", { name: "Telemedicine" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Consultations" })).toBeInTheDocument();
  });

  it("hides when the signed-in grants do not include Doctor workspace", () => {
    render(
      <MemoryRouter initialEntries={["/portal/reception"]}>
        <Sidebar
          portal={{ ...portal, slug: "reception" }}
          userName="Reception"
          roleCode="R-05"
          activeTab="Overview"
          onSelectTab={() => {}}
          grants={[
            {
              ...grants[0],
              workspace_slug: "reception",
              workspace_name: "Reception",
            },
          ]}
          activeGrantId="reception-grant"
          onSwitchGrant={() => {}}
          effectivePermissions={[telPermission]}
        />
      </MemoryRouter>,
    );
    expect(screen.queryByRole("button", { name: "Telemedicine" })).not.toBeInTheDocument();
  });

  it("highlights TEL as active and uses the existing language translation mechanism", () => {
    renderSidebar({ path: "/portal/doctor/modules/TEL", permissions: [telPermission] });
    expect(screen.getByRole("button", { name: "Telemedicine" })).toHaveAttribute(
      "aria-current",
      "page",
    );

  });

  it("renders the Hindi label through the existing tab translation table", () => {
    renderSidebar({ permissions: [telPermission], language: "hi" });
    expect(screen.getByRole("button", { name: "टेलीमेडिसिन" })).toBeInTheDocument();
  });

  it("follows existing collapsed sidebar behavior", () => {
    renderSidebar({ collapsed: true });
    expect(screen.queryByRole("navigation", { name: "Doctor navigation" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Telemedicine" })).not.toBeInTheDocument();
  });
});
