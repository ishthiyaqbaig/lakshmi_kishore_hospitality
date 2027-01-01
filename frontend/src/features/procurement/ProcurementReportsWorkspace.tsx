import { useEffect, useState } from "react";
import { Download, FileBarChart, RefreshCw } from "lucide-react";
import { apiRequestLive, apiUrl, type ApiErrorEnvelope } from "@/lib/api/client";

type Permission = { module_code: string; resource_code: string; action: string };
type Summary = {
  currency: string; requisitions_count: number; purchase_orders_count: number;
  approved_po_commitment_inr: string; pending_inspection_lines: number; inventory_posted_lines: number;
  quantities: { received: string; accepted: string; quarantined: string; rejected: string; returned_to_supplier: string };
  supplier_invoices_count: number; invoiced_amount_inr: string;
};
const exports = [
  ["requisitions", "Requisitions"], ["orders", "Purchase orders"], ["goods-receipts", "Goods receipts"],
  ["returns", "Purchase returns"], ["supplier-invoices", "Supplier invoices"]
] as const;
const errorText = (e: unknown) => (e as ApiErrorEnvelope)?.error?.message || (e instanceof Error ? e.message : "Unable to load procurement reports.");
const currency = (v: string, code: string) => new Intl.NumberFormat("en-IN", { style: "currency", currency: code }).format(Number(v));

export function ProcurementReportsWorkspace({ permissions, overview = false, onNavigate }: {
  permissions: readonly Permission[]; overview?: boolean; onNavigate?: (tab: string) => void;
}) {
  const can = (resource: string) => permissions.some(p => p.module_code === "FR-PRO" && p.resource_code === resource && p.action === "view");
  const view = can("reports") || can("purchase_orders");
  const [summary, setSummary] = useState<Summary | null>(null), [loading, setLoading] = useState(false), [error, setError] = useState("");
  const [revision, refresh] = useState(0), [downloading, setDownloading] = useState(""), [exportError, setExportError] = useState("");
  const [dateFrom, setDateFrom] = useState(""), [dateTo, setDateTo] = useState("");
  const invalidRange = !!dateFrom && !!dateTo && dateFrom > dateTo;
  useEffect(() => {
    if (!view) return;
    const c = new AbortController(); setLoading(true); setError(""); setSummary(null);
    void apiRequestLive<Summary>("/procurement/reports/summary/", { signal: c.signal })
      .then(r => { if (!c.signal.aborted) setSummary(r.data); })
      .catch(e => { if (!c.signal.aborted) setError(errorText(e)); })
      .finally(() => { if (!c.signal.aborted) setLoading(false); });
    return () => c.abort();
  }, [view, revision]);
  async function download(resource: string, format: "pdf" | "xlsx") {
    if (downloading || invalidRange) return;
    setDownloading(resource + format); setExportError("");
    try {
      const query = new URLSearchParams({ file_type: format });
      if (dateFrom) query.set("date_from", dateFrom);
      if (dateTo) query.set("date_to", dateTo);
      const response = await fetch(apiUrl("/procurement/reports/" + resource + "/export/?" + query), {
        credentials: "include", headers: { Accept: "application/json" }
      });
      if (!response.ok) {
        const body = await response.json().catch(() => null) as ApiErrorEnvelope | null;
        throw new Error(body?.error?.message || "Export failed (" + response.status + ").");
      }
      const blob = await response.blob(), url = URL.createObjectURL(blob);
      const link = document.createElement("a"); link.href = url; link.download = "procurement-" + resource + "." + format; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (e) { setExportError(errorText(e)); } finally { setDownloading(""); }
  }
  return <section className="inv-requests prpt-workspace" aria-label={overview ? "Procurement overview" : "Procurement reports"}>
    <header className="inv-overview-header"><div className="inv-header-title"><span className="inv-header-icon"><FileBarChart size={23} aria-hidden="true" /></span>
      <div><div className="inv-eyebrow">Supply chain / Procurement</div><h2>{overview ? "Procurement overview" : "Procurement reports"}</h2><p>{overview ? "Monitor purchasing activity and receipt reconciliation." : "Review procurement activity, receipt reconciliation and invoice totals."}</p></div></div>
      {view && <button className="inv-secondary" disabled={loading} onClick={() => refresh(x => x + 1)}><RefreshCw size={14} /> Refresh</button>}</header>
    {!view ? <div className="inv-request-empty">Report viewing permission is required.</div> : <>
      {loading ? <p role="status">Loading report summary…</p> : error ? <p role="alert" className="inv-error">{error}</p> : summary && <>
        <section className="inv-panel prpt-section"><div className="inv-request-section-heading"><div><h3>Activity summary</h3><p>Totals for your authorized reporting scope.</p></div></div>
          <div className="prpt-metrics">{[["Requisitions", String(summary.requisitions_count)], ["Purchase orders", String(summary.purchase_orders_count)],
            ["Approved commitments", currency(summary.approved_po_commitment_inr, summary.currency)], ["Supplier invoices", String(summary.supplier_invoices_count)],
            ["Invoiced amount", currency(summary.invoiced_amount_inr, summary.currency)]].map(([k,v]) =>
            <div key={k}><span>{k}</span><strong>{v}</strong></div>)}</div>
        </section>
        <section className="inv-panel prpt-section"><div className="inv-request-section-heading"><div><h3>Receipt reconciliation</h3><p>Recorded quantities and processing indicators.</p></div></div>
          <dl className="prpt-reconciliation">{[["Received", summary.quantities.received], ["Accepted", summary.quantities.accepted],
            ["Quarantined", summary.quantities.quarantined], ["Rejected", summary.quantities.rejected],
            ["Returned to supplier", summary.quantities.returned_to_supplier], ["Pending inspection lines", String(summary.pending_inspection_lines)],
            ["Inventory posted lines", String(summary.inventory_posted_lines)]].map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        </section>
      </>}
      {!overview && can("reports") && can("purchase_orders") && <section className="inv-panel prpt-section"><div className="inv-request-section-heading"><div><h3>Export reports</h3>
        <p>Download authorized records in PDF or Excel format.</p></div></div>
        <div className="prpt-date-range">
          <label>From date<input type="date" value={dateFrom} max={dateTo || undefined} onChange={e => { setDateFrom(e.target.value); setExportError(""); }} /></label>
          <label>To date<input type="date" value={dateTo} min={dateFrom || undefined} onChange={e => { setDateTo(e.target.value); setExportError(""); }} /></label>
          <button className="inv-secondary" type="button" onClick={() => { setDateFrom(""); setDateTo(""); setExportError(""); }}>Clear dates</button>
        </div>
        <p className="prpt-date-help">Dates are inclusive. Receipts use received date, invoices use invoice date, and other reports use creation date. Leave blank for all dates.</p>
        {invalidRange && <p role="alert" className="inv-error">To date must be on or after From date.</p>}
        {exportError && <p role="alert" className="inv-error">{exportError}</p>}
        <div className="prpt-exports">{exports.map(([resource, title]) => <div key={resource}><strong>{title}</strong><div>
          {(["pdf", "xlsx"] as const).map(format => <button key={format} className="inv-secondary" disabled={!!downloading || invalidRange}
            aria-label={"Export " + title + " as " + (format === "pdf" ? "PDF" : "Excel")} onClick={() => void download(resource, format)}>
            <Download size={14} /> {format === "pdf" ? "PDF" : "Excel"}</button>)}</div></div>)}</div>
      </section>}
      {overview && onNavigate && <section className="inv-panel prpt-section">
        <div className="inv-request-section-heading"><div><h3>Procurement workspace</h3><p>Open a register to review its records.</p></div></div>
        <div className="prpt-shortcuts">{["Requisitions", "Purchase orders", "Goods receipts", "Purchase returns", "Invoices", "Reports"].map(tab =>
          <button className="inv-secondary" key={tab} onClick={() => onNavigate(tab)}>{tab}</button>)}</div>
      </section>}
    </>}
  </section>;
}
