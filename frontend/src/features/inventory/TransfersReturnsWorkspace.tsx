import { useEffect, useState, type FormEvent } from "react";
import { ArrowLeftRight, Plus, RefreshCw } from "lucide-react";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";

type Permission = { module_code: string; resource_code: string; action: string };
type View = "Transfers" | "Returns" | "Discrepancies";
type Action = "dispatch" | "receive" | "return" | "resolve";
type Row = Record<string, string | null>;
type Option = { id: string; label: string };
type Store = { id: string; store_code: string; name: string };
type Item = { id: string; item_code: string; item_name: string };
type Batch = { id: string; batch_number: string; item_name: string; available_quantity: string };
const endpoints: Record<View, string> = {
  Transfers: "/inventory/transfers/", Returns: "/inventory/returns/",
  Discrepancies: "/inventory/transfer-discrepancies/",
};
const title: Record<Action, string> = {
  dispatch: "Dispatch transfer", receive: "Receive transfer",
  return: "Record return", resolve: "Resolve discrepancy",
};
const human = (value?: string | null) => value ? value.replaceAll("_", " ") : "—";
const short = (value?: string | null) => value ? value.slice(0, 8) : "—";
const messageFor = (e: unknown) => (e as ApiErrorEnvelope)?.error?.message || "The inventory request could not be completed.";

export function TransfersReturnsWorkspace({ permissions }: { permissions: readonly Permission[] }) {
  const can = (action: string) => permissions.some(p => p.module_code === "FR-INV" && p.resource_code === "stock" && p.action === action);
  const [view, setView] = useState<View>("Transfers");
  const [rows, setRows] = useState<Row[]>([]);
  const [stores, setStores] = useState<Option[]>([]);
  const [items, setItems] = useState<Option[]>([]);
  const [batches, setBatches] = useState<Option[]>([]);
  const [store, setStore] = useState("");
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [action, setAction] = useState<Action | null>(null);
  const [target, setTarget] = useState<Row | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [key, setKey] = useState(() => crypto.randomUUID());

  useEffect(() => {
    const controller = new AbortController();
    const opts = { signal: controller.signal };
    void apiRequestLive<Store[]>("/inventory/stores/?page_size=100", opts).then(r => {
      if (Array.isArray(r.data)) setStores(r.data.map(s => ({ id: s.id, label: s.store_code + " - " + s.name })));
    }).catch(() => {});
    void apiRequestLive<Item[]>("/inventory/items/?page_size=100", opts).then(r => {
      if (Array.isArray(r.data)) setItems(r.data.map(i => ({ id: i.id, label: i.item_code + " - " + i.item_name })));
    }).catch(() => {});
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ page_size: "50", page: String(page) });
    if (store && view === "Transfers") params.set("source_store_id", store);
    if (store && view === "Returns") params.set("store_id", store);
    setLoading(true); setError(""); setRows([]);
    void apiRequestLive<Row[]>(endpoints[view] + "?" + params, { signal: controller.signal }).then(r => {
      if (controller.signal.aborted) return;
      setRows(Array.isArray(r.data) ? r.data : []);
      setPages(Number(r.meta.pagination?.total_pages || 1));
    }).catch(e => { if (!controller.signal.aborted) setError(messageFor(e)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [view, store, page, revision]);

  const batchStore = action === "return" ? values.store_id : action === "dispatch" ? values.source_store_id : "";
  useEffect(() => {
    const controller = new AbortController();
    setBatches([]);
    if (!batchStore) return () => controller.abort();
    const params = new URLSearchParams({ store_id: batchStore, page_size: "100" });
    void apiRequestLive<Batch[]>("/inventory/batches/?" + params, { signal: controller.signal }).then(r => {
      if (!controller.signal.aborted && Array.isArray(r.data)) setBatches(r.data.map(b => ({
        id: b.id, label: (b.batch_number || short(b.id)) + " - " + b.item_name,
      })));
    }).catch(() => {});
    return () => controller.abort();
  }, [batchStore]);

  const name = (options: Option[], id?: string | null) => options.find(o => o.id === id)?.label || short(id);
  function open(next: Action, row: Row | null = null) {
    setAction(next); setTarget(row); setValues({}); setNotice(""); setKey(crypto.randomUUID());
  }
  function changeView(next: View) {
    setView(next); setStore(""); setPage(1); setAction(null); setNotice("");
  }
  function field(name: string, value: string) {
    setValues(v => ({ ...v, [name]: value, ...(["store_id", "source_store_id"].includes(name) ? { stock_batch_id: "" } : {}) }));
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!action || busy) return;
    let endpoint = "";
    let body: Record<string, unknown> = {};
    if (action === "dispatch") {
      if (values.source_store_id === values.destination_store_id) { setNotice("Choose different source and destination stores."); return; }
      endpoint = "/inventory/transfers/";
      body = { source_store_id: values.source_store_id, destination_store_id: values.destination_store_id,
        inventory_item_id: values.inventory_item_id, quantity: values.quantity, notes: values.notes || "",
        ...(values.stock_batch_id ? { stock_batch_id: values.stock_batch_id } : {}) };
    } else if (action === "receive" && target) {
      endpoint = "/inventory/transfers/" + target.id + "/receive/";
      body = { accepted_quantity: values.accepted_quantity || "0", damaged_quantity: values.damaged_quantity || "0",
        missing_quantity: values.missing_quantity || "0", notes: values.notes || "" };
      if (["accepted_quantity", "damaged_quantity", "missing_quantity"].reduce((sum, k) => sum + Number(values[k] || 0), 0) <= 0) {
        setNotice("Enter at least one receipt quantity."); return;
      }
    } else if (action === "return") {
      endpoint = "/inventory/returns/";
      body = { store_id: values.store_id, stock_batch_id: values.stock_batch_id, quantity: values.quantity,
        return_source: values.return_source || "department", disposition: values.disposition || "restock",
        reference_number: values.reference_number || "", reason: values.reason || "",
        ...(values.department_id ? { department_id: values.department_id } : {}),
        ...(values.original_movement_id ? { original_movement_id: values.original_movement_id } : {}) };
    } else if (action === "resolve" && target) {
      endpoint = "/inventory/transfer-discrepancies/" + target.id + "/resolve/";
      body = { resolution: values.resolution, investigation_reference: values.investigation_reference, notes: values.notes || "" };
    }
    if (!endpoint) return;
    setBusy(true); setNotice("");
    try {
      await apiRequestLive(endpoint, { method: "POST", headers: { "Idempotency-Key": key }, body: JSON.stringify(body) });
      setAction(null); setTarget(null); setNotice("Operation completed. Records refreshed."); setRevision(v => v + 1);
    } catch (e) { setNotice(messageFor(e)); }
    finally { setBusy(false); }
  }
  const select = (label: string, keyName: string, options: Option[], initial = "Select an option", required = true) => <label>{label}
    <select required={required} value={values[keyName] || ""} onChange={e => field(keyName, e.target.value)}>
      <option value="">{initial}</option>{options.map(o => <option key={o.id} value={o.id}>{o.label}</option>)}
    </select></label>;
  const input = (label: string, keyName: string, type = "text", required = false) => <label>{label}
    <input type={type} required={required} min={type === "number" ? "0" : undefined} step={type === "number" ? "0.001" : undefined}
      value={values[keyName] || ""} onChange={e => field(keyName, e.target.value)} /></label>;
  const options = (values: string[]): Option[] => values.map(v => ({ id: v, label: human(v) }));
  const canDispatch = can("transfer") && can("update");
  const canReturn = can("reverse") && can("create");

  return <section className="inv-requests inv-transfer-workspace" aria-label="Transfers and returns">
    <header className="inv-overview-header">
      <div className="inv-header-title"><span className="inv-header-icon"><ArrowLeftRight size={23} aria-hidden="true" /></span>
        <div><div className="inv-eyebrow">Supply chain / Inventory</div><h2>Transfers & Returns</h2>
          <p>Track inter-store movements, returned stock and transfer discrepancies.</p></div>
      </div>
      <div className="inv-transfer-header-actions">
        {!action && view === "Transfers" && canDispatch && <button className="inv-primary" onClick={() => open("dispatch")}><Plus size={16} /> Dispatch transfer</button>}
        {!action && view === "Returns" && canReturn && <button className="inv-primary" onClick={() => open("return")}><Plus size={16} /> Record return</button>}
      </div>
    </header>
    <div className="inv-transfer-tabs" aria-label="Transfer record types">
      {(["Transfers", "Returns", "Discrepancies"] as View[]).map(v => <button key={v} aria-current={view === v ? "page" : undefined} onClick={() => changeView(v)}>{v}</button>)}
    </div>
    {action && <section className="inv-request-confirm" aria-label={title[action]}>
      <div className="inv-request-section-heading"><div><h3>{title[action]}</h3>
        {target && <p>Reference {target.transfer_number || short(target.transfer_id || target.id)}</p>}</div>
        <button className="inv-secondary" onClick={() => { setAction(null); setNotice(""); }}>Close</button></div>
      <form onSubmit={submit} className="inv-transfer-form">
        {action === "dispatch" && <>
          {select("Source store", "source_store_id", stores)}{select("Destination store", "destination_store_id", stores)}
          {select("Inventory item", "inventory_item_id", items)}{input("Quantity", "quantity", "number", true)}
          {select("Stock batch (optional)", "stock_batch_id", batches, "Automatic selection", false)}{input("Notes", "notes")}
        </>}
        {action === "receive" && <>
          {input("Accepted quantity", "accepted_quantity", "number")}{input("Damaged quantity", "damaged_quantity", "number")}
          {input("Missing quantity", "missing_quantity", "number")}{input("Notes", "notes")}
        </>}
        {action === "return" && <>
          {select("Store", "store_id", stores)}{select("Stock batch", "stock_batch_id", batches)}
          {input("Quantity", "quantity", "number", true)}
          {select("Return source", "return_source", options(["department", "pharmacy", "ot", "ward"]), "Choose source")}
          {select("Disposition", "disposition", options(["restock", "quarantine", "dispose"]), "Choose disposition")}
          {input("Department ID (optional)", "department_id")}{input("Original movement ID (optional)", "original_movement_id")}
          {input("Reference number", "reference_number")}{input("Reason", "reason")}
        </>}
        {action === "resolve" && <>
          {select("Resolution", "resolution", options(["return_to_source", "quarantine", "disposal"]))}
          {input("Investigation reference", "investigation_reference", "text", true)}{input("Notes", "notes")}
        </>}
        <div className="inv-filter-actions"><button type="submit" className="inv-primary" disabled={busy}>{busy ? "Submitting..." : title[action]}</button>
          <button type="button" className="inv-secondary" onClick={() => setAction(null)}>Cancel</button></div>
      </form>
    </section>}
    {notice && <p role="status" className="inv-notice">{notice}</p>}
    <div className="inv-panel inv-transfer-panel">
      <div className="inv-request-section-heading"><div><h3>{view}</h3><p>Records within your authorized store scope.</p></div>
        <button className="inv-secondary" onClick={() => setRevision(v => v + 1)}><RefreshCw size={14} /> Refresh</button></div>
      {view !== "Discrepancies" && <div className="inv-request-filters"><label>{view === "Transfers" ? "Source store" : "Store"}
        <select value={store} onChange={e => { setStore(e.target.value); setPage(1); }}><option value="">All authorized stores</option>
          {stores.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}</select></label></div>}
      {loading ? <p role="status" className="inv-request-empty">Loading records...</p> : error ? <p role="alert" className="inv-error">{error}</p>
        : !rows.length ? <div className="inv-request-empty"><ArrowLeftRight size={22} /><strong>No {view.toLowerCase()} recorded</strong><p>No records match your authorized scope.</p></div>
        : <div className="inv-table-scroll"><table className="inv-request-table">
          <thead><tr>{(view === "Transfers" ? ["Transfer", "Stores", "Item", "Quantity", "Status", "Action"]
            : view === "Returns" ? ["Return", "Store", "Batch", "Quantity", "Disposition"]
            : ["Transfer", "Type", "Quantity", "Status", "Action"]).map(h => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>{rows.map(r => <tr key={r.id}>{view === "Transfers" ? <>
            <td><strong>{r.transfer_number}</strong><small>{r.created_at?.slice(0, 10)}</small></td>
            <td>{name(stores, r.source_store_id)}<small>To {name(stores, r.destination_store_id)}</small></td>
            <td>{name(items, r.inventory_item_id)}</td><td>{r.quantity}<small>{r.outstanding_quantity} outstanding</small></td>
            <td><span className="inv-status">{human(r.status)}</span></td><td>{can("update") && ["dispatched", "partially_received"].includes(r.status || "") &&
              <button className="inv-secondary" onClick={() => open("receive", r)}>Receive</button>}</td>
          </> : view === "Returns" ? <>
            <td><strong>{r.return_number}</strong><small>{r.created_at?.slice(0, 10)}</small></td>
            <td>{name(stores, r.store_id)}</td><td>{short(r.stock_batch_id)}</td><td>{r.quantity}</td><td>{human(r.disposition)}</td>
          </> : <>
            <td>{short(r.transfer_id)}</td><td>{human(r.kind)}</td><td>{r.quantity}</td><td>{human(r.status)}</td>
            <td>{can("update") && r.status === "open" && <button className="inv-secondary" onClick={() => open("resolve", r)}>Resolve</button>}</td>
          </>}</tr>)}</tbody></table></div>}
      {pages > 1 && <div className="inv-filter-actions"><button className="inv-secondary" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>Previous</button>
        <span>Page {page} of {pages}</span><button className="inv-secondary" disabled={page >= pages} onClick={() => setPage(p => p + 1)}>Next</button></div>}
    </div>
  </section>;
}
