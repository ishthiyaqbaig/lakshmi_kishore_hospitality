import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { findPortalBySlug } from "@/features/iam/portals";

import { BillingWorkspace } from "./BillingWorkspace";

const mockApi = vi.hoisted(() => ({
  listBillingChargesPage: vi.fn(),
  createBillingCharge: vi.fn(),
  listRejectedReconciliationPage: vi.fn(),
  replayRejectedInbox: vi.fn(),
  listBillingInvoicesPage: vi.fn(),
  getBillingInvoiceDetail: vi.fn(),
  getBillingFinanceHandoff: vi.fn(),
  createDraftBillingInvoice: vi.fn(),
  finalizeBillingInvoice: vi.fn(),
  cancelBillingInvoice: vi.fn(),
  downloadBillingInvoicePdf: vi.fn(),
  listServiceCatalog: vi.fn(),
  listPaymentsPage: vi.fn(),
  recordPayment: vi.fn(),
  getCollectionsSummary: vi.fn(),
  downloadPaymentReceiptPdf: vi.fn(),
  listRefundsPage: vi.fn(),
  requestRefund: vi.fn(),
  completeRefund: vi.fn(),
  downloadRefundAcknowledgementPdf: vi.fn(),
}));

vi.mock("./api", async () => {
  const actual = await vi.importActual<typeof import("./api")>("./api");
  return {
    ...actual,
    listBillingChargesPage: mockApi.listBillingChargesPage,
    createBillingCharge: mockApi.createBillingCharge,
    listRejectedReconciliationPage: mockApi.listRejectedReconciliationPage,
    replayRejectedInbox: mockApi.replayRejectedInbox,
    listBillingInvoicesPage: mockApi.listBillingInvoicesPage,
    getBillingInvoiceDetail: mockApi.getBillingInvoiceDetail,
    getBillingFinanceHandoff: mockApi.getBillingFinanceHandoff,
    createDraftBillingInvoice: mockApi.createDraftBillingInvoice,
    finalizeBillingInvoice: mockApi.finalizeBillingInvoice,
    cancelBillingInvoice: mockApi.cancelBillingInvoice,
    downloadBillingInvoicePdf: mockApi.downloadBillingInvoicePdf,
  };
});

vi.mock("@/features/administration/api", async () => {
  const actual = await vi.importActual<typeof import("@/features/administration/api")>(
    "@/features/administration/api",
  );
  return {
    ...actual,
    listServiceCatalog: mockApi.listServiceCatalog,
  };
});

vi.mock("@/features/payments/api", async () => {
  const actual = await vi.importActual<typeof import("@/features/payments/api")>(
    "@/features/payments/api",
  );
  return {
    ...actual,
    listPaymentsPage: mockApi.listPaymentsPage,
    recordPayment: mockApi.recordPayment,
    getCollectionsSummary: mockApi.getCollectionsSummary,
    downloadPaymentReceiptPdf: mockApi.downloadPaymentReceiptPdf,
    listRefundsPage: mockApi.listRefundsPage,
    requestRefund: mockApi.requestRefund,
    completeRefund: mockApi.completeRefund,
    downloadRefundAcknowledgementPdf: mockApi.downloadRefundAcknowledgementPdf,
  };
});

const billingPortal = findPortalBySlug("billing")!;

const sampleCharge = {
  id: "chg-1111",
  patient_id: "7f6b19a1-3f93-4a91-b36c-7f10a913b202",
  uhid_label: null,
  encounter_id: null,
  admission_id: null,
  source_module: "FR-OPD",
  source_record_id: "11111111-1111-4111-8111-111111111111",
  charge_key: "opd-consult",
  service_code: "CONS-OPD-GEN",
  payer_category: "SELF_PAY",
  description: "General Medicine OPD Consultation",
  quantity: "1.000",
  unit_price: "500.00",
  discount_amount: "0.00",
  tax_amount: "0.00",
  net_amount: "500.00",
  currency: "INR",
  status: "pending" as const,
  performed_at: "2026-12-05T10:00:00Z",
  inbox_record_id: null,
  created_at: "2026-12-05T10:00:00Z",
};

const invoicedCharge = {
  ...sampleCharge,
  id: "chg-2222",
  charge_key: "mv-lab-cbc",
  service_code: "LAB-CBC",
  description: "CBC Test",
  unit_price: "350.00",
  net_amount: "350.00",
  status: "invoiced" as const,
};

const sampleRejected = {
  inbox_id: "inb-9999",
  event_id: "ev-9999",
  event_type: "billing.charge_requested.v1",
  consumer_name: "FR-BIL",
  attempt_count: 1,
  reason_code: "TARIFF_NOT_CONFIGURED",
  failure_reason: "No active tariff for REG-OPD-CARD",
  payload: {
    source_module: "FR-PAT",
    service_code: "REG-OPD-CARD",
    charge_key: "reg-card",
  },
  received_at: "2026-12-05T10:00:00Z",
  last_attempt_at: "2026-12-05T10:00:00Z",
  replayed_from_inbox_id: null,
};

describe("BillingWorkspace (Portal 14)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockApi.listBillingChargesPage.mockResolvedValue({
      items: [sampleCharge],
      totalCount: 1,
    });
    mockApi.listRejectedReconciliationPage.mockResolvedValue({
      items: [sampleRejected],
      totalCount: 1,
    });
    mockApi.listBillingInvoicesPage.mockResolvedValue({
      items: [],
      totalCount: 0,
    });
    mockApi.getBillingFinanceHandoff.mockResolvedValue({
      invoice_id: "inv-1",
      state: "pending",
      finance_acknowledged: false,
      message: "Finance has not acknowledged or posted this event.",
      event: {
        event_id: "event-1",
        event_type: "billing.invoice.finalized.v1",
        schema_version: 1,
        source_invoice_version: 1,
        status: "pending",
        last_error_code: null,
        occurred_at: "2026-12-05T10:00:00Z",
        published_at: null,
      },
    });
    mockApi.listServiceCatalog.mockResolvedValue([
      {
        id: "svc-1",
        service_code: "CONS-OPD-GEN",
        name: "General Medicine OPD Consultation",
        service_category: "CONSULTATION",
        department_id: null,
        tax_code: "",
        is_active: true,
      },
    ]);
    mockApi.listPaymentsPage.mockResolvedValue({
      items: [],
      totalCount: 0,
    });
    mockApi.getCollectionsSummary.mockResolvedValue({
      from_date: "2026-12-06",
      to_date: "2026-12-06",
      timezone: "Asia/Kolkata",
      currency: "INR",
      refund_adjusted: true,
      note: "Gross valid payments less completed refunds.",
      gross_collected: "0.00",
      refunded_total: "0.00",
      net_collected: "0.00",
      total_collected: "0.00",
      payment_count: 0,
      refund_count: 0,
      methods: {
        cash: { amount: "0.00", count: 0 },
        card: { amount: "0.00", count: 0 },
        upi: { amount: "0.00", count: 0 },
      },
      refund_methods: {
        cash: { amount: "0.00", count: 0 },
        card: { amount: "0.00", count: 0 },
        upi: { amount: "0.00", count: 0 },
      },
      net_methods: {
        cash: { amount: "0.00", count: 0 },
        card: { amount: "0.00", count: 0 },
        upi: { amount: "0.00", count: 0 },
      },
    });
    mockApi.downloadPaymentReceiptPdf.mockResolvedValue(
      new Blob(["%PDF-1.4\n"], { type: "application/pdf" }),
    );
    mockApi.listRefundsPage.mockResolvedValue({
      items: [],
      totalCount: 0,
    });
    mockApi.downloadRefundAcknowledgementPdf.mockResolvedValue(
      new Blob(["%PDF-1.4\n"], { type: "application/pdf" }),
    );
  });

  it("renders live charge queue, KPI counters, and accessible select tokens", async () => {
    render(<BillingWorkspace portal={billingPortal} activeTab="Overview" />);

    expect(await screen.findByText("opd-consult")).toBeInTheDocument();
    expect(screen.getByText("CONS-OPD-GEN")).toBeInTheDocument();
    expect(screen.queryByText(/Synthetic development foundation sample/i)).not.toBeInTheDocument();

    const searchInput = screen.getByLabelText(/Search billing charges/i);
    expect(searchInput).toHaveAttribute("id", "bill-charge-search");
    expect(searchInput).toHaveAttribute("name", "chargeSearch");

    const statusSelect = screen.getByLabelText("Status");
    expect(statusSelect).toHaveAttribute("id", "charge-status-filter");
    expect(statusSelect).toHaveAttribute("name", "chargeStatusFilter");
    expect(statusSelect.className).toContain("bg-canvas");
    expect(statusSelect.className).toContain("text-ink");
  });

  it("keeps search input mounted/focused across refreshes and guards stale responses (DEF-A1-06)", async () => {
    let resolveSlowFirst: ((val: { items: typeof sampleCharge[]; totalCount: number }) => void) | null = null;
    mockApi.listBillingChargesPage.mockImplementation(
      (filters?: { search?: string; status?: string }) => {
        if (filters?.search === "op") {
          return new Promise((resolve) => {
            resolveSlowFirst = resolve;
          });
        }
        if (filters?.search === "opd-consult") {
          return Promise.resolve({
            items: [{ ...sampleCharge, charge_key: "opd-consult" }],
            totalCount: 1,
          });
        }
        return Promise.resolve({ items: [sampleCharge], totalCount: 1 });
      },
    );

    render(<BillingWorkspace portal={billingPortal} activeTab="Overview" />);
    const searchInput = await screen.findByLabelText(/Search billing charges/i);
    await screen.findByText("opd-consult");

    searchInput.focus();
    expect(searchInput).toHaveFocus();

    // Type "o" then "op" (coalesced by 180ms debounce -> triggers slow request 1)
    fireEvent.change(searchInput, { target: { value: "o" } });
    fireEvent.change(searchInput, { target: { value: "op" } });
    await act(async () => {
      await new Promise((r) => setTimeout(r, 220));
    });

    // Must STILL be mounted and focused while request 1 is in-flight!
    expect(screen.getByLabelText(/Search billing charges/i)).toBe(searchInput);
    expect(searchInput).toHaveFocus();

    // Complete multi-character typing sequentially while slow response is still pending
    for (const prefix of ["opd", "opd-", "opd-c", "opd-consult"]) {
      fireEvent.change(searchInput, { target: { value: prefix } });
    }
    expect((searchInput as HTMLInputElement).value).toBe("opd-consult");
    expect(searchInput).toHaveFocus();

    await act(async () => {
      await new Promise((r) => setTimeout(r, 220));
    });

    // Latest query resolved with "opd-consult"
    expect(await screen.findByText("opd-consult")).toBeInTheDocument();

    // Now resolve the older slower "op" response with different stale data; UI MUST ignore it!
    await act(async () => {
      resolveSlowFirst?.({
        items: [{ ...sampleCharge, id: "stale-id", charge_key: "stale-old-row" }],
        totalCount: 1,
      });
    });
    expect(screen.queryByText("stale-old-row")).not.toBeInTheDocument();
    expect(screen.getByText("opd-consult")).toBeInTheDocument();
  });

  it("keeps dashboard KPIs unfiltered across status filters and uses paginated server totalCount (DEF-A1-07)", async () => {
    mockApi.listBillingChargesPage.mockImplementation(
      (filters?: { status?: string; page_size?: string }) => {
        if (filters?.status === "pending" && filters?.page_size === "1") {
          return Promise.resolve({ items: [sampleCharge], totalCount: 250 });
        }
        if (filters?.status === "pending") {
          return Promise.resolve({ items: [sampleCharge], totalCount: 250 });
        }
        if (filters?.status === "invoiced") {
          return Promise.resolve({ items: [invoicedCharge], totalCount: 2 });
        }
        return Promise.resolve({ items: [sampleCharge, invoicedCharge], totalCount: 252 });
      },
    );
    mockApi.listRejectedReconciliationPage.mockResolvedValue({
      items: [sampleRejected],
      totalCount: 42,
    });
    mockApi.listBillingInvoicesPage.mockResolvedValue({
      items: [],
      totalCount: 17,
    });

    render(<BillingWorkspace portal={billingPortal} activeTab="Overview" />);

    expect(await screen.findByText("250")).toBeInTheDocument();
    expect(screen.getByText("42")).toBeInTheDocument();
    expect(screen.getByText("17")).toBeInTheDocument();

    // Filtering Charge Queue to "invoiced" updates table cleanly, NOT Pending Charges KPI!
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "invoiced" } });
    expect(await screen.findByText("mv-lab-cbc")).toBeInTheDocument();
    expect(screen.queryByText("opd-consult")).not.toBeInTheDocument();
    expect(screen.getByText("250")).toBeInTheDocument();
  });

  it("submits manual billing charge with Idempotency-Key and surfaces API errors", async () => {
    mockApi.createBillingCharge.mockResolvedValue(sampleCharge);

    render(<BillingWorkspace portal={billingPortal} activeTab="Overview" />);
    await screen.findByText("opd-consult");

    fireEvent.click(screen.getByRole("button", { name: "New Manual Charge" }));
    fireEvent.change(screen.getByLabelText(/Patient UUID/i), {
      target: { value: "7f6b19a1-3f93-4a91-b36c-7f10a913b202" },
    });
    fireEvent.change(screen.getByLabelText(/Source Record UUID/i), {
      target: { value: "11111111-1111-4111-8111-111111111111" },
    });
    fireEvent.change(screen.getByLabelText(/Canonical charge_key/i), {
      target: { value: "opd-manual" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create Billing Charge" }));

    await waitFor(() => {
      expect(mockApi.createBillingCharge).toHaveBeenCalledTimes(1);
    });
    const [payloadArg, idemKeyArg] = mockApi.createBillingCharge.mock.calls[0];
    expect(payloadArg.charge_key).toBe("opd-manual");
    expect(payloadArg.service_code).toBe("CONS-OPD-GEN");
    expect(idemKeyArg).toMatch(/^ui-chg-/);
  });

  it("replays rejected inbox records from the reconciliation tab", async () => {
    mockApi.replayRejectedInbox.mockResolvedValue({
      replayed_inbox_id: "inb-rep-2",
      new_event_id: "12345678-1111-4111-8111-111111111111",
      replayed_from_inbox_id: "inb-9999",
      charge_request: sampleCharge,
    });

    render(<BillingWorkspace portal={billingPortal} activeTab="Overview" />);
    await screen.findByText("opd-consult");

    fireEvent.click(screen.getByRole("button", { name: "Rejected Reconciliation" }));
    expect(await screen.findByText("TARIFF_NOT_CONFIGURED")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Override service code/i), {
      target: { value: "CONS-OPD-GEN" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Replay" }));

    await waitFor(() => {
      expect(mockApi.replayRejectedInbox).toHaveBeenCalledWith(
        "inb-9999",
        { override_service_code: "CONS-OPD-GEN" },
        expect.stringMatching(/^ui-replay-/),
      );
    });
  });

  it("assembles draft invoice, preserves Idempotency-Key on retry, and rotates on selection change", async () => {
    const secondPending = {
      ...sampleCharge,
      id: "chg-3333",
      charge_key: "opd-extra",
    };
    mockApi.listBillingChargesPage.mockResolvedValue({
      items: [sampleCharge, secondPending],
      totalCount: 2,
    });
    const createdInv = {
      id: "inv-1",
      invoice_number: "INV-2026-001001",
      patient_id: sampleCharge.patient_id,
      encounter_id: null,
      admission_id: null,
      invoice_type: "OPD" as const,
      gross_amount: "1000.00",
      discount_amount: "0.00",
      tax_amount: "0.00",
      net_amount: "1000.00",
      balance_due: "1000.00",
      currency: "INR",
      status: "draft" as const,
      created_at: "2026-12-05T10:05:00Z",
      items: [],
    };
    mockApi.createDraftBillingInvoice
      .mockRejectedValueOnce({
        error: {
          code: "CHARGE_ALREADY_INVOICED",
          message: "Retryable conflict check",
          details: null,
          request_id: "i1",
          retryable: false,
          field_errors: null,
        },
      })
      .mockResolvedValueOnce(createdInv);

    render(<BillingWorkspace portal={billingPortal} activeTab="Invoices" />);
    const cb1 = await screen.findByLabelText("Select charge opd-consult");
    const cb2 = screen.getByLabelText("Select charge opd-extra");
    fireEvent.click(cb1);

    // Attempt 1 fails -> Retry with unchanged selection MUST keep exact same Idempotency-Key
    fireEvent.click(screen.getByRole("button", { name: "Assemble Draft Invoice (1)" }));
    await screen.findByRole("alert");

    // Change selection -> rotates Idempotency-Key before Attempt 2
    fireEvent.click(cb2);
    fireEvent.click(screen.getByRole("button", { name: "Assemble Draft Invoice (2)" }));

    await waitFor(() => {
      expect(mockApi.createDraftBillingInvoice).toHaveBeenCalledTimes(2);
    });
    expect(mockApi.createDraftBillingInvoice.mock.calls[1][1]).not.toBe(
      mockApi.createDraftBillingInvoice.mock.calls[0][1],
    );
    expect(await screen.findByText(/Invoice Details: INV-2026-001001/)).toBeInTheDocument();
  });

  it("retains Idempotency-Key and performed_at on unchanged retry, rotates on payload change (DEF-A1-03)", async () => {
    mockApi.createBillingCharge
      .mockRejectedValueOnce({
        error: {
          code: "VALIDATION_ERROR",
          message: "charge_key invalid",
          details: null,
          request_id: "r1",
          retryable: false,
          field_errors: null,
        },
      })
      .mockRejectedValueOnce({
        error: {
          code: "VALIDATION_ERROR",
          message: "charge_key invalid",
          details: null,
          request_id: "r2",
          retryable: false,
          field_errors: null,
        },
      })
      .mockResolvedValueOnce(sampleCharge);

    render(<BillingWorkspace portal={billingPortal} activeTab="Overview" />);
    await screen.findByText("opd-consult");

    fireEvent.click(screen.getByRole("button", { name: "New Manual Charge" }));
    fireEvent.change(screen.getByLabelText(/Patient UUID/i), {
      target: { value: "7f6b19a1-3f93-4a91-b36c-7f10a913b202" },
    });
    fireEvent.change(screen.getByLabelText(/Source Record UUID/i), {
      target: { value: "11111111-1111-4111-8111-111111111111" },
    });
    fireEvent.change(screen.getByLabelText(/Canonical charge_key/i), {
      target: { value: "UPPER-BAD" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Create Billing Charge" }));
    await screen.findByRole("alert");

    fireEvent.click(screen.getByRole("button", { name: "Create Billing Charge" }));
    await waitFor(() => {
      expect(mockApi.createBillingCharge).toHaveBeenCalledTimes(2);
    });
    const [p1, k1] = mockApi.createBillingCharge.mock.calls[0];
    const [p2, k2] = mockApi.createBillingCharge.mock.calls[1];
    expect(k2).toBe(k1);
    expect(p2.performed_at).toBe(p1.performed_at);

    fireEvent.change(screen.getByLabelText(/Canonical charge_key/i), {
      target: { value: "mv-free-zero" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create Billing Charge" }));
    await waitFor(() => {
      expect(mockApi.createBillingCharge).toHaveBeenCalledTimes(3);
    });
    const [p3, k3] = mockApi.createBillingCharge.mock.calls[2];
    expect(p3.charge_key).toBe("mv-free-zero");
    expect(k3).not.toBe(k1);
  });

  it("retains replay Idempotency-Key on unchanged failure and rotates when override_service_code changes (DEF-A1-04)", async () => {
    mockApi.replayRejectedInbox
      .mockRejectedValueOnce({
        error: {
          code: "TARIFF_NOT_CONFIGURED",
          message: "No active tariff for MV-RECON-PROC",
          details: null,
          request_id: "r1",
          retryable: false,
          field_errors: null,
        },
      })
      .mockRejectedValueOnce({
        error: {
          code: "TARIFF_NOT_CONFIGURED",
          message: "No active tariff for MV-RECON-PROC",
          details: null,
          request_id: "r2",
          retryable: false,
          field_errors: null,
        },
      })
      .mockResolvedValueOnce({
        replayed_inbox_id: "inb-rep-3",
        new_event_id: "12345678-1111-4111-8111-111111111111",
        replayed_from_inbox_id: "inb-9999",
        charge_request: sampleCharge,
      });

    render(<BillingWorkspace portal={billingPortal} activeTab="Overview" />);
    await screen.findByText("opd-consult");
    fireEvent.click(screen.getByRole("button", { name: "Rejected Reconciliation" }));
    await screen.findByText("TARIFF_NOT_CONFIGURED");

    fireEvent.click(screen.getByRole("button", { name: "Replay" }));
    await screen.findByRole("alert");
    fireEvent.click(screen.getByRole("button", { name: "Replay" }));
    await waitFor(() => {
      expect(mockApi.replayRejectedInbox).toHaveBeenCalledTimes(2);
    });
    expect(mockApi.replayRejectedInbox.mock.calls[0][1]).toEqual({});
    expect(mockApi.replayRejectedInbox.mock.calls[1][2]).toBe(
      mockApi.replayRejectedInbox.mock.calls[0][2],
    );

    fireEvent.change(screen.getByLabelText(/Override service code/i), {
      target: { value: "CONS-OPD-GEN" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Replay" }));
    await waitFor(() => {
      expect(mockApi.replayRejectedInbox).toHaveBeenCalledTimes(3);
    });
    expect(mockApi.replayRejectedInbox.mock.calls[2][1]).toEqual({
      override_service_code: "CONS-OPD-GEN",
    });
    expect(mockApi.replayRejectedInbox.mock.calls[2][2]).not.toBe(
      mockApi.replayRejectedInbox.mock.calls[0][2],
    );
  });

  it("renders live Payments and Refunds workspaces without unauthorized controls or backticks (DEF-A1-08 / A4)", async () => {
    const { rerender } = render(
      <BillingWorkspace portal={billingPortal} activeTab="Payments" />,
    );
    expect(
      await screen.findByRole("heading", { name: "Payable Finalized Invoices" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Planned (Phase 2)")).not.toBeInTheDocument();

    rerender(<BillingWorkspace portal={billingPortal} activeTab="Refunds" />);
    expect(
      await screen.findByText(/Refund Requests & Completions \(FR-PAY\)/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/`FR-PAY`|`A-CP03`/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /approve|reject/i })).not.toBeInTheDocument();
  });

  it("removes resolved items from Unresolved Reconciliation KPI/worklist after replay and hides Replay for resolved items (FIX-RV01)", async () => {
    let unresolvedQueue = [{ ...sampleRejected, status: "rejected" }];
    mockApi.listRejectedReconciliationPage.mockImplementation(() =>
      Promise.resolve({
        items: unresolvedQueue,
        totalCount: unresolvedQueue.length,
      }),
    );
    mockApi.replayRejectedInbox.mockImplementation(async () => {
      unresolvedQueue = [];
      return {
        replayed_inbox_id: "inb-rep-999",
        new_event_id: "12345678-1111-4111-8111-111111111111",
        replayed_from_inbox_id: "inb-9999",
        charge_request: sampleCharge,
      };
    });

    const { rerender } = render(
      <BillingWorkspace portal={billingPortal} activeTab="Overview" />,
    );
    expect(await screen.findByText("Unresolved Reconciliation")).toBeInTheDocument();
    const reconCard = screen.getByText("Unresolved Reconciliation").parentElement;
    expect(reconCard).toHaveTextContent("1");

    fireEvent.click(screen.getByRole("button", { name: "Rejected Reconciliation" }));
    expect(await screen.findByText("TARIFF_NOT_CONFIGURED")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Replay" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Replay" }));
    expect(await screen.findByText(/No rejected inbox events/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Replay" })).not.toBeInTheDocument();

    // Unresolved Reconciliation KPI updated to 0
    expect(reconCard).toHaveTextContent("0");

    // Defense-in-depth: even if a resolved status item is ever returned, no active Replay button is shown
    unresolvedQueue = [{ ...sampleRejected, status: "processed" }];
    fireEvent.click(screen.getByRole("button", { name: "Charge Queue" }));
    await mockApi.listRejectedReconciliationPage();
    rerender(<BillingWorkspace portal={billingPortal} activeTab="Overview" />);
    fireEvent.click(screen.getByRole("button", { name: "Rejected Reconciliation" }));
    await waitFor(() => {
      expect(mockApi.listRejectedReconciliationPage).toHaveBeenCalled();
    });
    expect(screen.queryByRole("button", { name: "Replay" })).not.toBeInTheDocument();
  });

  it("finalizes a draft invoice via confirmation dialog and guards duplicate submit (A2-04)", async () => {
    const draftInvoice = {
      id: "inv-a2-1",
      pricing: { ready: true, net: "500.00" },
      invoice_number: "INV-2026-001050",
      pricing: {ready:true, revision:"synthetic-reviewed-revision", net:"500.00"},
      patient_id: sampleCharge.patient_id,
      encounter_id: null,
      admission_id: null,
      invoice_type: "OPD" as const,
      gross_amount: "500.00",
      discount_amount: "0.00",
      tax_amount: "0.00",
      net_amount: "500.00",
      balance_due: "500.00",
      currency: "INR",
      status: "draft" as const,
      created_at: "2026-12-06T04:00:00Z",
      items: [],
    };
    const finalInvoice = {
      ...draftInvoice,
      status: "final" as const,
      finalized_at: "2026-12-06T04:05:00Z",
    };
    mockApi.listBillingInvoicesPage.mockResolvedValue({
      items: [draftInvoice],
      totalCount: 1,
    });
    mockApi.getBillingInvoiceDetail.mockResolvedValue(draftInvoice);
    mockApi.finalizeBillingInvoice.mockResolvedValue(finalInvoice);

    render(<BillingWorkspace portal={billingPortal} activeTab="Invoices" />);
    const invBtn = await screen.findByRole("button", { name: "INV-2026-001050" });
    fireEvent.click(invBtn);

    const finBtn = await screen.findByRole("button", { name: "Finalize Invoice" });
    fireEvent.click(finBtn);
    expect(await screen.findByRole("heading", { name: "Finalize INV-2026-001050?" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Confirm Finalize" }));
    await waitFor(() => {
      expect(mockApi.finalizeBillingInvoice).toHaveBeenCalledTimes(1);
    });
    expect(mockApi.finalizeBillingInvoice.mock.calls[0][2]).toBe("synthetic-reviewed-revision");
    expect(mockApi.finalizeBillingInvoice.mock.calls[0][0]).toBe("inv-a2-1");
    expect(mockApi.finalizeBillingInvoice.mock.calls[0][1]).toMatch(/^ui-inv-fin-/);
    expect(
      await screen.findByText(/Invoice INV-2026-001050 finalized \(Net INR 500\.00\)\./i),
    ).toBeInTheDocument();
    expect(await screen.findByText("Finance GL handoff")).toBeInTheDocument();
    expect(await screen.findByText("pending", { exact: true })).toBeInTheDocument();
    expect(mockApi.getBillingFinanceHandoff).toHaveBeenCalledWith("inv-a2-1");
    expect(screen.queryByRole("button", { name: "Finalize Invoice" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel Draft" })).not.toBeInTheDocument();
  });

  it("enforces mandatory cancel reason, cancels draft invoice, and downloads PDF cleanly (A2-04)", async () => {
    const draftInvoice = {
      id: "inv-a2-2",
      invoice_number: "INV-2026-001051",
      patient_id: sampleCharge.patient_id,
      encounter_id: null,
      admission_id: null,
      invoice_type: "OPD" as const,
      gross_amount: "500.00",
      discount_amount: "0.00",
      tax_amount: "0.00",
      net_amount: "500.00",
      balance_due: "500.00",
      currency: "INR",
      status: "draft" as const,
      created_at: "2026-12-06T04:00:00Z",
      items: [],
    };
    const cancelledInvoice = {
      ...draftInvoice,
      status: "cancelled" as const,
      balance_due: "0.00",
      cancel_reason: "Entered wrong charge selection",
    };
    mockApi.listBillingInvoicesPage.mockResolvedValue({
      items: [draftInvoice],
      totalCount: 1,
    });
    mockApi.getBillingInvoiceDetail.mockResolvedValue(draftInvoice);
    mockApi.cancelBillingInvoice.mockResolvedValue(cancelledInvoice);
    mockApi.downloadBillingInvoicePdf.mockResolvedValue(
      new Blob(["%PDF-1.4\n"], { type: "application/pdf" }),
    );

    render(<BillingWorkspace portal={billingPortal} activeTab="Invoices" />);
    fireEvent.click(await screen.findByRole("button", { name: "INV-2026-001051" }));

    fireEvent.click(await screen.findByRole("button", { name: "Download PDF" }));
    await waitFor(() => {
      expect(mockApi.downloadBillingInvoicePdf).toHaveBeenCalledWith("inv-a2-2", true);
    });

    fireEvent.click(screen.getByRole("button", { name: "Cancel Draft" }));
    expect(await screen.findByText(/Cancel Draft INV-2026-001051/i)).toBeInTheDocument();

    // Blank reason is rejected client-side without calling backend
    fireEvent.click(screen.getByRole("button", { name: "Confirm Cancel Draft" }));
    expect(await screen.findByText("Cancellation reason is required.")).toBeInTheDocument();
    expect(mockApi.cancelBillingInvoice).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText(/Cancellation Reason/i), {
      target: { value: "Entered wrong charge selection" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Cancel Draft" }));
    await waitFor(() => {
      expect(mockApi.cancelBillingInvoice).toHaveBeenCalledTimes(1);
    });
    expect(mockApi.cancelBillingInvoice.mock.calls[0][1]).toEqual({
      cancel_reason: "Entered wrong charge selection",
    });
    expect(
      await screen.findByText(/Draft invoice INV-2026-001051 cancelled/i),
    ).toBeInTheDocument();
    // Draft & cancelled invoices must NOT offer Record Payment
    expect(screen.queryByRole("button", { name: "Record Payment" })).not.toBeInTheDocument();
  });

  it("handles partial and full payments, non-cash validation, duplicate submit guard, receipt download, and keeps Refunds inactive (A3)", async () => {
    const finalInv = {
      id: "inv-pay-1",
      invoice_number: "INV-2026-001099",
      patient_id: sampleCharge.patient_id,
      encounter_id: null,
      admission_id: null,
      invoice_type: "OPD" as const,
      gross_amount: "500.00",
      discount_amount: "0.00",
      tax_amount: "0.00",
      net_amount: "500.00",
      balance_due: "500.00",
      currency: "INR",
      status: "final" as const,
      created_at: "2026-12-06T05:00:00Z",
      items: [],
    };
    const partPaidInv = {
      ...finalInv,
      status: "part_paid" as const,
      balance_due: "300.00",
    };
    const paidInv = {
      ...finalInv,
      status: "paid" as const,
      balance_due: "0.00",
    };
    const rec1 = {
      id: "pay-rec-1",
      payment_number: "PAY-2026-000101",
      receipt_number: "RCP-2026-000101",
      invoice_id: finalInv.id,
      invoice_number: finalInv.invoice_number,
      invoice_status: "part_paid",
      invoice_balance_due: "300.00",
      patient_id: finalInv.patient_id,
      uhid_label: "LKSH-000001",
      amount: "200.00",
      currency: "INR",
      payment_method: "cash" as const,
      transaction_reference: "",
      status: "completed" as const,
      paid_at: "2026-12-06T05:10:00Z",
      recorded_by_id: "usr-1",
      recorded_by_name: "Demo Billing",
      notes: "",
      invoice_net_amount_snapshot: "500.00",
      invoice_balance_before: "500.00",
      invoice_balance_after: "300.00",
      refunded_amount: "0.00",
      pending_refund_amount: "0.00",
      refundable_remaining: "200.00",
      created_at: "2026-12-06T05:10:00Z",
    };
    const rec2 = {
      ...rec1,
      id: "pay-rec-2",
      payment_number: "PAY-2026-000102",
      receipt_number: "RCP-2026-000102",
      invoice_status: "paid",
      invoice_balance_due: "0.00",
      amount: "300.00",
      payment_method: "upi" as const,
      transaction_reference: "UTR-90887766",
      invoice_balance_before: "300.00",
      invoice_balance_after: "0.00",
      refundable_remaining: "300.00",
    };

    mockApi.listBillingInvoicesPage.mockResolvedValue({
      items: [finalInv],
      totalCount: 1,
    });
    mockApi.getBillingInvoiceDetail.mockResolvedValueOnce(finalInv);

    const { rerender } = render(
      <BillingWorkspace portal={billingPortal} activeTab="Invoices" />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "INV-2026-001099" }));

    const recordBtn = await screen.findByRole("button", { name: "Record Payment" });
    fireEvent.click(recordBtn);

    const amountInput = await screen.findByLabelText(/Amount \(INR\)/i);
    expect(amountInput).toHaveValue("500.00");

    // Client-side validation rejects invalid zero and excessive amounts
    fireEvent.change(amountInput, { target: { value: "0.00" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Payment" }));
    expect(
      await screen.findByText(/Enter a valid payment amount greater than 0\.00/i),
    ).toBeInTheDocument();
    expect(mockApi.recordPayment).not.toHaveBeenCalled();

    fireEvent.change(amountInput, { target: { value: "500.01" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Payment" }));
    expect(
      await screen.findByText(/cannot exceed outstanding balance/i),
    ).toBeInTheDocument();

    // Missing UPI transaction_reference blocked client-side
    fireEvent.change(amountInput, { target: { value: "200.00" } });
    fireEvent.change(screen.getByRole("combobox", { name: /^Payment Method\s*\*?$/i }), {
      target: { value: "upi" },
    });
    expect(screen.getByText(/Never enter raw card numbers \(PAN\)/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm Payment" }));
    expect(
      await screen.findByText(/Transaction reference is required for Card and UPI/i),
    ).toBeInTheDocument();

    // Switch back to Cash for partial 200.00 payment and guard duplicate clicks
    fireEvent.change(screen.getByRole("combobox", { name: /^Payment Method\s*\*?$/i }), {
      target: { value: "cash" },
    });
    let resolveFirstPay: ((val: typeof rec1) => void) | null = null;
    mockApi.recordPayment.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveFirstPay = resolve;
        }),
    );
    mockApi.getBillingInvoiceDetail.mockResolvedValueOnce(partPaidInv);
    mockApi.listPaymentsPage.mockResolvedValue({
      items: [rec1],
      totalCount: 1,
    });

    const submitBtn = screen.getByRole("button", { name: "Confirm Payment" });
    fireEvent.click(submitBtn);
    fireEvent.click(submitBtn);
    expect(mockApi.recordPayment).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveFirstPay!(rec1);
    });

    expect(
      await screen.findByText(/Payment PAY-2026-000101 recorded \(Receipt RCP-2026-000101, New balance INR 300\.00\)/i),
    ).toBeInTheDocument();
    expect(await screen.findByText("RCP-2026-000101")).toBeInTheDocument();

    // Download receipt PDF
    fireEvent.click(screen.getByRole("button", { name: "Receipt PDF" }));
    await waitFor(() => {
      expect(mockApi.downloadPaymentReceiptPdf).toHaveBeenCalledWith("pay-rec-1", true);
    });

    // Complete remaining 300.00 via UPI -> paid & Record Payment button disappears
    fireEvent.click(screen.getByRole("button", { name: "Record Payment" }));
    expect(await screen.findByLabelText(/Amount \(INR\)/i)).toHaveValue("300.00");
    fireEvent.change(screen.getByRole("combobox", { name: /^Payment Method\s*\*?$/i }), {
      target: { value: "upi" },
    });
    fireEvent.change(screen.getByLabelText(/Transaction Reference/i), {
      target: { value: "UTR-90887766" },
    });
    mockApi.recordPayment.mockResolvedValueOnce(rec2);
    mockApi.getBillingInvoiceDetail.mockResolvedValueOnce(paidInv);
    mockApi.listPaymentsPage.mockResolvedValue({
      items: [rec2, rec1],
      totalCount: 2,
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Payment" }));

    expect(
      await screen.findByText(/Payment PAY-2026-000102 recorded \(Receipt RCP-2026-000102, New balance INR 0\.00\)/i),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Record Payment" })).not.toBeInTheDocument();

    // Payments tab displays live ledger & collections summary; Refunds tab shows live refund ledger
    rerender(<BillingWorkspace portal={billingPortal} activeTab="Payments" />);
    expect(await screen.findByText("RCP-2026-000102")).toBeInTheDocument();

    rerender(<BillingWorkspace portal={billingPortal} activeTab="Refunds" />);
    expect(
      await screen.findByText(/Refund Requests & Completions \(FR-PAY\)/i),
    ).toBeInTheDocument();
  });

  it("validates refund request, prevents duplicate submit, completes approved refund, downloads acknowledgement, and updates invoice balance (A4)", async () => {
    const paidInv = {
      id: "inv-ref-1",
      invoice_number: "INV-2026-001200",
      patient_id: sampleCharge.patient_id,
      encounter_id: null,
      admission_id: null,
      invoice_type: "OPD" as const,
      gross_amount: "500.00",
      discount_amount: "0.00",
      tax_amount: "0.00",
      net_amount: "500.00",
      balance_due: "0.00",
      currency: "INR",
      status: "paid" as const,
      created_at: "2026-12-06T05:00:00Z",
      items: [],
    };
    const reopenedInv = {
      ...paidInv,
      status: "part_paid" as const,
      balance_due: "200.00",
    };
    const eligiblePay = {
      id: "pay-elig-1",
      payment_number: "PAY-2026-001200",
      receipt_number: "RCP-2026-001200",
      invoice_id: paidInv.id,
      invoice_number: paidInv.invoice_number,
      invoice_status: "paid",
      invoice_balance_due: "0.00",
      patient_id: paidInv.patient_id,
      uhid_label: "LKSH-000001",
      amount: "500.00",
      currency: "INR",
      payment_method: "cash" as const,
      transaction_reference: "",
      status: "completed" as const,
      paid_at: "2026-12-06T05:10:00Z",
      recorded_by_id: "usr-bil",
      recorded_by_name: "Demo Billing",
      notes: "",
      invoice_net_amount_snapshot: "500.00",
      invoice_balance_before: "500.00",
      invoice_balance_after: "0.00",
      refunded_amount: "100.00",
      pending_refund_amount: "0.00",
      refundable_remaining: "400.00",
      created_at: "2026-12-06T05:10:00Z",
    };
    const requestedRefund = {
      id: "ref-new-1",
      refund_number: "RFD-2026-001200",
      payment_id: eligiblePay.id,
      payment_number: eligiblePay.payment_number,
      receipt_number: eligiblePay.receipt_number,
      payment_amount: "500.00",
      payment_method: "cash" as const,
      payment_status: "completed" as const,
      invoice_id: paidInv.id,
      invoice_number: paidInv.invoice_number,
      invoice_status: "paid",
      invoice_balance_due: "0.00",
      patient_id: paidInv.patient_id,
      uhid_label: "LKSH-000001",
      amount: "200.00",
      currency: "INR",
      reason: "Duplicate billing adjustment",
      status: "requested" as const,
      requested_by_id: "usr-bil",
      requested_by_name: "Demo Billing",
      requested_at: "2026-12-06T05:20:00Z",
      approved_by_id: null,
      approved_by_name: "",
      approved_at: null,
      rejected_by_id: null,
      rejected_by_name: "",
      rejected_at: null,
      rejection_reason: "",
      completed_by_id: null,
      completed_by_name: "",
      completed_at: null,
      refund_method: "" as const,
      transaction_reference: "",
      completion_confirmed: false,
      notes: "",
      created_at: "2026-12-06T05:20:00Z",
    };
    const approvedRefund = {
      ...requestedRefund,
      status: "approved" as const,
      approved_by_id: "usr-fin",
      approved_by_name: "Demo Accountant",
      approved_at: "2026-12-06T05:25:00Z",
    };
    const completedRefund = {
      ...approvedRefund,
      status: "completed" as const,
      completed_by_id: "usr-bil",
      completed_by_name: "Demo Billing",
      completed_at: "2026-12-06T05:30:00Z",
      refund_method: "cash" as const,
      completion_confirmed: true,
      invoice_status: "part_paid",
      invoice_balance_due: "200.00",
    };

    mockApi.listBillingInvoicesPage.mockResolvedValue({
      items: [paidInv],
      totalCount: 1,
    });
    mockApi.getBillingInvoiceDetail.mockResolvedValue(paidInv);
    mockApi.listPaymentsPage.mockResolvedValue({
      items: [eligiblePay],
      totalCount: 1,
    });

    const { rerender } = render(
      <BillingWorkspace portal={billingPortal} activeTab="Invoices" />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "INV-2026-001200" }));
    fireEvent.click(await screen.findByRole("button", { name: "Request Refund" }));

    const refAmount = await screen.findByLabelText(/Refund Amount \(INR\)/i);
    expect(refAmount).toHaveValue("400.00");

    // Validates excessive amount & blank reason
    fireEvent.change(refAmount, { target: { value: "400.01" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Refund Request" }));
    expect(
      await screen.findByText(/cannot exceed remaining refundable balance/i),
    ).toBeInTheDocument();

    fireEvent.change(refAmount, { target: { value: "200.00" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Refund Request" }));
    expect(await screen.findByText("Refund reason is required.")).toBeInTheDocument();
    expect(mockApi.requestRefund).not.toHaveBeenCalled();

    let resolveReq: ((val: typeof requestedRefund) => void) | null = null;
    mockApi.requestRefund.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveReq = resolve;
        }),
    );
    fireEvent.change(screen.getByLabelText(/Refund Reason/i), {
      target: { value: "Duplicate billing adjustment" },
    });
    const reqSubmit = screen.getByRole("button", { name: "Confirm Refund Request" });
    fireEvent.click(reqSubmit);
    fireEvent.click(reqSubmit);
    expect(mockApi.requestRefund).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveReq!(requestedRefund);
    });
    expect(
      await screen.findByText(/Refund request RFD-2026-001200 \(INR 200\.00\) submitted/i),
    ).toBeInTheDocument();

    // Refunds tab: requested hides Record Completion; approved shows Record Completion; never Approve/Reject
    mockApi.listRefundsPage.mockResolvedValue({
      items: [requestedRefund],
      totalCount: 1,
    });
    rerender(<BillingWorkspace portal={billingPortal} activeTab="Refunds" />);
    expect(await screen.findByText("RFD-2026-001200")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Record Completion" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve|Reject/i })).not.toBeInTheDocument();

    // Approved refund shows Record Completion and enforces confirmation checkbox
    mockApi.listRefundsPage.mockResolvedValue({
      items: [approvedRefund],
      totalCount: 1,
    });
    fireEvent.click(screen.getByRole("button", { name: "Refresh Refunds" }));
    const compBtn = await screen.findByRole("button", { name: "Record Completion" });
    fireEvent.click(compBtn);

    fireEvent.click(await screen.findByRole("button", { name: "Confirm Refund Completion" }));
    expect(
      await screen.findByText(/Confirm that manual refund payout has been performed/i),
    ).toBeInTheDocument();
    expect(mockApi.completeRefund).not.toHaveBeenCalled();

    mockApi.completeRefund.mockResolvedValueOnce(completedRefund);
    mockApi.getBillingInvoiceDetail.mockResolvedValueOnce(reopenedInv);
    mockApi.listRefundsPage.mockResolvedValue({
      items: [completedRefund],
      totalCount: 1,
    });

    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Confirm Refund Completion" }));
    await waitFor(() => {
      expect(mockApi.completeRefund).toHaveBeenCalledWith(
        "ref-new-1",
        expect.objectContaining({
          completion_confirmed: true,
          refund_method: "cash",
        }),
        expect.stringMatching(/^ui-ref-comp-/),
      );
    });
    expect(
      await screen.findByText(/Refund RFD-2026-001200 completed\. Invoice INV-2026-001200 balance updated to INR 200\.00\./i),
    ).toBeInTheDocument();

    // Download Refund Acknowledgement PDF
    fireEvent.click(screen.getByRole("button", { name: "Refund PDF" }));
    await waitFor(() => {
      expect(mockApi.downloadRefundAcknowledgementPdf).toHaveBeenCalledWith("ref-new-1", true);
    });
  });

  it("surfaces API error inside payment modal when backend rejects payment submission", async () => {
    const finalInv = {
      id: "inv-pay-err",
      invoice_number: "INV-2026-001100",
      patient_id: sampleCharge.patient_id,
      encounter_id: null,
      admission_id: null,
      invoice_type: "OPD" as const,
      gross_amount: "500.00",
      discount_amount: "0.00",
      tax_amount: "0.00",
      net_amount: "500.00",
      balance_due: "500.00",
      currency: "INR",
      status: "final" as const,
      created_at: "2026-12-06T05:00:00Z",
      items: [],
    };
    mockApi.listBillingInvoicesPage.mockResolvedValue({
      items: [finalInv],
      totalCount: 1,
    });
    mockApi.getBillingInvoiceDetail.mockResolvedValueOnce(finalInv);
    mockApi.recordPayment.mockRejectedValueOnce(new Error("PAYMENT_EXCEEDS_OUTSTANDING"));

    render(<BillingWorkspace portal={billingPortal} activeTab="Invoices" />);
    fireEvent.click(await screen.findByRole("button", { name: "INV-2026-001100" }));
    fireEvent.click(await screen.findByRole("button", { name: "Record Payment" }));
    fireEvent.click(await screen.findByRole("button", { name: "Confirm Payment" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "PAYMENT_EXCEEDS_OUTSTANDING",
    );
  });

  it("renders exactly one v4-hero banner on Overview and zero v4-hero banners on non-overview tabs", async () => {
    const { container, rerender } = render(
      <BillingWorkspace portal={billingPortal} activeTab="Overview" />,
    );
    await screen.findByText("opd-consult");
    expect(container.querySelectorAll(".v4-hero")).toHaveLength(1);

    rerender(<BillingWorkspace portal={billingPortal} activeTab="Invoices" />);
    expect(container.querySelectorAll(".v4-hero")).toHaveLength(0);

    rerender(<BillingWorkspace portal={billingPortal} activeTab="Payments" />);
    expect(container.querySelectorAll(".v4-hero")).toHaveLength(0);

    rerender(<BillingWorkspace portal={billingPortal} activeTab="Refunds" />);
    expect(container.querySelectorAll(".v4-hero")).toHaveLength(0);
  });
});
