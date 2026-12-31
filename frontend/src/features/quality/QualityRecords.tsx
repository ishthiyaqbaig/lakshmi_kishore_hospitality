import { QualityIncidents } from "./QualityIncidents";
import { QualityGrievances } from "./QualityGrievances";
import { QualityInfections } from "./QualityInfections";
import { useEffect, useState } from "react";
import { QualityAudits } from "./QualityAudits";
import { QualityActions } from "./QualityActions";
import { Card } from "@/components/ui/card";
import { apiRequestLive } from "@/lib/api/client";
import { QualityExports } from "./QualityExports";
import { QualityMutation, type OperationMetadata } from "./QualityMutation";
import { QualityRecordActions } from "./QualityRecordActions";
import { readable, type QualityResource } from "./qualityFilters";

type Row = Record<string, unknown>;
const summaryFields = ["audit_run_number", "checklist_code", "template_snapshot", "responses", "score_percent", "non_compliant_count", "critical_failure_count", "findings_summary", "audited_by", "audited_at", "incident_number", "incident_domain", "grievance_number", "source_channel", "source_portal_feedback", "capa_number", "action_type", "surveillance_number", "infection_type", "organism_or_exposure", "clinical_or_unit_notes", "isolation_required", "outbreak_flag", "record_number", "title", "subject", "description", "action_description", "action_plan", "severity", "status", "is_confidential", "harm_reached_patient", "is_medication_related", "immediate_containment_taken", "category_code", "department", "assigned_department", "target_department", "patient", "encounter", "admission", "reported_by", "submitted_by", "investigator", "assigned_to_user", "owner_user", "assigned_at", "occurred_at", "detected_at", "created_at", "sla_due_at", "due_date", "investigation_findings", "root_cause_analysis", "reviewed_by", "reviewed_at", "implementation_notes", "implemented_at", "verification_notes", "verified_by", "verified_at", "resolved_at", "resolution_summary", "root_cause_summary", "containment_notes", "closed_at", "closure_summary", "closure_notes"];
function QualityRecordsLegacy({ resource, query, label, recordId, back, openRecord, page, setPage }: { resource: QualityResource; query: string; label: string; recordId: string | null; back: () => void; openRecord: (id: string) => void; page: number; setPage: (page: number) => void }) {
  const [rows, setRows] = useState<Row[]>([]);
  const [total, setTotal] = useState(0);
  const [pages, setPages] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [metadata, setMetadata] = useState<OperationMetadata | null>(null);
  const [creating, setCreating] = useState(false);
  const [notice, setNotice] = useState("");
  const [filter, setFilter] = useState({search: "", status: "", ordering: ""});
  const [applied, setApplied] = useState(filter);
  useEffect(() => { const c = new AbortController(); apiRequestLive<OperationMetadata>("/quality/operations/", {signal:c.signal}).then(r=>setMetadata(r.data)).catch(()=>setMetadata(null)); return ()=>c.abort(); }, [resource]);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError(""); setRows([]);
    const params = recordId ? new URLSearchParams({ record_id: recordId }) : new URLSearchParams(query);
    if (!recordId) Object.entries(applied).forEach(([k,v])=>{if(v)params.set(k,v);});
    params.set("page", String(recordId ? 1 : page)); params.set("page_size", "20");
    apiRequestLive<Row[]>(`/quality/${resource}/?${params}`, { signal: controller.signal }).then(result => {
      if (controller.signal.aborted) return;
      setRows(Array.isArray(result.data) ? result.data : []); setTotal(Number(result.meta?.pagination?.count ?? 0)); setPages(Number(result.meta?.pagination?.total_pages ?? 1));
    }).catch((e: { error?: { message?: string } }) => { if (!controller.signal.aborted) setError(e.error?.message ?? "Quality records could not be loaded."); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [resource, query, recordId, page, revision, applied]);
  return <Card className="space-y-4 p-5"><button className="underline" onClick={back}>← {recordId && query ? "Back to filtered records" : "Back to Quality overview"}</button><h2 className="text-xl font-semibold">{recordId ? "Quality record details" : label}</h2>
    {!recordId && metadata?.exports?.includes(resource) && <QualityExports resource={resource} query={(()=>{const p=new URLSearchParams(query);Object.entries(applied).forEach(([k,v])=>{if(v)p.set(k,v);});return p.toString();})()} />}
    {notice && <p role="status">{notice}</p>}
    {!recordId && <form className="flex flex-wrap gap-3" onSubmit={e=>{e.preventDefault();setApplied(filter);setPage(1);}}><label>Search<input className="rounded border bg-background p-2" value={filter.search} onChange={e=>setFilter({...filter,search:e.target.value})}/></label><label>Status<select className="rounded border bg-background p-2" value={filter.status} onChange={e=>setFilter({...filter,status:e.target.value})}><option value="">All</option>{(resource === "incidents" ? ["reported","assigned","under_investigation","investigation_reviewed","capa_pending","closed"] : resource === "grievances" ? ["registered","assigned","under_review","resolved","closed"] : resource === "infections" ? ["detected","under_surveillance","contained","closed"] : resource === "capas" ? ["open","in_progress","implemented","verified","cancelled"] : ["completed","capa_required"]).map(v=><option key={v} value={v}>{readable(v)}</option>)}</select></label><label>Sort<select className="rounded border bg-background p-2" value={filter.ordering} onChange={e=>setFilter({...filter,ordering:e.target.value})}><option value="">Default</option><option value="created_at">Oldest</option><option value="-created_at">Newest</option><option value="status">Status</option></select></label><button className="underline">Apply list filters</button></form>}
    {!recordId && metadata?.forms?.[resource] && <button className="rounded bg-teal-700 px-4 py-2 text-white" onClick={()=>setCreating(true)}>Register {resource === "capas" ? "corrective / preventive action" : readable(resource)}</button>}
    {creating && metadata && <QualityMutation operation={resource} endpoint={`/quality/${resource}/`} metadata={metadata} cancel={()=>setCreating(false)} done={row=>{setCreating(false);setNotice("Record saved.");setRevision(v=>v+1);openRecord(String(row.id));}}/>}
    {recordId && rows[0] && metadata && <QualityRecordActions resource={resource} row={rows[0]} metadata={metadata} saved={()=>{setNotice("Workflow action saved.");setRevision(v=>v+1);}}/>}
    {!recordId && !loading && !error && <p className="text-sm text-muted-foreground">{total} matching records · Server-filtered results</p>}
    {loading ? <p role="status">Loading authorized records…</p> : error ? <div role="alert">{error}<button className="ml-3 underline" onClick={() => setRevision(v => v + 1)}>Retry</button></div> : rows.length === 0 ? <p>No records found in this authorized scope.</p> : recordId ? <dl className="grid gap-4 sm:grid-cols-2">{summaryFields.filter(key => rows[0][key] !== undefined && rows[0][key] !== null && rows[0][key] !== "").map(key => <div key={key} className="min-w-0"><dt className="text-sm capitalize text-muted-foreground">{readable(key)}</dt><dd className="whitespace-pre-wrap break-words">{typeof rows[0][key] === "object" ? JSON.stringify(rows[0][key],null,2) : String(rows[0][key])}</dd></div>)}</dl> : <><div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr><th className="p-3">Record</th><th className="p-3">Description</th><th className="p-3">Status</th><th className="p-3">Details</th></tr></thead><tbody>{rows.map(row => <tr key={String(row.id)} className="border-t"><td className="p-3">{String(row.incident_number ?? row.grievance_number ?? row.capa_number ?? row.surveillance_number ?? row.audit_run_number ?? row.record_number ?? readable(resource))}</td><td className="max-w-md p-3">{String(row.title ?? row.subject ?? row.action_description ?? row.action_plan ?? row.organism_or_exposure ?? (row.checklist_code ? `${row.checklist_code} (${row.score_percent ?? 0}%)` : null) ?? row.infection_type ?? "Quality record")}</td><td className="p-3">{readable(String(row.status ?? ""))}</td><td className="p-3"><button className="underline" onClick={() => openRecord(String(row.id))}>View record</button></td></tr>)}</tbody></table></div><div className="flex items-center gap-4"><button className="rounded border p-2 disabled:opacity-50" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button><span>Page {page} of {pages}</span><button className="rounded border p-2 disabled:opacity-50" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</button></div></>}
  </Card>;
}

export function QualityRecords(props: Parameters<typeof QualityRecordsLegacy>[0]) {
  return props.resource === "incidents" ? <QualityIncidents {...props}/> : props.resource === "grievances" ? <QualityGrievances {...props}/> : props.resource === "infections" ? <QualityInfections {...props}/> : props.resource === "capas" ? <QualityActions {...props}/> : props.resource === "checklists/runs" ? <QualityAudits {...props}/> : <QualityRecordsLegacy {...props}/>;
}
