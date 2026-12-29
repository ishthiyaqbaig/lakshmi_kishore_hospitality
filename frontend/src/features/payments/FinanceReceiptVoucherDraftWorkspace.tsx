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

type ReceiptVoucherDraft = {
  id: string;
  received_from: string;
  received_on: string;
  amount: string;
  payment_mode: string;
  reference_number: string;
  narration: string;
  status: "draft";
  workflow_voucher_id?: string | null;
  journal_entry: string | null;
  workflow_status?: string;
  workflow_journal_id: string | null;
  created_by_id: string | null;
  created_at: string;
  updated_at: string;
  audit_history?: Array<{
    id: string;
    event_time: string;
    actor: string | null;
    action: string;
    outcome: string;
  }>;
};

type ReceiptVoucherList = { results: ReceiptVoucherDraft[] };
type PendingRequest = { fingerprint: string; key: string };

function makeIdempotencyKey() {
  return crypto.randomUUID();
}

function query(values: Record<string, string>) {
  const params = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  const encoded = params.toString();
  return encoded ? `?${encoded}` : "";
}

function workflowStatus(voucher: ReceiptVoucherDraft) {
  return voucher.workflow_status ?? voucher.status ?? "draft";
}

function statusLabel(status?: string) {
  return (status ?? "draft")
    .replaceAll("_", " ")
    .replace(/^./, (value) => value.toUpperCase());
}

export function FinanceReceiptVoucherDraftWorkspace({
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
  const [vouchers, setVouchers] = useState<ReceiptVoucherDraft[]>([]);
  const [selected, setSelected] = useState<ReceiptVoucherDraft | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [search, setSearch] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [paymentMode, setPaymentMode] = useState("");
  const [filters, setFilters] = useState({
    search: "",
    from: "",
    to: "",
    payment_mode: "",
    status: "draft",
  });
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
      const response = await apiRequest<ReceiptVoucherList>(
        `/finance/receipt-vouchers/${query(filters)}`,
      );
      const rows = Array.isArray(response.data)
        ? response.data
        : (response.data.results ?? []);
      setVouchers(rows);
      if (selected) {
        const current = rows.find((row) => row.id === selected.id);
        if (!current) setSelected(null);
      }
    } catch {
      setError("Receipt voucher drafts could not be loaded.");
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
      const response = await apiRequest<ReceiptVoucherDraft>(
        `/finance/receipt-vouchers/${id}/`,
      );
      setSelected(response.data);
      setEditing(false);
    } catch {
      setError("Receipt voucher details could not be loaded.");
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const formData = new FormData(form);
    const payload = Object.fromEntries(formData.entries()) as Record<
      string,
      string
    >;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (editing && selected) {
        const response = await apiRequest<ReceiptVoucherDraft>(
          `/finance/receipt-vouchers/${selected.id}/`,
          { method: "PATCH", body: JSON.stringify(payload) },
        );
        setEditing(false);
        setNotice("Receipt voucher draft updated.");
        setSelected(response.data);
        await load();
        await openDetails(response.data.id);
      } else {
        const fingerprint = JSON.stringify(payload);
        if (pendingRequest.current?.fingerprint !== fingerprint) {
          pendingRequest.current = {
            fingerprint,
            key: makeIdempotencyKey(),
          };
        }
        const response = await apiRequest<ReceiptVoucherDraft>(
          "/finance/receipt-vouchers/",
          {
            method: "POST",
            headers: { "Idempotency-Key": pendingRequest.current.key },
            body: JSON.stringify(payload),
          },
        );
        pendingRequest.current = null;
        setNotice("Receipt voucher draft saved. No journal was posted.");
        form.reset();
        setSelected(response.data);
        await load();
        await openDetails(response.data.id);
      }
    } catch {
      setError(
        "The receipt draft was not saved. Check the fields and Finance permission, then retry.",
      );
    } finally {
      setBusy(false);
    }
  }

  function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFilters({
      search,
      from,
      to,
      payment_mode: paymentMode,
      status: "draft",
    });
  }

  function fields(voucher?: ReceiptVoucherDraft | null) {
    return (
      <>
        <label className="text-sm">
          Payer or source
          <input
            required
            name="received_from"
            maxLength={200}
            defaultValue={voucher?.received_from ?? ""}
            className="mt-1 w-full rounded border p-2"
          />
        </label>
        <label className="text-sm">
          Receipt date
          <input
            required
            name="received_on"
            type="date"
            defaultValue={voucher?.received_on ?? ""}
            className="mt-1 w-full rounded border p-2"
          />
        </label>
        <label className="text-sm">
          Amount
          <input
            required
            name="amount"
            type="number"
            min="0.01"
            step="0.01"
            defaultValue={voucher?.amount ?? ""}
            className="mt-1 w-full rounded border p-2"
          />
        </label>
        <label className="text-sm">
          Payment mode
          <input
            required
            name="payment_mode"
            maxLength={40}
            defaultValue={voucher?.payment_mode ?? ""}
            className="mt-1 w-full rounded border p-2"
            placeholder="Enter the source-provided mode"
          />
        </label>
        <label className="text-sm">
          External reference
          <input
            name="reference_number"
            maxLength={120}
            defaultValue={voucher?.reference_number ?? ""}
            className="mt-1 w-full rounded border p-2"
          />
        </label>
        <label className="text-sm sm:col-span-2">
          Narration
          <textarea
            name="narration"
            maxLength={500}
            defaultValue={voucher?.narration ?? ""}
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
        <h2 className="text-lg font-semibold">Receipt Voucher Drafts</h2>
        <p className="text-sm text-amber-800" role="status">
          Draft capture only. No account mapping, journal, approval, or ledger
          posting is available until Finance policy and role decisions are
          approved. This does not replace Billing or Payments receipts.
        </p>
      </Card>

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
          <form className="grid gap-3 sm:grid-cols-3" onSubmit={filter}>
            <label className="text-sm">
              Search reference or payer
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
            <label className="text-sm">
              Payment mode
              <input
                value={paymentMode}
                onChange={(event) => setPaymentMode(event.target.value)}
                className="mt-1 w-full rounded border p-2"
              />
            </label>
            <label className="text-sm">
              Status
              <select
                disabled
                value="draft"
                className="mt-1 w-full rounded border p-2"
              >
                <option value="draft">Draft only</option>
              </select>
            </label>
            <Button type="submit">Filter drafts</Button>
          </form>
        </Card>
      )}

      {canCreate && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Capture receipt draft</h3>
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
          <h3 className="font-semibold">Receipt draft list</h3>
          {loading ? (
            <p role="status" className="text-sm text-muted">
              Loading receipt drafts…
            </p>
          ) : vouchers.length ? (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr>
                    {[
                      "Reference",
                      "Payer / source",
                      "Date",
                      "Amount",
                      "Mode",
                      "Status",
                      "Details",
                    ].map((label) => (
                      <th key={label} className="p-2">
                        {label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {vouchers.map((voucher) => (
                    <tr key={voucher.id} className="border-t">
                      <td className="p-2">{voucher.reference_number || "—"}</td>
                      <td className="p-2">{voucher.received_from}</td>
                      <td className="p-2">{voucher.received_on}</td>
                      <td className="p-2">{voucher.amount}</td>
                      <td className="p-2">{voucher.payment_mode}</td>
                      <td className="p-2">
                        {statusLabel(workflowStatus(voucher))}
                      </td>
                      <td className="p-2">
                        <Button
                          type="button"
                          variant="secondary"
                          onClick={() => void openDetails(voucher.id)}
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
              No receipt drafts match these filters.
            </p>
          )}
        </Card>
      )}

      {selected && (
        <Card className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">Receipt draft details</h3>
            <span className="text-sm">
              {statusLabel(selected.status)} · {selected.id}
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
            <>
              <p className="text-sm">{selected.narration || "No narration"}</p>
              <p className="text-sm">
                Journal:{" "}
                {selected.workflow_journal_id ??
                  "Not submitted; no ledger effect"}
              </p>
              {!selected.workflow_voucher_id && selected.workflow_journal_id && <FinanceDraftVoucherWorkflow
                voucherType="receipt"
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
                    kind="receipt"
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
            </>
          )}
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
