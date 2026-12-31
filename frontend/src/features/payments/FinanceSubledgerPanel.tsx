import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";
import { BillingSync } from "./BillingSync";
import { FinancePayableSupport } from "./FinancePayableSupport";

type Row = {
  id: string;
  party_id: string;
  party: string;
  invoice_number: string;
  invoice_date: string;
  due_date: string;
  planned_payment_date?: string | null;
  source_reference?: string;
  description: string;
  amount: string;
  paid_amount: string;
  outstanding: string;
  status: string;
  journal_entry?: string | null;
};
type Party = {
  id: string;
  code?: string;
  supplier_code?: string;
  name: string;
};
type Props = {
  support?: {documents:boolean; upload:boolean; plans:boolean; edit:boolean};
  canTax?: boolean;
  canViewInvoices?: boolean;
  canViewParties?: boolean;
  side: "ar" | "ap";
  canCreate: boolean;
  canCreateParty?: boolean;
  canViewInvoices?: boolean;
  canViewParties?: boolean;
  canApprove: boolean;
  canReport: boolean;
  canAllocate?: boolean;
  canSubmit?: boolean;
  canReject?: boolean;
  canPost?: boolean;
  canCancel?: boolean;
  canReverseAllocation?: boolean;
};
type InvoiceLineDraft = {
  description: string;
  quantity: string;
  unit_price: string;
};
type ProcurementHandoff = {
  handoff_id: string;
  handoff_number: string;
  supplier: string;
  payment_terms_days: number | null;
  invoice_number: string;
  invoice_date: string;
  gross_invoice_amount: string;
  return_credit_amount: string;
  net_payable_amount: string;
  match_status: string;
};

export function FinanceSubledgerPanel({
  support,
  canTax = false,
  canViewInvoices = true,
  canViewParties = true,
  side,
  canCreate,
  canCreateParty = canCreate,
  canViewInvoices = true,
  canViewParties = true,
  canApprove,
  canReport,
  canAllocate = canCreate,
  canSubmit = canApprove,
  canReject = canApprove,
  canPost = canApprove,
  canCancel = canApprove,
  canReverseAllocation = canApprove,
}: Props) {
  const [rows, setRows] = useState<Row[]>([]);
  const [supportId,setSupportId] = useState("");
  const selectedInvoice = rows.find(row => row.id === supportId);
  const [procurementHandoffs, setProcurementHandoffs] = useState<
    ProcurementHandoff[]
  >([]);
  const [parties, setParties] = useState<Party[]>([]);
  const [invoicePage, setInvoicePage] = useState(1);
  const [invoicePages, setInvoicePages] = useState(1);
  const [invoiceStatus, setInvoiceStatus] = useState("");
  const [invoiceParty, setInvoiceParty] = useState("");
  const [invoiceFrom, setInvoiceFrom] = useState("");
  const [invoiceTo, setInvoiceTo] = useState("");
  const [reports, setReports] = useState<{
    total_outstanding: string;
    rows: Array<{
      invoice_id: string;
      invoice_number: string;
      party: string;
      outstanding: string;
      age_bucket: string;
    }>;
  } | null>(null);
  const [partyId, setPartyId] = useState("");
  const [number, setNumber] = useState("");
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [due, setDue] = useState(new Date().toISOString().slice(0, 10));
  const [invoiceLines, setInvoiceLines] = useState<InvoiceLineDraft[]>([
    { description: "", quantity: "1", unit_price: "" },
  ]);
  const [description, setDescription] = useState("");
  const [voucherId, setVoucherId] = useState("");
  const [invoiceId, setInvoiceId] = useState("");
  const [allocationAmount, setAllocationAmount] = useState("");
  const [error, setError] = useState("");
  type BillingSource = {id: string; number: string; currency: string; amount: string; eligible: boolean};
  const [billingSources, setBillingSources] = useState<BillingSource[]>();
  const [offset, setOffset] = useState(0);
  const [queueBusy, setQueueBusy] = useState(false);
  type Change = {event: string; digest: string; kind: string; reference: string;
    invoice: string; amount?: string; currency?: string; failure: string; receipt_state: string;
    processed_at?: string; attempts: number; delivery: string; reason?: string; changed: boolean};
  const [changes, setChanges] = useState<Change[]>();
  const [changeOffset, setChangeOffset] = useState(0);
  const [receiptState, setReceiptState] = useState("pending");
  async function loadChanges(start: number, mode = receiptState) {
    setQueueBusy(true);
    try {
      const res = await apiRequest<Change[]>("/finance/subledger/ar/invoices/?changes=1&offset=" + start +
        (mode === "pending" ? "" : "&receipt_state=" + mode));
      setReceiptState(mode);
      setChanges(res.data);
      setChangeOffset(start);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load Billing changes.");
    } finally {
      setQueueBusy(false);
    }
  }
  async function loadBillingSources(start: number) {
    setQueueBusy(true);
    try {
      const result = await apiRequest<BillingSource[]>(
        "/finance/subledger/ar/invoices/?billing_queue=1&offset=" + start,
      );
      setBillingSources(result.data);
      setOffset(start);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load Billing invoices.");
    } finally {
      setQueueBusy(false);
    }
  }
  const [success, setSuccess] = useState("");
  const [journalNotice, setJournalNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [reportMode, setReportMode] = useState("ageing");
  const [reportDate, setReportDate] = useState(
    new Date().toISOString().slice(0, 10),
  );
  const [reportStatus, setReportStatus] = useState("");
  const [reportRows, setReportRows] = useState<Array<Record<string, unknown>>>(
    [],
  );
  const [reportObject, setReportObject] = useState<Record<
    string,
    unknown
  > | null>(null);
  const [reportPage, setReportPage] = useState(1);
  const [reportPages, setReportPages] = useState(1);
  const [allocationKey, setAllocationKey] = useState(() => crypto.randomUUID());
  const [invoiceDetail, setInvoiceDetail] = useState<Record<
    string,
    unknown
  > | null>(null);
  const [supplierDetail, setSupplierDetail] = useState<Record<
    string,
    unknown
  > | null>(null);
  const [debtorCode, setDebtorCode] = useState("");
  const [debtorName, setDebtorName] = useState("");
  const invoicePath = side === "ar" ? "ar/invoices" : "ap/invoices";
  function scaled(value: string, places: number) {
    const [whole, fraction = ""] = value.split(".");
    if (!/^\d*\.?\d*$/.test(value) || fraction.length > places || whole.length > 18) return 0n;
    return BigInt(whole + fraction.padEnd(places, "0"));
  }
  const amountMinor = invoiceLines.reduce((sum, line) =>
    sum + (scaled(line.quantity, 3) * scaled(line.unit_price, 2) + 500n) / 1000n, 0n);
  const invoiceAmount = String(amountMinor / 100n) + "." + String(amountMinor % 100n).padStart(2, "0");

  const refresh = useCallback(
    async (page = 1) => {
      setError("");
      try {
        const invoiceParams = new URLSearchParams({ page: String(page) });
        if (invoiceStatus) invoiceParams.set("status", invoiceStatus);
        if (invoiceParty) invoiceParams.set("party_id", invoiceParty);
        if (invoiceFrom) invoiceParams.set("from_date", invoiceFrom);
        if (invoiceTo) invoiceParams.set("to_date", invoiceTo);
        const [invoiceResult, partyResult, reportResult, handoffResult] =
          await Promise.all([
            canViewInvoices ? apiRequest<Row[]>(
              `/finance/subledger/${invoicePath}/?${invoiceParams}`,
            ) : Promise.resolve({ data: [] as Row[], meta: { pagination: { page: 1, total_pages: 1 } } }),
            canViewParties ? apiRequest<Party[]>(
              `/finance/subledger/${side === "ar" ? "ar/accounts" : "ap/suppliers"}/`,
            ) : Promise.resolve({ data: [] as Party[] }),
            canReport
              ? apiRequest<NonNullable<typeof reports>["rows"]>(
                  `/finance/subledger/reports/?side=${side === "ar" ? "receivable" : "payable"}`,
                )
              : Promise.resolve(null),
            side === "ap" && canViewInvoices && canCreate
              ? apiRequest<ProcurementHandoff[]>(
                  "/finance/subledger/ap/procurement-handoffs/",
                )
              : Promise.resolve({ data: [] as ProcurementHandoff[] }),
          ]);
        setRows(invoiceResult.data);
        setInvoicePage(Number(invoiceResult.meta.pagination?.page ?? 1));
        setInvoicePages(
          Number(invoiceResult.meta.pagination?.total_pages ?? 1),
        );
        setParties(partyResult.data);
        const summary = (reportResult?.meta as { summary?: { total_outstanding?: string } } | undefined)?.summary;
        setReports(reportResult && Array.isArray(reportResult.data) ? {
          rows: reportResult.data,
          total_outstanding: summary?.total_outstanding ?? "unavailable",
        } : null);
        setProcurementHandoffs(handoffResult.data);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Could not load subledger.");
      }
    },
    [
      canViewInvoices,
      canViewParties,
      canCreate,
      canReport,
      canViewInvoices,
      canViewParties,
      invoiceFrom,
      invoicePath,
      invoiceParty,
      invoiceStatus,
      invoiceTo,
      side,
    ],
  );
  useEffect(() => {
    void refresh(1);
  }, [refresh]);

  async function mutate(path: string, payload: Record<string, unknown>) {
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest(`/finance/subledger/${path}/`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      await refresh();
      setSuccess("Finance record saved and refreshed.");
      return true;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Finance operation failed.");
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function importProcurementHandoff(handoff: ProcurementHandoff) {
    const dueDate =
      handoff.payment_terms_days === null
        ? window.prompt(
            `Supplier payment terms are unset. Enter the approved due date for ${handoff.invoice_number} (YYYY-MM-DD):`,
          )
        : null;
    if (handoff.payment_terms_days === null && !dueDate?.trim()) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await apiRequest("/finance/subledger/ap/import-procurement/", {
        method: "POST",
        body: JSON.stringify({
          handoff_id: handoff.handoff_id,
          ...(dueDate ? { due_date: dueDate.trim() } : {}),
        }),
      });
      await refresh();
      setSuccess(
        `Procurement handoff ${handoff.handoff_number} imported as a Finance AP draft. It still requires Finance approval and posting.`,
      );
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Procurement AP import failed.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function loadAdvancedReport(page = 1) {
    if (reportMode === "statement" && !partyId) {
      setError(`Select a ${side === "ar" ? "customer" : "supplier"} first.`);
      return;
    }
    setBusy(true);
    setError("");
    try {
      const sideName = side === "ar" ? "receivable" : "payable";
      const params = new URLSearchParams({
        page: String(page),
        as_of_date: reportDate,
      });
      if (partyId) params.set("party_id", partyId);
      if (reportStatus) params.set("status", reportStatus);
      let path = `/finance/subledger/${side}/ageing/?${params}`;
      if (reportMode === "party-outstanding") {
        params.set("side", sideName);
        params.set("group_by", "party");
        path = `/finance/subledger/reports/?${params}`;
      } else if (reportMode === "invoice-outstanding") {
        params.set("side", sideName);
        path = `/finance/subledger/reports/?${params}`;
      } else if (reportMode === "allocation-history") {
        path = `/finance/subledger/${side}/allocations/?${params}`;
      } else if (reportMode === "unallocated") {
        path = `/finance/subledger/${side}/unallocated/?${params}`;
      } else if (reportMode === "reconciliation") {
        path = `/finance/subledger/${side}/reconciliation/?${params}`;
      } else if (reportMode === "statement") {
        if (reportDate) params.set("to_date", reportDate);
        path = `/finance/subledger/${side}/statements/${partyId}/?${params}`;
      }
      const result = await apiRequest<unknown>(path);
      const payload = result.data;
      const meta = result.meta as Record<string, unknown>;
      const statementMeta = meta.statement ?? meta.summary;
      setReportObject(
        statementMeta && typeof statementMeta === "object"
          ? (statementMeta as Record<string, unknown>)
          : payload && !Array.isArray(payload) && typeof payload === "object"
            ? (payload as Record<string, unknown>)
            : null,
      );
      const items = Array.isArray(payload)
        ? payload
        : payload &&
            typeof payload === "object" &&
            "rows" in payload &&
            Array.isArray((payload as { rows: unknown }).rows)
          ? (payload as { rows: unknown[] }).rows
          : [];
      setReportRows(items as Array<Record<string, unknown>>);
      const pagination = result.meta.pagination;
      setReportPage(Number(pagination?.page ?? 1));
      setReportPages(Number(pagination?.total_pages ?? 1));
    } catch (e) {
      setError(
        e instanceof Error
          ? e.message
          : "Could not load the requested Finance report.",
      );
      setReportRows([]);
      setReportObject(null);
    } finally {
      setBusy(false);
    }
  }

  const label =
    side === "ar" ? "Receivables" : "Payables and supplier invoices";
  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="font-semibold">{label}</h2>
          <Button variant="secondary" onClick={() => void refresh(invoicePage)}>
            Refresh
          </Button>
        </div>
        <p className="text-sm text-muted">
          Finance subledger records are hospital scoped. Manual entries are
          labelled manual_demo; receipt and payment allocations require an
          existing posted Finance voucher.
        </p>
        {side === "ar" && canViewInvoices && <BillingSync create={canCreate} post={canPost}
          allocate={canAllocate} tax={canTax} refresh={() => refresh(invoicePage)} />}
        {side === "ar" && canViewInvoices && (
          <section className="space-y-2 rounded border p-3">
            <Button type="button" disabled={busy || queueBusy} onClick={() => void loadChanges(0)}>
              Review Billing and Payments events
            </Button>
            <p className="text-sm">Recording receipt leaves journals and receivable balances unchanged.</p>
            {canCreate && <form className="grid gap-2" onSubmit={async e => {
              e.preventDefault();
              const form = new FormData(e.currentTarget);
              setBusy(true);
              setError("");
              try {
                const result = await apiRequest<{entry_number:string; status:string}>("/finance/journal-entries/", {
                  method:"POST", body: JSON.stringify(Object.fromEntries(form)),
                });
                setJournalNotice(result.data.entry_number + " / " + result.data.status);
              } catch (err) {setError(err instanceof Error ? err.message : "Unable to prepare journal.");}
              finally {setBusy(false);}
            }}>
              <strong>Prepare journal for acknowledged event</strong>
              <input name="billing_event" required placeholder="Event UUID" aria-label="Acknowledged event UUID"/>
              <input name="period_id" required placeholder="Open period UUID" aria-label="Open period UUID"/>
              <input name="entry_number" required placeholder="Journal number" aria-label="Journal number"/>
              <Button disabled={busy} type="submit">Prepare mapped draft</Button>
              <p role="status">{journalNotice}</p>
            </form>}
            <div className="flex flex-wrap gap-2">
              {["pending", "rejected", "processed"].map(mode =>
                <Button key={mode} type="button" disabled={busy || queueBusy} aria-pressed={mode === receiptState}
                  onClick={() => void loadChanges(0, mode)}>
                  {mode === "pending" ? "Outstanding" : mode === "processed" ? "Acknowledged" : "Rejected / retry"}
                </Button>)}
            </div>
            {changes?.length === 0 && <p>No matching events on this page.</p>}
            {changes?.map(change => (
              <article key={change.event} className="space-y-2 border-t py-2 text-sm">
                <strong>{change.kind} / {change.reference} {change.currency} {change.amount}</strong>
                <p className="break-all">Billing invoice {change.invoice}</p>
                <p className="break-all">Event {change.event} / Digest {change.digest}</p>
                <p>{change.receipt_state} · delivery {change.delivery} · attempts {change.attempts}
                  {change.processed_at && " · " + change.processed_at}</p>
                {change.reason && <p>Review reason · {change.reason}</p>}
                {change.changed && <p role="alert">Source digest changed. Resolve with Billing before proceeding.</p>}
                {change.failure && <p>Previous rejection / {change.failure}</p>}
                {canApprove && !change.changed && change.receipt_state !== "processed" && <form className="flex flex-wrap gap-2" onSubmit={async e => {
                  e.preventDefault();
                  const form = new FormData(e.currentTarget);
                  const saved = await mutate("ar/billing-changes", {
                    event: change.event, digest: change.digest,
                    decision: form.get("decision"), reason: form.get("reason"),
                  });
                  if (saved) await loadChanges(changeOffset);
                }}>
                  <select name="decision" required defaultValue="" aria-label="Finance receipt decision" className="rounded border bg-canvas p-2">
                    <option value="">Choose decision</option>
                    <option value="processed">Confirm receipt</option>
                    <option value="rejected">Reject for reconciliation</option>
                  </select>
                  <input name="reason" aria-label="Finance review reason" placeholder="Review reason" maxLength={300} required className="rounded border bg-canvas p-2" />
                  <Button disabled={busy || queueBusy} type="submit">Save decision</Button>
                </form>}
              </article>
            ))}
            {changeOffset > 0 && <Button type="button" disabled={busy || queueBusy} onClick={() => void loadChanges(changeOffset - 25)}>Previous corrections</Button>}
            {changes?.length === 25 && <Button type="button" disabled={busy || queueBusy} onClick={() => void loadChanges(changeOffset + 25)}>Next corrections</Button>}
          </section>
        )}
        {side === "ar" && canCreate && canViewInvoices && (
          <form className="space-y-2 rounded border p-3" onSubmit={(event) => {
            event.preventDefault();
            void mutate("ar/import-billing", {billing_id: new FormData(event.currentTarget).get("billing_id")});
          }}>
            <h3 className="font-medium">Import a Billing invoice</h3>
            <p className="text-sm">Requires an approved debtor, amount and due date. The draft still requires review and posting.</p>
            <Button type="button" disabled={busy || queueBusy} onClick={() => void loadBillingSources(0)}>Load pending Billing imports</Button>
            {billingSources?.length === 0 && <p>No pending invoices on this page.</p>}
            {billingSources?.map(source => (
              <div key={source.id} className="flex flex-wrap items-center gap-2 border-t py-2">
                <span>{source.number} / {source.currency} {source.amount}</span>
                {source.eligible ? <Button type="button" disabled={busy || queueBusy} onClick={async () => {
                  await mutate("ar/import-billing", {billing_id: source.id});
                  await loadBillingSources(offset);
                }}>Import or retry</Button> : <span>Requires settlement reconciliation</span>}
              </div>
            ))}
            {offset > 0 && <Button type="button" disabled={busy || queueBusy} onClick={() => void loadBillingSources(offset - 25)}>Previous invoices</Button>}
            {billingSources?.length === 25 && <Button type="button" disabled={busy || queueBusy} onClick={() => void loadBillingSources(offset + 25)}>Next invoices</Button>}
            <label>Billing invoice UUID <input className="rounded border p-2" name="billing_id" required /></label>
            <Button disabled={busy} type="submit">Import AR draft</Button>
          </form>
        )}
        {side === "ap" && canCreate && procurementHandoffs.length > 0 && (
          <div className="space-y-2 rounded border p-3">
            <h3 className="font-medium">Verified Procurement handoffs</h3>
            {procurementHandoffs.map((handoff) => (
              <div
                key={handoff.handoff_id}
                className="flex flex-wrap items-center justify-between gap-3 border-t py-2 text-sm"
              >
                <div>
                  <strong>
                    {handoff.handoff_number} · {handoff.supplier}
                  </strong>
                  <p>
                    Invoice {handoff.invoice_number} dated{" "}
                    {handoff.invoice_date} · gross ₹
                    {handoff.gross_invoice_amount} · return credits ₹
                    {handoff.return_credit_amount} · net payable ₹
                    {handoff.net_payable_amount}
                  </p>
                  <p className="text-muted">
                    {handoff.payment_terms_days === null
                      ? "Due date required"
                      : `${handoff.payment_terms_days} day supplier terms`}{" "}
                    · {handoff.match_status}
                  </p>
                </div>
                <Button
                  disabled={busy || handoff.match_status !== "exact_match"}
                  onClick={() => void importProcurementHandoff(handoff)}
                >
                  Import AP draft
                </Button>
              </div>
            ))}
          </div>
        )}
        {error && (
          <p role="alert" className="text-sm text-red-700">
            {error}
          </p>
        )}
        {success && (
          <p role="status" className="text-sm text-emerald-700">
            {success}
          </p>
        )}
        {canCreate && canViewParties && (
          <form
            className="grid gap-2 md:grid-cols-4"
            onSubmit={(e) => {
              e.preventDefault();
              void mutate(invoicePath, {
                party_id: partyId,
                invoice_number: number,
                invoice_date: date,
                due_date: due,
                amount: invoiceAmount,
                description,
                lines: invoiceLines,
                source_system: "manual_demo",
                ...(side === "ap" ? {
                  planned_payment_date: new FormData(e.currentTarget).get("planned_payment_date") || null,
                  source_reference: new FormData(e.currentTarget).get("source_reference") || "",
                } : {}),
              });
            }}
          >
            <select
              aria-label="Customer or supplier"
              className="rounded border border-line bg-canvas p-2"
              value={partyId}
              onChange={(e) => setPartyId(e.target.value)}
              required
            >
              <option value="">
                Select {side === "ar" ? "debtor" : "Procurement supplier"}
              </option>
              {parties.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.code ?? p.supplier_code} {p.name}
                </option>
              ))}
            </select>
            {side === "ap" && <>
              <label>Evidence reference
                <input className="block rounded border p-2" name="source_reference" maxLength={160} />
              </label>
              <label>Planned payment date
                <input className="block rounded border p-2" type="date" name="planned_payment_date" min={date} />
              </label>
            </>}
            <input
              aria-label="Invoice number"
              className="rounded border border-line bg-canvas p-2"
              placeholder="Invoice number"
              value={number}
              onChange={(e) => setNumber(e.target.value)}
              required
            />
            <input
              aria-label="Invoice date"
              type="date"
              className="rounded border border-line bg-canvas p-2"
              value={date}
              onChange={(e) => setDate(e.target.value)}
              required
            />
            <input
              aria-label="Due date"
              type="date"
              className="rounded border border-line bg-canvas p-2"
              value={due}
              onChange={(e) => setDue(e.target.value)}
              required
            />
            <div className="space-y-2 md:col-span-4">
              <span className="text-sm font-medium">Invoice lines</span>
              {invoiceLines.map((line, index) => (
                <div key={index} className="grid gap-2 md:grid-cols-4">
                  <input
                    aria-label={`Line ${index + 1} description`}
                    className="rounded border border-line bg-canvas p-2"
                    placeholder="Item or service description"
                    value={line.description}
                    onChange={(event) =>
                      setInvoiceLines((current) =>
                        current.map((item, i) =>
                          i === index
                            ? { ...item, description: event.target.value }
                            : item,
                        ),
                      )
                    }
                    required
                  />
                  <input
                    aria-label={`Line ${index + 1} quantity`}
                    type="number"
                    min="0.001"
                    step="0.001"
                    className="rounded border border-line bg-canvas p-2"
                    placeholder="Quantity"
                    value={line.quantity}
                    onChange={(event) =>
                      setInvoiceLines((current) =>
                        current.map((item, i) =>
                          i === index
                            ? { ...item, quantity: event.target.value }
                            : item,
                        ),
                      )
                    }
                    required
                  />
                  <input
                    aria-label={`Line ${index + 1} unit price`}
                    type="number"
                    min="0.01"
                    step="0.01"
                    className="rounded border border-line bg-canvas p-2"
                    placeholder="Unit price (INR)"
                    value={line.unit_price}
                    onChange={(event) =>
                      setInvoiceLines((current) =>
                        current.map((item, i) =>
                          i === index
                            ? { ...item, unit_price: event.target.value }
                            : item,
                        ),
                      )
                    }
                    required
                  />
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={invoiceLines.length === 1}
                    onClick={() =>
                      setInvoiceLines((current) =>
                        current.filter((_, i) => i !== index),
                      )
                    }
                  >
                    Remove line
                  </Button>
                </div>
              ))}
              <div className="flex items-center gap-3">
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() =>
                    setInvoiceLines((current) => [
                      ...current,
                      { description: "", quantity: "1", unit_price: "" },
                    ])
                  }
                >
                  Add invoice line
                </Button>
                <span aria-label="Invoice total">
                  Invoice total: ₹{invoiceAmount}
                </span>
              </div>
            </div>
            <input
              aria-label="Description"
              className="rounded border border-line bg-canvas p-2"
              placeholder="Description"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              required
            />
            <Button disabled={busy || !partyId}>
              {side === "ar"
                ? "Create receivable"
                : "Register supplier invoice"}
            </Button>
          </form>
        )}
        {side === "ar" && canCreateParty && (
          <form
            className="grid gap-2 md:grid-cols-3"
            onSubmit={(event) => {
              event.preventDefault();
              void mutate("ar/accounts", {
                code: debtorCode.trim(),
                name: debtorName.trim(),
              }).then((saved) => {
                if (saved) {
                  setDebtorCode("");
                  setDebtorName("");
                }
              });
            }}
          >
            <input
              aria-label="New debtor code"
              className="rounded border border-line bg-canvas p-2"
              placeholder="Debtor code"
              value={debtorCode}
              onChange={(event) => setDebtorCode(event.target.value)}
              required
            />
            <input
              aria-label="New debtor name"
              className="rounded border border-line bg-canvas p-2"
              placeholder="Debtor or customer name"
              value={debtorName}
              onChange={(event) => setDebtorName(event.target.value)}
              required
            />
            <Button disabled={busy}>Create debtor account</Button>
          </form>
        )}
      </Card>
      <Card className="space-y-3">
        <h3 className="font-semibold">
          {side === "ar" ? "Customer balances" : "Supplier balances"}
        </h3>
        {side === "ap" && (
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="secondary"
              disabled={busy || !invoiceParty}
              onClick={() => {
                void apiRequest<Record<string, unknown>>(
                  `/finance/subledger/ap/suppliers/${invoiceParty}/`,
                )
                  .then((response) => {
                    setSupplierDetail(response.data);
                    setError("");
                  })
                  .catch((e) =>
                    setError(
                      e instanceof Error
                        ? e.message
                        : "Supplier details could not be loaded.",
                    ),
                  );
              }}
            >
              View supplier account
            </Button>
            {supplierDetail && (
              <dl className="grid gap-2 text-sm md:grid-cols-3">
                {Object.entries(supplierDetail).map(([key, value]) => (
                  <div key={key} className="rounded border border-line p-2">
                    <dt className="font-medium">{key.replaceAll("_", " ")}</dt>
                    <dd>{String(value ?? "—")}</dd>
                  </div>
                ))}
              </dl>
            )}
          </div>
        )}
        <div className="grid gap-2 md:grid-cols-5">
          <select
            aria-label="Invoice party filter"
            className="rounded border border-line bg-canvas p-2"
            value={invoiceParty}
            onChange={(event) => {
              setInvoiceParty(event.target.value);
              setSupplierDetail(null);
              setInvoicePage(1);
            }}
          >
            <option value="">All parties</option>
            {parties.map((party) => (
              <option key={party.id} value={party.id}>
                {party.name}
              </option>
            ))}
          </select>
          <select
            aria-label="Invoice status"
            className="rounded border border-line bg-canvas p-2"
            value={invoiceStatus}
            onChange={(event) => {
              setInvoiceStatus(event.target.value);
              setInvoicePage(1);
            }}
          >
            <option value="">All statuses</option>
            {[
              "draft",
              "submitted",
              "approved",
              "posted",
              "partial",
              "paid",
              "overdue",
              "rejected",
              "cancelled",
            ].map((status) => (
              <option key={status} value={status}>
                {status}
              </option>
            ))}
          </select>
          <input
            aria-label="Invoice from date"
            type="date"
            className="rounded border border-line bg-canvas p-2"
            value={invoiceFrom}
            onChange={(event) => {
              setInvoiceFrom(event.target.value);
              setInvoicePage(1);
            }}
          />
          <input
            aria-label="Invoice to date"
            type="date"
            className="rounded border border-line bg-canvas p-2"
            value={invoiceTo}
            onChange={(event) => {
              setInvoiceTo(event.target.value);
              setInvoicePage(1);
            }}
          />
          <Button variant="secondary" onClick={() => void refresh(1)}>
            Apply filters
          </Button>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr>
                <th>Invoice</th>
                <th>Party</th>
                <th>Due</th>
                <th>Amount</th>
                <th>Paid</th>
                <th>Outstanding</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className="border-t border-line">
                  <td>{r.invoice_number}{r.source_reference && <small className="block">Ref {r.source_reference}</small>}</td>
                  <td>{r.party}</td>
                  <td>{r.due_date}{r.planned_payment_date && <small className="block">Planned {r.planned_payment_date}</small>}</td>
                  <td>{r.amount}</td>
                  <td>{r.paid_amount}</td>
                  <td>{r.outstanding}</td>
                  <td>{r.status}</td>
                  <td>
                    <Button
                      variant="secondary"
                      disabled={busy}
                      onClick={() => {
                        void apiRequest<Record<string, unknown>>(
                          `/finance/subledger/${side}/invoices/${r.id}/`,
                        )
                          .then((response) => setInvoiceDetail(response.data))
                          .catch((e) =>
                            setError(
                              e instanceof Error
                                ? e.message
                                : "Invoice details could not be loaded.",
                            ),
                          );
                      }}
                    >
                      Details / history
                    </Button>
                    {side==="ap" && support && (support.documents || support.plans) &&
                      <Button variant="secondary" onClick={()=>setSupportId(r.id===supportId?"":r.id)}>
                        {supportId===r.id?"Close plan":"Payment plan / evidence"}
                      </Button>}
                    {(canApprove || canReject || canPost || canCancel || canSubmit) && (
                      <div className="flex gap-1">
                        {side === "ar" && canApprove && r.status === "draft" && (
                          <Button
                            disabled={busy}
                            onClick={() => {
                              const reason = window.prompt("Approval reason");
                              if (reason?.trim())
                                void mutate("ar/approve", {
                                  invoice_id: r.id,
                                  reason: reason.trim(),
                                });
                            }}
                          >
                            Approve
                          </Button>
                        )}
                        {side === "ar" &&
                          canPost &&
                          r.status === "approved" && (
                            <Button
                              disabled={busy}
                              onClick={() =>
                                window.confirm(
                                  `Post invoice ${r.invoice_number} to the general ledger?`,
                                ) &&
                                void mutate("ar/post", { invoice_id: r.id })
                              }
                            >
                              Post
                            </Button>
                          )}
                        {side === "ar" &&
                          canCancel &&
                          ["draft", "approved"].includes(r.status) && (
                            <Button
                              variant="secondary"
                              disabled={busy}
                              onClick={() => {
                                const reason = window.prompt(
                                  "Cancellation reason",
                                );
                                if (
                                  reason?.trim() &&
                                  window.confirm(
                                    `Cancel invoice ${r.invoice_number}?`,
                                  )
                                )
                                  void mutate("ar/cancel", {
                                    invoice_id: r.id,
                                    reason: reason.trim(),
                                  });
                              }}
                            >
                              Cancel
                            </Button>
                          )}
                        {side === "ap" &&
                          (canApprove || canReject) &&
                          r.status === "submitted" && (
                            <>
                              {canApprove && <Button
                                disabled={busy}
                                onClick={() => {
                                  const reason =
                                    window.prompt("Approval reason");
                                  if (reason?.trim())
                                    void mutate("ap/approve", {
                                      invoice_id: r.id,
                                      reason: reason.trim(),
                                    });
                                }}
                              >
                                Approve
                              </Button>}
                              {canReject && (
                                <Button
                                  variant="secondary"
                                  disabled={busy}
                                  onClick={() => {
                                    const reason =
                                      window.prompt("Rejection reason");
                                    if (reason?.trim())
                                      void mutate("ap/reject", {
                                        invoice_id: r.id,
                                        reason: reason.trim(),
                                      });
                                  }}
                                >
                                  Reject
                                </Button>
                              )}
                            </>
                          )}
                        {side === "ap" && canSubmit && r.status === "draft" && (
                          <Button
                            disabled={busy}
                            onClick={() =>
                              void mutate("ap/submit", { invoice_id: r.id })
                            }
                          >
                            Submit for approval
                          </Button>
                        )}
                        {side === "ap" &&
                          canPost &&
                          r.status === "approved" && (
                            <Button
                              disabled={busy}
                              onClick={() =>
                                window.confirm(
                                  `Post invoice ${r.invoice_number} to the general ledger?`,
                                ) &&
                                void mutate("ap/post", { invoice_id: r.id })
                              }
                            >
                              Post
                            </Button>
                          )}
                        {side === "ap" &&
                          canCancel &&
                          [
                            "draft",
                            "submitted",
                            "approved",
                            "rejected",
                          ].includes(r.status) && (
                            <Button
                              variant="secondary"
                              disabled={busy}
                              onClick={() => {
                                const reason = window.prompt(
                                  "Cancellation reason",
                                );
                                if (
                                  reason?.trim() &&
                                  window.confirm(
                                    `Cancel invoice ${r.invoice_number}?`,
                                  )
                                )
                                  void mutate("ap/cancel", {
                                    invoice_id: r.id,
                                    reason: reason.trim(),
                                  });
                              }}
                            >
                              Cancel
                            </Button>
                          )}
                      </div>
                    )}
                  </td>
                </tr>
              ))}
              {rows.length === 0 && (
                <tr>
                  <td colSpan={8} className="py-4 text-center text-muted">
                    No invoices found for the selected filters.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="secondary"
            disabled={busy || invoicePage <= 1}
            onClick={() => void refresh(invoicePage - 1)}
          >
            Previous invoices
          </Button>
          <span className="text-sm">
            Page {invoicePage} of {invoicePages}
          </span>
          <Button
            variant="secondary"
            disabled={busy || invoicePage >= invoicePages}
            onClick={() => void refresh(invoicePage + 1)}
          >
            Next invoices
          </Button>
        </div>
      </Card>
      {side==="ap" && support && selectedInvoice &&
        <FinancePayableSupport key={selectedInvoice.id} {...support} invoice={selectedInvoice}
          refresh={()=>refresh(invoicePage)} />}
      {canAllocate && (
        <Card className="space-y-3">
          <h3 className="font-semibold">
            Allocate posted {side === "ar" ? "receipt" : "payment"}
          </h3>
          <div className="grid gap-2 md:grid-cols-4">
            <input
              aria-label="Posted voucher ID"
              className="rounded border border-line bg-canvas p-2"
              placeholder="Posted voucher UUID"
              value={voucherId}
              onChange={(e) => setVoucherId(e.target.value)}
            />
            <select
              aria-label="Invoice to allocate"
              className="rounded border border-line bg-canvas p-2"
              value={invoiceId}
              onChange={(e) => setInvoiceId(e.target.value)}
            >
              <option value="">Select posted invoice</option>
              {rows
                .filter(
                  (r) =>
                    ["posted", "partial", "overdue"].includes(r.status) &&
                    Number(r.outstanding) > 0,
                )
                .map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.invoice_number} · {r.party} · {r.outstanding}
                  </option>
                ))}
            </select>
            <input
              aria-label="Allocation amount"
              type="number"
              min="0.01"
              step="0.01"
              className="rounded border border-line bg-canvas p-2"
              placeholder="Allocation amount"
              value={allocationAmount}
              onChange={(e) => setAllocationAmount(e.target.value)}
            />
            <Button
              disabled={busy || !voucherId || !invoiceId || !(Number(allocationAmount) > 0)}
              onClick={() => {
                if (
                  !window.confirm(
                    "Allocate the selected amount and update the invoice balance?",
                  )
                )
                  return;
                void mutate(`${side}/allocate`, {
                  voucher_id: voucherId,
                  invoice_id: invoiceId,
                  amount: allocationAmount,
                  idempotency_key: allocationKey,
                }).then((saved) => {
                  if (saved) {
                    setAllocationKey(crypto.randomUUID());
                    setInvoiceId("");
                    setVoucherId("");
                    setAllocationAmount("");
                    setReportRows([]);
                    setReportObject(null);
                  }
                });
              }}
            >
              Allocate
            </Button>
          </div>
        </Card>
      )}
      {invoiceDetail && (
        <Card className="space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold">Invoice detail and audit history</h3>
            <Button variant="secondary" onClick={() => setInvoiceDetail(null)}>
              Close
            </Button>
          </div>
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap text-xs">
            {JSON.stringify(invoiceDetail, null, 2)}
          </pre>
        </Card>
      )}
      {canReport && reports && (
        <Card>
          <h3 className="font-semibold">
            Ageing · outstanding {reports.total_outstanding} INR
          </h3>
          <ul className="mt-2 space-y-1 text-sm">
            {reports.rows.map((r) => (
              <li key={r.invoice_id}>
                {r.party} · {r.invoice_number} · {r.outstanding} ·{" "}
                {r.age_bucket}
              </li>
            ))}
          </ul>
        </Card>
      )}
      {canReport && (
        <Card className="space-y-3">
          <h3 className="font-semibold">Statements and Finance reports</h3>
          <div className="grid gap-2 md:grid-cols-4">
            <select
              aria-label="Finance report"
              className="rounded border border-line bg-canvas p-2"
              value={reportMode}
              onChange={(event) => {
                setReportRows([]);
                setReportObject(null);
                setReportMode(event.target.value);
              }}
            >
              <option value="ageing">Ageing</option>
              <option value="party-outstanding">Party-wise outstanding</option>
              <option value="invoice-outstanding">
                Invoice-wise outstanding
              </option>
              <option value="statement">Party statement</option>
              <option value="allocation-history">Allocation history</option>
              <option value="unallocated">Unallocated vouchers</option>
              <option value="reconciliation">
                Control-account reconciliation
              </option>
            </select>
            <input
              aria-label="Report as of date"
              type="date"
              className="rounded border border-line bg-canvas p-2"
              value={reportDate}
              onChange={(event) => setReportDate(event.target.value)}
            />
            <select
              aria-label="Report party"
              className="rounded border border-line bg-canvas p-2"
              value={partyId}
              onChange={(event) => setPartyId(event.target.value)}
            >
              <option value="">All parties</option>
              {parties.map((party) => (
                <option key={party.id} value={party.id}>
                  {party.name}
                </option>
              ))}
            </select>
            <select
              aria-label="Invoice status filter"
              className="rounded border border-line bg-canvas p-2"
              value={reportStatus}
              onChange={(event) => setReportStatus(event.target.value)}
            >
              <option value="">All statuses</option>
              {["posted", "partial", "paid", "overdue"].map((status) => (
                <option key={status} value={status}>
                  {status}
                </option>
              ))}
            </select>
            <Button disabled={busy} onClick={() => void loadAdvancedReport(1)}>
              Run report
            </Button>
          </div>
          {reportObject && (
            <dl className="grid gap-2 text-sm md:grid-cols-3">
              {Object.entries(reportObject)
                .filter(
                  ([key]) =>
                    !["rows", "allocations", "history", "invoice"].includes(
                      key,
                    ),
                )
                .map(([key, value]) => (
                  <div key={key} className="rounded border border-line p-2">
                    <dt className="font-medium">{key.replaceAll("_", " ")}</dt>
                    <dd>
                      {typeof value === "object"
                        ? JSON.stringify(value)
                        : String(value)}
                    </dd>
                  </div>
                ))}
            </dl>
          )}
          {reportRows.length === 0 && (
            <p className="text-sm text-muted">
              Run a report to view persisted records.
            </p>
          )}
          {reportRows.length > 0 && (
            <div className="space-y-2">
              {reportRows.map((row, index) => (
                <div
                  key={String(
                    row.id ??
                      row.invoice_id ??
                      row.invoice_number ??
                      row.voucher_id ??
                      index,
                  )}
                  className="grid gap-2 rounded border border-line p-2 text-sm md:grid-cols-4"
                >
                  {Object.entries(row).map(([key, value]) => (
                    <div key={key}>
                      <span className="font-medium">
                        {key.replaceAll("_", " ")}:{" "}
                      </span>
                      {typeof value === "object" && value !== null ? JSON.stringify(value) : String(value ?? "—")}
                    </div>
                  ))}
                  {reportMode === "unallocated" && canAllocate && Boolean(row.voucher_id) &&
                    <Button variant="secondary" onClick={() => {
                      setVoucherId(String(row.voucher_id));
                      setAllocationAmount("");
                      setAllocationKey(crypto.randomUUID());
                      document.querySelector<HTMLInputElement>('[aria-label="Posted voucher ID"]')?.focus();
                    }}>Use voucher</Button>}
                  {reportMode === "allocation-history" &&
                    canReverseAllocation &&
                    !row.reversed_at && (
                      <Button
                        variant="secondary"
                        disabled={busy}
                        onClick={() => {
                          const reason = window.prompt(
                            "Allocation reversal reason",
                          );
                          if (
                            reason?.trim() &&
                            window.confirm("Reverse this allocation?")
                          )
                            void mutate("allocations/reverse", {
                              allocation_id: row.id,
                              reason: reason.trim(),
                            }).then(saved => { if (saved) void loadAdvancedReport(reportPage); });
                        }}
                      >
                        Reverse allocation
                      </Button>
                    )}
                </div>
              ))}
            </div>
          )}
          {reportPages > 1 && (
            <div className="flex items-center gap-2">
              <Button
                variant="secondary"
                disabled={busy || reportPage <= 1}
                onClick={() => void loadAdvancedReport(reportPage - 1)}
              >
                Previous
              </Button>
              <span className="text-sm">
                Page {reportPage} of {reportPages}
              </span>
              <Button
                variant="secondary"
                disabled={busy || reportPage >= reportPages}
                onClick={() => void loadAdvancedReport(reportPage + 1)}
              >
                Next
              </Button>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
