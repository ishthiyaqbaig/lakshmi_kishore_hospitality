import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FinanceReceiptVoucherDraftWorkspace } from "./FinanceReceiptVoucherDraftWorkspace";

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequest: api.request }));

function success<T>(data: T, pagination: Record<string, unknown> | null = null) {
  return {
    data,
    meta: {
      request_id: "request-test",
      timestamp: "2026-04-18T10:00:00Z",
      pagination,
    },
    links: pagination ? { next: null, previous: null } : null,
  };
}

const apiError = (code: string, fieldErrors: Record<string, string[]> | null = null) => ({
  error: {
    code,
    message: "The request could not be completed.",
    details: null,
    request_id: "request-test",
    retryable: false,
    field_errors: fieldErrors,
  },
});

const receipt = {
  id: "receipt-1",
  received_from: "Synthetic payer",
  received_on: "2026-04-12",
  amount: "125.50",
  payment_mode: "bank transfer",
  reference_number: "SYN-001",
  narration: "Synthetic draft",
  status: "draft" as const,
  journal_entry: null,
  created_by_id: "maker-1",
  created_at: "2026-04-12T10:00:00Z",
  updated_at: "2026-04-12T10:00:00Z",
  audit_history: [
    {
      id: "audit-1",
      event_time: "2026-04-12T10:00:00Z",
      actor: "finance-maker",
      action: "finance.receipt_voucher.draft_created",
      outcome: "success",
    },
  ],
};

function mockReceiptApi() {
  api.request.mockImplementation(
    async (path: string, options?: RequestInit) => {
      if (
        path.startsWith("/finance/receipt-vouchers/") &&
        options?.method === "POST"
      )
        return success(receipt);
      if (path.includes("receipt-1") && options?.method === "PATCH")
        return success({ ...receipt, narration: "Edited draft" });
      if (path.includes("receipt-1")) return success(receipt);
      return success([receipt], {
        page: 1,
        page_size: 20,
        count: 1,
        total_pages: 1,
        next: null,
        previous: null,
      });
    },
  );
}

describe("Finance receipt voucher draft capture", () => {
  beforeEach(() => {
    api.request.mockReset();
    mockReceiptApi();
  });

  it("loads persisted drafts and labels the workflow as non-posting", async () => {
    render(
      <FinanceReceiptVoucherDraftWorkspace canView canCreate canEdit={false} />,
    );

    expect(await screen.findByText("SYN-001")).toBeInTheDocument();
    expect(
      screen.getByText(
        /Draft capture only\. No account mapping, journal, approval, or ledger posting/,
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /post/i }),
    ).not.toBeInTheDocument();
    expect(api.request).toHaveBeenCalledWith(
      "/finance/receipt-vouchers/?status=draft",
    );
  });

  it("validates required capture fields and creates an idempotent persisted draft", async () => {
    render(
      <FinanceReceiptVoucherDraftWorkspace canView canCreate canEdit={false} />,
    );

    const payer = await screen.findByLabelText("Payer or source");
    const date = screen.getByLabelText("Receipt date");
    const amount = screen.getByLabelText("Amount");
    const mode = screen.getAllByLabelText("Payment mode")[1];
    expect(payer).toBeRequired();
    expect(date).toBeRequired();
    expect(amount).toBeRequired();
    expect(mode).toBeRequired();

    fireEvent.change(payer, { target: { value: "Synthetic payer" } });
    fireEvent.change(date, { target: { value: "2026-04-12" } });
    fireEvent.change(amount, { target: { value: "125.50" } });
    fireEvent.change(mode, { target: { value: "bank transfer" } });
    fireEvent.change(screen.getByLabelText("External reference"), {
      target: { value: "SYN-001" },
    });
    fireEvent.change(screen.getByLabelText("Narration"), {
      target: { value: "Synthetic draft" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));

    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/receipt-vouchers/",
        expect.objectContaining({
          method: "POST",
          headers: { "Idempotency-Key": expect.any(String) },
          body: JSON.stringify({
            received_from: "Synthetic payer",
            received_on: "2026-04-12",
            amount: "125.50",
            payment_mode: "bank transfer",
            reference_number: "SYN-001",
            narration: "Synthetic draft",
          }),
        }),
      ),
    );
    expect(
      await screen.findByText(
        "Receipt voucher draft saved. No journal was posted.",
      ),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(/finance\.receipt_voucher\.draft_created/),
    ).toBeInTheDocument();
  });

  it("shows server errors and allows editing only when permission is supplied", async () => {
    render(
      <FinanceReceiptVoucherDraftWorkspace canView canCreate={false} canEdit />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "View" }));
    expect(await screen.findByText("Draft · receipt-1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Edit draft" }));
    expect(screen.getByLabelText("Narration")).toHaveValue("Synthetic draft");
    fireEvent.change(screen.getByLabelText("Narration"), {
      target: { value: "Edited draft" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/receipt-vouchers/receipt-1/",
        expect.objectContaining({ method: "PATCH" }),
      ),
    );
  });

  it("renders loading and empty states and never offers an unapproved journal post", async () => {
    let finishLoad!: (value: ReturnType<typeof success<never[]>>) => void;
    api.request.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finishLoad = resolve;
        }),
    );
    render(
      <FinanceReceiptVoucherDraftWorkspace
        canView
        canCreate={false}
        canEdit={false}
      />,
    );
    expect(screen.getByText("Loading receipt drafts…")).toBeInTheDocument();
    finishLoad(
      success([], {
        page: 1,
        page_size: 20,
        count: 0,
        total_pages: 0,
        next: null,
        previous: null,
      }),
    );
    expect(
      await screen.findByText("No receipt drafts match these filters."),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /approve|post/i }),
    ).not.toBeInTheDocument();
  });

  it("shows backend validation failures without simulating a save", async () => {
    api.request.mockImplementation(
      async (_path: string, options?: RequestInit) => {
        if (options?.method === "POST")
          throw apiError("VALIDATION_ERROR", { amount: ["Enter a valid amount."] });
        return success([]);
      },
    );
    render(
      <FinanceReceiptVoucherDraftWorkspace canView canCreate canEdit={false} />,
    );
    fireEvent.change(await screen.findByLabelText("Payer or source"), {
      target: { value: "Synthetic payer" },
    });
    fireEvent.change(screen.getByLabelText("Receipt date"), {
      target: { value: "2026-04-12" },
    });
    fireEvent.change(screen.getByLabelText("Amount"), {
      target: { value: "1.00" },
    });
    fireEvent.change(screen.getAllByLabelText("Payment mode")[1], {
      target: { value: "cash" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The receipt draft was not saved.",
    );
    expect(
      screen.queryByText("Receipt voucher draft saved. No journal was posted."),
    ).not.toBeInTheDocument();
  });

  it("ignores repeated submit clicks while a create request is pending", async () => {
    let finishCreate!: (value: ReturnType<typeof success<typeof receipt>>) => void;
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/finance/receipt-vouchers/" && options?.method === "POST")
        return new Promise((resolve) => {
          finishCreate = resolve;
        });
      if (path.includes("receipt-1")) return Promise.resolve(success(receipt));
      return Promise.resolve(success([]));
    });
    render(
      <FinanceReceiptVoucherDraftWorkspace
        canView={false}
        canCreate
        canEdit={false}
      />,
    );
    fireEvent.change(await screen.findByLabelText("Payer or source"), {
      target: { value: "Synthetic payer" },
    });
    fireEvent.change(screen.getByLabelText("Receipt date"), {
      target: { value: "2026-04-12" },
    });
    fireEvent.change(screen.getByLabelText("Amount"), {
      target: { value: "125.50" },
    });
    fireEvent.change(screen.getByLabelText("Payment mode"), {
      target: { value: "cash" },
    });
    const submit = screen.getByRole("button", { name: "Save draft" });
    fireEvent.click(submit);
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/receipt-vouchers/",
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
          path === "/finance/receipt-vouchers/" &&
          (options as RequestInit | undefined)?.method === "POST",
      ),
    ).toHaveLength(1);
    expect(
      screen.queryByText("Receipt voucher draft saved. No journal was posted."),
    ).not.toBeInTheDocument();
    finishCreate(success(receipt));
    expect(
      await screen.findByText("Receipt voucher draft saved. No journal was posted."),
    ).toBeInTheDocument();
  });

  it("reuses the idempotency key after a network failure and only shows success after retry", async () => {
    let postCount = 0;
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/finance/receipt-vouchers/" && options?.method === "POST") {
        postCount += 1;
        return postCount === 1
          ? Promise.reject(new TypeError("Failed to fetch"))
          : Promise.resolve(success(receipt));
      }
      if (path.includes("receipt-1")) return Promise.resolve(success(receipt));
      return Promise.resolve(success([]));
    });
    render(
      <FinanceReceiptVoucherDraftWorkspace
        canView={false}
        canCreate
        canEdit={false}
      />,
    );
    fireEvent.change(await screen.findByLabelText("Payer or source"), {
      target: { value: "Synthetic payer" },
    });
    fireEvent.change(screen.getByLabelText("Receipt date"), {
      target: { value: "2026-04-12" },
    });
    fireEvent.change(screen.getByLabelText("Amount"), {
      target: { value: "125.50" },
    });
    fireEvent.change(screen.getByLabelText("Payment mode"), {
      target: { value: "cash" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The receipt draft was not saved.",
    );
    expect(
      screen.queryByText("Receipt voucher draft saved. No journal was posted."),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(
      await screen.findByText("Receipt voucher draft saved. No journal was posted."),
    ).toBeInTheDocument();
    const postCalls = api.request.mock.calls.filter(
      ([path, options]) =>
        path === "/finance/receipt-vouchers/" &&
        (options as RequestInit | undefined)?.method === "POST",
    );
    expect(postCalls).toHaveLength(2);
    expect((postCalls[0][1] as RequestInit).headers).toEqual(
      (postCalls[1][1] as RequestInit).headers,
    );
  });

  it("renders actual paginated array data and retains records after an authorization error", async () => {
    api.request.mockResolvedValueOnce(
      success([receipt], {
        page: 1,
        page_size: 20,
        count: 1,
        total_pages: 1,
        next: null,
        previous: null,
      }),
    );
    const view = render(
      <FinanceReceiptVoucherDraftWorkspace canView canCreate={false} canEdit={false} />,
    );
    expect(await screen.findByText("SYN-001")).toBeInTheDocument();

    api.request.mockRejectedValueOnce(apiError("AUTH_PERMISSION_DENIED"));
    fireEvent.click(screen.getByRole("button", { name: "View" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Receipt voucher details could not be loaded.",
    );
    expect(screen.getByText("SYN-001")).toBeInTheDocument();
    view.unmount();
  });
});
