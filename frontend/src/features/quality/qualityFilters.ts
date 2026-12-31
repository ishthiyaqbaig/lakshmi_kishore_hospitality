export type QualityScope = { period: string; date_from: string; date_to: string; department_id: string };
export type QualityResource = "incidents" | "grievances" | "infections" | "capas" | "checklists/runs";
export const resources: QualityResource[] = ["incidents", "grievances", "infections", "capas", "checklists/runs"];
export function periodRange(period: string, now = new Date()) {
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
  const end = new Date(today + "T12:00:00Z");
  const start = new Date(end);
  if (period === "year") start.setUTCMonth(0, 1);
  else start.setUTCDate(start.getUTCDate() - Number(period) + 1);
  return { date_from: start.toISOString().slice(0, 10), date_to: today };
}
export function scopeFromSearch(search: URLSearchParams): QualityScope {
  const period = ["7", "30", "90", "year", "custom"].includes(search.get("q_period") ?? "") ? search.get("q_period")! : "30";
  const defaults = periodRange(period === "custom" ? "30" : period);
  return { period, date_from: search.get("q_from") ?? defaults.date_from, date_to: search.get("q_to") ?? defaults.date_to, department_id: search.get("q_department") ?? "" };
}
export function scopeQuery(scope: QualityScope, mode: "date" | "closed" | "resolved" | "current" = "date") {
  const query = new URLSearchParams();
  if (scope.department_id) query.set("department_id", scope.department_id);
  if (mode !== "current") { query.set(mode + "_from", scope.date_from); query.set(mode + "_to", scope.date_to); }
  return query;
}
export function validateScope(scope: QualityScope) {
  for (const value of [scope.date_from, scope.date_to]) {
    const date = new Date(value + "T12:00:00Z");
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || Number.isNaN(date.getTime()) || date.toISOString().slice(0, 10) !== value) return "Enter valid start and end dates.";
  }
  return scope.date_from > scope.date_to ? "Start date must not follow end date." : "";
}
export type Distribution = { count: number; severity?: string; status?: string; age_bucket?: string; department_id?: string | null; department_name?: string | null; category_config_id?: string; category_name?: string };
export type Trend = { day: string; reported?: number; closed?: number; received?: number; resolved?: number };
export type Metrics = { total: number; open_count?: number; closed_count?: number; verified_count?: number; trend?: Trend[]; closed_trend?: Trend[]; resolution_trend?: Trend[]; by_severity?: Distribution[]; by_status?: Distribution[]; ageing?: Distribution[]; by_department?: Distribution[]; by_category?: Distribution[] };
export type Activity = { id: string; entity_type: string; entity_id: string; action_code: string; occurred_at: string; to_status?: string };
export type QualityReport = { incidents: Metrics; grievances: Metrics; infection_control: Metrics; capas: Metrics; available_departments: { id: string; name: string }[]; priority_attention: Record<string, number>; recent_activity: Activity[]; quality_measurements?: { status?: string } };
export const readable = (value: string) => value.replaceAll("_", " ").replaceAll(".", " ");
export type Drill = (resource: QualityResource, label: string, filters?: Record<string, string>, mode?: "date" | "closed" | "resolved" | "current") => void;

export function qualityTabSearch(search: string, tab: string) {
  const current = new URLSearchParams(search);
  const next = new URLSearchParams({ tab });
  for (const key of ["q_period", "q_from", "q_to", "q_department"]) {
    const value = current.get(key);
    if (value !== null) next.set(key, value);
  }
  const resource = qualityTabs.find(item => item.label === tab)?.resource;
  if (resource) {
    next.set("q_resource", resource);
    next.set("q_label", tab);
    next.set("q_query", scopeQuery(scopeFromSearch(next)).toString());
  }
  return next.toString();
}
export const qualityTabs: { label: string; resource?: QualityResource }[] = [
  { label: "Overview" }, { label: "Incidents", resource: "incidents" },
  { label: "Grievances", resource: "grievances" }, { label: "Infections", resource: "infections" },
  { label: "Actions", resource: "capas" }, { label: "Audits", resource: "checklists/runs" },
  { label: "Measurements" }, { label: "Configuration" }, { label: "Feedback" },
];
