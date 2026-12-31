import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest, apiUrl } from "@/lib/api/client";

type ExpenseDraft = {
  id: string;
  expense_date: string;
  payee_name: string;
  description: string;
  expense_type: string | null;
  employee_claim_details: string;
  emergency_justification: string;
  amount: string;
  currency_code: "INR";
  settlement_method: "bank_transfer" | "cheque" | "cash" | "";
  reference_number: string;
  cost_centre_id: string | null;
  category_id: string | null;
  subcategory_id: string | null;
  status:
    "draft" | "submitted" | "department_approved" | "approved" | "rejected";
  created_by_id: string | null;
  created_at: string;
  updated_by_id: string | null;
  updated_at: string;
  accounting_journal_id?: string | null;
  payment_status?: string;
  audit_history?: Array<{
    id: string;
    event_time: string;
    actor: string | null;
    action: string;
    outcome: string;
  }>;
  approval_attempts?: ApprovalAttempt[];
};

type ApprovalAttempt = {
  id: string;
  attempt_number: number;
  submitted_by_id: string;
  submitted_at: string;
  evidence_exception_reason: string;
  decisions: Array<{
    id: string;
    stage: "department" | "finance";
    decision: "approved" | "rejected";
    decided_by_id: string;
    decided_at: string;
    reason: string;
  }>;
};

type ExpensePage = {
  next: string | null;
  previous: string | null;
};
type ExpenseCategory = {
  id: string;
  parent_id: string | null;
  name: string;
  is_active: boolean;
};
type ExpenseCostCentre = {
  id: string;
  code: string;
  name: string;
  department: string | null;
  department_name: string | null;
  is_active: boolean;
};
type ExpenseAccount = {
  id: string;
  code: string;
  name: string;
  account_type: string;
  is_active: boolean;
  is_postable: boolean;
};
type EvidencePolicy = {
  id: string;
  category_id: string;
  evidence_type: string;
  is_active: boolean;
};
type ExpenseEvidence = {
  id: string;
  expense_id: string;
  original_filename: string;
  document_reference: string;
  evidence_type: string;
  mime_type: string;
  file_size_bytes: number;
  sha256_checksum: string;
  status: "quarantined" | "safe" | "rejected";
  uploaded_by_id: string;
  created_at: string;
  scanned_at: string | null;
  download_url: string;
};

type PendingCreate = { fingerprint: string; key: string };

function query(values: Record<string, string>) {
  const params = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  const encoded = params.toString();
  return encoded ? `?${encoded}` : "";
}

function nextPageNumber(next: string | null) {
  if (!next) return null;
  const parsed = new URL(next, window.location.origin);
  const page = Number(parsed.searchParams.get("page"));
  return Number.isInteger(page) && page > 0 ? page : null;
}

function errorMessage(error: unknown, fallback: string) {
  if (!error || typeof error !== "object") return fallback;
  const payload = error as {
    error?: {
      code?: string;
      message?: string;
      field_errors?: Record<string, string[]> | null;
    };
  };
  const details = payload.error;
  if (!details) return fallback;
  const fieldErrors = details.field_errors;
  if (fieldErrors) {
    const text = Object.entries(fieldErrors)
      .flatMap(([field, messages]) =>
        messages.map((message) => `${field}: ${message}`),
      )
      .join(" ");
    if (text) return text;
  }
  const message = details.message?.trim();
  if (message) return message;
  if (details.code?.includes("permission"))
    return "Finance permission was denied for this action.";
  if (details.code?.includes("scope"))
    return "Hospital or department scope does not allow this action.";
  return fallback;
}

function statusLabel(status: ExpenseDraft["status"]) {
  return {
    draft: "Draft",
    submitted: "Submitted · Department approval pending",
    department_approved: "Department approved · Finance approval pending",
    approved: "Finance approved · Unpaid",
    rejected: "Rejected",
  }[status];
}

export function FinanceExpenseDraftWorkspace({
  canViewAccounts = false,
  canView,
  canCreate,
  canEdit,
  canViewCategories,
  canViewEvidence = false,
  canUploadEvidence = false,
  canViewCostCentres = false,
  canViewEvidencePolicy = false,
  canSubmit = false,
  canViewApprovals = false,
  canApprove = false,
  canReject = false,
  currentUserId = null,
}: {
  canViewAccounts?: boolean;
  canView: boolean;
  canCreate: boolean;
  canEdit: boolean;
  canViewCategories: boolean;
  canViewEvidence?: boolean;
  canUploadEvidence?: boolean;
  canViewCostCentres?: boolean;
  canViewEvidencePolicy?: boolean;
  canSubmit?: boolean;
  canViewApprovals?: boolean;
  canApprove?: boolean;
  canReject?: boolean;
  currentUserId?: string | null;
}) {
  const [rows, setRows] = useState<ExpenseDraft[]>([]);
  const [approvalRows, setApprovalRows] = useState<ExpenseDraft[]>([]);
  const [approvalLoading, setApprovalLoading] = useState(false);
  const [categories, setCategories] = useState<ExpenseCategory[]>([]);
  const [costCentres, setCostCentres] = useState<ExpenseCostCentre[]>([]);
  const [accounts, setAccounts] = useState<ExpenseAccount[]>([]);
  const [evidencePolicies, setEvidencePolicies] = useState<EvidencePolicy[]>(
    [],
  );
  const [policyLoading, setPolicyLoading] = useState(false);
  const [policyLoadFailed, setPolicyLoadFailed] = useState(false);
  const [categoryId, setCategoryId] = useState("");
  const [subcategoryId, setSubcategoryId] = useState("");
  const [costCentreId, setCostCentreId] = useState("");
  const [expenseAccountId, setExpenseAccountId] = useState("");
  const [settlementAccountId, setSettlementAccountId] = useState("");
  const [settlementMethod, setSettlementMethod] = useState("");
  const [expenseType, setExpenseType] = useState("");
  const [evidence, setEvidence] = useState<ExpenseEvidence[]>([]);
  const [evidenceBusy, setEvidenceBusy] = useState(false);
  const [selected, setSelected] = useState<ExpenseDraft | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [rejectionReason, setRejectionReason] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [fromInput, setFromInput] = useState("");
  const [toInput, setToInput] = useState("");
  const [filters, setFilters] = useState({
    search: "",
    from: "",
    to: "",
    status: "",
    page: "1",
  });
  const [page, setPage] = useState<ExpensePage>({
    next: null,
    previous: null,
  });
  const [editing, setEditing] = useState(false);
  const pendingCreate = useRef<PendingCreate | null>(null);
  const saving = useRef(false);
  const submitting = useRef(false);
  const deciding = useRef(false);
  const requestVersion = useRef(0);

  const activeCategoryId = categoryId || selected?.category_id || "";
  const requiredEvidenceTypes = evidencePolicies
    .filter(
      (policy) => policy.is_active && policy.category_id === activeCategoryId,
    )
    .map((policy) => policy.evidence_type);
  const evidencePolicyReady =
    !canViewEvidencePolicy ||
    (!policyLoading && !policyLoadFailed && requiredEvidenceTypes.length > 0);
  const missingEvidenceTypes = requiredEvidenceTypes.filter(
    (type) =>
      !evidence.some(
        (item) => item.evidence_type === type && item.status === "safe",
      ),
  );

  useEffect(() => {
    if (!canViewCategories) return;
    let active = true;
    void apiRequest<ExpenseCategory[]>("/finance/expense-categories/")
      .then((response) => {
        if (active)
          setCategories(Array.isArray(response.data) ? response.data : []);
      })
      .catch(() => {
        if (active)
          setError(
            "Expense categories could not be loaded. Check Finance category access.",
          );
      });
    return () => {
      active = false;
    };
  }, [canViewCategories]);

  useEffect(() => {
    if (!canViewCostCentres) return;
    let active = true;
    void apiRequest<ExpenseCostCentre[]>(
      "/finance/cost-centres/?is_active=true&page_size=100",
    )
      .then((response) => {
        if (active)
          setCostCentres(Array.isArray(response.data) ? response.data : []);
      })
      .catch((requestError: unknown) => {
        if (active)
          setError(
            errorMessage(
              requestError,
              "Department-linked cost centres could not be loaded.",
            ),
          );
      });
    return () => {
      active = false;
    };
  }, [canViewCostCentres]);

  useEffect(() => {
    if (!canSubmit || !canViewAccounts) return;
    let active = true;
    void apiRequest<ExpenseAccount[] | { results: ExpenseAccount[] }>(
      "/finance/accounts/?is_active=true&page_size=500",
    )
      .then((response) => {
        const resultRows = Array.isArray(response.data)
          ? response.data
          : response.data.results;
        if (active)
          setAccounts(resultRows.filter((a) => a.is_active && a.is_postable));
      })
      .catch(() => {
        if (active)
          setError(
            "Finance accounts could not be loaded for expense settlement.",
          );
      });
    return () => {
      active = false;
    };
  }, [canSubmit, canViewAccounts]);

  useEffect(() => {
    if (!canViewEvidencePolicy || !activeCategoryId) {
      setEvidencePolicies([]);
      setPolicyLoading(false);
      setPolicyLoadFailed(false);
      return;
    }
    let active = true;
    setPolicyLoading(true);
    setPolicyLoadFailed(false);
    void apiRequest<EvidencePolicy[]>(
      `/finance/expense-evidence-policies/?category_id=${encodeURIComponent(activeCategoryId)}`,
    )
      .then((response) => {
        if (active)
          setEvidencePolicies(
            Array.isArray(response.data) ? response.data : [],
          );
      })
      .catch(() => {
        if (active) {
          setEvidencePolicies([]);
          setPolicyLoadFailed(true);
        }
      })
      .finally(() => {
        if (active) setPolicyLoading(false);
      });
    return () => {
      active = false;
    };
  }, [activeCategoryId, canViewEvidencePolicy]);

  const loadApprovalQueue = useCallback(async () => {
    if (!canViewApprovals) {
      setApprovalRows([]);
      setApprovalLoading(false);
      return;
    }
    setApprovalLoading(true);
    try {
      const response = await apiRequest<ExpenseDraft[]>(
        "/finance/expense-approvals/?page_size=100",
      );
      setApprovalRows(Array.isArray(response.data) ? response.data : []);
    } catch (requestError) {
      setError(
        errorMessage(
          requestError,
          "Expense approval queue could not be loaded. Check approval view permission and hospital scope.",
        ),
      );
    } finally {
      setApprovalLoading(false);
    }
  }, [canViewApprovals]);

  useEffect(() => {
    void loadApprovalQueue();
  }, [loadApprovalQueue]);

  const load = useCallback(async () => {
    if (!canView) {
      setLoading(false);
      return;
    }
    const version = ++requestVersion.current;
    setLoading(true);
    setError("");
    try {
      const response = await apiRequest<ExpenseDraft[]>(
        `/finance/expenses/${query(filters)}`,
      );
      if (version !== requestVersion.current) return;
      setRows(Array.isArray(response.data) ? response.data : []);
      const next = response.meta?.pagination?.next;
      const previous = response.meta?.pagination?.previous;
      setPage({
        next: typeof next === "string" ? next : null,
        previous: typeof previous === "string" ? previous : null,
      });
      if (selected && !response.data.some((row) => row.id === selected.id)) {
        setSelected(null);
      }
    } catch (requestError) {
      if (version === requestVersion.current) {
        setError(
          errorMessage(
            requestError,
            "Expense drafts could not be loaded. Check access and retry.",
          ),
        );
      }
    } finally {
      if (version === requestVersion.current) setLoading(false);
    }
  }, [canView, filters, selected]);

  useEffect(() => {
    void load();
  }, [load]);

  async function openDetails(id: string) {
    setError("");
    try {
      const response = await apiRequest<ExpenseDraft>(
        `/finance/expenses/${id}/`,
      );
      setSelected(response.data);
      setExpenseType(response.data.expense_type ?? "");
      setCategoryId(response.data.category_id ?? "");
      setSubcategoryId(response.data.subcategory_id ?? "");
      setCostCentreId(response.data.cost_centre_id ?? "");
      setSettlementMethod(response.data.settlement_method ?? "");
      setEditing(false);
      if (canViewEvidence) {
        const evidenceResponse = await apiRequest<ExpenseEvidence[]>(
          `/finance/expenses/${id}/evidence/`,
        );
        setEvidence(
          Array.isArray(evidenceResponse.data) ? evidenceResponse.data : [],
        );
      } else {
        setEvidence([]);
      }
    } catch (requestError) {
      setError(
        errorMessage(requestError, "Expense details could not be loaded."),
      );
    }
  }

  async function uploadEvidence(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected || evidenceBusy) return;
    setEvidenceBusy(true);
    setError("");
    const form = event.currentTarget;
    const payload = new FormData(form);
    const file =
      form.querySelector<HTMLInputElement>('input[name="file"]')?.files?.[0];
    if (!file || !file.size) {
      setEvidenceBusy(false);
      setError("Select a supporting evidence file to upload.");
      return;
    }
    const evidenceFile = file;
    const allowedExtensions = [".pdf", ".png", ".jpg", ".jpeg", ".docx"];
    const extension = evidenceFile.name
      .slice(evidenceFile.name.lastIndexOf("."))
      .toLowerCase();
    if (
      !allowedExtensions.includes(extension) ||
      evidenceFile.size > 10 * 1024 * 1024
    ) {
      setEvidenceBusy(false);
      setError(
        "Evidence must be PDF, PNG, JPEG or DOCX and no larger than 10 MB.",
      );
      return;
    }
    try {
      await apiRequest<ExpenseEvidence>(
        `/finance/expenses/${selected.id}/evidence/`,
        { method: "POST", body: payload },
      );
      form.reset();
      setNotice(
        "Evidence uploaded to quarantine. It will be downloadable only after a clean scan.",
      );
      if (canViewEvidence) {
        const response = await apiRequest<ExpenseEvidence[]>(
          `/finance/expenses/${selected.id}/evidence/`,
        );
        setEvidence(Array.isArray(response.data) ? response.data : []);
      }
    } catch (requestError) {
      setError(
        errorMessage(
          requestError,
          "Evidence upload failed validation or Finance access was denied.",
        ),
      );
    } finally {
      setEvidenceBusy(false);
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving.current) return;
    saving.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    const form = event.currentTarget;
    const payload = Object.fromEntries(new FormData(form).entries()) as Record<
      string,
      string
    >;
    try {
      let saved: ExpenseDraft;
      if (editing && selected) {
        const response = await apiRequest<ExpenseDraft>(
          `/finance/expenses/${selected.id}/`,
          { method: "PATCH", body: JSON.stringify(payload) },
        );
        saved = response.data;
        setNotice("Expense draft updated. No expense was approved or posted.");
        setEditing(false);
      } else {
        const fingerprint = JSON.stringify(payload);
        if (pendingCreate.current?.fingerprint !== fingerprint) {
          pendingCreate.current = {
            fingerprint,
            key: crypto.randomUUID(),
          };
        }
        const response = await apiRequest<ExpenseDraft>("/finance/expenses/", {
          method: "POST",
          headers: { "Idempotency-Key": pendingCreate.current.key },
          body: JSON.stringify(payload),
        });
        saved = response.data;
        pendingCreate.current = null;
        form.reset();
        setNotice("Expense draft saved. No expense was approved or posted.");
        setExpenseType("");
      }
      setSelected(saved);
      setExpenseType(saved.expense_type ?? "");
      setCategoryId(saved.category_id ?? "");
      setSubcategoryId(saved.subcategory_id ?? "");
      setCostCentreId(saved.cost_centre_id ?? "");
      setSettlementMethod(saved.settlement_method ?? "");
      if (canView) {
        await load();
        await openDetails(saved.id);
      }
    } catch (requestError) {
      setError(
        errorMessage(
          requestError,
          "The expense draft was not saved. Check the fields and Finance permission, then retry.",
        ),
      );
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }

  async function submitExpense() {
    if (!selected || submitting.current || !["draft", "rejected"].includes(selected.status)) return;
    submitting.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest<ExpenseDraft>(
        `/finance/expenses/${selected.id}/submit/`,
        { method: "POST" },
      );
      setNotice(
        "Expense submitted for Department approval. Submission does not pay the expense or post accounting entries.",
      );
      await Promise.all([openDetails(selected.id), loadApprovalQueue()]);
    } catch (requestError) {
      setError(
        errorMessage(
          requestError,
          "Expense submission failed validation or permission checks. Review required details and clean evidence.",
        ),
      );
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  async function submitPaymentJournal() {
    if (!selected || !expenseAccountId || !settlementAccountId) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await apiRequest<{ id: string; status: string }>(
        `/finance/expenses/${selected.id}/payment/`,
        {
          method: "POST",
          body: JSON.stringify({
            debit_account_id: expenseAccountId,
            credit_account_id: settlementAccountId,
          }),
        },
      );
      setSelected({
        ...selected,
        accounting_journal_id: response.data.id,
        payment_status: "approval_pending",
      });
      setNotice(
        "Expense payment journal submitted for independent approval. It is not paid until journal posting completes.",
      );
      await load();
    } catch (requestError) {
      setError(
        errorMessage(
          requestError,
          "Expense payment journal could not be submitted.",
        ),
      );
    } finally {
      setBusy(false);
    }
  }

  async function decideExpense(
    stage: "department" | "finance",
    decision: "approve" | "reject",
  ) {
    if (!selected || deciding.current) return;
    if (decision === "reject" && !rejectionReason.trim()) {
      setError("Enter a rejection reason before rejecting this expense.");
      return;
    }
    deciding.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest<ExpenseDraft>(
        `/finance/expenses/${selected.id}/${decision === "approve" ? "approve" : "reject"}/`,
        {
          method: "POST",
          body: JSON.stringify({
            stage,
            ...(decision === "reject"
              ? { reason: rejectionReason.trim() }
              : {}),
          }),
        },
      );
      setRejectionReason("");
      setNotice(
        decision === "approve"
          ? stage === "department"
            ? "Department approval recorded. Finance approval is still required; no payment or accounting posting occurred."
            : "Finance approval recorded. The expense remains unpaid and no accounting posting occurred."
          : "Expense rejection recorded with the reason. It is not payment-eligible.",
      );
      await Promise.all([openDetails(selected.id), loadApprovalQueue()]);
    } catch (requestError) {
      setError(
        errorMessage(
          requestError,
          "The decision was rejected by Finance validation, permission, authority or scope checks.",
        ),
      );
    } finally {
      deciding.current = false;
      setBusy(false);
    }
  }

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFilters({
      search: searchInput,
      from: fromInput,
      to: toInput,
      status: filters.status,
      page: "1",
    });
  }

  function fields(expense?: ExpenseDraft | null) {
    return (
      <>
        <label className="text-sm">
          Expense type
          <select
            name="expense_type"
            required={!expense?.expense_type}
            value={expenseType || expense?.expense_type || ""}
            onChange={(event) => setExpenseType(event.target.value)}
            className="mt-1 w-full rounded border p-2"
          >
            <option value="">Select expense type</option>
            <option value="vendor_expense">Vendor expense</option>
            <option value="employee_reimbursement">
              Employee reimbursement
            </option>
            <option value="petty_cash_expense">Petty cash expense</option>
            <option value="recurring_expense">Recurring expense</option>
            <option value="advance_expense">Advance expense</option>
            <option value="emergency_operational_expense">
              Emergency operational expense
            </option>
          </select>
        </label>
        <label className="text-sm">
          Expense category
          <select
            name="category_id"
            required={!expense?.category_id}
            value={categoryId || expense?.category_id || ""}
            onChange={(event) => {
              setCategoryId(event.target.value);
              setSubcategoryId("");
            }}
            className="mt-1 w-full rounded border p-2"
          >
            <option value="">Select category</option>
            {categories
              .filter(
                (item) =>
                  !item.parent_id &&
                  (item.is_active || item.id === expense?.category_id),
              )
              .map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
          </select>
        </label>
        <label className="text-sm">
          Expense subcategory
          <select
            name="subcategory_id"
            required={!expense?.subcategory_id}
            value={subcategoryId || expense?.subcategory_id || ""}
            onChange={(event) => setSubcategoryId(event.target.value)}
            className="mt-1 w-full rounded border p-2"
          >
            <option value="">Select subcategory</option>
            {categories
              .filter(
                (item) =>
                  item.parent_id === (categoryId || expense?.category_id) &&
                  (item.is_active || item.id === expense?.subcategory_id),
              )
              .map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
          </select>
        </label>
        <label className="text-sm">
          Department-linked cost centre
          <select
            name="cost_centre_id"
            value={costCentreId || expense?.cost_centre_id || ""}
            onChange={(event) => setCostCentreId(event.target.value)}
            className="mt-1 w-full rounded border p-2"
          >
            <option value="">Select cost centre</option>
            {costCentres
              .filter((item) => item.is_active && item.department)
              .map((item) => (
                <option key={item.id} value={item.id}>
                  {item.code} · {item.name} — {item.department_name}
                </option>
              ))}
          </select>
          {!canViewCostCentres && (
            <span className="mt-1 block text-xs text-amber-800">
              Cost-centre view permission is needed to select a
              department-linked centre.
            </span>
          )}
        </label>
        <label className="text-sm">
          Requested settlement method
          <select
            name="settlement_method"
            value={settlementMethod || expense?.settlement_method || ""}
            onChange={(event) => setSettlementMethod(event.target.value)}
            className="mt-1 w-full rounded border p-2"
          >
            <option value="">Select settlement method</option>
            <option value="bank_transfer">Bank transfer</option>
            <option value="cheque">Cheque</option>
            <option value="cash">Cash</option>
          </select>
          {(expenseType || expense?.expense_type) !== "petty_cash_expense" && (
            <span className="mt-1 block text-xs text-muted">
              Required before submission for this expense type.
            </span>
          )}
        </label>
        <label className="text-sm">
          Expense date
          <input
            required
            name="expense_date"
            type="date"
            defaultValue={expense?.expense_date ?? ""}
            className="mt-1 w-full rounded border p-2"
          />
        </label>
        <label className="text-sm">
          Payee
          <input
            required
            name="payee_name"
            maxLength={200}
            defaultValue={expense?.payee_name ?? ""}
            className="mt-1 w-full rounded border p-2"
          />
        </label>
        <label className="text-sm">
          Amount (INR)
          <input
            required
            name="amount"
            type="number"
            min="0.01"
            step="0.01"
            defaultValue={expense?.amount ?? ""}
            className="mt-1 w-full rounded border p-2"
          />
        </label>
        <label className="text-sm">
          Reference
          <input
            name="reference_number"
            maxLength={120}
            defaultValue={expense?.reference_number ?? ""}
            className="mt-1 w-full rounded border p-2"
          />
        </label>
        <label className="text-sm sm:col-span-2">
          Description
          <textarea
            required
            name="description"
            maxLength={500}
            defaultValue={expense?.description ?? ""}
            className="mt-1 w-full rounded border p-2"
            rows={2}
          />
        </label>
        {(expenseType || expense?.expense_type) ===
          "employee_reimbursement" && (
          <label className="text-sm sm:col-span-2">
            Employee claim details
            <textarea
              required
              name="employee_claim_details"
              maxLength={1000}
              defaultValue={expense?.employee_claim_details ?? ""}
              className="mt-1 w-full rounded border p-2"
              rows={2}
            />
          </label>
        )}
        {(expenseType || expense?.expense_type) ===
          "emergency_operational_expense" && (
          <label className="text-sm sm:col-span-2">
            Emergency justification
            <textarea
              required
              name="emergency_justification"
              maxLength={1000}
              defaultValue={expense?.emergency_justification ?? ""}
              className="mt-1 w-full rounded border p-2"
              rows={2}
            />
          </label>
        )}
      </>
    );
  }

  return (
    <div className="space-y-4">
      <Card className="space-y-2">
        <h2 className="text-lg font-semibold">Expense Drafts</h2>
        <p className="text-sm text-amber-800" role="status">
          Submission and two-stage approval are available where the server
          grants access. Approval does not pay the expense or post accounting
          entries. Payment and accounting remain separate workflows.
        </p>
      </Card>

      {!canView && !canCreate && !canViewApprovals && (
        <Card role="status">
          Your Finance role does not have permission to view or manage expense
          drafts.
        </Card>
      )}

      {canCreate && !canViewCategories && (
        <p role="alert" className="text-sm text-amber-800">
          Expense category view permission is required to create or edit an
          expense draft.
        </p>
      )}

      {canCreate && !canViewCostCentres && (
        <p className="text-sm text-amber-800">
          Cost-centre view permission is needed to choose a department-linked
          cost centre for submission.
        </p>
      )}

      {error && (
        <p className="text-sm text-red-700" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="text-sm text-green-800" role="status">
          {notice}
        </p>
      )}

      {canView && (
        <Card>
          <form className="grid gap-3 sm:grid-cols-4" onSubmit={applyFilters}>
            <label className="text-sm">
              Search payee, description or reference
              <input
                value={searchInput}
                onChange={(event) => setSearchInput(event.target.value)}
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              From
              <input
                type="date"
                value={fromInput}
                onChange={(event) => setFromInput(event.target.value)}
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              To
              <input
                type="date"
                value={toInput}
                onChange={(event) => setToInput(event.target.value)}
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Status
              <select
                value={filters.status}
                onChange={(event) =>
                  setFilters((current) => ({
                    ...current,
                    status: event.target.value,
                    page: "1",
                  }))
                }
                className="mt-1 w-full rounded border p-2"
              >
                <option value="">All statuses</option>
                <option value="draft">Draft</option>
                <option value="submitted">Submitted</option>
                <option value="department_approved">Department approved</option>
                <option value="approved">Finance approved</option>
                <option value="rejected">Rejected</option>
              </select>
            </label>
            <Button type="submit">Filter expenses</Button>
          </form>
        </Card>
      )}

      {canCreate && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Capture expense draft</h3>
          <form className="grid gap-3 sm:grid-cols-2" onSubmit={save}>
            {fields()}
            <Button type="submit" disabled={busy}>
              {busy ? "Saving…" : "Save expense draft"}
            </Button>
          </form>
        </Card>
      )}

      {canViewApprovals && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Expense approval queue</h3>
          <p className="text-sm text-muted">
            The server returns expenses matching the current user’s configured
            authority and amount limits.
          </p>
          {approvalLoading ? (
            <p role="status" className="text-sm text-muted">
              Loading approval queue…
            </p>
          ) : approvalRows.length ? (
            <ul className="divide-y">
              {approvalRows.map((expense) => (
                <li
                  key={expense.id}
                  className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm"
                >
                  <span>
                    {expense.reference_number || expense.payee_name} · ₹
                    {expense.amount} · {statusLabel(expense.status)}
                  </span>
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => void openDetails(expense.id)}
                  >
                    Review expense
                  </Button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted">
              No expenses are currently eligible for your configured approval
              authority.
            </p>
          )}
        </Card>
      )}

      {canView && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Expense register</h3>
          {loading ? (
            <p role="status" className="text-sm text-muted">
              Loading expense drafts…
            </p>
          ) : rows.length ? (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr>
                    {[
                      "Reference",
                      "Payee",
                      "Date",
                      "Description",
                      "Amount",
                      "Details",
                    ].map((label) => (
                      <th key={label} className="p-2">
                        {label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((expense) => (
                    <tr key={expense.id} className="border-t">
                      <td className="p-2">
                        {expense.reference_number || "—"}
                      </td>
                      <td className="p-2">{expense.payee_name}</td>
                      <td className="p-2">{expense.expense_date}</td>
                      <td className="p-2">{expense.description}</td>
                      <td className="p-2">₹{expense.amount}</td>
                      <td className="p-2">
                        <Button
                          type="button"
                          variant="secondary"
                          onClick={() => void openDetails(expense.id)}
                        >
                          View
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="text-sm text-muted">
              No expense drafts match these filters.
            </p>
          )}
          {canView && !loading && (
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="secondary"
                disabled={!page.previous || loading}
                onClick={() => {
                  const previous = nextPageNumber(page.previous);
                  if (previous)
                    setFilters((current) => ({
                      ...current,
                      page: String(previous),
                    }));
                }}
              >
                Previous
              </Button>
              <Button
                type="button"
                variant="secondary"
                disabled={!page.next || loading}
                onClick={() => {
                  const next = nextPageNumber(page.next);
                  if (next)
                    setFilters((current) => ({
                      ...current,
                      page: String(next),
                    }));
                }}
              >
                Next
              </Button>
            </div>
          )}
        </Card>
      )}

      {selected && (
        <Card className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">Expense details</h3>
            <span className="text-sm">
              {selected.status === "approved" && selected.accounting_journal_id
                ? "Finance approved"
                : statusLabel(selected.status)} · {selected.id}
            </span>
          </div>
          {editing ? (
            <form className="grid gap-3 sm:grid-cols-2" onSubmit={save}>
              {fields(selected)}
              <div className="flex gap-2">
                <Button type="submit" disabled={busy}>
                  {busy ? "Saving…" : "Save changes"}
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => setEditing(false)}
                >
                  Cancel edit
                </Button>
              </div>
            </form>
          ) : (
            canEdit &&
            ["draft", "rejected"].includes(selected.status) && (
              <Button type="button" onClick={() => setEditing(true)}>
                Edit draft
              </Button>
            )
          )}
          {["draft", "rejected"].includes(selected.status) && canSubmit && (
            <div className="space-y-2 border-t pt-3">
              {editing && (
                <p className="text-sm text-amber-800">
                  Save or cancel your draft edits before submitting.
                </p>
              )}
              {canViewEvidencePolicy ? (
                <div className="text-sm" aria-live="polite">
                  <h4 className="font-medium">Required evidence policy</h4>
                  {policyLoading ? (
                    <p role="status">Loading category evidence requirements…</p>
                  ) : policyLoadFailed ? (
                    <p role="alert">
                      Evidence requirements could not be loaded. Check
                      evidence-policy view permission.
                    </p>
                  ) : requiredEvidenceTypes.length ? (
                    <ul className="list-disc pl-5">
                      {requiredEvidenceTypes.map((type) => {
                        const cleanEvidence =
                          canViewEvidence &&
                          evidence.some(
                            (item) =>
                              item.evidence_type === type &&
                              item.status === "safe",
                          );
                        return (
                          <li
                            key={type}
                            className={
                              cleanEvidence
                                ? "text-green-800"
                                : "text-amber-800"
                            }
                          >
                            {type}:{" "}
                            {cleanEvidence
                              ? "clean evidence attached"
                              : canViewEvidence
                                ? "clean evidence required"
                                : "evidence view permission needed to check scan status"}
                          </li>
                        );
                      })}
                    </ul>
                  ) : (
                    <p role="alert">
                      No active evidence requirements are configured for this
                      category. Submission is blocked by Finance policy.
                    </p>
                  )}
                </div>
              ) : (
                <p className="text-sm text-amber-800">
                  Evidence-policy view permission is unavailable. The server
                  will validate configured requirements when you submit.
                </p>
              )}
              {!costCentres.some(
                (item) =>
                  item.id === selected.cost_centre_id &&
                  item.is_active &&
                  item.department,
              ) && (
                <p role="alert" className="text-sm text-amber-800">
                  Select an active cost centre linked to a department before
                  submission.
                </p>
              )}
              {!selected.settlement_method &&
                selected.expense_type !== "petty_cash_expense" && (
                  <p role="alert" className="text-sm text-amber-800">
                    Select a settlement method before submission.
                  </p>
                )}
              {canViewEvidence && missingEvidenceTypes.length > 0 && (
                <p role="alert" className="text-sm text-amber-800">
                  Upload and scan all required evidence before submitting.
                </p>
              )}
              <Button
                type="button"
                disabled={
                  busy ||
                  editing ||
                  policyLoading ||
                  (canViewEvidencePolicy &&
                    (!evidencePolicyReady ||
                      (canViewEvidence && missingEvidenceTypes.length > 0))) ||
                  (canViewCostCentres &&
                    !costCentres.some(
                      (item) =>
                        item.id === selected.cost_centre_id &&
                        item.is_active &&
                        item.department,
                    )) ||
                  (!selected.settlement_method &&
                    selected.expense_type !== "petty_cash_expense")
                }
                onClick={() => void submitExpense()}
              >
                {busy ? "Submitting…" : "Submit expense"}
              </Button>
            </div>
          )}
          {["draft", "rejected"].includes(selected.status) && !canSubmit && (
            <p className="text-sm text-muted">
              Expense submission permission is not available for this user.
            </p>
          )}
          {selected.status !== "draft" && (
            <div className="text-sm">
              <p>
                Accounting settlement reflects the journal. Confirm bank payment separately.
              </p>
              {selected.status === "approved" && !selected.accounting_journal_id && (
                <p aria-label="Payment provider integration placeholder" className="text-muted">
                  Payments/Integration owner must connect an authorized provider adapter to initiate external bank transfers. Accounting journals do not initiate transfers.
                </p>
              )}
              {selected.payment_status && (
                <p>
                  Accounting settlement: {selected.payment_status === "paid" ? "posted" : selected.payment_status}
                  {selected.accounting_journal_id
                    ? ` · journal ${selected.accounting_journal_id}`
                    : ""}
                </p>
              )}
            </div>
          )}
          {selected.status === "approved" &&
            !selected.accounting_journal_id &&
            canViewAccounts &&
            canSubmit && (
              <form
                className="grid gap-2 border-t pt-3 md:grid-cols-3"
                onSubmit={(event) => {
                  event.preventDefault();
                  void submitPaymentJournal();
                }}
              >
                <label className="text-sm">
                  Expense debit account
                  <select
                    className="mt-1 w-full rounded border p-2"
                    value={expenseAccountId}
                    onChange={(event) =>
                      setExpenseAccountId(event.target.value)
                    }
                    required
                  >
                    <option value="">Select expense account</option>
                    {accounts
                      .filter((account) => account.account_type === "expense")
                      .map((account) => (
                        <option key={account.id} value={account.id}>
                          {account.code} · {account.name}
                        </option>
                      ))}
                  </select>
                </label>
                <label className="text-sm">
                  Cash/bank settlement credit account
                  <select
                    className="mt-1 w-full rounded border p-2"
                    value={settlementAccountId}
                    onChange={(event) =>
                      setSettlementAccountId(event.target.value)
                    }
                    required
                  >
                    <option value="">Select cash/bank account</option>
                    {accounts
                      .filter((account) => account.account_type === "asset")
                      .map((account) => (
                        <option key={account.id} value={account.id}>
                          {account.code} · {account.name}
                        </option>
                      ))}
                  </select>
                </label>
                <div className="self-end">
                  <Button
                    type="submit"
                    disabled={
                      busy ||
                      !expenseAccountId ||
                      !settlementAccountId ||
                      expenseAccountId === settlementAccountId
                    }
                  >
                    Submit payment journal
                  </Button>
                </div>
                <p className="text-sm text-muted md:col-span-3">
                  Submitting creates a maker-checker journal. This records
                  accounting settlement after approval and posting; it does not
                  initiate a bank transfer.
                </p>
              </form>
            )}
          {canViewApprovals &&
            approvalRows.some((item) => item.id === selected.id) &&
            (selected.status === "submitted" ||
              selected.status === "department_approved") && (
              <div className="space-y-3 border-t pt-3">
                <h4 className="font-medium">
                  {selected.status === "submitted"
                    ? "Department decision"
                    : "Finance decision"}
                </h4>
                {currentUserId && selected.created_by_id === currentUserId ? (
                  <p role="alert" className="text-sm text-amber-800">
                    The expense creator cannot approve or reject this expense.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {canReject && (
                      <label className="block text-sm">
                        Rejection reason
                        <textarea
                          value={rejectionReason}
                          maxLength={1000}
                          onChange={(event) =>
                            setRejectionReason(event.target.value)
                          }
                          className="mt-1 w-full rounded border p-2"
                          rows={2}
                        />
                      </label>
                    )}
                    <div className="flex flex-wrap gap-2">
                      {canApprove && (
                        <Button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void decideExpense(
                              selected.status === "submitted"
                                ? "department"
                                : "finance",
                              "approve",
                            )
                          }
                        >
                          {busy ? "Saving decision…" : "Approve"}
                        </Button>
                      )}
                      {canReject && (
                        <Button
                          type="button"
                          variant="secondary"
                          disabled={busy || !rejectionReason.trim()}
                          onClick={() =>
                            void decideExpense(
                              selected.status === "submitted"
                                ? "department"
                                : "finance",
                              "reject",
                            )
                          }
                        >
                          Reject
                        </Button>
                      )}
                    </div>
                    {!canApprove && !canReject && (
                      <p className="text-sm text-muted">
                        Approval decision permission is not available.
                      </p>
                    )}
                  </div>
                )}
              </div>
            )}
          {(canViewEvidence || canUploadEvidence) && (
            <div className="space-y-3 border-t pt-3">
              <h4 className="font-medium">Supporting evidence</h4>
              {canViewEvidence &&
                (evidence.length ? (
                  <ul className="space-y-2 text-sm">
                    {evidence.map((item) => (
                      <li
                        key={item.id}
                        className="flex flex-wrap items-center gap-2"
                      >
                        <span>
                          {item.evidence_type} · {item.document_reference} ·{" "}
                          {item.original_filename} · {item.status}
                        </span>
                        {item.status === "safe" && (
                          <a
                            className="underline"
                            href={apiUrl(item.download_url)}
                          >
                            Download
                          </a>
                        )}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-muted">
                    No evidence files are attached.
                  </p>
                ))}
              {canUploadEvidence && ["draft", "rejected"].includes(selected.status) && (
                <form
                  className="grid gap-2 sm:grid-cols-2"
                  onSubmit={uploadEvidence}
                >
                  <label className="text-sm">
                    Evidence type
                    <select
                      name="evidence_type"
                      required
                      defaultValue=""
                      className="mt-1 w-full rounded border p-2"
                    >
                      <option value="">Select evidence type</option>
                      {(expenseType || selected.expense_type) ===
                        "vendor_expense" && (
                        <option value="supplier_invoice_bill">
                          Supplier invoice or bill
                        </option>
                      )}
                      {(expenseType || selected.expense_type) ===
                        "employee_reimbursement" && (
                        <>
                          <option value="employee_receipt">
                            Employee original receipt
                          </option>
                          <option value="employee_claim_details">
                            Employee claim details
                          </option>
                        </>
                      )}
                      {(expenseType || selected.expense_type) ===
                        "petty_cash_expense" && (
                        <>
                          <option value="petty_cash_receipt">
                            Petty cash receipt
                          </option>
                          <option value="petty_cash_exception_justification">
                            Petty cash exception justification
                          </option>
                        </>
                      )}
                      {(expenseType || selected.expense_type) ===
                        "recurring_expense" && (
                        <option value="recurring_period_invoice">
                          Recurring period invoice
                        </option>
                      )}
                      {(expenseType || selected.expense_type) ===
                        "advance_expense" && (
                        <>
                          <option value="approved_advance_request">
                            Approved advance request
                          </option>
                          <option value="advance_settlement">
                            Advance settlement evidence
                          </option>
                        </>
                      )}
                      {(expenseType || selected.expense_type) ===
                        "emergency_operational_expense" && (
                        <option value="emergency_expense_evidence">
                          Emergency expense evidence
                        </option>
                      )}
                    </select>
                  </label>
                  <label className="text-sm">
                    Document reference
                    <input
                      name="document_reference"
                      required
                      maxLength={120}
                      className="mt-1 w-full rounded border p-2"
                    />
                  </label>
                  <label className="text-sm">
                    Evidence file (PDF, PNG, JPEG or DOCX; max 10 MB)
                    <input
                      name="file"
                      type="file"
                      required
                      accept=".pdf,.png,.jpg,.jpeg,.docx"
                      className="mt-1 w-full rounded border p-2"
                    />
                  </label>
                  <Button type="submit" disabled={evidenceBusy}>
                    {evidenceBusy ? "Uploading…" : "Upload evidence"}
                  </Button>
                </form>
              )}
            </div>
          )}
          <div className="border-t pt-3">
            <h4 className="font-medium">Approval history</h4>
            {selected.approval_attempts?.length ? (
              <ol className="mt-2 space-y-3 text-sm">
                {selected.approval_attempts.map((attempt) => (
                  <li key={attempt.id} className="rounded border p-3">
                    <p className="font-medium">
                      Submission attempt {attempt.attempt_number} ·{" "}
                      {new Date(attempt.submitted_at).toLocaleString()}
                    </p>
                    <p>Submitted by {attempt.submitted_by_id}</p>
                    {attempt.evidence_exception_reason && (
                      <p>
                        Evidence exception: {attempt.evidence_exception_reason}
                      </p>
                    )}
                    {attempt.decisions.length ? (
                      <ul className="mt-2 space-y-1">
                        {attempt.decisions.map((decision) => (
                          <li key={decision.id}>
                            {decision.stage === "department"
                              ? "Department"
                              : "Finance"}{" "}
                            {decision.decision} by {decision.decided_by_id} ·{" "}
                            {new Date(decision.decided_at).toLocaleString()}
                            {decision.reason && (
                              <span> · Reason: {decision.reason}</span>
                            )}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="mt-1 text-muted">
                        No decisions recorded for this attempt.
                      </p>
                    )}
                  </li>
                ))}
              </ol>
            ) : (
              <p className="mt-1 text-sm text-muted">
                No approval attempts are recorded.
              </p>
            )}
          </div>
          <div>
            <h4 className="font-medium">Audit history</h4>
            {selected.audit_history?.length ? (
              <ul className="space-y-1 text-sm">
                {selected.audit_history.map((event) => (
                  <li key={event.id}>
                    {event.action} · {event.actor ?? "System"} ·{" "}
                    {event.event_time}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted">
                No audit events are available.
              </p>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}
