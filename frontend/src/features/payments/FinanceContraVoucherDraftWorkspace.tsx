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

type ContraDraft = {
  id: string;
  transfer_date: string;
  source_bank_account_id: string | null;
  source_bank_account_code: string | null;
  destination_bank_account_id: string | null;
  destination_bank_account_code: string | null;
  amount: string;
  currency_code: "INR";
  reference_number: string;
  narration: string;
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

type BankAccount = {
  id: string;
  code: string;
  name: string;
  is_active: boolean;
};
type BankAccountPage = { results: BankAccount[] };
type PendingRequest = { fingerprint: string; key: string };

function query(values: Record<string, string>) {
  const params = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  const encoded = params.toString();
  return encoded ? `?${encoded}` : "";
}

function idempotencyKey() {
  return crypto.randomUUID();
}

function workflowStatus(draft: ContraDraft) {
  return draft.workflow_status ?? draft.status ?? "draft";
}

function statusLabel(status?: string) {
  return (status ?? "draft").replaceAll("_", " ").toUpperCase();
}

function workflowLabel(status: string) {
  return status === "draft" ? "DRAFT — NOT POSTED" : statusLabel(status);
}

export function FinanceContraVoucherDraftWorkspace({
  canView,
  canCreate,
  canEdit,
  canSubmit = false,
  canViewBankAccounts,
  canApprove = false,
  canReject = false,
  canPost = false,
}: {
  canView: boolean;
  canCreate: boolean;
  canEdit: boolean;
  canViewBankAccounts: boolean;
  canSubmit?: boolean;
  canApprove?: boolean;
  canReject?: boolean;
  canPost?: boolean;
}) {
  const [drafts, setDrafts] = useState<ContraDraft[]>([]);
  const [bankAccounts, setBankAccounts] = useState<BankAccount[]>([]);
  const [selected, setSelected] = useState<ContraDraft | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [bankError, setBankError] = useState("");
  const [notice, setNotice] = useState("");
  const [search, setSearch] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [sourceFilter, setSourceFilter] = useState("");
  const [destinationFilter, setDestinationFilter] = useState("");
  const [filters, setFilters] = useState({
    search: "",
    from: "",
    to: "",
    source_bank_account_id: "",
    destination_bank_account_id: "",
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
      const response = await apiRequest<ContraDraft[]>(
        `/finance/contra-vouchers/${query(filters)}`,
      );
      const data = response.data;
      setDrafts(data);
      setHasNext(Boolean(response.meta.pagination?.next));
      setHasPrevious(Boolean(response.meta.pagination?.previous));
      if (selected && !data.some((row) => row.id === selected.id))
        setSelected(null);
    } catch {
      setError("Contra voucher drafts could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [canView, filters, selected]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    let active = true;
    if (!canViewBankAccounts) {
      setBankAccounts([]);
      return () => {
        active = false;
      };
    }
    void apiRequest<BankAccountPage | BankAccount[]>(
      "/finance/bank-accounts/?is_active=true",
    )
      .then((response) => {
        if (!active) return;
        const rows = Array.isArray(response.data)
          ? response.data
          : (response.data.results ?? []);
        setBankAccounts(rows.filter((account) => account.is_active));
        setBankError("");
      })
      .catch(() => {
        if (active)
          setBankError(
            "Bank account choices are unavailable; save an unassigned draft or request bank-account view access.",
          );
      });
    return () => {
      active = false;
    };
  }, [canViewBankAccounts]);

  async function openDetails(id: string) {
    setError("");
    try {
      const response = await apiRequest<ContraDraft>(
        `/finance/contra-vouchers/${id}/`,
      );
      setSelected(response.data);
      setEditing(false);
    } catch {
      setError("Contra voucher details could not be loaded.");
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
      "source_bank_account_id",
      "destination_bank_account_id",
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
        const response = await apiRequest<ContraDraft>(
          `/finance/contra-vouchers/${selected.id}/`,
          { method: "PATCH", body: JSON.stringify(payload) },
        );
        setSelected(response.data);
        setEditing(false);
        setNotice(
          "Contra draft updated. No bank transfer was executed or posted.",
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
        const response = await apiRequest<ContraDraft>(
          "/finance/contra-vouchers/",
          {
            method: "POST",
            headers: { "Idempotency-Key": pendingRequest.current.key },
            body: JSON.stringify(payload),
          },
        );
        pendingRequest.current = null;
        form.reset();
        setSelected(response.data);
        setNotice("Contra draft saved. No transfer was executed or posted.");
        if (canView) {
          await load();
          await openDetails(response.data.id);
        }
      }
    } catch {
      setError(
        "The contra draft was not saved. Check the fields and Finance permission, then retry.",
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
      source_bank_account_id: sourceFilter,
      destination_bank_account_id: destinationFilter,
      page: "1",
      status: "draft",
    });
  }

  function bankAccountField(
    name: "source_bank_account_id" | "destination_bank_account_id",
    label: string,
    value?: string | null,
  ) {
    if (!canViewBankAccounts) return null;
    return (
      <label className="text-sm">
        {label} (optional; bank accounts only)
        <select
          name={name}
          defaultValue={value ?? ""}
          className="mt-1 w-full rounded border p-2"
        >
          <option value="">Unassigned — policy review pending</option>
          {bankAccounts.map((account) => (
            <option key={account.id} value={account.id}>
              {account.code} — {account.name}
            </option>
          ))}
        </select>
      </label>
    );
  }

  function fields(draft?: ContraDraft | null) {
    return (
      <>
        <label className="text-sm">
          Proposed transfer date
          <input
            required
            name="transfer_date"
            type="date"
            defaultValue={draft?.transfer_date ?? ""}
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
        {bankAccountField(
          "source_bank_account_id",
          "Source bank account",
          draft?.source_bank_account_id,
        )}
        {bankAccountField(
          "destination_bank_account_id",
          "Destination bank account",
          draft?.destination_bank_account_id,
        )}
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
        <h2 className="text-lg font-semibold">Contra Voucher Drafts</h2>
        <p className="text-sm text-amber-800" role="status">
          Draft capture only. This proposal never initiates a bank transfer,
          creates a journal, or posts to the General Ledger. Bank references are
          optional and limited to registered active bank accounts; cash-account
          classification and contra policy remain pending.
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
      {bankError && (
        <p role="status" className="text-sm text-amber-800">
          {bankError}
        </p>
      )}
      {canView && (
        <Card>
          <form
            className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6"
            onSubmit={filter}
          >
            <label className="text-sm">
              Search reference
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
            {canViewBankAccounts && (
              <>
                <label className="text-sm">
                  Source bank
                  <select
                    value={sourceFilter}
                    onChange={(event) => setSourceFilter(event.target.value)}
                    className="mt-1 w-full rounded border p-2"
                  >
                    <option value="">All sources</option>
                    {bankAccounts.map((account) => (
                      <option key={account.id} value={account.id}>
                        {account.code}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="text-sm">
                  Destination bank
                  <select
                    value={destinationFilter}
                    onChange={(event) =>
                      setDestinationFilter(event.target.value)
                    }
                    className="mt-1 w-full rounded border p-2"
                  >
                    <option value="">All destinations</option>
                    {bankAccounts.map((account) => (
                      <option key={account.id} value={account.id}>
                        {account.code}
                      </option>
                    ))}
                  </select>
                </label>
              </>
            )}
            <Button type="submit">Filter drafts</Button>
          </form>
        </Card>
      )}
      {canCreate && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Capture transfer proposal</h3>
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
          <h3 className="font-semibold">Contra draft list</h3>
          {loading ? (
            <p role="status">Loading contra drafts…</p>
          ) : drafts.length ? (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr>
                    {[
                      "Reference",
                      "Date",
                      "Source",
                      "Destination",
                      "Amount",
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
                      <td className="p-2">{draft.reference_number || "—"}</td>
                      <td className="p-2">{draft.transfer_date}</td>
                      <td className="p-2">
                        {draft.source_bank_account_code || "Unassigned"}
                      </td>
                      <td className="p-2">
                        {draft.destination_bank_account_code || "Unassigned"}
                      </td>
                      <td className="p-2">
                        {draft.amount} {draft.currency_code}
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
              No contra drafts match these filters.
            </p>
          )}
          {!loading && (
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
            <h3 className="font-semibold">Contra draft details</h3>
            <span className="text-sm">
              {statusLabel(workflowStatus(selected))} · {selected.id}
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
              <dl className="grid gap-2 text-sm sm:grid-cols-2">
                <div>
                  <dt className="text-muted">Date and amount</dt>
                  <dd>
                    {selected.transfer_date} · {selected.amount}{" "}
                    {selected.currency_code}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted">Source / destination</dt>
                  <dd>
                    {selected.source_bank_account_code ?? "Unassigned"} →{" "}
                    {selected.destination_bank_account_code ?? "Unassigned"}
                  </dd>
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
                voucherType="contra"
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
                    kind="contra"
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
