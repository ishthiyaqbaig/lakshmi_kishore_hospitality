import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FinanceAdjustmentWorkspace } from "./FinanceAdjustmentWorkspace";

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequest: api.request }));

const permissions = [
  { module_code: "FR-FIN", resource_code: "journal_entry", action: "view" },
  { module_code: "FR-FIN", resource_code: "journal_entry", action: "create" },
  { module_code: "FR-FIN", resource_code: "journal_entry", action: "submit" },
  { module_code: "FR-FIN", resource_code: "account", action: "view" },
  { module_code: "FR-FIN", resource_code: "period", action: "view" },
];

describe("FinanceAdjustmentWorkspace", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.request.mockImplementation(async (path: string) => {
      if (path.startsWith("/finance/accounts/"))
        return {
          data: [
            {
              id: "account-debit",
              code: "100",
              name: "Asset",
              is_active: true,
              is_postable: true,
            },
            {
              id: "account-credit",
              code: "400",
              name: "Revenue",
              is_active: true,
              is_postable: true,
            },
          ],
        };
      if (path.startsWith("/finance/periods/"))
        return {
          data: [
            {
              id: "period-open",
              name: "Open period",
              starts_on: "2026-04-01",
              ends_on: "2027-03-31",
              status: "open",
            },
          ],
        };
      if (path.startsWith("/finance/adjustments/"))
        return { data: { results: [] } };
      return { data: {} };
    });
  });

  it("creates a reasoned draft against an open period", async () => {
    render(
      <FinanceAdjustmentWorkspace permissions={permissions} userId="maker-1" />,
    );
    fireEvent.change(await screen.findByLabelText("Adjustment number"), {
      target: { value: "ADJ-1" },
    });
    fireEvent.change(screen.getByLabelText("Unique adjustment reference"), {
      target: { value: "ADJ-REF-1" },
    });
    fireEvent.change(screen.getByLabelText("Adjustment date"), {
      target: { value: "2026-04-20" },
    });
    fireEvent.change(screen.getByLabelText("Reason"), {
      target: { value: "Correct a prior posting" },
    });
    fireEvent.change(screen.getByLabelText("Description"), {
      target: { value: "Prior period correction" },
    });
    fireEvent.change(screen.getByLabelText("Amount (INR)"), {
      target: { value: "125.00" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Save adjustment draft" }),
    );
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/adjustments/",
        expect.objectContaining({ method: "POST" }),
      ),
    );
    const request = api.request.mock.calls.find(
      ([path]) => path === "/finance/adjustments/",
    );
    const body = JSON.parse(request?.[1]?.body ?? "{}");
    expect(body.adjustment_reason).toBe("Correct a prior posting");
    expect(body.lines).toHaveLength(2);
    expect(body.lines[0].debit).toBe("125.00");
    expect(body.lines[1].credit).toBe("125.00");
  });
});
