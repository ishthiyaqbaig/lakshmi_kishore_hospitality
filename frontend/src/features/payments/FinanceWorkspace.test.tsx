import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  AuthContext,
  type AuthContextValue,
} from "@/features/iam/authContextHelpers";
import { findPortalBySlug } from "@/features/iam/portals";

import { PaymentCollectionsSummaryGrid, PaymentHistoryTable } from "./PaymentShared";
import { FinanceWorkspace } from "./FinanceWorkspace";
import { paymentMethodLabel } from "./paymentUtils";

const mockPaymentsApi = vi.hoisted(() => ({
  listPaymentsPage: vi.fn(),
  getCollectionsSummary: vi.fn(),
  downloadPaymentReceiptPdf: vi.fn(),
  listRefundsPage: vi.fn(),
  approveRefund: vi.fn(),
  rejectRefund: vi.fn(),
  downloadRefundAcknowledgementPdf: vi.fn(),
}));
const mockExpenseApi = vi.hoisted(() => ({ request: vi.fn() }));

vi.mock("@/lib/api/client", () => ({
  apiRequest: mockExpenseApi.request,
  apiUrl: (path: string) => path,
}));

vi.mock("./api", async () => {
  const actual = await vi.importActual<typeof import("./api")>("./api");
  return {
    ...actual,
    listPaymentsPage: mockPaymentsApi.listPaymentsPage,
    getCollectionsSummary: mockPaymentsApi.getCollectionsSummary,
    downloadPaymentReceiptPdf: mockPaymentsApi.downloadPaymentReceiptPdf,
    listRefundsPage: mockPaymentsApi.listRefundsPage,
    approveRefund: mockPaymentsApi.approveRefund,
    rejectRefund: mockPaymentsApi.rejectRefund,
    downloadRefundAcknowledgementPdf:
      mockPaymentsApi.downloadRefundAcknowledgementPdf,
  };
});

vi.mock("./FinanceJournalPanel", () => ({
  FinanceJournalPanel: () => "Finance accounting panel",
}));

const financePortal = findPortalBySlug("finance")!;

const samplePayment = {
  id: "pay-1111",
  payment_number: "PAY-2026-000001",
  receipt_number: "RCP-2026-000001",
  invoice_id: "inv-1111",
  invoice_number: "INV-2026-001003",
  invoice_status: "part_paid",
  invoice_balance_due: "200.00",
  patient_id: "7f6b19a1-3f93-4a91-b36c-7f10a913b202",
  uhid_label: "LKSH-000001",
  amount: "500.00",
  currency: "INR",
  payment_method: "upi" as const,
  transaction_reference: "UTR-9988776655",
  status: "completed" as const,
  paid_at: "2026-12-06T05:30:00Z",
  recorded_by_id: "usr-billing-1",
  recorded_by_name: "Demo Billing",
  notes: "OPD payment",
  invoice_net_amount_snapshot: "500.00",
  invoice_balance_before: "500.00",
  invoice_balance_after: "0.00",
  refunded_amount: "200.00",
  pending_refund_amount: "0.00",
  refundable_remaining: "300.00",
  created_at: "2026-12-06T05:30:00Z",
};

const pendingRefund = {
  id: "ref-1111",
  refund_number: "RFD-2026-001001",
  payment_id: "pay-1111",
  payment_number: "PAY-2026-000001",
  receipt_number: "RCP-2026-000001",
  payment_amount: "500.00",
  payment_method: "upi" as const,
  payment_status: "completed" as const,
  invoice_id: "inv-1111",
  invoice_number: "INV-2026-001003",
  invoice_status: "paid",
  invoice_balance_due: "0.00",
  patient_id: "7f6b19a1-3f93-4a91-b36c-7f10a913b202",
  uhid_label: "LKSH-000001",
  amount: "200.00",
  currency: "INR",
  reason: "Duplicate billing adjustment",
  status: "requested" as const,
  requested_by_id: "usr-billing-1",
  requested_by_name: "Demo Billing",
  requested_at: "2026-12-06T05:40:00Z",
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
  created_at: "2026-12-06T05:40:00Z",
};

const sampleSummary = {
  from_date: "2026-12-06",
  to_date: "2026-12-06",
  timezone: "Asia/Kolkata",
  currency: "INR",
  refund_adjusted: true,
  note: "IST-dated cash, card, UPI, bank-transfer, and cheque collections: gross valid payments by paid_at less completed refunds by completed_at (not accrual revenue).",
  gross_collected: "700.00",
  refunded_total: "240.00",
  net_collected: "460.00",
  total_collected: "460.00",
  payment_count: 3,
  refund_count: 3,
  methods: {
    cash: { amount: "0.00", count: 0 },
    card: { amount: "0.00", count: 0 },
    upi: { amount: "500.00", count: 1 },
    bank_transfer: { amount: "125.00", count: 1 },
    cheque: { amount: "75.00", count: 1 },
  },
  refund_methods: {
    cash: { amount: "200.00", count: 1 },
    card: { amount: "0.00", count: 0 },
    upi: { amount: "0.00", count: 0 },
    bank_transfer: { amount: "25.00", count: 1 },
    cheque: { amount: "15.00", count: 1 },
  },
  net_methods: {
    cash: { amount: "-200.00", count: 1 },
    card: { amount: "0.00", count: 0 },
    upi: { amount: "500.00", count: 1 },
    bank_transfer: { amount: "100.00", count: 2 },
    cheque: { amount: "60.00", count: 2 },
  },
};

function makeAuthValue(userId: string): AuthContextValue {
  return {
    loading: false,
    user: {
      id: userId,
      username: "demo.finance",
      full_name: "Demo Accountant",
      identity_type: "staff",
    },
    activeWorkspace: null,
    grants: [],
    refreshSession: vi.fn(),
    loginToPortal: vi.fn(),
    unifiedLogin: vi.fn(),
    startDemoPatientSession: vi.fn(),
    switchWorkspace: vi.fn(),
    logout: vi.fn(),
  };
}

describe("FinanceWorkspace (Portal 16)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockPaymentsApi.getCollectionsSummary.mockResolvedValue(sampleSummary);
    mockPaymentsApi.listPaymentsPage.mockResolvedValue({
      items: [samplePayment],
      totalCount: 1,
      hasNext: false,
      hasPrevious: false,
    });
    mockPaymentsApi.listRefundsPage.mockResolvedValue({
      items: [pendingRefund],
      totalCount: 1,
      hasNext: false,
      hasPrevious: false,
    });
    mockPaymentsApi.downloadPaymentReceiptPdf.mockResolvedValue(
      new Blob(["%PDF-1.4\n"], { type: "application/pdf" }),
    );
    mockPaymentsApi.downloadRefundAcknowledgementPdf.mockResolvedValue(
      new Blob(["%PDF-1.4\n"], { type: "application/pdf" }),
    );
    mockPaymentsApi.approveRefund.mockResolvedValue({
      ...pendingRefund,
      status: "approved",
      approved_by_id: "usr-finance-1",
      approved_by_name: "Demo Accountant",
    });
    mockPaymentsApi.rejectRefund.mockResolvedValue({
      ...pendingRefund,
      status: "rejected",
      rejected_by_id: "usr-finance-1",
      rejected_by_name: "Demo Accountant",
      rejection_reason: "Invalid claim",
    });
    mockExpenseApi.request.mockResolvedValue({
      data: [],
      meta: { pagination: { next: null, previous: null } },
    });
  });

  it.each([
    ["cash", "Cash"],
    ["card", "Card"],
    ["upi", "UPI"],
    ["bank_transfer", "Bank Transfer"],
    ["cheque", "Cheque"],
  ] as const)(
    "renders %s using the backend payment-method label",
    (method, label) => {
      render(
        <PaymentHistoryTable
          payments={[{ ...samplePayment, payment_method: method }]}
          downloadingReceiptId={null}
          onDownloadReceipt={vi.fn()}
        />,
      );

      expect(screen.getByText(label)).toBeInTheDocument();
    },
  );

  it.each([
    ["cash", "Cash"],
    ["card", "Card"],
    ["upi", "UPI"],
    ["bank_transfer", "Bank Transfer"],
    ["cheque", "Cheque"],
  ])("resolves %s to the backend method label", (method, label) => {
    expect(paymentMethodLabel(method)).toBe(label);
  });

  it("distinguishes unknown payment methods from missing methods", () => {
    expect(paymentMethodLabel("unsupported_method")).toBe("Unknown method");
    expect(paymentMethodLabel("")).toBe("Pending");
    expect(paymentMethodLabel(undefined)).toBe("Pending");
    expect(paymentMethodLabel(null)).toBe("Pending");
  });

  it("renders totals for all five methods from the backend summary", () => {
    render(<PaymentCollectionsSummaryGrid summary={sampleSummary} />);

    for (const [method, amount] of [
      ["Cash", "-200.00"],
      ["Card", "0.00"],
      ["UPI", "500.00"],
      ["Bank Transfer", "100.00"],
      ["Cheque", "60.00"],
    ]) {
      expect(
        screen.getByText(`${method} (Net)`).parentElement,
      ).toHaveTextContent(amount === "-200.00" ? "-₹200.00" : `₹${amount}`);
    }
  });

  it("includes bank transfer and cheque rows in the collections breakdown", async () => {
    render(<FinanceWorkspace portal={financePortal} activeTab="Reports" />);

    const bankTransferRow = await screen.findByRole("row", {
      name: /Bank Transfer/,
    });
    expect(bankTransferRow).toHaveTextContent("125.00");
    expect(bankTransferRow).toHaveTextContent("25.00");
    expect(bankTransferRow).toHaveTextContent("100.00");

    const chequeRow = screen.getByRole("row", { name: /Cheque/ });
    expect(chequeRow).toHaveTextContent("75.00");
    expect(chequeRow).toHaveTextContent("15.00");
    expect(chequeRow).toHaveTextContent("60.00");
  });

  it("renders gross, refunded, and net IST collections, approves refund independently, and downloads PDFs", async () => {
    render(
      <AuthContext.Provider value={makeAuthValue("usr-finance-1")}>
        <FinanceWorkspace portal={financePortal} activeTab="Overview" />
      </AuthContext.Provider>,
    );

    expect(await screen.findByText("Gross Collections")).toBeInTheDocument();
    expect(screen.getByText("Completed Refunds")).toBeInTheDocument();
    expect(screen.getByText("Net Collections")).toBeInTheDocument();
    expect(screen.getByText("RFD-2026-001001")).toBeInTheDocument();
    expect(screen.getByText("RCP-2026-000001")).toBeInTheDocument();

    // Billing-only actions never shown in Finance
    expect(
      screen.queryByRole("button", { name: "Request Refund" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Record Completion" }),
    ).not.toBeInTheDocument();

    // Independent approval workflow
    fireEvent.change(
      screen.getByRole("combobox", {
        name: "Refund actions for RFD-2026-001001",
      }),
      {
        target: { value: "approve" },
      },
    );
    expect(
      await screen.findByText(/Approve Refund RFD-2026-001001\?/i),
    ).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "Confirm Approve Refund" }),
    );
    await waitFor(() => {
      expect(mockPaymentsApi.approveRefund).toHaveBeenCalledWith(
        "ref-1111",
        {},
        expect.stringMatching(/^ui-ref-app-/),
      );
    });

    // Receipt & Refund Acknowledgement PDF downloads
    fireEvent.click(screen.getByRole("button", { name: "Receipt PDF" }));
    await waitFor(() => {
      expect(mockPaymentsApi.downloadPaymentReceiptPdf).toHaveBeenCalledWith(
        "pay-1111",
        true,
      );
    });
    fireEvent.click(screen.getByRole("button", { name: "Refund PDF" }));
    await waitFor(() => {
      expect(
        mockPaymentsApi.downloadRefundAcknowledgementPdf,
      ).toHaveBeenCalledWith("ref-1111", true);
    });
  });

  it("mounts the Finance accounting panel on the standalone Finance portal path", async () => {
    render(
      <AuthContext.Provider value={makeAuthValue("usr-finance-1")}>
        <FinanceWorkspace
          portal={financePortal}
          activeTab="Overview"
          onNavigateTab={() => undefined}
        />
      </AuthContext.Provider>,
    );

    expect(
      await screen.findByText("Finance accounting panel"),
    ).toBeInTheDocument();
  });

  it("hides Approve/Reject buttons for self-requested refund (SoD) and requires reason when rejecting", async () => {
    // When requester == logged-in user, Approve & Reject buttons must be hidden
    const { rerender } = render(
      <AuthContext.Provider value={makeAuthValue("usr-billing-1")}>
        <FinanceWorkspace portal={financePortal} activeTab="Overview" />
      </AuthContext.Provider>,
    );
    expect(
      await screen.findByText("Self-approval blocked"),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("combobox", {
        name: "Refund actions for RFD-2026-001001",
      }),
    ).not.toBeInTheDocument();

    // Independent accountant rejects with mandatory non-blank reason
    rerender(
      <AuthContext.Provider value={makeAuthValue("usr-finance-1")}>
        <FinanceWorkspace portal={financePortal} activeTab="Overview" />
      </AuthContext.Provider>,
    );
    fireEvent.change(
      await screen.findByRole("combobox", {
        name: "Refund actions for RFD-2026-001001",
      }),
      {
        target: { value: "reject" },
      },
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Confirm Reject Refund" }),
    );
    expect(
      await screen.findByText("Rejection reason is required."),
    ).toBeInTheDocument();
    expect(mockPaymentsApi.rejectRefund).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText(/Rejection Reason/i), {
      target: { value: "Invalid claim" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Confirm Reject Refund" }),
    );
    await waitFor(() => {
      expect(mockPaymentsApi.rejectRefund).toHaveBeenCalledWith(
        "ref-1111",
        { rejection_reason: "Invalid claim" },
        expect.stringMatching(/^ui-ref-rej-/),
      );
    });
  });

  it("applies Ledger filters and Reports range, then routes Expenses to the draft workspace", async () => {
    const { rerender } = render(<FinanceWorkspace portal={financePortal} activeTab="Ledger" />);
    expect(await screen.findByText(/Payments & Receipts Ledger/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Method"), {
      target: { value: "card" },
    });
    fireEvent.change(screen.getByLabelText(/From Date \(IST\)/i), {
      target: { value: "2026-12-06" },
    });
    fireEvent.change(screen.getByLabelText(/To Date \(IST\)/i), {
      target: { value: "2026-12-06" },
    });
    await waitFor(() => {
      expect(mockPaymentsApi.listPaymentsPage).toHaveBeenCalledWith(
        expect.objectContaining({
          payment_method: "card",
          from: "2026-12-06",
          to: "2026-12-06",
        }),
      );
    });

    rerender(<FinanceWorkspace portal={financePortal} activeTab="Reports" />);
    expect(
      await screen.findByText(/Collections Breakdown Report \(IST\)/i),
    ).toBeInTheDocument();
    expect(screen.getByText("Completed Refunds (INR)")).toBeInTheDocument();
    expect(screen.getByText("Net Collected (INR)")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/From \(IST\)/i), {
      target: { value: "2026-12-01" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply Date Range" }));
    await waitFor(() => {
      expect(mockPaymentsApi.getCollectionsSummary).toHaveBeenCalledWith(
        expect.objectContaining({ from: "2026-12-01" }),
      );
    });

    rerender(<FinanceWorkspace portal={financePortal} activeTab="Expenses" />);
    expect(await screen.findByRole("heading", { name: "Expense Drafts" })).toBeInTheDocument();
    expect(screen.getByText("Your Finance role does not have permission to view or manage expense drafts.")).toBeInTheDocument();
    expect(screen.queryByText("Expenses API unavailable")).not.toBeInTheDocument();
  });

  it("loads the expense draft list for a Finance role with journal view permission", async () => {
    const authValue = makeAuthValue("usr-finance-view");
    authValue.user = {
      ...authValue.user!,
      effective_permissions: [{
        module_code: "FR-FIN",
        resource_code: "journal_entry",
        action: "view",
        scope_type: "hospital",
      }],
    };
    render(
      <AuthContext.Provider value={authValue}>
        <FinanceWorkspace portal={financePortal} activeTab="Expenses" />
      </AuthContext.Provider>,
    );

    expect(await screen.findByRole("heading", { name: "Expense Drafts" })).toBeInTheDocument();
    expect(await screen.findByText("No expense drafts match these filters.")).toBeInTheDocument();
    expect(mockExpenseApi.request).toHaveBeenCalledWith("/finance/expenses/?status=draft&page=1");
    expect(screen.queryByRole("button", { name: "Save expense draft" })).not.toBeInTheDocument();
  });

  it.each([
    ["cash", "Cash"],
    ["card", "Card"],
    ["upi", "UPI"],
    ["bank_transfer", "Bank Transfer"],
    ["cheque", "Cheque"],
  ] as const)("filters ledger payments by %s", async (method, label) => {
    render(<FinanceWorkspace portal={financePortal} activeTab="Ledger" />);

    const methodFilter = await screen.findByLabelText("Method");
    expect(screen.getByRole("option", { name: label })).toHaveValue(method);
    fireEvent.change(methodFilter, { target: { value: method } });

    await waitFor(() =>
      expect(mockPaymentsApi.listPaymentsPage).toHaveBeenCalledWith(
        expect.objectContaining({ payment_method: method }),
      ),
    );
  });

  it("paginates payment and refund ledgers using API links while preserving filters", async () => {
    const paymentPage = (page: string | undefined) => ({
      items: [samplePayment],
      totalCount: 101,
      hasNext: page !== "2",
      hasPrevious: page === "2",
    });
    const refundPage = (page: string | undefined) => ({
      items: [pendingRefund],
      totalCount: 101,
      hasNext: page !== "2",
      hasPrevious: page === "2",
    });
    mockPaymentsApi.listPaymentsPage.mockImplementation((filters) =>
      Promise.resolve(paymentPage(filters?.page)),
    );
    mockPaymentsApi.listRefundsPage.mockImplementation((filters) =>
      Promise.resolve(refundPage(filters?.page)),
    );

    render(<FinanceWorkspace portal={financePortal} activeTab="Ledger" />);
    await screen.findByText(/Payments & Receipts Ledger/i);
    fireEvent.change(screen.getByLabelText("Method"), {
      target: { value: "cheque" },
    });
    fireEvent.change(screen.getByLabelText("Filter refunds by status"), {
      target: { value: "completed" },
    });

    await waitFor(() => {
      expect(mockPaymentsApi.listPaymentsPage).toHaveBeenCalledWith(
        expect.objectContaining({ page: "1", payment_method: "cheque" }),
      );
      expect(mockPaymentsApi.listRefundsPage).toHaveBeenCalledWith(
        expect.objectContaining({ page: "1", status: "completed" }),
      );
      expect(screen.getAllByRole("button", { name: "Next" })[0]).toBeEnabled();
      expect(screen.getAllByRole("button", { name: "Next" })[1]).toBeEnabled();
    });
    const nextButtons = screen.getAllByRole("button", { name: "Next" });
    expect(nextButtons).toHaveLength(2);
    expect(
      screen.getAllByRole("button", { name: "Previous" })[0],
    ).toBeDisabled();
    fireEvent.click(nextButtons[0]);
    fireEvent.click(nextButtons[1]);

    await waitFor(() => {
      expect(mockPaymentsApi.listPaymentsPage).toHaveBeenCalledWith(
        expect.objectContaining({ page: "2", payment_method: "cheque" }),
      );
      expect(mockPaymentsApi.listRefundsPage).toHaveBeenCalledWith(
        expect.objectContaining({ page: "2", status: "completed" }),
      );
    });
    await waitFor(() => {
      expect(
        screen.getAllByRole("button", { name: "Previous" })[0],
      ).toBeEnabled();
      expect(screen.getAllByRole("button", { name: "Next" })[0]).toBeDisabled();
      expect(screen.getAllByRole("button", { name: "Next" })[1]).toBeDisabled();
    });

    fireEvent.click(screen.getAllByRole("button", { name: "Previous" })[0]);
    fireEvent.click(screen.getAllByRole("button", { name: "Previous" })[1]);
    await waitFor(() => {
      expect(mockPaymentsApi.listPaymentsPage).toHaveBeenCalledWith(
        expect.objectContaining({ page: "1", payment_method: "cheque" }),
      );
      expect(mockPaymentsApi.listRefundsPage).toHaveBeenCalledWith(
        expect.objectContaining({ page: "1", status: "completed" }),
      );
    });
  });

  it("resets each ledger to page one when its filters change", async () => {
    mockPaymentsApi.listPaymentsPage.mockImplementation((filters) =>
      Promise.resolve({
        items: [samplePayment],
        totalCount: 101,
        hasNext: filters?.page !== "2",
        hasPrevious: filters?.page === "2",
      }),
    );
    mockPaymentsApi.listRefundsPage.mockImplementation((filters) =>
      Promise.resolve({
        items: [pendingRefund],
        totalCount: 101,
        hasNext: filters?.page !== "2",
        hasPrevious: filters?.page === "2",
      }),
    );

    render(<FinanceWorkspace portal={financePortal} activeTab="Ledger" />);
    await screen.findByText(/Payments & Receipts Ledger/i);
    await waitFor(() => {
      expect(screen.getAllByRole("button", { name: "Next" })[0]).toBeEnabled();
      expect(screen.getAllByRole("button", { name: "Next" })[1]).toBeEnabled();
    });
    fireEvent.click(screen.getAllByRole("button", { name: "Next" })[0]);
    fireEvent.click(screen.getAllByRole("button", { name: "Next" })[1]);
    await waitFor(() => {
      expect(mockPaymentsApi.listPaymentsPage).toHaveBeenCalledWith(
        expect.objectContaining({ page: "2" }),
      );
      expect(mockPaymentsApi.listRefundsPage).toHaveBeenCalledWith(
        expect.objectContaining({ page: "2" }),
      );
    });

    fireEvent.change(screen.getByLabelText("Method"), {
      target: { value: "card" },
    });
    fireEvent.change(screen.getByLabelText("Filter refunds by status"), {
      target: { value: "approved" },
    });
    await waitFor(() => {
      expect(mockPaymentsApi.listPaymentsPage).toHaveBeenCalledWith(
        expect.objectContaining({ page: "1", payment_method: "card" }),
      );
      expect(mockPaymentsApi.listRefundsPage).toHaveBeenCalledWith(
        expect.objectContaining({ page: "1", status: "approved" }),
      );
    });
  });

  it("keeps pagination unavailable when the API omits navigation metadata and renders empty results", async () => {
    mockPaymentsApi.listPaymentsPage.mockResolvedValue({
      items: [],
      totalCount: 20,
    });
    mockPaymentsApi.listRefundsPage.mockResolvedValue({
      items: [],
      totalCount: 20,
    });

    render(<FinanceWorkspace portal={financePortal} activeTab="Ledger" />);

    expect(await screen.findByText("No matching receipts")).toBeInTheDocument();
    expect(await screen.findByText("No refund records")).toBeInTheDocument();
    expect(
      screen.getAllByRole("button", { name: "Previous" })[0],
    ).toBeDisabled();
    expect(screen.getAllByRole("button", { name: "Next" })[0]).toBeDisabled();
    expect(screen.getAllByRole("button", { name: "Next" })[1]).toBeDisabled();
  });

  it("keeps the current rows after a page failure and allows retry", async () => {
    let paymentPageTwoFailed = false;
    let refundPageTwoFailed = false;
    mockPaymentsApi.listPaymentsPage.mockImplementation((filters) => {
      if (filters?.page === "2" && !paymentPageTwoFailed) {
        paymentPageTwoFailed = true;
        return Promise.reject(new Error("Payment page unavailable"));
      }
      return Promise.resolve({
        items: [
          filters?.page === "2"
            ? { ...samplePayment, id: "pay-page-2" }
            : samplePayment,
        ],
        totalCount: 60,
        hasNext: filters?.page !== "2",
        hasPrevious: filters?.page === "2",
      });
    });
    mockPaymentsApi.listRefundsPage.mockImplementation((filters) => {
      if (filters?.page === "2" && !refundPageTwoFailed) {
        refundPageTwoFailed = true;
        return Promise.reject(new Error("Refund page unavailable"));
      }
      return Promise.resolve({
        items: [
          filters?.page === "2"
            ? { ...pendingRefund, id: "ref-page-2" }
            : pendingRefund,
        ],
        totalCount: 60,
        hasNext: filters?.page !== "2",
        hasPrevious: filters?.page === "2",
      });
    });

    render(<FinanceWorkspace portal={financePortal} activeTab="Ledger" />);
    await screen.findByText(/Payments & Receipts Ledger/i);
    await waitFor(() => {
      expect(screen.getAllByRole("button", { name: "Next" })[0]).toBeEnabled();
      expect(screen.getAllByRole("button", { name: "Next" })[1]).toBeEnabled();
    });

    fireEvent.click(screen.getAllByRole("button", { name: "Next" })[0]);
    fireEvent.click(screen.getAllByRole("button", { name: "Next" })[1]);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByText("PAY-2026-000001")).toBeInTheDocument();
    expect(screen.getByText("RFD-2026-001001")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry payment page" }));
    fireEvent.click(screen.getByRole("button", { name: "Retry refund page" }));

    await waitFor(() => {
      expect(mockPaymentsApi.listPaymentsPage).toHaveBeenCalledWith(
        expect.objectContaining({ page: "2" }),
      );
      expect(mockPaymentsApi.listRefundsPage).toHaveBeenCalledWith(
        expect.objectContaining({ page: "2" }),
      );
      expect(screen.getAllByRole("button", { name: "Next" })[0]).toBeDisabled();
      expect(screen.getAllByRole("button", { name: "Next" })[1]).toBeDisabled();
      expect(
        screen.queryByRole("button", { name: "Retry payment page" }),
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: "Retry refund page" }),
      ).not.toBeInTheDocument();
    });
  });

  it("ignores a stale ledger response after a newer filter request completes", async () => {
    let completeStaleRequest:
      | ((result: {
          items: (typeof samplePayment)[];
          totalCount: number;
          hasNext: boolean;
          hasPrevious: boolean;
        }) => void)
      | undefined;
    mockPaymentsApi.listPaymentsPage.mockImplementation((filters) => {
      if (!filters?.page) {
        return Promise.resolve({
          items: [samplePayment],
          totalCount: 1,
          hasNext: false,
          hasPrevious: false,
        });
      }
      if (filters.payment_method === "cash") {
        return new Promise((resolve) => {
          completeStaleRequest = resolve;
        });
      }
      return Promise.resolve({
        items: [{ ...samplePayment, payment_number: "PAY-CARD-LATEST" }],
        totalCount: 1,
        hasNext: false,
        hasPrevious: false,
      });
    });

    render(<FinanceWorkspace portal={financePortal} activeTab="Ledger" />);
    await screen.findByText(/Payments & Receipts Ledger/i);
    await waitFor(() =>
      expect(mockPaymentsApi.listPaymentsPage).toHaveBeenCalledWith(
        expect.objectContaining({ page: "1", payment_method: undefined }),
      ),
    );
    fireEvent.change(screen.getByLabelText("Method"), {
      target: { value: "cash" },
    });
    await waitFor(() => expect(completeStaleRequest).toBeDefined());
    fireEvent.change(screen.getByLabelText("Method"), {
      target: { value: "card" },
    });

    expect(await screen.findByText("PAY-CARD-LATEST")).toBeInTheDocument();
    completeStaleRequest?.({
      items: [{ ...samplePayment, payment_number: "PAY-CASH-STALE" }],
      totalCount: 1,
      hasNext: false,
      hasPrevious: false,
    });

    await waitFor(() =>
      expect(screen.queryByText("PAY-CASH-STALE")).not.toBeInTheDocument(),
    );
    expect(screen.getByText("PAY-CARD-LATEST")).toBeInTheDocument();
  });

  it("renders a single v4-hero banner only on Overview", async () => {
    const { container, rerender } = render(
      <FinanceWorkspace portal={financePortal} activeTab="Overview" />,
    );
    await screen.findByText(/Today's Collections \(IST\)/i);
    expect(container.querySelectorAll(".v4-hero")).toHaveLength(1);

    rerender(<FinanceWorkspace portal={financePortal} activeTab="Ledger" />);
    expect(container.querySelectorAll(".v4-hero")).toHaveLength(0);
  });
});
