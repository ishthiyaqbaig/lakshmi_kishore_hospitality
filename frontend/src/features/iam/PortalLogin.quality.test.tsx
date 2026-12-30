import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { PortalLogin } from "./PortalLogin";
import { AuthContext, type AuthContextValue } from "./authContextHelpers";

vi.mock("@/app/usePreferences", () => ({ usePreferences: () => ({ lang: 0, dark: false, controls: null }) }));

const workspace = { grant_id: "preview-grant", slug: "quality", name: "Quality", portal_index: 21, audience: "staff" as const, role_code: "R-01" };
const grant = { grant_id: "preview-grant", workspace_slug: "quality", workspace_name: "Quality", portal_index: 21, role_code: "R-01", department_id: null };
function Login({ loading = false, grants = [] }: Partial<AuthContextValue>) {
  const auth = { loading, grants, user: { id: "synthetic", username: "quality.preview", full_name: "Synthetic preview", identity_type: "staff" as const }, activeWorkspace: workspace, loginToPortal: vi.fn(), unifiedLogin: vi.fn(), refreshSession: vi.fn(), switchWorkspace: vi.fn(), logout: vi.fn() };
  return <AuthContext.Provider value={auth}><MemoryRouter initialEntries={["/login/quality"]}><Routes><Route path="/login/:slug" element={<PortalLogin />} /><Route path="/portal/quality" element={<h1>Quality destination</h1>} /></Routes></MemoryRouter></AuthContext.Provider>;
}

describe("Quality login session hydration", () => {
  it("keeps the form visible while grants are pending, then redirects when authorized", async () => {
    const view = render(<Login />);
    expect(screen.getByRole("heading", { name: "Login" })).toBeInTheDocument();
    expect(screen.queryByText("Quality destination")).not.toBeInTheDocument();
    view.rerender(<Login grants={[grant]} />);
    expect(await screen.findByText("Quality destination")).toBeInTheDocument();
  });
  it("waits until session refresh finishes even when an old grant is present", () => {
    render(<Login loading grants={[grant]} />);
    expect(screen.getByRole("heading", { name: "Login" })).toBeInTheDocument();
  });
  it("does not redirect with a grant for a different active assignment", () => {
    render(<Login grants={[{ ...grant, grant_id: "different" }]} />);
    expect(screen.getByRole("heading", { name: "Login" })).toBeInTheDocument();
  });
});
