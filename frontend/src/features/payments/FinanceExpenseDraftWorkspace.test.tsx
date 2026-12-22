import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FinanceExpenseDraftWorkspace } from "./FinanceExpenseDraftWorkspace";

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("@/lib/api/client", () => ({
  apiRequest: api.request,
  apiUrl: (path: string) => path,
}));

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
  settlement_method: "bank_transfer" as const,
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

const departmentCostCentres = [
  {
    id: "cost-centre-1",
    code: "ADMIN-01",
    name: "Administration",
    department: "department-1",
    department_name: "Administration",
    is_active: true,
  },
];

const cleanEvidence = {
  id: "evidence-1",
  expense_id: expense.id,
  original_filename: "invoice.pdf",
  document_reference: "INV-101",
  evidence_type: "supplier_invoice_bill",
  mime_type: "application/pdf",
  file_size_bytes: 32,
  sha256_checksum: "a".repeat(64),
  status: "safe" as const,
  uploaded_by_id: "maker-1",
  created_at: "2026-06-18T10:00:00Z",
  scanned_at: "2026-06-18T10:02:00Z",
  download_url: "/api/v1/finance/expense-evidence/evidence-1/download/",
};

const requiredEvidencePolicy = {
  id: "policy-1",
  category_id: "category-1",
  evidence_type: "supplier_invoice_bill",
  is_active: true,
};

function createApprovalAttempt(
  decisions: Array<{
    id: string;
    stage: "department" | "finance";
    decision: "approved" | "rejected";
    decided_by_id: string;
    decided_at: string;
    reason: string;
  }> = [],
) {
  return {
    id: "attempt-1",
    attempt_number: 1,
    submitted_by_id: "maker-1",
    submitted_at: "2026-06-18T11:00:00Z",
    evidence_exception_reason: "",
    decisions,
  };
}

type WorkflowExpense = Omit<typeof expense, "status" | "cost_centre_id"> & {
  status:
    "draft" | "submitted" | "department_approved" | "approved" | "rejected";
  cost_centre_id: string | null;
  approval_attempts: Array<ReturnType<typeof createApprovalAttempt>>;
};

function mockApprovalWorkflow(
  initialStatus: "submitted" | "department_approved",
) {
  let detail: WorkflowExpense = {
    ...expense,
    cost_centre_id: "cost-centre-1",
    status: initialStatus,
    approval_attempts: [createApprovalAttempt()],
  };
  let queue = [detail];
  api.request.mockImplementation((path: string, options?: RequestInit) => {
    if (path.startsWith("/finance/expense-categories/"))
      return Promise.resolve(success(expenseCategories));
    if (path.startsWith("/finance/cost-centres/"))
      return Promise.resolve(success(departmentCostCentres));
    if (path.startsWith("/finance/expense-evidence-policies/"))
      return Promise.resolve(success([requiredEvidencePolicy]));
    if (path.startsWith("/finance/expense-approvals/"))
      return Promise.resolve(success(queue));
    if (path === `/finance/expenses/${expense.id}/evidence/`)
      return Promise.resolve(success([cleanEvidence]));
    if (path === `/finance/expenses/${expense.id}/`)
      return Promise.resolve(success(detail));
    if (path.endsWith("/approve/") && options?.method === "POST") {
      const body = JSON.parse(String(options.body)) as {
        stage: "department" | "finance";
      };
      const priorDecisions = detail.approval_attempts[0].decisions;
      const decision = {
        id: `decision-${body.stage}`,
        stage: body.stage,
        decision: "approved" as const,
        decided_by_id: "reviewer-1",
        decided_at: "2026-06-18T12:00:00Z",
        reason: "",
      };
      detail = {
        ...detail,
        status:
          body.stage === "department" ? "department_approved" : "approved",
        approval_attempts: [
          createApprovalAttempt([...priorDecisions, decision]),
        ],
      };
      queue = body.stage === "department" ? [detail] : [];
      return Promise.resolve(success(detail));
    }
    if (path.endsWith("/reject/") && options?.method === "POST") {
      const body = JSON.parse(String(options.body)) as { reason: string };
      detail = {
        ...detail,
        status: "rejected",
        approval_attempts: [
          createApprovalAttempt([
            {
              id: "decision-rejected",
              stage: initialStatus === "submitted" ? "department" : "finance",
              decision: "rejected",
              decided_by_id: "reviewer-1",
              decided_at: "2026-06-18T12:00:00Z",
              reason: body.reason,
            },
          ]),
        ],
      };
      queue = [];
      return Promise.resolve(success(detail));
    }
    return Promise.resolve(success([]));
  });
}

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
        /Submission and two-stage approval are available where the server grants access/,
      ),
    ).toBeInTheDocument();
    expect(api.request).toHaveBeenCalledWith(
      "/finance/expenses/?page=1",
    );
  });

  it("sends one idempotent create and reports success only after confirmation", async () => {
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (path.startsWith("/finance/expense-categories/"))
        return Promise.resolve(success(expenseCategories));
      if (path.startsWith("/finance/cost-centres/"))
        return Promise.resolve(success(departmentCostCentres));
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
      screen.getByRole("button", { name: "Filter expenses" }),
    );
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/expenses/?search=office&from=2026-06-01&page=1",
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/expenses/?search=office&from=2026-06-01&page=2",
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
      screen.getByRole("button", { name: "Filter expenses" }),
    );
    expect(
      await screen.findByText("No expense drafts match these filters."),
    ).toBeInTheDocument();
  });

  it("shows the all-status register and sends an exact status filter", async () => {
    render(
      <FinanceExpenseDraftWorkspace
        canView
        canCreate={false}
        canEdit={false}
        canViewCategories
      />,
    );
    expect(await screen.findByText("Expense register")).toBeInTheDocument();
    expect(api.request).toHaveBeenCalledWith("/finance/expenses/?page=1");

    fireEvent.change(screen.getByLabelText("Status"), {
      target: { value: "rejected" },
    });
    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/expenses/?status=rejected&page=1",
      ),
    );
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
      if (path === "/finance/expenses/?page=1")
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
    const fileInput = screen.getByLabelText(
      /Evidence file/,
    ) as HTMLInputElement;
    Object.defineProperty(fileInput, "files", {
      configurable: true,
      value: [file],
    });
    fireEvent.change(fileInput, {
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

  it("edits a saved draft through its detail endpoint", async () => {
    const updated = { ...expense, description: "Updated supplies" };
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (path.startsWith("/finance/expense-categories/"))
        return Promise.resolve(success(expenseCategories));
      if (
        path === "/finance/expenses/expense-1/" &&
        options?.method === "PATCH"
      )
        return Promise.resolve(success(updated));
      if (path === "/finance/expenses/expense-1/")
        return Promise.resolve(success(expense));
      return Promise.resolve(success([expense]));
    });
    render(
      <FinanceExpenseDraftWorkspace
        canView
        canCreate={false}
        canEdit
        canViewCategories
        canViewCostCentres
      />,
    );
    await screen.findByText("SYN-EXP-001");
    fireEvent.click(screen.getByRole("button", { name: "View" }));
    fireEvent.click(await screen.findByRole("button", { name: "Edit draft" }));
    expect(
      screen.getByLabelText("Department-linked cost centre"),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/^Requested settlement method/)).toHaveValue(
      "bank_transfer",
    );
    fireEvent.change(screen.getByLabelText("Description"), {
      target: { value: "Updated supplies" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() =>
      expect(api.request).toHaveBeenCalledWith(
        "/finance/expenses/expense-1/",
        expect.objectContaining({
          method: "PATCH",
          body: expect.stringContaining("Updated supplies"),
        }),
      ),
    );
    expect(
      await screen.findByText(
        "Expense draft updated. No expense was approved or posted.",
      ),
    ).toBeInTheDocument();
  });

  it("shows category evidence requirements and submits once after validation", async () => {
    let current: WorkflowExpense = {
      ...expense,
      cost_centre_id: "cost-centre-1",
      status: "draft" as const,
      approval_attempts: [],
    };
    const submitted = {
      ...current,
      status: "submitted" as const,
      approval_attempts: [createApprovalAttempt()],
    };
    api.request.mockImplementation((path: string) => {
      if (path.startsWith("/finance/expense-categories/"))
        return Promise.resolve(success(expenseCategories));
      if (path.startsWith("/finance/cost-centres/"))
        return Promise.resolve(success(departmentCostCentres));
      if (path.startsWith("/finance/expense-evidence-policies/"))
        return Promise.resolve(success([requiredEvidencePolicy]));
      if (path === `/finance/expenses/${expense.id}/evidence/`)
        return Promise.resolve(success([cleanEvidence]));
      if (path === `/finance/expenses/${expense.id}/submit/`) {
        current = submitted;
        return Promise.resolve(success(submitted));
      }
      if (path === `/finance/expenses/${expense.id}/`)
        return Promise.resolve(success(current));
      return Promise.resolve(success([expense]));
    });
    render(
      <FinanceExpenseDraftWorkspace
        canView
        canCreate={false}
        canEdit
        canViewCategories
        canViewEvidence
        canViewCostCentres
        canViewEvidencePolicy
        canSubmit
      />,
    );
    await screen.findByText("SYN-EXP-001");
    fireEvent.click(screen.getByRole("button", { name: "View" }));
    expect(
      await screen.findByText("supplier_invoice_bill: clean evidence attached"),
    ).toBeInTheDocument();
    const submit = await screen.findByRole("button", {
      name: "Submit expense",
    });
    fireEvent.click(submit);
    fireEvent.click(submit);

    await screen.findByText(/Expense submitted for Department approval/);
    expect(
      api.request.mock.calls.filter(
        ([path, options]) =>
          path === `/finance/expenses/${expense.id}/submit/` &&
          (options as RequestInit | undefined)?.method === "POST",
      ),
    ).toHaveLength(1);
    expect(
      await screen.findByText(/^Expense submitted for Department approval/),
    ).toBeInTheDocument();
  });

  it("shows backend submission validation failures without changing status", async () => {
    api.request.mockImplementation((path: string) => {
      if (path.startsWith("/finance/expense-categories/"))
        return Promise.resolve(success(expenseCategories));
      if (path.startsWith("/finance/cost-centres/"))
        return Promise.resolve(success(departmentCostCentres));
      if (path.startsWith("/finance/expense-evidence-policies/"))
        return Promise.resolve(success([requiredEvidencePolicy]));
      if (path === `/finance/expenses/${expense.id}/submit/`)
        return Promise.reject({
          error: {
            code: "validation_error",
            message: "Submission validation failed.",
            field_errors: {
              evidence: ["Required evidence must have a clean scan."],
            },
          },
        });
      if (path === `/finance/expenses/${expense.id}/`)
        return Promise.resolve(
          success({ ...expense, cost_centre_id: "cost-centre-1" }),
        );
      return Promise.resolve(success([expense]));
    });
    render(
      <FinanceExpenseDraftWorkspace
        canView
        canCreate={false}
        canEdit
        canViewCategories
        canViewCostCentres
        canViewEvidencePolicy
        canSubmit
      />,
    );
    await screen.findByText("SYN-EXP-001");
    fireEvent.click(screen.getByRole("button", { name: "View" }));
    await screen.findByText(
      "supplier_invoice_bill: evidence view permission needed to check scan status",
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Submit expense" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Required evidence must have a clean scan.",
    );
    expect(screen.getByText("Draft · expense-1")).toBeInTheDocument();
  });

  it("routes Department then Finance approval, preserves history and prevents duplicate clicks", async () => {
    mockApprovalWorkflow("submitted");
    render(
      <FinanceExpenseDraftWorkspace
        canView={false}
        canCreate={false}
        canEdit={false}
        canViewCategories
        canViewEvidence
        canViewApprovals
        canDepartmentApprove
        canDepartmentReject
        canFinanceApprove
        canFinanceReject
        currentUserId="reviewer-1"
      />,
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Review expense" }),
    );
    const departmentApprove = await screen.findByRole("button", {
      name: "Approve",
    });
    fireEvent.click(departmentApprove);
    fireEvent.click(departmentApprove);

    await screen.findByRole("heading", { name: "Finance decision" });
    const financeApprove = await screen.findByRole("button", {
      name: "Approve",
    });
    fireEvent.click(financeApprove);
    await screen.findByText(/Finance approved · Unpaid/);

    const approvalCalls = api.request.mock.calls.filter(
      ([path, options]) =>
        path.endsWith("/approve/") && options?.method === "POST",
    );
    expect(approvalCalls).toHaveLength(2);
    expect(JSON.parse(String(approvalCalls[0][1]?.body))).toEqual({
      stage: "department",
    });
    expect(JSON.parse(String(approvalCalls[1][1]?.body))).toEqual({
      stage: "finance",
    });
    expect(
      screen.getByText(/Department approved by reviewer-1/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Finance approved by reviewer-1/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/remains unpaid and no accounting posting occurred/),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText("Payment provider integration placeholder"),
    ).toHaveTextContent(/Payments\/Integration owner must connect an authorized provider adapter/);
  });

  it.each([
    { initialStatus: "submitted" as const, stage: "department" as const },
    {
      initialStatus: "department_approved" as const,
      stage: "finance" as const,
    },
  ])(
    "requires a rejection reason and shows the $stage rejection history",
    async ({ initialStatus, stage }) => {
      mockApprovalWorkflow(initialStatus);
      render(
        <FinanceExpenseDraftWorkspace
          canView={false}
          canCreate={false}
          canEdit={false}
          canViewCategories
          canViewEvidence
          canViewApprovals
          canDepartmentReject
          canFinanceReject
          currentUserId="reviewer-1"
        />,
      );
      fireEvent.click(
        await screen.findByRole("button", { name: "Review expense" }),
      );
      const reject = await screen.findByRole("button", { name: "Reject" });
      expect(reject).toBeDisabled();
      fireEvent.change(screen.getByLabelText("Rejection reason"), {
        target: { value: "Invoice is missing supplier details" },
      });
      fireEvent.click(reject);

      await screen.findByText("Rejected · expense-1");
      expect(
        screen.getByText(/Reason: Invoice is missing supplier details/),
      ).toBeInTheDocument();
      const request = api.request.mock.calls.find(
        ([path, options]) =>
          path.endsWith("/reject/") && options?.method === "POST",
      );
      expect(JSON.parse(String(request?.[1]?.body))).toEqual({
        stage,
        reason: "Invoice is missing supplier details",
      });
    },
  );

  it("hides approval actions for the creator and displays permission-denied responses", async () => {
    mockApprovalWorkflow("submitted");
    const view = render(
      <FinanceExpenseDraftWorkspace
        canView={false}
        canCreate={false}
        canEdit={false}
        canViewCategories
        canViewEvidence
        canViewApprovals
        canDepartmentApprove
        canDepartmentReject
        canFinanceApprove
        canFinanceReject
        currentUserId="maker-1"
      />,
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Review expense" }),
    );
    expect(
      await screen.findByText(
        "The expense creator cannot approve or reject this expense.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Approve" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Reject" }),
    ).not.toBeInTheDocument();

    view.unmount();
    mockApprovalWorkflow("submitted");
    api.request.mockImplementation((path: string) => {
      if (path === "/finance/expense-approvals/?page_size=100")
        return Promise.resolve(success([{ ...expense, status: "submitted" }]));
      if (path === `/finance/expenses/${expense.id}/`)
        return Promise.resolve(success({ ...expense, status: "submitted" }));
      if (path.endsWith("/approve/"))
        return Promise.reject({
          error: {
            code: "permission_denied",
            message: "Required permission scope is not granted.",
          },
        });
      return Promise.resolve(success([cleanEvidence]));
    });
    render(
      <FinanceExpenseDraftWorkspace
        canView={false}
        canCreate={false}
        canEdit={false}
        canViewCategories
        canViewEvidence
        canViewApprovals
        canDepartmentApprove
        canFinanceApprove
        currentUserId="reviewer-1"
      />,
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Review expense" }),
    );
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect(
      await screen.findByText("Required permission scope is not granted."),
    ).toBeInTheDocument();
  });

  it("shows validation feedback for an unsupported evidence file without uploading it", async () => {
    api.request.mockImplementation((path: string, options?: RequestInit) => {
      if (
        path === `/finance/expenses/${expense.id}/evidence/` &&
        options?.method === "POST"
      )
        return Promise.resolve(success(cleanEvidence));
      if (path === `/finance/expenses/${expense.id}/evidence/`)
        return Promise.resolve(success([]));
      if (path === `/finance/expenses/${expense.id}/`)
        return Promise.resolve(success(expense));
      return Promise.resolve(success([expense]));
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
    const fileInput = (await screen.findByLabelText(
      /Evidence file/,
    )) as HTMLInputElement;
    Object.defineProperty(fileInput, "files", {
      configurable: true,
      value: [
        new File(["not allowed"], "invoice.exe", {
          type: "application/octet-stream",
        }),
      ],
    });
    fireEvent.change(fileInput);
    fireEvent.submit(
      screen.getByRole("button", { name: "Upload evidence" }).closest("form")!,
    );

    expect(
      await screen.findByText(
        "Evidence must be PDF, PNG, JPEG or DOCX and no larger than 10 MB.",
      ),
    ).toBeInTheDocument();
    expect(
      api.request.mock.calls.some(
        ([path, options]) =>
          path === `/finance/expenses/${expense.id}/evidence/` &&
          options?.method === "POST",
      ),
    ).toBe(false);
  });

  it("reports loading and API errors", async () => {
    let rejectRequest!: (reason: unknown) => void;
    api.request.mockImplementation(
      () =>
        new Promise((_resolve, reject) => {
          rejectRequest = reject;
        }),
    );
    render(
      <FinanceExpenseDraftWorkspace
        canView
        canCreate={false}
        canEdit={false}
        canViewCategories={false}
      />,
    );
    expect(screen.getByText(/Loading expense drafts/)).toBeInTheDocument();
    rejectRequest({ error: { message: "Hospital scope is unavailable." } });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Hospital scope is unavailable.",
    );
  });
});
