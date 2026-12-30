import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FinancePettyCashFundWorkspace } from "./FinancePettyCashFundWorkspace";

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequest: api.request }));

const fund = {
  id: "fund-1",
  code: "WARD-A",
  name: "Ward A",
  cash_account: null,
  cash_account_code: null,
  cost_centre: null,
  cost_centre_code: null,
  is_active: true,
  ledger_account: null,
  ledger_account_code: null,
  cost_centre: null,
  cost_centre_code: null,
};

describe("FinancePettyCashFundWorkspace", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.request.mockImplementation(async (path: string) => {
      if (path.startsWith("/finance/petty-cash-funds/"))
        return { data: [fund] };
      if (path.startsWith("/finance/accounts/"))
        return {
          data: [
            {
              id: "cash-1",
              code: "1010",
              name: "Cash on hand",
              account_type: "asset",
              is_active: true,
              is_postable: true,
            },
          ],
        };
      if (path.startsWith("/finance/cost-centres/"))
        return {
          data: [
            { id: "centre-1", code: "WARD", name: "Ward", is_active: true },
          ],
        };
      if (path.endsWith("/custodians/")) return { data: [] };
      return { data: { ...fund } };
    });
  });

  it("creates a fund associated with an asset account and cost centre", async () => {
    render(
      <FinancePettyCashFundWorkspace
        canView
        canConfigure
        canViewCustodian={false}
        canConfigureCustodian={false}
      />,
    );
    fireEvent.change(await screen.findByLabelText("Fund code"), {
      target: { value: "WARD-A" },
    });
    fireEvent.change(screen.getByLabelText("Fund name"), {
      target: { value: "Ward A" },
    });
    fireEvent.change(screen.getByLabelText("Cash / asset account"), {
      target: { value: "cash-1" },
    });
    fireEvent.change(screen.getByLabelText("Cost centre"), {
      target: { value: "centre-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create fund" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/petty-cash-funds/",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            code: "WARD-A",
            name: "Ward A",
            cash_account: "cash-1",
            cost_centre: "centre-1",
          }),
        }),
      ),
    );
  });

  it("assigns and revokes a custodian with a reason", async () => {
    api.request.mockImplementation(async (path: string) => {
      if (path === "/finance/petty-cash-funds/?page_size=100")
        return { data: [fund] };
      if (path.startsWith("/finance/accounts/")) return { data: [] };
      if (path.startsWith("/finance/cost-centres/")) return { data: [] };
      if (path.endsWith("/custodians/"))
        return {
          data: [
            {
              id: "assignment-1",
              custodian_name: "Cash Custodian",
              custodian_username: "cash.custodian",
              revoked_at: null,
              revoke_reason: "",
            },
          ],
        };
      return { data: {} };
    });
    render(
      <FinancePettyCashFundWorkspace
        canView
        canConfigure={false}
        canViewCustodian
        canConfigureCustodian
      />,
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Custodian history" }),
    );
    fireEvent.change(await screen.findByLabelText("Active staff user ID"), {
      target: { value: "user-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Assign custodian" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/petty-cash-funds/fund-1/custodians/",
        expect.objectContaining({
          body: JSON.stringify({ custodian_id: "user-1" }),
        }),
      ),
    );
    fireEvent.change(screen.getByLabelText("Custodian revocation reason"), {
      target: { value: "Role changed" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Revoke" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/petty-cash-funds/fund-1/custodians/assignment-1/revoke/",
        expect.objectContaining({
          body: JSON.stringify({ reason: "Role changed" }),
        }),
      ),
    );
  });

  it("assigns and revokes a custodian while retaining assignment history", async () => {
    const assignment = {
      id: "assignment-1",
      custodian: "staff-1",
      custodian_username: "staff.one",
      custodian_name: "Staff One",
      is_active: true,
      revoked_at: null,
      revocation_reason: "",
      created_at: "2026-01-01T00:00:00Z",
    };
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (path.endsWith("/custodians/") && options?.method === "POST")
        return Promise.resolve(success(assignment));
      if (path.endsWith("/revoke/"))
        return Promise.resolve(
          success({
            ...assignment,
            is_active: false,
            revoked_at: "2026-01-02T00:00:00Z",
            revocation_reason: "Role changed",
          }),
        );
      if (path.endsWith("/custodians/"))
        return Promise.resolve(success([assignment]));
      return Promise.resolve(success([fund]));
    });
    render(
      <FinancePettyCashFundWorkspace
        canView
        canConfigure
        canViewCustodians
        canAssignCustodians
        canRevokeCustodians
      />,
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Load custodian history" }),
    );
    fireEvent.change(await screen.findByLabelText("Custodian user ID"), {
      target: { value: "staff-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Assign custodian" }));
    await screen.findByText(/Staff One/);
    fireEvent.change(screen.getByLabelText("Revocation reason for staff.one"), {
      target: { value: "Role changed" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Revoke" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/petty-cash-funds/fund-1/custodians/assignment-1/revoke/",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({ reason: "Role changed" }),
        }),
      ),
    );
  });
});
