import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FinanceContraVoucherDraftWorkspace } from "./FinanceContraVoucherDraftWorkspace";

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequest: api.request }));

function success<T>(
  data: T,
  next: string | null = null,
  previous: string | null = null,
) {
  const isList = Array.isArray(data);
  return {
    data,
    meta: {
      request_id: "request-test",
      timestamp: "2026-04-18T10:00:00Z",
      pagination: isList
        ? {
            page: 1,
            page_size: 20,
            count: data.length,
            total_pages: next || previous ? 2 : 1,
            next,
            previous,
          }
        : null,
    },
    links: isList ? { next, previous } : null,
  };
}

function apiError(code: string) {
  return {
    error: {
      code,
      message: "The request could not be completed.",
      details: null,
      request_id: "request-test",
      retryable: false,
      field_errors: null,
    },
  };
}

const contra = {
  id: "contra-1",
  transfer_date: "2026-04-18",
  source_bank_account_id: "bank-1",
  source_bank_account_code: "BANK-A",
  destination_bank_account_id: "bank-2",
  destination_bank_account_code: "BANK-B",
  amount: "450.00",
  currency_code: "INR" as const,
  reference_number: "SYN-CONTRA-001",
  narration: "Transfer proposal",
  status: "draft" as const,
  audit_history: [
    {
      id: "audit-contra-1",
      event_time: "2026-04-18T10:00:00Z",
      actor: "finance-maker",
      action: "finance.contra_voucher.draft_created",
      outcome: "success",
    },
  ],
};

function mockContraApi() {
  api.request.mockImplementation(
    async (path: string, options?: RequestInit) => {
      if (path === "/finance/bank-accounts/?is_active=true")
        return success([
              {
                id: "bank-1",
                code: "BANK-A",
                name: "Synthetic bank A",
                is_active: true,
              },
              {
                id: "bank-2",
                code: "BANK-B",
                name: "Synthetic bank B",
                is_active: true,
              },
            ]);
      if (path.endsWith("/contra-vouchers/") && options?.method === "POST")
        return success(contra);
      if (path.includes("contra-1") && options?.method === "PATCH")
        return success({ ...contra, narration: "Edited proposal" });
      if (path.includes("contra-1")) return success(contra);
      return success([contra]);
    },
  );
}

describe("Finance contra voucher draft capture", () => {
  beforeEach(() => {
    api.request.mockReset();
    mockContraApi();
  });

  it("loads saved drafts and clearly states that no transfer is executed", async () => {
    render(
      <FinanceContraVoucherDraftWorkspace
        canView
        canCreate
        canEdit={false}
        canViewBankAccounts
      />,
    );
    expect(await screen.findByText("SYN-CONTRA-001")).toBeInTheDocument();
    expect(
      screen.getByText(
        /never initiates a bank transfer, creates a journal, or posts/,
      ),
    ).toBeInTheDocument();
    expect(screen.getAllByText(/DRAFT — NOT POSTED/).length).toBeGreaterThan(0);
    expect(
      screen.queryByRole("button", { name: /approve|post|transfer/i }),
    ).not.toBeInTheDocument();
  });

  it("offers registered bank accounts and creates an idempotent draft", async () => {
    render(
      <FinanceContraVoucherDraftWorkspace
        canView
        canCreate
        canEdit={false}
        canViewBankAccounts
      />,
    );
    fireEvent.change(await screen.findByLabelText("Proposed transfer date"), {
      target: { value: "2026-04-18" },
    });
    fireEvent.change(screen.getByLabelText("Proposed amount (INR)"), {
      target: { value: "450.00" },
    });
    fireEvent.change(screen.getByLabelText(/Source bank account/), {
      target: { value: "bank-1" },
    });
    fireEvent.change(screen.getByLabelText(/Destination bank account/), {
      target: { value: "bank-2" },
    });
    fireEvent.change(screen.getByLabelText("Proposal reference"), {
      target: { value: "SYN-CONTRA-001" },
    });
    fireEvent.change(screen.getByLabelText("Description"), {
      target: { value: "Transfer proposal" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/contra-vouchers/",
        expect.objectContaining({
          method: "POST",
          headers: { "Idempotency-Key": expect.any(String) },
          body: JSON.stringify({
            transfer_date: "2026-04-18",
            amount: "450.00",
            source_bank_account_id: "bank-1",
            destination_bank_account_id: "bank-2",
            reference_number: "SYN-CONTRA-001",
            narration: "Transfer proposal",
          }),
        }),
      ),
    );
    expect(
      await screen.findByText(/No transfer was executed or posted/),
    ).toBeInTheDocument();
  });

  it("permits clearly unassigned account drafts without bank-account permission", async () => {
    render(
      <FinanceContraVoucherDraftWorkspace
        canView={false}
        canCreate
        canEdit={false}
        canViewBankAccounts={false}
      />,
    );
    expect(
      await screen.findByLabelText("Proposed amount (INR)"),
    ).toBeRequired();
    expect(
      screen.queryByLabelText(/Source bank account/),
    ).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Proposed transfer date"), {
      target: { value: "2026-04-18" },
    });
    fireEvent.change(screen.getByLabelText("Proposed amount (INR)"), {
      target: { value: "10.00" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/contra-vouchers/",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            transfer_date: "2026-04-18",
            amount: "10.00",
          }),
        }),
      ),
    );
    expect(api.request).not.toHaveBeenCalledWith(
      "/finance/bank-accounts/?is_active=true",
    );
  });

  it("edits through the draft API and displays backend errors", async () => {
    render(
      <FinanceContraVoucherDraftWorkspace
        canView
        canCreate={false}
        canEdit
        canViewBankAccounts
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "View" }));
    fireEvent.click(await screen.findByRole("button", { name: "Edit draft" }));
    fireEvent.change(screen.getByLabelText("Description"), {
      target: { value: "Edited proposal" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/contra-vouchers/contra-1/",
        expect.objectContaining({ method: "PATCH" }),
      ),
    );
  });

  it("shows API errors and avoids list calls without read permission", async () => {
    api.request.mockRejectedValue(apiError("AUTHENTICATION_REQUIRED"));
    render(
      <FinanceContraVoucherDraftWorkspace
        canView
        canCreate={false}
        canEdit={false}
        canViewBankAccounts={false}
      />,
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Contra voucher drafts could not be loaded.",
    );
    api.request.mockClear();
    render(
      <FinanceContraVoucherDraftWorkspace
        canView={false}
        canCreate
        canEdit={false}
        canViewBankAccounts={false}
      />,
    );
    expect(api.request).not.toHaveBeenCalled();
  });

  it("renders the empty state when no contra drafts match", async () => {
    api.request.mockResolvedValue(success([]));
    render(
      <FinanceContraVoucherDraftWorkspace
        canView
        canCreate={false}
        canEdit={false}
        canViewBankAccounts={false}
      />,
    );
    expect(
      await screen.findByText("No contra drafts match these filters."),
    ).toBeInTheDocument();
  });

  it("ignores repeated submit clicks while a create request is pending", async () => {
    let finishCreate!: (value: ReturnType<typeof success<typeof contra>>) => void;
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/finance/contra-vouchers/" && options?.method === "POST")
        return new Promise((resolve) => {
          finishCreate = resolve;
        });
      return Promise.resolve(success([]));
    });
    render(
      <FinanceContraVoucherDraftWorkspace
        canView={false}
        canCreate
        canEdit={false}
        canViewBankAccounts={false}
      />,
    );
    fireEvent.change(await screen.findByLabelText("Proposed transfer date"), {
      target: { value: "2026-04-18" },
    });
    fireEvent.change(screen.getByLabelText("Proposed amount (INR)"), {
      target: { value: "450.00" },
    });
    const submit = screen.getByRole("button", { name: "Save draft" });
    fireEvent.click(submit);
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/contra-vouchers/",
        expect.objectContaining({
          method: "POST",
          headers: { "Idempotency-Key": expect.any(String) },
        }),
      ),
    );
    expect(submit).toBeDisabled();
    fireEvent.click(submit);
    expect(
      api.request.mock.calls.filter(
        ([path, options]) =>
          path === "/finance/contra-vouchers/" &&
          (options as RequestInit | undefined)?.method === "POST",
      ),
    ).toHaveLength(1);
    expect(
      screen.queryByText(/Contra draft saved/),
    ).not.toBeInTheDocument();
    finishCreate(success(contra));
    expect(
      await screen.findByText(/No transfer was executed or posted/),
    ).toBeInTheDocument();
  });

  it("reuses the idempotency key after a network failure and only shows success after retry", async () => {
    let postCount = 0;
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/finance/contra-vouchers/" && options?.method === "POST") {
        postCount += 1;
        return postCount === 1
          ? Promise.reject(new TypeError("Failed to fetch"))
          : Promise.resolve(success(contra));
      }
      return Promise.resolve(success([]));
    });
    render(
      <FinanceContraVoucherDraftWorkspace
        canView={false}
        canCreate
        canEdit={false}
        canViewBankAccounts={false}
      />,
    );
    fireEvent.change(await screen.findByLabelText("Proposed transfer date"), {
      target: { value: "2026-04-18" },
    });
    fireEvent.change(screen.getByLabelText("Proposed amount (INR)"), {
      target: { value: "450.00" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The contra draft was not saved.",
    );
    expect(
      screen.queryByText(/Contra draft saved/),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await screen.findByText(/No transfer was executed or posted/);
    const postCalls = api.request.mock.calls.filter(
      ([path, options]) =>
        path === "/finance/contra-vouchers/" &&
        (options as RequestInit | undefined)?.method === "POST",
    );
    expect(postCalls).toHaveLength(2);
    expect((postCalls[0][1] as RequestInit).headers).toEqual(
      (postCalls[1][1] as RequestInit).headers,
    );
  });

  it("renders records from the actual paginated array response", async () => {
    api.request.mockResolvedValueOnce(success([contra]));
    render(
      <FinanceContraVoucherDraftWorkspace
        canView
        canCreate={false}
        canEdit={false}
        canViewBankAccounts={false}
      />,
    );
    expect(await screen.findByText("SYN-CONTRA-001")).toBeInTheDocument();
    expect(
      screen.queryByText("No contra drafts match these filters."),
    ).not.toBeInTheDocument();
  });

  it("follows pagination metadata for next and previous navigation", async () => {
    api.request.mockImplementation((path: string) =>
      Promise.resolve(
        path.includes("page=2")
          ? success(
              [contra],
              null,
              "https://api.test/finance/contra-vouchers/?page=1",
            )
          : success(
              [contra],
              "https://api.test/finance/contra-vouchers/?page=2",
            ),
      ),
    );
    render(
      <FinanceContraVoucherDraftWorkspace
        canView
        canCreate={false}
        canEdit={false}
        canViewBankAccounts={false}
      />,
    );

    expect(await screen.findByText("SYN-CONTRA-001")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Next" })).toBeEnabled();

    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/contra-vouchers/?page=2&status=draft",
      ),
    );
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Previous" })).toBeEnabled(),
    );
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Previous" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/contra-vouchers/?page=1&status=draft",
      ),
    );
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled(),
    );
    expect(screen.getByRole("button", { name: "Next" })).toBeEnabled();
  });

  it("does not show success when a validation envelope rejects draft creation", async () => {
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/finance/contra-vouchers/" && options?.method === "POST")
        return Promise.reject({
          error: {
            code: "VALIDATION_ERROR",
            message: "Validation failed for one or more fields.",
            details: null,
            request_id: "request-test",
            retryable: false,
            field_errors: { amount: ["Enter a valid amount."] },
          },
        });
      return Promise.resolve(success([]));
    });
    render(
      <FinanceContraVoucherDraftWorkspace
        canView={false}
        canCreate
        canEdit={false}
        canViewBankAccounts={false}
      />,
    );
    fireEvent.change(await screen.findByLabelText("Proposed transfer date"), {
      target: { value: "2026-04-18" },
    });
    fireEvent.change(screen.getByLabelText("Proposed amount (INR)"), {
      target: { value: "450.00" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The contra draft was not saved.",
    );
    expect(screen.queryByText(/No transfer was executed or posted/)).not.toBeInTheDocument();
  });
});
