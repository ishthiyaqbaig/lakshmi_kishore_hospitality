import "./qualityOverview.css";
import "./qualityActions.css";
import { useEffect, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card } from "@/components/ui/card";
import { apiRequestLive } from "@/lib/api/client";
import { QualityOperationalPanels } from "./QualityOperationalPanels";
import { QualityRecords } from "./QualityRecords";
import { periodRange, readable, resources, scopeFromSearch, scopeQuery, validateScope, type Distribution, type Drill, type QualityReport, type QualityResource, type Trend } from "./qualityFilters";

type ChartRow = { name: string; value: number; filters: Record<string, string> };
const colors = ["#0f766e", "#1d4ed8", "#7c3aed", "#d97706", "#dc2626"];
const inputClass = "rounded-lg border bg-background p-2 text-foreground";
const buttonClass = "rounded-lg border px-3 py-2 hover:bg-accent disabled:opacity-50 focus-visible:ring-2";
function Section({ title, children }: { title: string; children: ReactNode }) { return <Card className="qo-chart min-w-0 space-y-3 p-5"><h3 className="font-semibold">{title}</h3>{children}</Card>; }
function Empty() { return <p className="flex min-h-40 items-center justify-center rounded-lg border border-dashed p-5 text-center text-sm text-muted-foreground">No activity recorded for this reporting scope.</p>; }
function DistributionChart({ title, rows, select, pie = false, note }: { title: string; rows: ChartRow[]; select: (row: ChartRow) => void; pie?: boolean; note?: string }) {
  const onClick = (entry: unknown) => {
    const row = (entry as { payload?: ChartRow }).payload ?? entry as ChartRow;
    if (row?.filters) select(row);
  };
  return <Section title={title}>{note && <p className="text-sm text-muted-foreground">{note}</p>}{rows.length ? <>
    <ResponsiveContainer width="100%" height={260}>{pie ? <PieChart><Pie data={rows} dataKey="value" nameKey="name" innerRadius={55} outerRadius={85} onClick={onClick}>{rows.map((row, index) => <Cell key={row.name} fill={colors[index % colors.length]} />)}</Pie><Tooltip /><Legend /></PieChart> : <BarChart data={rows} layout="vertical"><CartesianGrid strokeDasharray="3 3" /><XAxis type="number" allowDecimals={false} /><YAxis type="category" dataKey="name" width={125} tick={{ fontSize: 12 }} /><Tooltip /><Bar dataKey="value" name="Records" fill="#0f766e" onClick={onClick} /></BarChart>}</ResponsiveContainer>
    <details><summary className="cursor-pointer text-sm underline">View values and open matching records</summary><ul className="mt-2 space-y-1">{rows.map(row => <li key={row.name}><button className="flex w-full justify-between gap-3 rounded p-2 text-left hover:bg-accent focus-visible:ring-2" onClick={() => select(row)}><span>{row.name}</span><strong>{row.value}</strong></button></li>)}</ul></details>
  </> : <Empty />}</Section>;
}
function istDay(value: string) { return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(value)); }
function TrendChart({ title, first = [], second = [], firstKey, secondKey, firstLabel, secondLabel, open }: { title: string; first?: Trend[]; second?: Trend[]; firstKey: "reported" | "received"; secondKey?: "closed" | "resolved"; firstLabel: string; secondLabel?: string; open: (day: string, second: boolean) => void }) {
  const map = new Map<string, { day: string; first: number; second: number }>();
  for (const item of [...first, ...second]) { const day = istDay(item.day); if (!map.has(day)) map.set(day, { day, first: 0, second: 0 }); }
  first.forEach(item => { map.get(istDay(item.day))!.first += item[firstKey] ?? 0; });
  second.forEach(item => { if (secondKey) map.get(istDay(item.day))!.second += item[secondKey] ?? 0; });
  const rows = [...map.values()].sort((a, b) => a.day.localeCompare(b.day));
  const click = (entry: unknown, isSecond: boolean) => { const day = (entry as { payload?: { day?: string } }).payload?.day; if (day) open(day, isSecond); };
  return <Section title={title}>{rows.length ? <><ResponsiveContainer width="100%" height={240}><LineChart data={rows}><CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="day" tick={{ fontSize: 12 }} /><YAxis allowDecimals={false} /><Tooltip /><Legend /><Line dataKey="first" name={firstLabel} stroke="#0f766e" activeDot={{ onClick: (_event: unknown, data: unknown) => click(data, false) }} />{secondKey && <Line dataKey="second" name={secondLabel} stroke="#1d4ed8" activeDot={{ onClick: (_event: unknown, data: unknown) => click(data, true) }} />}</LineChart></ResponsiveContainer><details><summary className="cursor-pointer text-sm underline">View daily values and open matching records</summary><div className="mt-2 max-h-64 overflow-auto">{rows.map(row => <div key={row.day} className="flex flex-wrap items-center gap-3 border-t py-2 text-sm"><span>{row.day}</span><button className="underline" onClick={() => open(row.day, false)}>{firstLabel}: {row.first}</button>{secondKey && <button className="underline" onClick={() => open(row.day, true)}>{secondLabel}: {row.second}</button>}</div>)}</div></details></> : <Empty />}</Section>;
}

export function QualityOverview() {
  const [search, setSearch] = useSearchParams();
  const scope = scopeFromSearch(search);
  const scopeKey = JSON.stringify(scope);
  const [draft, setDraft] = useState(scope);
  const [validation, setValidation] = useState("");
  const [report, setReport] = useState<QualityReport | null>(null);
  const [departments, setDepartments] = useState<QualityReport["available_departments"]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => { setDraft(JSON.parse(scopeKey)); setValidation(""); }, [scopeKey]);
  useEffect(() => {
    const applied = JSON.parse(scopeKey);
    const invalid = validateScope(applied);
    if (invalid) { setError(invalid); setLoading(false); setReport(null); return; }
    const controller = new AbortController();
    setLoading(true); setError(""); setReport(null);
    apiRequestLive<QualityReport>(`/quality/indicators/?${scopeQuery(applied)}`, { signal: controller.signal }).then(result => { if (!controller.signal.aborted) { setReport(result.data); setDepartments(result.data.available_departments ?? []); } }).catch((e: { error?: { message?: string } }) => { if (!controller.signal.aborted) setError(e.error?.message ?? "Quality indicators could not be loaded."); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [scopeKey, revision]);
  const writeScope = (params: URLSearchParams, value = scope) => {
    params.set("q_period", value.period); params.set("q_from", value.date_from); params.set("q_to", value.date_to);
    if (value.department_id) params.set("q_department", value.department_id); else params.delete("q_department");
  };
  const clearRecord = (params: URLSearchParams) => { ["q_resource", "q_query", "q_label", "q_record", "q_page"].forEach(key => params.delete(key)); };
  const apply = (value = draft) => {
    const invalid = validateScope(value); setValidation(invalid); if (invalid) return;
    const params = new URLSearchParams(search); writeScope(params, value); clearRecord(params); setSearch(params);
  };
  const drill: Drill = (resource, label, filters = {}, mode = "date") => {
    const params = new URLSearchParams(search); writeScope(params); clearRecord(params);
    const query = scopeQuery(scope, mode); Object.entries(filters).forEach(([key, value]) => query.set(key, value));
    params.set("q_resource", resource); params.set("q_label", label); params.set("q_query", query.toString()); setSearch(params);
  };
  const detail = (resource: QualityResource, id: string) => { const params = new URLSearchParams(search); writeScope(params); if (params.get("q_resource") !== resource) clearRecord(params); params.set("q_resource", resource); params.set("q_record", id); setSearch(params); };
  const resource = search.get("q_resource") as QualityResource;
  if (resources.includes(resource)) return <QualityRecords resource={resource} query={search.get("q_query") ?? ""} label={search.get("q_label") ?? readable(resource)} recordId={search.get("q_record")} page={Math.max(1, Number(search.get("q_page")) || 1)}
    setPage={page => { const params = new URLSearchParams(search); params.set("q_page", String(page)); setSearch(params); }}
    openRecord={id => detail(resource, id)}
    back={() => { const params = new URLSearchParams(search); if (params.has("q_record") && params.has("q_query")) params.delete("q_record"); else { clearRecord(params); params.set("tab", "Overview"); } setSearch(params); }} />;
  const distribution = (rows: Distribution[] | undefined, field: "severity" | "status" | "age_bucket" | "department_id" | "category_config_id"): ChartRow[] => (rows ?? []).map(row => ({
    name: row.department_name ?? row.category_name ?? readable(String(row[field] ?? "Unassigned")),
    value: row.count, filters: { [field === "age_bucket" ? "ageing" : field === "category_config_id" ? "category_id" : field]: String(row[field] ?? "unassigned") },
  }));
  const openDay = (resource: QualityResource, mode: "date" | "closed" | "resolved", day: string, label: string) => drill(resource, label + " · " + day, { [mode + "_from"]: day, [mode + "_to"]: day }, mode);
  return <div className="qo-workspace space-y-4">
    <Card className="qo-scope space-y-4 p-5"><div className="qa-heading"><div><div className="qa-eyebrow">QUALITY OVERVIEW</div><h2>Quality at a glance</h2><p>Monitor safety, patient experience and corrective work across your reporting scope.</p></div></div><form onSubmit={event => { event.preventDefault(); apply(); }} className="flex flex-wrap items-end gap-3">
      <label className="grid gap-1 text-sm">Department<select className={inputClass} value={draft.department_id} onChange={event => setDraft({ ...draft, department_id: event.target.value })}><option value="">All authorized departments</option>{departments.map(department => <option key={department.id} value={department.id}>{department.name}</option>)}{draft.department_id && !departments.some(d => d.id === draft.department_id) && <option value={draft.department_id}>Selected department</option>}</select></label>
      <label className="grid gap-1 text-sm">Reporting period<select className={inputClass} value={draft.period} onChange={event => { const period = event.target.value; setDraft({ ...draft, period, ...(period === "custom" ? {} : periodRange(period)) }); }}><option value="7">Last 7 days</option><option value="30">Last 30 days</option><option value="90">Last 90 days</option><option value="year">Current year</option><option value="custom">Custom date range</option></select></label>
      <label className="grid gap-1 text-sm">From<input type="date" required className={inputClass} value={draft.date_from} onChange={event => setDraft({ ...draft, period: "custom", date_from: event.target.value })} /></label>
      <label className="grid gap-1 text-sm">To<input type="date" required className={inputClass} value={draft.date_to} onChange={event => setDraft({ ...draft, period: "custom", date_to: event.target.value })} /></label>
      <button className={buttonClass} type="submit">Apply</button><button className={buttonClass} type="button" onClick={() => apply({ period: "30", department_id: "", ...periodRange("30") })}>Clear</button><button className={buttonClass} type="button" disabled={loading} onClick={() => setRevision(value => value + 1)}>Refresh</button>
    </form>{validation && <p role="alert" className="text-red-600">{validation}</p>}<p className="text-sm text-muted-foreground">Applied period: {scope.date_from} to {scope.date_to} · Asia/Kolkata. Priorities and CAPA ageing show current outstanding work.</p></Card>
    {loading ? <Card className="p-6" role="status">Loading live quality indicators…</Card> : error ? <Card className="p-6" role="alert">{error}<button className="ml-3 underline" onClick={() => setRevision(value => value + 1)}>Retry</button></Card> : report && <>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{([["incidents", "Incidents", report.incidents], ["grievances", "Grievances", report.grievances], ["infections", "Infection reports", report.infection_control], ["capas", "Corrective actions", report.capas]] as const).map(([key, label, metric]) => <Card key={key} className="qo-metric p-5"><button className="w-full text-left focus-visible:ring-2" onClick={() => drill(key, label)}><span className="text-sm text-muted-foreground">{label}</span><strong className="mt-2 block text-3xl">{metric.total}</strong><span className="text-sm underline">View records</span></button>{metric.open_count !== undefined && <button className="mt-3 block text-sm underline" onClick={() => drill(key, label + " · Open", { state: "open" })}>Open: {metric.open_count}</button>}{metric.closed_count !== undefined && <button className="mt-1 block text-sm underline" onClick={() => drill(key, label + " · Closed", { state: "closed" })}>Closed: {metric.closed_count}</button>}{metric.verified_count !== undefined && <button className="mt-1 block text-sm underline" onClick={() => drill(key, label + " · Verified", { status: "verified" })}>Verified: {metric.verified_count}</button>}</Card>)}</div>
      <div className="grid gap-4 xl:grid-cols-2">
        <TrendChart title="Incident occurrence and closure trend" first={report.incidents.trend} second={report.incidents.closed_trend} firstKey="reported" secondKey="closed" firstLabel="Occurred" secondLabel="Closed" open={(day, closed) => openDay("incidents", closed ? "closed" : "date", day, closed ? "Closed incidents" : "Incident occurrences")} />
        <TrendChart title="Grievance receipt and resolution trend" first={report.grievances.trend} second={report.grievances.resolution_trend} firstKey="received" secondKey="resolved" firstLabel="Received" secondLabel="Resolved" open={(day, resolved) => openDay("grievances", resolved ? "resolved" : "date", day, resolved ? "Resolved grievances" : "Received grievances")} />
        <TrendChart title="Infection detection trend" first={report.infection_control.trend} firstKey="reported" firstLabel="Detected" open={day => openDay("infections", "date", day, "Infection detections")} />
        <DistributionChart title="CAPA lifecycle distribution" rows={distribution(report.capas.by_status, "status")} pie select={row => drill("capas", "CAPA · " + row.name, row.filters)} />
        <DistributionChart title="CAPA ageing" note="Current outstanding actions, including those created before the reporting period." rows={distribution(report.capas.ageing, "age_bucket")} select={row => drill("capas", "CAPA ageing · " + row.name, row.filters, "current")} />
        <DistributionChart title="Incidents by department" rows={distribution(report.incidents.by_department, "department_id")} select={row => drill("incidents", "Incidents · " + row.name, row.filters)} />
        <DistributionChart title="Incident category distribution" rows={distribution(report.incidents.by_category, "category_config_id")} select={row => drill("incidents", "Incidents · " + row.name, row.filters)} />
        <DistributionChart title="Incident severity distribution" rows={distribution(report.incidents.by_severity, "severity")} select={row => drill("incidents", "Incidents · " + row.name, row.filters)} />
      </div><QualityOperationalPanels report={report} drill={drill} detail={detail} />
    </>}
  </div>;
}
