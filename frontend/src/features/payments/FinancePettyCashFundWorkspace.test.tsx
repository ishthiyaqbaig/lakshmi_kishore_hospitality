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
          body: JSON.stringify({ code: "WARD-A", name: "Ward A fund" }),
        }),
      ),
    );
    expect(
      await screen.findByText(/No balance or cash movement was recorded/),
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
});
