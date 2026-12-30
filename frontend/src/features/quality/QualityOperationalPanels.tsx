import { Link, useSearchParams } from "react-router-dom";
import { qualityTabSearch } from "./qualityFilters";
import { Card } from "@/components/ui/card";
import { measurementAvailabilityMessage } from "./measurementAvailability";
import { readable, type Drill, type QualityReport, type QualityResource } from "./qualityFilters";

const priorities: [string, string, QualityResource, string][] = [
  ["Critical unresolved incidents", "critical_unresolved_incidents", "incidents", "critical_unresolved"],
  ["Overdue CAPA actions", "overdue_capa", "capas", "overdue"],
  ["Actions awaiting verification", "awaiting_capa_verification", "capas", "awaiting_verification"],
  ["Unresolved grievances", "unresolved_grievances", "grievances", "unresolved"],
  ["Infection reports requiring review", "infection_reports_requiring_review", "infections", "review"],
];
const entities: Record<string, QualityResource> = { QualityIncident: "incidents", QualityGrievance: "grievances", InfectionControlRecord: "infections", QualityCapaAction: "capas" };
export function QualityOperationalPanels({ report, drill, detail }: { report: QualityReport; drill: Drill; detail: (resource: QualityResource, id: string) => void }) {
  const [search] = useSearchParams();
  return <div className="grid gap-4 xl:grid-cols-2">
    <Card className="p-5"><h3 className="font-semibold">Priority attention</h3><p className="mt-1 text-sm text-muted-foreground">Current outstanding work in the selected department, regardless of reporting dates.</p>
      <div className="mt-3 space-y-2">{priorities.map(([label, key, resource, priority]) => <button key={key} className="flex w-full justify-between gap-3 rounded-lg border p-3 text-left hover:bg-accent focus-visible:ring-2" onClick={() => drill(resource, label, { priority }, "current")}><span>{label}</span><strong>{report.priority_attention?.[key] ?? "Unavailable"}</strong></button>)}</div>
      {priorities.every(([, key]) => report.priority_attention?.[key] === 0) && <p className="mt-3 text-sm text-muted-foreground">No outstanding priority items in this scope.</p>}
    </Card>
    <Card className="p-5"><h3 className="font-semibold">Recent quality activity</h3><p className="mt-1 text-sm text-muted-foreground">Authorized record activity during the selected reporting period.</p>
      {report.recent_activity?.length ? <ul className="mt-3 max-h-80 space-y-2 overflow-auto">{report.recent_activity.map(item => <li key={item.id}><button className="w-full rounded-lg border p-3 text-left hover:bg-accent focus-visible:ring-2" onClick={() => detail(entities[item.entity_type], item.entity_id)} disabled={!entities[item.entity_type]}><span className="block">{readable(item.action_code)}</span><time className="text-sm text-muted-foreground" dateTime={item.occurred_at}>{new Date(item.occurred_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })} IST</time><span className="mt-1 block text-sm underline">View record</span></button></li>)}</ul> : <p className="mt-5 rounded-lg border border-dashed p-5 text-sm">No recent quality activity in the selected period and authorized scope.</p>}
    </Card>
    <Card className="p-5 xl:col-span-2"><h3 className="font-semibold">Quality measurements and targets</h3><p className="mt-3 rounded-lg border border-dashed p-5 text-sm">{measurementAvailabilityMessage(report.quality_measurements?.status)}</p><Link className="mt-3 inline-block underline" to={`?${qualityTabSearch(search.toString(), "Measurements")}`}>Open measurements and targets</Link></Card>
  </div>;
}
