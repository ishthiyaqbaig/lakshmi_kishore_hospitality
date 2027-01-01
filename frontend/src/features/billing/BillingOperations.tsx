import { createDraftBillingInvoice } from "./api";
import { useState } from "react";
import { apiRequest } from "@/lib/api/client";
import { extractApiErrorMessage } from "@/features/administration/api";
import { Button } from "@/components/ui/button";

type Source = { reference: string; kind: string; source_id: string; service: string; quantity: string };
type Entry = {
  id: string; reference: string; kind: string; receipt: string; amount: string;
  finance_receipt?: string | null; handoff: string | null; original: string | null; decision: string; reason: string; decision_reason: string; can_review: boolean;
};
type Register = {
  payable_after_advances: string; unused_after_allocation: string;
  register: Record<string, {received: string; refunded: string; reserved: string; allocated: string; available: string; reconciled: boolean}>;
  actions: string[]; receipts: Record<string, string>; entries: Entry[] };
type Refresh = { refresh: () => Promise<void> };
const field = "rounded border bg-canvas p-2 text-ink w-full";
const clinical = "/billing/clinical-sources/";

export function ClinicalImport({ refresh }: Refresh) {
  const [sources, setSources] = useState<Source[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  async function run(reference?: string) {
    setBusy(true);
    try {
      if (reference === "sync") {
        const {data} = await apiRequest<{processed: {data?: {accepted:boolean}}[]; remaining:number}>(clinical,
          {method: "POST", body: JSON.stringify({synchronize:true})});
        const rejected = data.processed.filter(item => !item.data?.accepted).length;
        setMessage("Accepted " + (data.processed.length - rejected) + " / Review " + rejected + " / Remaining " + data.remaining);
        setSources([]);
        await refresh();
      } else if (reference) {
        const { data } = await apiRequest<{accepted: boolean; reason?: string}>(clinical, {
          method: "POST", body: JSON.stringify({ reference }),
        });
        setMessage(data.accepted ? "Charge available in Billing." : "Review rejected event " + data.reason);
        await refresh();
      } else {
        const { data } = await apiRequest<Source[]>(clinical);
        setSources(data);
        setMessage(data.length ? "Select a completed service or closed occupancy." : "No approved sources available.");
      }
    } catch (error) { setMessage(extractApiErrorMessage(error)); }
    finally { setBusy(false); }
  }
  return <section className="space-y-2 rounded border p-3">
    <Button type="button" disabled={busy} onClick={() => void run()}>Load bed and nursing charges</Button>
    <Button type="button" disabled={busy} onClick={() => void run("sync")}>Import up to 50 eligible clinical charges</Button>
    <p role="status">{message}</p>
    {sources.map(source => <div key={source.reference} className="flex flex-wrap items-center gap-3">
      <span>{source.kind} / {source.reference} / {source.service} x {source.quantity}</span>
      <span className="break-all text-xs">{source.source_id}</span>
      <Button type="button" disabled={busy} onClick={() => void run(source.reference)}>Import charge</Button>
    </div>)}
  </section>;
}

export function BalanceRegister({ invoiceId, refresh }: Refresh & { invoiceId: string }) {
  const path = "/billing/invoices/" + invoiceId + "/entries/";
  const [data, setData] = useState<Register>();
  const [kind, setKind] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  async function run(body?: object, id?: string) {
    setBusy(true);
    setMessage("");
    try {
      if (body) {
        await apiRequest(id ? path + id + "/decision/" : path, { method: "POST", body: JSON.stringify(body) });
        setMessage(id ? "Decision recorded." : "Submitted for independent review.");
        setKind("");
        await refresh();
      }
      setData((await apiRequest<Register>(path)).data);
    } catch (error) { setMessage(extractApiErrorMessage(error)); }
    finally { setBusy(false); }
  }
  const reversible = data?.entries.filter(e => e.kind !== "reversal" && e.decision === "approved"
    && !data.entries.some(r => r.original === e.id && r.decision !== "rejected"));
  const options = ["advance", "credit", "debit", "reversal"].filter(k => data?.actions.includes("submit_" + k));
  return <section className="space-y-3 rounded border p-3 text-sm">
    <Button type="button" disabled={busy} onClick={() => void run()}>Advances and credit/debit notes</Button>
    <p role="status">{message}</p>
    {data?.actions.includes("submit_advance") && <p>After applying eligible advances to this invoice, payable {data.payable_after_advances} / Unused advance {data.unused_after_allocation}. Refunds require separate approval.</p>}
    {data && Object.entries(data.register ?? {}).map(([ref, row]) => (
      <div key={ref} className="rounded border p-2">
        <strong>Advance receipt {ref}</strong>
        <p>Received {row.received} / Allocated {row.allocated} / Refunded {row.refunded} / Awaiting payout {row.reserved} / Available {row.available}</p>
        {!row.reconciled && <p role="alert">Reconcile receipt and refund amounts before allocation.</p>}
      </div>
    ))}
    {data && !data.entries.length && <p>No entries recorded.</p>}
    {data?.entries.map(entry => <article className="space-y-2 border-t pt-2" key={entry.id}>
      <strong>{entry.reference} / {entry.kind} / {entry.amount} / {entry.decision}</strong>
      {entry.decision === "approved" && <a className="block underline" href={(import.meta.env.VITE_API_BASE_URL || "/api/v1") + path + entry.id + "/pdf/"}>Download note PDF</a>}
      {entry.handoff && <p>Finance delivery / {entry.handoff} · Receipt / {entry.finance_receipt ?? "pending"}</p>}
      <p>{entry.receipt} {entry.reason} {entry.decision_reason}</p>
      {entry.original && <p>Reverses {data.entries.find(row => row.id === entry.original)?.reference}</p>}
      {entry.can_review && <form className="flex flex-wrap gap-2" onSubmit={event => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        void run({ decision: form.get("decision"), reason: form.get("reason") }, entry.id);
      }}>
        <select aria-label="Decision" className={field} name="decision" required defaultValue="">
          <option value="">Choose decision</option><option value="approved">Approve</option><option value="rejected">Reject</option>
        </select>
        <input className={field} aria-label="Review reason" placeholder="Review reason" name="reason" required maxLength={300}/>
        <Button disabled={busy} type="submit">Record decision</Button>
      </form>}
    </article>)}
    {data && !options.length && <p>Submission requires an active hospital authorization.</p>}
    {data && options.length > 0 && <form className="grid gap-2 sm:grid-cols-2" onSubmit={event => {
      event.preventDefault();
      const body = new FormData(event.currentTarget);
      if (kind === "advance" && !body.get("amount")) body.delete("amount");
      void run(Object.fromEntries(body));
    }}>
      <select className={field} aria-label="Entry type" name="kind" value={kind} required onChange={e => setKind(e.target.value)}>
        <option value="">Select entry type</option>
        {options.map(k => <option key={k} value={k}>{k}</option>)}
      </select>
      {kind && <>
        <input key={kind} className={field} name="reference" aria-label="Document reference" required maxLength={120} placeholder="Unique document reference"/>
        {kind === "advance" && <select className={field} name="receipt" aria-label="Advance receipt" required defaultValue="">
          <option value="">Select confirmed receipt</option>
          {Object.entries(data.receipts).map(([ref, amount]) => <option key={ref} value={ref}>{ref} / available {amount}</option>)}
        </select>}
        {kind === "reversal" ? <select className={field} name="original" aria-label="Original entry" required defaultValue="">
          <option value="">Choose entry for full reversal</option>
          {reversible?.map(row => <option key={row.id} value={row.id}>{row.reference} / {row.amount}</option>)}
        </select> : <input className={field} type="number" name="amount" aria-label="Amount" placeholder={kind === "advance" ? "Blank applies available funds up to balance" : "Amount"} min="0.01" step="0.01" required={kind !== "advance"}/>}
        <input className={field} name="reason" aria-label="Reason" required maxLength={300} placeholder="Reason"/>
        <Button type="submit" disabled={busy}>Submit for review</Button>
      </>}
    </form>}
  </section>;
}

type ReviewList = {
  kinds: string[];
  receipts: Record<string, string>;
  rows: (Entry & { dispatch?: {state:string; attempts:number; issue:string}; cash_due?: boolean; method?:string; details: { journal?:string; category?: string; evidence?: string; charge?: string; receipt?: string } })[];
};

export function InvoiceReviews({ invoice, refresh }: Refresh & { invoice: import("./api").BillingInvoice }) {
  const [list, setList] = useState<ReviewList>();
  const [kind, setKind] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const path = "/billing/invoices/" + invoice.id + "/reviews/";
  async function update(body?: FormData, id?: string) {
    setBusy(true);
    setMessage("");
    try {
      if (body) {
        await apiRequest(id ? path + id + "/decision/" : path, {
          method: "POST", body: JSON.stringify(Object.fromEntries(body)),
        });
        setMessage(id ? "Decision recorded." : "Submitted for independent review.");
        setKind("");
        await refresh();
      }
      setList((await apiRequest<ReviewList>(path)).data);
    } catch (error) { setMessage(extractApiErrorMessage(error)); }
    finally { setBusy(false); }
  }
  return <section className="space-y-3 rounded border p-3 text-sm">
    {invoice.status === "draft" && invoice.admission_id && <Button type="button" disabled={busy} onClick={async () => {
      setBusy(true);
      try {
        const {data} = await apiRequest<{posted:string[]; more:boolean}>("/billing/invoices/" + invoice.id + "/daily-beds/", {
          method:"POST", body:"{}",
        });
        setMessage("Daily bed charges queued for import " + data.posted.length + (data.more ? ". More days remain." : ""));
        await refresh();
      } catch (err) {setMessage(extractApiErrorMessage(err));}
      finally {setBusy(false);}
    }}>Generate approved full-day bed charges</Button>}
    <Button type="button" disabled={busy} onClick={() => void update()}>Cancellation, concessions and advance refunds</Button>
    <p role="status">{message}</p>
    {list && !list.rows.length && <p>No reviews recorded.</p>}
    {list?.rows.map(row => <article key={row.id} className="space-y-2 border-t py-2">
      <strong>{row.kind.replaceAll("_", " ")} / {row.reference} / {row.amount} / {row.decision}</strong>
      {row.details.category && <p>{row.details.category} / Evidence {row.details.evidence}</p>}
      <p>{row.details.receipt ?? invoice.items?.find(it => it.charge_request_id === row.details.charge)?.description} {row.reason}</p>
      <p>{row.decision_reason}</p>
      {row.dispatch && <p>Provider request {row.dispatch.state} / Attempts {row.dispatch.attempts} / {row.dispatch.issue}</p>}
      {row.cash_due && row.dispatch?.state === "dead" && <Button type="button" disabled={busy} onClick={async () => {
        setBusy(true);
        try {
          await apiRequest("/payments/advances/" + invoice.id + "/payout/", {
            method:"POST", body:JSON.stringify({reference:row.reference,retry:true}),
          });
          await update();
          setMessage("Provider retry queued with the original transaction key.");
        } catch (err) {setMessage(extractApiErrorMessage(err));}
        finally {setBusy(false);}
      }}>Requeue failed provider request</Button>}
      {row.cash_due && <p>Reserved / {row.method} / awaiting payout record. Provider confirmation does not initiate a transfer.</p>}
      {row.details.journal && <p className="break-all">Finance journal {row.details.journal}. Cancellation takes effect only after the approved reversal posts.</p>}
      {row.cash_due && <Button type="button" disabled={busy} onClick={async () => {
        setBusy(true);
        try {
          await apiRequest("/payments/advances/" + invoice.id + "/payout/", {
            method:"POST", body:JSON.stringify({reference:row.reference}),
          });
          await update();
          setMessage("Payout recorded.");
        } catch (err) {setMessage(extractApiErrorMessage(err));}
        finally {setBusy(false);}
      }}>{row.method === "cash" ? "Record approved cash payout" : "Retry provider confirmation"} {row.amount}</Button>}
      {row.can_review && <form className="grid gap-2" onSubmit={e => {
        e.preventDefault();
        void update(new FormData(e.currentTarget), row.id);
      }}>
        <select className={field} name="decision" aria-label="Review decision" required defaultValue="">
          <option value="">Select decision</option><option value="approved">Approve</option><option value="rejected">Reject</option>
        </select>
        <input name="reason" className={field} aria-label="Decision reason" placeholder="Decision reason" required maxLength={300}/>
        <Button disabled={busy} type="submit">Record review</Button>
      </form>}
    </article>)}
    {list && list.kinds.length === 0 && <p>No submission authority for this invoice.</p>}
    {list && list.kinds.length > 0 && <form className="grid gap-2" onSubmit={e => {
      e.preventDefault();
      void update(new FormData(e.currentTarget));
    }}>
      <select name="kind" className={field} aria-label="Review type" value={kind} onChange={e => setKind(e.target.value)} required>
        <option value="">Select request</option>
        {list.kinds.map(k => <option key={k} value={k}>{k === "cancel" ? "Cancel finalized invoice" : k === "concession" ? "Line concession" : "Request cash refund or register external refund"}</option>)}
      </select>
      {kind && <div className="grid gap-2" key={kind}>
        {kind === "cancel" && <p>Approval cancels the full invoice and releases eligible charges for rebilling. The original document stays in history.</p>}
        {kind === "advance_refund" && <>
          <p>For counter receipts enter a new refund reference. For external receipts enter a completed Payments refund reference.</p>
          <select className={field} aria-label="Confirmed receipt" defaultValue="" required name="receipt">
            <option value="">Choose receipt</option>
            {Object.keys(list.receipts).map(r => <option key={r}>{r}</option>)}
          </select>
        </>}
        {kind === "concession" && <>
          <select className={field} required name="category" aria-label="Concession category" defaultValue="">
            <option value="">Choose concession category</option>
            {["staff","hardship","management","insurance","government"].map(k => <option key={k}>{k}</option>)}
          </select>
          <input className={field} name="evidence" required maxLength={120} aria-label="Evidence reference" placeholder="Authorized evidence reference"/>
        </>}
        {kind === "concession" && <select className={field} aria-label="Service line" defaultValue="" required name="charge">
          <option value="">Choose service</option>
          {invoice.items?.filter(it => it.charge_request_id && it.is_active !== false).map(it =>
            <option key={it.id} value={it.charge_request_id!}>{it.line_number} / {it.description} / {it.net_amount}</option>)}
        </select>}
        {kind !== "cancel" && <input className={field} type="number" min="0.01" step="0.01" required name="amount" aria-label="Requested amount" placeholder="Amount"/>}
        <input className={field} name="reference" required maxLength={120} aria-label="Request reference" placeholder="Unique reference"/>
        <input className={field} name="reason" required maxLength={300} aria-label="Request reason" placeholder="Reason"/>
        <Button type="submit" disabled={busy}>Request review</Button>
      </div>}
    </form>}
  </section>;
}

type Release = {
  id: string; reference: string; state: string; kind: string; reason: string; review: boolean;
  terms: {code?: string; scope?: string; eligibility?: string; exclusions?: string; extras?: string; cancellation?: string; refunds?: string; name?: string; version?: string; payer?: string; price?: string; amount?: string;
    package?: string; currency: string; start?: string; end?: string; invoice_type?: string;
    services?: {service: string; quantity: string; price: string}[]};
};

export function ReleasesPanel({invoice, refresh}: Refresh & {invoice: import("./api").BillingInvoice}) {
  const [data, setData] = useState<{actions: string[]; active?: string[]; cash?: Record<string,string>; rows: Release[]}>();
  const [kind, choose] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const path = "/billing/invoices/" + invoice.id + "/releases/";
  async function run(body?: object, id?: string) {
    setBusy(true);
    setMessage("");
    try {
      if (body) {
        await apiRequest(id ? path + id + "/decision/" : path, {method: "POST", body: JSON.stringify(body)});
        choose("");
        setMessage(id ? "Decision recorded." : "Submitted for independent review.");
        await refresh();
      }
      setData((await apiRequest<{actions: string[]; active?: string[]; cash?: Record<string,string>; rows: Release[]}>(path)).data);
    } catch (e) {setMessage(extractApiErrorMessage(e));}
    finally {setBusy(false);}
  }
  const lines = invoice.items?.filter(it => it.is_active !== false) ?? [];
  const kinds = ["receipt", "package", "enrollment", "withdrawal"].filter(k => data?.actions.includes("submit_" + k)
    && (k !== "enrollment" || (invoice.status === "draft" && !data?.active?.length))
    && (k !== "withdrawal" || (invoice.status === "draft" && Boolean(data?.active?.length))));
  return <section className="space-y-3 rounded border p-3 text-sm">
    {["draft","final","part_paid"].includes(invoice.status) && <form className="grid gap-2" onSubmit={async e => {
      e.preventDefault();
      const form = e.currentTarget;
      setBusy(true);
      try {
        const result = await apiRequest<{reference:string}>("/payments/advances/" + invoice.id + "/", {
          method:"POST", body:JSON.stringify(Object.fromEntries(new FormData(form))),
        });
        setMessage("Advance recorded. Use " + result.data.reference + " below to issue the receipt for independent review.");
        form.reset();
      } catch (err) {setMessage(extractApiErrorMessage(err));}
      finally {setBusy(false);}
    }}>
      <strong>Advance at active counter</strong>
      <select name="method" required className={field} aria-label="Advance payment method" defaultValue="">
        <option value="">Select method</option>
        {["cash","upi","card","bank_transfer","cheque"].map(m => <option value={m} key={m}>{m.replace("_"," ")}</option>)}
      </select>
      <p>For non-cash advances use the confirmed provider reference. Retry with the same reference if confirmation is pending.</p>
      <input className={field} name="reference" required maxLength={120} placeholder="Unique collection reference" aria-label="Collection reference"/>
      <input className={field} name="amount" type="number" min="0.01" step="0.01" required placeholder="Amount received" aria-label="Advance cash received"/>
      <Button type="submit" disabled={busy}>Record confirmed advance</Button>
    </form>}
    <Button type="button" disabled={busy} onClick={() => void run()}>Advance receipts and packages</Button>
    <p role="status">{message}</p>
    {Object.entries(data?.cash ?? {}).map(([key,amount]) => <p key={key}>Advance awaiting receipt review {key} / {amount}</p>)}
    {data?.rows.map(row => <article key={row.id} className="space-y-1 border-t py-2">
      <strong>{row.kind} / {row.reference} / {row.state}</strong>
      <p>{row.terms.name} {row.terms.version} {row.terms.package} {row.terms.invoice_type} {row.terms.payer} {row.terms.start} {row.terms.end} {row.terms.currency} {row.terms.price ?? row.terms.amount}</p>
      {row.kind === "package" && <p>{row.terms.code} / {row.terms.scope} / Eligibility {row.terms.eligibility} / Excluded {row.terms.exclusions} / Extras {row.terms.extras} / Cancellation {row.terms.cancellation} / Refunds {row.terms.refunds}</p>}
      {row.terms.services?.map(part => <p key={part.service}>{part.service} × {part.quantity} / {part.price}</p>)}
      <p>{row.reason}</p>
      {row.kind === "receipt" && row.state === "approved" && <a className="underline" href={(import.meta.env.VITE_API_BASE_URL || "/api/v1") + path + row.id + "/pdf/"}>Download advance receipt</a>}
      {row.review && <form className="grid gap-2" onSubmit={e => {
        e.preventDefault(); void run(Object.fromEntries(new FormData(e.currentTarget)), row.id);
      }}>
        <select className={field} aria-label="Release decision" name="decision" required defaultValue="">
          <option value="">Choose decision</option><option value="approved">Approve</option><option value="rejected">Reject</option>
        </select>
        <input className={field} name="reason" required maxLength={300} placeholder="Review reason" aria-label="Release reason"/>
        <Button type="submit" disabled={busy}>Save review</Button>
      </form>}
    </article>)}
    {data && !kinds.length && <p>No submission authority for this invoice.</p>}
    {kinds.length > 0 && <form className="grid gap-2" onSubmit={e => {
      e.preventDefault();
      const form = new FormData(e.currentTarget);
      const services = lines.filter(line => form.has("include-" + line.id)).map(line => ({
        service: line.service_code, quantity: line.quantity, price: form.get("price-" + line.id),
      }));
      void run({...Object.fromEntries(form), services});
    }}>
      <select className={field} aria-label="Request" name="kind" required value={kind} onChange={e => choose(e.target.value)}>
        <option value="">Select operation</option>
        {kinds.map(k => <option key={k} value={k}>{k === "receipt" ? "Issue confirmed advance receipt" : k === "package" ? "Define package from invoice lines" : k === "withdrawal" ? "Withdraw package for correction" : "Apply approved package"}</option>)}
      </select>
      {kind && <div key={kind} className="grid gap-2">
        <label>{kind === "receipt" ? "Confirmed payment reference" : kind === "package" ? "Unique package version reference" : kind === "withdrawal" ? "Withdrawal reference" : "Patient eligibility reference"}
          <input name="reference" className={field} required maxLength={120}/></label>
        {kind === "package" && <>
          <p>Applies to {invoice.invoice_type} invoices in {invoice.currency}. Select included services and their allocated prices. Enter excluded service codes separated by commas, or a dash for none. Record eligibility, extra charge and refund conditions.</p>
          {["code","name","version","scope","eligibility","exclusions","extras","cancellation","refunds","payer","start","end","price"].map(k => <label key={k}>{k}
            <input className={field} name={k} type={["start","end"].includes(k) ? "date" : k === "price" ? "number" : "text"} step="0.01" min="0" required/></label>)}
          {lines.map(line => <div key={line.id}>
            <label><input type="checkbox" name={"include-" + line.id}/> {line.service_code} × {line.quantity}</label>
            <input className={field} name={"price-" + line.id} aria-label={"Allocated price " + line.service_code} type="number" min="0" step="0.01"/>
          </div>)}
        </>}
        {kind === "withdrawal" && <>
          <select className={field} name="selection" required aria-label="Current enrollment">
            {data?.active?.map(ref => <option key={ref}>{ref}</option>)}
          </select>
          <input className={field} name="reason" placeholder="Reason for withdrawal" aria-label="Reason for withdrawal" required/>
          <p>After independent approval, submit a replacement enrollment if needed. Refunds require separate review.</p>
        </>}
        {kind === "enrollment" && <select className={field} name="package" required aria-label="Approved package" defaultValue="">
          <option value="">Select approved package</option>
          {data?.rows.filter(r => r.kind === "package" && r.state === "approved").map(r =>
            <option key={r.id} value={r.reference}>{r.terms.name} / {r.terms.version} / {r.reference}</option>)}
        </select>}
        <Button type="submit" disabled={busy}>Submit for review</Button>
      </div>}
    </form>}
  </section>;
}

export function TaxReview() {
  type Result = {more: boolean; rows: {id:string; revised:string|null; number: string; date: string; issue: string; tax: string;
    withheld?: string; reverse?: string}[]};
  const [result, setResult] = useState<Result>();
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function load(period: string, start: number) {
    setBusy(true);
    setError("");
    try {
      const res = await apiRequest<Result>("/billing/tax-review/?" + period + "&offset=" + start);
      setResult(res.data); setQuery(period); setOffset(start);
    } catch (e) {setResult(undefined); setError(extractApiErrorMessage(e));}
    finally {setBusy(false);}
  }
  return <details className="rounded border p-3 text-sm">
    <summary>Tax exceptions and invoice reconciliation</summary>
    <form className="my-2 flex flex-wrap gap-2" onSubmit={e => {
      e.preventDefault();
      const data = new FormData(e.currentTarget);
      void load("start=" + data.get("start") + "&end=" + data.get("end"), 0);
    }}>
      <label>From <input type="date" required name="start"/></label>
      <label>Through <input type="date" required name="end"/></label>
      <Button type="submit" disabled={busy}>Review period</Button>
    </form>
    {error && <p role="alert">{error}</p>}
    {result && !result.rows.length && <p>No invoices for the selected period.</p>}
    {result?.rows.map(row => <p className="border-t py-2" key={row.number}>
      {row.number} / {row.date} / Tax {row.tax} / Withholding {row.withheld ?? "Unavailable"} /
      Reverse charge {row.reverse ?? "Unavailable"} / After notes {row.revised ?? "Under review"} / {row.issue || "Source totals match"} / Invoice {row.id}
    </p>)}
    {result && offset > 0 && <Button disabled={busy} type="button" onClick={() => void load(query, offset - 25)}>Previous</Button>}
    {result?.more && <Button disabled={busy} type="button" onClick={() => void load(query, offset + 25)}>Next</Button>}
  </details>;
}


type Session = {
  id: string; counter: string; currency: string; opening: string; reason: string; opened: string;
  expected: Record<string,string>; variance: Record<string,string>; actual: Record<string,string>;
};
type Day = {
  advance_collected:string; advance_paid_out:string; journal_exceptions:string[];
  currency: string; billed: string; posted: string; difference: string; exceptions: string[];
  reversals: string; reversals_unconfirmed: number;
  receipts: string; refunds: string; receipts_unconfirmed: number; refunds_unconfirmed: number;
};

export function CashDesk() {
  const [desk, setDesk] = useState<{current: Session | null; pending: Session[]}>();
  const [day, setDay] = useState<Day[]>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const path = "/payments/counters/";
  async function load(body?: FormData) {
    setBusy(true);
    setMessage("");
    try {
      if (body?.has("date")) {
        setDay(undefined);
        setDay((await apiRequest<Day[]>("/billing/daybook/?date=" + body.get("date"))).data);
        return;
      }
      if (body) {
        await apiRequest(path, {method:"POST", body: JSON.stringify(Object.fromEntries(body))});
        setMessage("Counter updated.");
        setDesk(undefined);
      }
      setDesk((await apiRequest<{current: Session | null; pending: Session[]}>(path)).data);
    } catch (error) { setMessage(extractApiErrorMessage(error)); }
    finally { setBusy(false); }
  }
  const current = desk?.current;
  return <section className="space-y-3 rounded border p-3 text-sm">
    <Button type="button" disabled={busy} onClick={() => void load()}>Cash counter and variance reviews</Button>
    <p role="status">{message}</p>
    {desk && <form className="grid gap-2 sm:grid-cols-2" key={current?.id ?? "new"} onSubmit={e => {
      e.preventDefault(); void load(new FormData(e.currentTarget));
    }}>
      <input type="hidden" name="action" value={current ? "close" : "open"}/>
      {current ? <>
        <input type="hidden" name="id" value={current.id}/>
        <strong className="col-span-full">{current.counter} / Opening cash {current.currency} {current.opening}</strong>
        {Object.entries(current.expected).map(([method, amount]) => <label key={method}>
          {method} expected {amount}
          <input className={field} name={method} type="number" min={method === "cash" ? "0" : undefined} step="0.01" required placeholder="Actual balance"/>
        </label>)}
        <input className={field} name="reason" maxLength={300} aria-label="Variance reason" placeholder="Reason required for differences"/>
      </> : <>
        <input className={field} required name="counter" maxLength={64} aria-label="Assigned counter" placeholder="Assigned counter"/>
        <input className={field} required name="opening" type="number" min="0" step="0.01" aria-label="Opening cash" placeholder="Opening cash"/>
      </>}
      <Button disabled={busy} type="submit">{current ? "Close counter" : "Open counter"}</Button>
    </form>}
    {desk?.pending.map(row => <form key={row.id} className="space-y-2 border-t py-2" onSubmit={e => {
      e.preventDefault(); void load(new FormData(e.currentTarget));
    }}>
      <input type="hidden" name="id" value={row.id}/><input type="hidden" name="action" value="review"/>
      <strong>{row.counter} / {row.currency} / {row.opened}</strong>
      {Object.entries(row.variance).map(([k,v]) => <p key={k}>{k} expected {row.expected[k]}, actual {row.actual[k]}, difference {v}</p>)}
      <p>{row.reason}</p>
      {Object.entries(row.expected).filter(([k]) => !(k in row.actual)).map(([k,v]) =>
        <p key={k}>{k} expected {v}, actual count unavailable</p>)}
      <input className={field} required name="reason" maxLength={300} aria-label="Independent review" placeholder="Independent review findings"/>
      <Button disabled={busy || Object.entries(row.expected).some(([k,v]) =>
        !(k in row.actual) && Number(v) !== 0)} type="submit">Record variance review</Button>
    </form>)}
    <form className="flex flex-wrap gap-2" onSubmit={e => {
      e.preventDefault(); void load(new FormData(e.currentTarget));
    }}>
      <input className={field} name="date" type="date" required aria-label="Reconciliation date" onChange={() => setDay(undefined)}/>
      <Button disabled={busy} type="submit">Reconcile daily activity</Button>
    </form>
    {day?.length === 0 && <p>No activity on this date.</p>}
    {day?.map(row => <article key={row.currency}>
      <strong>{row.currency} / Finalized invoices excluding cancellations {row.billed} / Posted AR {row.posted} / Difference {row.difference}</strong>
      <p>Receipts {row.receipts} ({row.receipts_unconfirmed} unacknowledged) / Refunds {row.refunds} ({row.refunds_unconfirmed} unacknowledged)</p>
      <p>Reversed receipts {row.reversals} ({row.reversals_unconfirmed} unacknowledged).
        Already excluded from receipts.</p>
      <p>Cash advances {row.advance_collected} / Paid out {row.advance_paid_out}</p>
      <p className="break-all">Payment and adjustment journal exceptions {row.journal_exceptions.join(", ") || "None"}</p>
      <p>Finance acknowledgement confirms delivery only. Payment GL posting is separate.</p>
      {row.exceptions.length > 0 && <p>Review invoices {row.exceptions.join(", ")}</p>}
    </article>)}
  </section>;
}


type ProposalQueue = {
  fields:Record<string,string[]>; actions:string[];
  rows:{id:string; reference:string; digest:string; state:string; released:boolean; review:boolean;
    payload:{group:string;key:string;reason:string;values:Record<string,unknown>};reason:string}[];
};

export function BillingControls() {
  const [group, choose] = useState("");
  const [queue, setQueue] = useState<ProposalQueue>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function update(form?: HTMLFormElement) {
    setBusy(true);
    setMessage("");
    const path = "/billing/controls/";
    try {
      if (form) {
        const fields = new FormData(form);
        const body: Record<string,unknown> = Object.fromEntries(fields);
        if (!fields.has("id")) body.values = JSON.parse(String(fields.get("values")));
        await apiRequest(path,{method:"POST",body:JSON.stringify(body)});
        form.reset();
        choose("");
        setMessage("Decision or proposal saved. Release requires matching external authority evidence.");
      }
      setQueue((await apiRequest<ProposalQueue>(path)).data);
    } catch (err) {setMessage(err instanceof SyntaxError ? "Enter a valid JSON object." : extractApiErrorMessage(err));}
    finally {setBusy(false);}
  }
  const groups = Object.keys(queue?.fields ?? {}).filter(k => queue?.actions.includes("submit_" + k));
  return <section className="space-y-2 rounded border p-3 text-sm">
    <Button type="button" disabled={busy} onClick={() => void update()}>Billing configuration and payer disputes</Button>
    <p role="status">{message}</p>
    {groups.length > 0 && <form className="grid gap-2" onSubmit={e => {e.preventDefault(); void update(e.currentTarget);}}>
      <select name="group" className={field} required aria-label="Configuration area" value={group} onChange={e => choose(e.target.value)}>
        <option value="">Choose proposal type</option>
        {groups.map(k => <option key={k} value={k}>{k.replaceAll("_"," ")}</option>)}
      </select>
      {group && <div key={group} className="grid gap-2">
        {["key","reference","approval","reason"].map(k => <label key={k}>{k.replace("approval","Hospital authority reference")}
          <input name={k} required maxLength={120} className={field}/></label>)}
        <p>Use the exact source identifier. For disputes use the claim UUID and current version. Never enter credentials.</p>
        <label>Proposed values (JSON)
          <textarea name="values" required rows={9} className={field} defaultValue={JSON.stringify(Object.fromEntries(
            (queue?.fields[group] ?? []).map(k => [k,""])),null,2)}/>
        </label>
        <Button disabled={busy} type="submit">Submit for independent review</Button>
      </div>}
    </form>}
    {queue?.rows.map(row => <details key={row.id}>
      <summary>{row.payload.group} / {row.reference} / {row.state} / {row.released ? "Evidence matched" : "Not released"}</summary>
      <p className="break-all">Digest {row.digest}</p>
      <pre className="whitespace-pre-wrap break-all">{JSON.stringify(row.payload,null,2)}</pre>
      <p>{row.reason}</p>
      {row.review && <form className="grid gap-2" onSubmit={e => {e.preventDefault();void update(e.currentTarget);}}>
        <input type="hidden" name="id" value={row.id}/><input type="hidden" name="digest" value={row.digest}/>
        <select name="decision" className={field} required defaultValue="" aria-label="Configuration decision">
          <option value="">Select decision</option><option value="approved">Approve with release evidence</option>
          <option value="rejected">Reject</option>
        </select>
        <input name="reason" required className={field} aria-label="Configuration review reason" placeholder="Review reason"/>
        <Button disabled={busy} type="submit">Record decision</Button>
      </form>}
    </details>)}
  </section>;
}

type EpisodeData = {
  interim?: {
    kind: string; as_of: string; currency: string; draft_net: string;
    lines: {id:string; invoice:string; status:string; service:string; quantity:string; net:string;
      source:string|null; performed:string|null}[];
  } | null;
  packages:{line:string;reference:string;covered:string;restored:string;net:string}[];
  issues:string[]; invoices:{id:string;number:string;status:string}[]; totals:Record<string,string>;
  cancellation:string; payable:string|null; unused:string|null; available:string|null;
  pending:{id:string;status:string;service_code:string;source_module:string;performed_at:string}[];
  failures:{event_type:string;last_error_code:string}[];
};

export function EpisodeSummary({invoice,open}: {invoice:import("./api").BillingInvoice;open:(id:string)=>Promise<void>}) {
  const [retry,setRetry] = useState<{signature:string;key:string}>();
  const [data,setData] = useState<EpisodeData>();
  const [message,setMessage] = useState("");
  const [busy,setBusy] = useState(false);
  const path = "/billing/invoices/" + invoice.id + "/";
  async function load(day?: string) {
    setBusy(true);
    setMessage("");
    setData(undefined);
    try {
      if (day) {
        const result = await apiRequest<{posted:string[]}>(path + "daily-beds/",{method:"POST",body:JSON.stringify({day})});
        setMessage("Occupancy records queued " + result.data.posted.length);
      }
      setData((await apiRequest<EpisodeData>(path+"episode/")).data);
    } catch (e) {setMessage(extractApiErrorMessage(e));}
    finally {setBusy(false);}
  }
  return <section className="space-y-2 rounded border p-3 text-sm">
    <Button type="button" disabled={busy} onClick={() => void load()}>Review episode balance and cancellation</Button>
    {invoice.admission_id && invoice.status === "draft" && <form className="flex flex-wrap gap-2" onSubmit={async e => {
      e.preventDefault();
      setBusy(true);
      try {
        const result = await apiRequest<{days:{date:string;created?:number;review?:string}[]}>(path+"daily-beds/",{
          method:"POST",body:JSON.stringify(Object.fromEntries(new FormData(e.currentTarget))),
        });
        setMessage(result.data.days.map(d => d.date + " / " + (d.review ?? (d.created + " created"))).join(" · "));
        setData(undefined);
      } catch(err) {setMessage(extractApiErrorMessage(err));}
      finally {setBusy(false);}
    }}>
      <label>Recover from <input name="recover_from" type="date" required/></label>
      <label>Through <input name="through" type="date" required/></label>
      <Button type="submit" disabled={busy}>Recover missing bed charges</Button>
    </form>}
    {invoice.admission_id && invoice.status === "draft" && <form className="flex gap-2" onSubmit={e => {
      e.preventDefault(); void load(String(new FormData(e.currentTarget).get("day")));
    }}>
      <input aria-label="Occupancy date" type="date" name="day" required/>
      <Button type="submit" disabled={busy}>Apply approved occupancy units</Button>
    </form>}
    <p role="status">{message}</p>
    {data && <>
      {data.interim && <section className="space-y-2 overflow-x-auto rounded border p-3">
        <h4 className="font-semibold">{data.interim.kind} interim statement</h4>
        <p>As of {new Date(data.interim.as_of).toLocaleString()} · {data.interim.currency}</p>
        <p>Draft charges {data.interim.draft_net}. These are excluded from the amount due.</p>
        <table className="w-full text-left"><thead><tr>
          {["Invoice","Status","Performed","Source","Service","Units","Net"].map(h => <th key={h}>{h}</th>)}
        </tr></thead><tbody>
          {data.interim.lines.map(line => <tr key={line.id}>
            <td>{line.invoice}</td><td>{line.status}</td>
            <td>{line.performed ? new Date(line.performed).toLocaleString() : "Unavailable"}</td>
            <td>{line.source ?? "Unlinked"}</td><td>{line.service}</td>
            <td>{line.quantity}</td><td>{line.net}</td>
          </tr>)}
        </tbody></table>
      </section>}
      <p>{data.cancellation}</p>
      {data.packages.map(r => <p key={r.line}>Package {r.reference} / Line {r.line} / Covered {r.covered} / Cancelled units {r.restored} / Original net {r.net}</p>)}
      {data.invoices.map(r => <p key={r.id}>{r.number} / {r.status}</p>)}
      <dl className="grid grid-cols-2 gap-2">{Object.entries(data.totals).map(([k,v]) =>
        <div key={k}><dt>{k.replaceAll("_"," ")}</dt><dd>{v}</dd></div>)}</dl>
      {data.issues.map((issue,i) => <p role="alert" key={i}>{issue}</p>)}
      {data.pending.map(r => <p key={r.id}>Unbilled {r.source_module} / {r.service_code} / {r.performed_at}</p>)}
      {invoice.finalized_at && invoice.status !== "cancelled" && data.pending.length > 0 &&
        !data.invoices.some(row => row.status === "draft") && data.pending.every(row => row.status === "pending") &&
        <Button type="button" disabled={busy} onClick={async () => {
          setBusy(true);
          try {
            const ids = data.pending.map(row => row.id).sort();
            const signature = ids.join(",");
            const key = retry?.signature === signature ? retry.key : crypto.randomUUID();
            setRetry({signature,key});
            const draft = await createDraftBillingInvoice({patient_id:invoice.patient_id,invoice_type:invoice.invoice_type,
              admission_id:invoice.admission_id,encounter_id:invoice.encounter_id,charge_request_ids:ids},key);
            setRetry(undefined);
            setData(undefined);
            await open(draft.id);
          } catch(err) {setMessage(extractApiErrorMessage(err));}
          finally {setBusy(false);}
        }}>Create separate draft for {data.pending.length} late charges</Button>}
      {data.failures.map((r,i) => <p key={i}>{r.event_type} / {r.last_error_code}</p>)}
      {data.payable !== null && <strong>After eligible advances, patient payable {data.payable} / unused funds {data.unused}. Review refunds separately.</strong>}
    </>}
  </section>;
}
