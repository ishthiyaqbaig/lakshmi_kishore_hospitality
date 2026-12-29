import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";
import { FinanceDraftVoucherWorkflow } from "./FinanceDraftVoucherWorkflow";
import { SpecializedVoucherSubmit } from "./FinanceControlsWorkspace";

type PaymentDraft = {
  id: string;
  payee_name: string;
  payee_type: string;
  supplier_id: string | null;
  payment_date: string;
  amount: string;
  currency_code: "INR";
  payment_mode: "" | "bank_transfer" | "cheque" | "cash";
  reference_number: string;
  narration: string;
  cost_centre_id: string | null;
  workflow_voucher_id?: string | null;
  status: "draft";
  workflow_status?: string | null;
  workflow_journal_id: string | null;
  audit_history?: Array<{
    id: string;
    event_time: string;
    actor: string | null;
    action: string;
    outcome: string;
  }>;
};

type PendingRequest = { fingerprint: string; key: string };

function query(values: Record<string, string>) {
  const params = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  const encoded = params.toString();
  return encoded ? `?${encoded}` : "";
}

function workflowStatus(draft: PaymentDraft) {
  return draft.workflow_status ?? draft.status ?? "draft";
}

function statusLabel(status?: string) {
  return (status ?? "draft").replaceAll("_", " ").toUpperCase();
}

function workflowLabel(status: string) {
  return status === "draft" ? "DRAFT — NOT POSTED" : statusLabel(status);
}

function idempotencyKey() {
  return crypto.randomUUID();
}

export function FinancePaymentVoucherDraftWorkspace({
  canView,
  canCreate,
  canEdit,
  canSubmit = false,
  canApprove = false,
  canReject = false,
  canPost = false,
}: {
  canView: boolean;
  canCreate: boolean;
  canEdit: boolean;
  canSubmit?: boolean;
  canApprove?: boolean;
  canReject?: boolean;
  canPost?: boolean;
}) {
  const [drafts, setDrafts] = useState<PaymentDraft[]>([]);
  const [selected, setSelected] = useState<PaymentDraft | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [search, setSearch] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [filters, setFilters] = useState({
    search: "",
    from: "",
    to: "",
    page: "1",
    status: "draft",
  });
  const [hasNext, setHasNext] = useState(false);
  const [hasPrevious, setHasPrevious] = useState(false);
  const [editing, setEditing] = useState(false);
  const pendingRequest = useRef<PendingRequest | null>(null);

  const load = useCallback(async () => {
    if (!canView) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const response = await apiRequest<PaymentDraft[]>(
        `/finance/payment-vouchers/${query(filters)}`,
      );
      const data = response.data;
      setDrafts(data);
      setHasNext(Boolean(response.meta.pagination?.next));
      setHasPrevious(Boolean(response.meta.pagination?.previous));
      if (selected && !data.some((row) => row.id === selected.id))
        setSelected(null);
    } catch {
      setError("Payment voucher drafts could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [canView, filters, selected]);

  useEffect(() => {
    void load();
  }, [load]);

  async function openDetails(id: string) {
    setError("");
    try {
      const response = await apiRequest<PaymentDraft>(
        `/finance/payment-vouchers/${id}/`,
      );
      setSelected(response.data);
      setEditing(false);
    } catch {
      setError("Payment voucher details could not be loaded.");
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const payload = Object.fromEntries(new FormData(form).entries()) as Record<
      string,
      string
    >;
    for (const optional of [
      "supplier_id",
      "cost_centre_id",
      "payee_type",
      "payment_mode",
      "reference_number",
      "narration",
    ]) {
      if (!payload[optional]) delete payload[optional];
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (editing && selected) {
        const response = await apiRequest<PaymentDraft>(
          `/finance/payment-vouchers/${selected.id}/`,
          { method: "PATCH", body: JSON.stringify(payload) },
        );
        setSelected(response.data);
        setEditing(false);
        setNotice(
          "Payment voucher draft updated. No payment was executed or posted.",
        );
        if (canView) {
          await load();
          await openDetails(response.data.id);
        }
      } else {
        const fingerprint = JSON.stringify(payload);
        if (pendingRequest.current?.fingerprint !== fingerprint) {
          pendingRequest.current = { fingerprint, key: idempotencyKey() };
        }
        const response = await apiRequest<PaymentDraft>(
          "/finance/payment-vouchers/",
          {
            method: "POST",
            headers: { "Idempotency-Key": pendingRequest.current.key },
            body: JSON.stringify(payload),
          },
        );
        pendingRequest.current = null;
        form.reset();
        setSelected(response.data);
        setNotice(
          "Payment voucher draft saved. No payment was executed or posted.",
        );
        if (canView) {
          await load();
          await openDetails(response.data.id);
        }
      }
    } catch {
      setError(
        "The payment draft was not saved. Check the fields and Finance permission, then retry.",
      );
    } finally {
      setBusy(false);
    }
  }

  function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFilters({ search, from, to, page: "1", status: "draft" });
  }

  function fields(draft?: PaymentDraft | null) {
    return (
      <>
        <label className="text-sm">
          Payee name
          <input
            required
            name="payee_name"
            maxLength={200}
            defaultValue={draft?.payee_name ?? ""}
            className="mt-1 w-full rounded border p-2"
          />
        </label>
        <label className="text-sm">
          Payee type (optional)
          <input
            name="payee_type"
            maxLength={40}
            defaultValue={draft?.payee_type ?? ""}
            className="mt-1 w-full rounded border p-2"
          />
        </label>
        <label className="text-sm">
          Payment date
          <input
            required
            name="payment_date"
            type="date"
            defaultValue={draft?.payment_date ?? ""}
            className="mt-1 w-full rounded border p-2"
          />
        </label>
        <label className="text-sm">
          Proposed amount (INR)
          <input
            required
            name="amount"
            type="number"
            min="0.01"
            step="0.01"
            defaultValue={draft?.amount ?? ""}
            className="mt-1 w-full rounded border p-2"
          />
        </label>
        <label className="text-sm">
          Draft payment mode (optional)
          <select
            name="payment_mode"
            defaultValue={draft?.payment_mode ?? ""}
            className="mt-1 w-full rounded border p-2"
          >
            <option value="">Unspecified</option>
            <option value="bank_transfer">Bank transfer</option>
            <option value="cheque">Cheque</option>
            <option value="cash">Cash</option>
          </select>
        </label>
        <label className="text-sm">
          Supplier record ID (optional)
          <input
            name="supplier_id"
            type="text"
            defaultValue={draft?.supplier_id ?? ""}
            className="mt-1 w-full rounded border p-2"
            placeholder="Hospital supplier UUID"
          />
        </label>
        <label className="text-sm">
          Cost centre ID (optional)
          <input
            name="cost_centre_id"
            type="text"
            defaultValue={draft?.cost_centre_id ?? ""}
            className="mt-1 w-full rounded border p-2"
            placeholder="Hospital cost centre UUID"
          />
        </label>
        <label className="text-sm">
          Proposal reference
          <input
            name="reference_number"
            maxLength={120}
            defaultValue={draft?.reference_number ?? ""}
            className="mt-1 w-full rounded border p-2"
          />
        </label>
        <label className="text-sm sm:col-span-2">
          Description
          <textarea
            name="narration"
            maxLength={500}
            defaultValue={draft?.narration ?? ""}
            className="mt-1 w-full rounded border p-2"
            rows={2}
          />
        </label>
      </>
    );
  }

  return (
    <div className="space-y-4">
      <Card className="space-y-2">
        <h2 className="text-lg font-semibold">Payment Voucher Drafts</h2>
        <p className="text-sm text-amber-800" role="status">
          Draft capture only. This proposal does not execute a payment, create a
          journal, or post to the General Ledger. Payment-mode choices are
          descriptive only; Finance policy remains pending.
        </p>
      </Card>
      {error && (
        <p role="alert" className="text-sm text-red-700">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="text-sm text-green-800">
          {notice}
        </p>
      )}
      {canView && (
        <Card>
          <form className="grid gap-3 sm:grid-cols-4" onSubmit={filter}>
            <label className="text-sm">
              Search payee or reference
              <input
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              From
              <input
                type="date"
                value={from}
                onChange={(event) => setFrom(event.target.value)}
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              To
              <input
                type="date"
                value={to}
                onChange={(event) => setTo(event.target.value)}
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <Button type="submit">Filter drafts</Button>
          </form>
        </Card>
      )}
      {canCreate && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Capture payment proposal</h3>
          <form className="grid gap-3 sm:grid-cols-2" onSubmit={save}>
            {fields()}
            <Button type="submit" disabled={busy}>
              {busy ? "Saving…" : "Save draft"}
            </Button>
          </form>
        </Card>
      )}
      {canView && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Payment draft list</h3>
          {loading ? (
            <p role="status">Loading payment drafts…</p>
          ) : drafts.length ? (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr>
                    {[
                      "Payee",
                      "Date",
                      "Amount",
                      "Mode",
                      "Status",
                      "Details",
                    ].map((name) => (
                      <th key={name} className="p-2">
                        {name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {drafts.map((draft) => (
                    <tr key={draft.id} className="border-t">
                      <td className="p-2">{draft.payee_name}</td>
                      <td className="p-2">{draft.payment_date}</td>
                      <td className="p-2">
                        {draft.amount} {draft.currency_code}
                      </td>
                      <td className="p-2">
                        {draft.payment_mode || "Unspecified"}
                      </td>
                      <td className="p-2">
                        {workflowLabel(workflowStatus(draft))}
                      </td>
                      <td className="p-2">
                        <Button
                          type="button"
                          variant="secondary"
                          onClick={() => void openDetails(draft.id)}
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
              No payment drafts match these filters.
            </p>
          )}
          {canView && !loading && (
            <div className="flex justify-between">
              <Button
                type="button"
                variant="secondary"
                disabled={!hasPrevious}
                onClick={() =>
                  setFilters((current) => ({
                    ...current,
                    page: String(Number(current.page) - 1),
                  }))
                }
              >
                Previous
              </Button>
              <span className="self-center text-sm">Page {filters.page}</span>
              <Button
                type="button"
                variant="secondary"
                disabled={!hasNext}
                onClick={() =>
                  setFilters((current) => ({
                    ...current,
                    page: String(Number(current.page) + 1),
                  }))
                }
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
            <h3 className="font-semibold">Payment draft details</h3>
            <span className="text-sm">DRAFT — NOT POSTED · {selected.id}</span>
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
            <>
              <dl className="grid gap-2 text-sm sm:grid-cols-2">
                <div>
                  <dt className="text-muted">Payee</dt>
                  <dd>{selected.payee_name}</dd>
                </div>
                <div>
                  <dt className="text-muted">Date and amount</dt>
                  <dd>
                    {selected.payment_date} · {selected.amount}{" "}
                    {selected.currency_code}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted">Mode</dt>
                  <dd>{selected.payment_mode || "Unspecified"}</dd>
                </div>
                <div>
                  <dt className="text-muted">Reference</dt>
                  <dd>{selected.reference_number || "—"}</dd>
                </div>
                <div className="sm:col-span-2">
                  <dt className="text-muted">Description</dt>
                  <dd>{selected.narration || "—"}</dd>
                </div>
              </dl>
              {!selected.workflow_voucher_id && selected.workflow_journal_id && <FinanceDraftVoucherWorkflow
                voucherType="payment"
                voucherId={selected.id}
                workflowStatus={workflowStatus(selected)}
                workflowJournalId={selected.workflow_journal_id ?? null}
                canSubmit={false}
                canApprove={canApprove}
                canReject={canReject}
                canPost={canPost}
                onChanged={async () => {
                  await load();
                  await openDetails(selected.id);
                }}
              />}
              {canEdit && !selected.workflow_voucher_id && workflowStatus(selected) === "draft" && (
                <Button type="button" onClick={() => setEditing(true)}>
                  Edit draft
                </Button>
              )}
              {selected.workflow_voucher_id ? (
                <p className="text-sm">
                  Approval workflow {selected.workflow_voucher_id} ·{" "}
                  {selected.workflow_status}
                </p>
              ) : (
                selected.status === "draft" &&
                !selected.workflow_journal_id &&
                canSubmit && (
                  <SpecializedVoucherSubmit
                    kind="payment"
                    id={selected.id}
                    allowed={(resource, action) =>
                      resource === "voucher" && action === "submit" && canSubmit
                    }
                    onSubmitted={async () => {
                      await load();
                      await openDetails(selected.id);
                    }}
                  />
                )
              )}
              <div>
                <h4 className="font-medium">Audit history</h4>
                {selected.audit_history?.length ? (
                  selected.audit_history.map((event) => (
                    <p key={event.id} className="text-sm">
                      {event.event_time} · {event.actor ?? "System"} ·{" "}
                      {event.action}
                    </p>
                  ))
                ) : (
                  <p className="text-sm text-muted">No audit events.</p>
                )}
              </div>
            </>
          )}
        </Card>
      )}
    </div>
  );
}
