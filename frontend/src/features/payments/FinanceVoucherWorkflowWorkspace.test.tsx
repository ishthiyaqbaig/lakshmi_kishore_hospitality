import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FinanceVoucherWorkflowWorkspace } from "./FinanceVoucherWorkflowWorkspace";

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequest: api.request, apiUrl: (path: string) => path }));

describe("FinanceVoucherWorkflowWorkspace", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.request.mockImplementation(async (path: string) => {
      if (path.includes("/finance/vouchers/?")) return { data: [], meta: { pagination: {} } };
      if (path.includes("receipt-vouchers/?")) return { data: [{ id: "receipt-1", received_from: "Patient", received_on: "2026-06-03", amount: "25.00", workflow_status: "draft", finance_voucher_id: null }] };
      if (path.includes("payment-vouchers/?") || path.includes("contra-vouchers/?")) return { data: [] };
      if (path.includes("/finance/accounts/")) return { data: [
        { id: "cash-1", code: "1000", name: "Cash", account_type: "asset", is_active: true, is_postable: true },
        { id: "revenue-1", code: "4000", name: "Revenue", account_type: "revenue", is_active: true, is_postable: true },
      ] };
      if (path.includes("/finance/periods/")) return { data: [{ id: "period-1", name: "June", starts_on: "2026-06-01", ends_on: "2026-06-30", status: "open" }] };
      return { data: {} };
    });
  });

  it("submits a specialized receipt into the shared approval lifecycle", async () => {
    render(<FinanceVoucherWorkflowWorkspace canView canSubmit canApprove canReject canPost canConfigureAuthority={false} canReverse={false} canViewAuthority={false} canEdit canUploadAttachment={false} canViewAttachment={false} />);
    fireEvent.click(await screen.findByRole("button", { name: "Submit" }));
    fireEvent.change(screen.getByLabelText("Open period"), { target: { value: "period-1" } });
    fireEvent.change(screen.getByLabelText("Cash / bank debit account"), { target: { value: "cash-1" } });
    fireEvent.change(screen.getByLabelText("Offset credit account"), { target: { value: "revenue-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Submit for approval" }));
    await waitFor(() => expect(api.request).toHaveBeenCalledWith(
      "/finance/receipt-vouchers/receipt-1/submit/",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ period_id: "period-1", cash_account_id: "cash-1", offset_account_id: "revenue-1" }) }),
    ));
  });
});
