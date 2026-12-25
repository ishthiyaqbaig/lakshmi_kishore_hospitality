import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FinanceExpenseDraftWorkspace } from "./FinanceExpenseDraftWorkspace";

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequest: api.request }));

function success<T>(
  data: T,
  pagination: {
    next: string | null;
    previous: string | null;
  } | null = null,
) {
  return {
    data,
    meta: { pagination },
    links: pagination
      ? { next: pagination.next, previous: pagination.previous }
      : null,
  };
}

const expense = {
  id: "expense-1",
  expense_date: "2026-06-18",
  payee_name: "Synthetic office supplier",
  description: "Synthetic office supplies",
  expense_type: "vendor_expense",
  employee_claim_details: "",
  emergency_justification: "",
  amount: "125.50",
  currency_code: "INR" as const,
  reference_number: "SYN-EXP-001",
  cost_centre_id: null,
  category_id: "category-1",
  subcategory_id: "subcategory-1",
  status: "draft" as const,
  created_by_id: "maker-1",
  created_at: "2026-06-18T10:00:00Z",
  updated_by_id: "maker-1",
  updated_at: "2026-06-18T10:00:00Z",
  audit_history: [
    {
      id: "audit-1",
      event_time: "2026-06-18T10:00:00Z",
      actor: "finance-maker",
      action: "finance.expense.draft_created",
      outcome: "success",
    },
  ],
};

const expenseCategories = [
  {
    id: "category-1",
    parent_id: null,
    name: "Administration",
    is_active: true,
  },
  {
    id: "subcategory-1",
    parent_id: "category-1",
    name: "Office supplies",
    is_active: true,
  },
];

async function fillExpense() {
  fireEvent.change(screen.getByLabelText("Expense type"), {
    target: { value: "vendor_expense" },
  });
  await screen.findByRole("option", { name: "Administration" });
  fireEvent.change(screen.getByLabelText("Expense category"), {
    target: { value: "category-1" },
  });
  fireEvent.change(screen.getByLabelText("Expense subcategory"), {
    target: { value: "subcategory-1" },
  });
  fireEvent.change(screen.getByLabelText("Expense date"), {
    target: { value: "2026-06-18" },
  });
  fireEvent.change(screen.getByLabelText("Payee"), {
    target: { value: "Synthetic office supplier" },
  });
  fireEvent.change(screen.getByLabelText("Amount (INR)"), {
    target: { value: "125.50" },
  });
  fireEvent.change(screen.getByLabelText("Reference"), {
    target: { value: "SYN-EXP-001" },
  });
  fireEvent.change(screen.getByLabelText("Description"), {
    target: { value: "Synthetic office supplies" },
  });
}

describe("Finance expense draft capture", () => {
  beforeEach(() => {
    api.request.mockReset();
    api.request.mockImplementation((path: string) =>
      Promise.resolve(
        path.startsWith("/finance/expense-categories/")
          ? success([
              {
                id: "category-1",
                parent_id: null,
                name: "Administration",
                is_active: true,
              },
              {
                id: "subcategory-1",
                parent_id: "category-1",
                name: "Office supplies",
                is_active: true,
              },
            ])
          : success([expense], { next: null, previous: null }),
      ),
    );
  });

  it("shows the policy boundary and loads persisted drafts", async () => {
    render(
      <FinanceExpenseDraftWorkspace
        canView
        canCreate={false}
        canEdit={false}
        canViewCategories
      />,
    );

    expect(await screen.findByText("SYN-EXP-001")).toBeInTheDocument();
    expect(
      screen.getByText(
        /Draft capture records the expense type, category and subcategory/,
      ),
    ).toBeInTheDocument();
    expect(api.request).toHaveBeenCalledWith(
      "/finance/expenses/?status=draft&page=1",
    );
  });

  it("sends one idempotent create and reports success only after confirmation", async () => {
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (path.startsWith("/finance/expense-categories/"))
        return Promise.resolve(success(expenseCategories));
      if (path === "/finance/expenses/" && options?.method === "POST")
        return Promise.resolve(success(expense));
      return Promise.resolve(
        success([expense], { next: null, previous: null }),
      );
    });
    render(
      <FinanceExpenseDraftWorkspace
        canView={false}
        canCreate
        canEdit={false}
        canViewCategories
      />,
    );
    await fillExpense();

    const submit = screen.getByRole("button", { name: "Save expense draft" });
    fireEvent.click(submit);
    fireEvent.click(submit);

    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/expenses/",
        expect.objectContaining({
          method: "POST",
          headers: { "Idempotency-Key": expect.any(String) },
          body: expect.stringContaining(
            '"category_id":"category-1","subcategory_id":"subcategory-1"',
          ),
        }),
      ),
    );
    const posts = api.request.mock.calls.filter(
      ([path, options]) =>
        path === "/finance/expenses/" &&
        (options as RequestInit | undefined)?.method === "POST",
    );
    expect(posts).toHaveLength(1);
    expect(
      await screen.findByText(
        "Expense draft saved. No expense was approved or posted.",
      ),
    ).toBeInTheDocument();
    expect(api.request).not.toHaveBeenCalledWith(
      "/finance/expenses/expense-1/",
      expect.anything(),
    );
  });

  it("reuses the idempotency key after failure and changes it when payload changes", async () => {
    let posts = 0;
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (path.startsWith("/finance/expense-categories/"))
        return Promise.resolve(success(expenseCategories));
      if (path === "/finance/expenses/" && options?.method === "POST") {
        posts += 1;
        return posts === 1
          ? Promise.reject(new TypeError("Failed to fetch"))
          : Promise.resolve(success(expense));
      }
      return Promise.resolve(success([]));
    });
    const initialView = render(
      <FinanceExpenseDraftWorkspace
        canView={false}
        canCreate
        canEdit={false}
        canViewCategories
      />,
    );
    await fillExpense();
    fireEvent.click(screen.getByRole("button", { name: "Save expense draft" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The expense draft was not saved.",
    );
    fireEvent.click(screen.getByRole("button", { name: "Save expense draft" }));
    expect(
      await screen.findByText(
        "Expense draft saved. No expense was approved or posted.",
      ),
    ).toBeInTheDocument();
    let requests = api.request.mock.calls.filter(
      ([path, options]) =>
        path === "/finance/expenses/" &&
        (options as RequestInit | undefined)?.method === "POST",
    );
    expect(requests).toHaveLength(2);
    expect((requests[0][1] as RequestInit).headers).toEqual(
      (requests[1][1] as RequestInit).headers,
    );

    initialView.unmount();
    api.request.mockClear();
    api.request.mockImplementation((path: string) =>
      Promise.resolve(
        path.startsWith("/finance/expense-categories/")
          ? success(expenseCategories)
          : success(expense),
      ),
    );
    const view = render(
      <FinanceExpenseDraftWorkspace
        canView={false}
        canCreate
        canEdit={false}
        canViewCategories
      />,
    );
    await fillExpense();
    fireEvent.change(screen.getByLabelText("Description"), {
      target: { value: "Changed synthetic expense" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save expense draft" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/expenses/",
        expect.objectContaining({
          headers: { "Idempotency-Key": expect.any(String) },
        }),
      ),
    );
    requests = api.request.mock.calls.filter(
      ([path, options]) =>
        path === "/finance/expenses/" &&
        (options as RequestInit | undefined)?.method === "POST",
    );
    expect(requests).toHaveLength(1);
    expect((requests[0][1] as RequestInit).body).toContain(
      "Changed synthetic expense",
    );
    view.unmount();
  });

  it("preserves filters across pagination and displays empty results", async () => {
    api.request.mockImplementation((path: string) => {
      if (path.includes("page=2"))
        return Promise.resolve(
          success([expense], {
            next: null,
            previous: "/api/v1/finance/expenses/?page=1",
          }),
        );
      if (path.includes("search=missing"))
        return Promise.resolve(success([], { next: null, previous: null }));
      return Promise.resolve(
        success([expense], {
          next: "/api/v1/finance/expenses/?page=2",
          previous: null,
        }),
      );
    });
    render(
      <FinanceExpenseDraftWorkspace
        canView
        canCreate={false}
        canEdit={false}
        canViewCategories
      />,
    );
    await screen.findByText("SYN-EXP-001");
    fireEvent.change(
      screen.getByLabelText("Search payee, description or reference"),
      {
        target: { value: "office" },
      },
    );
    fireEvent.change(screen.getByLabelText("From"), {
      target: { value: "2026-06-01" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Filter expense drafts" }),
    );
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/expenses/?search=office&from=2026-06-01&status=draft&page=1",
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/expenses/?search=office&from=2026-06-01&status=draft&page=2",
      ),
    );
    expect(screen.getByRole("button", { name: "Previous" })).toBeEnabled();

    fireEvent.change(
      screen.getByLabelText("Search payee, description or reference"),
      {
        target: { value: "missing" },
      },
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Filter expense drafts" }),
    );
    expect(
      await screen.findByText("No expense drafts match these filters."),
    ).toBeInTheDocument();
  });

  it("uploads append-only evidence as multipart data and labels quarantine state", async () => {
    const evidence = {
      id: "evidence-1",
      expense_id: expense.id,
      original_filename: "invoice.pdf",
      document_reference: "INV-101",
      evidence_type: "supplier_invoice_bill",
      mime_type: "application/pdf",
      file_size_bytes: 32,
      sha256_checksum: "a".repeat(64),
      status: "quarantined" as const,
      uploaded_by_id: "maker-1",
      created_at: "2026-06-18T10:00:00Z",
      scanned_at: null,
      download_url: "/api/v1/finance/expense-evidence/evidence-1/download/",
    };
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (path.startsWith("/finance/expense-categories/"))
        return Promise.resolve(success(expenseCategories));
      if (path === "/finance/expenses/?status=draft&page=1")
        return Promise.resolve(
          success([expense], { next: null, previous: null }),
        );
      if (
        path === `/finance/expenses/${expense.id}/evidence/` &&
        options?.method === "POST"
      )
        return Promise.resolve(success(evidence));
      if (path === `/finance/expenses/${expense.id}/evidence/`)
        return Promise.resolve(success([evidence]));
      return Promise.resolve(success(expense));
    });
    render(
      <FinanceExpenseDraftWorkspace
        canView
        canCreate={false}
        canEdit={false}
        canViewCategories
        canViewEvidence
        canUploadEvidence
      />,
    );
    await screen.findByText("SYN-EXP-001");
    fireEvent.click(screen.getByRole("button", { name: "View" }));
    await screen.findByLabelText(/Evidence file/);
    const evidenceReference = screen
      .getAllByLabelText("Document reference")
      .at(-1)!;
    fireEvent.change(evidenceReference, {
      target: { value: "INV-101" },
    });
    fireEvent.change(screen.getByLabelText("Evidence type"), {
      target: { value: "supplier_invoice_bill" },
    });
    const file = new File(["%PDF-synthetic"], "invoice.pdf", {
      type: "application/pdf",
    });
    fireEvent.change(screen.getByLabelText(/Evidence file/), {
      target: { files: [file] },
    });
    fireEvent.submit(evidenceReference.closest("form")!);
    expect(
      await screen.findByText(/Evidence uploaded to quarantine/),
    ).toBeInTheDocument();
    expect(api.request).toHaveBeenCalledWith(
      `/finance/expenses/${expense.id}/evidence/`,
      expect.objectContaining({ method: "POST", body: expect.any(FormData) }),
    );
  });
});
