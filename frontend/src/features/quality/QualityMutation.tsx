import { useEffect, useRef, useState } from "react";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";
import { readable } from "./qualityFilters";

type Field = { name: string; label: string; type: string; required: boolean; default?: unknown; choices?: { value: string; label: string }[]; fields?: Field[]; max_length?: number; min_value?: number; max_value?: number };
export type OperationMetadata = { forms: Record<string, Field[]>; departments: { id: string; name: string }[]; user_id: string; exports?: string[]; staff?: {id:string;name:string}[] };
type Values = Record<string, unknown>;
const input = "w-full rounded border bg-background p-2 text-foreground";
function initial(fields: Field[]): Values { return Object.fromEntries(fields.filter(f => f.default !== undefined).map(f => [f.name, f.default])); }
function Fields({ fields, values, change, departments, categories, staff = [] }: { fields: Field[]; values: Values; change: (name: string, value: unknown) => void; departments: OperationMetadata["departments"]; categories: { id: string; name: string }[]; staff?: {id:string;name:string}[] }) {
  return <>{fields.map(f => {
    const value = values[f.name];
    const options = ["assigned_to_user_id","investigator_id","owner_user_id"].includes(f.name) ? staff.map(u=>({value:u.id,label:u.name})) : f.name.endsWith("department_id") ? departments.map(d => ({ value: d.id, label: d.name })) : f.name === "category_config_id" ? categories.map(d => ({ value: d.id, label: d.name })) : f.choices;
    if (f.type === "items") {
      const rows = (value ?? []) as Values[];
      return <fieldset key={f.name} className="col-span-full space-y-3 rounded border p-3"><legend>{f.label}</legend>{rows.map((row, index) => <div key={index} className="grid gap-3 border-b pb-3 sm:grid-cols-2"><Fields fields={f.fields ?? []} values={row} change={(n,v) => change(f.name, rows.map((r,i) => i === index ? { ...r, [n]: v } : r))} departments={departments} categories={categories} staff={staff} /><button type="button" className="underline" onClick={() => change(f.name, rows.filter((_,i) => i !== index))}>Remove item {index + 1}</button></div>)}<button type="button" className="underline" onClick={() => change(f.name, [...rows, initial(f.fields ?? [])])}>Add {f.label.toLowerCase()} item</button></fieldset>;
    }
    return <label key={f.name} className={`grid gap-1 text-sm ${f.type === "textarea" ? "col-span-full" : ""}`}>{f.label}{f.required ? " *" : " (optional)"}
      {f.type === "boolean" && f.required ? <select className={input} required value={value === undefined ? "" : String(value)} onChange={e=>change(f.name,e.target.value==="true")}><option value="">Select…</option><option value="true">Yes</option><option value="false">No</option></select> : f.type === "boolean" ? <input type="checkbox" checked={Boolean(value)} onChange={e => change(f.name, e.target.checked)} /> : options ? <select className={input} required={f.required} value={String(value ?? "")} onChange={e => change(f.name,e.target.value)}><option value="">Select…</option>{options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}</select> : f.type === "textarea" ? <textarea className={input} rows={3} required={f.required} maxLength={f.max_length} value={String(value ?? "")} onChange={e => change(f.name,e.target.value)} /> : <input className={input} type={f.type} required={f.required} maxLength={f.max_length} min={f.min_value} max={f.max_value} value={String(value ?? "")} onChange={e => change(f.name, f.type === "number" && e.target.value ? Number(e.target.value) : e.target.value)} />}
    </label>;
  })}</>;
}
function payload(fields: Field[], values: Values): Values {
  return Object.fromEntries(fields.filter(f => values[f.name] !== "" && values[f.name] !== undefined && values[f.name] !== null).map(f => [f.name, f.type === "datetime-local" ? new Date(String(values[f.name])).toISOString() : f.type === "items" ? (values[f.name] as Values[]).map(v => payload(f.fields ?? [],v)) : values[f.name]]));
}
export function QualityMutation({ operation, endpoint, metadata, defaults = {}, done, cancel }: { operation: string; endpoint: string; metadata: OperationMetadata; defaults?: Values; done: (row: Values) => void; cancel: () => void }) {
  const fields = metadata?.forms?.[operation] ?? [];
  const [values, setValues] = useState<Values>(() => ({ ...initial(fields), ...defaults }));
  const [categories, setCategories] = useState<{ id: string; name: string }[]>([]);
  const [error, setError] = useState(""); const [saving,setSaving] = useState(false); const [confirm,setConfirm] = useState(false);
  const key = useRef({ body: "", key: "" });
  useEffect(() => {
    if (!fields.some(f => f.name === "category_config_id")) return;
    const controller = new AbortController();
    const domain = operation === "grievances" ? "complaint" : operation === "infections" ? "infection_control" : values.incident_domain === "medication_safety" ? "medication_safety" : "incident";
    (async () => { const all: { id: string; name: string }[] = []; let page=1, pages=1; do { const r=await apiRequestLive<{id:string;name:string;is_active:boolean;is_hospital_approved:boolean}[]>(`/quality/categories/?domain_type=${domain}&page_size=100&page=${page}`,{signal:controller.signal}); all.push(...r.data.filter(c => c.is_active && c.is_hospital_approved)); pages=Number(r.meta.pagination?.total_pages ?? 1); page++; } while(page<=pages); if(!controller.signal.aborted)setCategories(all); })().catch(() => { if(!controller.signal.aborted)setError("Approved categories could not be loaded. Retry by reopening the form."); });
    return () => controller.abort();
  }, [operation, values.incident_domain]);
  async function save() {
    setSaving(true); setError("");
    try {
      const body=JSON.stringify(payload(fields,values));
      if(key.current.body !== body) key.current={body,key:crypto.randomUUID()};
      const result=await apiRequestLive<Values>(endpoint,{method:"POST",headers:{"Idempotency-Key":key.current.key},body});
      done(result.data);
    } catch(e) { const err=e as ApiErrorEnvelope; setError([err.error?.message ?? "Unable to save Quality record.", err.error?.field_errors ? JSON.stringify(err.error.field_errors) : "", err.error?.details ? JSON.stringify(err.error.details) : ""].filter(Boolean).join(" ")); setConfirm(false); }
    finally { setSaving(false); }
  }
  return <section className="space-y-4 rounded-lg border bg-background p-5"><h3 className="text-lg font-semibold">{readable(operation.replaceAll("/", " · "))}</h3><p className="text-sm text-muted-foreground">Required fields are marked *. Related record IDs must refer to authorized existing records. Dates use your browser's local time.</p>{error && <p role="alert" className="text-red-700 dark:text-red-300">{error}</p>}<form onSubmit={e => {e.preventDefault();setConfirm(true);}} className="grid gap-4 sm:grid-cols-2"><Fields fields={fields} values={values} change={(n,v) => {setValues(p=>({...p,[n]:v}));setConfirm(false);}} departments={metadata.departments} categories={categories} staff={metadata.staff}/><div className="col-span-full flex gap-3"><button disabled={saving} className="rounded bg-teal-700 px-4 py-2 text-white" type="submit">Review submission</button><button disabled={saving} type="button" onClick={cancel} className="underline">Cancel</button></div></form>{confirm && <div role="alertdialog" aria-label="Confirm Quality submission" className="space-y-3 rounded border p-4"><p>Save these details to the hospital record? The backend will enforce permissions and lifecycle rules.</p><button disabled={saving} onClick={() => void save()} className="rounded bg-teal-700 px-4 py-2 text-white">{saving ? "Saving…" : "Confirm and save"}</button><button disabled={saving} onClick={()=>setConfirm(false)} className="ml-3 underline">Continue editing</button></div>}</section>;
}
