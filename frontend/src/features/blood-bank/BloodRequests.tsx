import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import {
  BLOOD_COMPONENT_OPTIONS,
  buildBloodRequestQuery,
  extractBloodBankErrorMessage,
  formatBloodRequestStatus,
  formatTrackingGateLabel,
  isValidUuid,
  type BloodRequest,
  type BloodRequestPriority,
} from "./types";

const COPY = {
  en: {
    title: "Blood component requests",
    notice:
      "Requests are held in intake review status. Screening, crossmatch, reservation and issue require approved clinical policies.",
    createTitle: "Create blood component request",
    createSubtitle:
      "Submits an auditable request via POST /api/v1/blood-bank/encounters/{encounter_id}/requests/ with idempotency protection.",
    restrictedTitle: "Clinician request creation (role-restricted intake)",
    restrictedBody:
      "Blood component request creation requires an active in-progress consultation by an authorized Doctor (R-03) or Maternity workflow (FR-MAT). Blood Bank Officer (R-17) and Administration review on this portal is hospital-scoped and read-only.",
    completedEncounterNote:
      "Consultation is not in progress; blood component request submission is locked.",
    showIntakeContract: "Show clinician intake form",
    hideIntakeContract: "Hide clinician intake form",
    disabledIntakeButton: "Clinician consultation (R-03) required",
    encounterIdLabel: "Encounter UUID",
    encounterIdPlaceholder: "Active OPD encounter UUID",
    encounterIdError: "Enter a valid active OPD encounter UUID before submitting.",
    component: "Requested component",
    componentPlaceholder: "e.g. Packed Red Blood Cells (PRBC)",
    quantity: "Quantity",
    quantityHint: "Whole units (1–32,767)",
    indication: "Clinical indication",
    indicationPlaceholder: "Document clinical indication for component transfusion",
    priority: "Priority",
    routine: "Routine",
    urgent: "Urgent",
    allPriorities: "All priorities",
    statusFilterLabel: "Status filter",
    allStatuses: "All statuses",
    pendingStatusOption: "Pending review",
    searchPlaceholder: "Search UHID, encounter, component, clinician",
    filterLabel: "Priority filter",
    applySearch: "Search",
    clearFilters: "Clear",
    clearForm: "Clear form",
    refresh: "Refresh",
    submit: "Submit request",
    submitting: "Submitting…",
    saved: "Request recorded for review.",
    validationError: "Enter a non-blank component, indication, and quantity between 1 and 32767.",
    submitError: "Unable to confirm submission. Retry with the same details.",
    loadError: "Unable to load requests.",
    noRequests: "No requests to display.",
    noMatchingRequests:
      "No matching blood requests found. Clear or adjust your search and priority filters.",
    pending: "Pending review (intake only)",
    viewDetails: "View details",
    hideDetails: "Hide details",
    detailTitle: "Request details",
    trackingTitle: "Request tracking & governance gates",
    stageIntake: "1. Clinical intake recorded",
    stageIntakeDone: "Completed",
    stageQueue: "2. Blood bank hospital queue review",
    stageQueueActive: "Active · Pending review",
    stageLab: "3. FR-LAB screening & compatibility verification",
    stageInventory: "4. Inventory custody, reservation & blood issue",
    stageBlocked: "Blocked · Contract / policy pending",
    nextGateLabel: "Next required gate",
    blockedGatesLabel: "Active governance blockers",
    requestIdLabel: "Request ID",
    statusLabel: "Queue state",
    patientLabel: "Patient UHID",
    encounterLabel: "Encounter",
    encounterStatusLabel: "Encounter status",
    departmentLabel: "Department",
    clinicianLabel: "Requested by",
    createdLabel: "Requested at",
    updatedLabel: "Last updated",
    detailBlockedNote:
      "Approval, compatibility testing, reservation and blood issue transitions are unavailable pending clinical governance.",
    totalLabel: "Total requests",
    pageLabel: "Page",
    ofLabel: "of",
    previous: "Previous",
    next: "Next",
  },
  te: {
    title: "రక్త భాగాల అభ్యర్థనలు",
    notice:
      "అభ్యర్థనలు సమీక్ష దశలో ఉంచబడతాయి. స్క్రీనింగ్, క్రాస్‌మ్యాచింగ్, రిజర్వేషన్ మరియు జారీకి ఆమోదిత విధానాలు అవసరం.",
    createTitle: "రక్త భాగం అభ్యర్థన నమోదు",
    createSubtitle:
      "ఆమోదించబడిన POST /api/v1/blood-bank/encounters/{encounter_id}/requests/ ద్వారా నమోదు చేస్తుంది.",
    restrictedTitle: "వైద్యుడి అభ్యర్థన నమోదు (పరిమిత యాక్సెస్)",
    restrictedBody:
      "కొత్త రక్త అభ్యర్థనలు యాక్టివ్ OPD సంప్రదింపులో ఉన్న వైద్యుడు (R-03) లేదా మెటర్నిటీ (FR-MAT) ద్వారా మాత్రమే నమోదు చేయబడతాయి. R-17 పాత్ర ఆసుపత్రి-వ్యాప్త సమీక్షకు మాత్రమే పరిమితం.",
    completedEncounterNote:
      "సంప్రదింపు కొనసాగడం లేదు; రక్త భాగం అభ్యర్థన నమోదు నిలిపివేయబడింది.",
    showIntakeContract: "ఇన్‌టేక్ ఫారమ్ వివరాలు చూడండి",
    hideIntakeContract: "ఇన్‌టేక్ ఫారమ్ దాచండి",
    disabledIntakeButton: "వైద్యుడి సంప్రదింపు (R-03) అవసరం",
    encounterIdLabel: "ఎన్‌కౌంటర్ UUID",
    encounterIdPlaceholder: "యాక్టివ్ OPD ఎన్‌కౌంటర్ UUID",
    encounterIdError: "సరైన ఎన్‌కౌంటర్ UUID నమోదు చేయండి.",
    component: "కోరిన రక్త భాగం",
    componentPlaceholder: "ఉదా. Packed Red Blood Cells (PRBC)",
    quantity: "పరిమాణం",
    quantityHint: "యూనిట్లు (1–32,767)",
    indication: "వైద్య కారణం",
    indicationPlaceholder: "రక్త మార్పిడి వైద్య కారణం నమోదు చేయండి",
    priority: "ప్రాధాన్యత",
    routine: "సాధారణం",
    urgent: "అత్యవసరం",
    allPriorities: "అన్ని ప్రాధాన్యతలు",
    statusFilterLabel: "స్థితి ఫిల్టర్",
    allStatuses: "అన్ని స్థితులు",
    pendingStatusOption: "సమీక్ష పెండింగ్",
    searchPlaceholder: "UHID, ఎన్‌కౌంటర్, భాగం లేదా వైద్యుడి ద్వారా శోధించండి",
    filterLabel: "ప్రాధాన్యత ఫిల్టర్",
    applySearch: "శోధించండి",
    clearFilters: "క్లియర్",
    clearForm: "ఫారమ్ క్లియర్",
    refresh: "రిఫ్రెష్",
    submit: "అభ్యర్థన పంపండి",
    submitting: "పంపుతోంది…",
    saved: "అభ్యర్థన సమీక్ష కోసం నమోదు చేయబడింది.",
    validationError: "దయచేసి సరైన భాగం, కారణం మరియు 1-32767 పరిమాణం నమోదు చేయండి.",
    submitError: "అభ్యర్థనను నిర్ధారించలేకపోయాం. అదే వివరాలతో మళ్లీ ప్రయత్నించండి.",
    loadError: "అభ్యర్థనలను లోడ్ చేయలేకపోయాం.",
    noRequests: "చూపించడానికి అభ్యర్థనలు లేవు.",
    noMatchingRequests:
      "సరిపోయే రక్త అభ్యర్థనలు కనుగొనబడలేదు. శోధన లేదా ప్రాధాన్యత ఫిల్టర్లను మార్చండి లేదా క్లియర్ చేయండి.",
    pending: "సమీక్ష పెండింగ్‌లో ఉంది (ఇన్‌టేక్)",
    viewDetails: "వివరాలు చూడండి",
    hideDetails: "వివరాలు దాచండి",
    detailTitle: "అభ్యర్థన వివరాలు",
    trackingTitle: "అభ్యర్థన ట్రాకింగ్ & విధాన దశలు",
    stageIntake: "1. వైద్య అభ్యర్థన నమోదు",
    stageIntakeDone: "పూర్తయింది",
    stageQueue: "2. బ్లడ్ బ్యాంక్ క్యూ సమీక్ష",
    stageQueueActive: "యాక్టివ్ · సమీక్ష పెండింగ్",
    stageLab: "3. FR-LAB స్క్రీనింగ్ & క్రాస్‌మ్యాచ్ నిర్ధారణ",
    stageInventory: "4. నిల్వ కస్టడీ, రిజర్వేషన్ & జారీ",
    stageBlocked: "నిలిపివేయబడింది · విధాన/ఒప్పంద ఆమోదం పెండింగ్",
    nextGateLabel: "తదుపరి గేట్",
    blockedGatesLabel: "నిలిపివేయబడిన గేట్లు",
    requestIdLabel: "అభ్యర్థన ID",
    statusLabel: "స్థితి",
    patientLabel: "రోగి UHID",
    encounterLabel: "ఎన్‌కౌంటర్",
    encounterStatusLabel: "ఎన్‌కౌంటర్ స్థితి",
    departmentLabel: "విభాగం",
    clinicianLabel: "వైద్యుడు",
    createdLabel: "నమోదు సమయం",
    updatedLabel: "చివరి నవీకరణ",
    detailBlockedNote: "వైద్య విధాన ఆమోదం వచ్చే వరకు రిజర్వేషన్ మరియు జారీ చర్యలు అందుబాటులో లేవు.",
    totalLabel: "మొత్తం అభ్యర్థనలు",
    pageLabel: "పేజీ",
    ofLabel: "/",
    previous: "మునుపటి",
    next: "తదుపరి",
  },
  hi: {
    title: "रक्त घटक अनुरोध",
    notice:
      "अनुरोध समीक्षा के लिए रखे जाते हैं। स्क्रीनिंग, क्रॉसमैच, आरक्षण और रक्त जारी करने के लिए स्वीकृत नीतियाँ आवश्यक हैं।",
    createTitle: "रक्त घटक अनुरोध बनाएँ",
    createSubtitle:
      "स्वीकृत POST /api/v1/blood-bank/encounters/{encounter_id}/requests/ एंडपॉइंट से अनुरोध दर्ज करता है।",
    restrictedTitle: "चिकित्सक अनुरोध निर्माण (भूमिका-सीमित इनटेक)",
    restrictedBody:
      "रक्त घटक अनुरोध केवल सक्रिय OPD परामर्श में अधिकृत डॉक्टर (R-03) या मेटरनिटी (FR-MAT) से बनाए जा सकते हैं। ब्लड बैंक अधिकारी (R-17) समीक्षा केवल पठनीय और अस्पताल-स्तरीय है।",
    completedEncounterNote: "परामर्श सक्रिय नहीं है; नया रक्त अनुरोध लॉक है।",
    showIntakeContract: "इनटेक फ़ॉर्म देखें",
    hideIntakeContract: "इनटेक फ़ॉर्म छिपाएँ",
    disabledIntakeButton: "डॉक्टर परामर्श (R-03) आवश्यक",
    encounterIdLabel: "एनकाउंटर UUID",
    encounterIdPlaceholder: "सक्रिय OPD एनकाउंटर UUID",
    encounterIdError: "सबमिट करने से पहले मान्य सक्रिय एनकाउंटर UUID दर्ज करें।",
    component: "अनुरोधित घटक",
    componentPlaceholder: "उदा. Packed Red Blood Cells (PRBC)",
    quantity: "मात्रा",
    quantityHint: "यूनिट्स (1–32,767)",
    indication: "चिकित्सकीय कारण",
    indicationPlaceholder: "रक्त घटक की चिकित्सकीय आवश्यकता दर्ज करें",
    priority: "प्राथमिकता",
    routine: "सामान्य",
    urgent: "तत्काल",
    allPriorities: "सभी प्राथमिकताएँ",
    statusFilterLabel: "स्थिति फ़िल्टर",
    allStatuses: "सभी स्थितियाँ",
    pendingStatusOption: "समीक्षा लंबित",
    searchPlaceholder: "UHID, एनकाउंटर, घटक या चिकित्सक खोजें",
    filterLabel: "प्राथमिकता फ़िल्टर",
    applySearch: "खोजें",
    clearFilters: "साफ़ करें",
    clearForm: "फ़ॉर्म साफ़ करें",
    refresh: "रीफ़्रेश",
    submit: "अनुरोध भेजें",
    submitting: "भेजा जा रहा है…",
    saved: "अनुरोध समीक्षा के लिए दर्ज किया गया।",
    validationError: "कृपया मान्य घटक, कारण और 1 से 32767 के बीच मात्रा दर्ज करें।",
    submitError: "अनुरोध की पुष्टि नहीं हो सकी। उन्हीं विवरणों के साथ फिर प्रयास करें।",
    loadError: "अनुरोध लोड नहीं हो सके।",
    noRequests: "दिखाने के लिए कोई अनुरोध नहीं है।",
    noMatchingRequests:
      "कोई मेल खाने वाला रक्त अनुरोध नहीं मिला। खोज या प्राथमिकता फ़िल्टर बदलें या साफ़ करें।",
    pending: "समीक्षा लंबित (केवल इनटेक)",
    viewDetails: "विवरण देखें",
    hideDetails: "विवरण छिपाएँ",
    detailTitle: "अनुरोध विवरण",
    trackingTitle: "अनुरोध ट्रैकिंग व नीति चरण",
    stageIntake: "1. चिकित्सकीय इनटेक दर्ज",
    stageIntakeDone: "पूर्ण",
    stageQueue: "2. ब्लड बैंक कतार समीक्षा",
    stageQueueActive: "सक्रिय · समीक्षा लंबित",
    stageLab: "3. FR-LAB स्क्रीनिंग व अनुकूलता सत्यापन",
    stageInventory: "4. इन्वेंटरी कस्टडी, आरक्षण व जारी करना",
    stageBlocked: "अवरुद्ध · नीति/अनुबंध लंबित",
    nextGateLabel: "अगला आवश्यक चरण",
    blockedGatesLabel: "सक्रिय अवरोध",
    requestIdLabel: "अनुरोध ID",
    statusLabel: "कतार स्थिति",
    patientLabel: "मरीज UHID",
    encounterLabel: "एनकाउंटर",
    encounterStatusLabel: "एनकाउंटर स्थिति",
    departmentLabel: "विभाग",
    clinicianLabel: "चिकित्सक",
    createdLabel: "अनुरोध समय",
    updatedLabel: "अंतिम अपडेट",
    detailBlockedNote: "स्वीकृत चिकित्सकीय नियमों के बिना आरक्षण और जारी करने की प्रक्रिया उपलब्ध नहीं है।",
    totalLabel: "कुल अनुरोध",
    pageLabel: "पृष्ठ",
    ofLabel: "/",
    previous: "पिछला",
    next: "अगला",
  },
  ur: {
    title: "خون کے اجزاء کی درخواستیں",
    notice:
      "درخواستیں جائزے کے لیے رکھی جاتی ہیں۔ اسکریننگ، کراس میچ، ریزرویشن اور اجرا کے لیے منظور شدہ قواعد ضروری ہیں۔",
    createTitle: "خون کے جزو کی درخواست بنائیں",
    createSubtitle:
      "منظور شدہ POST /api/v1/blood-bank/encounters/{encounter_id}/requests/ کے ذریعے درخواست درج کرتا ہے۔",
    restrictedTitle: "معالج درخواست فارم (کردار کے لحاظ سے محدود)",
    restrictedBody:
      "نئی درخواستیں صرف فعال OPD مشاورت میں مجاز ڈاکٹر (R-03) یا میٹرنٹی (FR-MAT) کے ذریعے جمع کی جا سکتی ہیں۔ R-17 بلڈ بینک آفیسر کے پاس صرف اسپتال سطح پر پڑھنے کا اختیار ہے۔",
    completedEncounterNote: "مشاورت فعال نہیں ہے؛ نئی درخواست بند ہے۔",
    showIntakeContract: "ان ٹیک فارم دیکھیں",
    hideIntakeContract: "ان ٹیک فارم چھپائیں",
    disabledIntakeButton: "ڈاکٹر مشاورت (R-03) درکار",
    encounterIdLabel: "انکاؤنٹر UUID",
    encounterIdPlaceholder: "فعال OPD انکاؤنٹر UUID",
    encounterIdError: "درست فعال انکاؤنٹر UUID درج کریں۔",
    component: "درخواست کردہ جزو",
    componentPlaceholder: "مثلاً Packed Red Blood Cells (PRBC)",
    quantity: "تعداد",
    quantityHint: "یونٹس (1–32,767)",
    indication: "طبی وجہ",
    indicationPlaceholder: "خون کے جزو کی طبی وجہ درج کریں",
    priority: "ترجیح",
    routine: "معمول",
    urgent: "فوری",
    allPriorities: "تمام ترجیحات",
    statusFilterLabel: "حیثیت فلٹر",
    allStatuses: "تمام حیثیتیں",
    pendingStatusOption: "جائزہ زیرِ التوا",
    searchPlaceholder: "UHID، انکاؤنٹر، جزو یا معالج تلاش کریں",
    filterLabel: "ترجیح فلٹر",
    applySearch: "تلاش کریں",
    clearFilters: "صاف کریں",
    clearForm: "فارم صاف کریں",
    refresh: "ریفریش",
    submit: "درخواست بھیجیں",
    submitting: "بھیجی جا رہی ہے…",
    saved: "درخواست جائزے کے لیے درج ہو گئی۔",
    validationError: "درست جزو، طبی وجہ اور 1 تا 32767 تعداد درج کریں۔",
    submitError: "درخواست کی تصدیق نہیں ہو سکی۔ انہی تفصیلات کے ساتھ دوبارہ کوشش کریں۔",
    loadError: "درخواستیں لوڈ نہیں ہو سکیں۔",
    noRequests: "دکھانے کے لیے کوئی درخواست نہیں ہے۔",
    noMatchingRequests:
      "کوئی مطابقت رکھنے والی خون کی درخواست نہیں ملی۔ تلاش یا ترجیح کے فلٹر تبدیل یا صاف کریں۔",
    pending: "جائزہ زیرِ التوا (صرف ان ٹیک)",
    viewDetails: "تفصیل دیکھیں",
    hideDetails: "تفصیل چھپائیں",
    detailTitle: "درخواست کی تفصیلات",
    trackingTitle: "درخواست ٹریکنگ اور پالیسی مراحل",
    stageIntake: "1. طبی ان ٹیک درج",
    stageIntakeDone: "مکمل",
    stageQueue: "2. بلڈ بینک قطار کا جائزہ",
    stageQueueActive: "فعال · جائزہ زیرِ التوا",
    stageLab: "3. FR-LAB اسکریننگ اور مطابقت",
    stageInventory: "4. اسٹاک تحویل، ریزرویشن اور اجرا",
    stageBlocked: "بند · پالیسی/معاہدہ زیرِ التوا",
    nextGateLabel: "اگلا ضروری مرحلہ",
    blockedGatesLabel: "فعال رکاوٹیں",
    requestIdLabel: "درخواست ID",
    statusLabel: "حیثیت",
    patientLabel: "مریض UHID",
    encounterLabel: "انکاؤنٹر",
    encounterStatusLabel: "انکاؤنٹر حیثیت",
    departmentLabel: "شعبہ",
    clinicianLabel: "معالج",
    createdLabel: "درج کرنے کا وقت",
    updatedLabel: "آخری اپڈیٹ",
    detailBlockedNote: "طبی پالیسی کی منظوری تک ریزرویشن اور اجرا کے مراحل دستیاب نہیں ہیں۔",
    totalLabel: "کل درخواستیں",
    pageLabel: "صفحہ",
    ofLabel: "/",
    previous: "پچھلا",
    next: "اگلا",
  },
} satisfies Record<DashboardLanguage, Record<string, string>>;

const DATE_LOCALES: Record<DashboardLanguage, string> = {
  en: "en-IN",
  te: "te-IN",
  hi: "hi-IN",
  ur: "ur-IN",
};

type QueueResult = {
  rows: BloodRequest[];
  more: boolean;
  hasPrevious: boolean;
  totalCount: number | null;
  totalPages: number | null;
};

export function BloodRequests({
  language,
  encounterId,
  canSubmit = false,
  roleCode,
}: {
  language: DashboardLanguage;
  encounterId?: string;
  canSubmit?: boolean;
  roleCode?: string;
}) {
  const t = COPY[language];
  const datalistId = useId();
  const path = encounterId ? `/blood-bank/encounters/${encounterId}/requests/` : "/blood-bank/requests/";
  const [page, setPage] = useState(1);
  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [priorityFilter, setPriorityFilter] = useState<"all" | BloodRequestPriority>("all");
  const [statusFilter, setStatusFilter] = useState<"all" | "pending_review">("all");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showIntakePreview, setShowIntakePreview] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [result, setResult] = useState<QueueResult>();
  const [loadError, setLoadError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [createdRequest, setCreatedRequest] = useState<BloodRequest | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [indicationLength, setIndicationLength] = useState(0);
  const [manualEncounterId, setManualEncounterId] = useState("");
  const submission = useRef<string | null>(null);
  const submitting = useRef(false);
  const formRef = useRef<HTMLFormElement | null>(null);
  const prevEncounterId = useRef(encounterId);

  useEffect(() => {
    if (prevEncounterId.current === encounterId) return;
    prevEncounterId.current = encounterId;
    setPage(1);
    setSearchInput("");
    setAppliedSearch("");
    setPriorityFilter("all");
    setStatusFilter("all");
    setSelectedId(null);
    setResult(undefined);
    setLoadError(null);
    setSubmitError(null);
    setCreatedRequest(null);
    setSaved(false);
    setIndicationLength(0);
    setManualEncounterId("");
    submission.current = null;
  }, [encounterId]);

  useEffect(() => {
    const controller = new AbortController();
    const qs = buildBloodRequestQuery({
      page,
      search: appliedSearch,
      priority: priorityFilter,
      status: statusFilter,
    });
    apiRequest<BloodRequest[]>(`${path}?${qs}`, { signal: controller.signal })
      .then(({ data, meta }) => {
        if (controller.signal.aborted) return;
        const pagination = meta.pagination;
        const countVal =
          pagination && typeof pagination.count === "number" ? pagination.count : null;
        const pagesVal =
          pagination && typeof pagination.total_pages === "number" ? pagination.total_pages : null;
        setResult({
          rows: data,
          more: Boolean(pagination?.next),
          hasPrevious: Boolean(pagination?.previous) || page > 1,
          totalCount: countVal,
          totalPages: pagesVal,
        });
      })
      .catch((err) => {
        if (!controller.signal.aborted) {
          setLoadError(extractBloodBankErrorMessage(err, t.loadError));
        }
      });
    return () => controller.abort();
  }, [path, page, appliedSearch, priorityFilter, statusFilter, refresh, t.loadError]);

  function reload() {
    setResult(undefined);
    setLoadError(null);
    setRefresh((value) => value + 1);
  }

  function applySearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextSearch = searchInput.trim();
    if (nextSearch === appliedSearch && page === 1) {
      if (loadError) {
        reload();
      }
      return;
    }
    setResult(undefined);
    setLoadError(null);
    setPage(1);
    setAppliedSearch(nextSearch);
  }

  function resetFilters() {
    const hasActiveFilters =
      page !== 1 ||
      appliedSearch !== "" ||
      priorityFilter !== "all" ||
      statusFilter !== "all";
    setSearchInput("");
    if (!hasActiveFilters) {
      if (loadError) {
        reload();
      }
      return;
    }
    setResult(undefined);
    setLoadError(null);
    setPage(1);
    setAppliedSearch("");
    setPriorityFilter("all");
    setStatusFilter("all");
  }

  function clearCreationForm() {
    formRef.current?.reset();
    submission.current = null;
    setSubmitError(null);
    setSaved(false);
    setCreatedRequest(null);
    setIndicationLength(0);
    setManualEncounterId("");
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current) return;
    const form = event.currentTarget;
    const raw = Object.fromEntries(new FormData(form));
    const targetEncounterId = (encounterId ?? String(raw.encounterId ?? manualEncounterId)).trim();
    if (!encounterId && !isValidUuid(targetEncounterId)) {
      setSubmitError(t.encounterIdError);
      return;
    }

    const component = String(raw.component ?? "").trim();
    const indication = String(raw.indication ?? "").trim();
    const quantity = Number(raw.quantity);
    const priority = raw.priority === "urgent" ? "urgent" : "routine";

    if (
      !component ||
      !indication ||
      !Number.isInteger(quantity) ||
      quantity < 1 ||
      quantity > 32767
    ) {
      setSubmitError(t.validationError);
      return;
    }

    const targetPath = encounterId
      ? path
      : `/blood-bank/encounters/${targetEncounterId}/requests/`;

    submitting.current = true;
    submission.current ??= crypto.randomUUID();
    setBusy(true);
    setSubmitError(null);
    setSaved(false);
    setCreatedRequest(null);
    try {
      const response = await apiRequest<BloodRequest>(targetPath, {
        method: "POST",
        body: JSON.stringify({
          component,
          quantity,
          indication,
          priority,
          submission_id: submission.current,
        }),
      });
      submission.current = null;
      form.reset();
      setIndicationLength(0);
      setManualEncounterId("");
      setCreatedRequest(response.data && response.data.id ? response.data : null);
      setSaved(true);
      setPage(1);
      reload();
    } catch (err) {
      setSubmitError(extractBloodBankErrorMessage(err, t.submitError));
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  function statusLabelFor(row: BloodRequest): string {
    return formatBloodRequestStatus(row.status, t.pending);
  }

  const hasActiveFilters =
    appliedSearch !== "" || priorityFilter !== "all" || statusFilter !== "all";

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="font-semibold">{t.title}</h2>
          <p className="text-sm text-muted">{t.notice}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {result && result.totalCount !== null && (
            <p className="text-xs font-medium text-muted">
              {t.totalLabel}: <strong>{result.totalCount}</strong>
            </p>
          )}
          <Button type="button" variant="secondary" onClick={reload}>
            {t.refresh}
          </Button>
        </div>
      </div>

      {canSubmit ? (
        <div className="space-y-3 rounded-lg border border-line bg-canvas p-3">
          <div>
            <h3 className="text-sm font-semibold">{t.createTitle}</h3>
            <p className="text-xs text-muted">{t.createSubtitle}</p>
          </div>
          <form
            ref={formRef}
            noValidate
            onSubmit={(event) => void submit(event)}
            onChange={() => {
              submission.current = null;
              if (saved) {
                setSaved(false);
                setCreatedRequest(null);
              }
            }}
          >
            <fieldset disabled={busy} className="grid gap-3 sm:grid-cols-2">
              {!encounterId && (
                <label className="text-sm sm:col-span-2">
                  {t.encounterIdLabel}
                  <input
                    name="encounterId"
                    value={manualEncounterId}
                    onChange={(event) => setManualEncounterId(event.target.value)}
                    placeholder={t.encounterIdPlaceholder}
                    className="mt-1 block w-full rounded border border-line bg-surface p-2 text-sm font-mono"
                  />
                </label>
              )}
              <label className="text-sm">
                {t.component}
                <input
                  name="component"
                  list={datalistId}
                  maxLength={120}
                  placeholder={t.componentPlaceholder}
                  className="mt-1 block w-full rounded border border-line bg-surface p-2 text-sm"
                />
                <datalist id={datalistId}>
                  {BLOOD_COMPONENT_OPTIONS.map((option) => (
                    <option key={option} value={option} />
                  ))}
                </datalist>
              </label>
              <div>
                <label className="block text-sm">
                  {t.quantity}
                  <input
                    name="quantity"
                    type="number"
                    min={1}
                    max={32767}
                    step={1}
                    placeholder="1"
                    className="mt-1 block w-full rounded border border-line bg-surface p-2 text-sm"
                  />
                </label>
                <span className="mt-1 block text-xs text-muted">{t.quantityHint}</span>
              </div>
              <div className="sm:col-span-2">
                <label className="block text-sm">
                  {t.indication}
                  <textarea
                    name="indication"
                    maxLength={4000}
                    rows={2}
                    placeholder={t.indicationPlaceholder}
                    onChange={(event) => setIndicationLength(event.target.value.length)}
                    className="mt-1 block w-full rounded border border-line bg-surface p-2 text-sm"
                  />
                </label>
                <span className="mt-1 block text-xs text-muted">{indicationLength} / 4000</span>
              </div>
              <label className="text-sm">
                {t.priority}
                <select
                  name="priority"
                  defaultValue="routine"
                  className="mt-1 block w-full rounded border border-line bg-surface p-2 text-sm"
                >
                  <option value="routine">{t.routine}</option>
                  <option value="urgent">{t.urgent}</option>
                </select>
              </label>
              <div className="flex flex-wrap items-end gap-2">
                <Button type="submit" disabled={busy}>
                  {busy ? t.submitting : t.submit}
                </Button>
                <Button type="button" variant="secondary" disabled={busy} onClick={clearCreationForm}>
                  {t.clearForm}
                </Button>
              </div>
            </fieldset>
          </form>
        </div>
      ) : encounterId ? (
        <p role="note" className="rounded-lg border border-line bg-canvas p-3 text-sm text-muted">
          {t.completedEncounterNote}
        </p>
      ) : (
        <div className="space-y-2 rounded-lg border border-line bg-canvas p-3 text-sm">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="font-semibold">{t.restrictedTitle}</h3>
                {roleCode && <StatusBadge label={roleCode} tone="neutral" />}
              </div>
              <p className="mt-1 text-xs text-muted">{t.restrictedBody}</p>
            </div>
            <Button
              type="button"
              variant="secondary"
              onClick={() => setShowIntakePreview((prev) => !prev)}
            >
              {showIntakePreview ? t.hideIntakeContract : t.showIntakeContract}
            </Button>
          </div>
          {showIntakePreview && (
            <fieldset disabled className="grid gap-2 pt-2 opacity-75 sm:grid-cols-2">
              <label className="text-xs">
                {t.component}
                <input
                  readOnly
                  value=""
                  placeholder={t.componentPlaceholder}
                  className="mt-1 block w-full rounded border border-line bg-surface p-2"
                />
              </label>
              <label className="text-xs">
                {t.quantity}
                <input
                  readOnly
                  value=""
                  placeholder="1"
                  className="mt-1 block w-full rounded border border-line bg-surface p-2"
                />
              </label>
              <label className="text-xs sm:col-span-2">
                {t.indication}
                <textarea
                  readOnly
                  rows={2}
                  value=""
                  placeholder={t.indicationPlaceholder}
                  className="mt-1 block w-full rounded border border-line bg-surface p-2"
                />
              </label>
              <label className="text-xs">
                {t.priority}
                <select
                  disabled
                  defaultValue="routine"
                  className="mt-1 block w-full rounded border border-line bg-surface p-2"
                >
                  <option value="routine">{t.routine}</option>
                  <option value="urgent">{t.urgent}</option>
                </select>
              </label>
              <div className="flex items-end">
                <span className="rounded border border-line px-3 py-2 text-xs text-muted">
                  {t.disabledIntakeButton}
                </span>
              </div>
            </fieldset>
          )}
        </div>
      )}

      {saved && (
        <div
          role="status"
          className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-3 text-sm"
        >
          <p className="font-medium">{t.saved}</p>
          {createdRequest && (
            <p className="mt-1 text-xs text-muted">
              {createdRequest.component} × {createdRequest.quantity} ·{" "}
              {createdRequest.priority === "urgent" ? t.urgent : t.routine} ·{" "}
              {statusLabelFor(createdRequest)} ({createdRequest.id})
            </p>
          )}
        </div>
      )}
      {submitError && <ErrorState message={submitError} />}

      <form onSubmit={applySearch} className="flex flex-wrap items-center gap-2">
        <input
          type="search"
          aria-label={t.searchPlaceholder}
          placeholder={t.searchPlaceholder}
          value={searchInput}
          onChange={(event) => setSearchInput(event.target.value)}
          className="min-w-[220px] flex-1 rounded border border-line bg-canvas p-2 text-sm"
        />
        <select
          aria-label={t.filterLabel}
          value={priorityFilter}
          onChange={(event) => {
            const nextPriority = event.target.value as "all" | BloodRequestPriority;
            if (nextPriority === priorityFilter && page === 1) return;
            setResult(undefined);
            setLoadError(null);
            setPage(1);
            setPriorityFilter(nextPriority);
          }}
          className="rounded border border-line bg-canvas p-2 text-sm"
        >
          <option value="all">{t.allPriorities}</option>
          <option value="urgent">{t.urgent}</option>
          <option value="routine">{t.routine}</option>
        </select>
        <select
          aria-label={t.statusFilterLabel}
          value={statusFilter}
          onChange={(event) => {
            const nextStatus = event.target.value as "all" | "pending_review";
            if (nextStatus === statusFilter && page === 1) return;
            setResult(undefined);
            setLoadError(null);
            setPage(1);
            setStatusFilter(nextStatus);
          }}
          className="rounded border border-line bg-canvas p-2 text-sm"
        >
          <option value="all">{t.allStatuses}</option>
          <option value="pending_review">{t.pendingStatusOption}</option>
        </select>
        <Button type="submit" variant="secondary">
          {t.applySearch}
        </Button>
        {(appliedSearch || priorityFilter !== "all" || statusFilter !== "all" || searchInput) && (
          <Button type="button" variant="secondary" onClick={resetFilters}>
            {t.clearFilters}
          </Button>
        )}
      </form>

      {loadError ? (
        <ErrorState message={loadError} onRetry={reload} />
      ) : !result ? (
        <LoadingState />
      ) : !result.rows.length ? (
        <EmptyState
          title={t.title}
          description={hasActiveFilters ? t.noMatchingRequests : t.noRequests}
        />
      ) : (
        <ul className="space-y-2">
          {result.rows.map((row) => {
            const expanded = selectedId === row.id;
            const statusText = statusLabelFor(row);
            const priorityText = row.priority === "urgent" ? t.urgent : t.routine;
            const blockedGates = row.tracking?.blocked_gates ?? [
              "inventory_custody_unavailable",
              "fr_lab_screening_contract_unavailable",
              "transfusion_release_policy_pending",
            ];
            return (
              <li
                key={row.id}
                className="space-y-2 rounded border border-line p-3 text-sm [overflow-wrap:anywhere]"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <strong>
                        {row.component} × {row.quantity}
                      </strong>
                      <StatusBadge
                        label={priorityText}
                        tone={row.priority === "urgent" ? "warn" : "neutral"}
                      />
                      <StatusBadge label={statusText} tone="warn" />
                    </div>
                    <p>
                      {row.patient_uhid} · {row.encounter_number}
                      {row.department_code ? ` · ${row.department_code}` : ""} · {row.clinician}
                    </p>
                    <p className="text-muted">
                      {new Date(row.created_at).toLocaleString(DATE_LOCALES[language])} ·{" "}
                      {priorityText} · {statusText}
                    </p>
                  </div>
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => setSelectedId(expanded ? null : row.id)}
                  >
                    {expanded ? t.hideDetails : t.viewDetails}
                  </Button>
                </div>
                <p className="whitespace-pre-wrap">{row.indication}</p>
                {expanded && (
                  <div className="space-y-3 rounded border border-line bg-canvas p-3 text-xs">
                    <div className="space-y-1">
                      <p className="font-semibold">{t.detailTitle}</p>
                      <p>
                        {t.requestIdLabel}: <span className="font-mono">{row.id}</span>
                        {row.encounter_id ? (
                          <>
                            {" "}
                            · {t.encounterLabel} UUID:{" "}
                            <span className="font-mono">{row.encounter_id}</span>
                          </>
                        ) : null}
                      </p>
                      <p>
                        {t.patientLabel}: {row.patient_uhid} · {t.encounterLabel}:{" "}
                        {row.encounter_number}
                        {row.encounter_status ? ` (${row.encounter_status})` : ""}
                      </p>
                      {(row.department_name || row.department_code) && (
                        <p>
                          {t.departmentLabel}: {row.department_name || row.department_code}
                          {row.department_code && row.department_name
                            ? ` (${row.department_code})`
                            : ""}
                        </p>
                      )}
                      <p>
                        {t.clinicianLabel}: {row.clinician} · {t.statusLabel}: {statusText}
                      </p>
                      <p>
                        {t.createdLabel}:{" "}
                        {new Date(row.created_at).toLocaleString(DATE_LOCALES[language])}
                        {row.updated_at ? (
                          <>
                            {" "}
                            · {t.updatedLabel}:{" "}
                            {new Date(row.updated_at).toLocaleString(DATE_LOCALES[language])}
                          </>
                        ) : null}
                      </p>
                    </div>

                    <div className="space-y-2 border-t border-line pt-2">
                      <p className="font-semibold">{t.trackingTitle}</p>
                      <ol className="space-y-1">
                        <li className="flex flex-wrap items-center justify-between gap-2">
                          <span>{t.stageIntake}</span>
                          <StatusBadge label={t.stageIntakeDone} tone="ok" />
                        </li>
                        <li className="flex flex-wrap items-center justify-between gap-2">
                          <span>{t.stageQueue}</span>
                          <StatusBadge label={t.stageQueueActive} tone="warn" />
                        </li>
                        <li className="flex flex-wrap items-center justify-between gap-2">
                          <span>{t.stageLab}</span>
                          <StatusBadge label={t.stageBlocked} tone="neutral" />
                        </li>
                        <li className="flex flex-wrap items-center justify-between gap-2">
                          <span>{t.stageInventory}</span>
                          <StatusBadge label={t.stageBlocked} tone="neutral" />
                        </li>
                      </ol>
                      {row.tracking?.next_gate && (
                        <p className="text-muted">
                          {t.nextGateLabel}: {formatTrackingGateLabel(row.tracking.next_gate)}
                        </p>
                      )}
                      {blockedGates.length > 0 && (
                        <div className="text-muted">
                          <p className="font-medium">{t.blockedGatesLabel}:</p>
                          <ul className="list-disc pl-4">
                            {blockedGates.map((gate) => (
                              <li key={gate}>{formatTrackingGateLabel(gate)}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                      <p className="text-muted">{t.detailBlockedNote}</p>
                    </div>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex gap-2">
          <Button
            variant="secondary"
            disabled={!result || !result.hasPrevious}
            onClick={() => {
              setResult(undefined);
              setPage(Math.max(1, page - 1));
            }}
          >
            {t.previous}
          </Button>
          <Button
            variant="secondary"
            disabled={!result?.more}
            onClick={() => {
              setResult(undefined);
              setPage(page + 1);
            }}
          >
            {t.next}
          </Button>
        </div>
        {result && result.totalPages !== null && (
          <p className="text-xs text-muted">
            {t.pageLabel} {page} {t.ofLabel} {Math.max(1, result.totalPages)}
          </p>
        )}
      </div>
    </Card>
  );
}
