import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { FinanceJournalPanel } from "./FinanceJournalPanel";

const apiMock = vi.hoisted(() => ({ apiRequest: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequest: apiMock.apiRequest }));

const accounts = [
  {
    id: "acct-cash",
    code: "CASH",
    name: "Cash",
    account_type: "asset",
    parent: null,
    is_active: true,
    is_postable: true,
  },
  {
    id: "acct-revenue",
    code: "REV",
    name: "Revenue",
    account_type: "revenue",
    parent: null,
    is_active: true,
    is_postable: true,
  },
];
const periods = [
  {
    id: "period-open",
    name: "FY 2026",
    starts_on: "2026-01-01",
    ends_on: "2026-12-31",
    status: "open",
  },
];
const dashboard = {
  classification: "synthetic_demo" as const,
  hospital_name: "Synthetic Finance Demo Hospital",
  currency: "INR",
  metrics: {
    posted_revenue: "125.00",
    posted_expenses: "25.00",
    net_income: "100.00",
    outstanding_receivables: "7500.00",
    outstanding_payables: "2850.00",
    posted_receivable_invoice_gross: "10000.00",
    active_receipt_allocations: "2500.00",
    posted_payable_invoice_gross: "5000.00",
    active_payment_allocations: "2150.00",
    cash_and_bank_balances: null,
  },
  unavailable_metrics: {},
  posted_journal_count: 1,
  recent_journal_entries: [],
  financial_periods: periods,
};
const permissions = [
  { module_code: "FR-FIN", resource_code: "account", action: "view" },
  { module_code: "FR-FIN", resource_code: "account", action: "configure" },
  { module_code: "FR-FIN", resource_code: "period", action: "view" },
  { module_code: "FR-FIN", resource_code: "period", action: "configure" },
  { module_code: "FR-FIN", resource_code: "journal_entry", action: "view" },
  { module_code: "FR-FIN", resource_code: "journal_entry", action: "create" },
  { module_code: "FR-FIN", resource_code: "journal_entry", action: "update" },
  { module_code: "FR-FIN", resource_code: "journal_entry", action: "approve" },
  { module_code: "FR-FIN", resource_code: "voucher", action: "view" },
  { module_code: "FR-FIN", resource_code: "voucher", action: "create" },
  { module_code: "FR-FIN", resource_code: "report", action: "view" },
];

describe("FinanceJournalPanel", () => {
  it("loads the live Finance resources and exposes ledger and trial-balance views", async () => {
    apiMock.apiRequest.mockImplementation(async (path: string) => {
      if (path.startsWith("/finance/accounts/")) return { data: accounts };
      if (path.startsWith("/finance/periods/")) return { data: periods };
      if (path.startsWith("/finance/journal-entries/")) return { data: [] };
      if (path === "/finance/posting-mappings/") return { data: [] };
      if (path === "/finance/dashboard/") return { data: dashboard };
      if (path.endsWith("/ar/reconciliation/"))
        return {
          data: {
            gl_control_balance: "7500.00",
            subledger_balance: "7500.00",
            unallocated_control_vouchers: "0.00",
            difference: "0.00",
            reconciled: true,
          },
        };
      if (path.endsWith("/ap/reconciliation/"))
        return {
          data: {
            gl_control_balance: "2850.00",
            subledger_balance: "2850.00",
            unallocated_control_vouchers: "0.00",
            difference: "0.00",
            reconciled: true,
          },
        };
      if (path.startsWith("/finance/trial-balance/"))
        return {
          data: {
            rows: [],
            totals: { debit: "0.00", credit: "0.00", balanced: true },
          },
        };
      if (path.startsWith("/finance/ledger/"))
        return {
          data: { account: accounts[0], opening_balance: "0.00", entries: [] },
          meta: { pagination: { total_pages: 1 } },
        };
      return { data: {} };
    });

    render(<FinanceJournalPanel permissions={permissions} />);

    await waitFor(() =>
      expect(apiMock.apiRequest).toHaveBeenCalledWith(
        "/finance/journal-entries/?page_size=100",
      ),
    );
    expect(await screen.findByText(/LOCAL DEMO/)).toBeInTheDocument();
    expect(screen.getByText("Posted revenue")).toBeInTheDocument();
    expect(screen.getByText("Posted AR invoice gross")).toBeInTheDocument();
    expect(screen.getByText("Active receipt allocations")).toBeInTheDocument();
    expect(screen.getAllByText("Reconciled")).toHaveLength(2);
    expect(screen.getAllByText("Not available")).toHaveLength(1);
    expect(screen.getByText("₹7,500.00")).toBeInTheDocument();
    expect(screen.getByText("₹2,850.00")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "General ledger" }));
    fireEvent.click(screen.getByRole("button", { name: "Load ledger" }));
    await waitFor(() =>
      expect(apiMock.apiRequest).toHaveBeenCalledWith(
        "/finance/ledger/acct-cash/?period_id=period-open&page=1",
      ),
    );

    fireEvent.click(screen.getByRole("button", { name: "Trial balance" }));
    fireEvent.click(screen.getByRole("button", { name: "Load trial balance" }));
    await waitFor(() =>
      expect(apiMock.apiRequest).toHaveBeenCalledWith(
        "/finance/trial-balance/?period_id=period-open",
      ),
    );
  });

  it("shows reconciliation as unavailable when either report request fails", async () => {
    apiMock.apiRequest.mockImplementation(async (path: string) => {
      if (path.startsWith("/finance/accounts/")) return { data: accounts };
      if (path.startsWith("/finance/periods/")) return { data: periods };
      if (path.startsWith("/finance/journal-entries/")) return { data: [] };
      if (path === "/finance/posting-mappings/") return { data: [] };
      if (path.startsWith("/finance/vouchers/")) return { data: [] };
      if (path === "/finance/dashboard/") return { data: dashboard };
      if (path.endsWith("/ar/reconciliation/"))
        throw new Error("AR mapping is unavailable");
      if (path.endsWith("/ap/reconciliation/"))
        throw new Error("AP mapping is unavailable");
      return { data: {} };
    });

    render(<FinanceJournalPanel permissions={permissions} />);

    await waitFor(() =>
      expect(screen.getAllByText("Reconciliation unavailable")).toHaveLength(2),
    );
    expect(screen.queryByText("Review required")).not.toBeInTheDocument();
  });

  it("hides Finance mutation controls when the matching permission is absent", async () => {
    apiMock.apiRequest.mockImplementation(async (path: string) => {
      if (path.startsWith("/finance/accounts/")) return { data: accounts };
      if (path.startsWith("/finance/periods/")) return { data: periods };
      if (path.startsWith("/finance/journal-entries/")) return { data: [] };
      if (path === "/finance/posting-mappings/") return { data: [] };
      if (path === "/finance/dashboard/") return { data: dashboard };
      return { data: [] };
    });

    render(<FinanceJournalPanel permissions={[]} />);
    fireEvent.click(await screen.findByRole("button", { name: "Journals" }));

    expect(
      screen.queryByText("Create balanced journal draft"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Accounts" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", {
        name: "Receipt / payment / contra vouchers",
      }),
    ).not.toBeInTheDocument();
  });

  it("submits account creation using the Finance API and refreshes persisted resources", async () => {
    apiMock.apiRequest.mockImplementation(
      async (path: string, options?: RequestInit) => {
        if (path.startsWith("/finance/accounts/") && options?.method === "POST")
          return { data: accounts[0] };
        if (path.startsWith("/finance/accounts/")) return { data: accounts };
        if (path.startsWith("/finance/periods/")) return { data: periods };
        if (path.startsWith("/finance/journal-entries/")) return { data: [] };
        if (path === "/finance/posting-mappings/") return { data: [] };
        if (path === "/finance/dashboard/") return { data: dashboard };
        return { data: {} };
      },
    );

    render(<FinanceJournalPanel permissions={permissions} />);
    await waitFor(() =>
      expect(apiMock.apiRequest).toHaveBeenCalledWith(
        "/finance/accounts/?page_size=100",
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: "Accounts" }));
    fireEvent.change(screen.getByLabelText("Code"), {
      target: { value: "NEW-ACC" },
    });
    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "New account" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));

    await waitFor(() =>
      expect(apiMock.apiRequest).toHaveBeenCalledWith(
        "/finance/accounts/",
        expect.objectContaining({ method: "POST" }),
      ),
    );
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Account created.",
    );
  });

  it("posts a linked reversal through the Finance API", async () => {
    const postedEntry = {
      id: "entry-posted",
      entry_number: "FIN-001",
      entry_date: "2026-04-01",
      description: "Posted entry",
      status: "posted",
      total_debit: "100.00",
      total_credit: "100.00",
    };
    apiMock.apiRequest.mockImplementation(
      async (path: string, options?: RequestInit) => {
        if (path.startsWith("/finance/accounts/")) return { data: accounts };
        if (path.startsWith("/finance/periods/")) return { data: periods };
        if (path === "/finance/journal-entries/" && options?.method === "POST")
          return { data: postedEntry };
        if (path.startsWith("/finance/journal-entries/"))
          return { data: [postedEntry] };
        if (path === "/finance/posting-mappings/") return { data: [] };
        if (path === "/finance/dashboard/") return { data: dashboard };
        return { data: {} };
      },
    );

    render(<FinanceJournalPanel permissions={permissions} />);
    fireEvent.click(await screen.findByRole("button", { name: "Journals" }));
    fireEvent.click(await screen.findByRole("button", { name: "Reverse" }));
    fireEvent.change(screen.getByLabelText("Reversal date"), {
      target: { value: "2026-04-02" },
    });
    fireEvent.change(screen.getByLabelText("Reason"), {
      target: { value: "Correct synthetic entry" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Post reversal" }));

    await waitFor(() =>
      expect(apiMock.apiRequest).toHaveBeenCalledWith(
        "/finance/journal-entries/entry-posted/reverse/",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            period_id: "period-open",
            entry_date: "2026-04-02",
            reason: "Correct synthetic entry",
          }),
        }),
      ),
    );
  });

  it("creates a persisted receipt voucher using explicit accounts", async () => {
    apiMock.apiRequest.mockImplementation(
      async (path: string, options?: RequestInit) => {
        if (path.startsWith("/finance/accounts/")) return { data: accounts };
        if (path.startsWith("/finance/periods/")) return { data: periods };
        if (path.startsWith("/finance/journal-entries/")) return { data: [] };
        if (path === "/finance/posting-mappings/") return { data: [] };
        if (path === "/finance/dashboard/") return { data: dashboard };
        if (path.startsWith("/finance/vouchers/") && options?.method === "POST")
          return { data: { id: "voucher-1" } };
        if (path.startsWith("/finance/vouchers/")) return { data: [] };
        return { data: {} };
      },
    );

    render(<FinanceJournalPanel permissions={permissions} />);
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Receipt / payment / contra vouchers",
      }),
    );
    fireEvent.change(screen.getByLabelText("Voucher number"), {
      target: { value: "RCPT-001" },
    });
    fireEvent.change(screen.getByLabelText("Date"), {
      target: { value: "2026-04-10" },
    });
    fireEvent.change(screen.getByLabelText("Payer"), {
      target: { value: "Synthetic payer" },
    });
    fireEvent.change(screen.getByLabelText("Payment mode"), {
      target: { value: "Manual synthetic" },
    });
    fireEvent.change(screen.getByLabelText("Amount (INR)"), {
      target: { value: "25.00" },
    });
    fireEvent.change(screen.getByLabelText("Purpose"), {
      target: { value: "Synthetic receipt" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save voucher draft" }));

    await waitFor(() =>
      expect(apiMock.apiRequest).toHaveBeenCalledWith(
        "/finance/vouchers/",
        expect.objectContaining({
          method: "POST",
          body: expect.stringContaining('"voucher_type":"receipt"'),
        }),
      ),
    );
  });
});
