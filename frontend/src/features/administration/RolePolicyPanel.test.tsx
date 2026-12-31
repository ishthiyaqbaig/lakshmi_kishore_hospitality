import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { RolePolicyPanel } from "./RolePolicyPanel";

const mocks = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequest: mocks.request }));
vi.mock("@/features/iam/authContextHelpers", () => ({
  useAuth: () => ({
    user: { effective_permissions: [{ module_code: "FR-IAM", resource_code: "roles", action: "configure" }] },
    activeWorkspace: { role_code: "R-01" },
  }),
  extractApiErrorMessage: () => "Request failed",
}));

beforeEach(() => {
  mocks.request.mockReset();
  mocks.request.mockImplementation(async (_path: string, options?: { method?: string }) => options?.method === "PUT"
    ? { data: { enabled: true } }
    : { data: { bindings: [
      { permission: "p1", module: "FR-ADM", resource: "departments", action: "view", scope: "hospital", enabled: false, delegable: true },
      { permission: "p2", module: "FR-ADM", resource: "tariff", action: "view", scope: "hospital", enabled: false, delegable: true },
    ] } });
});

it("applies multiple selected permissions with a reason using the role policy endpoint", async () => {
  render(<MemoryRouter><RolePolicyPanel embedded roleId="doctor" roles={[
    { id: "doctor", code: "R-03", name: "Doctor", description: "", is_active: true },
  ]} /></MemoryRouter>);
  fireEvent.click(screen.getByText("Role permission settings"));
  const picker = await screen.findByText("Permissions · 0 selected");
  fireEvent.click(picker);
  fireEvent.click(screen.getByRole("checkbox", { name: /departments/ }));
  fireEvent.click(screen.getByRole("checkbox", { name: /tariff/ }));
  fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Approved role review" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply to selected permissions" }));
  await waitFor(() => expect(screen.getByText("2 of 2 permissions updated.")).toBeInTheDocument());
  const puts = mocks.request.mock.calls.filter(([, options]) => options?.method === "PUT");
  expect(puts).toHaveLength(2);
  expect(puts.map(([, options]) => JSON.parse(options.body))).toEqual([
    { role: "doctor", permission: "p1", scope: "hospital", enabled: true, reason: "Approved role review" },
    { role: "doctor", permission: "p2", scope: "hospital", enabled: true, reason: "Approved role review" },
  ]);
});
