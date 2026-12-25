import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest, apiUrl } from "@/lib/api/client";

type VoucherType = "receipt" | "payment" | "contra";
type Voucher = {
  id: string; voucher_number: string; voucher_type: VoucherType; voucher_date: string;
  counterparty: string; payment_mode: string; reference_number: string; purpose: string;
  amount: string; status: string; journal_entry: string | null;
  period: string; debit_account: string; credit_account: string;
  source_resource_type: string; source_resource_id: string | null;
  submitted_by_id: string | null; approved_by_id: string | null;
  rejection_reason: string; audit_history?: Array<{ actor: string | null; action: string; event_time: string; reason?: string }>;
};
type SourceDraft = { id: string; received_from?: string; payee_name?: string; source_bank_account_code?: string; destination_bank_account_code?: string; received_on?: string; payment_date?: string; transfer_date?: string; amount: string; narration?: string; workflow_status: string; finance_voucher_id: string | null };
type Account = { id: string; code: string; name: string; account_type: string; is_active: boolean; is_postable: boolean };
type Period = { id: string; name: string; starts_on: string; ends_on: string; status: string };
type Page<T> = { results: T[]; next?: string | null; previous?: string | null };
type Authority = { id: string; role: string; department: string | null; voucher_type: string; approval_limit: string; is_active: boolean };
const voucherTypes: VoucherType[] = ["receipt", "payment", "contra"];
function rows<T>(value: T[] | Page<T>) { return Array.isArray(value) ? value : value.results ?? []; }
function statusText(value: string) { return value.replaceAll("_", " ").toUpperCase(); }

export function FinanceVoucherWorkflowWorkspace({
  canView, canSubmit, canApprove, canReject, canPost, canConfigureAuthority,
  canReverse, canViewAuthority, canEdit, canUploadAttachment, canViewAttachment,
}: { canView: boolean; canSubmit: boolean; canApprove: boolean; canReject: boolean; canPost: boolean; canConfigureAuthority: boolean; canReverse: boolean; canViewAuthority: boolean; canEdit: boolean; canUploadAttachment: boolean; canViewAttachment: boolean }) {
  const [vouchers, setVouchers] = useState<Voucher[]>([]);
  const [drafts, setDrafts] = useState<Record<VoucherType, SourceDraft[]>>({ receipt: [], payment: [], contra: [] });
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [periods, setPeriods] = useState<Period[]>([]);
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrevious, setHasPrevious] = useState(false);
  const [selection, setSelection] = useState<{ type: VoucherType; id: string } | null>(null);
  const [periodId, setPeriodId] = useState("");
  const [debitId, setDebitId] = useState("");
  const [creditId, setCreditId] = useState("");
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState("");
  const [details, setDetails] = useState<Voucher | null>(null);
  const [authorityRoleId, setAuthorityRoleId] = useState("");
  const [authorityDepartmentId, setAuthorityDepartmentId] = useState("");
  const [authorityType, setAuthorityType] = useState("");
  const [authorityLimit, setAuthorityLimit] = useState("");
  const [authorities, setAuthorities] = useState<Authority[]>([]);
  const [reversePeriodId, setReversePeriodId] = useState("");
  const [reverseDate, setReverseDate] = useState(new Date().toISOString().slice(0, 10));
  const [reverseReason, setReverseReason] = useState("");
  const [editDraft, setEditDraft] = useState(false);
  const [attachments, setAttachments] = useState<Array<{ id: string; original_filename: string; status: string; source_resource_type: string; source_resource_id: string }>>([]);

  const load = useCallback(async () => {
    if (!canView) return;
    const q = new URLSearchParams({ page: String(page), page_size: "50" });
    if (status) q.set("status", status);
    if (search.trim()) q.set("search", search.trim());
    const responses = await Promise.all([
      apiRequest<Page<Voucher> | Voucher[]>(`/finance/vouchers/?${q.toString()}`),
      ...voucherTypes.map((type) => apiRequest<Page<SourceDraft> | SourceDraft[]>(`/finance/${type}-vouchers/?${q.toString()}`)),
    ]);
    setVouchers(rows(responses[0].data));
    setDrafts({ receipt: rows(responses[1].data), payment: rows(responses[2].data), contra: rows(responses[3].data) });
    setHasNext(Boolean(responses[0].meta.pagination?.next));
    setHasPrevious(Boolean(responses[0].meta.pagination?.previous));
    if (canViewAuthority) {
      const authorityResponse = await apiRequest<Page<Authority> | Authority[]>("/finance/voucher-approval-authorities/?page_size=100");
      setAuthorities(rows(authorityResponse.data));
    }
    if (((canSubmit || canEdit) && accounts.length === 0) || ((canSubmit || canReverse || canEdit) && periods.length === 0)) {
      const [accountResponse, periodResponse] = await Promise.allSettled([
        (canSubmit || canEdit) && accounts.length === 0
          ? apiRequest<Page<Account> | Account[]>("/finance/accounts/?page_size=100")
          : Promise.resolve({ data: [] as Account[] }),
        canSubmit || canReverse || canEdit
          ? apiRequest<Page<Period> | Period[]>("/finance/periods/?page_size=100")
          : Promise.resolve({ data: [] as Period[] }),
      ]);
      if (accountResponse.status === "fulfilled") setAccounts(rows(accountResponse.value.data).filter((a) => a.is_active && a.is_postable));
      if (periodResponse.status === "fulfilled") setPeriods(rows(periodResponse.value.data).filter((p) => p.status === "open"));
    }
  }, [accounts.length, canEdit, canReverse, canSubmit, canView, canViewAuthority, page, periods.length, search, status]);
  useEffect(() => { void load().catch(() => setMessage("Voucher workflow could not be loaded. Check Finance access.")); }, [load]);

  async function submitSpecialized(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selection) return;
    const body: Record<string, string> = { period_id: periodId };
    if (selection.type !== "contra") { body.cash_account_id = debitId; body.offset_account_id = creditId; }
    try {
      await apiRequest(`/finance/${selection.type}-vouchers/${selection.id}/submit/`, { method: "POST", body: JSON.stringify(body) });
      setSelection(null); setMessage("Voucher submitted to the approval queue."); await load();
    } catch { setMessage("Voucher submission failed. Check accounts, open period, source details and IAM access."); }
  }
  async function action(voucher: Voucher, actionName: string) {
    try {
      await apiRequest(`/finance/vouchers/${voucher.id}/${actionName}/`, { method: "POST", body: JSON.stringify(actionName === "reject" ? { reason } : {}) });
      setReason(""); setMessage(`Voucher ${actionName} recorded.`); await load();
    } catch { setMessage(`Voucher ${actionName} failed. Check approval authority, status, period and IAM permissions.`); }
  }
  async function createAuthority(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      await apiRequest("/finance/voucher-approval-authorities/", { method: "POST", body: JSON.stringify({ role: authorityRoleId, department: authorityDepartmentId || null, voucher_type: authorityType, approval_limit: authorityLimit }) });
      setMessage("Voucher approval authority configured."); setAuthorityLimit(""); setAuthorityRoleId(""); setAuthorityDepartmentId("");
      await load();
    } catch { setMessage("Authority could not be saved. Check hospital scope, role, uniqueness and configuration permission."); }
  }
  async function openDetails(voucher: Voucher) {
    try {
      const response = await apiRequest<Voucher>(`/finance/vouchers/${voucher.id}/`); setDetails(response.data); setEditDraft(false);
      const sourceType = response.data.source_resource_type || "FinanceVoucher";
      const sourceId = response.data.source_resource_id || response.data.id;
      if (canViewAttachment) {
        const files = await apiRequest<Array<{ id: string; original_filename: string; status: string; source_resource_type: string; source_resource_id: string }>>(`/finance/voucher-sources/${sourceType}/${sourceId}/attachments/`);
        setAttachments(files.data);
      } else setAttachments([]);
    }
    catch { setMessage("Voucher details could not be loaded."); }
  }
  async function updateDirectVoucher(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!details) return;
    const values = Object.fromEntries(new FormData(event.currentTarget).entries());
    try {
      await apiRequest(`/finance/vouchers/${details.id}/`, { method: "PATCH", body: JSON.stringify({ ...values, amount: String(values.amount), period_id: values.period_id }) });
      setMessage("Voucher draft updated. Submit it again for approval."); setEditDraft(false); await load(); await openDetails(details);
    } catch { setMessage("Voucher draft update failed. Check accounts, date, period and access."); }
  }
  async function uploadAttachment(sourceType: string, sourceId: string, file: File | undefined) {
    if (!file) return;
    const body = new FormData(); body.append("file", file);
    try {
      await apiRequest(`/finance/voucher-sources/${sourceType}/${sourceId}/attachments/`, { method: "POST", body });
      setMessage("Attachment uploaded to quarantine. It appears after the security scan.");
      if (details) await openDetails(details);
    } catch { setMessage("Attachment upload failed. Check file type, size, and IAM access."); }
  }
  async function reverseVoucher(voucher: Voucher) {
    try {
      await apiRequest(`/finance/vouchers/${voucher.id}/reverse/`, { method: "POST", body: JSON.stringify({ period_id: reversePeriodId, reversal_date: reverseDate, reason: reverseReason }) });
      setMessage("A reversal journal draft was created. It must pass the existing journal approval and posting controls.");
      setReverseReason(""); await load();
    } catch { setMessage("Reversal could not be created. Confirm the open period, reason and reverse permission."); }
  }

  if (!canView) return null;
  return <div className="space-y-4">
    <Card className="space-y-3">
      <h3 className="font-semibold">Unified receipt, payment and contra workflow</h3>
      <p className="text-sm text-muted">Specialized drafts keep their source identity. Submission maps them to one approval and journal lifecycle.</p>
      <div className="flex flex-wrap gap-2"><input aria-label="Search vouchers" value={search} onChange={(event) => { setSearch(event.target.value); setPage(1); }} placeholder="Search number, party, reference" className="rounded border p-2" /><select aria-label="Voucher status" value={status} onChange={(event) => { setStatus(event.target.value); setPage(1); }} className="rounded border p-2"><option value="">All statuses</option>{["draft", "submitted", "approved", "rejected", "posted", "cancelled"].map((item) => <option key={item} value={item}>{statusText(item)}</option>)}</select></div>
      {message && <p role="status" className="text-sm">{message}</p>}
      {voucherTypes.map((type) => <div key={type} className="border-t pt-3"><h4 className="font-semibold capitalize">{type} source drafts</h4>{drafts[type].length ? drafts[type].map((draft) => <div key={draft.id} className="flex flex-wrap items-center gap-2 border-t py-2 text-sm"><strong>{draft.received_from ?? draft.payee_name ?? `${draft.source_bank_account_code ?? "Source"} → ${draft.destination_bank_account_code ?? "Destination"}`}</strong><span>{draft.received_on ?? draft.payment_date ?? draft.transfer_date}</span><span>{draft.amount}</span><span>{statusText(draft.workflow_status)}</span><span className="flex-1">{draft.narration}</span>{canSubmit && ["draft", "rejected"].includes(draft.workflow_status) && <Button type="button" onClick={() => setSelection({ type, id: draft.id })}>{draft.workflow_status === "rejected" ? "Revise and resubmit" : "Submit"}</Button>}</div>) : <p className="py-2 text-sm text-muted">No source drafts.</p>}</div>)}
      {selection && <form onSubmit={submitSpecialized} className="grid gap-3 border-t pt-3 sm:grid-cols-2"><h4 className="font-semibold sm:col-span-2">Submit {selection.type} voucher</h4><label>Open period<select required value={periodId} onChange={(event) => setPeriodId(event.target.value)} className="mt-1 w-full rounded border p-2"><option value="">Select period</option>{periods.map((item) => <option key={item.id} value={item.id}>{item.name} · {item.starts_on} to {item.ends_on}</option>)}</select></label>{selection.type !== "contra" && <><label>{selection.type === "receipt" ? "Cash / bank debit account" : "Cash / bank credit account"}<select required value={debitId} onChange={(event) => setDebitId(event.target.value)} className="mt-1 w-full rounded border p-2"><option value="">Select asset account</option>{accounts.filter((a) => a.account_type === "asset").map((a) => <option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}</select></label><label>{selection.type === "receipt" ? "Offset credit account" : "Offset debit account"}<select required value={creditId} onChange={(event) => setCreditId(event.target.value)} className="mt-1 w-full rounded border p-2"><option value="">Select account</option>{accounts.map((a) => <option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}</select></label></>}<Button type="submit">Submit for approval</Button><Button type="button" onClick={() => setSelection(null)}>Cancel</Button></form>}
    </Card>
    <Card className="space-y-3"><h3 className="font-semibold">Approval queue and posted vouchers</h3>{vouchers.map((voucher) => <div key={voucher.id} className="space-y-2 border-t py-3 text-sm"><div className="flex flex-wrap items-center gap-2"><strong>{voucher.voucher_number}</strong><span className="capitalize">{voucher.voucher_type}</span><span>{voucher.voucher_date}</span><span>{voucher.counterparty}</span><span>{voucher.amount}</span><span>{statusText(voucher.status)}</span><span className="flex-1">{voucher.purpose}</span><Button type="button" onClick={() => void openDetails(voucher)}>Details / history</Button></div>{voucher.status === "submitted" && canApprove && <Button type="button" onClick={() => void action(voucher, "approve")}>Approve</Button>}{voucher.status === "submitted" && canReject && <><input aria-label={`Rejection reason ${voucher.voucher_number}`} value={reason} onChange={(event) => setReason(event.target.value)} placeholder="Rejection reason" className="rounded border p-2" /><Button type="button" disabled={!reason.trim()} onClick={() => void action(voucher, "reject")}>Reject</Button></>}{voucher.status === "approved" && canPost && <Button type="button" onClick={() => void action(voucher, "post")}>Post to journal</Button>}{voucher.journal_entry && <span>Journal: {voucher.journal_entry}</span>}</div>)}{vouchers.length === 0 && <p className="text-sm text-muted">No generic vouchers match these filters.</p>}<div className="flex gap-2"><Button type="button" disabled={!hasPrevious} onClick={() => setPage((value) => value - 1)}>Previous</Button><span>Page {page}</span><Button type="button" disabled={!hasNext} onClick={() => setPage((value) => value + 1)}>Next</Button></div></Card>
    {details && <Card className="space-y-2"><div className="flex items-center justify-between"><h3 className="font-semibold">Voucher details · {details.voucher_number}</h3><Button type="button" onClick={() => setDetails(null)}>Close</Button></div><p>{details.purpose} · {details.amount} · {details.status}</p><p>Original source: {details.source_resource_type || "Direct Finance voucher"} {details.source_resource_id ?? ""}</p>{canEdit && !details.source_resource_type && ["draft", "rejected"].includes(details.status) && <Button type="button" onClick={() => setEditDraft((value) => !value)}>{editDraft ? "Close editor" : "Edit and resubmit"}</Button>}{canSubmit && !details.source_resource_type && ["draft", "rejected"].includes(details.status) && <Button type="button" onClick={() => void action(details, "submit")}>Submit for approval</Button>}{editDraft && <form onSubmit={updateDirectVoucher} className="grid gap-2 border-t pt-3 sm:grid-cols-2"><label>Voucher number<input name="voucher_number" required defaultValue={details.voucher_number} className="mt-1 w-full rounded border p-2" /></label><label>Type<select name="voucher_type" defaultValue={details.voucher_type} className="mt-1 w-full rounded border p-2">{voucherTypes.map((item) => <option key={item} value={item}>{item}</option>)}</select></label><label>Date<input name="voucher_date" type="date" required defaultValue={details.voucher_date} className="mt-1 w-full rounded border p-2" /></label><label>Period<select name="period_id" required defaultValue={details.period} className="mt-1 w-full rounded border p-2">{periods.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label>Counterparty<input name="counterparty" defaultValue={details.counterparty} className="mt-1 w-full rounded border p-2" /></label><label>Payment mode<input name="payment_mode" defaultValue={details.payment_mode} className="mt-1 w-full rounded border p-2" /></label><label>Reference<input name="reference_number" defaultValue={details.reference_number} className="mt-1 w-full rounded border p-2" /></label><label>Amount<input name="amount" type="number" min="0.01" step="0.01" required defaultValue={details.amount} className="mt-1 w-full rounded border p-2" /></label><label>Purpose<input name="purpose" required defaultValue={details.purpose} className="mt-1 w-full rounded border p-2" /></label>{([ ["debit_account_id", details.debit_account], ["credit_account_id", details.credit_account] ] as const).map(([name, selected]) => <label key={name}>{name === "debit_account_id" ? "Debit account" : "Credit account"}<select name={name} required defaultValue={selected} className="mt-1 w-full rounded border p-2">{accounts.map((account) => <option key={account.id} value={account.id}>{account.code} · {account.name}</option>)}</select></label>)}<Button type="submit">Save draft changes</Button></form>}{canUploadAttachment && <label className="block border-t pt-3 text-sm">Add supporting document<input type="file" accept=".pdf,.png,.jpg,.jpeg,.docx" onChange={(event) => void uploadAttachment(details.source_resource_type || "FinanceVoucher", details.source_resource_id || details.id, event.target.files?.[0])} className="mt-1 block" /></label>}<h4 className="font-semibold">Supporting documents</h4>{attachments.map((attachment) => <div key={attachment.id} className="border-t py-2 text-sm">{attachment.original_filename} · {statusText(attachment.status)}{attachment.status === "safe" && canViewAttachment && <a className="ml-2 underline" href={apiUrl(`/finance/voucher-attachments/${attachment.id}/download/`)}>Download</a>}</div>)}<h4 className="font-semibold">Status history</h4>{(details.audit_history ?? []).map((entry, index) => <p key={`${entry.action}-${index}`} className="border-t py-2 text-sm">{entry.event_time} · {entry.actor ?? "System"} · {entry.action} {entry.reason ?? ""}</p>)}{canReverse && details.status === "posted" && <form onSubmit={(event) => { event.preventDefault(); void reverseVoucher(details); }} className="grid gap-2 border-t pt-3 sm:grid-cols-2"><h4 className="font-semibold sm:col-span-2">Create reversal journal draft</h4><label>Open period<select required value={reversePeriodId} onChange={(event) => setReversePeriodId(event.target.value)} className="mt-1 w-full rounded border p-2"><option value="">Select period</option>{periods.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label>Reversal date<input type="date" required value={reverseDate} onChange={(event) => setReverseDate(event.target.value)} className="mt-1 w-full rounded border p-2" /></label><label>Reason<input required maxLength={500} value={reverseReason} onChange={(event) => setReverseReason(event.target.value)} className="mt-1 w-full rounded border p-2" /></label><Button type="submit">Create reversal draft</Button></form>}</Card>}
    {(canConfigureAuthority || canViewAuthority) && <Card className="space-y-3"><h3 className="font-semibold">Voucher approval authorities</h3>{canViewAuthority && authorities.map((item) => <div key={item.id} className="flex flex-wrap items-center gap-2 border-t py-2 text-sm"><span className="flex-1">Role {item.role} · {item.department ? `Department ${item.department}` : "Hospital-wide"} · {item.voucher_type || "All voucher types"}</span>{canConfigureAuthority ? <><input aria-label={`Limit ${item.id}`} defaultValue={item.approval_limit} type="number" min="0.01" step="0.01" className="rounded border p-2" onBlur={(event) => { const value = event.target.value; if (value !== item.approval_limit) void apiRequest(`/finance/voucher-approval-authorities/${item.id}/`, { method: "PATCH", body: JSON.stringify({ approval_limit: value }) }).then(() => load()).catch(() => setMessage("Authority limit update failed.")); }} /><Button type="button" onClick={() => void apiRequest(`/finance/voucher-approval-authorities/${item.id}/`, { method: "PATCH", body: JSON.stringify({ is_active: !item.is_active }) }).then(() => load()).catch(() => setMessage("Authority status update failed."))}>{item.is_active ? "Deactivate" : "Activate"}</Button></> : <span>{item.approval_limit} · {item.is_active ? "Active" : "Inactive"}</span>}</div>)}{canConfigureAuthority && <><p className="text-sm text-muted">An explicit positive limit is required. This does not grant IAM permissions.</p><form onSubmit={createAuthority} className="grid gap-3 sm:grid-cols-2"><label>IAM role ID<input required value={authorityRoleId} onChange={(event) => setAuthorityRoleId(event.target.value)} className="mt-1 w-full rounded border p-2" /></label><label>Department ID (optional)<input value={authorityDepartmentId} onChange={(event) => setAuthorityDepartmentId(event.target.value)} className="mt-1 w-full rounded border p-2" /></label><label>Voucher type<select value={authorityType} onChange={(event) => setAuthorityType(event.target.value)} className="mt-1 w-full rounded border p-2"><option value="">All types</option>{voucherTypes.map((item) => <option key={item} value={item}>{item}</option>)}</select></label><label>Approval limit<input required type="number" min="0.01" step="0.01" value={authorityLimit} onChange={(event) => setAuthorityLimit(event.target.value)} className="mt-1 w-full rounded border p-2" /></label><Button type="submit">Save authority</Button></form></>}</Card>}
  </div>;
}
