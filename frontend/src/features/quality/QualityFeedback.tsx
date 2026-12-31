import { useEffect, useRef, useState } from "react";
import { MessageSquare, Search, Star, ArrowUpRight } from "lucide-react";
import { apiRequestLive } from "@/lib/api/client";
import { QualityMutation, type OperationMetadata } from "./QualityMutation";
import { readable } from "./qualityFilters";
import "./qualityActions.css";
import "./qualityFeedback.css";

type Feedback = { id:string; feedback_number:string; rating:number; category:string; comments:string; submitted_at:string; linked_grievance_number?:string|null; linked_grievance_status?:string|null };
export function QualityFeedback() {
 const [rows,setRows]=useState<Feedback[]>([]),[metadata,setMetadata]=useState<OperationMetadata|null>(null);
 const [loading,setLoading]=useState(true),[error,setError]=useState(""),[revision,setRevision]=useState(0),[notice,setNotice]=useState("");
 const [term,setTerm]=useState(""),[category,setCategory]=useState("all"),[rating,setRating]=useState("all"),[page,setPage]=useState(1);
 const [selected,setSelected]=useState<Feedback|null>(null); const dialog=useRef<HTMLDialogElement>(null);
 useEffect(()=>{if(selected)dialog.current?.showModal();else dialog.current?.close();},[selected]);
 useEffect(()=>{
  const c=new AbortController();setLoading(true);setError("");setRows([]);setMetadata(null);
  (async()=>{
   const m=await apiRequestLive<OperationMetadata>("/quality/operations/",{signal:c.signal});
   const all:Feedback[]=[];let current=1,pages=1;
   do {const r=await apiRequestLive<Feedback[]>(`/quality/feedback/?page=${current}&page_size=100`,{signal:c.signal});all.push(...r.data);pages=Number(r.meta.pagination?.total_pages??1);current++;} while(current<=pages);
   if(!c.signal.aborted){setRows(all);setMetadata(m.data);}
  })().catch(e=>{if(!c.signal.aborted)setError(e.error?.message??"Feedback could not be loaded.");}).finally(()=>{if(!c.signal.aborted)setLoading(false);});
  return()=>c.abort();
 },[revision]);
 const categories=[...new Set(rows.map(r=>r.category))].sort();
 const filtered=rows.filter(r=>(category==="all"||r.category===category)&&(rating==="all"||r.rating===Number(rating))&&`${r.feedback_number} ${r.comments}`.toLowerCase().includes(term.trim().toLowerCase()));
 const pages=Math.max(1,Math.ceil(filtered.length/10)),current=Math.min(page,pages),visible=filtered.slice((current-1)*10,current*10);
 const average=rows.length?(rows.reduce((sum,r)=>sum+r.rating,0)/rows.length).toFixed(1):"—";
 const unavailable=loading||Boolean(error);
 return <section className="qa-workspace qf-workspace" aria-label="Patient feedback">
  <header className="qa-heading"><div><div className="qa-eyebrow">PATIENT EXPERIENCE</div><h2>Listen. Understand. Follow through.</h2><p>Review patient feedback and register a linked grievance when follow-up is needed.</p></div><span className="qf-source"><MessageSquare size={15}/>Patient Portal feedback</span></header>
  <div className="qa-stats">{[["Feedback received",rows.length],["Average rating · out of 5",average],["Feedback categories",categories.length]].map(([label,value])=><div key={String(label)}><div><span>{label}</span><strong>{unavailable?"—":value}</strong></div></div>)}</div>
  <p className="qa-scope-note">All dates · Authorized feedback only · Summary values cover the full register.</p>
  {!unavailable&&rows.length>0&&<section className="qf-distribution" aria-label="Rating distribution"><div><h3>Ratings at a glance</h3><p>Patient-reported scores</p></div><div className="qf-bars">{[5,4,3,2,1].map(n=>{const count=rows.filter(r=>r.rating===n).length;return <div key={n} aria-label={`${n} stars: ${count} responses`}><span>{n}<Star size={11} aria-hidden="true"/></span><div className="qf-track"><div style={{width:`${count/rows.length*100}%`}}/></div><strong>{count}</strong></div>;})}</div></section>}
  <form className="qa-filterbar" onSubmit={e=>e.preventDefault()}><label className="qa-search">Search feedback<div><Search size={16}/><input placeholder="Search reference or comments" value={term} onChange={e=>{setTerm(e.target.value);setPage(1);}}/></div></label><label>Category<select value={category} onChange={e=>{setCategory(e.target.value);setPage(1);}}><option value="all">All categories</option>{categories.map(c=><option key={c} value={c}>{readable(c)}</option>)}</select></label><label>Rating<select value={rating} onChange={e=>{setRating(e.target.value);setPage(1);}}><option value="all">All ratings</option>{[5,4,3,2,1].map(n=><option key={n} value={n}>{n} / 5</option>)}</select></label><button type="button" className="qa-secondary" onClick={()=>{setTerm("");setCategory("all");setRating("all");setPage(1);}}>Reset</button></form>
  {notice&&<p role="status" className="qa-notice">{notice}</p>}
  <div className="qa-list-heading"><h3>Feedback register<span>{unavailable?"—":filtered.length}</span></h3><span className="qf-count">Newest first</span></div>
  {loading?<div className="qa-empty" role="status">Loading authorized feedback…</div>:error?<div className="qa-error" role="alert">{error}<button onClick={()=>setRevision(v=>v+1)}>Retry</button></div>:!filtered.length?<div className="qa-empty"><MessageSquare size={28}/><h3>No matching feedback</h3><p>{rows.length?"Adjust your search or reset the filters.":"No feedback is available in your authorized scope."}</p></div>:<div className="qa-table-panel"><div className="qa-table-scroll"><table><caption className="sr-only">Patient feedback and authorized grievance follow-up</caption><thead><tr><th>Feedback</th><th>Rating & category</th><th>Received</th><th>Follow-up</th></tr></thead><tbody>{visible.map(r=><tr key={r.id}><td><span className="qa-record-number">{r.feedback_number}</span><p className="qf-comment">{r.comments||"No written comment provided."}</p></td><td><span className="qf-rating"><Star size={14} aria-hidden="true"/>{r.rating}<small>/ 5</small></span><span className="qa-action-type">{readable(r.category)}</span></td><td><time dateTime={r.submitted_at}>{new Date(r.submitted_at).toLocaleDateString(undefined,{day:"2-digit",month:"short",year:"numeric"})}</time><small className="qa-department-name">{new Date(r.submitted_at).toLocaleTimeString(undefined,{hour:"2-digit",minute:"2-digit"})}</small></td><td>{r.linked_grievance_number ? <span className="qa-action-type">{r.linked_grievance_number} · {readable(r.linked_grievance_status ?? "")}</span> : metadata?.forms?.grievances?<button className="qf-followup" aria-label={`Register linked grievance for ${r.feedback_number}`} onClick={()=>setSelected(r)}>Register grievance<ArrowUpRight size={14}/></button>:<span className="qf-count">View only</span>}</td></tr>)}</tbody></table></div><div className="qa-pagination"><span>{(current-1)*10+1}–{Math.min(current*10,filtered.length)} of {filtered.length} feedback records</span><div><button disabled={current<=1} onClick={()=>setPage(current-1)}>Previous</button><span>Page {current} of {pages}</span><button disabled={current>=pages} onClick={()=>setPage(current+1)}>Next</button></div></div></div>}
  <p className="qf-footnote">Feedback retains its original patient-reported rating. Grievance registration follows the existing authorized review workflow.</p>
  <dialog ref={dialog} className="qa-dialog" aria-label="Register linked grievance" onCancel={e=>e.preventDefault()}>{selected&&metadata&&<><div className="qa-dialog-title">FOLLOW UP · {selected.feedback_number}</div><QualityMutation key={selected.id} operation="grievances" endpoint="/quality/grievances/" metadata={metadata} defaults={{source_portal_feedback_id:selected.id,subject:`Feedback follow-up ${selected.feedback_number}`,description:selected.comments}} cancel={()=>setSelected(null)} done={()=>{setSelected(null);setNotice("Linked grievance registered with the authorized Quality service.");}}/></>}</dialog>
 </section>;
}
