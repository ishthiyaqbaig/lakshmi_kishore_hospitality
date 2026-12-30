import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { apiRequestLive } from "@/lib/api/client";
import { usePreferences } from "./usePreferences";
import { LegacyPublicCare } from "./PublicCareDefaults";
import "./public-care.css";

function copyFor<T extends object>(value:T, lang:number):T {
  const source=value as T & {translations?:Record<string,Record<string,unknown>>};
  const result={...value} as Record<string,unknown>;
  if(lang===1) for(const [key,v] of Object.entries(value)) if(key.endsWith("_te") && v) result[key.slice(0,-3)+"_en"]=v;
  return {...result,...(source.translations?.[["en","te","hi","ur"][lang]]??{})} as T;
}

type Hospital = { hospital_name:string; address_line:string; district:string; state:string; pin_code:string;
  contact_number:string; emergency_number:string; email:string; website:string };
type Link = {label:string; href:string};
type Translation = {translations?:Record<string,Record<string,string>>};
function localized<T extends Translation>(value:T, lang:number):T {
  const code=["en","te","hi","ur"][lang];
  return {...value,...(value.translations?.[code]??{})};
}
type Site = Translation & {tagline?:string; description?:string; about?:string; established_year?:number; accreditations?:string[];
  certifications?:string[]; ambulance_number?:string; logo_url?:string; banner_url?:string; hero_title?:string;
  hero_description?:string; cta?:Link; navigation?:Link[]; footer_links?:Link[]; social_links?:Link[];
  hero_primary_cta_label?:string; hero_secondary_cta_label?:string;
  enquiry_categories?:string[]; enquiry_department_ids?:string[]; appointment_department_ids?:string[]; appointment_instructions?:string;
  copyright?:string; section_order?:string[]; visible_sections?:string[]; statistics?:{label:string;value:string}[] };
type Department = Translation & {id:string; name:string; description:string; image_url?:string; featured:boolean; allows_appointments:boolean; specializations?:{id:string;name:string}[]};
type Doctor = Translation & {id:string; display_name:string; designation?:string; qualifications?:string; experience?:string;
  biography?:string; image_url?:string; department_id:string; department_name:string; specialization_name?:string;
  featured:boolean; booking_enabled:boolean; consultation_times?:{weekday:number;start_time:string;end_time:string}[]};
type Service = {translations?:Record<string,Record<string,unknown>>;id:string; image_url?:string; title_en:string; title_te?:string; description_en:string; description_te?:string};
type Notice = Translation & {id:string; title:string; body:string; priority:string};
type Page = {translations?:Record<string,Record<string,unknown>>;slug:string; title_en:string; title_te?:string; summary_en?:string; summary_te?:string};
type Detail = Page & {hero_image_url?:string; hero_title_en?:string; hero_subtitle_en?:string; body_sections?:{heading?:string;body?:string}[];
  meta_title?:string; meta_description?:string};
type Overview = {legacy_defaults?:boolean;hospital:Hospital; settings:{public_enquiries_enabled:boolean;public_appointment_requests_enabled:boolean;
  directions_url?:string; consultation_hours_en?:string; emergency_banner_en?:string;
  hero_primary_cta_label_en?:string;hero_primary_cta_label_te?:string;
  hero_secondary_cta_label_en?:string;hero_secondary_cta_label_te?:string}|null;
  navigation_pages:Page[]; featured_services:Service[];
  presentation:{site:Site|null; departments:Department[]; doctors:Doctor[]; announcements:Notice[]}};

const words: Record<string,string[]> = {
  Home:["Home","హోమ్","होम","ہوم"], About:["About","మా గురించి","परिचय","تعارف"],
  Services:["Services","సేవలు","सेवाएँ","خدمات"], Departments:["Departments","విభాగాలు","विभाग","شعبے"],
  Doctors:["Doctors","వైద్యులు","डॉक्टर","ڈاکٹر"], Contact:["Contact","సంప్రదింపు","संपर्क","رابطہ"],
  Login:["Login","లాగిన్","लॉगिन","لاگ ان"], Book:["Request appointment","అపాయింట్‌మెంట్ అభ్యర్థన","अपॉइंटमेंट अनुरोध","ملاقات کی درخواست"],
  Enquiry:["Send enquiry","విచారణ పంపండి","पूछताछ भेजें","استفسار بھیجیں"],
  Notices:["Notices","ప్రకటనలు","सूचनाएँ","اطلاعات"], Statistics:["Hospital information","ఆసుపత్రి సమాచారం","अस्पताल जानकारी","ہسپتال کی معلومات"],
  Loading:["Loading hospital information…","సమాచారం లోడ్ అవుతోంది…","जानकारी लोड हो रही है…","معلومات لوڈ ہو رہی ہیں…"],
  Error:["Hospital information is unavailable. Please try again.","సమాచారం అందుబాటులో లేదు.","जानकारी उपलब्ध नहीं है।","معلومات دستیاب نہیں ہیں۔"],
  Empty:["No published information available.","ప్రచురించిన సమాచారం లేదు.","प्रकाशित जानकारी उपलब्ध नहीं है।","شائع شدہ معلومات دستیاب نہیں۔"],
  Retry:["Retry","మళ్లీ ప్రయత్నించండి","फिर प्रयास करें","دوبارہ کوشش کریں"],
};
const tr = (key:string,lang:number)=>words[key]?.[lang]??key;
const base = "/api/v1/website/";
function LinkItem({link}:{link:Link}) {
  return <a href={link.href} rel={link.href.startsWith("https:")?"noopener noreferrer":undefined}>{link.label}</a>;
}
function Intake({mode, data, close, initialDoctor}:{mode:"appointment"|"enquiry";data:Overview;close:()=>void;initialDoctor?:Doctor}) {
  const [busy,setBusy]=useState(false), [error,setError]=useState(""), [receipt,setReceipt]=useState("");
  const [attempt,setAttempt]=useState(()=>crypto.randomUUID());
  const [department,setDepartment]=useState(initialDoctor?.department_id??""), [doctor,setDoctor]=useState(initialDoctor?.id??""), [date,setDate]=useState("");
  const [slots,setSlots]=useState<{start_ist:string;end_ist:string;status:string}[]|null>(null);
  const [slotError,setSlotError]=useState("");
  useEffect(()=>{
    setSlots(null);setSlotError("");
    if(!doctor||!date||mode!=="appointment")return;
    const controller=new AbortController();
    const query=new URLSearchParams({date,department_id:department});
    apiRequestLive<{slots:{start_ist:string;end_ist:string;status:string}[]}>(base+"public/doctors/"+encodeURIComponent(doctor)+"/availability/?"+query,{signal:controller.signal})
      .then(r=>{if(!controller.signal.aborted)setSlots(r.data.slots.filter(s=>s.status==="available"));})
      .catch(()=>{if(!controller.signal.aborted)setSlotError("Availability could not be loaded. Please choose another date or try again.");});
    return ()=>controller.abort();
  },[doctor,date,department,mode]);
  async function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();setBusy(true);setError("");
    const f=new FormData(e.currentTarget);
    const payload=mode==="appointment"?{
      requester_name:f.get("name"),mobile_number:f.get("phone"),email:f.get("email")||"",
      department_id:f.get("department"),doctor_id:f.get("doctor")||null,preferred_date:f.get("date"),preferred_slot_note:f.get("slot")||"",
      visit_reason:f.get("message"),consent_to_contact:f.get("consent")==="on",
    }:{full_name:f.get("name"),mobile_number:f.get("phone"),email:f.get("email")||"",
      subject:f.get("subject"),message:f.get("message"),enquiry_type:f.get("category")||"general",
      department_id:f.get("department")||null};
    try {
      const r=await apiRequestLive<{request_number?:string;enquiry_number?:string}>(base+"public/"+(mode==="appointment"?"appointment-requests/":"enquiries/"),
        {method:"POST",headers:{"Idempotency-Key":attempt},body:JSON.stringify(payload)});
      setReceipt(r.data.request_number||r.data.enquiry_number||"Submitted");
    } catch {setError("Unable to submit. Check the details and try again.");}
    finally {setBusy(false);}
  }
  return <div className="public-intake" role="dialog" aria-modal="true" aria-label={mode==="appointment"?"Appointment request":"Public enquiry"}>
    <div className="secure-card"><button type="button" className="outline" onClick={close}>Close</button>
      <h2>{mode==="appointment"?"Request an appointment":"Send an enquiry"}</h2>
      {receipt?<p role="status">Reference: {receipt}</p>:<form onSubmit={submit} onChange={()=>setAttempt(crypto.randomUUID())}>
        <label>Name<input name="name" required maxLength={160}/></label>
        <label>Mobile number<input name="phone" required type="tel" maxLength={20}/></label>
        <label>Email (optional)<input name="email" type="email"/></label>
        {mode==="appointment"?<>
          {data.presentation.site?.appointment_instructions&&<p>{data.presentation.site.appointment_instructions}</p>}
          <label>Department<select name="department" required value={department} onChange={e=>{setDepartment(e.target.value);setDoctor("");}}><option value="">Select department</option>
            {data.presentation.departments.filter(d=>d.allows_appointments&&(!data.presentation.site?.appointment_department_ids||data.presentation.site.appointment_department_ids.includes(d.id))).map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
          <label>Doctor (optional)<select name="doctor" value={doctor} onChange={e=>setDoctor(e.target.value)} disabled={!department}><option value="">Any available doctor</option>
            {data.presentation.doctors.filter(d=>d.department_id===department&&d.booking_enabled).map(d=><option key={d.id} value={d.id}>{d.display_name}</option>)}</select></label>
          <label>Preferred date<input name="date" type="date" required value={date} onChange={e=>setDate(e.target.value)}/></label>
          {doctor&&date&&<div role="status">{slotError||(!slots?"Checking availability…":slots.length?"Available times (IST)":"No available times on this date.")}
            {slots&&slots.length>0&&<label>Preferred time (optional)<select name="slot" key={doctor+date}><option value="">No preference</option>{slots.map(s=><option key={s.start_ist} value={s.start_ist+"–"+s.end_ist+" IST"}>{s.start_ist}–{s.end_ist}</option>)}</select></label>}
            <p>Requests require staff confirmation. Times are subject to change.</p></div>}
          <label><input name="consent" type="checkbox" required/> I agree to be contacted about this request.</label>
        </>:<>
          <label>Category<select name="category" required>{(data.presentation.site?.enquiry_categories??["general","service_info","feedback","directions","corporate"]).map(c=><option key={c} value={c}>{c.replaceAll("_"," ")}</option>)}</select></label>
          <label>Department (optional)<select name="department"><option value="">General enquiries</option>{data.presentation.departments.filter(d=>!data.presentation.site?.enquiry_department_ids||data.presentation.site.enquiry_department_ids.includes(d.id)).map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
          <label>Subject<input name="subject" required maxLength={200}/></label></>}
        <label>{mode==="appointment"?"Reason for visit":"Message"}<textarea name="message" required maxLength={mode==="appointment"?300:2000}/></label>
        {error && <p role="alert">{error}</p>}<button className="primary" disabled={busy}>Submit</button>
      </form>}
    </div>
  </div>;
}
export function DynamicPublicCare() {
  const {lang,controls}=usePreferences();
  const t=(key:string)=>tr(key,lang);
  const [params,setParams]=useSearchParams();
  const slug=params.get("page");
  const directory=params.get("directory");
  const [data,setData]=useState<Overview|null>(null), [detail,setDetail]=useState<Detail|null>(null);
  const [allServices,setAllServices]=useState<Service[]>([]);
  const [documents,setDocuments]=useState<{id:string;label:string}[]>([]);
  const [state,setState]=useState<"loading"|"ready"|"error">("loading");
  const [attempt,setAttempt]=useState(0);
  const [intake,setIntake]=useState<"appointment"|"enquiry"|null>(null);
  const [selectedDoctor,setSelectedDoctor]=useState<Doctor|undefined>();
  useEffect(()=>{
    const controller=new AbortController();
    setState("loading");setDetail(null);
    async function services() {
      if(directory!=="services") return [];
      const items:Service[]=[];
      for(let page=1;page<=100;page++) {
        const response=await apiRequestLive<Service[]>(base+"public/services/?page="+page+"&page_size=100",{signal:controller.signal});
        items.push(...response.data);
        if(page>=Number(response.meta.pagination?.total_pages??1)) break;
      }
      return items;
    }
    Promise.all([
      apiRequestLive<Overview>(base+"public/overview/",{signal:controller.signal}),
      slug?apiRequestLive<Detail>(base+"public/pages/"+encodeURIComponent(slug)+"/",{signal:controller.signal}):Promise.resolve(null),
      services(),
      directory==="documents"?apiRequestLive<{id:string;label:string}[]>(base+"public/documents/",{signal:controller.signal}):Promise.resolve(null)
    ]).then(([overview,page,serviceList,docs])=>{if(!controller.signal.aborted){setData(overview.data);setDetail(page?.data??null);setAllServices(serviceList);setDocuments(docs?.data??[]);setState("ready");}})
      .catch(()=>{if(!controller.signal.aborted){setData(null);setState("error");}});
    return ()=>controller.abort();
  },[slug,directory,attempt]);
  useEffect(()=>{
    const copy=detail?copyFor(detail,lang):null;
    document.title=copy?.meta_title||copy?.title_en||data?.hospital?.hospital_name||"NextCare";
    const tag=document.querySelector('meta[name="description"]')??document.createElement("meta");
    tag.setAttribute("name","description");tag.setAttribute("content",copy?.meta_description??"");
    if(!tag.parentNode)document.head.appendChild(tag);
    return ()=>{tag.remove();};
  },[detail,data,lang]);
  if(state==="ready" && data?.legacy_defaults) return <LegacyPublicCare/>;
  const displayDetail=detail?copyFor(detail,lang):null;
  const site=data?.presentation.site?localized(data.presentation.site,lang):null, hospital=data?.hospital;
  const jump=(id:string)=>{if(slug){setParams({});setTimeout(()=>document.getElementById(id)?.scrollIntoView(),100);}
    else document.getElementById(id)?.scrollIntoView();};
  const sections=site?.section_order??["hero","departments","doctors","services","about","statistics","announcements","contact"];
  const visible=site?.visible_sections??sections;
  const pages=data?.navigation_pages??[];
  function section(id:string) {
    if(!data || !hospital) return null;
    switch(id) {
      case "hero": return <section key={id} id="home" className="hero">
        <div>{site?.tagline && <span className="eyebrow">{site.tagline}</span>}
          <h1>{site?.hero_title||hospital.hospital_name}</h1><p>{site?.hero_description||site?.description}</p>
          <div className="row">{data.settings?.public_appointment_requests_enabled && <button className="primary" onClick={()=>setIntake("appointment")}>{site?.hero_primary_cta_label||t("Book")} →</button>}
          {visible.includes("services") && <button className="outline" onClick={()=>jump("services")}>{site?.hero_secondary_cta_label||(lang===1?data.settings?.hero_secondary_cta_label_te:data.settings?.hero_secondary_cta_label_en)||t("Services")}</button>}
          {data.settings && !site?.cta && <a className="outline" href="/login">{(lang===1?data.settings.hero_primary_cta_label_te:data.settings.hero_primary_cta_label_en)||t("Login")}</a>}
          {site?.cta && <LinkItem link={site.cta}/>}</div></div>
        {site?.banner_url?<img className="public-banner" src={site.banner_url} alt=""/>:<div className="hero-art"><strong>✚</strong><div>{hospital.hospital_name}</div></div>}
      </section>;
      case "departments": return <section key={id} id="departments" className="section"><h2>{t("Departments")}</h2>
        <div className="service-grid">{data.presentation.departments.filter(d=>d.featured).map(d=>localized(d,lang)).map(d=><article key={d.id}>{d.image_url&&<img className="public-banner" src={d.image_url} alt=""/>}<h3>{d.name}</h3><p>{d.description}</p><p>{d.specializations?.map(s=>s.name).join(" · ")}</p></article>)}</div>
        <button className="outline" onClick={()=>setParams({directory:"departments"})}>{t("Departments")} →</button></section>;
      case "doctors": return <section key={id} id="doctors" className="section"><h2>{t("Doctors")}</h2>
        {data.presentation.doctors.filter(d=>d.featured).map(d=>localized(d,lang)).map(d=><article className="doctor-row" key={d.id}>{d.image_url&&<img className="public-avatar" src={d.image_url} alt=""/>}
          <div><h3>{d.display_name}</h3><p>{[d.designation,d.specialization_name,d.department_name,d.qualifications,d.experience].filter(Boolean).join(" · ")}</p><p>{d.biography}</p>
            {d.consultation_times?.map((time,i)=><p key={i}>Day {time.weekday} · {time.start_time}–{time.end_time}</p>)}</div>
          {d.booking_enabled&&data.settings?.public_appointment_requests_enabled&&<button className="primary" onClick={()=>{setSelectedDoctor(d);setIntake("appointment");}}>{t("Book")}</button>}</article>)}
        <button className="outline" onClick={()=>setParams({directory:"doctors"})}>{t("Doctors")} →</button></section>;
      case "services": return <section key={id} id="services" className="section"><h2>{t("Services")}</h2><div className="service-grid">
        {data.featured_services.map(s=>copyFor(s,lang)).map(s=><article key={s.id}>{s.image_url&&<img className="public-banner" src={s.image_url} alt=""/>}<h3>{s.title_en}</h3><p>{s.description_en}</p></article>)}</div>
        <button className="outline" onClick={()=>setParams({directory:"services"})}>{t("Services")} →</button></section>;
      case "about": return <section key={id} id="about" className="section about"><div><span className="eyebrow">{t("About")}</span><h2>{hospital.hospital_name}</h2></div>
        <div><p>{site?.about||site?.description}</p>{site?.established_year&&<p>Established {site.established_year}</p>}
          {[...(site?.accreditations??[]),...(site?.certifications??[])].map(x=><p key={x}>{x}</p>)}</div></section>;
      case "statistics": return site?.statistics?.length?<section key={id} className="section"><h2>{t("Statistics")}</h2><div className="service-grid">
        {site.statistics.map(s=><article key={s.label}><h3>{s.value}</h3><p>{s.label}</p></article>)}</div></section>:null;
      case "announcements": return data.presentation.announcements.length?<section key={id} className="section"><h2>{t("Notices")}</h2>
        {data.presentation.announcements.map(n=>localized(n,lang)).map(n=><article key={n.id}><h3>{n.title}</h3><p>{n.body}</p></article>)}</section>:null;
      case "contact": return <section key={id} id="contact" className="section contact"><div><h2>{t("Contact")}</h2>
        <p className="lead">{hospital.hospital_name}<br/>{[hospital.address_line,hospital.district,hospital.state,hospital.pin_code].filter(Boolean).join(", ")}</p>
        {hospital.contact_number&&<p><a href={"tel:"+hospital.contact_number}>{hospital.contact_number}</a></p>}
        {hospital.emergency_number&&<p>Emergency · <a href={"tel:"+hospital.emergency_number}>{hospital.emergency_number}</a></p>}
        {site?.ambulance_number&&<p>Ambulance · <a href={"tel:"+site.ambulance_number}>{site.ambulance_number}</a></p>}
        {hospital.email&&<p><a href={"mailto:"+hospital.email}>{hospital.email}</a></p>}
        {data.settings?.directions_url?.startsWith("https://")&&<a href={data.settings.directions_url}>Directions</a>}
        {data.settings?.public_enquiries_enabled&&<button className="primary" onClick={()=>setIntake("enquiry")}>{t("Enquiry")}</button>}</div>
        <aside><p>{data.settings?.consultation_hours_en}</p><p>{data.settings?.emergency_banner_en}</p></aside></section>;
      default:return null;
    }
  }
  return <div className="public-care" dir={lang===3?"rtl":"ltr"}>
    <div className="hospital-strip"><span>{hospital?.hospital_name||"NextCare"}</span>{hospital?.emergency_number && <a href={"tel:"+hospital.emergency_number}>Emergency · {hospital.emergency_number}</a>}</div>
    <header><button className="brand" onClick={()=>{setParams({});jump("home");}}>{site?.logo_url?<img className="public-logo" src={site.logo_url} alt=""/>:<b>✚</b>}<span>{hospital?.hospital_name||"NextCare"}</span></button>
      <nav>{site?.navigation?.length?site.navigation.map(l=><LinkItem key={l.label} link={l}/>):["Home","About","Services","Contact"].map((n,i)=><button key={n} onClick={()=>jump(["home","about","services","contact"][i])}>{t(n)}</button>)}
      {pages.map(p=>copyFor(p,lang)).map(p=><button key={p.slug} onClick={()=>setParams({page:p.slug})}>{p.title_en}</button>)}</nav>
      {controls}<a className="outline" href="/login">{t("Login")}</a></header>
    <main id="home">
      {state==="loading" && <section className="section" role="status">{t("Loading")}</section>}
      {state==="error" && <section className="section" role="alert"><p>{t("Error")}</p><button className="outline" onClick={()=>setAttempt(x=>x+1)}>{t("Retry")}</button></section>}
      {state==="ready" && directory && data && <section className="section"><button className="outline" onClick={()=>setParams({})}>← {t("Home")}</button>
        <h1>{t(directory==="departments"?"Departments":directory==="doctors"?"Doctors":directory==="documents"?"Public documents":"Services")}</h1>
        <div className="service-grid">
          {directory==="departments" && data.presentation.departments.map(d=>localized(d,lang)).map(d=><article key={d.id}><h2>{d.name}</h2><p>{d.description}</p><p>{d.specializations?.map(s=>s.name).join(" · ")}</p></article>)}
          {directory==="doctors" && data.presentation.doctors.map(d=>localized(d,lang)).map(d=><article key={d.id}>{d.image_url&&<img className="public-banner" src={d.image_url} alt=""/>}<h2>{d.display_name}</h2><p>{d.department_name} · {d.designation}</p>
            <p>{d.specialization_name} · {d.qualifications}</p><p>{d.experience}</p><p>{d.biography}</p>
            {d.consultation_times?.map((t,i)=><p key={i}>{["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"][t.weekday-1]} · {t.start_time}–{t.end_time}</p>)}
            {d.booking_enabled&&data.settings?.public_appointment_requests_enabled&&<button className="primary" onClick={()=>{setSelectedDoctor(d);setIntake("appointment");}}>{t("Book")}</button>}</article>)}
          {directory==="documents" && documents.map(d=><article key={d.id}><a href={base+"public/documents/"+d.id+"/"}>{d.label} · PDF</a></article>)}
          {directory==="services" && allServices.map(s=>copyFor(s,lang)).map(s=><article key={s.id}>{s.image_url&&<img className="public-banner" src={s.image_url} alt=""/>}<h2>{s.title_en}</h2><p>{s.description_en}</p></article>)}
        </div></section>}
      {state==="ready" && !directory && (displayDetail?<article className="section"><button className="outline" onClick={()=>setParams({})}>← {t("Home")}</button>
        {displayDetail.hero_image_url&&<img className="public-banner" src={displayDetail.hero_image_url} alt=""/>}
        <h1>{displayDetail.hero_title_en||displayDetail.title_en}</h1><p>{displayDetail.hero_subtitle_en||displayDetail.summary_en}</p>
        {displayDetail.body_sections?.map((s,i)=><section key={i}><h2>{s.heading}</h2><p>{s.body}</p></section>)}</article>:
        sections.filter(id=>visible.includes(id)).map(section))}
    </main>
    <footer><a href="/staff-login">Staff login</a><span>{hospital?.hospital_name}</span>
      {site?.footer_links?.map(l=><LinkItem key={l.label} link={l}/>)}{site?.social_links?.map(l=><LinkItem key={l.label} link={l}/>)}
      <span>{site?.copyright}</span></footer>
    {intake&&data&&<Intake mode={intake} data={data} initialDoctor={selectedDoctor} close={()=>{setIntake(null);setSelectedDoctor(undefined);}}/>}
  </div>;
}


/** Read-only rendering of an authorized editor's draft using public styles. */
export function PublicContentPreview({kind,content}:{kind:string;content:Record<string,unknown>}) {
  const str=(key:string)=>typeof content[key]==="string"?String(content[key]):"";
  const imageId=str("hero_image_id")||str("image_id")||str("banner_id");
  const image=imageId?"/api/v1/website/public/media/"+encodeURIComponent(imageId)+"/":"";
  const sections=Array.isArray(content.body_sections)?content.body_sections as {heading?:string;body?:string}[]:[];
  return <div className="public-care"><main>
    {kind==="site"?<section className="hero"><div>{str("tagline")&&<span className="eyebrow">{str("tagline")}</span>}
      <h1>{str("hero_title")||"Homepage"}</h1><p>{str("hero_description")||str("description")}</p></div>
      {image&&<img className="public-banner" src={image} alt=""/>}</section>:
      <article className="section">{image&&<img className="public-banner" src={image} alt=""/>}
        <h1>{str("hero_title_en")||str("title_en")||str("display_name")||str("title")||"Draft"}</h1>
        <p>{str("hero_subtitle_en")||str("summary_en")||str("description_en")||str("description")||str("biography")||str("body")}</p>
        {sections.map((section,i)=><section key={i}><h2>{section.heading}</h2><p>{section.body}</p></section>)}
      </article>}
  </main></div>;
}
