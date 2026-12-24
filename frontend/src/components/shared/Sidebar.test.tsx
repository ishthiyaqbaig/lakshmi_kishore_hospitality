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
});
