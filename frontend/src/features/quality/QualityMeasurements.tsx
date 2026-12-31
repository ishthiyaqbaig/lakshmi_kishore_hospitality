import { useEffect, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";
import { Plus, Activity, Target, Layers, ArrowUpRight, X, FlaskConical } from "lucide-react";
import "./qualityMeasurements.css";
import { scopeFromSearch, scopeQuery } from "./qualityFilters";

type Entry = { id:string; measured_on:string; value:string; notes:string; superseded:boolean; assessment:string };
type Definition = { id:string; department_id:string; department:string; code:string; version:number; name:string; description:string; unit:string; target_kind:string; lower_target:string|null; upper_target:string|null; is_synthetic:boolean; status:string; approval_reference:string|null; entries:Entry[]; active_count:number };
type Report = { definitions:Definition[]; departments:{id:string;name:string}[]; permissions:Record<string,boolean>; date_from:string; date_to:string };
const inputClass="qm-input";
const numberText=(value:string|null)=>value===null?"":Number(value).toLocaleString("en-IN",{maximumFractionDigits:4});
const targetText=(d:Definition)=>d.target_kind==="none"?"No target":`${d.target_kind==="minimum"?"Minimum ":d.target_kind==="maximum"?"Maximum ":""}${numberText(d.lower_target)}${d.target_kind==="range"?" - ":""}${numberText(d.upper_target)}`;

export function QualityMeasurements() {
 const [search,setSearch]=useSearchParams(); const scope=scopeFromSearch(search);
 const [report,setReport]=useState<Report|null>(null), [error,setError]=useState(""), [loading,setLoading]=useState(true), [revision,setRevision]=useState(0);
 const [operation,setOperation]=useState(""), [selected,setSelected]=useState<Definition|null>(null), [correction,setCorrection]=useState<Entry|null>(null), [saving,setSaving]=useState(false), [notice,setNotice]=useState("");
 const dialog=useRef<HTMLDialogElement>(null);
 useEffect(()=>{if(operation)dialog.current?.showModal();else dialog.current?.close();},[operation]);
 const key=useRef({body:"",key:""}); const query=scopeQuery(scope).toString();
 useEffect(()=>{const controller=new AbortController();setLoading(true);setReport(null);setError("");apiRequestLive<Report>(`/quality/measurements/?${query}`,{signal:controller.signal}).then(r=>setReport(r.data)).catch((e:ApiErrorEnvelope)=>{if(!controller.signal.aborted)setError(e.error?.message??"Unable to load measurements.");}).finally(()=>{if(!controller.signal.aborted)setLoading(false);});return()=>controller.abort();},[query,revision]);
 const begin=(op:string,definition:Definition|null=null,entry:Entry|null=null)=>{setOperation(op);setSelected(definition);setCorrection(entry);setError("");setNotice("");key.current={body:"",key:""};};
 async function save(event:FormEvent<HTMLFormElement>) {
  event.preventDefault();setSaving(true);setError("");
  const fields=Object.fromEntries(new FormData(event.currentTarget).entries());
  const payload:Record<string,unknown>={...fields,operation};
  if(operation==="configure") { payload.is_synthetic=selected?.is_synthetic || fields.is_synthetic==="on"; payload.lower_target=fields.lower_target||null;payload.upper_target=fields.upper_target||null; }
  else {payload.definition_id=selected?.id;if(operation==="record")payload.supersedes_id=correction?.id??null;}
  const body=JSON.stringify(payload);if(key.current.body!==body)key.current={body,key:crypto.randomUUID()};
  try {await apiRequestLive("/quality/measurements/",{method:"POST",headers:{"Idempotency-Key":key.current.key},body});setOperation("");setNotice("Saved. Historical versions and corrected entries remain available.");setRevision(v=>v+1);}
  catch(e) {const err=e as ApiErrorEnvelope;setError([err.error?.message??"Unable to save.",JSON.stringify(err.error?.field_errors??err.error?.details??"")].join(" "));}
  finally {setSaving(false);}
 }
 function filter(name:string,value:string) {setSearch(current=>{const next=new URLSearchParams(current);next.set(name,value);next.set("q_period","custom");return next;});}
 const definitionCount=report?.definitions.length??0;
 const observationCount=report?.definitions.reduce((sum,d)=>sum+d.active_count,0)??0;
 const approvedCount=report?.definitions.filter(d=>d.status==="approved").length??0;
 return <section className="qm-workspace" aria-label="Quality measurements and targets">
  <header className="qm-heading"><div><div className="qm-eyebrow">MEASUREMENT LIBRARY</div><h2>Track performance. Keep the evidence.</h2><p>Measurements, target versions and trends in one place.</p></div>{report?.permissions.configure&&<button className="qm-primary" onClick={()=>begin("configure")}><Plus size={17}/>Configure measurement</button>}</header>
  <div className="qm-preview"><FlaskConical size={17}/><strong>Synthetic preview</strong><span>Illustrative values only. No approved clinical targets.</span></div>
  <div className="qm-stats" aria-label="Measurement summary">
   <div><span className="qm-stat-icon"><Layers size={18}/></span><span><small>Definition versions</small><strong>{loading?"—":definitionCount}</strong></span></div>
   <div><span className="qm-stat-icon"><Activity size={18}/></span><span><small>Observations in period</small><strong>{loading?"—":observationCount}</strong></span></div>
   <div><span className="qm-stat-icon"><Target size={18}/></span><span><small>Approved target versions</small><strong>{loading?"—":approvedCount}</strong></span></div>
  </div>
  <div className="qm-filterbar"><label>From<input className={inputClass} type="date" value={scope.date_from} onChange={e=>filter("q_from",e.target.value)}/></label><label>Through<input className={inputClass} type="date" value={scope.date_to} onChange={e=>filter("q_to",e.target.value)}/></label><label className="qm-department">Department<select className={inputClass} value={scope.department_id} onChange={e=>filter("q_department",e.target.value)}><option value="">All authorized departments</option>{report?.departments.map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label><span className="qm-filter-note">Reporting dates · IST</span></div>
  {error&&!operation&&<p role="alert" className="qm-error">{error}</p>}{notice&&<p role="status" className="qm-notice">{notice}</p>}{loading&&<div role="status" className="qm-empty">Loading measurement library…</div>}
  <dialog ref={dialog} aria-label="Measurement editor" className="qm-dialog" onCancel={e=>{e.preventDefault();if(!saving)setOperation("");}}>
  {operation&&report&&<form key={`${operation}-${selected?.id}-${correction?.id}`} onSubmit={save} className="qm-form">
   <div className="qm-form-header"><h3>{operation==="configure"?(selected?"Create configuration revision":"Configure measurement"):operation==="approve"?"Approve this target version":correction?"Correct measurement":"Record measurement"}</h3><button type="button" className="qm-icon-button" aria-label="Close editor" disabled={saving} onClick={()=>setOperation("")}><X size={20}/></button></div><p className="qm-form-help">Required fields are marked *. Changes retain previous evidence.</p>{error&&<p role="alert" className="qm-error col-span-full">{error}</p>}
   {operation==="configure"?<>
    <label>Department *<select required name="department_id" className={inputClass} defaultValue={selected?.department_id??scope.department_id}>{report.departments.filter(d=>!selected||d.id===selected.department_id).map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
    <label>Code *<input required name="code" pattern="[a-zA-Z0-9_-]+" maxLength={64} readOnly={!!selected} defaultValue={selected?.code} className={inputClass}/></label>
    <label>Name *<input required name="name" maxLength={160} defaultValue={selected?.name} className={inputClass}/></label><label>Unit *<input required name="unit" maxLength={40} defaultValue={selected?.unit} className={inputClass}/></label>
    <label>Description / collection method<textarea name="description" maxLength={4000} defaultValue={selected?.description} className={inputClass}/></label>
    <label>Target type<select name="target_kind" defaultValue={selected?.target_kind??"none"} className={inputClass}><option value="none">No target</option><option value="minimum">Minimum</option><option value="maximum">Maximum</option><option value="range">Range</option></select></label>
    <label>Lower bound (minimum / range only)<input name="lower_target" type="number" step="0.0001" defaultValue={selected?.lower_target??""} className={inputClass}/></label><label>Upper bound (maximum / range only)<input name="upper_target" type="number" step="0.0001" defaultValue={selected?.upper_target??""} className={inputClass}/></label>
    <label><input name="is_synthetic" type="checkbox" defaultChecked={selected?.is_synthetic} disabled={!!selected}/> Synthetic demonstration data</label><p>Local preview configurations are always synthetic. Every revision starts without clinical approval.</p>
   </>:operation==="record"?<>
    <p className="col-span-full">{selected?.name} · version {selected?.version} · {selected?.unit}</p><label>Measurement date *<input required readOnly={!!correction} type="date" name="measured_on" defaultValue={correction?.measured_on??report.date_to} className={inputClass}/></label><label>Measured value *<input required type="number" step="0.0001" name="value" defaultValue={correction?.value} className={inputClass}/></label><label>Notes {correction?"(correction reason required)":""}<textarea name="notes" required={!!correction} maxLength={4000} className={inputClass}/></label>
   </>:<><p className="col-span-full">Approve only against an actual authorized hospital decision. This approval applies to version {selected?.version} of {selected?.name}.</p><label>Approval document reference *<input required name="reference" maxLength={500} className={inputClass}/></label><label>Approval rationale *<textarea required name="rationale" maxLength={4000} className={inputClass}/></label><label className="col-span-full"><input type="checkbox" required/> I confirm this version matches the referenced authorized decision.</label></>}
   <div className="qm-form-footer"><button disabled={saving} type="submit" className="qm-primary">{saving?"Saving…":"Save " + (operation==="approve"?"approval":operation==="configure"?"configuration":"measurement")}</button><button type="button" disabled={saving} onClick={()=>setOperation("")} className="underline">Cancel</button></div>
  </form>}</dialog>
  {!loading&&report?.definitions.length===0&&<div className="qm-empty"><Target size={28}/><h3>Your measurement library is empty</h3><p>Configure a measurement for this department to start recording values.</p></div>}
  {!loading&&report&&report.definitions.length>0&&<div className="qm-library-label"><h3>Measurement library <span>{definitionCount}</span></h3><p>Each card represents a saved configuration version.</p></div>}
  <div className="qm-cards">{!loading&&report?.definitions.map(d=>{
   const current=d.entries.filter(e=>!e.superseded);const latest=current[current.length-1];
   return <article key={d.id} className="qm-card">
    <div className="qm-card-top"><span className="qm-dept-label">{d.department}</span><span className={`qm-badge qm-badge-${d.status}`}>{d.is_synthetic?"Synthetic":d.status}</span></div>
    <h3>{d.name}</h3><p className="qm-version">{d.code} <span>·</span> Version {d.version}</p>
    <div className="qm-value-row"><div><span className="qm-label">Latest in period</span><div className="qm-value">{latest?numberText(latest.value):"—"}<small>{d.unit}</small></div><span className="qm-date">{latest?latest.measured_on:"No observations yet"}</span></div><div className="qm-target"><span className="qm-label">{d.is_synthetic?"Illustrative target":"Target"}</span><strong>{targetText(d)}</strong><small>{d.target_kind==="none"?"Values only":d.is_synthetic?"Not clinically approved":d.status==="draft"?"Draft · not assessed":"Approved"}</small></div></div>
    <MeasurementPlot definition={d}/>
    <div className="qm-card-actions"><span>{d.active_count} observations</span><div>{report.permissions.configure&&<button className="qm-text-button" onClick={()=>begin("configure",d)}>Revise</button>}{report.permissions.create&&<button className="qm-secondary" onClick={()=>begin("record",d)}><Plus size={15}/>Record value</button>}{report.permissions.approve&&!d.is_synthetic&&d.status==="draft"&&<button className="qm-secondary" onClick={()=>begin("approve",d)}>Approve target</button>}</div></div>
    <details className="qm-evidence"><summary>View evidence &amp; configuration <ArrowUpRight size={14}/></summary><div className="qm-evidence-body"><p>{d.description}</p>{d.approval_reference&&<p>Approval reference: {d.approval_reference}</p>}<div className="qm-table-scroll"><table><caption className="sr-only">Measurement evidence for {d.name}</caption><thead><tr>{["Date","Value","Assessment","Notes",""].map((h,i)=><th key={i}>{h}</th>)}</tr></thead><tbody>{d.entries.map(e=><tr key={e.id} className={e.superseded?"qm-superseded":""}><td>{e.measured_on}</td><td className="qm-numeric">{numberText(e.value)}</td><td>{e.superseded?"Superseded — excluded":e.assessment}</td><td>{e.notes}</td><td>{!e.superseded&&report.permissions.create&&<button className="qm-text-button" onClick={()=>begin("record",d,e)}>Correct entry</button>}</td></tr>)}</tbody></table></div></div></details>
   </article>;
  })}</div>

 </section>;
}
function MeasurementPlot({definition:d}:{definition:Definition}) {
 const entries=d.entries.filter(e=>!e.superseded);if(!entries.length)return <div className="qm-chart-empty">No observations in this reporting period</div>;
 const targets=(d.is_synthetic||d.status==="approved")?[d.lower_target,d.upper_target].filter((v):v is string=>v!==null).map(Number):[];
 const values=[...entries.map(e=>Number(e.value)),...targets];const low=Math.min(...values),high=Math.max(...values),spread=high-low||1;
 const y=(value:number)=>140-(value-low)/spread*110;
 const first=Date.parse(entries[0].measured_on),last=Date.parse(entries[entries.length-1].measured_on);
 const x=(date:string)=>45+(Date.parse(date)-first)/(last-first||1)*330;
 return <figure className="qm-chart"><svg viewBox="0 0 400 180" role="img" aria-label={`${d.name}: measured values by date; dashed lines are ${d.is_synthetic?"illustrative":"approved"} targets`} className="qm-plot"><line x1="45" x2="375" y1="30" y2="30" stroke="currentColor" opacity="0.08"/><line x1="45" x2="375" y1="85" y2="85" stroke="currentColor" opacity="0.08"/><line x1="45" x2="375" y1="140" y2="140" stroke="currentColor" opacity="0.08"/><text x="0" y="34" fontSize="12">{high}</text><text x="0" y="150" fontSize="12">{low}</text>{targets.map((t,i)=><line key={i} x1="45" x2="375" y1={y(t)} y2={y(t)} stroke="#b45309" strokeDasharray="6 4"/>)}<polyline fill="none" stroke="#0f766e" strokeWidth="2" points={entries.map(e=>`${x(e.measured_on)},${y(Number(e.value))}`).join(" ")}/>{entries.map(e=><circle key={e.id} cx={x(e.measured_on)} cy={y(Number(e.value))} r="4" fill="#0f766e"><title>{e.measured_on}: {e.value} {d.unit}</title></circle>)}<text x="45" y="175" fontSize="12">{entries[0].measured_on}</text><text x="285" y="175" fontSize="12">{entries[entries.length-1].measured_on}</text></svg><figcaption><span><i/>Measured value</span>{targets.length>0&&<span><i className="qm-target-key"/>{d.is_synthetic?"Illustrative target":"Approved target"}</span>}</figcaption></figure>;
}
