import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Sidebar } from "./Sidebar";
import { findPortalBySlug } from "@/features/iam/portals";

describe("Sidebar emergency navigation", () => {
  const baseProps = {
    portal: findPortalBySlug("doctor")!,
    userName: "Synthetic Doctor",
    roleCode: "R-03",
    activeTab: "Overview",
    onSelectTab: vi.fn(),
    grants: [{ grant_id: "doctor-grant", workspace_slug: "doctor", workspace_name: "Doctor", portal_index: 3, role_code: "R-03", department_id: null }],
    activeGrantId: "doctor-grant",
    onSwitchGrant: vi.fn(),
  };

  it("renders only caller-authorized emergency links and highlights the active link", () => {
    render(<Sidebar {...baseProps} activeTab="Emergency Cases" additionalTabs={["Emergency Cases", "Emergency Access"]} />);
    expect(screen.getByRole("button", { name: "Emergency Cases" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("button", { name: "Emergency Access" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Patients" })).toBeVisible();
  });

  it("uses translated emergency labels in the selected language", () => {
    render(<Sidebar {...baseProps} language="te" additionalTabs={["Emergency Intake", "Emergency Status"]} />);
    expect(screen.getByRole("button", { name: "అత్యవసర నమోదు" })).toBeVisible();
    expect(screen.getByRole("button", { name: "అత్యవసర స్థితి" })).toBeVisible();
  });

  it("keeps additional links hidden when the responsive sidebar is collapsed", () => {
    render(<Sidebar {...baseProps} additionalTabs={["Emergency Access"]} collapsed />);
    expect(screen.queryByRole("button", { name: "Emergency Access" })).not.toBeInTheDocument();
  });

  it("calls the existing navigation callback for an emergency link", () => {
    const onSelectTab = vi.fn();
    render(<Sidebar {...baseProps} onSelectTab={onSelectTab} additionalTabs={["Emergency Access"]} />);
    fireEvent.click(screen.getByRole("button", { name: "Emergency Access" }));
    expect(onSelectTab).toHaveBeenCalledWith("Emergency Access");
  });

  it("shows the TEL route only for an authorized active Doctor workspace", () => {
    const onNavigatePath = vi.fn();
    render(
      <Sidebar
        {...baseProps}
        effectivePermissions={[
          { module_code: "FR-TEL", resource_code: "booking", action: "view", scope_type: "hospital" },
        ]}
        onNavigatePath={onNavigatePath}
      />,
    );

    expect(screen.getByRole("button", { name: "Telemedicine" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Patients" })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Telemedicine" }));
    expect(onNavigatePath).toHaveBeenCalledWith("/portal/doctor/modules/TEL");
  });

  it("hides TEL navigation without permission or the active Doctor grant", () => {
    const onNavigatePath = vi.fn();
    const { rerender } = render(
      <Sidebar {...baseProps} onNavigatePath={onNavigatePath} />,
    );
    expect(screen.queryByRole("button", { name: "Telemedicine" })).not.toBeInTheDocument();

    rerender(
      <Sidebar
        {...baseProps}
        roleCode="R-05"
        onNavigatePath={onNavigatePath}
        effectivePermissions={[
          { module_code: "FR-TEL", resource_code: "booking", action: "view", scope_type: "hospital" },
        ]}
      />,
    );
    expect(screen.queryByRole("button", { name: "Telemedicine" })).not.toBeInTheDocument();
  });

  it("shows a single Telemedicine entry in Reception sidebar and navigates to /portal/reception/modules/TEL", () => {
    const onNavigatePath = vi.fn();
    render(
      <Sidebar
        {...baseProps}
        portal={findPortalBySlug("reception")!}
        roleCode="R-05"
        grants={[
          { grant_id: "reception-grant", workspace_slug: "reception", workspace_name: "Reception", portal_index: 2, role_code: "R-05", department_id: null },
        ]}
        activeGrantId="reception-grant"
        activeModuleCode="TEL"
        effectivePermissions={[
          { module_code: "FR-TEL", resource_code: "booking", action: "view", scope_type: "hospital" },
        ]}
        onNavigatePath={onNavigatePath}
      />,
    );

    const telButtons = screen.getAllByRole("button", { name: "Telemedicine" });
    expect(telButtons).toHaveLength(1);
    expect(telButtons[0]).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("button", { name: "Overview" })).not.toHaveAttribute("aria-current");
    fireEvent.click(telButtons[0]);
    expect(onNavigatePath).toHaveBeenCalledWith("/portal/reception/modules/TEL");
  });

  it("hides Reception Telemedicine entry when FR-TEL permission is absent", () => {
    const onNavigatePath = vi.fn();
    render(
      <Sidebar
        {...baseProps}
        portal={findPortalBySlug("reception")!}
        roleCode="R-05"
        grants={[
          { grant_id: "reception-grant", workspace_slug: "reception", workspace_name: "Reception", portal_index: 2, role_code: "R-05", department_id: null },
        ]}
        activeGrantId="reception-grant"
        effectivePermissions={[]}
        onNavigatePath={onNavigatePath}
      />,
    );
    expect(screen.queryByRole("button", { name: "Telemedicine" })).not.toBeInTheDocument();
  });
});
