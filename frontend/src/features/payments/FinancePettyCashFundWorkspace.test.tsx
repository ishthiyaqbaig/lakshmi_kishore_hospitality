import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FinancePettyCashFundWorkspace } from "./FinancePettyCashFundWorkspace";

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequest: api.request }));

const fund = {
  id: "fund-1",
  code: "WARD-A",
  name: "Ward A fund",
  is_active: true,
  ledger_account: null,
  ledger_account_code: null,
  cost_centre: null,
  cost_centre_code: null,
};
const success = (data: unknown) => ({
  data,
  meta: { pagination: null },
  links: null,
});

describe("Finance petty cash fund register", () => {
  beforeEach(() => {
    api.request.mockReset();
    api.request.mockResolvedValue(success([fund]));
  });

  it("creates a named fund and reloads the register", async () => {
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/finance/petty-cash-funds/" && options?.method === "POST")
        return Promise.resolve(success(fund));
      return Promise.resolve(success([fund]));
    });
    render(<FinancePettyCashFundWorkspace canView canConfigure />);
    fireEvent.change(screen.getByLabelText("Fund code"), {
      target: { value: "WARD-A" },
    });
    fireEvent.change(screen.getByLabelText("Fund name"), {
      target: { value: "Ward A fund" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create fund" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/petty-cash-funds/",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            code: "WARD-A",
            name: "Ward A fund",
            ledger_account: null,
            cost_centre: null,
          }),
        }),
      ),
    );
    expect(
      await screen.findByText(/Cash balances, issues, claims/),
    ).toBeInTheDocument();
  });

  it("deactivates a fund through its audited detail endpoint", async () => {
    api.request.mockImplementation((_path: string, options?: RequestInit) =>
      Promise.resolve(
        options?.method === "PATCH"
          ? success({ ...fund, is_active: false })
          : success([fund]),
      ),
    );
    render(<FinancePettyCashFundWorkspace canView canConfigure />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit fund" }));
    fireEvent.change(screen.getByLabelText("Name for Ward A fund"), {
      target: { value: "Ward A secure fund" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/petty-cash-funds/fund-1/",
        expect.objectContaining({
          method: "PATCH",
          body: JSON.stringify({ code: "WARD-A", name: "Ward A secure fund" }),
        }),
      ),
    );
    api.request.mockClear();
    api.request.mockImplementation((_path: string, options?: RequestInit) =>
      Promise.resolve(
        options?.method === "PATCH"
          ? success({ ...fund, is_active: false })
          : success([fund]),
      ),
    );
    await screen.findByRole("button", { name: "Deactivate" });
    fireEvent.click(await screen.findByRole("button", { name: "Deactivate" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/petty-cash-funds/fund-1/",
        expect.objectContaining({
          method: "PATCH",
          body: JSON.stringify({ is_active: false }),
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
