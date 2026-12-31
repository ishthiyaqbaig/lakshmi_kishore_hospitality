import { useState } from "react";
import { Button } from "@/components/ui/button";
import { apiRequestLive } from "@/lib/api/client";
import { extractApiErrorMessage } from "@/features/administration/api";

type Row = {
  id: string; number: string; billing: string; due: string; currency: string;
  outstanding: string | null; difference: string | null; pending_changes: number;
  reversals?: string[];
  refunds?: {reference:string; payment:string; amount:string; status:string}[];
  history?: {event:string; type:string; state:string; attempts:number; error?:string}[];
  unresolved?: string[];
  acknowledged: boolean; status: string; event: string; delivery: string;
};
type Result = { id: string; message: string; failed?: boolean };
const path = "/finance/billing-sync/";

export function BillingSync(props: {
  create: boolean; post: boolean; allocate: boolean; tax: boolean; refresh: () => unknown;
}) {
  const [rows, setRows] = useState<Row[]>();
  const [selected, select] = useState<string[]>([]);
  const [results, report] = useState<Result[]>([]);
  const [offset, page] = useState(0);
  const [number, filter] = useState("");
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  async function load(start: number, action?: string) {
    if (busy) return;
    wait(true);
    fail("");
    report([]);
    try {
      if (action) {
        const reversed = (rows ?? []).filter(row => selected.includes(row.id) && row.reversals?.length);
        if (action === "allocate" && reversed.length && !window.confirm(
          "Review and reallocate reversed receipts for " + reversed.map(r => r.number).join(", ") + "?")) return;
        const reviewed_reversals = Object.fromEntries(reversed.map(row => [row.id, row.reversals]));
        const response = await apiRequestLive<Result[]>(path, {
          method: "POST", body: JSON.stringify({ action, invoices: selected, reviewed_reversals }),
        });
        report(response.data);
        select(response.data.filter(r => r.failed).map(r => r.id));
        void props.refresh();
      } else select([]);
      const result = await apiRequestLive<Row[]>(path + "?" + new URLSearchParams({
        number: number.trim(), offset: String(start),
      }));
      setRows(result.data);
      page(start);
    } catch (e) {
      fail(extractApiErrorMessage(e));
    } finally {
      wait(false);
    }
  }
  const actions = [
    ["import", "Import and acknowledge", props.create],
    ["tax", "Register tax", props.tax],
    ["post", "Post approved receivables", props.post],
    ["allocate", "Match posted receipts", props.allocate],
  ] as const;
  return <details className="rounded border p-3">
    <summary className="cursor-pointer font-semibold">Billing and receivables reconciliation</summary>
    <p className="my-2 text-sm">Difference is posted AR outstanding less Billing due. Check payer credits and refunds before resolving differences.</p>
    <form className="flex flex-wrap gap-2" onSubmit={e => { e.preventDefault(); void load(0); }}>
      <input placeholder="Exact invoice number" aria-label="Exact invoice number" value={number}
        disabled={busy} className="rounded border p-2" onChange={e => {
          filter(e.target.value); setRows(undefined); select([]); report([]);
        }} />
      <Button disabled={busy}>Load invoices</Button>
    </form>
    {error && <p role="alert">{error}</p>}
    {rows && <>
      {!rows.length && <p>No matching invoices on this page.</p>}
      {rows.map(r => <label key={r.id} className="block break-words border-b py-2 text-sm">
        <input type="checkbox" checked={selected.includes(r.id)} disabled={busy || r.status === "conflict"}
          onChange={e => select(e.target.checked ? [...selected, r.id] : selected.filter(id => id !== r.id))} />
        {" "}{r.number} · AR {r.status}
        {r.event && <>
          <span className="block">{r.currency} · Billing {r.billing} {r.due} · AR {r.outstanding ?? "—"} · Difference {r.difference ?? "—"}</span>
          <span className="block">{r.acknowledged ? "Acknowledged" : "Check receipt"} · {r.pending_changes} pending changes · {r.delivery} · {r.event}</span>
          {!!r.unresolved?.length && <strong className="block">Check journal links · {r.unresolved.join(", ")}</strong>}
          {!!r.reversals?.length && <span className="block">Previous allocation reversals / {r.reversals.join(", ")}</span>}
          {r.refunds?.map(refund => <span key={refund.reference} className="block">
            Refund {refund.reference} / payment {refund.payment} / {refund.amount} / {refund.status}
          </span>)}
          {r.history?.map(event => <span className="block break-all" key={event.event}>
            {event.type} · {event.state} · attempts {event.attempts} · {event.error} {event.event}
          </span>)}
        </>}
      </label>)}
      <div className="my-2 flex flex-wrap gap-2">
        {offset > 0 && <Button type="button" disabled={busy} onClick={() => void load(offset-25)}>Previous</Button>}
        {rows.length === 25 && <Button type="button" disabled={busy} onClick={() => void load(offset+25)}>Next</Button>}
        {actions.map(([key, label, allowed]) => allowed &&
          <Button type="button" key={key} disabled={busy || !selected.length}
            onClick={() => void load(offset, key)}>{label} ({selected.length})</Button>)}
      </div>
      <div aria-live="polite">{results.map(result => <p key={result.id}>
        {rows.find(r => r.id === result.id)?.number ?? result.id} · {result.message}
      </p>)}</div>
    </>}
  </details>;
}
