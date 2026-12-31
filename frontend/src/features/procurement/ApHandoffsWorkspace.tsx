import { useEffect, useMemo, useState } from "react";
import { ArrowRightLeft, RefreshCw } from "lucide-react";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";

type Permission = { module_code: string; resource_code: string; action: string };
type Handoff = {
  handoff_id: string; handoff_number: string; supplier_id: string; supplier_code: string;
  purchase_order_id: string; supplier_invoice_id: string; invoice_number: string;
  gross_invoice_amount: string; return_credit_amount: string; net_payable_amount: string;
  status: string; created_at: string;
};
type Contract = { currency: string; finance_app_installed: boolean; pending_count: number; handoffs: Handoff[] };
const label = (v: string) => v.replaceAll("_", " ").replace(/^./, c => c.toUpperCase());
const errorText = (e: unknown) => (e as ApiErrorEnvelope)?.error?.message || (e instanceof Error ? e.message : "Unable to load AP handoffs.");
const date = (v: string) => new Date(v).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" });
const money = (v: string, currency: string) => new Intl.NumberFormat("en-IN", { style: "currency", currency }).format(Number(v));

export function ApHandoffsWorkspace({ permissions }: { permissions: readonly Permission[] }) {
  const view = permissions.some(p => p.module_code === "FR-PRO" && p.resource_code === "supplier_invoices" && p.action === "view");
  const [data, setData] = useState<Contract | null>(null), [loading, setLoading] = useState(false), [error, setError] = useState("");
  const [revision, refresh] = useState(0), [search, setSearch] = useState(""), [selected, select] = useState<Handoff | null>(null);
  useEffect(() => {
    if (!view) return;
    const c = new AbortController(); setLoading(true); setError(""); setData(null); select(null);
    void apiRequestLive<Contract>("/procurement/ap-handoffs/", { signal: c.signal })
      .then(r => { if (!c.signal.aborted) setData(r.data); })
      .catch(e => { if (!c.signal.aborted) setError(errorText(e)); })
      .finally(() => { if (!c.signal.aborted) setLoading(false); });
    return () => c.abort();
  }, [view, revision]);
  const filtered = useMemo(() => (data?.handoffs || []).filter(r =>
    [r.handoff_number, r.invoice_number, r.supplier_code, r.status].some(v => v.toLowerCase().includes(search.trim().toLowerCase()))
  ), [data, search]);
  return <section className="inv-requests aph-workspace" aria-label="Accounts payable handoffs">
    <header className="inv-overview-header"><div className="inv-header-title"><span className="inv-header-icon"><ArrowRightLeft size={23} aria-hidden="true" /></span>
      <div><div className="inv-eyebrow">Supply chain / Procurement</div><h2>AP handoffs</h2><p>Track verified supplier invoices queued for Finance accounts payable.</p></div></div></header>
    {!view ? <div className="inv-request-empty">Supplier invoice viewing permission is required.</div> : <>
      {selected && data && <section className="inv-panel supplier-editor" aria-label="Handoff details">
        <div className="inv-request-section-heading"><div><h3>{selected.handoff_number}</h3><p>{label(selected.status)}</p></div>
          <button className="inv-secondary" onClick={() => select(null)}>Close details</button></div>
        <dl className="supplier-details">{[
          ["Supplier code", selected.supplier_code], ["Invoice", selected.invoice_number], ["Created", date(selected.created_at)],
          ["Gross invoice", money(selected.gross_invoice_amount, data.currency)], ["Return credit", money(selected.return_credit_amount, data.currency)],
          ["Net payable", money(selected.net_payable_amount, data.currency)]
        ].map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        <p className="aph-note">This record is awaiting Finance integration. Posting status is controlled by the approved Finance workflow.</p>
      </section>}
      <section className="inv-panel supplier-directory">
        <div className="inv-request-section-heading"><div><h3>Pending handoff register</h3><p>{data ? data.pending_count + " awaiting Finance processing" : "Verified invoices awaiting Finance processing."}</p></div>
          <button className="inv-secondary" onClick={() => refresh(x => x + 1)}><RefreshCw size={14} /> Refresh</button></div>
        {!!data?.handoffs.length && <div className="supplier-filter-form"><label>Search handoffs<input type="search" placeholder="Handoff, invoice or supplier code" value={search} onChange={e => { setSearch(e.target.value); select(null); }} /></label></div>}
        {loading ? <p role="status">Loading handoffs…</p> : error ? <p role="alert" className="inv-error">{error}</p> : !filtered.length ?
          <div className="aph-empty"><span className="aph-empty-icon"><ArrowRightLeft size={20} aria-hidden="true" /></span><strong>{search ? "No matching handoffs" : "No pending AP handoffs"}</strong>
            <p>{search ? "Try another search." : "Exact-match invoices handed off from Invoices will appear here."}</p></div> :
          <div className="inv-table-scroll"><table className="inv-request-table aph-register"><thead><tr><th>Handoff</th><th>Invoice</th><th>Supplier</th><th>Net payable</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>{filtered.map(r => <tr key={r.handoff_id}><td><strong>{r.handoff_number}</strong><small>{date(r.created_at)}</small></td>
              <td>{r.invoice_number}</td><td>{r.supplier_code}</td><td>{money(r.net_payable_amount, data?.currency || "INR")}</td>
              <td><span className="inv-status">{label(r.status)}</span></td><td><button className="inv-secondary" onClick={() => select(r)}>Details</button></td></tr>)}</tbody></table></div>}
      </section>
    </>}
  </section>;
}
