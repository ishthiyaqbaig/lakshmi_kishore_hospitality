import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  AuthContext,
  type AuthContextValue,
} from "@/features/iam/authContextHelpers";
import { findPortalBySlug } from "@/features/iam/portals";

import { FinanceWorkspace } from "./FinanceWorkspace";

const mockPaymentsApi = vi.hoisted(() => ({
  listPaymentsPage: vi.fn(),
  getCollectionsSummary: vi.fn(),
  downloadPaymentReceiptPdf: vi.fn(),
  listRefundsPage: vi.fn(),
  approveRefund: vi.fn(),
  rejectRefund: vi.fn(),
  downloadRefundAcknowledgementPdf: vi.fn(),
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
  note: "IST-dated cash/card/UPI collections: gross valid payments by paid_at less completed refunds by completed_at (not accrual revenue).",
  gross_collected: "500.00",
  refunded_total: "200.00",
  net_collected: "300.00",
  total_collected: "300.00",
  payment_count: 1,
  refund_count: 1,
  methods: {
    cash: { amount: "0.00", count: 0 },
    card: { amount: "0.00", count: 0 },
    upi: { amount: "500.00", count: 1 },
  },
  refund_methods: {
    cash: { amount: "200.00", count: 1 },
    card: { amount: "0.00", count: 0 },
    upi: { amount: "0.00", count: 0 },
  },
  net_methods: {
    cash: { amount: "-200.00", count: 1 },
    card: { amount: "0.00", count: 0 },
    upi: { amount: "500.00", count: 1 },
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
    });
    mockPaymentsApi.listRefundsPage.mockResolvedValue({
      items: [pendingRefund],
      totalCount: 1,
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

  it("applies Ledger filters, Reports range with net breakdown, and keeps Expenses inactive", async () => {
    const { rerender } = render(
      <FinanceWorkspace portal={financePortal} activeTab="Ledger" />,
    );
    expect(
      await screen.findByText(/Payments & Receipts Ledger/i),
    ).toBeInTheDocument();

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
    expect(
      await screen.findByText("Expenses API unavailable"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Add expense unavailable" }),
    ).toBeDisabled();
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
