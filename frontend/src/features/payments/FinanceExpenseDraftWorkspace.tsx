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
  reference_number: string;
  cost_centre_id: string | null;
  category_id: string | null;
  subcategory_id: string | null;
  status: "draft";
  created_by_id: string | null;
  created_at: string;
  updated_by_id: string | null;
  updated_at: string;
  audit_history?: Array<{
    id: string;
    event_time: string;
    actor: string | null;
    action: string;
    outcome: string;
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

export function FinanceExpenseDraftWorkspace({
  canView,
  canCreate,
  canEdit,
  canViewCategories,
  canViewEvidence = false,
  canUploadEvidence = false,
}: {
  canView: boolean;
  canCreate: boolean;
  canEdit: boolean;
  canViewCategories: boolean;
  canViewEvidence?: boolean;
  canUploadEvidence?: boolean;
}) {
  const [rows, setRows] = useState<ExpenseDraft[]>([]);
  const [categories, setCategories] = useState<ExpenseCategory[]>([]);
  const [categoryId, setCategoryId] = useState("");
  const [subcategoryId, setSubcategoryId] = useState("");
  const [expenseType, setExpenseType] = useState("");
  const [evidence, setEvidence] = useState<ExpenseEvidence[]>([]);
  const [evidenceBusy, setEvidenceBusy] = useState(false);
  const [selected, setSelected] = useState<ExpenseDraft | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [fromInput, setFromInput] = useState("");
  const [toInput, setToInput] = useState("");
  const [filters, setFilters] = useState({
    search: "",
    from: "",
    to: "",
    status: "draft",
    page: "1",
  });
  const [page, setPage] = useState<ExpensePage>({
    next: null,
    previous: null,
  });
  const [editing, setEditing] = useState(false);
  const pendingCreate = useRef<PendingCreate | null>(null);
  const saving = useRef(false);
  const requestVersion = useRef(0);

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
    } catch {
      if (version === requestVersion.current) {
        setError("Expense drafts could not be loaded. Check access and retry.");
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
    } catch {
      setError("Expense draft details could not be loaded.");
    }
  }

  async function uploadEvidence(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected || evidenceBusy) return;
    setEvidenceBusy(true);
    setError("");
    const form = event.currentTarget;
    const payload = new FormData(form);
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
    } catch {
      setError(
        "Evidence upload failed validation or Finance access was denied.",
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
      if (canView) {
        await load();
        await openDetails(saved.id);
      }
    } catch {
      setError(
        "The expense draft was not saved. Check the fields and Finance permission, then retry.",
      );
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFilters({
      search: searchInput,
      from: fromInput,
      to: toInput,
      status: "draft",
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
            value={expense?.expense_type ?? expenseType}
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
            value={expense?.category_id ?? categoryId}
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
            value={expense?.subcategory_id ?? subcategoryId}
            onChange={(event) => setSubcategoryId(event.target.value)}
            className="mt-1 w-full rounded border p-2"
          >
            <option value="">Select subcategory</option>
            {categories
              .filter(
                (item) =>
                  item.parent_id === (expense?.category_id ?? categoryId) &&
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
        {(expense?.expense_type ?? expenseType) ===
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
        {(expense?.expense_type ?? expenseType) ===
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
          Draft capture records the expense type, category and subcategory.
          Evidence is tagged and quarantined until a clean scan. Submission,
          approval, reimbursement and posting are not active; this creates no
          journal or ledger movement.
        </p>
      </Card>

      {canCreate && !canViewCategories && (
        <p role="alert" className="text-sm text-amber-800">
          Expense category view permission is required to create or edit an
          expense draft.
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
            <Button type="submit">Filter expense drafts</Button>
          </form>
        </Card>
      )}

      {canCreate && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Capture expense draft</h3>
          <form className="grid gap-3 sm:grid-cols-2" onSubmit={save}>
            {fields()}
            <Button type="submit" disabled={busy}>
              {busy ? "Savingâ€¦" : "Save expense draft"}
            </Button>
          </form>
        </Card>
      )}

      {canView && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Expense draft list</h3>
          {loading ? (
            <p role="status" className="text-sm text-muted">
              Loading expense draftsâ€¦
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
                        {expense.reference_number || "â€”"}
                      </td>
                      <td className="p-2">{expense.payee_name}</td>
                      <td className="p-2">{expense.expense_date}</td>
                      <td className="p-2">{expense.description}</td>
                      <td className="p-2">â‚¹{expense.amount}</td>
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
            <h3 className="font-semibold">Expense draft details</h3>
            <span className="text-sm">Draft Â· {selected.id}</span>
          </div>
          {editing ? (
            <form className="grid gap-3 sm:grid-cols-2" onSubmit={save}>
              {fields(selected)}
              <div className="flex gap-2">
                <Button type="submit" disabled={busy}>
                  {busy ? "Savingâ€¦" : "Save changes"}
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
            canEdit && (
              <Button type="button" onClick={() => setEditing(true)}>
                Edit draft
              </Button>
            )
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
                          {item.evidence_type} Â· {item.document_reference} Â·{" "}
                          {item.original_filename} Â· {item.status}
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
              {canUploadEvidence && (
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
                      {selected.expense_type === "vendor_expense" && (
                        <option value="supplier_invoice_bill">
                          Supplier invoice or bill
                        </option>
                      )}
                      {selected.expense_type === "employee_reimbursement" && (
                        <>
                          <option value="employee_receipt">
                            Employee original receipt
                          </option>
                          <option value="employee_claim_details">
                            Employee claim details
                          </option>
                        </>
                      )}
                      {selected.expense_type === "petty_cash_expense" && (
                        <>
                          <option value="petty_cash_receipt">
                            Petty cash receipt
                          </option>
                          <option value="petty_cash_exception_justification">
                            Petty cash exception justification
                          </option>
                        </>
                      )}
                      {selected.expense_type === "recurring_expense" && (
                        <option value="recurring_period_invoice">
                          Recurring period invoice
                        </option>
                      )}
                      {selected.expense_type === "advance_expense" && (
                        <>
                          <option value="approved_advance_request">
                            Approved advance request
                          </option>
                          <option value="advance_settlement">
                            Advance settlement evidence
                          </option>
                        </>
                      )}
                      {selected.expense_type ===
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
                    {evidenceBusy ? "Uploadingâ€¦" : "Upload evidence"}
                  </Button>
                </form>
              )}
            </div>
          )}
          <div>
            <h4 className="font-medium">Audit history</h4>
            {selected.audit_history?.length ? (
              <ul className="space-y-1 text-sm">
                {selected.audit_history.map((event) => (
                  <li key={event.id}>
                    {event.action} Â· {event.actor ?? "System"} Â·{" "}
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
