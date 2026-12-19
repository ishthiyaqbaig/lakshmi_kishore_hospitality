import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  AuthContext,
  type AuthContextValue,
} from "@/features/iam/authContextHelpers";

import { FinanceAccountingWorkspace } from "./FinanceAccountingWorkspace";

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequest: api.request }));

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

function mockRecords(journals = [submitted]) {
  api.request.mockImplementation(async (path: string) => {
    if (path.includes("/attachments/"))
      return {
        data: [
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
        ],
      };
    if (path.startsWith("/finance/dashboard/"))
      return {
        data: {
          income: "40.00",
          expenses: "10.00",
          net_operating_balance: "30.00",
          revenue_expense_trends: [
            { month: "2026-01", income: "40.00", expenses: "10.00" },
          ],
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
        },
      };
    if (path.startsWith("/finance/audit-history/"))
      return { data: { results: [] } };
    if (path.startsWith("/finance/accounts/")) return { data: [account] };
    if (path.startsWith("/finance/fiscal-years/")) return { data: [] };
    if (path.startsWith("/finance/periods/")) return { data: [period] };
    if (path.startsWith("/finance/journal-entries/")) return { data: journals };
    return { data: {} };
  });
}

describe("FinanceAccountingWorkspace", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockRecords();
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
    expect(await screen.findByText("2026-01")).toBeInTheDocument();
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
