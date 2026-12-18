import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  Bell,
  CheckCircle2,
  Monitor,
  RefreshCw,
} from "lucide-react";

import { DataTable } from "@/components/shared/DataTable";
import { FormField } from "@/components/shared/FormControls";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { ApiErrorEnvelope } from "@/lib/api/client";
import { buildWebSocketUrl, type RealtimeEnvelope } from "@/lib/realtime/socket";

import { listAppointmentDoctorsApi } from "@/features/appointments/api";
import type { DoctorProfileItem } from "@/features/appointments/types";
import { listPatientsApi } from "@/features/patients/api";
import type { PatientSummary } from "@/features/patients/types";
import type { DashboardLanguage } from "@/lib/i18n/translations";

import {
  callQueueTokenApi,
  createQueueIdempotencyKey,
  createQueueTokenApi,
  ensureWalkInEncounterApi,
  getQueueDisplayApi,
  listQueueTokensApi,
  recallQueueTokenApi,
  skipQueueTokenApi,
  updateQueueTokenPriorityApi,
} from "./api";
import type { QueueDisplayBoard, QueueTokenItem, QueueTokenStatus } from "./types";

const LABELS = {
  en: {
    heading: "Queue & Token Management",
    subtitle:
      "Manage department OPD queue tokens, walk-in tokens, call/recall/skip transitions, and zero-PHI queue display board.",
    issueTitle: "Issue walk-in queue token",
    patientLabel: "Patient",
    deptDoctorLabel: "Doctor / department",
    counterLabel: "Allowlisted counter label (optional)",
    priorityLabel: "Priority (1 highest – 5 lowest)",
    issueButton: "Issue token",
    issuingButton: "Issuing...",
    tokensTitle: "Department queue worklist",
    statusFilter: "Filter status",
    boardTitle: "Queue display board",
    boardNote: "Shows token numbers and counters only. Patient details stay private.",
    callAction: "Call",
    recallAction: "Recall",
    skipAction: "Skip",
    linkEncounterAction: "Link Encounter",
    linkEncounterSubmit: "Confirm link encounter",
    linkingButton: "Linking...",
    patientSearch: "Search patient (UHID / name / phone)", patientPlaceholder: "UHID or patient name", find: "Find",
    noActivePatients: "No active patients found", liveSync: "Live WS Sync", restSync: "REST Sync Ready",
    loadingMasters: "Loading department queue masters...", noPatientMatches: "No matching patients found.",
    selectPatientDoctor: "Select patient and department/doctor to issue a queue token.",
    searchLabel: "Search", refresh: "Refresh", allStatuses: "All statuses", waiting: "Waiting", called: "Called", recalled: "Recalled", skipped: "Skipped", inService: "In service", completed: "Completed",
    noTokensTitle: "No queue tokens yet", noTokensDescription: "Check in a scheduled appointment or issue a walk-in token.",
    boardEmpty: "No active tokens on display board.", generalQueue: "General Queue", token: "Token", counter: "Counter", status: "Status", actions: "Actions", patient: "Patient", chooseAction: "Choose action", adjustPriority: "Adjust priority", encounterLinked: "Encounter linked",
    visitType: "Visit type", newConsultation: "New consultation", followUp: "Follow-up", urgent: "Urgent", operationalReason: "Operational reason (optional)", walkInSummary: "Walk-in chief complaint summary", skipReason: "Skip reason", skipReasonPlaceholder: "Reason token was skipped", confirmSkip: "Confirm skip", saving: "Saving...", savePriority: "Save priority", loadingQueue: "Refreshing queue tokens...",
    emergency: "Emergency", urgentPriority: "Urgent", normal: "Normal", followUpPriority: "Follow-up", routine: "Routine", cancelled: "Cancelled",
  },
  te: {
    heading: "క్యూ మరియు టోకెన్ నిర్వహణ (Queue Management)",
    subtitle:
      "OPD క్యూ టోకెన్లు, వాక్-ఇన్ టోకెన్లు, కాల్/రీకాల్/స్కిప్ చర్యలు మరియు సురక్షిత డిస్‌ప్లే బోర్డును నిర్వహించండి.",
    issueTitle: "వాక్-ఇన్ క్యూ టోకెన్ జారీ చేయండి",
    patientLabel: "రోగి (Patient)",
    deptDoctorLabel: "వైద్యుడు / విభాగం",
    counterLabel: "అనుమతించబడిన కౌంటర్ పేరు (ఐచ్ఛికం)",
    priorityLabel: "ప్రాధాన్యత (1–5)",
    issueButton: "టోకెన్ జారీ చేయండి",
    issuingButton: "జారీ అవుతోంది...",
    tokensTitle: "విభాగం క్యూ జాబితా",
    statusFilter: "స్థితి వడపోత",
    boardTitle: "క్యూ డిస్‌ప్లే బోర్డ్",
    boardNote: "టోకెన్ నంబర్లు మరియు కౌంటర్లు మాత్రమే చూపిస్తుంది. రోగి వివరాలు గోప్యంగా ఉంటాయి.",
    callAction: "పిలువు (Call)",
    recallAction: "మళ్లీ పిలువు (Recall)",
    skipAction: "దాటు (Skip)",
    linkEncounterAction: "ఎన్కౌంటర్ లింక్",
    linkEncounterSubmit: "ఎన్కౌంటర్ లింక్ నిర్ధారించండి",
    linkingButton: "లింక్ అవుతోంది...",
    patientSearch: "రోగిని వెతకండి (UHID / పేరు / ఫోన్)", patientPlaceholder: "UHID లేదా రోగి పేరు", find: "వెతకండి",
    noActivePatients: "క్రియాశీల రోగులు లేరు", liveSync: "లైవ్ WS సింక్", restSync: "REST సింక్ సిద్ధంగా ఉంది",
    loadingMasters: "విభాగ క్యూ వివరాలు లోడ్ అవుతున్నాయి...", noPatientMatches: "సరిపోలే రోగులు కనబడలేదు.",
    selectPatientDoctor: "క్యూ టోకెన్ జారీ చేయడానికి రోగి మరియు విభాగం/వైద్యుడిని ఎంచుకోండి.",
    searchLabel: "శోధన", refresh: "రిఫ్రెష్", allStatuses: "అన్ని స్థితులు", waiting: "వేచి ఉంది", called: "పిలిచారు", recalled: "మళ్లీ పిలిచారు", skipped: "దాటవేశారు", inService: "సేవలో ఉంది", completed: "పూర్తయింది",
    noTokensTitle: "క్యూ టోకెన్లు ఇంకా లేవు", noTokensDescription: "నిర్ధారించిన అపాయింట్‌మెంట్‌ను చెక్-ఇన్ చేయండి లేదా వాక్-ఇన్ టోకెన్ జారీ చేయండి.",
    boardEmpty: "డిస్‌ప్లే బోర్డులో క్రియాశీల టోకెన్లు లేవు.", generalQueue: "సాధారణ క్యూ", token: "టోకెన్", counter: "కౌంటర్", status: "స్థితి", actions: "చర్యలు", patient: "రోగి", chooseAction: "చర్య ఎంచుకోండి", adjustPriority: "ప్రాధాన్యత మార్చండి", encounterLinked: "ఎన్‌కౌంటర్ లింక్ చేయబడింది",
    visitType: "సందర్శన రకం", newConsultation: "కొత్త సంప్రదింపు", followUp: "ఫాలో-అప్", urgent: "అత్యవసరం", operationalReason: "కార్యాచరణ కారణం (ఐచ్ఛికం)", walkInSummary: "వాక్-ఇన్ ప్రధాన ఫిర్యాదు సారాంశం", skipReason: "దాటవేయడానికి కారణం", skipReasonPlaceholder: "టోకెన్ దాటవేసిన కారణం", confirmSkip: "దాటవేత నిర్ధారించండి", saving: "సేవ్ అవుతోంది...", savePriority: "ప్రాధాన్యత సేవ్ చేయండి", loadingQueue: "క్యూ టోకెన్లు రిఫ్రెష్ అవుతున్నాయి...",
    emergency: "అత్యవసరం", urgentPriority: "అత్యవసరం", normal: "సాధారణం", followUpPriority: "ఫాలో-అప్", routine: "సాధారణం", cancelled: "రద్దు చేయబడింది",
  },
};

type QueueLabels = { [Key in keyof typeof LABELS.en]: string };
const HINDI_LABELS: QueueLabels = {
  ...LABELS.en,
  heading: "कतार और टोकन प्रबंधन",
  subtitle: "विभाग की OPD कतार और वॉक-इन टोकन सँभालें, कॉल/रीकॉल/स्किप करें और गोपनीयता-सुरक्षित डिस्प्ले बोर्ड देखें।",
  issueTitle: "वॉक-इन कतार टोकन जारी करें", patientLabel: "मरीज़", deptDoctorLabel: "डॉक्टर / विभाग",
  counterLabel: "अनुमत काउंटर का नाम (वैकल्पिक)", priorityLabel: "प्राथमिकता (1 सबसे अधिक – 5 सबसे कम)",
  issueButton: "टोकन जारी करें", issuingButton: "जारी हो रहा है...", tokensTitle: "विभाग की कतार सूची",
  statusFilter: "स्थिति फ़िल्टर", boardTitle: "कतार डिस्प्ले बोर्ड", boardNote: "यहाँ केवल टोकन नंबर और काउंटर दिखते हैं। मरीज़ की जानकारी गोपनीय रहती है।",
  callAction: "बुलाएँ", recallAction: "फिर बुलाएँ", skipAction: "छोड़ें", linkEncounterAction: "Encounter जोड़ें", linkEncounterSubmit: "Encounter जोड़ें", linkingButton: "जोड़ा जा रहा है...",
  patientSearch: "मरीज़ खोजें (UHID / नाम / फ़ोन)", patientPlaceholder: "UHID या मरीज़ का नाम", find: "खोजें",
  noActivePatients: "कोई सक्रिय मरीज़ नहीं मिला", liveSync: "लाइव WS सिंक", restSync: "REST सिंक तैयार",
  loadingMasters: "विभाग की कतार जानकारी लोड हो रही है...", noPatientMatches: "कोई मेल खाता मरीज़ नहीं मिला.",
  selectPatientDoctor: "कतार टोकन जारी करने के लिए मरीज़ और डॉक्टर/विभाग चुनें.",
  searchLabel: "खोजें", refresh: "रीफ़्रेश करें", allStatuses: "सभी स्थितियाँ", waiting: "प्रतीक्षा में", called: "बुलाया गया", recalled: "फिर बुलाया गया", skipped: "छोड़ा गया", inService: "सेवा जारी", completed: "पूरा हुआ",
  noTokensTitle: "अभी कोई कतार टोकन नहीं है", noTokensDescription: "किसी निर्धारित अपॉइंटमेंट का चेक-इन करें या वॉक-इन टोकन जारी करें.",
  boardEmpty: "डिस्प्ले बोर्ड पर कोई सक्रिय टोकन नहीं है.", generalQueue: "सामान्य कतार", token: "टोकन", counter: "काउंटर", status: "स्थिति", actions: "कार्रवाई", patient: "मरीज़", chooseAction: "कार्रवाई चुनें", adjustPriority: "प्राथमिकता बदलें", encounterLinked: "Encounter जुड़ा है",
  visitType: "विज़िट का प्रकार", newConsultation: "नया परामर्श", followUp: "फ़ॉलो-अप", urgent: "तत्काल", operationalReason: "कार्य कारण (वैकल्पिक)", walkInSummary: "वॉक-इन मुख्य शिकायत का सारांश", skipReason: "छोड़ने का कारण", skipReasonPlaceholder: "टोकन छोड़ने का कारण", confirmSkip: "छोड़ने की पुष्टि करें", saving: "सहेजा जा रहा है...", savePriority: "प्राथमिकता सहेजें", loadingQueue: "कतार टोकन रीफ़्रेश हो रहे हैं...",
  emergency: "आपातकालीन", urgentPriority: "अति आवश्यक", normal: "सामान्य", followUpPriority: "फ़ॉलो-अप", routine: "नियमित", cancelled: "रद्द",
};
const URDU_LABELS: QueueLabels = {
  ...LABELS.en,
  heading: "قطار اور ٹوکن کا انتظام",
  subtitle: "شعبے کی OPD قطار اور واک اِن ٹوکن سنبھالیں، کال/ری کال/اسکپ کریں اور رازداری محفوظ ڈسپلے بورڈ دیکھیں۔",
  issueTitle: "واک اِن قطار ٹوکن جاری کریں", patientLabel: "مریض", deptDoctorLabel: "ڈاکٹر / شعبہ",
  counterLabel: "مجاز کاؤنٹر کا نام (اختیاری)", priorityLabel: "ترجیح (1 سب سے زیادہ – 5 سب سے کم)",
  issueButton: "ٹوکن جاری کریں", issuingButton: "جاری ہو رہا ہے...", tokensTitle: "شعبے کی قطار فہرست",
  statusFilter: "حیثیت فلٹر", boardTitle: "قطار ڈسپلے بورڈ", boardNote: "یہاں صرف ٹوکن نمبر اور کاؤنٹر دکھتے ہیں۔ مریض کی معلومات نجی رہتی ہیں۔",
  callAction: "بلائیں", recallAction: "دوبارہ بلائیں", skipAction: "چھوڑیں", linkEncounterAction: "Encounter منسلک کریں", linkEncounterSubmit: "Encounter منسلک کریں", linkingButton: "منسلک ہو رہا ہے...",
  patientSearch: "مریض تلاش کریں (UHID / نام / فون)", patientPlaceholder: "UHID یا مریض کا نام", find: "تلاش کریں",
  noActivePatients: "کوئی فعال مریض نہیں ملا", liveSync: "لائیو WS سنک", restSync: "REST سنک تیار",
  loadingMasters: "شعبے کی قطار کی معلومات لوڈ ہو رہی ہیں...", noPatientMatches: "کوئی مماثل مریض نہیں ملا.",
  selectPatientDoctor: "قطار ٹوکن جاری کرنے کے لیے مریض اور ڈاکٹر/شعبہ منتخب کریں.",
  searchLabel: "تلاش", refresh: "تازہ کریں", allStatuses: "تمام حیثیتیں", waiting: "انتظار میں", called: "بلایا گیا", recalled: "دوبارہ بلایا گیا", skipped: "چھوڑا گیا", inService: "زیرِ خدمت", completed: "مکمل",
  noTokensTitle: "ابھی کوئی قطار ٹوکن نہیں", noTokensDescription: "طے شدہ اپائنٹمنٹ کا چیک اِن کریں یا واک اِن ٹوکن جاری کریں.",
  boardEmpty: "ڈسپلے بورڈ پر کوئی فعال ٹوکن نہیں.", generalQueue: "عمومی قطار", token: "ٹوکن", counter: "کاؤنٹر", status: "حیثیت", actions: "کارروائی", patient: "مریض", chooseAction: "کارروائی منتخب کریں", adjustPriority: "ترجیح تبدیل کریں", encounterLinked: "Encounter منسلک ہے",
  visitType: "دورے کی قسم", newConsultation: "نیا معائنہ", followUp: "فالو اپ", urgent: "فوری", operationalReason: "عملی وجہ (اختیاری)", walkInSummary: "واک اِن کی بنیادی شکایت کا خلاصہ", skipReason: "چھوڑنے کی وجہ", skipReasonPlaceholder: "ٹوکن چھوڑنے کی وجہ", confirmSkip: "چھوڑنے کی تصدیق کریں", saving: "محفوظ ہو رہا ہے...", savePriority: "ترجیح محفوظ کریں", loadingQueue: "قطار کے ٹوکن تازہ ہو رہے ہیں...",
  emergency: "ایمرجنسی", urgentPriority: "فوری", normal: "معمول", followUpPriority: "فالو اپ", routine: "باقاعدہ", cancelled: "منسوخ",
};

function extractErr(err: unknown): string {
  if (err && typeof err === "object" && "error" in err) {
    const apiErr = err as ApiErrorEnvelope;
    return apiErr.error?.message || "Queue request failed.";
  }
  return "Unable to reach NextCare Queue API.";
}

function tokenTone(status: QueueTokenStatus): "ok" | "warn" | "error" | "neutral" {
  switch (status) {
    case "called":
    case "recalled":
    case "in_service":
    case "completed":
      return "ok";
    case "waiting":
    case "skipped":
      return "warn";
    case "cancelled":
      return "error";
    default:
      return "neutral";
  }
}

function statusLabel(status: QueueTokenStatus, labels: QueueLabels): string {
  const labelsByStatus: Record<QueueTokenStatus, string> = {
    waiting: labels.waiting,
    called: labels.called,
    recalled: labels.recalled,
    in_service: labels.inService,
    skipped: labels.skipped,
    completed: labels.completed,
    cancelled: labels.cancelled,
  };
  return labelsByStatus[status];
}

export function QueueWorkspace({
  language = "en",
}: {
  language?: DashboardLanguage;
}) {
  const baseLabels = LABELS[language === "te" ? "te" : "en"];
  const t = language === "hi" ? HINDI_LABELS : language === "ur" ? URDU_LABELS : baseLabels;

  const [doctors, setDoctors] = useState<DoctorProfileItem[]>([]);
  const [patients, setPatients] = useState<PatientSummary[]>([]);
  const [patientQuery, setPatientQuery] = useState("");
  const [selectedPatientId, setSelectedPatientId] = useState("");
  const [selectedDoctorId, setSelectedDoctorId] = useState("");
  const [selectedCounterLabel, setSelectedCounterLabel] = useState("");
  const [priority, setPriority] = useState(3);

  const [tokens, setTokens] = useState<QueueTokenItem[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [statusFilter, setStatusFilter] = useState("");
  const [board, setBoard] = useState<QueueDisplayBoard | null>(null);
  const [wsConnected, setWsConnected] = useState(false);

  const [loadingInit, setLoadingInit] = useState(true);
  const [loadingQueue, setLoadingQueue] = useState(false);
  const [issuing, setIssuing] = useState(false);
  const [skipTarget, setSkipTarget] = useState<QueueTokenItem | null>(null);
  const [skipReason, setSkipReason] = useState("");
  const [linkTarget, setLinkTarget] = useState<QueueTokenItem | null>(null);
  const [linkDoctorId, setLinkDoctorId] = useState("");
  const [linkVisitType, setLinkVisitType] = useState<"new" | "follow_up" | "urgent">("new");
  const [linkReason, setLinkReason] = useState("");
  const [linkingEncounter, setLinkingEncounter] = useState(false);
  const [priorityTarget, setPriorityTarget] = useState<QueueTokenItem | null>(null);
  const [priorityValue, setPriorityValue] = useState(3);
  const [savingPriority, setSavingPriority] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const createIdempRef = useRef<{ fp: string; key: string } | null>(null);

  const selectedDoctor = doctors.find((d) => d.id === selectedDoctorId) || doctors[0] || null;
  const activeDeptId = selectedDoctor?.department_id;

  const loadMasters = useCallback(async () => {
    setLoadingInit(true);
    try {
      const [docRes, patRes] = await Promise.all([
        listAppointmentDoctorsApi({ available_only: true, page_size: 50 }),
        listPatientsApi({ page_size: 20 }),
      ]);
      setDoctors(docRes.items);
      if (docRes.items.length > 0) {
        const firstDocId = docRes.items[0].id;
        setSelectedDoctorId((prev) => prev || firstDocId);
      }
      setPatients(patRes.data);
      if (patRes.data.length > 0) {
        const firstPatId = patRes.data[0].id;
        setSelectedPatientId((prev) => prev || firstPatId);
      }
    } catch (err) {
      setError(extractErr(err));
    } finally {
      setLoadingInit(false);
    }
  }, []);

  const loadQueueAndBoard = useCallback(async () => {
    setLoadingQueue(true);
    try {
      const [tokRes, boardRes] = await Promise.all([
        listQueueTokensApi({
          department_id: activeDeptId,
          status: statusFilter || undefined,
          page_size: 50,
        }),
        getQueueDisplayApi({ department_id: activeDeptId }),
      ]);
      setTokens(tokRes.items);
      setTotalCount(tokRes.totalCount);
      setBoard(boardRes.data);
    } catch (err) {
      setError(extractErr(err));
    } finally {
      setLoadingQueue(false);
    }
  }, [activeDeptId, statusFilter]);

  useEffect(() => {
    void loadMasters();
  }, [loadMasters]);

  useEffect(() => {
    if (loadingInit) return;
    void loadQueueAndBoard();
  }, [loadQueueAndBoard, loadingInit]);

  // Scoped WebSocket invalidation listener -> authoritative REST resync
  useEffect(() => {
    if (typeof WebSocket === "undefined") return;
    let socket: WebSocket | null = null;
    try {
      socket = new WebSocket(buildWebSocketUrl("/workspace/reception/"));
    } catch {
      return;
    }
    socket.onopen = () => {
      setWsConnected(true);
      void loadQueueAndBoard();
    };
    socket.onmessage = (event) => {
      try {
        const msg = JSON.parse(String(event.data)) as RealtimeEnvelope;
        if (
          msg.event_type?.startsWith("queue.token.") ||
          msg.event_type === "appointment.status_changed"
        ) {
          void loadQueueAndBoard();
        }
      } catch {
        // Ignore malformed non-JSON control messages
      }
    };
    socket.onclose = () => {
      setWsConnected(false);
    };
    return () => {
      socket?.close();
    };
  }, [loadQueueAndBoard]);

  const handleIssueToken = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    if (!selectedPatientId || !selectedDoctor) {
      setError(t.selectPatientDoctor);
      return;
    }
    const payload = {
      patient_id: selectedPatientId,
      department_id: selectedDoctor.department_id,
      doctor_id: selectedDoctor.id,
      priority,
      counter_label: selectedCounterLabel.trim() || undefined,
    };
    const fp = JSON.stringify(payload);
    if (!createIdempRef.current || createIdempRef.current.fp !== fp) {
      createIdempRef.current = {
        fp,
        key: createQueueIdempotencyKey("token"),
      };
    }
    setIssuing(true);
    try {
      const res = await createQueueTokenApi(payload, createIdempRef.current.key);
      createIdempRef.current = null;
      setNotice(`Token ${res.data.display_token} issued (${res.data.status}).`);
      await loadQueueAndBoard();
    } catch (err) {
      setError(extractErr(err));
    } finally {
      setIssuing(false);
    }
  };

  const handleSearchPatients = async () => {
    const query = patientQuery.trim();
    if (!query) {
      setError("Enter a patient name, UHID, or phone number to search.");
      return;
    }
    setError(null);
    try {
      const response = await listPatientsApi({ search: query, page_size: 20 });
      setPatients(response.data);
      setSelectedPatientId(response.data[0]?.id || "");
      if (response.data.length === 0) setNotice(t.noPatientMatches);
    } catch (err) {
      setError(extractErr(err));
    }
  };

  const handleCall = async (token: QueueTokenItem) => {
    setError(null);
    setNotice(null);
    try {
      const res = await callQueueTokenApi(token.id, {
        counter_label: selectedCounterLabel.trim() || undefined,
        expected_version: token.version,
      });
      setNotice(`Token ${res.data.display_token} called.`);
      await loadQueueAndBoard();
    } catch (err) {
      setError(extractErr(err));
    }
  };

  const handleRecall = async (token: QueueTokenItem) => {
    setError(null);
    setNotice(null);
    try {
      const res = await recallQueueTokenApi(token.id, {
        counter_label: selectedCounterLabel.trim() || undefined,
        expected_version: token.version,
      });
      setNotice(`Token ${res.data.display_token} recalled.`);
      await loadQueueAndBoard();
    } catch (err) {
      setError(extractErr(err));
    }
  };

  const handleConfirmSkip = async (e: FormEvent) => {
    e.preventDefault();
    if (!skipTarget) return;
    const cleaned = skipReason.trim();
    if (!cleaned) {
      setError("Skip reason is required.");
      return;
    }
    setError(null);
    try {
      const res = await skipQueueTokenApi(skipTarget.id, {
        reason: cleaned,
        expected_version: skipTarget.version,
      });
      setSkipTarget(null);
      setSkipReason("");
      setNotice(`Token ${res.data.display_token} marked skipped.`);
      await loadQueueAndBoard();
    } catch (err) {
      setError(extractErr(err));
    }
  };

  const handleConfirmPriority = async (e: FormEvent) => {
    e.preventDefault();
    if (!priorityTarget) return;
    setError(null);
    setSavingPriority(true);
    try {
      const res = await updateQueueTokenPriorityApi(priorityTarget.id, {
        priority: priorityValue,
        expected_version: priorityTarget.version,
      });
      setPriorityTarget(null);
      setNotice(`Token ${res.data.display_token} priority updated.`);
      await loadQueueAndBoard();
    } catch (err) {
      setError(extractErr(err));
    } finally {
      setSavingPriority(false);
    }
  };

  const handleOpenLinkEncounter = (token: QueueTokenItem) => {
    setLinkTarget(token);
    setLinkDoctorId(token.doctor_id || selectedDoctor?.id || "");
    setLinkVisitType("new");
    setLinkReason("");
    setError(null);
  };

  const handleConfirmLinkEncounter = async (e: FormEvent) => {
    e.preventDefault();
    if (!linkTarget) return;
    setError(null);
    setNotice(null);
    const chosenDoctor = linkDoctorId || linkTarget.doctor_id || undefined;
    if (!linkTarget.doctor_id && !chosenDoctor) {
      setError("Select a doctor before linking an encounter to this walk-in token.");
      return;
    }
    setLinkingEncounter(true);
    try {
      const res = await ensureWalkInEncounterApi(
        linkTarget.id,
        {
          doctor_id: chosenDoctor,
          visit_type: linkVisitType,
          reason: linkReason.trim(),
          expected_version: linkTarget.version,
        },
        createQueueIdempotencyKey("walkin-enc"),
      );
      setLinkTarget(null);
      setNotice(
        `Encounter ${res.data.encounter_number} linked to ${res.data.queue_token.display_token}.`,
      );
      await loadQueueAndBoard();
    } catch (err) {
      setError(extractErr(err));
    } finally {
      setLinkingEncounter(false);
    }
  };

  if (loadingInit) {
    return <LoadingState message={t.loadingMasters} />;
  }

  return (
    <div className="space-y-6">
      <Card className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Bell className="h-5 w-5 text-primary" aria-hidden="true" />
            <h2 className="text-lg font-bold text-ink">{t.heading}</h2>
          </div>
          <StatusBadge
            label={wsConnected ? t.liveSync : t.restSync}
            tone={wsConnected ? "ok" : "neutral"}
          />
        </div>
        <p className="text-sm text-muted">{t.subtitle}</p>
      </Card>

      {error && <ErrorState message={error} />}

      {notice && (
        <Card
          role="status"
          className="flex items-center gap-2 border-emerald-300 bg-emerald-50 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span className="text-sm font-medium">{notice}</span>
        </Card>
      )}

      <Card className="space-y-4">
        <h3 className="text-base font-semibold text-ink">{t.issueTitle}</h3>
        <form onSubmit={(e) => void handleIssueToken(e)} className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <FormField id="que-patient-search" label={t.patientSearch}>
            <div className="flex gap-2">
              <input
                id="que-patient-search"
                type="search"
                value={patientQuery}
                onChange={(event) => setPatientQuery(event.target.value)}
                placeholder={t.patientPlaceholder}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
              <Button type="button" variant="secondary" onClick={() => void handleSearchPatients()}>
                {t.find}
              </Button>
            </div>
          </FormField>
          <FormField id="que-patient-id" label={t.patientLabel} required>
            <select
              id="que-patient-id"
              value={selectedPatientId}
              onChange={(e) => setSelectedPatientId(e.target.value)}
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            >
              {patients.length === 0 && <option value="">{t.noActivePatients}</option>}
              {patients.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.uhid} — {p.full_name}
                </option>
              ))}
            </select>
          </FormField>

          <FormField id="que-doctor-id" label={t.deptDoctorLabel} required>
            <select
              id="que-doctor-id"
              value={selectedDoctorId}
              onChange={(e) => setSelectedDoctorId(e.target.value)}
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            >
              {doctors.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.display_name} ({d.department_name})
                </option>
              ))}
            </select>
          </FormField>

          <FormField id="que-counter-label" label={t.counterLabel}>
            <input
              id="que-counter-label"
              type="text"
              maxLength={40}
              value={selectedCounterLabel}
              onChange={(e) => setSelectedCounterLabel(e.target.value)}
              placeholder="OPD Room 1"
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            />
          </FormField>

          <FormField id="que-priority" label={t.priorityLabel}>
            <select
              id="que-priority"
              value={priority}
              onChange={(e) => setPriority(Number(e.target.value))}
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            >
              <option value={1}>1 — {t.emergency}</option>
              <option value={2}>2 — {t.urgentPriority}</option>
              <option value={3}>3 — {t.normal}</option>
              <option value={4}>4 — {t.followUpPriority}</option>
              <option value={5}>5 — {t.routine}</option>
            </select>
          </FormField>

          <div className="md:col-span-2 flex justify-end">
            <Button type="submit" disabled={issuing || !selectedPatientId || !selectedDoctor}>
              {issuing ? t.issuingButton : t.issueButton}
            </Button>
          </div>
        </form>
      </Card>

      {linkTarget && (
        <Card className="space-y-3 border-primary">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-ink">
              Link Walk-In Encounter — {linkTarget.display_token}
            </h3>
            <Button
              type="button"
              variant="secondary"
              onClick={() => setLinkTarget(null)}
            >
              Close
            </Button>
          </div>
          <form
            onSubmit={(e) => void handleConfirmLinkEncounter(e)}
            className="grid grid-cols-1 gap-3 md:grid-cols-3"
          >
            <FormField id="que-link-doctor" label={t.deptDoctorLabel} required>
              <select
                id="que-link-doctor"
                value={linkDoctorId}
                disabled={Boolean(linkTarget.doctor_id)}
                onChange={(e) => setLinkDoctorId(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink disabled:opacity-60"
              >
                {doctors
                  .filter((d) => d.department_id === linkTarget.department_id)
                  .map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.display_name} ({d.department_code})
                    </option>
                  ))}
              </select>
            </FormField>

            <FormField id="que-link-visit-type" label={t.visitType}>
              <select
                id="que-link-visit-type"
                value={linkVisitType}
                onChange={(e) =>
                  setLinkVisitType(
                    e.target.value as "new" | "follow_up" | "urgent",
                  )
                }
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              >
                <option value="new">{t.newConsultation}</option>
                <option value="follow_up">{t.followUp}</option>
                <option value="urgent">{t.urgent}</option>
              </select>
            </FormField>

            <FormField id="que-link-reason" label={t.operationalReason}>
              <input
                id="que-link-reason"
                type="text"
                maxLength={300}
                value={linkReason}
                onChange={(e) => setLinkReason(e.target.value)}
                placeholder={t.walkInSummary}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <div className="md:col-span-3 flex justify-end">
              <Button type="submit" disabled={linkingEncounter}>
                {linkingEncounter ? t.linkingButton : t.linkEncounterSubmit}
              </Button>
            </div>
          </form>
        </Card>
      )}

      {skipTarget && (
        <Card className="space-y-3 border-amber-300">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-ink">
              Skip token {skipTarget.display_token}
            </h3>
            <Button type="button" variant="secondary" onClick={() => setSkipTarget(null)}>
              Close
            </Button>
          </div>
          <form onSubmit={(e) => void handleConfirmSkip(e)} className="space-y-3">
            <FormField id="que-skip-reason" label={t.skipReason} required>
              <input
                id="que-skip-reason"
                type="text"
                value={skipReason}
                onChange={(e) => setSkipReason(e.target.value)}
                placeholder={t.skipReasonPlaceholder}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>
            <div className="flex justify-end">
              <Button type="submit">{t.confirmSkip}</Button>
            </div>
          </form>
        </Card>
      )}

      {priorityTarget && (
        <Card className="space-y-3 border-primary">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-ink">
              Adjust priority for {priorityTarget.display_token}
            </h3>
            <Button type="button" variant="secondary" onClick={() => setPriorityTarget(null)}>
              Close
            </Button>
          </div>
          <form onSubmit={(e) => void handleConfirmPriority(e)} className="space-y-3">
            <FormField id="que-token-priority" label={t.priorityLabel} required>
              <select
                id="que-token-priority"
                aria-label="New token priority"
                value={priorityValue}
                onChange={(e) => setPriorityValue(Number(e.target.value))}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              >
                <option value={1}>1 — Emergency</option>
                <option value={2}>2 — Urgent</option>
                <option value={3}>3 — Normal</option>
                <option value={4}>4 — Follow-up</option>
                <option value={5}>5 — Routine</option>
              </select>
            </FormField>
            <div className="flex justify-end">
              <Button type="submit" disabled={savingPriority}>
              {savingPriority ? t.saving : t.savePriority}
              </Button>
            </div>
          </form>
        </Card>
      )}

      <Card className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-base font-semibold text-ink">
            {t.tokensTitle} ({totalCount})
          </h3>
          <div className="flex items-center gap-2">
            <select
              aria-label={t.statusFilter}
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
            >
              <option value="">{t.allStatuses}</option>
              <option value="waiting">{t.waiting}</option>
              <option value="called">{t.called}</option>
              <option value="recalled">{t.recalled}</option>
              <option value="skipped">{t.skipped}</option>
              <option value="in_service">{t.inService}</option>
              <option value="completed">{t.completed}</option>
            </select>
            <Button type="button" variant="secondary" onClick={() => void loadQueueAndBoard()}>
              <RefreshCw className="mr-1.5 h-4 w-4" aria-hidden="true" />
              {t.refresh}
            </Button>
          </div>
        </div>

        {loadingQueue ? (
          <LoadingState message={t.loadingQueue} />
        ) : tokens.length === 0 ? (
          <EmptyState
            title={t.noTokensTitle}
            description={t.noTokensDescription}
          />
        ) : (
          <DataTable
            rows={tokens}
            rowKey={(r) => r.id}
            columns={[
              {
                key: "token",
                header: t.token,
                render: (r) => <span className="font-mono font-semibold">{r.display_token}</span>,
              },
              {
                key: "patient",
                header: t.patient,
                render: (r) => (
                  <div>
                    <div className="font-medium text-ink">{r.patient_name}</div>
                    <div className="text-xs text-muted">{r.uhid}</div>
                  </div>
                ),
              },
              {
                key: "counter",
                header: t.counter,
                render: (r) => <span className="text-xs">{r.counter_label || "—"}</span>,
              },
              {
                key: "status",
                header: t.status,
                render: (r) => (
                  <div className="flex flex-col gap-1">
                    <StatusBadge label={statusLabel(r.status, t)} tone={tokenTone(r.status)} />
                    {r.encounter_id && (
                      <span className="text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
                        {t.encounterLinked}
                      </span>
                    )}
                  </div>
                ),
              },
              {
                key: "actions",
                header: t.actions,
                render: (r) => (
                  <select
                    aria-label={`Actions for token ${r.display_token}`}
                    defaultValue=""
                    className="min-w-[150px] rounded-lg border border-line bg-canvas px-3 py-2 text-sm font-medium text-ink"
                    onChange={(event) => {
                      const action = event.target.value;
                      event.currentTarget.value = "";
                      if (action === "link") handleOpenLinkEncounter(r);
                      if (action === "call") void handleCall(r);
                      if (action === "recall") void handleRecall(r);
                      if (action === "skip") {
                        setSkipTarget(r);
                        setSkipReason("");
                      }
                      if (action === "priority") {
                        setPriorityTarget(r);
                        setPriorityValue(r.priority);
                      }
                    }}
                  >
                    <option value="" disabled>{t.chooseAction}</option>
                    {!r.encounter_id && r.status !== "completed" && r.status !== "cancelled" && <option value="link">{t.linkEncounterAction}</option>}
                    {r.status === "waiting" && <option value="call">{t.callAction}</option>}
                    {(r.status === "called" || r.status === "skipped") && <option value="recall">{t.recallAction}</option>}
                    {(r.status === "waiting" || r.status === "called" || r.status === "recalled") && <option value="skip">{t.skipAction}</option>}
                    {(r.status === "waiting" || r.status === "called" || r.status === "recalled" || r.status === "skipped") && <option value="priority">{t.adjustPriority}</option>}
                  </select>
                ),
              },
            ]}
          />
        )}
      </Card>

      <Card className="space-y-3" aria-label="Zero-PHI Queue Display Board">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Monitor className="h-4 w-4 text-primary" aria-hidden="true" />
            <h3 className="text-base font-semibold text-ink">{t.boardTitle}</h3>
          </div>
          {board && <span className="text-xs text-muted">{board.department_name}</span>}
        </div>
        <p className="text-xs text-muted">{t.boardNote}</p>

        {!board || board.tokens.length === 0 ? (
          <p className="text-sm text-muted">{t.boardEmpty}</p>
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-3">
            {board.tokens.map((item) => (
              <div
                key={item.id}
                className="flex items-center justify-between rounded-xl border border-line bg-canvas p-3"
              >
                <div>
                  <div className="font-mono text-base font-bold text-ink">
                    {item.display_token}
                  </div>
                  <div className="text-xs text-muted">
                    {item.counter_label || t.generalQueue}
                  </div>
                </div>
                <StatusBadge label={statusLabel(item.status, t)} tone={tokenTone(item.status)} />
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
