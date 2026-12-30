import { useEffect, useState, type FormEvent } from "react";
import { AlertTriangle, Archive, CalendarClock, Layers, PackageSearch, RefreshCw, ShieldAlert } from "lucide-react";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";

type Permission = { module_code: string; resource_code: string; action: string };
type AlertKey = "low_stock_items" | "maximum_level_breaches" | "expired_batches" | "near_expiry_batches" | "quarantined_batches";
type AlertRow = {
  batch_id?: string; store_id?: string; store_code: string; inventory_item_id?: string;
  item_code: string; item_name?: string; batch_number?: string; available_quantity?: string;
  quantity_on_hand?: string; reorder_level?: string; maximum_level?: string;
  expiry_date?: string | null; quarantine_reason?: string;
};
type AlertData = { as_of_date: string; expiry_window_days: number } & Record<AlertKey, AlertRow[]>;
type Store = { id: string; store_code: string; name: string };
type BatchAction = "quarantine" | "release-quarantine" | "dispose";
const groups: { key: AlertKey; label: string; icon: typeof AlertTriangle; description: string }[] = [
  { key: "low_stock_items", label: "Low stock", icon: PackageSearch, description: "Available quantity at or below the configured reorder level." },
  { key: "maximum_level_breaches", label: "Above maximum", icon: Layers, description: "Available quantity above the configured maximum level." },
  { key: "expired_batches", label: "Expired", icon: CalendarClock, description: "Batches marked expired or past their expiry date." },
  { key: "near_expiry_batches", label: "Expiring soon", icon: CalendarClock, description: "Available batches within the selected expiry window." },
  { key: "quarantined_batches", label: "Quarantined", icon: ShieldAlert, description: "Batches currently held in quarantine." },
];
const actionLabels: Record<BatchAction, string> = { quarantine: "Quarantine batch", "release-quarantine": "Release quarantine", dispose: "Dispose batch" };
const errorMessage = (e: unknown) => (e as ApiErrorEnvelope)?.error?.message || "Inventory alerts could not be loaded or updated.";

export function StockAlertsWorkspace({ permissions }: { permissions: readonly Permission[] }) {
  const canUpdate = permissions.some(p => p.module_code === "FR-INV" && p.resource_code === "stock" && p.action === "update");
  const [group, setGroup] = useState<AlertKey>("low_stock_items");
  const [stores, setStores] = useState<Store[]>([]);
  const [draftStore, setDraftStore] = useState("");
  const [draftDays, setDraftDays] = useState("30");
  const [scope, setScope] = useState({ store: "", days: "30" });
  const [data, setData] = useState<AlertData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [pending, setPending] = useState<{ action: BatchAction; row: AlertRow; key: string } | null>(null);
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    void apiRequestLive<Store[]>("/inventory/stores/?page_size=100", { signal: controller.signal })
      .then(r => { if (Array.isArray(r.data)) setStores(r.data); }).catch(() => {});
    return () => controller.abort();
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ expiry_window_days: scope.days });
    if (scope.store) params.set("store_id", scope.store);
    setLoading(true); setError(""); setData(null);
    void apiRequestLive<AlertData>("/inventory/alerts/?" + params, { signal: controller.signal }).then(r => {
      if (controller.signal.aborted) return;
      if (!r.data || !groups.every(g => Array.isArray(r.data[g.key]))) throw new Error("Invalid alert response");
      setData(r.data);
    }).catch(e => { if (!controller.signal.aborted) setError(errorMessage(e)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [scope, revision]);

  const active = groups.find(g => g.key === group)!;
  const filtered = (data?.[group] || []).filter(row => [row.item_code, row.item_name, row.store_code, row.batch_number]
    .some(value => value?.toLowerCase().includes(search.trim().toLowerCase())));
  const pageSize = 20;
  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
  const visible = filtered.slice((page - 1) * pageSize, page * pageSize);
  function selectGroup(key: AlertKey) { setGroup(key); setPage(1); setSearch(""); setPending(null); setNotice(""); }
  function apply(event: FormEvent) {
    event.preventDefault(); setScope({ store: draftStore, days: draftDays }); setPage(1); setPending(null); setNotice("");
  }
  function open(action: BatchAction, row: AlertRow) {
    setPending({ action, row, key: crypto.randomUUID() }); setReason(""); setConfirmed(false); setNotice("");
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!pending?.row.batch_id || busy || (pending.action === "dispose" && !confirmed)) return;
    setBusy(true); setNotice("");
    try {
      await apiRequestLive("/inventory/batches/" + pending.row.batch_id + "/" + pending.action + "/", {
        method: "POST", headers: { "Idempotency-Key": pending.key }, body: JSON.stringify({ reason }),
      });
      setPending(null); setNotice("Batch updated. Alerts refreshed."); setRevision(v => v + 1); setPage(1);
    } catch (e) { setNotice(errorMessage(e)); }
    finally { setBusy(false); }
  }

  return <section className="inv-requests inv-alert-workspace" aria-label="Stock alerts workspace">
    <header className="inv-overview-header"><div className="inv-header-title">
      <span className="inv-header-icon"><AlertTriangle size={23} aria-hidden="true" /></span>
      <div><div className="inv-eyebrow">Supply chain / Inventory</div><h2>Stock Alerts</h2>
        <p>Monitor stock thresholds, expiry risks and quarantined batches.</p></div></div>
      <button className="inv-secondary" onClick={() => setRevision(v => v + 1)}><RefreshCw size={14} /> Refresh</button>
    </header>
    <section className="inv-alert-filters">
      <form onSubmit={apply} className="inv-alert-filter-form">
        <label>Store<select value={draftStore} onChange={e => setDraftStore(e.target.value)}>
          <option value="">All authorized stores</option>{stores.map(s => <option key={s.id} value={s.id}>{s.store_code} - {s.name}</option>)}
        </select></label>
        <label>Expiry window<select value={draftDays} onChange={e => setDraftDays(e.target.value)}>
          {[0, 7, 30, 60, 90, 180, 365].map(d => <option key={d} value={String(d)}>{d === 0 ? "Today" : d + " days"}</option>)}
        </select></label>
        <button type="submit" className="inv-primary">Apply filters</button>
        <button type="button" className="inv-secondary" onClick={() => {
          setDraftStore(""); setDraftDays("30"); setScope({ store: "", days: "30" }); setPage(1); setPending(null);
        }}>Reset</button>
      </form>
      {data && <p className="inv-alert-scope">As of {data.as_of_date} · {data.expiry_window_days}-day expiry window</p>}
    </section>
    <div className="inv-alert-groups" aria-label="Alert categories">
      {groups.map(g => <button key={g.key} className="inv-alert-group" aria-pressed={group === g.key} onClick={() => selectGroup(g.key)}>
        <span className="inv-alert-group-top"><g.icon size={18} aria-hidden="true" /><span>{g.label}</span></span>
        <strong>{loading ? "…" : data ? data[g.key].length : "—"}</strong>
      </button>)}
    </div>
    {pending && <section className="inv-request-confirm" aria-label={actionLabels[pending.action]}>
      <div className="inv-request-section-heading"><div><h3>{actionLabels[pending.action]}</h3>
        <p>{pending.row.item_code} · {pending.row.batch_number || pending.row.batch_id?.slice(0, 8)} · {pending.row.store_code}</p></div>
        <button className="inv-secondary" onClick={() => { setPending(null); setNotice(""); }}>Close</button></div>
      <form className="inv-alert-action-form" onSubmit={submit}>
        {pending.action === "dispose" && <p className="inv-error">Disposal removes the batch's remaining stock and records a ledger movement.</p>}
        <label>Reason<input required maxLength={255} value={reason} onChange={e => setReason(e.target.value)} /></label>
        {pending.action === "dispose" && <label className="inv-check-label"><input type="checkbox" required checked={confirmed} onChange={e => setConfirmed(e.target.checked)} /> I confirm disposal of this batch</label>}
        <div className="inv-filter-actions"><button className="inv-primary" disabled={busy}>{busy ? "Submitting..." : actionLabels[pending.action]}</button>
          <button type="button" className="inv-secondary" onClick={() => setPending(null)}>Cancel</button></div>
      </form>
    </section>}
    {notice && <p role="status" className="inv-notice">{notice}</p>}
    <section className="inv-panel inv-alert-panel">
      <div className="inv-request-section-heading"><div><h3>{active.label}</h3><p>{active.description}</p></div>
        {data && <span className="inv-status">{filtered.length} {filtered.length === 1 ? "record" : "records"}</span>}</div>
      <label className="inv-alert-search">Search this alert group<input value={search} placeholder="Item, batch or store" onChange={e => { setSearch(e.target.value); setPage(1); }} /></label>
      {loading ? <p role="status" className="inv-request-empty">Loading alerts...</p> : error ? <p role="alert" className="inv-error">{error}</p>
        : !visible.length ? <div className="inv-request-empty"><Archive size={23} /><strong>No matching alerts</strong><p>No {active.label.toLowerCase()} alerts in the selected scope.</p></div>
        : <div className="inv-table-scroll"><table className="inv-request-table"><thead><tr>
          {["Item", "Store", ...(group === "low_stock_items" || group === "maximum_level_breaches" ? ["Available", group === "low_stock_items" ? "Reorder level" : "Maximum level"] : ["Batch", "Quantity / expiry"]), ...(group === "low_stock_items" || group === "maximum_level_breaches" ? [] : ["Actions"])].map(h => <th key={h}>{h}</th>)}
        </tr></thead><tbody>{visible.map((row, i) => <tr key={row.batch_id || row.store_id + "-" + row.inventory_item_id + "-" + i}>
          <td><strong>{row.item_name || row.item_code}</strong>{row.item_name && <small>{row.item_code}</small>}</td><td>{row.store_code}</td>
          {group === "low_stock_items" || group === "maximum_level_breaches" ? <>
            <td>{row.available_quantity}</td><td>{group === "low_stock_items" ? row.reorder_level : row.maximum_level}</td>
          </> : <><td>{row.batch_number || row.batch_id?.slice(0, 8)}</td><td>{row.quantity_on_hand ?? row.available_quantity}
            {row.expiry_date && <small>Expires {row.expiry_date}</small>}{row.quarantine_reason && <small>{row.quarantine_reason}</small>}</td></>}
          {group !== "low_stock_items" && group !== "maximum_level_breaches" && <td><div className="inv-row-actions">{canUpdate && row.batch_id && (group === "expired_batches" || group === "near_expiry_batches") &&
            <button onClick={() => open("quarantine", row)}>Quarantine</button>}
            {canUpdate && row.batch_id && group === "quarantined_batches" && <>
              <button onClick={() => open("release-quarantine", row)}>Release</button><button onClick={() => open("dispose", row)}>Dispose</button></>}
          </div></td>}
        </tr>)}</tbody></table></div>}
      {pageCount > 1 && <div className="inv-filter-actions"><button className="inv-secondary" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>Previous</button>
        <span>Page {page} of {pageCount}</span><button className="inv-secondary" disabled={page >= pageCount} onClick={() => setPage(p => p + 1)}>Next</button></div>}
    </section>
  </section>;
}
