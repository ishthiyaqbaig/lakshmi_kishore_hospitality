import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ClosurePanel } from "./ClosurePanel";
import { apiRequest } from "@/lib/api/client";
import { listDepartments } from "./api";

vi.mock("@/lib/api/client", () => ({apiRequest: vi.fn()}));
vi.mock("./api", () => ({listDepartments: vi.fn()}));
vi.mock("@/features/iam/authContextHelpers", () => ({
  useAuth: () => ({user: {effective_permissions: [{module_code: "FR-ADM", resource_code: "master_data", action: "configure"}]}}),
  extractApiErrorMessage: () => "Request failed",
}));

describe("Operational closures", () => {
  beforeEach(() => {
    vi.mocked(apiRequest).mockReset();
    vi.mocked(apiRequest).mockResolvedValue({data: [], meta: {request_id: null, timestamp: "", pagination: null}, links: null});
    vi.mocked(listDepartments).mockResolvedValue([]);
  });
  it("submits an authorized closure to the real API contract", async () => {
    render(<ClosurePanel />);
    await screen.findByText("No closure dates configured.");
    fireEvent.click(screen.getByRole("button", {name: "Add closure"}));
    fireEvent.change(screen.getByLabelText("Date"), {target: {value: "2027-01-15"}});
    fireEvent.change(screen.getByLabelText("Reason"), {target: {value: "Synthetic closure"}});
    fireEvent.click(screen.getAllByRole("button", {name: "Add closure"})[0]);
    await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/admin/closures/", {
      method: "POST", body: JSON.stringify({department: null, date: "2027-01-15", reason: "Synthetic closure", active: true}),
    }));
  });
});
