import { useEffect, useState, type FormEvent } from "react";
import { ExternalLink, Globe, Image, RefreshCw } from "lucide-react";
import { apiRequestLive } from "@/lib/api/client";
import { useAuth } from "@/features/iam/authContextHelpers";
import { usePreferences } from "@/app/usePreferences";

type Content = Record<string, unknown>;
type Row = { id: string; kind: string; key: string; draft: Content; published: Content | null; archived: boolean; version: number };
type Page = Content & { id: string; slug: string; status: string; title_en: string };
type Media = { id: string; label: string; published: boolean; usage?:{kind:string;label:string;status:string}[] };
type Target = { id: string; name: string; department?: string; specializations?:{id:string;name:string}[] };
type Targets = { departments: Target[]; doctors: Target[]; branding?:Target[] };
type Section = "Overview" | "Website" | "Hospital info" | "Homepage" | "Navigation" | "Intake routing" | "Departments" | "Doctors" | "Services" | "Pages" | "Announcements" | "Media" | "Settings" | "Enquiries" | "Requests" | "History";
const navigationGroups: {label:string; sections:Section[]}[] = [
  {label:"Overview",sections:["Overview"]},
  {label:"Website",sections:["Website","Homepage","Hospital info","Navigation","Settings"]},
  {label:"Directory",sections:["Departments","Doctors","Services"]},
  {label:"Content",sections:["Pages","Announcements","Media"]},
  {label:"Requests & history",sections:["Intake routing","Enquiries","Requests","History"]},
];
const translated: Record<string,string[]> = {
  "Directory":["డైరెక్టరీ","निर्देशिका","فہرست"], "Content":["కంటెంట్","सामग्री","مواد"],
  "Requests & history":["అభ్యర్థనలు మరియు చరిత్ర","अनुरोध और इतिहास","درخواستیں اور تاریخ"],
  "Overview":["అవలోకనం","सारांश","جائزہ"], "Website":["వెబ్‌సైట్","वेबसाइट","ویب سائٹ"],
  "Hospital info":["ఆసుపత్రి సమాచారం","अस्पताल जानकारी","ہسپتال کی معلومات"],
  "Homepage":["హోమ్‌పేజీ","मुखपृष्ठ","مرکزی صفحہ"], "Navigation":["నావిగేషన్","नेविगेशन","رہنمائی"],
  "Departments":["విభాగాలు","विभाग","شعبے"], "Doctors":["వైద్యులు","डॉक्टर","ڈاکٹر"],
  "Services":["సేవలు","सेवाएँ","خدمات"], "Pages":["పేజీలు","पृष्ठ","صفحات"],
  "Announcements":["ప్రకటనలు","सूचनाएँ","اعلانات"], "Media":["మీడియా","मीडिया","میڈیا"],
  "Settings":["సెట్టింగ్‌లు","सेटिंग्स","ترتیبات"], "Enquiries":["విచారణలు","पूछताछ","استفسارات"],
  "Requests":["అభ్యర్థనలు","अनुरोध","درخواستیں"], "History":["చరిత్ర","इतिहास","تاریخ"],
  "Website management":["వెబ్‌సైట్ నిర్వహణ","वेबसाइट प्रबंधन","ویب سائٹ کا انتظام"],
  "Save draft":["ముసాయిదా సేవ్ చేయండి","मसौदा सहेजें","مسودہ محفوظ کریں"],
  "Preview":["ముందస్తు వీక్షణ","पूर्वावलोकन","پیش نظارہ"], "Publish":["ప్రచురించండి","प्रकाशित करें","شائع کریں"],
  "Unpublish":["ప్రచురణ రద్దు","अप्रकाशित करें","اشاعت ہٹائیں"], "Archive":["ఆర్కైవ్","संग्रहित करें","محفوظ خانہ"],
};
function localLabel(label:string,lang:number) {return lang?translated[label]?.[lang-1]??label:label;}
const base = "/website/";
async function read<T>(path: string, options?: RequestInit): Promise<T> {
  return (await apiRequestLive<T>(base + path, options)).data;
}
async function list<T>(path: string): Promise<T[]> {
  const result: T[] = [];
  for (let page = 1; page <= 100; page++) {
    const response = await apiRequestLive<T[]>(base + path + (path.includes("?") ? "&" : "?") + "page=" + page + "&page_size=100");
    result.push(...response.data);
    const total = Number(response.meta.pagination?.total_pages ?? 1);
    if (page >= total) return result;
  }
  throw Error("Too many records. Narrow the selection.");
}
function send<T>(path: string, method: string, value: unknown) {
  return read<T>(path, { method, headers: method==="POST"?{"Idempotency-Key":crypto.randomUUID()}:undefined, body: JSON.stringify(value) });
}
function message(error: unknown) {
  if (error && typeof error === "object" && "error" in error) {
    const e = error.error as { message?: string; field_errors?: Record<string, string[]> };
    return [e.message, ...Object.values(e.field_errors ?? {}).flat()].filter(Boolean).join(" ");
  }
  return error instanceof Error ? error.message : "Request failed. Check your access and try again.";
}
const text = (v: unknown) => typeof v === "string" ? v : "";
const array = (v: unknown): Content[] => Array.isArray(v) ? v as Content[] : [];
const inputClass = "w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-primary";
const buttonClass = "rounded-lg border border-line px-3 py-2 text-sm font-semibold text-ink hover:bg-canvas disabled:opacity-50";
const primary = "rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white disabled:opacity-50";
const sectionNames = ["hero", "departments", "doctors", "services", "about", "statistics", "announcements", "contact"];
type Field = { key: string; label: string; type?: "long" | "bool" | "number" | "date" | "image" | "lines" | "links" | "stats" | "sections" | "sectionsBody" | "priority" | "pageType" };
const siteFields: Field[] = [
  {key:"tagline",label:"Tagline"}, {key:"description",label:"Hospital description",type:"long"},
  {key:"about",label:"About the hospital",type:"long"}, {key:"established_year",label:"Established year",type:"number"},
  {key:"accreditations",label:"Accreditations (one per line)",type:"lines"}, {key:"certifications",label:"Certifications (one per line)",type:"lines"},
  {key:"ambulance_number",label:"Public ambulance number"}, {key:"logo_id",label:"Public logo",type:"image"},
  {key:"hero_primary_cta_label",label:"Appointment button label"},{key:"hero_secondary_cta_label",label:"Services button label"},
  {key:"hero_title",label:"Homepage heading"}, {key:"hero_description",label:"Homepage description",type:"long"},
  {key:"banner_id",label:"Homepage banner",type:"image"}, {key:"cta",label:"Homepage call to action",type:"links"},
  {key:"section_order",label:"Homepage section order",type:"sections"}, {key:"visible_sections",label:"Visible homepage sections",type:"sections"},
  {key:"statistics",label:"Verified public statistics",type:"stats"}, {key:"navigation",label:"Navigation links",type:"links"},
  {key:"footer_links",label:"Footer links",type:"links"}, {key:"social_links",label:"Social links",type:"links"},
  {key:"copyright",label:"Copyright text"}
];
const fields: Record<string, Field[]> = {
  site: siteFields,
  department: [{key:"description",label:"Public description",type:"long"},{key:"image_id",label:"Department image",type:"image"},{key:"order",label:"Display order",type:"number"},{key:"featured",label:"Featured",type:"bool"},{key:"visible",label:"Publicly visible",type:"bool"}],
  doctor: [{key:"display_name",label:"Public display name"},{key:"designation",label:"Designation"},{key:"qualifications",label:"Qualifications"},{key:"experience",label:"Experience"},{key:"biography",label:"Professional biography",type:"long"},{key:"image_id",label:"Profile photograph",type:"image"},{key:"order",label:"Display order",type:"number"},{key:"featured",label:"Featured",type:"bool"},{key:"visible",label:"Publicly visible",type:"bool"},{key:"booking_enabled",label:"Allow public booking requests",type:"bool"},{key:"show_schedule",label:"Show consultation timings",type:"bool"}],
  announcement: [{key:"priority",label:"Priority",type:"priority"},{key:"title",label:"Notice title"},{key:"body",label:"Notice text",type:"long"},{key:"starts_at",label:"Publish from",type:"date"},{key:"ends_at",label:"Expires at",type:"date"},{key:"visible",label:"Visible",type:"bool"}],
  page: [{key:"page_type",label:"Page type",type:"pageType"},{key:"hero_badge_en",label:"Hero label"},{key:"hero_image_id",label:"Page image",type:"image"},{key:"title_en",label:"Page title"},{key:"title_te",label:"Telugu title"},{key:"summary_en",label:"Summary",type:"long"},{key:"summary_te",label:"Telugu summary",type:"long"},{key:"hero_title_en",label:"Heading"},{key:"hero_subtitle_en",label:"Introduction",type:"long"},{key:"body_sections",label:"Page sections",type:"sectionsBody"},{key:"meta_title",label:"SEO title"},{key:"meta_description",label:"SEO description",type:"long"},{key:"show_in_nav",label:"Show in navigation",type:"bool"},{key:"display_order",label:"Display order",type:"number"}],
  service: [{key:"image_id",label:"Service image",type:"image"},{key:"title_en",label:"Service name"},{key:"title_te",label:"Telugu name"},{key:"description_en",label:"Public description",type:"long"},{key:"description_te",label:"Telugu description",type:"long"},{key:"category_label",label:"Category"},{key:"icon_key",label:"Icon name"},{key:"is_featured",label:"Featured",type:"bool"},{key:"display_order",label:"Display order",type:"number"}],
  settings: [{key:"hero_primary_cta_label_en",label:"Primary button label"},{key:"hero_secondary_cta_label_en",label:"Secondary button label"},{key:"consultation_hours_en",label:"Consultation hours"},{key:"directions_note_en",label:"Directions",type:"long"},{key:"directions_url",label:"Map URL"},{key:"emergency_banner_en",label:"Emergency notice"},{key:"copyright_text",label:"Copyright"},{key:"public_enquiries_enabled",label:"Enable public enquiries",type:"bool"},{key:"public_appointment_requests_enabled",label:"Enable appointment requests",type:"bool"}]
};

function FieldControl({field, value, update, media}: {field: Field; value: unknown; update: (v: unknown)=>void; media: Media[]}) {
  const {label, type} = field;
  if (type === "bool") return <label className="flex items-center gap-2 py-2 text-sm"><input type="checkbox" checked={Boolean(value)} onChange={e=>update(e.target.checked)}/>{label}</label>;
  if (type === "pageType") return <label className="block space-y-1 text-sm font-medium">{label}<select className={inputClass} value={text(value)||"custom"} onChange={e=>update(e.target.value)}>
    {["landing","about","services","privacy","terms","legal","custom"].map(p=><option key={p} value={p}>{p}</option>)}</select></label>;
  if (type === "priority") return <label className="block space-y-1 text-sm font-medium">{label}<select className={inputClass} value={text(value)||"normal"} onChange={e=>update(e.target.value)}>
    {["normal","high","urgent"].map(p=><option key={p} value={p}>{p}</option>)}</select></label>;
  if (type === "sections") {
    const values = Array.isArray(value) ? value as string[] : sectionNames;
    return <fieldset className="space-y-2"><legend className="text-sm font-semibold">{label}</legend>{values.map((v,i)=><div key={v} className="flex items-center gap-2 text-sm">
      {v}<button type="button" disabled={!i} className={buttonClass} onClick={()=>{const a=[...values]; [a[i-1],a[i]]=[a[i],a[i-1]]; update(a);}}>Move up</button>
      {field.key==="visible_sections" && <button type="button" className={buttonClass} onClick={()=>update(values.filter(x=>x!==v))}>Remove</button>}
    </div>)}{field.key==="visible_sections" && <select className={inputClass} value="" onChange={e=>update([...values,e.target.value])}><option value="">Add section</option>{sectionNames.filter(x=>!values.includes(x)).map(x=><option key={x}>{x}</option>)}</select>}</fieldset>;
  }
  if (type === "links" || type === "stats" || type === "sectionsBody") {
    const values = field.key==="cta" && value && !Array.isArray(value) ? [value as Content] : array(value);
    const keys = type === "links" ? ["label","href"] : type === "stats" ? ["label","value"] : ["heading","body"];
    const single = field.key === "cta";
    return <fieldset className="space-y-3"><legend className="text-sm font-semibold">{label}</legend>
      {values.map((v,i)=><div key={i} className="grid gap-2 rounded-lg border border-line p-3 sm:grid-cols-2">{keys.map(k=><label key={k} className="text-xs font-medium">{k}<input className={inputClass} value={text(v[k])} onChange={e=>update(values.map((x,j)=>j===i?{...x,[k]:e.target.value}:x))}/></label>)}
      {!single && <button type="button" disabled={!i} className={buttonClass} onClick={()=>{const a=[...values];[a[i-1],a[i]]=[a[i],a[i-1]];update(a);}}>Move up</button>}
      <button type="button" className={buttonClass} onClick={()=>update(values.filter((_,j)=>i!==j))}>Remove</button></div>)}
      {(!single || !values.length) && <button type="button" className={buttonClass} onClick={()=>update([...values,Object.fromEntries(keys.map(k=>[k,""]))])}>Add entry</button>}
    </fieldset>;
  }
  if (type === "image") return <label className="block space-y-1 text-sm font-medium">{label}<select className={inputClass} value={text(value)} onChange={e=>update(e.target.value||null)}><option value="">No image</option>{media.filter(m=>m.published).map(m=><option key={m.id} value={m.id}>{m.label}</option>)}</select>
    {text(value) && <img alt="" className="h-20 rounded object-contain" src={"/api/v1/website/admin/media/"+text(value)+"/preview/"}/>}</label>;
  const dateValue = text(value).slice(0,16);
  return <label className="block space-y-1 text-sm font-medium">{label}
    {type==="long" || type==="lines" ? <textarea className={inputClass} rows={type==="long"?3:2} value={type==="lines" && Array.isArray(value)?value.join("\n"):text(value)} onChange={e=>update(type==="lines"?e.target.value.split("\n").filter(Boolean):e.target.value)}/> :
    <input className={inputClass} type={type==="number"?"number":type==="date"?"datetime-local":"text"} value={type==="number" ? typeof value==="number"?value:"" : type==="date"?dateValue:text(value)} onChange={e=>update(type==="number" ? e.target.value===""?null:Number(e.target.value) : type==="date" && e.target.value?new Date(e.target.value).toISOString():e.target.value)}/>}
  </label>;
}
function normalized(kind: string, content: Content): Content {
  const result = {...content};
  if(kind==="site" && Array.isArray(result.cta)) result.cta = result.cta[0];
  if(kind==="site" && !result.cta) delete result.cta;
  return result;
}
function LiveWebsitePreview({kind,section,content,media,canPreviewMedia}:{kind:string;section:Section;content:Content;media:Media[];canPreviewMedia:boolean}) {
  const value=(key:string)=>text(content[key]);
  const links=Array.isArray(content.navigation)?content.navigation as Content[]:[];
  const imageId=value(section==="Homepage"?"banner_id":kind==="site"?"logo_id":"image_id")||value("hero_image_id");
  const image=media.find(m=>m.id===imageId);
  const imageUrl=image && (image.published?"/api/v1/website/public/media/"+image.id+"/":canPreviewMedia?"/api/v1/website/admin/media/"+image.id+"/preview/":"");
  const title=kind==="site" ? value("hero_title") : value("title_en")||value("display_name")||value("title");
  const description=kind==="site" ? value("hero_description") : value("description_en")||value("description")||value("biography")||value("body")||value("summary_en");
  if(kind==="settings") return <div className="space-y-3 rounded-lg border border-line bg-canvas p-4">
    <p className="text-xs font-semibold uppercase tracking-wide text-muted">Contact section</p>
    <h4 className="font-semibold">Consultation hours</h4>
    <p className="whitespace-pre-wrap break-words text-sm">{value("consultation_hours_en")||"Hours will appear here."}</p>
    {value("emergency_banner_en")&&<p className="text-sm">{value("emergency_banner_en")}</p>}
    {value("directions_note_en")&&<p className="text-sm">{value("directions_note_en")}</p>}
  </div>;
  if(section==="Navigation") return <div className="space-y-3 rounded-lg border border-line bg-canvas p-4">
    <p className="text-xs font-semibold uppercase text-muted">Website navigation</p>
    {links.length?links.map((link,i)=><p className="break-words text-sm" key={i}>{text(link.label)||"Untitled link"}</p>):<p className="text-sm text-muted">Default navigation</p>}
    {(["footer_links","social_links"] as const).map(field=>Array.isArray(content[field]) && (content[field] as Content[]).length>0 &&
      <div key={field} className="border-t border-line pt-2"><p className="text-xs font-semibold text-muted">{field==="footer_links"?"Footer":"Social links"}</p>
        {(content[field] as Content[]).map((link,i)=><p key={i} className="break-words text-sm">{text(link.label)}</p>)}</div>)}
  </div>;
  const heading=section==="Hospital info"?"Hospital information":title;
  const body=section==="Hospital info"?value("about"):section==="Website"?value("description"):description;
  return <div className="space-y-3 overflow-hidden rounded-lg border border-line bg-canvas p-4">
    {imageUrl && <img src={imageUrl} alt={image?.label??""} className="max-h-40 w-full rounded-md object-contain"/>}
    <p className="text-xs font-semibold uppercase tracking-wide text-muted">{section}</p>
    {kind==="site"&&value("tagline")&&<p className="text-xs font-semibold text-primary">{value("tagline")}</p>}
    {heading&&<h4 className="break-words text-xl font-bold">{heading}</h4>}
    {!heading&&!body&&<p className="text-sm text-muted">Enter content in the editor to see it here.</p>}
    {body&&<p className="whitespace-pre-wrap break-words text-sm">{body}</p>}
    {section==="Homepage"&&<div className="flex flex-wrap gap-2">
      {value("hero_primary_cta_label")&&<span className="rounded-md bg-primary px-3 py-2 text-xs font-semibold text-white">{value("hero_primary_cta_label")}</span>}
      {value("hero_secondary_cta_label")&&<span className="rounded-md border border-line px-3 py-2 text-xs">{value("hero_secondary_cta_label")}</span>}
    </div>}
  </div>;
}

export function WebsiteManagement({onHospitalProfile}:{onHospitalProfile?:()=>void}) {
  const {user} = useAuth();
  const {lang} = usePreferences();
  const t = (label:string)=>localLabel(label,lang);
  const can = (resource:string, action:string) => Boolean(user?.effective_permissions?.some(p=>p.module_code==="FR-WEB" && p.resource_code===resource && p.action===action));
  const [section,setSection] = useState<Section>("Overview");
  const [rows,setRows] = useState<Row[]>([]);
  const [pages,setPages] = useState<Page[]>([]);
  const [services,setServices] = useState<Page[]>([]);
  const [media,setMedia] = useState<Media[]>([]);
  const [documents,setDocuments] = useState<Media[]>([]);
  const [documentFile,setDocumentFile]=useState<File|null>(null);
  const [documentLabel,setDocumentLabel]=useState("");
  const [targets,setTargets] = useState<Targets>({departments:[],doctors:[]});
  const [catalog,setCatalog] = useState<{id:string;name:string;service_code:string}[]>([]);
  const [settings,setSettings] = useState<Content>({});
  const [triage,setTriage] = useState<Content[]>([]);
  const [selected,setSelected] = useState("");
  const [content,setContent] = useState<Content>({});
  const [key,setKey] = useState("");
  const [dirty,setDirty] = useState(false);
  const [showLivePreview,setShowLivePreview] = useState(true);
  const [previewLanguage,setPreviewLanguage] = useState<"en"|"te"|"hi"|"ur">("en");
  const [locale,setLocale] = useState<"te"|"hi"|"ur">("te");
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const [search,setSearch] = useState("");
  const [history,setHistory] = useState<Content[]>([]);
  const [historyRow,setHistoryRow] = useState("");
  const [upload,setUpload] = useState<File|null>(null);
  const [label,setLabel] = useState("");
  const siteSections: Section[] = ["Website","Hospital info","Homepage","Navigation","Intake routing"];
  const kind = siteSections.includes(section)?"site":section==="Departments"?"department":section==="Doctors"?"doctor":section==="Announcements"?"announcement":section==="Pages"?"page":section==="Services"?"service":section==="Settings"?"settings":"";
  async function refresh() {
    setBusy(true); setError("");
    try {
      const settingsView=can("settings","view");
      const [p,m,t,pg,sv,st,docs] = await Promise.all([
        settingsView?read<Row[]>("admin/presentations/"):Promise.resolve([]),
        settingsView?read<Media[]>("admin/media/"):Promise.resolve([]),
        settingsView?read<Targets>("admin/presentations/targets/"):Promise.resolve({departments:[],doctors:[]}),
        can("page","view")?list<Page>("admin/pages/"):Promise.resolve([]),
        can("service","view")?list<Page>("admin/services/"):Promise.resolve([]),
        settingsView?read<Content>("admin/settings/"):Promise.resolve({}),
        settingsView?read<Media[]>("admin/documents/"):Promise.resolve([])
      ]);
      setRows(p);setMedia(m);setDocuments(docs);setTargets(t);setPages(pg);setServices(sv);setSettings(st);
      const master = await apiRequestLive<{id:string;name:string;service_code:string}[]>("/admin/service-catalog/?page_size=100").catch(()=>null);
      if(master) setCatalog(master.data);
    } catch(e) {setError(message(e));} finally {setBusy(false);}
  }
  useEffect(()=>{void refresh();},[]);
  useEffect(()=>{
    if(!dirty) return;
    const guard=(e:BeforeUnloadEvent)=>{e.preventDefault();};
    window.addEventListener("beforeunload",guard);
    return ()=>window.removeEventListener("beforeunload",guard);
  },[dirty]);
  function changeSection(next:Section) {
    if(dirty && !window.confirm("Discard unsaved changes?")) return;
    setSection(next);setSelected("");setKey("");setContent({});setDirty(false);setError("");setNotice("");setSearch("");setHistory([]);
    if(next==="Settings") setContent(settings);
    if(siteSections.includes(next)) {const r=rows.find(x=>x.kind==="site");setKey("site");setSelected(r?.id??"");setContent(r?.draft??{});}
    if(next==="Enquiries" || next==="Requests") {
      setBusy(true);
      void list<Content>(next==="Enquiries"?"admin/enquiries/":"admin/appointment-requests/").then(setTriage).catch(e=>setError(message(e))).finally(()=>setBusy(false));
    }
  }
  function selectRow(id:string) {
    if(dirty && !window.confirm("Discard unsaved changes?")) return;
    const row=rows.find(x=>x.id===id);
    const item=(kind==="page"?pages:services).find(x=>x.id===id);
    setSelected(id);setKey(row?.key??text(item?.slug));setContent(row?.draft??item??{});setDirty(false);setHistory([]);
  }
  function edit(field:string,value:unknown) {setContent(c=>({...c,[field]:value}));setDirty(true);setPreviewLanguage(field==="translations"?locale:"en");}
  async function run(action:()=>Promise<void>) {
    setBusy(true);setError("");setNotice("");
    try {await action();} catch(e) {setError(message(e));} finally {setBusy(false);}
  }
  async function save(e:FormEvent) {
    e.preventDefault();
    await run(async()=>{
      const clean=normalized(kind,content);
      if(kind==="site" || kind==="department" || kind==="doctor" || kind==="announcement") {
        const r=await send<Row>("admin/presentations/","POST",{kind,key,content:clean});
        setSelected(r.id);setContent(r.draft);
      } else if(kind==="page" || kind==="service") {
        const path=kind==="page"?"admin/pages/":"admin/services/";
        const allowed=new Set([...(fields[kind]??[]).map(f=>f.key),"translations"]);
        const payload=Object.fromEntries(Object.entries(clean).filter(([k])=>allowed.has(k)));
        if(kind==="service" && "department_id" in clean) payload.department_id=clean.department_id;
        if(kind==="service" && "service_id" in clean) payload.service_id=clean.service_id;
        if(!selected) payload.slug=key;
        const r=await send<Page>(path+(selected?selected+"/":""),selected?"PATCH":"POST",payload);
        setSelected(r.id);setContent(r);
      } else if(kind==="settings") {
        const allowed=new Set(fields.settings.map(f=>f.key));
        const r=await send<Content>("admin/settings/","PATCH",Object.fromEntries(Object.entries(clean).filter(([k])=>allowed.has(k))));
        setSettings(r);setContent(r);
      }
      setDirty(false);setNotice("Draft saved.");
      await refresh();
    });
  }
  async function transition(action:string, version?:number) {
    if(dirty) {setError("Save your changes before publishing.");return;}
    if(!window.confirm(action[0].toUpperCase()+action.slice(1)+" this content?")) return;
    await run(async()=>{
      let result:Content;
      if(kind==="page" || kind==="service") result=await send<Content>("admin/"+(kind==="page"?"pages/":"services/")+selected+"/publish/","POST",{action});
      else if(kind==="settings") result=await send<Content>("admin/settings/","PATCH",{status:action==="publish"?"published":"draft"});
      else result=await send<Content>("admin/presentations/"+selected+"/transition/","POST",{action,version});
      if(kind==="page"||kind==="service"||kind==="settings") setContent(result);
      else setContent((result as unknown as Row).draft);
      setNotice("Content updated.");await refresh();
    });
  }
  const matching=rows.filter(r=>r.kind===kind && (r.key+" "+JSON.stringify(r.draft)).toLowerCase().includes(search.toLowerCase()));
  const current=rows.find(r=>r.id===selected);
  const item=(kind==="page"?pages:services).find(r=>r.id===selected);
  const canEdit=Boolean(kind);
  const isPresentation=["site","department","doctor","announcement"].includes(kind);
  const siteGroups: Partial<Record<Section,string[]>> = {
    Website:["tagline","description","logo_id","copyright"],
    "Hospital info":["about","established_year","accreditations","certifications","ambulance_number"],
    Homepage:["hero_primary_cta_label","hero_secondary_cta_label","hero_title","hero_description","banner_id","cta","section_order","visible_sections","statistics"],
    Navigation:["navigation","footer_links","social_links","copyright"],
    "Intake routing":[]
  };
  const visibleFields=(fields[kind]??[]).filter(f=>kind!=="site" || (siteGroups[section]??[]).includes(f.key));
  const resource = kind==="service"?"service":kind==="site"||kind==="settings"?"settings":"page";
  const editable = kind==="settings"||kind==="site" ? can("settings","configure") : can(resource,selected?"update":"create");
  const publishable = can(kind==="service"?"service":"page","approve");
  return <div className="space-y-5" dir={lang===3?"rtl":"ltr"}>
    <header className="rounded-xl border border-line border-l-4 border-l-primary bg-surface p-5 shadow-sm">
      <div className="flex items-center gap-3"><Globe className="text-primary"/><div><p className="text-xs font-semibold uppercase tracking-widest text-muted">Public content</p><h2 className="text-xl font-bold">{t("Website management")}</h2></div></div>
      <p className="mt-2 text-sm text-muted">Manage drafts and publish approved hospital information to the public website.</p>
    </header>
    <div className="space-y-3 rounded-xl border border-line bg-surface p-4 shadow-sm">
      <nav aria-label="Website areas" className="flex flex-wrap gap-2">
        {navigationGroups.map(group=>{
          const active=group.sections.includes(section);
          return <button key={group.label} type="button" aria-pressed={active}
            className={active?primary:buttonClass} onClick={()=>{if(!active)changeSection(group.sections[0]);}}>
            {t(group.label)}</button>;
        })}
      </nav>
      {navigationGroups.find(group=>group.sections.includes(section))!.sections.length>1 &&
        <nav aria-label="Website sections" className="flex flex-wrap gap-1 border-t border-line pt-3">
          {navigationGroups.find(group=>group.sections.includes(section))!.sections.map(s=>
            <button key={s} type="button" aria-current={section===s?"page":undefined}
              className={section===s?"rounded-lg bg-primary/10 px-3 py-2 text-sm font-semibold text-primary":"rounded-lg px-3 py-2 text-sm text-muted hover:bg-canvas hover:text-ink"}
              onClick={()=>{if(section!==s)changeSection(s);}}>{s==="Settings"?"Contact & settings":s==="Website"?"Site identity":t(s)}</button>)}
        </nav>}
    </div>
    {error && <p role="alert" className="rounded-lg border border-red-400 p-3 text-sm text-red-600">{error}</p>}
    {notice && <p role="status" className="rounded-lg border border-primary p-3 text-sm">{notice}</p>}
    {busy && <p role="status">Loading…</p>}
    {section==="Overview" && <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {[["Published pages",pages.filter(p=>p.status==="published").length],["Published services",services.filter(p=>p.status==="published").length],["Public presentations",rows.filter(r=>r.published&&!r.archived).length],["Published images",media.filter(m=>m.published).length]].map(([n,v])=><div key={n} className="rounded-xl border border-line border-t-2 border-t-primary bg-surface p-5"><p className="text-xs font-semibold uppercase text-muted">{n}</p><p className="mt-2 text-2xl font-bold">{v}</p></div>)}
      <div className="rounded-xl border border-line bg-surface p-5 sm:col-span-2"><h3 className="font-semibold">Publishing workflow</h3><p className="mt-2 text-sm text-muted">Save drafts, preview the content, then publish when approved. Public pages update on refresh.</p><a className="mt-3 inline-flex items-center gap-2 text-primary" href="/public" target="_blank" rel="noreferrer">Open public website <ExternalLink size={16}/></a></div>
    </div>}
    {(isPresentation && kind!=="site" || kind==="page" || kind==="service") && <section className="space-y-3 rounded-xl border border-line bg-surface p-5">
      <div className="flex flex-wrap justify-between gap-3"><h3 className="font-semibold">{section}</h3><input aria-label="Search content" placeholder="Search" className={inputClass+" max-w-xs"} value={search} onChange={e=>setSearch(e.target.value)}/></div>
      {(kind==="page"?pages.filter(p=>JSON.stringify(p).toLowerCase().includes(search.toLowerCase())):kind==="service"?services.filter(p=>JSON.stringify(p).toLowerCase().includes(search.toLowerCase())):matching).map(r=><button type="button" key={r.id} className={buttonClass+" mr-2 mb-2"} onClick={()=>selectRow(r.id)}>{text((r as Page).title_en)||text((r as Row).draft?.display_name)||text((r as Row).draft?.title)||text((r as Row).draft?.description)||text((r as Row).key)}</button>)}
      {kind!=="department" && kind!=="doctor" && <button className={primary} type="button" onClick={()=>{if(dirty&&!window.confirm("Discard unsaved changes?"))return;setSelected("");setKey("");setContent({});setDirty(false);}}>New {kind}</button>}
    </section>}
    {canEdit && <div className={"grid items-start gap-4 "+((editable||can("preview","view"))&&showLivePreview?"xl:grid-cols-[minmax(0,1fr)_minmax(250px,34%)]":"")}>
      <form onSubmit={e=>void save(e)} className="order-2 min-w-0 space-y-5 rounded-xl border border-line bg-surface p-5 shadow-sm xl:order-1">
      {section==="Website" && <label className="block text-sm font-medium">Canonical branding logo
        <select className={inputClass} value={text(content.branding_version_id)} onChange={e=>edit("branding_version_id",e.target.value||null)}>
          <option value="">Use public image or default mark</option>{targets.branding?.map(b=><option key={b.id} value={b.id}>{b.name}</option>)}
        </select></label>}
      {section==="Hospital info" && onHospitalProfile && <button type="button" className={buttonClass} onClick={()=>{if(!dirty||window.confirm("Discard unsaved changes?"))onHospitalProfile();}}>Edit canonical hospital profile</button>}
      <div><h3 className="text-lg font-semibold">{section==="Settings"?"Contact & settings":t(section)} editor</h3><p className="text-sm text-muted">{current?.archived?"Archived":current?.published || item?.status==="published"?"Published · edits remain private until published":"Draft"}</p></div>
      {(kind==="department"||kind==="doctor") && <label className="block text-sm font-medium">Canonical {kind}
        <select required className={inputClass} value={key} onChange={e=>{setKey(e.target.value);setSelected(rows.find(r=>r.kind===kind&&r.key===e.target.value)?.id??"");setContent(rows.find(r=>r.kind===kind&&r.key===e.target.value)?.draft??(kind==="doctor"?{display_name:(targets.doctors.find(d=>d.id===e.target.value)?.name??""),visible:true}: {description:"",visible:true}));setDirty(false);}}>
          <option value="">Select a record</option>{(kind==="department"?targets.departments:targets.doctors).map(t=><option value={t.id} key={t.id}>{t.name}{t.department?" · "+t.department:""}</option>)}
        </select></label>}
      {(kind==="page"||kind==="service"||kind==="announcement") && !selected && <label className="block text-sm font-medium">{kind==="announcement"?"Notice key":"URL slug"}<input required pattern="[a-z0-9]+(?:-[a-z0-9]+)*" className={inputClass} value={key} onChange={e=>{setKey(e.target.value);setDirty(true);}}/></label>}
      {kind==="service" && <label className="block text-sm">Operational service<select className={inputClass} value={text(content.service_id??content.service)} onChange={e=>edit("service_id",e.target.value||null)}><option value="">No linked service</option>{catalog.map(t=><option key={t.id} value={t.id}>{t.service_code} · {t.name}</option>)}</select></label>}
      {kind==="service" && <label className="block text-sm">Department<select className={inputClass} value={text(content.department_id??content.department)} onChange={e=>edit("department_id",e.target.value||null)}><option value="">None</option>{targets.departments.map(t=><option key={t.id} value={t.id}>{t.name}</option>)}</select></label>}
      {kind==="department" && key && <fieldset className="space-y-2 rounded-lg border border-line p-3"><legend className="text-sm font-semibold">Public specializations</legend>
        {(targets.departments.find(d=>d.id===key)?.specializations??[]).map(sp=>{
          const selected=Array.isArray(content.specialization_ids)?content.specialization_ids as string[]:[];
          return <label className="flex gap-2 text-sm" key={sp.id}><input type="checkbox" checked={selected.includes(sp.id)} onChange={e=>edit("specialization_ids",e.target.checked?[...selected,sp.id]:selected.filter(x=>x!==sp.id))}/>{sp.name}</label>;
        })}</fieldset>}
      {section==="Intake routing" && <FieldControl field={{key:"appointment_instructions",label:"Public appointment instructions",type:"long"}} value={content.appointment_instructions} update={v=>edit("appointment_instructions",v)} media={media}/>}
      {section==="Intake routing" && <div className="grid gap-4 md:grid-cols-2">
        {[["enquiry_categories","Allowed enquiry categories",["general","service_info","feedback","directions","corporate"].map(v=>({id:v,name:v.replaceAll("_"," ")}))],
          ["enquiry_department_ids","Allowed enquiry departments",targets.departments],
          ["appointment_department_ids","Appointment departments",targets.departments]].map(([field,label,options])=>{
            const key=String(field), selectedValues=Array.isArray(content[key])?content[key] as string[]:null;
            return <fieldset className="space-y-2 rounded-lg border border-line p-3" key={key}><legend className="font-semibold text-sm">{String(label)}</legend>
              <label className="flex gap-2 text-sm"><input type="checkbox" checked={selectedValues===null} onChange={e=>edit(key,e.target.checked?undefined:[])}/>All supported</label>
              {(options as Target[]).map(o=><label className="flex gap-2 text-sm" key={o.id}><input type="checkbox" disabled={selectedValues===null}
                checked={selectedValues?.includes(o.id)??false} onChange={e=>edit(key,e.target.checked?[...(selectedValues??[]),o.id]:(selectedValues??[]).filter(x=>x!==o.id))}/>{o.name}</label>)}
            </fieldset>;
          })}
      </div>}
      <div className="grid gap-4 md:grid-cols-2">{visibleFields.map(f=><FieldControl key={f.key} field={f} value={content[f.key]} update={v=>edit(f.key,v)} media={media}/>)}</div>
      {isPresentation && <details className="rounded-lg border border-line p-4"><summary className="cursor-pointer font-semibold">Public translations</summary>
        <div className="mt-3 space-y-3"><label className="block text-sm">Language<select className={inputClass} value={locale} onChange={e=>setLocale(e.target.value as "te"|"hi"|"ur")}>
          <option value="te">Telugu</option><option value="hi">Hindi</option><option value="ur">Urdu</option></select></label>
        {visibleFields.filter(f=>!f.type||f.type==="long").filter(f=>["tagline","description","about","hero_title","hero_description","display_name","designation","qualifications","experience","biography","title","body","hero_primary_cta_label","hero_secondary_cta_label"].includes(f.key)).map(f=>{
          const translations=(content.translations??{}) as Content;
          const copy=(translations[locale]??{}) as Content;
          return <FieldControl key={f.key} field={{...f,label:f.label+" ("+locale+")"}} value={copy[f.key]} media={media} update={v=>edit("translations",{...translations,[locale]:{...copy,[f.key]:v}})}/>;
        })}</div></details>}
      {(kind==="page"||kind==="service") && <details className="rounded-lg border border-line p-4"><summary className="cursor-pointer font-semibold">Content translations</summary>
        <div className="mt-3 space-y-3"><label className="block text-sm">Language<select className={inputClass} value={locale} onChange={e=>setLocale(e.target.value as "te"|"hi"|"ur")}>
          <option value="te">Telugu</option><option value="hi">Hindi</option><option value="ur">Urdu</option></select></label>
        {(kind==="page"?[
          {key:"title_en",label:"Page title"},{key:"summary_en",label:"Summary",type:"long" as const},
          {key:"hero_badge_en",label:"Hero label"},{key:"hero_title_en",label:"Heading"},
          {key:"hero_subtitle_en",label:"Introduction",type:"long" as const},
          {key:"body_sections",label:"Page sections",type:"sectionsBody" as const},
          {key:"meta_title",label:"SEO title"},{key:"meta_description",label:"SEO description",type:"long" as const}
        ]:[{key:"title_en",label:"Service name"},{key:"description_en",label:"Description",type:"long" as const},{key:"category_label",label:"Category"}]).map(f=>{
          const translations=(content.translations??{}) as Content, copy=(translations[locale]??{}) as Content;
          return <FieldControl key={f.key} field={f} value={copy[f.key]} media={media} update={v=>edit("translations",{...translations,[locale]:{...copy,[f.key]:v}})}/>;
        })}</div></details>}
      <div className="flex flex-wrap gap-2">{editable && <button disabled={busy || ((kind==="department"||kind==="doctor")&&!key)} className={primary} type="submit">{t("Save draft")}</button>}
        {publishable && (selected||kind==="settings") && ["publish","unpublish",...(kind==="settings"?[]:["archive"])].map(a=><button type="button" key={a} disabled={busy || (a==="unpublish"&&!can("publication","cancel")) || (a==="archive"&&!can("publication","reverse"))} className={buttonClass} onClick={()=>void transition(a)}>{t(a[0].toUpperCase()+a.slice(1))}</button>)}
        {selected && (kind==="page"||kind==="service") && can("history","view") && <button type="button" className={buttonClass} onClick={()=>void run(async()=>{
          setHistory(await read<Content[]>("admin/versions/"+kind+"/"+selected+"/"));setHistoryRow(kind);
        })}>Version history</button>}
        {current && can("history","view") && <button type="button" className={buttonClass} onClick={()=>void run(async()=>setHistory(await read<Content[]>("admin/presentations/"+current.id+"/history/")))}>Version history</button>}
      </div>
      {history.map(h=><div className="flex items-center gap-3" key={String(h.version)}>Version {String(h.version)}<button type="button" disabled={!can("publication","reverse")} className={buttonClass} onClick={()=>{if(kind==="page"||kind==="service"){if(window.confirm("Restore this version to the draft?"))void run(async()=>{
          const restored=await send<Page>("admin/versions/"+kind+"/"+selected+"/","POST",{version:Number(h.version)});
          setContent(restored);setDirty(false);setNotice("Version restored to draft.");await refresh();
        });}else void transition("restore",Number(h.version));}}>Restore to draft</button></div>)}
      </form>
      {(editable||can("preview","view")) && <aside className={"order-1 min-w-0 rounded-xl border border-line bg-surface shadow-sm xl:order-2 "+(showLivePreview?"xl:sticky xl:top-4":"")}>
        <div className="flex items-center justify-between gap-2 border-b border-line p-4">
          <div><h3 className="font-semibold">Live preview</h3><p className="text-xs text-muted">Changes appear as you type.</p></div>
          <button type="button" className={buttonClass} aria-expanded={showLivePreview} onClick={()=>setShowLivePreview(v=>!v)}>{showLivePreview?"Hide":"Show"}</button>
        </div>
        {showLivePreview && <div className="max-h-64 space-y-3 overflow-auto p-4 xl:max-h-[70vh]">
          {(isPresentation||kind==="page"||kind==="service") && <label className="block text-xs font-semibold text-muted">Preview language
            <select className={inputClass} value={previewLanguage} onChange={e=>setPreviewLanguage(e.target.value as typeof previewLanguage)}>
              <option value="en">English</option><option value="te">Telugu</option><option value="hi">Hindi</option><option value="ur">Urdu</option>
            </select></label>}
          <LiveWebsitePreview kind={kind} section={section} media={media} canPreviewMedia={can("preview","view")}
            content={{...content,...(previewLanguage==="en"?{}:((content.translations as Content|undefined)?.[previewLanguage] as Content|undefined)??{})}}/>
        </div>}
        <p className="border-t border-line px-4 py-3 text-xs text-muted">Preview only. Save a draft and publish to update the public website.</p>
      </aside>}
    </div>}
    {section==="History" && <section className="space-y-3 rounded-xl border border-line bg-surface p-5">
      <h3 className="font-semibold">Publication history</h3>
      <label className="block text-sm">Content<select className={inputClass} value={historyRow} onChange={e=>{setHistoryRow(e.target.value);setHistory([]);if(e.target.value)void run(async()=>setHistory(await read<Content[]>("admin/presentations/"+e.target.value+"/history/")));}}>
        <option value="">Select content</option>{rows.map(r=><option key={r.id} value={r.id}>{r.kind} · {text(r.draft.title)||text(r.draft.display_name)||r.key}</option>)}</select></label>
      {historyRow!=="audit" && history.map(h=><p key={String(h.version)}>Version {String(h.version)} · {String(h.created_at)}</p>)}
      {can("audit","view") && <button type="button" className={buttonClass} onClick={()=>void run(async()=>{setHistory(await read<Content[]>("admin/audit/"));setHistoryRow("audit");})}>View website audit history</button>}
      {historyRow==="audit" && history.map(h=><p key={String(h.id)}>{String(h.action)} · {String(h.resource_type)} · {String(h.created_at)}</p>)}
    </section>}
    {section==="Media" && <section className="space-y-4 rounded-xl border border-line bg-surface p-5"><h3 className="flex items-center gap-2 font-semibold"><Image size={18}/>Public image library</h3>
      {can("media","configure") && <form className="space-y-3" onSubmit={e=>{e.preventDefault();if(!upload)return;void run(async()=>{const form=new FormData();form.append("label",label);form.append("file",upload);await read("admin/media/",{method:"POST",body:form});setLabel("");setUpload(null);setNotice("Image uploaded as a draft.");await refresh();});}}>
        <label className="block text-sm">Image label<input required className={inputClass} value={label} onChange={e=>setLabel(e.target.value)}/></label>
        <label className="block text-sm">PNG or JPEG, up to 1 MB<input required type="file" accept="image/png,image/jpeg" onChange={e=>setUpload(e.target.files?.[0]??null)}/></label>
        <button className={primary} disabled={busy}>Upload image</button>
      </form>}
      <h3 className="font-semibold">Public documents</h3>
      {can("media","configure") && <form className="space-y-3" onSubmit={e=>{e.preventDefault();if(!documentFile)return;void run(async()=>{
        const form=new FormData();form.append("label",documentLabel);form.append("file",documentFile);
        await read("admin/documents/",{method:"POST",body:form});setDocumentFile(null);setDocumentLabel("");setNotice("Document uploaded as a draft.");await refresh();
      });}}>
        <label className="block text-sm">Document title<input required className={inputClass} value={documentLabel} onChange={e=>setDocumentLabel(e.target.value)}/></label>
        <label className="block text-sm">Static PDF, up to 5 MB<input required type="file" accept="application/pdf" onChange={e=>setDocumentFile(e.target.files?.[0]??null)}/></label>
        <button className={primary} disabled={busy}>Upload document</button>
      </form>}
      {documents.map(d=><div key={d.id} className="flex flex-wrap items-center gap-3 border-t border-line py-3"><span>{d.label} · {d.published?"Published":"Draft"}</span>
        {can("preview","view") && <a className={buttonClass} href={"/api/v1/website/admin/documents/"+d.id+"/preview/"}>Download preview</a>}
        {can("media","configure")&&can("page","approve") && <button disabled={d.published&&!can("publication","cancel")} className={buttonClass} onClick={()=>{if(window.confirm("Change public document availability?"))void run(async()=>{
          await send("admin/documents/"+d.id+"/publish/","POST",{published:!d.published});await refresh();});}}>{d.published?"Unpublish":"Publish"}</button>}</div>)}
      {media.map(m=><div key={m.id} className="flex flex-wrap items-center gap-3 border-t border-line py-3"><img alt="" className="h-12 w-16 object-contain" src={"/api/v1/website/admin/media/"+m.id+"/preview/"}/><span>{m.label} · {m.published?"Published":"Draft"}</span>
        {!!m.usage?.length && <span className="text-xs text-muted">Used by {m.usage.map(u=>u.kind+" "+u.label+" ("+u.status+")").join(", ")}</span>}{can("media","configure") && can("page","approve") && <button disabled={m.published&&!can("publication","cancel")} className={buttonClass} onClick={()=>{if(window.confirm("Change public image availability?"))void run(async()=>{await send("admin/media/"+m.id+"/publish/","POST",{published:!m.published});await refresh();});}}>{m.published?"Unpublish":"Publish"}</button>}</div>)}
    </section>}
    {(section==="Enquiries"||section==="Requests") && <section className="space-y-3 rounded-xl border border-line bg-surface p-5"><h3 className="font-semibold">{section}</h3>{triage.length===0?<p>No records found.</p>:triage.map(r=><article key={String(r.id)} className="border-t border-line py-3"><p>{text(r.enquiry_number)||text(r.request_number)} · {text(r.status)}</p><p className="text-sm text-muted">{text(r.subject)||text(r.department_name)}</p>
      <form className="mt-2 flex flex-wrap gap-2" onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);void run(async()=>{
        if(section==="Enquiries") await send("admin/enquiries/"+String(r.id)+"/update/","POST",{status:f.get("status"),resolution_notes:f.get("notes")||""});
        else await send("admin/appointment-requests/"+String(r.id)+"/decide/","POST",{decision:f.get("status"),handling_notes:f.get("notes")||""});
        setTriage(await list<Content>(section==="Enquiries"?"admin/enquiries/":"admin/appointment-requests/"));setNotice("Record updated.");
      });}}>
      <select aria-label="Status" name="status" className={inputClass+" max-w-48"} defaultValue={section==="Enquiries"?text(r.status):"contacted"}>
        {(section==="Enquiries"?["new","in_progress","resolved","closed","spam_rejected"]:["contacted","rejected","cancelled"]).map(x=><option key={x}>{x}</option>)}
      </select><input name="notes" aria-label="Handling notes" className={inputClass+" max-w-xs"} placeholder="Notes"/>
      <button className={buttonClass}>Update</button></form></article>)}</section>}
    <button type="button" className={buttonClass+" inline-flex items-center gap-2"} onClick={()=>void refresh()}><RefreshCw size={15}/>Refresh</button>
  </div>;
}
