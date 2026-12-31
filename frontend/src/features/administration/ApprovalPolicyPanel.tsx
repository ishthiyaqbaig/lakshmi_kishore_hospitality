import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ShieldCheck, Workflow as WorkflowIcon, History } from "lucide-react";
import { apiRequestLive } from "@/lib/api/client";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import { GovernanceCard as Card } from "./GovernanceCard";
import { Button } from "@/components/ui/button";
import { extractApiErrorMessage } from "./api";

type Workflow = { owner: string; name?: string; service: string; scope: string; maker_checker: string };
type Version = { id: string; hospital_id: string; workflow: string; version: number; status: string; reason: string;
  max_requisition_amount: string | null; max_po_amount: string | null };
type Catalogue = { catalogue: Record<string, Workflow>; unsupported: Record<string, string>;
  versions: Version[]; capabilities: { configure: boolean; activate: boolean; deactivate: boolean } };

const labels = {
  en: ["Approval policies", "Manage versioned approval limits for supported hospital workflows.", "Workflow", "Hospital scope", "Requisition limit", "Purchase order limit", "Change reason", "Create draft", "Version history", "Activate", "Deactivate", "Unsupported configuration", "Loading policies", "No versions", "Maker-checker required"],
  te: ["ఆమోద విధానాలు", "అమలు సంబంధిత విభాగం ఆధీనంలో ఉంటుంది", "కార్యప్రవాహం", "ఆసుపత్రి పరిధి", "అభ్యర్థన పరిమితి", "కొనుగోలు ఆర్డర్ పరిమితి", "మార్పు కారణం", "ముసాయిదా సృష్టించండి", "వెర్షన్ చరిత్ర", "సక్రియం చేయండి", "నిలిపివేయండి", "మద్దతు లేని అమరికలు", "విధానాలు లోడ్ అవుతున్నాయి", "వెర్షన్లు లేవు", "స్వతంత్ర ఆమోదం అవసరం"],
  hi: ["अनुमोदन नीतियाँ", "कार्यान्वयन संबंधित विभाग के अधीन है", "कार्यप्रवाह", "अस्पताल का दायरा", "अनुरोध सीमा", "खरीद आदेश सीमा", "बदलाव का कारण", "मसौदा बनाएँ", "संस्करण इतिहास", "सक्रिय करें", "निष्क्रिय करें", "असमर्थित विन्यास", "नीतियाँ लोड हो रही हैं", "कोई संस्करण नहीं", "स्वतंत्र अनुमोदन आवश्यक"],
  ur: ["منظوری کی پالیسیاں", "عمل درآمد متعلقہ شعبے کے اختیار میں ہے", "ورک فلو", "ہسپتال کا دائرہ", "درخواست کی حد", "خریداری آرڈر کی حد", "تبدیلی کی وجہ", "مسودہ بنائیں", "ورژن کی تاریخ", "فعال کریں", "غیر فعال کریں", "غیر معاون ترتیبات", "پالیسیاں لوڈ ہو رہی ہیں", "کوئی ورژن نہیں", "آزاد منظوری ضروری"],
};

export function ApprovalPolicyPanel({ language }: { language: DashboardLanguage }) {
  const t = labels[language];
  const [data, setData] = useState<Catalogue | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [workflow, setWorkflow] = useState("");
  const [req, setReq] = useState("");
  const [po, setPo] = useState("");
  const [reason, setReason] = useState("");
  const load = useCallback(async () => {
    setBusy(true); setError("");
    try {
      const result = await apiRequestLive<Catalogue>("/admin/approval-policies/");
      setData(result.data);
      setWorkflow(previous => previous || Object.keys(result.data.catalogue)[0] || "");
    } catch (err) { setError(extractApiErrorMessage(err)); }
    finally { setBusy(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function create(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      await apiRequestLive("/admin/approval-policies/", { method: "POST", body: JSON.stringify({
        workflow, reason, max_requisition_amount: req || null, max_po_amount: po || null,
      }) });
      setReason(""); await load();
    } catch (err) { setError(extractApiErrorMessage(err)); }
    finally { setBusy(false); }
  }
  async function transition(id: string, action: "activate" | "deactivate") {
    setBusy(true); setError("");
    try { await apiRequestLive("/admin/approval-policies/" + id + "/" + action + "/", { method: "POST" }); await load(); }
    catch (err) { setError(extractApiErrorMessage(err)); } finally { setBusy(false); }
  }
  const selected = data?.catalogue[workflow];
  return <div className="admin-policy-panel">
    <header className="governance-heading">
      <div className="governance-heading-icon"><ShieldCheck size={22} aria-hidden="true" /></div>
      <div className="governance-heading-copy">
        <p className="governance-eyebrow">Governance</p>
        <h2>{t[0]}</h2>
        <p className="governance-description">{t[1]}</p>
      </div>
    </header>
    {error && <div className="governance-card" role="alert"><p>{error}</p><Button variant="secondary" onClick={() => void load()}>Retry</Button></div>}
    {!data && busy && <p role="status">{t[12]}…</p>}
    {data && <>
      <Card className="admin-policy-section">
        <div className="account-section-heading">
          <span className="account-section-icon"><WorkflowIcon size={19} aria-hidden="true" /></span>
          <div><h2>{t[2]}</h2><p>Supported workflows and their governing controls.</p></div>
        </div>
        <div className="admin-policy-list">
          {Object.entries(data.catalogue).map(([key, item]) => <div key={key} className="admin-policy-item">
            <div><strong>{item.name || key}</strong><p>{item.owner} · {item.scope === "hospital" ? t[3] : item.scope}</p></div>
            {item.maker_checker === "required" && <span className="admin-policy-tag">{t[14]}</span>}
          </div>)}
        </div>
        {Object.keys(data.unsupported).length > 0 && <details className="admin-policy-details">
          <summary>{t[11]}</summary>
          <div>{Object.entries(data.unsupported).map(([key, text]) => <p key={key}><strong>{key}</strong> · {text}</p>)}</div>
        </details>}
      </Card>
      {data.capabilities.configure && Object.keys(data.catalogue).length > 0 && <Card className="admin-policy-section">
        <div className="account-section-heading"><div><h2>Create policy draft</h2>
          <p>Changes require an independent authorized approver before activation.</p></div></div>
        <form className="admin-policy-form" onSubmit={e => void create(e)}>
          <label>{t[2]}<select value={workflow} onChange={e => { setWorkflow(e.target.value); setReq(""); setPo(""); }}>
            {Object.entries(data.catalogue).map(([key, item]) => <option key={key} value={key}>{item.name || key}</option>)}
          </select></label>
          <label>{t[3]}<input value={selected?.scope === "hospital" ? t[3] : selected?.scope || ""} readOnly /></label>
          <label>{t[4]}<input type="number" min="0" step="0.01" value={req} onChange={e => setReq(e.target.value)} /></label>
          <label>{t[5]}<input type="number" min="0" step="0.01" value={po} onChange={e => setPo(e.target.value)} /></label>
          <label className="admin-policy-wide">{t[6]}<input required maxLength={250} value={reason} onChange={e => setReason(e.target.value)} /></label>
          <div className="admin-policy-wide"><Button disabled={busy} type="submit">{t[7]}</Button></div>
        </form>
      </Card>}
      <Card className="admin-policy-section">
        <div className="account-section-heading">
          <span className="account-section-icon"><History size={19} aria-hidden="true" /></span>
          <div><h2>{t[8]}</h2><p>Review policy versions and available actions.</p></div>
        </div>
        {!data.versions.length && <p className="text-sm text-muted">{t[13]}</p>}
        {data.versions.map(row => <div key={row.id} className="admin-policy-item">
          <div><strong>{row.workflow} · v{row.version}</strong><p>{row.status} · {row.reason}</p>
            <p>{t[4]} · {row.max_requisition_amount ?? "—"} / {t[5]} · {row.max_po_amount ?? "—"}</p></div>
          {row.status === "draft" && data.capabilities.activate && <Button disabled={busy} onClick={() => void transition(row.id, "activate")}>{t[9]}</Button>}
          {row.status === "active" && data.capabilities.deactivate && <Button disabled={busy} variant="secondary" onClick={() => void transition(row.id, "deactivate")}>{t[10]}</Button>}
        </div>)}
      </Card>
    </>}
  </div>;
}
