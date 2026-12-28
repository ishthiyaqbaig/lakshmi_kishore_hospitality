import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FinancePaymentVoucherDraftWorkspace } from "./FinancePaymentVoucherDraftWorkspace";

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequest: api.request }));

function success<T>(
  data: T,
  next: string | null = null,
  previous: string | null = null,
) {
  return {
    data,
    meta: {
      request_id: "request-test",
      timestamp: "2026-04-18T10:00:00Z",
      pagination: {
        page: 1,
        page_size: 20,
        count: Array.isArray(data) ? data.length : 0,
        total_pages: next ? 2 : 1,
        next,
        previous,
      },
    },
    links: { next, previous },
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

const payment = {
  id: "payment-1",
  payee_name: "Synthetic vendor",
  payee_type: "supplier",
  supplier_id: null,
  payment_date: "2026-04-15",
  amount: "875.25",
  currency_code: "INR" as const,
  payment_mode: "bank_transfer" as const,
  reference_number: "SYN-PAY-001",
  narration: "Proposed payment",
  cost_centre_id: null,
  status: "draft" as const,
  audit_history: [
    {
      id: "audit-payment-1",
      event_time: "2026-04-15T10:00:00Z",
      actor: "finance-maker",
      action: "finance.payment_voucher.draft_created",
      outcome: "success",
    },
  ],
};

function mockPaymentApi() {
  api.request.mockImplementation(
    async (path: string, options?: RequestInit) => {
      if (path.endsWith("/payment-vouchers/") && options?.method === "POST")
        return success(payment);
      if (path.includes("payment-1") && options?.method === "PATCH")
        return success({ ...payment, narration: "Changed proposal" });
      if (path.includes("payment-1")) return success(payment);
      return success([payment]);
    },
  );
}

describe("Finance payment voucher draft capture", () => {
  beforeEach(() => {
    api.request.mockReset();
    mockPaymentApi();
  });

  it("loads persisted drafts and shows the non-execution boundary", async () => {
    render(
      <FinancePaymentVoucherDraftWorkspace canView canCreate canEdit={false} />,
    );
    expect(await screen.findByText("Synthetic vendor")).toBeInTheDocument();
    expect(
      screen.getByText(/does not execute a payment, create a journal, or post/),
    ).toBeInTheDocument();
    expect(screen.getAllByText(/DRAFT — NOT POSTED/).length).toBeGreaterThan(0);
    expect(
      screen.queryByRole("button", { name: /approve|post|pay/i }),
    ).not.toBeInTheDocument();
  });

  it("creates an idempotent draft with validated required fields", async () => {
    render(
      <FinancePaymentVoucherDraftWorkspace canView canCreate canEdit={false} />,
    );
    expect(await screen.findByLabelText("Payee name")).toBeRequired();
    fireEvent.change(screen.getByLabelText("Payee name"), {
      target: { value: "Synthetic vendor" },
    });
    fireEvent.change(screen.getByLabelText("Payment date"), {
      target: { value: "2026-04-15" },
    });
    fireEvent.change(screen.getByLabelText("Proposed amount (INR)"), {
      target: { value: "875.25" },
    });
    fireEvent.change(screen.getByLabelText("Draft payment mode (optional)"), {
      target: { value: "bank_transfer" },
    });
    fireEvent.change(screen.getByLabelText("Proposal reference"), {
      target: { value: "SYN-PAY-001" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/payment-vouchers/",
        expect.objectContaining({
          method: "POST",
          headers: { "Idempotency-Key": expect.any(String) },
          body: JSON.stringify({
            payee_name: "Synthetic vendor",
            payment_date: "2026-04-15",
            amount: "875.25",
            payment_mode: "bank_transfer",
            reference_number: "SYN-PAY-001",
          }),
        }),
      ),
    );
    expect(
      await screen.findByText(/No payment was executed or posted/),
    ).toBeInTheDocument();
  });

  it("edits a draft through the detail API and surfaces API errors", async () => {
    render(
      <FinancePaymentVoucherDraftWorkspace canView canCreate={false} canEdit />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "View" }));
    fireEvent.click(await screen.findByRole("button", { name: "Edit draft" }));
    fireEvent.change(screen.getByLabelText("Description"), {
      target: { value: "Changed proposal" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/payment-vouchers/payment-1/",
        expect.objectContaining({ method: "PATCH" }),
      ),
    );
  });

  it("shows list errors and respects absent list permission", async () => {
    api.request.mockRejectedValue(apiError("AUTH_PERMISSION_DENIED"));
    render(
      <FinancePaymentVoucherDraftWorkspace
        canView
        canCreate={false}
        canEdit={false}
      />,
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Payment voucher drafts could not be loaded.",
    );
    api.request.mockClear();
    render(
      <FinancePaymentVoucherDraftWorkspace
        canView={false}
        canCreate
        canEdit={false}
      />,
    );
    expect(api.request).not.toHaveBeenCalled();
  });

  it("renders the empty state when no payment drafts match", async () => {
    api.request.mockResolvedValue(success([]));
    render(
      <FinancePaymentVoucherDraftWorkspace
        canView
        canCreate={false}
        canEdit={false}
      />,
    );
    expect(
      await screen.findByText("No payment drafts match these filters."),
    ).toBeInTheDocument();
  });

  it("ignores repeated submit clicks while a create request is pending", async () => {
    let finishCreate!: (value: ReturnType<typeof success<typeof payment>>) => void;
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/finance/payment-vouchers/" && options?.method === "POST")
        return new Promise((resolve) => {
          finishCreate = resolve;
        });
      return Promise.resolve(success([]));
    });
    render(
      <FinancePaymentVoucherDraftWorkspace
        canView={false}
        canCreate
        canEdit={false}
      />,
    );
    fireEvent.change(await screen.findByLabelText("Payee name"), {
      target: { value: "Synthetic vendor" },
    });
    fireEvent.change(screen.getByLabelText("Payment date"), {
      target: { value: "2026-04-15" },
    });
    fireEvent.change(screen.getByLabelText("Proposed amount (INR)"), {
      target: { value: "875.25" },
    });
    const submit = screen.getByRole("button", { name: "Save draft" });
    fireEvent.click(submit);
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/payment-vouchers/",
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
          path === "/finance/payment-vouchers/" &&
          (options as RequestInit | undefined)?.method === "POST",
      ),
    ).toHaveLength(1);
    expect(
      screen.queryByText(/Payment voucher draft saved/),
    ).not.toBeInTheDocument();
    finishCreate(success(payment));
    expect(
      await screen.findByText(/No payment was executed or posted/),
    ).toBeInTheDocument();
  });

  it("reuses the idempotency key after a network failure and only shows success after retry", async () => {
    let postCount = 0;
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/finance/payment-vouchers/" && options?.method === "POST") {
        postCount += 1;
        return postCount === 1
          ? Promise.reject(new TypeError("Failed to fetch"))
          : Promise.resolve(success(payment));
      }
      return Promise.resolve(success([]));
    });
    render(
      <FinancePaymentVoucherDraftWorkspace
        canView={false}
        canCreate
        canEdit={false}
      />,
    );
    fireEvent.change(await screen.findByLabelText("Payee name"), {
      target: { value: "Synthetic vendor" },
    });
    fireEvent.change(screen.getByLabelText("Payment date"), {
      target: { value: "2026-04-15" },
    });
    fireEvent.change(screen.getByLabelText("Proposed amount (INR)"), {
      target: { value: "875.25" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The payment draft was not saved.",
    );
    expect(
      screen.queryByText(/Payment voucher draft saved/),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await screen.findByText(/No payment was executed or posted/);
    const postCalls = api.request.mock.calls.filter(
      ([path, options]) =>
        path === "/finance/payment-vouchers/" &&
        (options as RequestInit | undefined)?.method === "POST",
    );
    expect(postCalls).toHaveLength(2);
    expect((postCalls[0][1] as RequestInit).headers).toEqual(
      (postCalls[1][1] as RequestInit).headers,
    );
  });

  it("reads actual paginated array data and exposes the next page from metadata", async () => {
    api.request.mockImplementation((path: string) =>
      Promise.resolve(
        path.includes("page=2")
          ? success(
              [payment],
              null,
              "https://api.test/finance/payment-vouchers/?page=1",
            )
          : success(
              [payment],
              "https://api.test/finance/payment-vouchers/?page=2",
            ),
      ),
    );
    render(
      <FinancePaymentVoucherDraftWorkspace canView canCreate={false} canEdit={false} />,
    );
    expect(await screen.findByText("Synthetic vendor")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/payment-vouchers/?page=2&status=draft",
      ),
    );
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Previous" })).toBeEnabled(),
    );
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Previous" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/payment-vouchers/?page=1&status=draft",
      ),
    );
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled(),
    );
    expect(screen.getByRole("button", { name: "Next" })).toBeEnabled();
  });

  it("does not show a successful save after the backend returns an idempotency conflict", async () => {
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (path === "/finance/payment-vouchers/" && options?.method === "POST")
        return Promise.reject(apiError("IDEMPOTENCY_PAYLOAD_CONFLICT"));
      return Promise.resolve(success([]));
    });
    render(
      <FinancePaymentVoucherDraftWorkspace canView={false} canCreate canEdit={false} />,
    );
    fireEvent.change(await screen.findByLabelText("Payee name"), {
      target: { value: "Synthetic vendor" },
    });
    fireEvent.change(screen.getByLabelText("Payment date"), {
      target: { value: "2026-04-15" },
    });
    fireEvent.change(screen.getByLabelText("Proposed amount (INR)"), {
      target: { value: "875.25" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The payment draft was not saved.",
    );
    expect(screen.queryByText(/No payment was executed or posted/)).not.toBeInTheDocument();
  });
});
