import { useEffect, useState, type FormEvent } from "react";
import { BarChart3, Download, FileText, RefreshCw } from "lucide-react";
import { apiRequestLive, apiUrl, type ApiErrorEnvelope } from "@/lib/api/client";

type Permission = { module_code: string; resource_code: string; action: string };
type Row = Record<string, unknown>;
type Store = { id: string; store_code: string; name: string };
type Column = { key: string; label: string; format?: "date" | "money" | "status" };
type Report = { label: string; description: string; endpoint: string; exportKey?: string; permissions: string[]; paginated?: boolean; columns: Column[] };
const col = (key: string, label: string, format?: Column["format"]): Column => ({ key, label, format });
const reports: Report[] = [
  { label: "Stock movements", description: "Immutable stock ledger entries and their references.", endpoint: "/inventory/movements/", exportKey: "movements", permissions: ["movement", "batches"], paginated: true,
    columns: [col("movement_number","Movement"), col("movement_type","Type","status"), col("reference_number","Reference"), col("quantity_delta","Quantity change"), col("total_value","Value","money"), col("occurred_at","Occurred","date")] },
  { label: "Stock valuation", description: "Current inventory value by store and category, in INR.", endpoint: "/inventory/valuation/", exportKey: "valuation", permissions: ["valuation", "batches"], columns: [] },
  { label: "Balance reconciliation", description: "Compare batch balances with the immutable stock ledger.", endpoint: "/inventory/reconciliation/", exportKey: "reconciliation", permissions: ["reconciliation", "movement"], columns: [] },
  { label: "Transfer reconciliation", description: "Review in-transit quantities and unresolved discrepancies.", endpoint: "/inventory/transfers/reconciliation/", permissions: ["reconciliation", "movement"], columns: [col("transfer_number","Transfer"), col("status","Status","status"), col("dispatched_quantity","Dispatched"), col("received_quantity","Received"), col("in_transit_quantity","In transit"), col("unresolved_discrepancy_quantity","Unresolved")] },
  { label: "Batch & expiry", description: "Batch balances, status and expiry dates.", endpoint: "/inventory/batches/", exportKey: "batches", permissions: ["batches"], paginated: true,
    columns: [col("batch_number","Batch"), col("item_name","Item"), col("store_code","Store"), col("status","Status","status"), col("expiry_date","Expiry","date"), col("available_quantity","Available")] },
  { label: "Verification history", description: "Physical count records and review status.", endpoint: "/inventory/verifications/", permissions: ["verification"], paginated: true,
    columns: [col("verification_number","Verification"), col("verification_type","Type","status"), col("status","Status","status"), col("store_id","Store reference"), col("created_at","Created","date"), col("completed_at","Completed","date")] },
  { label: "Adjustment history", description: "Stock adjustment requests and decisions.", endpoint: "/inventory/adjustments/", permissions: ["adjustment"], paginated: true,
    columns: [col("adjustment_number","Adjustment"), col("adjustment_type","Type","status"), col("status","Status","status"), col("quantity_delta","Quantity change"), col("reason","Reason"), col("created_at","Created","date")] },
];
const valuationStore = [col("store_code","Store"), col("store_name","Store name"), col("total_value_inr","Total value","money"), col("reserved_value_inr","Reserved value","money"), col("available_value_inr","Available value","money")];
const valuationCategory = [col("category","Category"), col("total_value_inr","Total value","money")];
const mismatch = [col("store_code","Store"), col("item_code","Item"), col("batch_id","Batch reference"), col("batch_qoh","Batch on hand"), col("ledger_qoh","Ledger on hand"), col("batch_reserved","Batch reserved"), col("ledger_reserved","Ledger reserved")];
const legacy = [col("store_code","Store"), col("item_code","Item"), col("batch_id","Batch reference"), col("quantity_on_hand","On hand")];

function format(value: unknown, kind?: Column["format"]) {
  if (value === null || value === undefined || value === "") return "—";
  const raw = String(value);
  if (kind === "money" && Number.isFinite(Number(raw))) return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 }).format(Number(raw));
  if (kind === "date") {
    const date = new Date(raw.length === 10 ? raw + "T12:00:00" : raw);
    return Number.isNaN(date.getTime()) ? raw : new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" }).format(date);
  }
  return kind === "status" ? raw.replaceAll("_", " ") : raw;
}
function rows(value: unknown): Row[] {
  return Array.isArray(value) ? value.filter((r): r is Row => !!r && typeof r === "object") : [];
}
function ReportTable({ columns, records, title }: { columns: Column[]; records: Row[]; title: string }) {
  return records.length ? <div className="inv-table-scroll"><table className="inv-request-table">
    <caption className="sr-only">{title}</caption><thead><tr>{columns.map(c => <th key={c.key} scope="col">{c.label}</th>)}</tr></thead>
    <tbody>{records.map((r,i) => <tr key={String(r.id || r.batch_id || r.transfer_id || i)}>{columns.map(c => <td key={c.key}>
      {c.format === "status" && r[c.key] ? <span className="inv-status">{format(r[c.key], c.format)}</span> : format(r[c.key], c.format)}
    </td>)}</tr>)}</tbody>
  </table></div> : <div className="inv-request-empty"><FileText size={22} /><strong>No records to display</strong><p>No matching records in the selected scope.</p></div>;
}

export function InventoryReportsWorkspace({ permissions }: { permissions: readonly Permission[] }) {
  const can = (resource: string, action = "view") => permissions.some(p => p.module_code === "FR-INV" && p.resource_code === resource && p.action === action);
  const available = reports.filter(r => r.permissions.every(p => can(p)));
  const [selected, setSelected] = useState("Stock movements");
  const report = available.find(r => r.label === selected) || available[0];
  const [stores, setStores] = useState<Store[]>([]);
  const [draft, setDraft] = useState({ store: "", search: "", from: "", to: "" });
  const [scope, setScope] = useState(draft);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [total, setTotal] = useState<number | null>(null);
  const [data, setData] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [exportError, setExportError] = useState("");
  const [exporting, setExporting] = useState(false);
  const [revision, setRevision] = useState(0);
  const [valuationView, setValuationView] = useState<"store" | "category">("store");
  const label = report?.label;
  const isMovement = label === "Stock movements";
  const canExport = !!report?.exportKey && can("report", "export") && can("stock", "export") && can("movement") && can("valuation");

  useEffect(() => {
    const controller = new AbortController();
    void apiRequestLive<Store[]>("/inventory/stores/?page_size=100", { signal: controller.signal })
      .then(r => { if (!controller.signal.aborted) setStores(rows(r.data) as unknown as Store[]); }).catch(() => {});
    return () => controller.abort();
  }, []);
  useEffect(() => {
    if (!report) return;
    const controller = new AbortController();
    const params = new URLSearchParams();
    if (scope.store) params.set("store_id", scope.store);
    if (report.paginated) { params.set("page", String(page)); params.set("page_size", "50"); }
    if (isMovement) {
      if (scope.search) params.set("search", scope.search);
      if (scope.from) params.set("date_from", scope.from);
      if (scope.to) params.set("date_to", scope.to);
    }
    setLoading(true); setData(null); setError(""); setTotal(null); setPages(1);
    const query = params.toString();
    void apiRequestLive<unknown>(report.endpoint + (query ? "?" + query : ""), { signal: controller.signal })
      .then(r => {
        if (controller.signal.aborted) return;
        setData(r.data); setPages(Number(r.meta.pagination?.total_pages || 1));
        const count = r.meta.pagination?.count;
        setTotal(typeof count === "number" ? count : null);
      }).catch((e: ApiErrorEnvelope) => { if (!controller.signal.aborted) setError(e.error?.message || "Report could not be loaded."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [report, scope, page, revision, isMovement]);

  function apply(e: FormEvent) {
    e.preventDefault();
    if (isMovement && draft.from && draft.to && draft.from > draft.to) { setError("The end date must be on or after the start date."); return; }
    setScope({ ...draft, search: draft.search.trim() }); setPage(1); setExportError("");
  }
  function selectReport(next: string) {
    setSelected(next); setPage(1); setExportError(""); setError(""); setValuationView("store");
    const nextScope = { ...scope, search: "", from: "", to: "" };
    setDraft(nextScope); setScope(nextScope);
  }
  async function download(type: "pdf" | "xlsx") {
    if (!report?.exportKey || !canExport) return;
    setExporting(true); setExportError("");
    try {
      const params = new URLSearchParams({ file_type: type });
      if (scope.store) params.set("store_id", scope.store);
      if (isMovement) {
        if (scope.search) params.set("search", scope.search);
        if (scope.from) params.set("date_from", scope.from);
        if (scope.to) params.set("date_to", scope.to);
      }
      const response = await fetch(apiUrl("/inventory/reports/" + report.exportKey + "/export/?" + params), { credentials: "include" });
      if (!response.ok) {
        let message = "Export was rejected. Check your access and report scope.";
        try { const body = await response.json() as ApiErrorEnvelope; message = body.error?.message || message; } catch { /* Binary response. */ }
        throw new Error(message);
      }
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a"); link.href = url; link.download = "inventory-" + report.exportKey + "." + type; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (e) { setExportError(e instanceof Error ? e.message : "Export failed."); }
    finally { setExporting(false); }
  }

  const object = data && !Array.isArray(data) && typeof data === "object" ? data as Row : {};
  return <section className="inv-requests inv-reports-workspace" aria-label="Inventory reports workspace">
    <header className="inv-overview-header"><div className="inv-header-title"><span className="inv-header-icon"><BarChart3 size={23} aria-hidden="true" /></span>
      <div><div className="inv-eyebrow">Supply chain / Inventory</div><h2>Inventory Reports</h2><p>Review authorized stock records, valuation and reconciliation.</p></div>
    </div><button className="inv-secondary" onClick={() => setRevision(v => v + 1)} disabled={!report}><RefreshCw size={14} /> Refresh</button></header>
    {!report ? <div className="inv-request-empty"><strong>No reports available</strong><p>Your account has no report viewing permissions.</p></div> : <>
      <nav className="inv-report-nav" aria-label="Inventory report types">{available.map(r => <button key={r.label} aria-current={r === report ? "page" : undefined} onClick={() => selectReport(r.label)}>{r.label}</button>)}</nav>
      <section className="inv-panel inv-report-filter"><div className="inv-request-section-heading"><div><h3>Report filters</h3><p>Apply a scope before reviewing or exporting results.</p></div></div>
        <form className="inv-report-form" onSubmit={apply}>
          <label>Store<select value={draft.store} onChange={e => setDraft({ ...draft, store: e.target.value })}><option value="">All authorized stores</option>{stores.map(s => <option key={s.id} value={s.id}>{s.store_code} - {s.name}</option>)}</select></label>
          {isMovement && <><label>Search<input placeholder="Movement or ref #" value={draft.search} onChange={e => setDraft({ ...draft, search: e.target.value })} /></label>
            <label>From<input type="date" value={draft.from} onChange={e => setDraft({ ...draft, from: e.target.value })} /></label>
            <label>Through<input type="date" value={draft.to} onChange={e => setDraft({ ...draft, to: e.target.value })} /></label></>}
          <div className="inv-filter-actions"><button className="inv-primary">Apply filters</button><button type="button" className="inv-secondary" onClick={() => {
            const clear = { store: "", search: "", from: "", to: "" }; setDraft(clear); setScope(clear); setPage(1); setError("");
          }}>Reset</button></div>
        </form>
      </section>
      <section className="inv-panel inv-report-results"><div className="inv-request-section-heading"><div><h3>{report.label}</h3><p>{report.description}</p></div>
        {canExport && <div className="inv-filter-actions"><button className="inv-secondary" disabled={exporting || loading || !!error} onClick={() => void download("pdf")}><Download size={14} /> Export PDF</button>
          <button className="inv-secondary" disabled={exporting || loading || !!error} onClick={() => void download("xlsx")}><Download size={14} /> Export Excel</button></div>}
      </div>
        {exportError && <p role="alert" className="inv-error">{exportError}</p>}
        {loading ? <p role="status" className="inv-request-empty">Loading report…</p> : error ? <p role="alert" className="inv-error">{error}</p> :
          label === "Stock valuation" ? <>
            <div className="inv-report-metrics">{[["Total value", object.total_stock_value_inr], ["Reserved value", object.reserved_stock_value_inr], ["Available value", object.available_stock_value_inr]].map(([name,value]) =>
              <div key={String(name)}><span>{String(name)}</span><strong>{format(value,"money")}</strong></div>)}</div>
            <div className="inv-transfer-tabs"><button aria-current={valuationView === "store" ? "page" : undefined} onClick={() => setValuationView("store")}>By store</button>
              <button aria-current={valuationView === "category" ? "page" : undefined} onClick={() => setValuationView("category")}>By category</button></div>
            <ReportTable title="Valuation breakdown" columns={valuationView === "store" ? valuationStore : valuationCategory} records={rows(object[valuationView === "store" ? "by_store" : "by_category"])} />
          </> : label === "Balance reconciliation" ? <>
            <div className="inv-report-metrics">{[["Total batches", object.total_batches], ["Matched batches", object.matched_batches], ["Mismatches", rows(object.mismatched_batches).length], ["Untracked batches", rows(object.untracked_legacy_batches).length]].map(([name,value]) =>
              <div key={String(name)}><span>{String(name)}</span><strong>{format(value)}</strong></div>)}</div>
            <h4>Balance mismatches</h4><ReportTable title="Balance mismatches" columns={mismatch} records={rows(object.mismatched_batches)} />
            <h4>Untracked legacy batches</h4><ReportTable title="Untracked batches" columns={legacy} records={rows(object.untracked_legacy_batches)} />
          </> : label === "Transfer reconciliation" ? <>
            <div className="inv-report-metrics"><div><span>In-transit value</span><strong>{format(object.in_transit_value_inr,"money")}</strong></div>
              <div><span>Unresolved quantity</span><strong>{format(object.unresolved_discrepancy_quantity)}</strong></div></div>
            <ReportTable title={report.label} columns={report.columns} records={rows(object.transfers)} />
          </> : <ReportTable title={report.label} columns={report.columns} records={rows(data)} />}
        {!loading && !error && report.paginated && <div className="inv-report-pagination">
          <span>{total !== null ? total + " records · " : ""}Page {page} of {pages}</span>
          {pages > 1 && <div className="inv-filter-actions"><button className="inv-secondary" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>Previous</button>
            <button className="inv-secondary" disabled={page >= pages} onClick={() => setPage(p => p + 1)}>Next</button></div>}
        </div>}
      </section>
    </>}
  </section>;
}
