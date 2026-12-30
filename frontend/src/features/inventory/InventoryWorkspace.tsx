import "./inventoryDashboard.css";
import { TransfersReturnsWorkspace } from "./TransfersReturnsWorkspace";
import { StockVerificationWorkspace } from "./StockVerificationWorkspace";
import { Boxes, CircleAlert, Clock3, Filter, RotateCcw, RefreshCw, Wallet, PackageOpen, ClipboardList, Plus } from "lucide-react";
import { useInventoryOverviewText } from "./inventoryOverviewText";
import { DashboardMetric } from "@/components/shared/DashboardMetric";
import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { Card } from "@/components/ui/card";
import { apiRequestLive, apiUrl, type ApiErrorEnvelope } from "@/lib/api/client";
import {
  approveIssueRequest,
  cancelIssueRequest,
  rejectIssueRequest,
  createVerification,
  activateVerification,
  submitVerification,
  requestVerificationRecount,
  reviewVerification,
  type DepartmentIssueRequestRecord,
} from "./api";

type Overview = {
  as_of: string;
  period_from: string;
  period_to: string;
  store_valuation: { store_id: string; store_code: string; store_name: string; total_value_inr: string; reserved_value_inr: string; available_value_inr: string }[] | null;
  currency: string;
  kpis: {
    stock_valuation_inr: string | null;
    active_items: number;
    low_stock_items: number;
    out_of_stock_items?: number;
    expiring_batches: number;
    expired_batches?: number;
    incomplete_cost_batches?: number;
  };
  stock_movement_trend: { date: string; movement_count: number }[] | null;
  category_valuation: { category: string; value_inr: string }[] | null;
  stock_health: Record<string, number>;
  expiry_distribution: Record<string, number>;
  action_queue: Record<string, number | null>;
};
type StoreOption = { id: string; store_code: string; name: string };
type CategoryOption = { id: string; code: string; name: string };
type MovementPreview = { id: string; movement_number: string; movement_type: string; quantity_delta: string; occurred_at: string };
type Tab = "Overview" | "Stock register" | "Stock Requests" | "Transfers & Returns" | "Stock Verification" | "Stock Alerts" | "Reports";

const NAV_TABS: Tab[] = ["Overview", "Stock register", "Stock Requests", "Transfers & Returns", "Stock Verification", "Stock Alerts", "Reports"];
const healthColor = (name: string) => ({ healthy: "var(--nc-success)", "low stock": "var(--nc-warning)", "out of stock": "var(--nc-error)", unclassified: "var(--nc-muted)" } as Record<string, string>)[name] || "var(--nc-muted)";
const readable = (value: string) => value.replaceAll("_", " ");

function endpointFor(tab: Tab) {
  return ({
    "Stock register": "/inventory/batches/?page_size=50",
    "Stock Requests": "/inventory/requests/?page_size=50",
    "Transfers & Returns": "/inventory/transfers/?page_size=50",
    "Stock Verification": "/inventory/verifications/?page_size=50",
    "Stock Alerts": "/inventory/alerts/",
    "Reports": "/inventory/movements/?page_size=50",
  } as Partial<Record<Tab, string>>)[tab];
}

function Section({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  const t = useInventoryOverviewText();
  return (
    <Card className="inv-chart min-w-0 space-y-3 p-5">
      <h3>{t(title)}</h3>
      {note && <p className="text-xs text-muted-foreground">{t(note)}</p>}
      {children}
    </Card>
  );
}

function EmptyChart({ message = "No activity recorded for this reporting scope." }: { message?: string }) {
  return <div className="inv-empty">{message}</div>;
}

type InventoryPermission = { module_code: string; resource_code: string; action: string };

export function InventoryWorkspace({ activeTab = "Overview", permissions = [], section, onNavigateSection, currentUserId }: {
  activeTab?: string; permissions?: readonly InventoryPermission[]; section?: string | null; currentUserId?: string;
  onNavigateSection?: (section: Tab) => void;
}) {
  const t = useInventoryOverviewText();
  const can = (resource: string, action: string) => permissions.some(p =>
    p.module_code === "FR-INV" && p.resource_code === resource && p.action === action
  );
  const canViewRequests = can("issue_request", "view");
  const canIssueRequests = canViewRequests && can("issue_request", "approve") && can("stock", "update");
  const mappedTab: Tab = NAV_TABS.includes(section as Tab) && activeTab === "Stock"
    ? section as Tab : activeTab === "Stock" ? "Stock register" : activeTab === "Purchase orders" ? "Reports" : "Overview";
  const [tab, setTab] = useState<Tab>(mappedTab);
  const [draftPeriod, setDraftPeriod] = useState("30d");
  const [draftStore, setDraftStore] = useState("all");
  const [draftCategory, setDraftCategory] = useState("all");
  const [period, setPeriod] = useState("30d");
  const [store, setStore] = useState("all");
  const [category, setCategory] = useState("all");
  const [recordFilter, setRecordFilter] = useState("");
  const [requestAction, setRequestAction] = useState<{ label: string; id?: string; sequence: number } | null>(null);
  const [recordPage, setRecordPage] = useState(1);
  const [recordPages, setRecordPages] = useState(1);
  const [alertType, setAlertType] = useState("");
  const [detail, setDetail] = useState("");
  const [recentError, setRecentError] = useState("");
  const [recentLoading, setRecentLoading] = useState(false);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [recentMovements, setRecentMovements] = useState<MovementPreview[]>([]);
  const [stores, setStores] = useState<StoreOption[]>([]);
  const [categories, setCategories] = useState<CategoryOption[]>([]);
  const [records, setRecords] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);

  const query = useMemo(
    () => `store=${encodeURIComponent(store)}&period=${period}&category=${encodeURIComponent(category)}`,
    [store, period, category],
  );

  useEffect(() => setTab(mappedTab), [mappedTab]);

  useEffect(() => {
    const c = new AbortController();
    async function allPages<T>(path: string): Promise<T[]> {
      const rows: T[] = [];
      let page = 1;
      while (!c.signal.aborted) {
        const response = await apiRequestLive<T[]>(`${path}?page_size=100&page=${page}`, { signal: c.signal });
        rows.push(...response.data);
        if (!response.meta.pagination?.next) break;
        page += 1;
      }
      return rows;
    }
    void allPages<StoreOption>("/inventory/stores/").then(setStores).catch(() => {});
    void allPages<CategoryOption>("/inventory/categories/").then(setCategories).catch(() => {});
    return () => c.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    if (tab === "Transfers & Returns" || tab === "Stock Verification") { setLoading(false); return () => controller.abort(); }
    setLoading(true);
    const run = async () => {
      try {
        if (tab === "Overview") {
          setOverview(null);
          setRecentMovements([]);
          setRecentError("");
          setRecentLoading(true);
          const response = await apiRequestLive<Overview>(`/inventory/overview/?${query}`, { signal: controller.signal });
          if (!response.data?.kpis || !response.data.stock_health) throw new Error("Overview data is unavailable.");
          if (controller.signal.aborted) return;
          setOverview(response.data);
          if (response.data.stock_movement_trend === null) { setRecentLoading(false); setRecentError("Movement access is unavailable for this account."); return; }
          const recent = new URLSearchParams({ page_size: "8", date_from: response.data.period_from, date_to: response.data.period_to });
          if (store !== "all") recent.set("store_id", store);
          if (category !== "all") recent.set("category", category);
          void apiRequestLive<MovementPreview[]>(`/inventory/movements/?${recent}`, { signal: controller.signal })
            .then((result) => { if (!controller.signal.aborted) setRecentMovements(result.data); })
            .catch((e: ApiErrorEnvelope) => { if (!controller.signal.aborted) setRecentError(e.error?.message || "Recent activity is unavailable."); })
            .finally(() => { if (!controller.signal.aborted) setRecentLoading(false); });
        } else {
          const endpoint = endpointFor(tab);
          if (endpoint) {
            const params = new URLSearchParams(recordFilter);
            if (tab === "Stock Alerts") {
              if (alertType) params.set("alert_type", alertType);
              if (store !== "all") params.set("store_id", store);
              if (category !== "all") params.set("category", category);
            } else {
              params.set("page", String(recordPage));
              if (tab === "Stock register" && store !== "all") params.set("store_id", store);
            }
            const envelope = await apiRequestLive<unknown>(`${endpoint}${endpoint.includes("?") ? "&" : "?"}${params}`, { signal: controller.signal });
            const response = envelope.data;
            if (!controller.signal.aborted) setRecordPages(Number(envelope.meta.pagination?.total_pages || 1));
            const list = (value: unknown) => (Array.isArray(value) ? value : (value && typeof value === "object" && Array.isArray((value as { results?: unknown[] }).results) ? (value as { results: unknown[] }).results : value));
            setRecords(list(response && typeof response === "object" && "results" in response ? (response as { results: unknown }).results : response));
          }
        }
      } catch (e) {
        if (!controller.signal.aborted) {
          setError(((e as ApiErrorEnvelope)?.error?.message) || "Inventory data could not be loaded.");
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    void run();
    return () => controller.abort();
  }, [tab, query, refresh, recordFilter, store, category, recordPage, alertType]);

  const drill = (next: Tab, filter = "") => {
    setRequestAction(null);
    setDetail("");
    setRecordPage(1);
    setRecordFilter(filter);
    setTab(next);
    onNavigateSection?.(next);
  };

  function openRequestAction(label: string, id?: string) {
    setRequestAction(previous => ({ label, id, sequence: (previous?.sequence || 0) + 1 }));
    window.requestAnimationFrame(() => {
      const panel = document.getElementById("inventory-request-actions");
      panel?.scrollIntoView?.({ behavior: "smooth", block: "start" });
      panel?.querySelector<HTMLSelectElement>("select")?.focus({ preventScroll: true });
    });
  }

  const applyOverviewFilters = (e: FormEvent) => {
    e.preventDefault();
    setDetail("");
    setStore(draftStore);
    setCategory(draftCategory);
    setPeriod(draftPeriod);
  };

  const clearOverviewFilters = () => {
    setDetail("");
    setDraftStore("all");
    setDraftCategory("all");
    setDraftPeriod("30d");
    setStore("all");
    setCategory("all");
    setPeriod("30d");
  };

  const stockHealthRows = useMemo(
    () => Object.entries(overview?.stock_health || {}).map(([name, value]) => ({ name: readable(name), value })),
    [overview],
  );
  const expiryRows = useMemo(
    () => Object.entries(overview?.expiry_distribution || {}).map(([name, value]) => ({ name: readable(name), value })),
    [overview],
  );
  const valuationRows = useMemo(
    () => (overview?.category_valuation || []).map((row) => ({ name: row.category, value: Number(row.value_inr) })),
    [overview],
  );

  const priorityRows: { label: string; count: number | undefined; detail: string }[] = [
    { label: "Out-of-stock items", count: overview?.kpis.out_of_stock_items, detail: "health:out_of_stock" },
    { label: "Low-stock items", count: overview?.kpis.low_stock_items, detail: "health:low_stock" },
    { label: "Expired batches", count: overview?.kpis.expired_batches, detail: "expiry:expired" },
    { label: "Expiring batches (0-30 days)", count: overview?.kpis.expiring_batches, detail: "expiry:0_30_days" },
    { label: "Quarantined batches", count: overview?.action_queue.quarantined_batches ?? undefined, detail: "queue:quarantine" },
    { label: "Pending departmental requests", count: overview?.action_queue.pending_stock_requests ?? undefined, detail: "queue:requests" },
    { label: "Transfers awaiting receipt", count: overview?.action_queue.transfers_awaiting_receipt ?? undefined, detail: "queue:transfers" },
    { label: "Pending stock verification", count: overview?.action_queue.pending_verifications ?? undefined, detail: "queue:verifications" },
    { label: "Adjustments awaiting approval", count: overview?.action_queue.adjustments_awaiting_approval ?? undefined, detail: "queue:adjustments" },
  ];

  return (
    <section className={`inv-workspace ${tab === "Overview" ? "inv-overview" : tab === "Stock Requests" || tab === "Stock register" || tab === "Transfers & Returns" || tab === "Stock Verification" ? "inv-request-screen" : ""}`} aria-label="Inventory management">
      <nav aria-label="Inventory sections" className="inv-navigation flex flex-wrap gap-2">
        {NAV_TABS.map((item) => {
          const active = tab === item;
          return (
            <button
              key={item}
              type="button"
              aria-current={active ? "page" : undefined}
              onClick={() => drill(item)}
              className={`rounded-lg border px-4 py-2 text-sm font-medium focus-visible:ring-2 ${active ? "bg-teal-700 text-white" : "bg-background text-foreground hover:bg-accent"}`}
            >
              {t(item)}
            </button>
          );
        })}
      </nav>

      {tab === "Overview" && (
        <>
          <header className="inv-overview-header">
            <div className="inv-header-title">
              <span className="inv-header-icon" aria-hidden="true"><Boxes size={23} /></span>
              <div>
                <div className="inv-eyebrow">{t('Supply chain / Inventory')}</div>
                <h2>{t('Inventory at a glance')}</h2>
                <p>{t('Monitor stock levels, valuation and operational priorities across your authorized stores.')}</p>
              </div>
            </div>
            {canViewRequests && <button type="button" className="inv-primary" onClick={() => drill("Stock Requests")}><PackageOpen size={16} aria-hidden="true" /> {t("Department requests")}</button>}
          </header>
          <section className="inv-filter-panel" aria-label="Inventory reporting filters">
            <div className="inv-filter-heading"><Filter size={16} aria-hidden="true" /><h3>{t('Reporting filters')}</h3></div>
            <form onSubmit={applyOverviewFilters} className="inv-filter-toolbar">
              <label>{t("Store")}
                <select aria-label={t('Store')} value={draftStore} onChange={(e) => setDraftStore(e.target.value)}>
                  <option value="all">{t('All authorized stores')}</option>
                  {stores.map((s) => <option key={s.id} value={s.id}>{s.store_code} — {s.name}</option>)}
                </select>
              </label>
              <label>{t("Category")}
                <select aria-label={t('Category')} value={draftCategory} onChange={(e) => setDraftCategory(e.target.value)}>
                  <option value="all">{t('All categories')}</option>
                  {categories.map((c) => <option key={c.id} value={c.name}>{c.code} — {c.name}</option>)}
                </select>
              </label>
              <label>{t("Reporting period")}
                <select aria-label={t("Period")} value={draftPeriod} onChange={(e) => setDraftPeriod(e.target.value)}>
                  <option value="7d">{t("Last 7 days")}</option>
                  <option value="30d">{t("Last 30 days")}</option>
                  <option value="90d">{t("Last 90 days")}</option>
                  <option value="365d">{t("Last 365 days")}</option>
                </select>
              </label>
              <div className="inv-filter-actions">
                <button type="submit" className="inv-primary">{t('Apply')}</button>
                <button type="button" className="inv-secondary" onClick={clearOverviewFilters}><RotateCcw size={14} aria-hidden="true" /> {t("Reset")}</button>
                <button type="button" className="inv-secondary" disabled={loading} onClick={() => setRefresh((x) => x + 1)}><RefreshCw size={14} aria-hidden="true" /> {t("Refresh")}</button>
              </div>
            </form>
            <p className="inv-applied" aria-live="polite">
              <strong>{t('Applied scope')}</strong>
              <span>{store === "all" ? t("All authorized stores") : stores.find((s) => s.id === store)?.name || store}</span>
              <span>{category === "all" ? t("All categories") : category}</span>
              <span>Last {period.replace("d", "")} days · Asia/Kolkata</span>
            </p>
          </section>

          {loading ? (
            <Card className="p-6" role="status">Loading live inventory analytics…</Card>
          ) : error ? (
            <Card className="inv-error" role="alert">
              {error.includes("no active inventory store assignments")
                ? "Inventory analytics are restricted until this account is assigned to an authorized store."
                : error}
              <button type="button" className="ml-3 underline" onClick={() => setRefresh((x) => x + 1)}>Retry</button>
            </Card>
          ) : overview && (
            <>
              <div className="inv-metric-grid" aria-label="Inventory key indicators">
                <DashboardMetric label={t('Stock valuation')} value={overview.kpis.stock_valuation_inr === null ? "Unavailable" : `INR ${overview.kpis.stock_valuation_inr}`} icon={<Wallet size={19} />} action={t('View valuation report')} onClick={() => setDetail("valuation")} />
                <DashboardMetric label={t('Active items')} value={overview.kpis.active_items} icon={<Boxes size={19} />} action={t('Manage items & requests')} onClick={() => setDetail("active_items")} />
                <DashboardMetric label={t('Low-stock items')} value={overview.kpis.low_stock_items} icon={<CircleAlert size={19} />} action={t('View reorder alerts')} tone="warning" onClick={() => setDetail("health:low_stock")} />
                <DashboardMetric label={t('Out-of-stock items')} value={overview.kpis.out_of_stock_items ?? "Unavailable"} icon={<PackageOpen size={19} />} action={t('View stock availability')} tone="danger" onClick={() => setDetail("health:out_of_stock")} />
              </div>
              <div className="inv-context-line">
                <span><Clock3 size={14} aria-hidden="true" /> {t("Expiring batches")} <strong>{overview.kpis.expiring_batches}</strong></span>
                <button type="button" onClick={() => setDetail("expiry:0_30_days")}>{t('Inspect FEFO batches')}</button>
                <button type="button" onClick={() => setDetail("expiry:expired")}>Expired: {overview.kpis.expired_batches ?? "Unavailable"}</button>
              </div>
              {Boolean(overview.kpis.incomplete_cost_batches) && <p role="status" className="inv-notice">{overview.kpis.incomplete_cost_batches} batches missing unit cost</p>}
              {detail && <DashboardDetail detail={detail} query={query} onClose={() => setDetail("")} />}
              <div className="grid gap-4 xl:grid-cols-2">
                <Section title="Stock movement trend" note="Daily ledger movements across receipts, issues, transfers and returns.">
                  {overview.stock_movement_trend?.length ? (
                    <>
                      <ResponsiveContainer width="100%" height={240}>
                        <BarChart accessibilityLayer data={overview.stock_movement_trend}>
                          <CartesianGrid strokeDasharray="3 3" />
                          <XAxis dataKey="date" tick={{ fontSize: 11 }} tickFormatter={(date: string) => date.slice(5)} />
                          <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                          <Tooltip />
                          <Legend />
                          <Bar dataKey="movement_count" name="Movements" fill="var(--nc-primary)" maxBarSize={18} radius={[3, 3, 0, 0]} />
                        </BarChart>
                      </ResponsiveContainer>
                      <details>
                        <summary>{t('View daily movement counts')}</summary>
                        <div className="mt-2 max-h-52 overflow-auto">
                          {overview.stock_movement_trend.map((r) => (
                            <button key={r.date} type="button" onClick={() => setDetail(`movement:${r.date}`)} className="flex w-full justify-between border-t py-1.5 text-xs hover:bg-accent">
                              <span>{r.date}</span><strong>{r.movement_count}</strong>
                            </button>
                          ))}
                        </div>
                      </details>
                    </>
                  ) : <EmptyChart message={overview.stock_movement_trend === null ? "Movement access is unavailable for this account." : undefined} />}
                </Section>

                <Section title="Stock valuation by category (INR)" note="Canonical backend batch valuation (quantity on hand × unit cost).">
                  {valuationRows.length ? (
                    <>
                      <ResponsiveContainer width="100%" height={240}>
                        <BarChart accessibilityLayer data={valuationRows} layout="vertical">
                          <CartesianGrid strokeDasharray="3 3" />
                          <XAxis type="number" tick={{ fontSize: 11 }} />
                          <YAxis type="category" dataKey="name" width={120} tick={{ fontSize: 11 }} />
                          <Tooltip />
                          <Bar dataKey="value" name="Valuation (INR)" fill="var(--nc-primary)">
                            {valuationRows.map((r) => <Cell key={r.name} onClick={() => setDetail(`category:${r.name}`)} style={{ cursor: "pointer" }} />)}
                          </Bar>
                        </BarChart>
                      </ResponsiveContainer>
                      <details>
                        <summary>{t('View category valuation breakdown')}</summary>
                        <ul className="mt-2 space-y-1">
                          {valuationRows.map((r) => (
                            <li key={r.name}>
                              <button type="button" onClick={() => setDetail(`category:${r.name}`)} className="flex w-full justify-between rounded p-1.5 text-xs hover:bg-accent">
                                <span>{r.name}</span><strong>₹{r.value.toFixed(2)}</strong>
                              </button>
                            </li>
                          ))}
                        </ul>
                      </details>
                    </>
                  ) : <EmptyChart message={overview.category_valuation === null ? "Valuation access is unavailable for this account." : undefined} />}
                </Section>

                <Section title="Stock availability distribution" note="Store-item availability compared against configured reorder levels.">
                  {stockHealthRows.some((r) => r.value > 0) ? (
                    <>
                      <ResponsiveContainer width="100%" height={240}>
                        <PieChart accessibilityLayer>
                          <Pie data={stockHealthRows} dataKey="value" nameKey="name" innerRadius={52} outerRadius={82} paddingAngle={3}>
                            {stockHealthRows.map((row) => <Cell key={row.name} fill={healthColor(row.name)} onClick={() => setDetail(`health:${row.name.replaceAll(" ", "_")}`)} style={{ cursor: "pointer" }} />)}
                          </Pie>
                          <Tooltip />
                          <Legend />
                        </PieChart>
                      </ResponsiveContainer>
                      <details>
                        <summary>{t('View availability counts')}</summary>
                        <ul className="mt-2 space-y-1">
                          {stockHealthRows.map((r) => (
                            <li key={r.name}>
                              <button type="button" onClick={() => setDetail(`health:${r.name.replaceAll(" ", "_")}`)} className="flex w-full justify-between rounded p-1.5 text-xs hover:bg-accent">
                                <span>{r.name}</span><strong>{r.value}</strong>
                              </button>
                            </li>
                          ))}
                        </ul>
                      </details>
                    </>
                  ) : <EmptyChart />}
                </Section>

                <Section title="Batch expiry distribution" note="Positive on-hand batches grouped by expiry date (IST).">
                  {expiryRows.some((r) => r.value > 0) ? (
                    <>
                      <ResponsiveContainer width="100%" height={240}>
                        <BarChart accessibilityLayer data={expiryRows}>
                          <CartesianGrid strokeDasharray="3 3" />
                          <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                          <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                          <Tooltip />
                          <Bar dataKey="value" name="Batches" fill="var(--nc-primary)">
                            {expiryRows.map((r) => <Cell key={r.name} onClick={() => setDetail(`expiry:${r.name.replaceAll(" ", "_")}`)} style={{ cursor: "pointer" }} />)}
                          </Bar>
                        </BarChart>
                      </ResponsiveContainer>
                      <details>
                        <summary>{t('View expiry bucket counts')}</summary>
                        <ul className="mt-2 space-y-1">
                          {expiryRows.map((r) => (
                            <li key={r.name}>
                              <button type="button" onClick={() => setDetail(`expiry:${r.name.replaceAll(" ", "_")}`)} className="flex w-full justify-between rounded p-1.5 text-xs hover:bg-accent">
                                <span>{r.name}</span><strong>{r.value}</strong>
                              </button>
                            </li>
                          ))}
                        </ul>
                      </details>
                    </>
                  ) : <EmptyChart />}
                </Section>
              </div>

              <Section title="Stock valuation by store" note="Current batch valuation in INR across the applied scope.">
                {overview.store_valuation === null ? <EmptyChart message="Valuation access is unavailable for this account." /> : overview.store_valuation.length ? <div className="inv-table-scroll"><table className="w-full text-left text-sm"><thead><tr><th>{t('Store')}</th><th>Total</th><th>Reserved</th><th>Available</th></tr></thead><tbody>
                  {overview.store_valuation.map((row) => <tr key={row.store_id}><td><button type="button" className="underline" onClick={() => {
                    setStore(row.store_id); setDraftStore(row.store_id); setDetail("valuation");
                  }}>{row.store_code} - {row.store_name}</button></td><td>INR {row.total_value_inr}</td><td>INR {row.reserved_value_inr}</td><td>INR {row.available_value_inr}</td></tr>)}
                </tbody></table></div> : <EmptyChart message="No store valuation is available for this scope." />}
              </Section>
              <div className="grid gap-4 xl:grid-cols-2">
                <Card className="inv-panel p-5">
                  <h3 className="text-base font-semibold">{t('Priority attention')}</h3>
                  <p className="mt-1 text-xs text-muted-foreground">Current outstanding inventory work and safety alerts across authorized stores.</p>
                  <div className="mt-3 space-y-2">
                    {priorityRows.map((item) => (
                      <button
                        key={t(item.label)}
                        type="button"
                        onClick={() => setDetail(item.detail)}
                        className="flex w-full items-center justify-between gap-3 rounded-lg border border-line p-3 text-left transition hover:bg-accent"
                      >
                        <span className="text-sm font-medium">{t(item.label)}</span>
                        <strong className="text-sm">{item.count !== undefined ? item.count : "Unavailable"}</strong>
                      </button>
                    ))}
                  </div>
                </Card>

                <Card className="inv-panel p-5">
                  <h3 className="text-base font-semibold">{t('Recent stock activity')}</h3>
                  <p className="mt-1 text-xs text-muted-foreground">Latest immutable ledger postings in your authorized store scope.</p>
                  {recentLoading ? <p role="status">Loading recent activity...</p> : recentError ? <p role="alert" className="inv-error">{recentError}</p> : recentMovements.length ? (
                    <ul className="mt-3 max-h-96 space-y-2 overflow-auto">
                      {recentMovements.map((mov) => (
                        <li key={mov.id}>
                          <button
                            type="button"
                            onClick={() => setDetail(`movement-id:${mov.id}`)}
                            className="w-full rounded-lg border border-line p-3 text-left transition hover:bg-accent"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-semibold">{mov.movement_number}</span>
                              <span className="inv-status inv-status-info">{readable(mov.movement_type)}</span>
                            </div>
                            <div className="mt-1 flex items-center justify-between text-xs text-muted-foreground">
                              <span>Qty delta: {mov.quantity_delta}</span>
                              <time dateTime={mov.occurred_at}>
                                {new Date(mov.occurred_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })} IST
                              </time>
                            </div>
                          </button>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <div className="inv-empty mt-4">No recent stock movements in this authorized scope.</div>
                  )}
                </Card>
              </div>
            </>
          )}
        </>
      )}

      {activeTab === "Purchase orders" ? (
        <PurchaseOrdersPanel />
      ) : tab === "Stock Verification" ? (
        <StockVerificationWorkspace permissions={permissions} currentUserId={currentUserId} />
      ) : tab === "Transfers & Returns" ? (
        <TransfersReturnsWorkspace permissions={permissions} />
      ) : tab !== "Overview" && (
        <div className={tab === "Stock Requests" || tab === "Stock register" ? "inv-requests" : "grid gap-5 xl:grid-cols-[1.45fr_1fr]"}>
          {tab === "Stock register" && <header className="inv-overview-header">
            <div className="inv-header-title"><span className="inv-header-icon" aria-hidden="true"><Boxes size={23} /></span>
              <div><div className="inv-eyebrow">Supply chain / Inventory</div><h2>{t("Stock register")}</h2>
                <p>Inspect recorded stock batches and available quantities in your authorized stores.</p></div>
            </div>
          </header>}
          {tab === "Stock Requests" && <header className="inv-overview-header">
            <div className="inv-header-title">
              <span className="inv-header-icon" aria-hidden="true"><ClipboardList size={23} /></span>
              <div><div className="inv-eyebrow">Supply chain / Inventory</div><h2>{t("Stock Requests")}</h2>
                <p>{t('Review departmental requisitions and manage authorized stock issues.')}</p></div>
            </div>
            {can("issue_request", "create") && <button type="button" className="inv-primary" onClick={() => openRequestAction("Create departmental request")}><Plus size={16} aria-hidden="true" /> {t('New request')}</button>}
          </header>}
          <Card className="inv-panel min-h-[28rem] space-y-4 p-6">
            {tab === "Stock register" ? <div className="inv-request-section-heading">
              <div><h3>Stock batches</h3><p>Current batch balances and expiry dates.</p></div>
              <button type="button" className="inv-secondary" onClick={() => setRefresh(x => x + 1)}><RefreshCw size={14} aria-hidden="true" /> {t("Refresh")}</button>
            </div> : tab === "Stock Requests" ? <div className="inv-request-section-heading">
              <div><h3>{t('Department requests')}</h3><p>{t('Requests within your authorized store and department scope.')}</p></div>
              <button type="button" className="inv-secondary" onClick={() => setRefresh(x => x + 1)}><RefreshCw size={14} aria-hidden="true" /> {t('Refresh')}</button>
            </div> : <div className="inv-heading">
              <div>
                <div className="inv-eyebrow">INVENTORY OPERATIONS</div>
                <h2>{tab}</h2>
                <p>Review authorized records and process controlled workflows. All balances reconcile with the immutable ledger.</p>
              </div>
              <button type="button" className="inv-secondary" onClick={() => setRefresh((x) => x + 1)}>{t('Refresh')}</button>
            </div>}
            {tab === "Stock Requests" && <div className="inv-request-filters">
              <label>{t("Status")}
                <select aria-label={t("Status")} value={new URLSearchParams(recordFilter).get("status") || ""} onChange={e => {
                  const params = new URLSearchParams(recordFilter);
                  if (e.target.value) params.set("status", e.target.value); else params.delete("status");
                  setRecordFilter(params.toString()); setRecordPage(1);
                }}>
                  <option value="">{t('All statuses')}</option>
                  {["submitted", "approved", "partially_issued", "issued", "rejected", "cancelled"].map(status => <option key={status} value={status}>{readable(status)}</option>)}
                </select>
              </label>
              {recordFilter && <button type="button" className="inv-secondary" onClick={() => { setRecordFilter(""); setRecordPage(1); }}>{t('Reset')}</button>}
            </div>}
            {tab === "Stock register" && <div className="inv-request-filters"><label>Store
              <select aria-label="Stock register store" value={store} onChange={e => { setStore(e.target.value); setRecordPage(1); }}>
                <option value="all">All authorized stores</option>
                {stores.map(s => <option key={s.id} value={s.id}>{s.store_code} � {s.name}</option>)}
              </select></label></div>}
            {tab === "Stock Alerts" && <label className="grid gap-1 text-sm">Alert type
              <select value={alertType} onChange={(e) => setAlertType(e.target.value)}>
                <option value="">All alerts</option><option value="low_stock">Low stock</option><option value="maximum">Maximum level</option>
                <option value="expired">Expired</option><option value="expiring">Expiring</option><option value="quarantined">Quarantined</option>
              </select>
            </label>}
            {tab === "Reports" ? (
              <ReportsPanel />
            ) : loading ? (
              <div role="status" className="inv-empty">Loading authorized records…</div>
            ) : error ? (
              <p role="alert" className="inv-error">
                {error.includes("no active inventory store assignments")
                  ? "Inventory records are unavailable until an administrator assigns this account to an authorized store."
                  : error}
              </p>
            ) : (
              <>{tab === "Stock Requests" && canViewRequests
                ? <DepartmentRequestsPanel rows={Array.isArray(records) ? records as DepartmentIssueRequestRecord[] : []}
                    canIssue={canIssueRequests} canApprove={can("issue_request", "approve") && can("stock", "update")}
                    canReject={can("issue_request", "reject") && can("stock", "update")}
                    canCancel={can("issue_request", "cancel") || can("issue_request", "update") || can("stock", "update")}
                    onAction={openRequestAction} onSuccess={() => setRefresh(x => x + 1)} />
                : tab === "Stock register" ? <StockRegisterPanel rows={Array.isArray(records) ? records as StockRegisterRow[] : []} /> : <Data value={records} />}{tab !== "Stock Alerts" && recordPages > 1 && <div className="flex items-center gap-3">
                <button className="inv-secondary" disabled={recordPage <= 1} onClick={() => setRecordPage(recordPage - 1)}>Previous</button>
                <span>Page {recordPage} of {recordPages}</span>
                <button className="inv-secondary" disabled={recordPage >= recordPages} onClick={() => setRecordPage(recordPage + 1)}>Next</button>
              </div>}</>
            )}
          </Card>
          {tab !== "Stock register" && <OperationPanel tab={tab} requestAction={tab === "Stock Requests" ? requestAction : null} onSuccess={() => setRefresh((x) => x + 1)} />}
        </div>
      )}
    </section>
  );
}

function DashboardDetail({ detail, query, onClose }: { detail: string; query: string; onClose: () => void }) {
  const [page, setPage] = useState(1);
  const [result, setResult] = useState<{ count: number; results: unknown[] } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { setPage(1); }, [detail, query]);
  useEffect(() => {
    const controller = new AbortController();
    setResult(null); setError("");
    const params = new URLSearchParams(query);
    params.set("detail", detail); params.set("page", String(page));
    void apiRequestLive<{ count: number; results: unknown[] }>(`/inventory/overview/?${params}`, { signal: controller.signal })
      .then((r) => { if (!controller.signal.aborted) setResult(r.data); })
      .catch((e: ApiErrorEnvelope) => { if (!controller.signal.aborted) setError(e.error?.message || "Details unavailable."); });
    return () => controller.abort();
  }, [detail, query, page]);
  return <Card className="inv-panel space-y-3 p-5">
    <div className="inv-heading"><h3 className="font-semibold">Details - {readable(detail)}</h3><button type="button" className="inv-secondary" onClick={onClose}>Close details</button></div>
    {error ? <p role="alert" className="inv-error">{error}</p> : !result ? <p role="status">Loading details...</p> : <>
      <p className="text-xs text-muted-foreground">{result.count} matching records</p><Data value={result.results} />
      <div className="flex gap-2"><button className="inv-secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button><button className="inv-secondary" disabled={page * 50 >= result.count} onClick={() => setPage(page + 1)}>Next</button></div>
    </>}
  </Card>;
}

function Data({ value }: { value: unknown }) {
  if (value == null) return <div className="inv-empty">Loading authorized records…</div>;
  if (Array.isArray(value) && value.length === 0) {
    return <div className="inv-empty">No authorized records are available for the current scope.</div>;
  }
  if (Array.isArray(value)) {
    return (
      <div className="inv-table-panel">
        <div className="inv-table-scroll">
          <table>
            <thead>
              <tr>
                <th>Record</th>
                <th>Details</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {value.map((record, index) => {
                const item = record as Record<string, unknown>;
                const title = String(item.item_name || item.record_number || item.request_number || item.transfer_number || item.verification_number || item.adjustment_number || item.movement_number || item.store_code || item.name || `Record ${index + 1}`);
                const subtitle = String(item.item_code || item.batch_number || item.movement_type || item.verification_type || "");
                const status = String(item.status || item.movement_type || "active");
                const tone = ["completed", "approved", "verified", "issued", "available"].includes(status)
                  ? "inv-status-ok"
                  : ["submitted", "pending_approval", "dispatched", "partially_received", "recount_required"].includes(status)
                    ? "inv-status-warn"
                    : "";
                return (
                  <tr key={String(item.id || index)}>
                    <td>
                      <span className="block font-semibold">{title}</span>
                      {subtitle && <span className="text-xs text-muted-foreground">{subtitle}</span>}
                    </td>
                    <td>
                      <details>
                        <summary className="cursor-pointer text-xs text-teal-700 underline">Inspect fields</summary>
                        <dl className="mt-2 grid gap-2 text-xs sm:grid-cols-2">
                          {Object.entries(item).filter(([k]) => k !== "id").map(([k, entry]) => (
                            <div key={k}>
                              <dt className="font-semibold uppercase text-muted-foreground">{k.replaceAll("_", " ")}</dt>
                              <dd className="break-words">{entry == null ? "—" : typeof entry === "object" ? JSON.stringify(entry) : String(entry)}</dd>
                            </div>
                          ))}
                        </dl>
                      </details>
                    </td>
                    <td><span className={`inv-status ${tone}`}>{readable(status)}</span></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    );
  }
  if (typeof value === "object" && value) {
    return (
      <div className="grid gap-3 sm:grid-cols-2">
        {Object.entries(value as Record<string, unknown>).map(([key, entry]) => (
          <div key={key} className="rounded-xl border border-line bg-background p-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{key.replaceAll("_", " ")}</p>
            {Array.isArray(entry) ? (
              <p className="mt-2 text-2xl font-semibold">{entry.length}<span className="ml-2 text-sm font-normal text-muted-foreground">records</span></p>
            ) : (
              <p className="mt-2 break-words text-sm">{entry == null ? "—" : typeof entry === "object" ? JSON.stringify(entry) : String(entry)}</p>
            )}
          </div>
        ))}
      </div>
    );
  }
  return <p className="rounded-xl border border-line bg-background p-4 text-sm">{String(value)}</p>;
}

function DepartmentRequestsPanel({ rows, canIssue, canApprove, canReject, canCancel, onAction, onSuccess }: {
  rows: DepartmentIssueRequestRecord[]; canIssue: boolean; canApprove: boolean; canReject: boolean; canCancel: boolean;
  onAction: (label: string, id?: string) => void; onSuccess: () => void;
}) {
  const t = useInventoryOverviewText();
  const [selected, setSelected] = useState<DepartmentIssueRequestRecord | null>(null);
  const [storeOptions, setStoreOptions] = useState<StoreOption[]>([]);
  const [itemOptions, setItemOptions] = useState<{ id: string; item_code: string; item_name?: string; name?: string }[]>([]);
  const [departments, setDepartments] = useState<{ id: string; name: string }[]>([]);
  const [quantity, setQuantity] = useState("");
  const [notes, setNotes] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [key, setKey] = useState(() => crypto.randomUUID());
  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    void apiRequestLive<StoreOption[]>("/inventory/stores/?page_size=100", options).then(r => setStoreOptions(r.data)).catch(() => {});
    void apiRequestLive<{ id: string; item_code: string; item_name?: string; name?: string }[]>("/inventory/items/?page_size=100", options).then(r => setItemOptions(r.data)).catch(() => {});
    void apiRequestLive<{ id: string; name: string }[]>("/admin/departments/?page_size=100", options).then(r => setDepartments(r.data)).catch(() => {});
    return () => controller.abort();
  }, []);
  const storeName = (id: string) => { const s = storeOptions.find(x => x.id === id); return s ? `${s.store_code} · ${s.name}` : "Store details unavailable"; };
  const itemName = (id: string) => { const i = itemOptions.find(x => x.id === id); return i ? `${i.item_code} · ${i.item_name || i.name || ""}` : "Item details unavailable"; };
  const departmentName = (id?: string | null) => id ? departments.find(x => x.id === id)?.name || `Department ${id.slice(0, 8)}` : "Department unavailable";
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!selected || !canIssue || busy) return;
    setBusy(true);
    try {
      const result = await apiRequestLive<{ id: string }>("/inventory/issues/", {
        method: "POST", headers: { "Idempotency-Key": key },
        body: JSON.stringify({ issue_request_id: selected.id, store_id: selected.store_id,
          inventory_item_id: selected.inventory_item_id, quantity: Number(quantity), reason: notes }),
      });
      setMessage(`Issue requested stock completed (${result.data.id}).`);
      setSelected(null); setKey(crypto.randomUUID()); onSuccess();
    } catch (e) { setMessage((e as ApiErrorEnvelope)?.error?.message || "Issue could not be completed."); }
    finally { setBusy(false); }
  };
  return <div className="inv-request-list">
    {rows.length ? <div className="inv-table-scroll"><table className="inv-request-table">
      <thead><tr><th>{t('Request')}</th><th>{t('Department / item')}</th><th>{t('Quantity')}</th><th>{t('Status')}</th><th>{t('Actions')}</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.id}>
        <td><strong>{row.request_number}</strong><small>{storeName(row.store_id)}</small>{row.priority === "urgent" && <span className="inv-status inv-status-warn">{t("Urgent")}</span>}</td>
        <td title={row.requesting_department_id}><strong>{departmentName(row.requesting_department_id)}</strong><small>{itemName(row.inventory_item_id)}</small></td>
        <td className="inv-quantity"><strong>{row.requested_quantity}</strong><small>{row.issued_quantity} issued</small></td>
        <td><span className={`inv-status ${row.status === "issued" ? "inv-status-ok" : ["submitted", "partially_issued"].includes(row.status) ? "inv-status-warn" : ""}`}>{t(readable(row.status))}</span></td>
        <td><div className="inv-row-actions">
          {row.status === "submitted" && canApprove && <button type="button" onClick={() => onAction("Approve request", row.id)}>{t('Approve')}</button>}
          {row.status === "submitted" && canReject && <button type="button" onClick={() => onAction("Reject request", row.id)}>{t('Reject')}</button>}
          {["submitted", "approved"].includes(row.status) && canCancel && <button type="button" onClick={() => onAction("Cancel request", row.id)}>{t('Cancel')}</button>}
          {canIssue && ["submitted", "approved", "partially_issued"].includes(row.status) && <button type="button" onClick={() => {
            setSelected(row); setQuantity(String(Number(row.requested_quantity) - Number(row.issued_quantity || 0)));
            setNotes(""); setMessage(""); setKey(crypto.randomUUID());
          }}>{t('Issue stock')}</button>}
        </div></td>
      </tr>)}</tbody>
    </table></div> : <div className="inv-request-empty"><ClipboardList size={23} aria-hidden="true" /><strong>{t('No department requests')}</strong><p>{t('No authorized requests match the current status filter.')}</p></div>}
    {selected && canIssue && <form onSubmit={submit} className="inv-request-confirm">
      <h3>Issue requested stock</h3><p>{selected.request_number} · {storeName(selected.store_id)} · {itemName(selected.inventory_item_id)}</p>
      <div className="inv-request-fields">
        <label>Quantity to issue *<input type="number" required min="0.001" step="0.001" value={quantity} onChange={e => setQuantity(e.target.value)} /></label>
        <label>Issue notes<input value={notes} onChange={e => setNotes(e.target.value)} /></label>
      </div>
      <div className="inv-filter-actions"><button type="submit" className="inv-primary" disabled={busy}>{busy ? "Submitting…" : "Confirm Issue requested stock"}</button>
      <button type="button" className="inv-secondary" onClick={() => setSelected(null)}>{t('Cancel')}</button></div>
    </form>}
    {message && <p role="status" className="inv-notice">{message}</p>}
  </div>;
}


type StockRegisterRow = {
  id: string; item_code: string; item_name: string; store_code: string; store_name: string;
  batch_number: string; expiry_date: string | null; quantity_on_hand: string;
  reserved_quantity: string; available_quantity: string; status: string;
};

function StockRegisterPanel({ rows }: { rows: StockRegisterRow[] }) {
  if (!rows.length) return <div className="inv-request-empty"><Boxes size={23} aria-hidden="true" /><strong>No stock batches</strong><p>No authorized batches match this scope.</p></div>;
  return <div className="inv-request-table-wrap"><table className="inv-request-table">
    <thead><tr><th>Item</th><th>Store</th><th>Batch</th><th>On hand</th><th>Reserved</th><th>Available</th><th>Expiry</th><th>Status</th></tr></thead>
    <tbody>{rows.map(row => <tr key={row.id}>
      <td><strong>{row.item_name}</strong><div>{row.item_code}</div></td><td>{row.store_code} � {row.store_name}</td>
      <td>{row.batch_number || "�"}</td><td>{row.quantity_on_hand}</td><td>{row.reserved_quantity}</td>
      <td>{row.available_quantity}</td><td>{row.expiry_date || "�"}</td><td>{readable(row.status)}</td>
    </tr>)}</tbody>
  </table></div>;
}

type Operation = { label: string; endpoint: string; method?: "POST" | "PATCH"; fields: { name: string; label: string; required?: boolean }[] };
const operations: Record<Exclude<Tab, "Overview" | "Stock register">, Operation[]> = {
  "Stock Requests": [
    { label: "Save category", endpoint: "/inventory/categories/", fields: [{ name: "code", label: "Category code", required: true }, { name: "name", label: "Category name", required: true }, { name: "description", label: "Description" }] },
    { label: "Save store", endpoint: "/inventory/stores/", fields: [{ name: "store_code", label: "Store code", required: true }, { name: "name", label: "Store name", required: true }, { name: "store_type", label: "Store type", required: true }, { name: "location_description", label: "Location" }] },
    { label: "Save inventory item", endpoint: "/inventory/items/", fields: [{ name: "item_code", label: "Item code", required: true }, { name: "item_name", label: "Item name", required: true }, { name: "category", label: "Category", required: true }, { name: "unit_of_measure", label: "Unit of measure", required: true }, { name: "reorder_level", label: "Reorder level", required: true }] },
    { label: "Record opening stock", endpoint: "/inventory/opening-stock/", fields: [{ name: "store_id", label: "Store", required: true }, { name: "inventory_item_id", label: "Item", required: true }, { name: "batch_number", label: "Batch number" }, { name: "expiry_date", label: "Expiry date (YYYY-MM-DD)" }, { name: "unit_cost", label: "Unit cost (INR)", required: true }, { name: "quantity", label: "Opening quantity", required: true }, { name: "reason", label: "Reason" }] },
    { label: "Record stock receipt", endpoint: "/inventory/receipts/", fields: [{ name: "store_id", label: "Store", required: true }, { name: "inventory_item_id", label: "Item", required: true }, { name: "batch_number", label: "Batch number" }, { name: "expiry_date", label: "Expiry date (YYYY-MM-DD)" }, { name: "unit_cost", label: "Unit cost (INR)", required: true }, { name: "quantity", label: "Received quantity", required: true }, { name: "vendor_reference", label: "Vendor reference" }, { name: "grn_reference", label: "GRN reference" }, { name: "reason", label: "Reason" }] },
    { label: "Assign / modify store staff", endpoint: "/inventory/stores/{store_id}/assignments/", fields: [{ name: "store_id", label: "Store", required: true }, { name: "user_id", label: "Staff member", required: true }, { name: "can_view", label: "Can view (true/false)" }, { name: "can_transact", label: "Can transact (true/false)" }, { name: "can_approve_adjustment", label: "Can approve adjustments (true/false)" }, { name: "notes", label: "Assignment notes" }] },
    { label: "Revoke store staff", endpoint: "/inventory/store-assignments/{assignment_id}/revoke/", fields: [{ name: "assignment_id", label: "Active store assignment", required: true }] },
    { label: "Create departmental request", endpoint: "/inventory/requests/", fields: [{ name: "store_id", label: "Store", required: true }, { name: "requesting_department_id", label: "Department", required: true }, { name: "inventory_item_id", label: "Item", required: true }, { name: "requested_quantity", label: "Quantity", required: true }, { name: "priority", label: "Priority" }, { name: "justification", label: "Justification" }] },
    { label: "Approve request", endpoint: "typed:request-approve", fields: [{ name: "issue_request_id", label: "Request", required: true }, { name: "note", label: "Decision note" }] },
    { label: "Reject request", endpoint: "typed:request-reject", fields: [{ name: "issue_request_id", label: "Request", required: true }, { name: "reason", label: "Rejection reason", required: true }] },
    { label: "Cancel request", endpoint: "typed:request-cancel", fields: [{ name: "issue_request_id", label: "Request", required: true }, { name: "reason", label: "Cancellation reason" }] },
    { label: "Issue request", endpoint: "/inventory/issues/", fields: [{ name: "issue_request_id", label: "Request", required: true }, { name: "store_id", label: "Store", required: true }, { name: "inventory_item_id", label: "Item", required: true }, { name: "quantity", label: "Quantity", required: true }, { name: "stock_batch_id", label: "Batch (optional)" }] },
    { label: "Release reservation", endpoint: "/inventory/reservations/{reservation_id}/release/", fields: [{ name: "reservation_id", label: "Reservation UUID", required: true }, { name: "reason", label: "Release reason" }] },
    { label: "Create reservation", endpoint: "/inventory/reservations/", fields: [{ name: "store_id", label: "Store", required: true }, { name: "inventory_item_id", label: "Item", required: true }, { name: "quantity", label: "Quantity", required: true }, { name: "stock_batch_id", label: "Batch (optional)" }, { name: "issue_request_id", label: "Request (optional)" }] },
  ],
  "Transfers & Returns": [
    { label: "Dispatch transfer", endpoint: "/inventory/transfers/", fields: [{ name: "source_store_id", label: "Source store", required: true }, { name: "destination_store_id", label: "Destination store", required: true }, { name: "inventory_item_id", label: "Item", required: true }, { name: "quantity", label: "Quantity", required: true }, { name: "stock_batch_id", label: "Batch (optional)" }] },
    { label: "Receive transfer", endpoint: "/inventory/transfers/{transfer_id}/receive/", fields: [{ name: "transfer_id", label: "Transfer UUID", required: true }, { name: "accepted_quantity", label: "Accepted", required: true }, { name: "damaged_quantity", label: "Damaged" }, { name: "missing_quantity", label: "Missing" }, { name: "notes", label: "Notes" }] },
    { label: "Resolve discrepancy", endpoint: "/inventory/transfer-discrepancies/{discrepancy_id}/resolve/", fields: [{ name: "discrepancy_id", label: "Discrepancy UUID", required: true }, { name: "resolution", label: "Resolution", required: true }, { name: "investigation_reference", label: "Investigation reference", required: true }] },
    { label: "Record return", endpoint: "/inventory/returns/", fields: [{ name: "store_id", label: "Store", required: true }, { name: "stock_batch_id", label: "Batch", required: true }, { name: "quantity", label: "Quantity", required: true }, { name: "disposition", label: "Disposition: restock/quarantine/dispose", required: true }, { name: "reason", label: "Inspection notes" }] },
  ],
  "Stock Verification": [
    { label: "Create verification", endpoint: "/inventory/verifications/", fields: [{ name: "store_id", label: "Store", required: true }, { name: "verification_type", label: "Type: scheduled/ad_hoc", required: true }, { name: "scheduled_for", label: "Schedule ISO date/time" }, { name: "counted_by_id", label: "Authorized counter (optional)" }, { name: "lines", label: "Batch count lines", required: true }] },
    { label: "Activate scheduled verification", endpoint: "/inventory/verifications/{verification_id}/activate/", fields: [{ name: "verification_id", label: "Scheduled verification", required: true }] },
    { label: "Request recount", endpoint: "/inventory/verifications/{verification_id}/request-recount/", fields: [{ name: "verification_id", label: "Verification", required: true }, { name: "reason", label: "Recount reason", required: true }] },
    { label: "Submit count", endpoint: "/inventory/verifications/{verification_id}/submit/", fields: [{ name: "verification_id", label: "Verification", required: true }, { name: "lines", label: "Batch count lines", required: true }] },
    { label: "Submit recount", endpoint: "/inventory/verifications/{verification_id}/recount/", fields: [{ name: "verification_id", label: "Verification", required: true }, { name: "lines", label: "Batch recount lines", required: true }] },
    { label: "Review verification", endpoint: "/inventory/verifications/{verification_id}/review/", fields: [{ name: "verification_id", label: "Verification", required: true }, { name: "approve", label: "Approve (true/false)", required: true }, { name: "notes", label: "Review notes" }] },
    { label: "Request stock adjustment", endpoint: "/inventory/adjustments/", fields: [{ name: "store_id", label: "Store", required: true }, { name: "stock_batch_id", label: "Batch", required: true }, { name: "adjustment_type", label: "Type: gain/loss/damage/expiry_write_off/recount_variance", required: true }, { name: "quantity_delta", label: "Quantity delta", required: true }, { name: "reason", label: "Reason", required: true }] },
    { label: "Approve adjustment", endpoint: "/inventory/adjustments/{adjustment_id}/approve/", fields: [{ name: "adjustment_id", label: "Pending adjustment", required: true }, { name: "decision_notes", label: "Decision notes" }] },
    { label: "Reject adjustment", endpoint: "/inventory/adjustments/{adjustment_id}/reject/", fields: [{ name: "adjustment_id", label: "Pending adjustment", required: true }, { name: "decision_notes", label: "Decision notes", required: true }] },
  ],
  "Stock Alerts": [
    { label: "Quarantine batch", endpoint: "/inventory/batches/{batch_id}/quarantine/", fields: [{ name: "batch_id", label: "Batch", required: true }, { name: "reason", label: "Reason" }] },
    { label: "Dispose batch", endpoint: "/inventory/batches/{batch_id}/dispose/", fields: [{ name: "batch_id", label: "Batch", required: true }, { name: "reason", label: "Reason", required: true }] },
    { label: "Release quarantine", endpoint: "/inventory/batches/{batch_id}/release-quarantine/", fields: [{ name: "batch_id", label: "Batch", required: true }, { name: "reason", label: "Release reason" }] },
  ],
  "Reports": [],
};

function OperationPanel({ tab, onSuccess, requestAction }: { tab: Exclude<Tab, "Overview" | "Stock register">; onSuccess: () => void;
  requestAction?: { label: string; id?: string; sequence: number } | null }) {
  const t = useInventoryOverviewText();
  const [selected, setSelected] = useState(0);
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [idempotencyKey, setIdempotencyKey] = useState(() => crypto.randomUUID());
  const [choices, setChoices] = useState<Record<string, { id: string; label: string }[]>>({});

  useEffect(() => { setSelected(tab === "Stock Requests" ? 7 : 0); setValues({}); setMessage(""); }, [tab]);
  useEffect(() => {
    if (!requestAction || tab !== "Stock Requests") return;
    const index = operations[tab].findIndex(item => item.label === requestAction.label);
    if (index < 0) return;
    setSelected(index); setValues(requestAction.id ? { issue_request_id: requestAction.id } : {});
    setMessage(""); setIdempotencyKey(crypto.randomUUID());
  }, [requestAction, tab]);
  const operation = operations[tab][selected];

  useEffect(() => {
    if (tab !== "Stock Requests" || !operation) return;
    const controller = new AbortController();
    const fields = new Set(operation.fields.map(field => field.name));
    const load = async (names: string[], path: string, label: (row: Record<string, string>) => string) => {
      const needed = names.filter(name => fields.has(name));
      if (!needed.length) return;
      setChoices(previous => ({ ...previous, ...Object.fromEntries(needed.map(name => [name, []])) }));
      try {
        const response = await apiRequestLive<Record<string, string>[]>(path, { signal: controller.signal });
        if (controller.signal.aborted || !Array.isArray(response.data)) return;
        const rows = response.data.filter(row => !needed.includes("issue_request_id") ||
          (operation.label === "Issue request" ? ["approved", "partially_issued"].includes(row.status) :
            operation.label === "Cancel request" ? ["submitted", "approved"].includes(row.status) : row.status === "submitted"));
        const options = rows.map(row => ({ id: row.id, label: label(row) }));
        setChoices(previous => ({ ...previous, ...Object.fromEntries(needed.map(name => [name, options])) }));
      } catch { /* The selector stays empty when the lookup is unavailable. */ }
    };
    const storeLabel = (r: Record<string, string>) => `${r.store_code} · ${r.name}`;
    const itemLabel = (r: Record<string, string>) => `${r.item_code} · ${r.item_name}`;
    void load(["store_id"], "/inventory/stores/?page_size=100", storeLabel);
    void load(["inventory_item_id"], "/inventory/items/?page_size=100", itemLabel);
    void load(["requesting_department_id"], "/admin/departments/?page_size=100", r => r.name);
    void load(["issue_request_id"], "/inventory/requests/?page_size=100", r => `${r.request_number} · ${readable(r.status)}`);
    void load(["category"], "/inventory/categories/?page_size=100", r => `${r.code} · ${r.name}`);
    void load(["user_id"], "/iam/users/?page_size=100", r => r.full_name || r.username);
    return () => controller.abort();
  }, [tab, operation]);

  useEffect(() => {
    if (tab === "Stock Requests") return;
    let live = true;
    void Promise.all([
      apiRequestLive<{ id: string; store_code: string; name: string }[]>("/inventory/stores/?page_size=100"),
      apiRequestLive<{ id: string; item_code: string; item_name: string }[]>("/inventory/items/?page_size=100"),
      apiRequestLive<{ id: string; batch_number: string; inventory_item_id: string }[]>("/inventory/batches/?page_size=100"),
      apiRequestLive<{ id: string; username: string; full_name?: string }[]>("/iam/users/?page_size=100"),
      apiRequestLive<{ id: string; name: string; code?: string }[]>("/admin/departments/?page_size=100"),
      apiRequestLive<{ id: string; code: string; name: string }[]>("/inventory/categories/?page_size=100"),
    ]).then(([stores, items, batches, users, departments, categories]) => {
      if (!live) return;
      const batchChoices = batches.data.map((x) => ({ id: x.id, label: x.batch_number || x.id }));
      setChoices({
        store_id: stores.data.map((x) => ({ id: x.id, label: `${x.store_code} — ${x.name}` })),
        source_store_id: stores.data.map((x) => ({ id: x.id, label: `${x.store_code} — ${x.name}` })),
        destination_store_id: stores.data.map((x) => ({ id: x.id, label: `${x.store_code} — ${x.name}` })),
        inventory_item_id: items.data.map((x) => ({ id: x.id, label: `${x.item_code} — ${x.item_name}` })),
        item_id: items.data.map((x) => ({ id: x.id, label: `${x.item_code} — ${x.item_name}` })),
        stock_batch_id: batchChoices,
        batch_id: batchChoices,
        user_id: users.data.map((x) => ({ id: x.id, label: x.full_name ? `${x.full_name} — ${x.username}` : x.username })),
        counted_by_id: users.data.map((x) => ({ id: x.id, label: x.full_name ? `${x.full_name} — ${x.username}` : x.username })),
        requesting_department_id: departments.data.map((x) => ({ id: x.id, label: x.code ? `${x.code} — ${x.name}` : x.name })),
        category_id: categories.data.map((x) => ({ id: x.id, label: `${x.code} — ${x.name}` })),
      });
      void Promise.all(stores.data.map((s) => apiRequestLive<{ id: string; username: string; store_code: string; is_active: boolean }[]>(`/inventory/stores/${s.id}/assignments/?page_size=100`)))
        .then((rows) => {
          if (live) {
            setChoices((prev) => ({
              ...prev,
              assignment_id: rows.flatMap((r) => r.data).filter((a) => a.is_active).map((a) => ({ id: a.id, label: `${a.store_code} — ${a.username}` })),
            }));
          }
        })
        .catch(() => undefined);
    }).catch(() => undefined);
    return () => { live = false; };
  }, [tab]);

  useEffect(() => {
    if (tab === "Stock Requests") return;
    let live = true;
    void apiRequestLive<DepartmentIssueRequestRecord[]>("/inventory/requests/?page_size=100")
      .then((response) => {
        if (!live || !Array.isArray(response.data)) return;
        setChoices((previous) => {
          const label = (key: string, id: string) => previous[key]?.find((choice) => choice.id === id)?.label || "Authorized record";
          return {
            ...previous,
            issue_request_id: response.data
              .filter((r) => ["submitted", "approved", "partially_issued"].includes(r.status))
              .map((r) => ({
                id: r.id,
                label: `${r.request_number} · ${r.status} · ${label("requesting_department_id", r.requesting_department_id)} · ${label("store_id", r.store_id)} · ${label("inventory_item_id", r.inventory_item_id)}`,
              })),
          };
        });
      })
      .catch(() => undefined);
    return () => { live = false; };
  }, [tab]);

  useEffect(() => {
    let live = true;
    void apiRequestLive<{ id: string; verification_number: string; status: string; store_id: string; verification_type: string }[]>("/inventory/verifications/?page_size=100")
      .then((response) => {
        if (live && Array.isArray(response.data)) {
          setChoices((previous) => ({
            ...previous,
            verification_id: response.data
              .filter((row) => ["scheduled", "in_progress", "submitted", "recount_required", "under_review", "adjustments_pending"].includes(row.status))
              .map((row) => ({ id: row.id, label: `${row.verification_number} · ${row.verification_type} · ${row.status}` })),
          }));
        }
      })
      .catch(() => undefined);
    return () => { live = false; };
  }, []);

  useEffect(() => {
    let live = true;
    void apiRequestLive<{ id: string; adjustment_number: string; status: string; store_id: string; quantity_delta: string }[]>("/inventory/adjustments/?page_size=100")
      .then((response) => {
        if (live && Array.isArray(response.data)) {
          setChoices((previous) => ({
            ...previous,
            adjustment_id: response.data
              .filter((row) => row.status === "pending_approval")
              .map((row) => ({ id: row.id, label: `${row.adjustment_number} · ${row.quantity_delta}` })),
          }));
        }
      })
      .catch(() => undefined);
    return () => { live = false; };
  }, []);

  if (!operation) {
    return (
      <Card className="inv-panel p-5">
        <div className="inv-eyebrow">EXPORTS & RECONCILIATION</div>
        <h3 className="text-base font-semibold">Reports & valuation</h3>
        <p className="mt-1 text-xs text-muted-foreground">Use the filters and export controls on the left to inspect movements, INR valuation, and 1:1 ledger reconciliation.</p>
      </Card>
    );
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const missing = operation.fields.find((field) => field.required && !values[field.name]?.trim());
    if (missing) return setMessage(`${missing.label} is required.`);
    setBusy(true);
    setMessage("");
    try {
      const lines = values.lines ? JSON.parse(values.lines) : [];
      if (operation.endpoint === "typed:request-approve") await approveIssueRequest(values.issue_request_id, { note: values.note }, idempotencyKey);
      else if (operation.endpoint === "typed:request-reject") await rejectIssueRequest(values.issue_request_id, values.reason, idempotencyKey);
      else if (operation.endpoint === "typed:request-cancel") await cancelIssueRequest(values.issue_request_id, values.reason || "", idempotencyKey);
      else if (operation.label === "Create verification") await createVerification({ store_id: values.store_id, verification_type: values.verification_type as "scheduled" | "ad_hoc", scheduled_for: values.scheduled_for || undefined, counted_by_id: values.counted_by_id || undefined, lines, notes: values.notes }, idempotencyKey);
      else if (operation.label === "Activate scheduled verification") await activateVerification(values.verification_id, idempotencyKey);
      else if (operation.label === "Submit count") await submitVerification(values.verification_id, lines, idempotencyKey);
      else if (operation.label === "Submit recount") await submitVerification(values.verification_id, lines, idempotencyKey, true);
      else if (operation.label === "Request recount") await requestVerificationRecount(values.verification_id, values.reason, idempotencyKey);
      else if (operation.label === "Review verification") await reviewVerification(values.verification_id, { approve: values.approve === "true", notes: values.notes }, idempotencyKey);
      else {
        let endpoint = operation.endpoint;
        const body: Record<string, unknown> = {};
        for (const field of operation.fields) {
          const value = values[field.name];
          if (field.name.endsWith("_id") && endpoint.includes(`{${field.name}}`)) endpoint = endpoint.replace(`{${field.name}}`, value);
          else if (value) body[field.name] = field.name === "lines" ? lines : value;
        }
        await apiRequestLive(endpoint, { method: operation.method || "POST", headers: { "Idempotency-Key": idempotencyKey }, body: JSON.stringify(body) });
      }
      setValues({});
      setIdempotencyKey(crypto.randomUUID());
      setMessage("Submitted. Live records refreshed.");
      onSuccess();
    } catch (e) {
      setMessage(((e as ApiErrorEnvelope)?.error?.message) || (e instanceof SyntaxError ? "Count lines must be valid JSON." : "The server rejected this operation. Retry safely with the same idempotency key."));
    } finally {
      setBusy(false);
    }
  };

  const groups = tab === "Stock Requests"
    ? [
      { label: "Master data", items: operations[tab].slice(0, 3) },
      { label: "Stock setup & receipts", items: operations[tab].slice(3, 5) },
      { label: "Store access", items: operations[tab].slice(5, 7) },
      { label: "Requests & issues", items: operations[tab].slice(7, 12) },
      { label: "Reservations", items: operations[tab].slice(12) },
    ].filter((g) => g.items.length)
    : [{ label: "Workflows", items: operations[tab] }];

  return (
    <Card id={tab === "Stock Requests" ? "inventory-request-actions" : undefined} className="inv-panel inv-operation-panel p-5">
      <div className="flex items-start justify-between gap-4">
        <div>
          <div className="inv-eyebrow">{tab === "Stock Requests" ? "INVENTORY WORKFLOWS" : "AUTHORIZED ACTION"}</div>
          <p className="text-xs text-muted-foreground">Choose a workflow to manage inventory safely.</p>
        </div>
        <span className="inv-status">{operations[tab].length} actions</span>
      </div>
      <label className="mt-4 block text-xs font-semibold text-muted-foreground">
        Choose an action
        <select
          aria-label="Choose inventory action"
          value={selected}
          onChange={(e) => { setSelected(Number(e.target.value)); setValues({}); setMessage(""); setIdempotencyKey(crypto.randomUUID()); }}
          className="mt-1.5 w-full rounded-lg border border-line bg-background px-3 py-2.5 text-sm text-foreground"
        >
          {groups.map((group) => (
            <optgroup key={group.label} label={group.label}>
              {group.items.map((item) => {
                const index = operations[tab].indexOf(item);
                return <option key={item.label} value={index}>{t(item.label)}</option>;
              })}
            </optgroup>
          ))}
        </select>
      </label>
      <div className="mt-4 border-t border-line pt-4">
        <h3 className="text-base font-semibold">{t(operation.label)}</h3>
      </div>
      <form className="mt-3 space-y-3" onSubmit={submit}>
        {operation.fields.map((field) => (
          <label key={field.name} className="block text-xs font-semibold text-muted-foreground">
            {t(field.label)}
            {field.name === "priority" ? (
              <select value={values.priority || "normal"} onChange={e => setValues(v => ({ ...v, priority: e.target.value }))}
                className="mt-1 w-full rounded-lg border border-line bg-background px-3 py-2 text-sm text-foreground">
                <option value="normal">{t("Normal")}</option><option value="urgent">{t("Urgent")}</option>
              </select>
            ) : field.name === "requesting_department_id" && choices[field.name]?.length === 0 ? (
              <><input required value={values[field.name] || ""} placeholder="Department UUID"
                onChange={e => setValues(v => ({ ...v, [field.name]: e.target.value }))}
                className="mt-1 w-full rounded-lg border border-line bg-background px-3 py-2 text-sm text-foreground" />
                <span className="text-xs font-normal">Enter the department ID provided by your administrator. Department lookup is unavailable for this account.</span></>
            ) : choices[field.name] ? (
              <select
                required={field.required}
                value={values[field.name] || ""}
                onChange={(e) => setValues((v) => ({ ...v, [field.name]: e.target.value }))}
                className="mt-1 w-full rounded-lg border border-line bg-background px-3 py-2 text-sm text-foreground"
              >
                <option value="">{choices[field.name].length ? "Select authorized record" : "No authorized records available"}</option>
                {field.name === "issue_request_id" && values[field.name] && !choices[field.name].some(choice => choice.id === values[field.name]) &&
                  <option value={values[field.name]}>Selected request · {values[field.name].slice(0, 8)}</option>}
                {choices[field.name].map((choice) => <option key={choice.id} value={choice.id}>{choice.label}</option>)}
              </select>
            ) : field.name === "lines" ? (
              <CountLinesEditor batches={choices.stock_batch_id || []} value={values.lines || ""} onChange={(value) => setValues((v) => ({ ...v, lines: value }))} />
            ) : (
              <input
                type={field.name === "requested_quantity" ? "number" : "text"}
                min={field.name === "requested_quantity" ? "0.001" : undefined}
                step={field.name === "requested_quantity" ? "0.001" : undefined}
                required={field.required}
                value={values[field.name] || ""}
                onChange={(e) => setValues((v) => ({ ...v, [field.name]: e.target.value }))}
                className="mt-1 w-full rounded-lg border border-line bg-background px-3 py-2 text-sm text-foreground"
              />
            )}
          </label>
        ))}
        <button disabled={busy} className="inv-primary w-full">{busy ? "Submitting…" : t(operation.label)}</button>
      </form>
      {message && <p role="status" className="inv-notice mt-3">{message}</p>}
    </Card>
  );
}

function CountLinesEditor({ batches, value, onChange }: { batches: { id: string; label: string }[]; value: string; onChange: (value: string) => void }) {
  const rows = useMemo(() => {
    try { const parsed = JSON.parse(value); return Array.isArray(parsed) ? parsed : []; } catch { return []; }
  }, [value]);
  const update = (next: Record<string, string>[]) => onChange(JSON.stringify(next));
  return (
    <div className="mt-1 space-y-2 rounded-lg border border-line p-2">
      <p className="text-xs text-muted-foreground">Expected quantities and variance are returned by the verification API after submission.</p>
      {rows.map((row, index) => (
        <div key={`${row.stock_batch_id}-${index}`} className="grid grid-cols-[1fr_7rem_1fr_auto] gap-2">
          <select value={row.stock_batch_id || ""} onChange={(e) => update(rows.map((r, i) => (i === index ? { ...r, stock_batch_id: e.target.value } : r)))} className="rounded border border-line bg-transparent p-2 text-xs">
            <option value="">Select batch</option>
            {batches.map((batch) => <option key={batch.id} value={batch.id}>{batch.label}</option>)}
          </select>
          <input type="number" min="0" step="0.001" value={row.counted_quantity || ""} onChange={(e) => update(rows.map((r, i) => (i === index ? { ...r, counted_quantity: e.target.value } : r)))} className="rounded border border-line bg-transparent p-2 text-xs" placeholder="Count" />
          <input value={row.remarks || ""} onChange={(e) => update(rows.map((r, i) => (i === index ? { ...r, remarks: e.target.value } : r)))} className="rounded border border-line bg-transparent p-2 text-xs" placeholder="Remarks" />
          <button type="button" onClick={() => update(rows.filter((_, i) => i !== index))} className="text-xs text-red-700">Remove</button>
        </div>
      ))}
      <button type="button" onClick={() => update([...rows, { stock_batch_id: "", counted_quantity: "", remarks: "" }])} className="text-xs font-medium text-teal-700">Add batch count</button>
    </div>
  );
}

const inventoryReports = [
    { label: "Stock movements", endpoint: "/inventory/movements/?page_size=50", exportKey: "movements" },
    { label: "Stock valuation", endpoint: "/inventory/valuation/", exportKey: "valuation" },
    { label: "Stock balance reconciliation", endpoint: "/inventory/reconciliation/", exportKey: "reconciliation" },
    { label: "In-transit & transfer reconciliation", endpoint: "/inventory/transfers/reconciliation/", exportKey: "" },
    { label: "Batch & expiry", endpoint: "/inventory/batches/?page_size=100", exportKey: "batches" },
    { label: "Verification history", endpoint: "/inventory/verifications/?page_size=50", exportKey: "" },
    { label: "Adjustment history", endpoint: "/inventory/adjustments/?page_size=50", exportKey: "" },
  ];

function ReportsPanel() {
  const reports = inventoryReports;
  const [active, setActive] = useState(0);
  const [data, setData] = useState<unknown>(null);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [exporting, setExporting] = useState(false);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);

  useEffect(() => {
    const controller = new AbortController();
    setData(null);
    setError("");
    let url = inventoryReports[active].endpoint;
    if (url.includes("?")) url += `&page=${page}`;
    if (active === 0) {
      const p = new URLSearchParams();
      if (search.trim()) p.set("search", search.trim());
      if (dateFrom) p.set("date_from", dateFrom);
      if (dateTo) p.set("date_to", dateTo);
      const q = p.toString();
      if (q) url += `&${q}`;
    }
    void apiRequestLive<unknown>(url, { signal: controller.signal })
      .then((response) => { if (!controller.signal.aborted) { setData(response.data); setPages(Number(response.meta.pagination?.total_pages || 1)); } })
      .catch((e: ApiErrorEnvelope) => { if (!controller.signal.aborted) setError(e.error?.message || "Report unavailable."); });
    return () => controller.abort();
  }, [active, search, dateFrom, dateTo, page]);

  async function download(fileType: "pdf" | "xlsx") {
    const exportKey = reports[active].exportKey;
    if (!exportKey) return;
    setExporting(true);
    setError("");
    try {
      const response = await fetch(apiUrl(`/inventory/reports/${exportKey}/export/?${new URLSearchParams({ file_type: fileType, ...(active === 0 ? { search, date_from: dateFrom, date_to: dateTo } : {}) })}`), { credentials: "include", headers: { Accept: "application/json" } });
      if (!response.ok) throw new Error("Export was rejected.");
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `inventory-${exportKey}.${fileType}`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setExporting(false);
    }
  }

  return (
    <>
      <div className="flex flex-wrap gap-2">
        {reports.map((report, index) => (
          <button
            key={report.label}
            type="button"
            onClick={() => { setActive(index); setPage(1); }}
            className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${active === index ? "bg-teal-700 text-white" : "bg-background text-foreground hover:bg-accent"}`}
          >
            {report.label}
          </button>
        ))}
      </div>
      {active === 0 && (
        <div className="flex flex-wrap gap-3 text-xs">
          <label className="grid gap-1 font-semibold text-muted-foreground">
            Search
            <input value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} placeholder="Movement or ref #" className="rounded border border-line bg-background px-2.5 py-1.5 text-foreground" />
          </label>
          <label className="grid gap-1 font-semibold text-muted-foreground">
            From
            <input type="date" value={dateFrom} onChange={(e) => { setDateFrom(e.target.value); setPage(1); }} className="rounded border border-line bg-background px-2.5 py-1.5 text-foreground" />
          </label>
          <label className="grid gap-1 font-semibold text-muted-foreground">
            To
            <input type="date" value={dateTo} onChange={(e) => { setDateTo(e.target.value); setPage(1); }} className="rounded border border-line bg-background px-2.5 py-1.5 text-foreground" />
          </label>
        </div>
      )}
      {reports[active].exportKey && (
        <div className="flex gap-3 text-xs">
          <button type="button" disabled={exporting} onClick={() => void download("pdf")} className="inv-secondary">Export PDF</button>
          <button type="button" disabled={exporting} onClick={() => void download("xlsx")} className="inv-secondary">Export Excel</button>
        </div>
      )}
      {error ? <p role="alert" className="inv-error">{error}</p> : <Data value={data} />}
      {pages > 1 && <div className="flex items-center gap-3"><button className="inv-secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button><span>Page {page} of {pages}</span><button className="inv-secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</button></div>}
    </>
  );
}

function PurchaseOrdersPanel() {
  const [data, setData] = useState<unknown>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void apiRequestLive<unknown>("/procurement/orders/?page_size=50", { signal: controller.signal })
      .then((response) => setData(response.data))
      .catch((e: ApiErrorEnvelope) => { if (!controller.signal.aborted) setError(e.error?.message || "Purchase orders could not be loaded."); });
    return () => controller.abort();
  }, []);
  return (
    <Card className="inv-panel space-y-3 p-5">
      <div className="inv-eyebrow">PROCUREMENT HANDOFF</div>
      <h2 className="text-lg font-semibold">Purchase orders</h2>
      <p className="text-xs text-muted-foreground">Live Procurement orders; receiving posts stock only through the canonical Goods Receipt contract.</p>
      {error ? <p role="alert" className="inv-error">{error}</p> : <Data value={data} />}
    </Card>
  );
}
