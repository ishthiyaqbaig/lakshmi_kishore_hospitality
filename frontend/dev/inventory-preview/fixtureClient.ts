// Development-only adapter. The normal Vite configuration never imports this file.
import type { ApiSuccessEnvelope } from "../../src/lib/api/client";

const stores = [
  { id: "10000000-0000-4000-8000-000000000001", store_code: "SYN-CEN", name: "Central store" },
  { id: "10000000-0000-4000-8000-000000000002", store_code: "SYN-OT", name: "Theatre store" },
  { id: "10000000-0000-4000-8000-000000000003", store_code: "SYN-ER", name: "Emergency store" },
];
const categories = ["Consumables", "Surgical supplies", "Diagnostics", "Medical devices"].map((name, i) => ({
  id: `20000000-0000-4000-8000-00000000000${i + 1}`, code: `SYN-C${i + 1}`, name,
}));
const day = (offset: number) => new Date(Date.now() - offset * 86400000).toISOString().slice(0, 10);
const batches = stores.flatMap((store, s) => categories.flatMap((category, c) =>
  Array.from({ length: 3 }, (_, n) => {
    const index = s * 12 + c * 3 + n;
    const quantity = [120, 8, 0][n];
    const reserved = n === 0 ? 12 : 0;
    const expiry = [-8, 14, 44, 78, 150][index % 5];
    return { id: `SYN-B-${index + 1}`, batch_number: `SYN-B-${String(index + 1).padStart(3, "0")}`,
      item_code: `SYN-I-${index + 1}`, item_name: `${category.name} sample ${index + 1}`,
      store_id: store.id, store_code: store.store_code, category: category.name, quantity,
      reserved, unit_cost: 45 + c * 90 + s * 12 + n * 3, expiry_offset: expiry,
      expiry_date: day(-expiry), status: n === 2 ? "out_of_stock" : n === 1 ? "low_stock" : "healthy",
      quarantined: index % 11 === 0 };
  })
));
const movements = Array.from({ length: 110 }, (_, i) => {
  const batch = batches[(i * 7 + 3) % batches.length];
  const offset = (i * 7 + Math.floor(i / 5)) % 100;
  return { id: `30000000-0000-4000-8000-${String(i + 1).padStart(12, "0")}`,
    movement_number: `SYN-M-${String(i + 1).padStart(4, "0")}`,
    movement_type: ["receipt", "issue", "transfer", "return"][i % 4],
    quantity_delta: String([24, -8, -4, 3][i % 4]), occurred_at: `${day(offset)}T09:00:00+05:30`,
    date: day(offset), offset, store_id: batch.store_id, category: batch.category };
}).sort((a, b) => a.offset - b.offset);
const queue = ["requests", "transfers", "verifications", "adjustments"].flatMap((kind, k) =>
  Array.from({ length: 3 + k }, (_, i) => ({
    id: `SYN-Q-${k}-${i}`, record_number: `SYN-${kind.toUpperCase()}-${i + 1}`,
    status: "pending", kind, store_id: stores[i % stores.length].id, category: categories[i % categories.length].name,
  }))
);
let scenario = "populated";
window.addEventListener("inventory-preview-state", (e) => {
  scenario = (e as CustomEvent<string>).detail;
});
const money = (n: number) => n.toFixed(2);
const envelope = <T,>(data: T): ApiSuccessEnvelope<T> => ({
  data, meta: { request_id: null, timestamp: new Date().toISOString(), pagination: null }, links: null,
});
export function apiUrl(path: string) { return path; }
export async function apiRequestLive<T>(path: string, options: RequestInit = {}): Promise<ApiSuccessEnvelope<T>> {
  await new Promise<void>((resolve, reject) => {
    const signal = options.signal;
    if (signal?.aborted) { reject(new DOMException("Aborted", "AbortError")); return; }
    const abort = () => { clearTimeout(timer); reject(new DOMException("Aborted", "AbortError")); };
    const timer = window.setTimeout(() => { signal?.removeEventListener("abort", abort); resolve(); }, scenario === "loading" ? 3600000 : 160);
    signal?.addEventListener("abort", abort, { once: true });
  });
  if (options.method && options.method !== "GET") throw { error: { message: "Preview is read only." } };
  if (scenario === "error") throw { error: { message: "Synthetic preview error. Select Populated to retry." } };
  const url = new URL(path, "http://fixture.local");
  const p = url.searchParams;
  if (url.pathname === "/inventory/stores/") return envelope((scenario === "empty" ? [] : stores) as T);
  if (url.pathname === "/inventory/categories/") return envelope((scenario === "empty" ? [] : categories) as T);
  const matches = (r: { store_id: string; category: string }) =>
    scenario !== "empty" && (!p.get("store") || p.get("store") === "all" || p.get("store") === r.store_id) &&
    (!p.get("store_id") || p.get("store_id") === r.store_id) &&
    (!p.get("category") || p.get("category") === "all" || p.get("category") === r.category);
  const scoped = batches.filter(matches);
  const days = Number((p.get("period") || "30d").replace("d", ""));
  const ledger = movements.filter(r => matches(r) && r.offset < days &&
    (!p.get("date_from") || r.date >= p.get("date_from")!) && (!p.get("date_to") || r.date <= p.get("date_to")!));
  if (url.pathname === "/inventory/movements/") return envelope(ledger.slice(0, Number(p.get("page_size") || 50)) as T);
  if (url.pathname !== "/inventory/overview/") throw { error: { message: "This workflow is unavailable in the read-only preview." } };
  const detail = p.get("detail");
  if (detail) {
    let results: unknown[] = [];
    if (detail === "active_items") results = scoped.map(b => ({ id: b.id, item_code: b.item_code, item_name: b.item_name }));
    else if (detail === "valuation" || detail.startsWith("category:")) results = scoped.filter(b => detail === "valuation" || b.category === detail.slice(9));
    else if (detail.startsWith("health:")) results = scoped.filter(b => b.status === detail.slice(7)).map(b => ({ ...b, available_quantity: String(b.quantity - b.reserved) }));
    else if (detail.startsWith("expiry:")) results = scoped.filter(b => {
      const n = b.expiry_offset;
      return detail === "expiry:" + (n < 0 ? "expired" : n <= 30 ? "0_30_days" : n <= 60 ? "31_60_days" : n <= 90 ? "61_90_days" : "later");
    });
    else if (detail === "queue:quarantine") results = scoped.filter(b => b.quarantined);
    else if (detail.startsWith("queue:")) results = queue.filter(r => matches(r) && r.kind === detail.slice(6));
    else if (detail.startsWith("movement-id:")) results = ledger.filter(r => r.id === detail.slice(12));
    else if (detail.startsWith("movement:")) results = ledger.filter(r => r.date === detail.slice(9));
    const page = Number(p.get("page") || 1);
    return envelope({ detail, count: results.length, results: results.slice((page - 1) * 50, page * 50), page } as T);
  }
  const sum = (rows: typeof scoped, reserved = false) => rows.reduce((n, b) => n + (reserved ? b.reserved : b.quantity) * b.unit_cost, 0);
  const health = { healthy: 0, low_stock: 0, out_of_stock: 0, unclassified: 0 };
  const expiry = { expired: 0, "0_30_days": 0, "31_60_days": 0, "61_90_days": 0 };
  for (const b of scoped) {
    health[b.status as keyof typeof health]++;
    if (b.quantity > 0) {
      const n = b.expiry_offset;
      if (n < 0) expiry.expired++;
      else if (n <= 30) expiry["0_30_days"]++;
      else if (n <= 60) expiry["31_60_days"]++;
      else if (n <= 90) expiry["61_90_days"]++;
    }
  }
  const q = (kind: string) => queue.filter(r => matches(r) && r.kind === kind).length;
  return envelope({
    as_of: new Date().toISOString(), period_from: day(days - 1), period_to: day(0), currency: "INR",
    kpis: { stock_valuation_inr: money(sum(scoped)), active_items: scoped.length, low_stock_items: health.low_stock,
      out_of_stock_items: health.out_of_stock, expiring_batches: expiry["0_30_days"], expired_batches: expiry.expired, incomplete_cost_batches: 0 },
    stock_movement_trend: Array.from({ length: days }, (_, i) => {
      const date = day(days - 1 - i); return { date, movement_count: ledger.filter(r => r.date === date).length };
    }),
    category_valuation: categories.filter(c => scoped.some(b => b.category === c.name)).map(c => ({ category: c.name, value_inr: money(sum(scoped.filter(b => b.category === c.name))) })),
    store_valuation: stores.filter(s => scoped.some(b => b.store_id === s.id)).map(s => {
      const rows = scoped.filter(b => b.store_id === s.id);
      return { store_id: s.id, store_code: s.store_code, store_name: s.name, total_value_inr: money(sum(rows)),
        reserved_value_inr: money(sum(rows, true)), available_value_inr: money(sum(rows) - sum(rows, true)) };
    }),
    stock_health: health, expiry_distribution: expiry,
    action_queue: { pending_stock_requests: q("requests"), transfers_awaiting_receipt: q("transfers"),
      pending_verifications: q("verifications"), adjustments_awaiting_approval: q("adjustments"),
      quarantined_batches: scoped.filter(b => b.quarantined).length },
  } as T);
}
