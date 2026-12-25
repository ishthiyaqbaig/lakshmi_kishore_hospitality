import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  AuthContext,
  type AuthContextValue,
} from "@/features/iam/authContextHelpers";

import { FinanceAccountingWorkspace } from "./FinanceAccountingWorkspace";

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequest: api.request }));

function success<T>(data: T) {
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
            total_pages: 1,
            next: null,
            previous: null,
          }
        : null,
    },
    links: isList ? { next: null, previous: null } : null,
  };
}

const currentUser = "maker-1";
const account = {
  id: "account-1",
  code: "1000",
  name: "Cash",
  account_type: "asset",
  parent: null,
  is_active: true,
  is_postable: true,
};
const period = {
  id: "period-1",
  fiscal_year: "fy-1",
  name: "Month 1",
  starts_on: "2026-01-01",
  ends_on: "2026-01-31",
  status: "open",
};
const submitted = {
  id: "journal-1",
  entry_number: "J-1",
  entry_date: "2026-01-10",
  description: "Test",
  status: "submitted",
  total_debit: "1.00",
  total_credit: "1.00",
  created_by_id: currentUser,
  submitted_by_id: currentUser,
  reversal_of: null,
};

function auth(): AuthContextValue {
  return {
    loading: false,
    user: {
      id: currentUser,
      username: "maker",
      full_name: "Maker",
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

function mockRecords(
  journals = [submitted],
  revenueExpenseTrends = [
    { month: "2026-01", income: "40.00", expenses: "10.00" },
  ],
) {
  api.request.mockImplementation(async (path: string) => {
    if (path.includes("/attachments/"))
      return success([
        {
          id: "attachment-1",
          entry: "journal-1",
          original_filename: "evidence.pdf",
          mime_type: "application/pdf",
          file_size_bytes: 100,
          sha256_checksum: "a".repeat(64),
          status: "quarantined",
          scanned_at: null,
          created_at: "2026-01-10T10:00:00Z",
        },
      ]);
    if (path.startsWith("/finance/dashboard/"))
      return success({
        income: "40.00",
        expenses: "10.00",
        net_operating_balance: "30.00",
        revenue_expense_trends: revenueExpenseTrends,
        cash_balance: null,
        bank_balance: null,
        cash_and_bank_balances: null,
        accounts_receivable: null,
        accounts_payable: null,
        supplier_invoice_summary: null,
        outstanding_invoices: null,
        unavailable_metrics: ["cash_balance", "bank_balance"],
        metric_availability: {},
        pending_journal_approvals: 1,
        posted_journal_count: 2,
        draft_journal_count: 0,
        trial_balance_status: "balanced",
        bank_reconciliation_status: {
          unmatched: 0,
          matched: 0,
          reconciled: 0,
          total: 0,
        },
        period_summaries: [
          {
            period_id: "period-1",
            period_name: "Month 1",
            starts_on: "2026-01-01",
            ends_on: "2026-01-31",
            income: "40.00",
            expenses: "10.00",
            net_operating_balance: "30.00",
          },
        ],
        cost_centre_summaries: [
          {
            cost_centre_id: "cost-centre-1",
            code: "OPD",
            name: "Outpatient",
            income: "40.00",
            expenses: "10.00",
            net_operating_balance: "30.00",
          },
        ],
        recent_audit_activity: [
          {
            id: "audit-1",
            event_time: "2026-01-10T10:00:00+05:30",
            action: "finance.journal_entry.posted",
            resource_type: "JournalEntry",
            actor: "accountant",
            outcome: "success",
          },
        ],
        recent_transactions: [],
      });
    if (path.startsWith("/finance/reports/department-revenue-expense/"))
      return success({
        from: null,
        to: null,
        period_id: null,
        fiscal_year_id: null,
        department_filter_id: null,
        source: "posted_journal_lines",
        classification_source: "FinanceAccount.account_type",
        attribution_source: "JournalLine.cost_centre.department",
        includes_opening_balances: false,
        complete: false,
        completeness_reasons: ["policy pending"],
        reconciles_to_posted_movement: true,
        totals: { revenue: "20.00", expenses: "5.00", net_result: "15.00" },
        attributed: { revenue: "15.00", expenses: "3.00" },
        unattributed: { revenue: "5.00", expenses: "2.00" },
        departments: [
          {
            department_id: "dept-1",
            department_code: "OPD",
            department_name: "Outpatient",
            revenue: "15.00",
            expenses: "3.00",
            net_result: "12.00",
          },
        ],
      });
    if (path.startsWith("/finance/reports/cash-flow/"))
      return success({
        net_movement: "0.00",
        gross_bank_debits: "0.00",
        gross_bank_credits: "0.00",
        complete: false,
        completeness_reasons: [
          "Operating, investing and financing classifications are not configured.",
        ],
        filter_options: {
          fiscal_years: [{ id: "fy-1", name: "FY 2026" }],
          periods: [
            { id: "period-1", name: "Month 1", fiscal_year_id: "fy-1" },
          ],
          cost_centres: [
            { id: "cost-centre-1", code: "OPD", name: "Outpatient" },
          ],
        },
        other_posted_asset_accounts_not_classified_for_cash_flow: [],
        accounts: [],
      });
    if (path.startsWith("/finance/reports/tax-readiness/"))
      return success({
        status: "owner_policy_blocked",
        tax_summary_available: false,
        statutory_return_available: false,
        tax_calculation_available: false,
        configured_tax_rules: 0,
        capabilities: {},
        required_owner_decisions: ["Applicable tax jurisdiction and rates."],
        notice:
          "This is configuration readiness information only. It is not a tax summary, tax advice or a legally validated statutory return.",
      });
    if (path.startsWith("/finance/audit-history/"))
      return success({ results: [] });
    if (path.startsWith("/finance/accounts/")) return success([account]);
    if (path.startsWith("/finance/posting-mappings/")) return success([]);
    if (path.startsWith("/finance/fiscal-years/")) return success([]);
    if (path.startsWith("/finance/periods/")) return success([period]);
    if (path.startsWith("/finance/journal-entries/")) return success(journals);
    return success({});
  });
}

describe("FinanceAccountingWorkspace", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockRecords();
  });

  it("exposes the approved-value posting mapping editor to account configurators", async () => {
    render(
      <AuthContext.Provider value={auth()}>
        <FinanceAccountingWorkspace
          permissions={[
            { module_code: "FR-FIN", resource_code: "account", action: "view" },
            {
              module_code: "FR-FIN",
              resource_code: "account",
              action: "configure",
            },
          ]}
        />
      </AuthContext.Provider>,
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Posting Mappings" }),
    );
    expect(
      await screen.findByText("Finance posting mappings"),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Exact component key")).toBeInTheDocument();
    expect(screen.getByLabelText("Debit account")).toBeInTheDocument();
    expect(screen.getByLabelText("Credit account")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Save mapping" }),
    ).toBeInTheDocument();
  });

  it("shows cash-flow movement as incomplete and loads its dedicated report endpoint", async () => {
    render(
      <AuthContext.Provider value={auth()}>
        <FinanceAccountingWorkspace
          permissions={[
            { module_code: "FR-FIN", resource_code: "report", action: "view" },
          ]}
        />
      </AuthContext.Provider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Cash Flow" }));
    expect(
      await screen.findByText(
        /opening balances and approved operating, investing and financing classifications are unavailable/,
      ),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith("/finance/reports/cash-flow/"),
    );
  });

  it("shows tax reporting readiness without presenting tax results", async () => {
    render(
      <AuthContext.Provider value={auth()}>
        <FinanceAccountingWorkspace
          permissions={[
            { module_code: "FR-FIN", resource_code: "report", action: "view" },
          ]}
        />
      </AuthContext.Provider>,
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Tax Reporting Readiness" }),
    );
    expect(
      await screen.findByText(/not a tax summary, tax advice/),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Applicable tax jurisdiction and rates."),
    ).toBeInTheDocument();
    expect(api.request).toHaveBeenCalledWith(
      "/finance/reports/tax-readiness/",
    );
  });

  it("passes fiscal period and cost-centre filters to the cash-flow report", async () => {
    render(
      <AuthContext.Provider value={auth()}>
        <FinanceAccountingWorkspace
          permissions={[
            { module_code: "FR-FIN", resource_code: "report", action: "view" },
          ]}
        />
      </AuthContext.Provider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Cash Flow" }));
    await screen.findByText(/Gross bank debits/);
    fireEvent.change(screen.getByLabelText("Period"), {
      target: { value: "period-1" },
    });
    fireEvent.change(screen.getByLabelText("Cost centre"), {
      target: { value: "cost-centre-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Generate report" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/reports/cash-flow/?period_id=period-1&cost_centre_id=cost-centre-1",
      ),
    );
  });

  it("opens the supporting General Ledger from a configured bank account", async () => {
    mockRecords();
    const defaultRequest = api.request.getMockImplementation();
    api.request.mockImplementation(async (path: string) => {
      if (path.startsWith("/finance/reports/cash-flow/"))
        return success({
          net_movement: "10.00",
          gross_bank_debits: "10.00",
          gross_bank_credits: "0.00",
          complete: false,
          accounts: [
            {
              finance_account_id: "account-1",
              code: "1000",
              name: "Cash",
              type: "configured_bank_account",
              amount: "10.00",
            },
          ],
        });
      return defaultRequest?.(path) ?? success({});
    });
    render(
      <AuthContext.Provider value={auth()}>
        <FinanceAccountingWorkspace
          permissions={[
            { module_code: "FR-FIN", resource_code: "report", action: "view" },
          ]}
        />
      </AuthContext.Provider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Cash Flow" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "1000 · View ledger" }),
    );
    expect(
      await screen.findByRole("button", { name: "Load ledger" }),
    ).toBeInTheDocument();
  });

  it("prevents the journal maker from seeing approval or rejection actions", async () => {
    render(
      <AuthContext.Provider value={auth()}>
        <FinanceAccountingWorkspace
          permissions={[
            {
              module_code: "FR-FIN",
              resource_code: "journal_entry",
              action: "view",
            },
            {
              module_code: "FR-FIN",
              resource_code: "journal_entry",
              action: "approve",
            },
            {
              module_code: "FR-FIN",
              resource_code: "journal_entry",
              action: "update",
            },
          ]}
        />
      </AuthContext.Provider>,
    );
    expect(await screen.findByText("J-1")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Approve" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Reject" }),
    ).not.toBeInTheDocument();
  });

  it("exposes independent review actions to an authorized different user", async () => {
    const differentUser = {
      ...auth(),
      user: { ...auth().user!, id: "reviewer-2" },
    };
    render(
      <AuthContext.Provider value={differentUser}>
        <FinanceAccountingWorkspace
          permissions={[
            {
              module_code: "FR-FIN",
              resource_code: "journal_entry",
              action: "view",
            },
            {
              module_code: "FR-FIN",
              resource_code: "journal_entry",
              action: "approve",
            },
          ]}
        />
      </AuthContext.Provider>,
    );
    expect(
      await screen.findByRole("button", { name: "Approve" }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/journal-entries/journal-1/approve/",
        expect.objectContaining({ method: "POST" }),
      ),
    );
  });

  it("shows dashboard summaries and labels unsupported balances unavailable", async () => {
    render(
      <AuthContext.Provider value={auth()}>
        <FinanceAccountingWorkspace
          permissions={[
            {
              module_code: "FR-FIN",
              resource_code: "report",
              action: "view",
            },
          ]}
        />
      </AuthContext.Provider>,
    );
    expect(await screen.findByText("Finance dashboard")).toBeInTheDocument();
    expect(
      await screen.findByText("Monthly revenue and expense trend"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", {
        name: "Monthly posted income and expenses bar chart",
      }),
    ).toBeInTheDocument();
    expect(await screen.findAllByText("2026-01")).not.toHaveLength(0);
    expect((await screen.findAllByText("30.00")).length).toBeGreaterThanOrEqual(
      3,
    );
    expect(await screen.findByText("Month 1")).toBeInTheDocument();
    expect(await screen.findByText("OPD · Outpatient")).toBeInTheDocument();
    expect(
      await screen.findByText(
        "finance.journal_entry.posted · JournalEntry · accountant",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Unmatched 0 · Matched 0 · Reconciled 0/),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Unavailable").length).toBeGreaterThan(0);
  });

  it("keeps the bar chart visible when there is no posted activity", async () => {
    mockRecords([submitted], []);
    render(
      <AuthContext.Provider value={auth()}>
        <FinanceAccountingWorkspace
          permissions={[
            {
              module_code: "FR-FIN",
              resource_code: "report",
              action: "view",
            },
          ]}
        />
      </AuthContext.Provider>,
    );

    expect(
      await screen.findByRole("img", {
        name: "Monthly posted income and expenses bar chart",
      }),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(
        "No posted revenue or expense activity for these filters.",
      ),
    ).toBeInTheDocument();
  });

  it("does not list implemented bank and cost-centre workspaces as unavailable", async () => {
    render(
      <AuthContext.Provider value={auth()}>
        <FinanceAccountingWorkspace
          permissions={[
            {
              module_code: "FR-FIN",
              resource_code: "report",
              action: "view",
            },
            {
              module_code: "FR-FIN",
              resource_code: "bank_account",
              action: "view",
            },
            {
              module_code: "FR-FIN",
              resource_code: "cost_centre",
              action: "view",
            },
          ]}
        />
      </AuthContext.Provider>,
    );

    fireEvent.click(
      await screen.findByRole("button", { name: "Other Finance Workflows" }),
    );

    expect(
      screen.getByRole("button", { name: "Bank & Reconciliation" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Cost Centres" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Bank accounts and statement reconciliation"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText("Cost centres and department attribution"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText("Expense classification, approval and reporting"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /Expense drafts, evidence, and independent Department then Finance decisions are available/,
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Petty cash register and reconciliation"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Inventory and asset financial posting"),
    ).toBeInTheDocument();
  });

  it("opens expense approvals using the server-provided Finance permission", async () => {
    render(
      <AuthContext.Provider value={auth()}>
        <FinanceAccountingWorkspace
          permissions={[
            {
              module_code: "FR-FIN",
              resource_code: "expense_approval",
              action: "view",
            },
          ]}
        />
      </AuthContext.Provider>,
    );

    expect(
      await screen.findByRole("heading", { name: "Expense approval queue" }),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/expense-approvals/?page_size=100",
      ),
    );
  });

  it("shows provisional department totals and requests report filters", async () => {
    render(
      <AuthContext.Provider value={auth()}>
        <FinanceAccountingWorkspace
          permissions={[
            {
              module_code: "FR-FIN",
              resource_code: "report",
              action: "view",
            },
          ]}
        />
      </AuthContext.Provider>,
    );

    fireEvent.click(
      await screen.findByRole("button", {
        name: "Department Revenue & Expense",
      }),
    );
    expect(
      await screen.findByText("Department revenue and expense"),
    ).toBeInTheDocument();
    expect(screen.getAllByText("OPD · Outpatient").length).toBeGreaterThan(1);
    expect(
      screen.getByText(/Unattributed: revenue 5.00, expenses 2.00/),
    ).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("From"), {
      target: { value: "2026-04-01" },
    });
    fireEvent.change(screen.getByLabelText("To"), {
      target: { value: "2026-04-30" },
    });
    fireEvent.change(screen.getByLabelText("Department"), {
      target: { value: "dept-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Generate report" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/reports/department-revenue-expense/?from=2026-04-01&to=2026-04-30&department_id=dept-1",
      ),
    );
  });

  it("shows quarantined journal evidence without exposing a download link", async () => {
    render(
      <AuthContext.Provider value={auth()}>
        <FinanceAccountingWorkspace
          permissions={[
            {
              module_code: "FR-FIN",
              resource_code: "journal_entry",
              action: "view",
            },
            {
              module_code: "FR-FIN",
              resource_code: "journal_attachment",
              action: "view",
            },
          ]}
        />
      </AuthContext.Provider>,
    );
    await screen.findByText("J-1");
    fireEvent.click(screen.getByRole("button", { name: "Attachments" }));
    expect(
      await screen.findByText("evidence.pdf · quarantined"),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: "Download" }),
    ).not.toBeInTheDocument();
  });
});
