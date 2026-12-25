import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FinancePettyCashMovementWorkspace } from "./FinancePettyCashMovementWorkspace";

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequest: api.request }));

describe("FinancePettyCashMovementWorkspace", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.request.mockImplementation(async (path: string) => {
      if (path.includes("petty-cash-movements")) return { data: [] };
      if (path.includes("/balance/")) return { data: { balance: "12.00" } };
      if (path.includes("/accounts/")) return { data: [{ id: "acct-1", code: "1010", name: "Cash", is_active: true, is_postable: true }] };
      if (path.includes("/periods/")) return { data: [{ id: "period-1", name: "June", starts_on: "2026-06-01", ends_on: "2026-06-30", status: "open" }] };
      return { data: {} };
    });
  });

  it("loads the posted balance and creates a controlled movement draft", async () => {
    render(<FinancePettyCashMovementWorkspace fundId="fund-1" canView canCreate canSubmit canApprove canReject canPost />);
    expect(await screen.findByText("Posted balance: 12.00")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Open financial period"), { target: { value: "period-1" } });
    fireEvent.change(screen.getByLabelText("Counterpart / variance account"), { target: { value: "acct-1" } });
    fireEvent.change(screen.getByLabelText("Amount"), { target: { value: "8.50" } });
    fireEvent.change(screen.getByLabelText("Description"), { target: { value: "Test fund issue" } });
    fireEvent.click(screen.getByRole("button", { name: "Create draft" }));
    await waitFor(() => expect(api.request).toHaveBeenCalledWith(
      "/finance/petty-cash-movements/",
      expect.objectContaining({ method: "POST", body: expect.stringContaining('"amount":"8.50"') }),
    ));
  });
});
