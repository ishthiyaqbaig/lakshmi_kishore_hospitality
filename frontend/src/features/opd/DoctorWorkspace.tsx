import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
} from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Download,
  Play,
  RefreshCw,
  Save,
  Stethoscope,
  UserCheck,
} from "lucide-react";

import { DataTable } from "@/components/shared/DataTable";
import { FormField } from "@/components/shared/FormControls";
import {
  ConfirmDialog,
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmrClinicalPanel } from "@/features/emr/EmrClinicalPanel";
import { DoctorRadiologyOrderPanel } from "@/features/radiology/DoctorRadiologyOrderPanel";
import { BloodRequests } from "@/features/blood-bank/BloodRequests";
import { ConsultationPrescriptionSection } from "@/features/prescriptions/ConsultationPrescriptionSection";
import { EncounterHistoryPanel } from "@/features/emr/EncounterHistoryPanel";
import { DoctorPatientAllergyAlerts } from "./DoctorPatientAllergyAlerts";
import { DoctorPatientHistoryPanel } from "./DoctorPatientHistoryPanel";
import { DoctorOpdActionsPanel } from "./DoctorOpdActionsPanel";
import { listAppointmentsApi } from "@/features/appointments/api";
import type { AppointmentItem } from "@/features/appointments/types";
import { PortalArt } from "@/features/iam/PortalArt";
import {
  extractNursingApiError,
  listNursingAssessmentsApi,
} from "@/features/nursing/api";
import type { NursingAssessment } from "@/features/nursing/types";
import type { V4PortalMeta } from "@/features/iam/portals";
import type { PreferredLanguage } from "@/features/patients/types";
import { usePreferences } from "@/app/usePreferences";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import {
  getCoreText,
  getPortalDisplayName,
  getPortalDisplayTagline,
} from "@/lib/i18n/translations";
import type { ApiErrorEnvelope } from "@/lib/api/client";
import { buildWebSocketUrl, type RealtimeEnvelope } from "@/lib/realtime/socket";

import {
  completeOpdEncounterApi,
  downloadOpdConsultationSummaryApi,
  getOpdEncounterDetailApi,
  listOpdEncountersApi,
  listOpdWorklistApi,
  startOpdEncounterApi,
  updateOpdEncounterApi,
} from "./api";
import type {
  OpdEncounterItem,
  OpdEncounterStatus,
  OpdVisitType,
} from "./types";

const LABELS = {
  en: {
    heading: "Doctor OPD Consultation Workspace",
    subtitle:
      "Review consultations assigned strictly to you, update visit notes, and run canonical start/complete transitions.",
    worklistTitle: "Assigned-doctor consultation worklist",
    activeMode: "Active worklist",
    historyMode: "All encounters",
    statusFilter: "Status",
    visitTypeFilter: "Visit type",
    searchPlaceholder: "Search UHID, patient, encounter #",
    refresh: "Refresh",
    loadingList: "Loading assigned OPD consultations...",
    loadingDetail: "Loading encounter detail...",
    emptyTitle: "No assigned consultations",
    emptyDesc:
      "Checked-in or walk-in encounters assigned to you will appear here.",
    selectAction: "Open consultation",
    detailTitle: "Selected Consultation Context",
    patientBanner: "Patient & Encounter Identity",
    reasonLabel: "Visit reason / chief complaint",
    followUpLabel: "Clinical follow-up instructions",
    saveNotes: "Save notes",
    savingNotes: "Saving...",
    startAction: "Start consultation",
    startingAction: "Starting...",
    completeAction: "Complete consultation",
    completingAction: "Completing...",
    confirmCompleteTitle: "Complete OPD consultation?",
    confirmCompleteMessage:
      "Completing this consultation finalizes encounter edits, marks the linked appointment/token completed, and requests OPD consultation billing.",
    confirmButton: "Confirm completion",
    selectPrompt:
      "Select an encounter from your assigned worklist to inspect patient context and record consultation actions.",
    completedImmutableNote:
      "This encounter is completed; operational notes are finalized and read-only.",
    totalWorklistKpi: "Assigned Worklist",
    listedActiveKpi: "Draft / In Progress (Page)",
    listedDoneKpi: "Completed (Page)",
    openOrdersBtn: "Open Prescriptions (Orders)",
    allStatuses: "All statuses",
    draftOpt: "Draft",
    inProgressOpt: "In progress",
    completedOpt: "Completed",
    allVisitTypes: "All visit types",
    newVisitOpt: "New consultation",
    followUpOpt: "Follow-up",
    urgentOpt: "Urgent",
    colEncounter: "Encounter",
    colPatient: "Patient",
    colToken: "Queue Token",
    colService: "Service Snapshot",
    colStatus: "Status",
    colAction: "Action",
    vitalsHeading: "Nursing Vitals & Handoff",
    vitalsLoading: "Loading completed nursing vitals...",
    vitalsEmptyTitle: "No completed nursing handoff",
    vitalsEmptyDesc:
      "Vital signs and nursing observations will appear here once nursing completes and hands off the assessment.",
    unavailable: "Unavailable",
    tempLabel: "Temperature",
    pulseLabel: "Pulse",
    respLabel: "Resp. Rate",
    bpLabel: "Blood Pressure",
    spo2Label: "SpO2",
    weightLabel: "Weight",
    heightLabel: "Height",
    painLabel: "Pain Score",
    observationsLabel: "Nursing Observations",
    escalationWarning: "Escalation Flagged",
    escalationNoteLabel: "Escalation Note",
    handoffConfirmedLabel: "Handoff confirmed",
    handoffPendingLabel: "Handoff pending",
    handoffNoteLabel: "Handoff Note",
    recordedByLabel: "Recorded by",
    completedByLabel: "Completed by",
    recordedAtLabel: "Recorded at",
    completedAtLabel: "Completed at",
    upcomingAppointmentsTitle: "Upcoming Appointments",
    upcomingAppointmentsDescription: "Confirmed appointments assigned to you. Patients awaiting check-in appear here; checked-in patients move to the consultation worklist below.",
    appointmentsLoading: "Loading your upcoming appointments...",
    appointmentsEmptyTitle: "No upcoming appointments",
    appointmentsEmptyDescription: "Confirmed future appointments assigned to you will appear here until check-in.",
    appointmentPatient: "Patient",
    appointmentWhen: "Date and time",
    appointmentDepartment: "Department",
    appointmentStatus: "Status",
    awaitingCheckIn: "Confirmed · awaiting check-in",
    appointmentRefresh: "Refresh appointments",
    consultationSections: "Consultation sections",
    sectionOverview: "Patient Overview",
    sectionClinical: "Clinical Documentation",
    sectionPrescriptions: "Prescriptions",
    sectionHistory: "Medical History & Previous PDFs",
    sectionActions: "Investigations & Other Actions",
    sectionReview: "Review & Complete",
    appointmentDetails: "Appointment & queue details",
    appointmentIdLabel: "Appointment",
    appointmentDateLabel: "Appointment time",
    appointmentStatusLabel: "Appointment status",
    queueTokenLabel: "Queue token",
    previousVisits: "Open previous visits and PDFs",
    clinicalDocHeading: "Visit notes",
    reviewHeading: "Review encounter",
    reviewDescription: "Confirm the current patient, encounter, and workflow status before completing the consultation.",
    summaryPdfTitle: "Consultation summary",
    summaryPdfDescription: "The authorized OPD endpoint creates the existing private consultation summary PDF and records the access in the audit trail.",
    summaryPdfButton: "Download consultation summary PDF",
    summaryPdfLoading: "Preparing PDF...",
    summaryPdfError: "The consultation summary PDF could not be retrieved.",
    sectionDraftNotice: "Section changes keep these panels mounted. They do not save unsaved notes or prescription edits; use the existing Save actions.",
    walkInAppointment: "No linked appointment (walk-in)",
  },
  te: {
    heading: "డాక్టర్ OPD కన్సల్టేషన్ వర్క్‌స్పేస్",
    subtitle:
      "మీకు కేటాయించిన రోగుల కన్సల్టేషన్లను వీక్షించండి, వివరాలను నమోదు చేయండి మరియు ప్రారంభం/పూర్తి చేయండి.",
    worklistTitle: "మీకు కేటాయించిన కన్సల్టేషన్ జాబితా",
    activeMode: "సక్రియ జాబితా",
    historyMode: "అన్ని ఎన్కౌంటర్లు",
    statusFilter: "స్థితి",
    visitTypeFilter: "సందర్శన రకం",
    searchPlaceholder: "UHID, రోగి పేరు లేదా ఎన్కౌంటర్ నం.",
    refresh: "రిఫ్రెష్",
    loadingList: "కన్సల్టేషన్ జాబితా లోడ్ అవుతోంది...",
    loadingDetail: "ఎన్కౌంటర్ వివరాలు లోడ్ అవుతున్నాయి...",
    emptyTitle: "కేటాయించిన కన్సల్టేషన్లు లేవు",
    emptyDesc:
      "మీకు కేటాయించిన చెక్-ఇన్ లేదా వాక్-ఇన్ ఎన్కౌంటర్లు ఇక్కడ కనిపిస్తాయి.",
    selectAction: "తెరవండి",
    detailTitle: "ఎంచుకున్న కన్సల్టేషన్ వివరాలు",
    patientBanner: "రోగి మరియు ఎన్కౌంటర్ వివరాలు",
    reasonLabel: "సందర్శన కారణం",
    followUpLabel: "తదుపరి సూచనలు (Follow-up)",
    saveNotes: "నోట్స్ సేవ్ చేయండి",
    savingNotes: "సేవ్ అవుతోంది...",
    startAction: "కన్సల్టేషన్ ప్రారంభించండి",
    startingAction: "ప్రారంభమవుతోంది...",
    completeAction: "కన్సల్టేషన్ పూర్తి చేయండి",
    completingAction: "పూర్తవుతోంది...",
    confirmCompleteTitle: "OPD కన్సల్టేషన్ పూర్తి చేయాలా?",
    confirmCompleteMessage:
      "పూర్తి చేసిన తర్వాత ఎన్కౌంటర్ వివరాలు మార్చలేము మరియు బిల్లింగ్ అభ్యర్థన జారీ అవుతుంది.",
    confirmButton: "పూర్తి చేయడానికి నిర్ధారించండి",
    selectPrompt:
      "రోగి వివరాలను చూడటానికి జాబితా నుండి ఒక ఎన్కౌంటర్ను ఎంచుకోండి.",
    completedImmutableNote:
      "ఈ ఎన్కౌంటర్ పూర్తయింది; మార్పులు అనుమతించబడవు.",
    totalWorklistKpi: "కేటాయించిన ఎన్కౌంటర్లు",
    listedActiveKpi: "కొనసాగుతున్నవి (ఈ పేజీ)",
    listedDoneKpi: "పూర్తయినవి (ఈ పేజీ)",
    openOrdersBtn: "ప్రిస్క్రిప్షన్లు (Orders) తెరవండి",
    allStatuses: "అన్ని స్థితులు",
    draftOpt: "డ్రాఫ్ట్",
    inProgressOpt: "కొనసాగుతోంది",
    completedOpt: "పూర్తయింది",
    allVisitTypes: "అన్ని సందర్శన రకాలు",
    newVisitOpt: "కొత్త కన్సల్టేషన్",
    followUpOpt: "ఫాలో-అప్",
    urgentOpt: "అత్యవసర",
    colEncounter: "ఎన్కౌంటర్",
    colPatient: "రోగి",
    colToken: "క్యూ టోకెన్",
    colService: "సేవ",
    colStatus: "స్థితి",
    colAction: "చర్య",
    vitalsHeading: "నర్సింగ్ వైటల్స్ మరియు హ్యాండోవర్",
    vitalsLoading: "పూర్తయిన నర్సింగ్ వైటల్స్ లోడ్ అవుతున్నాయి...",
    vitalsEmptyTitle: "పూర్తయిన నర్సింగ్ హ్యాండోవర్ లేదు",
    vitalsEmptyDesc:
      "నర్సింగ్ అంచనా మరియు హ్యాండోవర్ పూర్తయిన తర్వాత వైటల్స్ మరియు పరిశీలనలు ఇక్కడ కనిపిస్తాయి.",
    unavailable: "అందుబాటులో లేదు",
    tempLabel: "ఉష్ణోగ్రత",
    pulseLabel: "నాడి",
    respLabel: "శ్వాస రేటు",
    bpLabel: "రక్తపోటు (BP)",
    spo2Label: "ఆక్సిజన్ (SpO2)",
    weightLabel: "బరువు",
    heightLabel: "ఎత్తు",
    painLabel: "నొప్పి స్కోరు",
    observationsLabel: "నర్సింగ్ పరిశీలనలు",
    escalationWarning: "వైద్య పరిశీలన అవసరం",
    escalationNoteLabel: "ఎస్కలేషన్ నోట్",
    handoffConfirmedLabel: "హ్యాండోవర్ నిర్ధారించబడింది",
    handoffPendingLabel: "హ్యాండోవర్ పెండింగ్‌లో ఉంది",
    handoffNoteLabel: "హ్యాండోవర్ నోట్",
    recordedByLabel: "నమోదు చేసిన నర్స్",
    completedByLabel: "పూర్తి చేసిన నర్స్",
    recordedAtLabel: "నమోదు సమయం",
    completedAtLabel: "పూర్తయిన సమయం",
    upcomingAppointmentsTitle: "రాబోయే అపాయింట్‌మెంట్‌లు",
    upcomingAppointmentsDescription: "మీకు కేటాయించిన నిర్ధారిత అపాయింట్‌మెంట్‌లు ఇక్కడ కనిపిస్తాయి. చెక్-ఇన్ కోసం వేచి ఉన్నవారు ఇక్కడ ఉంటారు; చెక్-ఇన్ అయినవారు దిగువ సంప్రదింపుల జాబితాకు వెళ్తారు.",
    appointmentsLoading: "రాబోయే అపాయింట్‌మెంట్‌లు లోడ్ అవుతున్నాయి...",
    appointmentsEmptyTitle: "రాబోయే అపాయింట్‌మెంట్‌లు లేవు",
    appointmentsEmptyDescription: "చెక్-ఇన్ వరకు మీకు కేటాయించిన నిర్ధారిత భవిష్యత్ అపాయింట్‌మెంట్‌లు ఇక్కడ కనిపిస్తాయి.",
    appointmentPatient: "రోగి",
    appointmentWhen: "తేదీ మరియు సమయం",
    appointmentDepartment: "విభాగం",
    appointmentStatus: "స్థితి",
    awaitingCheckIn: "నిర్ధారితం · చెక్-ఇన్ కోసం వేచి ఉంది",
    appointmentRefresh: "అపాయింట్‌మెంట్‌లను రిఫ్రెష్ చేయండి",
    consultationSections: "కన్సల్టేషన్ విభాగాలు",
    sectionOverview: "రోగి అవలోకనం",
    sectionClinical: "క్లినికల్ డాక్యుమెంటేషన్",
    sectionPrescriptions: "ప్రిస్క్రిప్షన్‌లు",
    sectionHistory: "వైద్య చరిత్ర మరియు మునుపటి PDFలు",
    sectionActions: "పరీక్షలు మరియు ఇతర చర్యలు",
    sectionReview: "పరిశీలించి పూర్తి చేయండి",
    appointmentDetails: "అపాయింట్‌మెంట్ మరియు క్యూ వివరాలు",
    appointmentIdLabel: "అపాయింట్‌మెంట్",
    appointmentDateLabel: "అపాయింట్‌మెంట్ సమయం",
    appointmentStatusLabel: "అపాయింట్‌మెంట్ స్థితి",
    queueTokenLabel: "క్యూ టోకెన్",
    previousVisits: "మునుపటి సందర్శనలు మరియు PDFలు తెరవండి",
    clinicalDocHeading: "సందర్శన నోట్స్",
    reviewHeading: "ఎన్కౌంటర్‌ను సమీక్షించండి",
    reviewDescription: "కన్సల్టేషన్ పూర్తి చేయడానికి ముందు రోగి, ఎన్కౌంటర్ మరియు ప్రక్రియ స్థితిని నిర్ధారించండి.",
    summaryPdfTitle: "కన్సల్టేషన్ సారాంశం",
    summaryPdfDescription: "అధీకృత OPD ఎండ్‌పాయింట్ ప్రైవేట్ సారాంశ PDFను తయారు చేసి ఆడిట్‌లో నమోదు చేస్తుంది.",
    summaryPdfButton: "కన్సల్టేషన్ సారాంశ PDF డౌన్‌లోడ్ చేయండి",
    summaryPdfLoading: "PDF సిద్ధమవుతోంది...",
    summaryPdfError: "కన్సల్టేషన్ సారాంశ PDF పొందలేకపోయాం.",
    sectionDraftNotice: "విభాగాలు మార్చినప్పుడు ప్యానెల్‌లు మౌంట్‌లోనే ఉంటాయి. నోట్స్ లేదా ప్రిస్క్రిప్షన్ మార్పులు స్వయంగా సేవ్ కావు; Save చర్యలను ఉపయోగించండి.",
    walkInAppointment: "లింక్ చేసిన అపాయింట్‌మెంట్ లేదు (వాక్-ఇన్)",
  },
  hi: {
    heading: "डॉक्टर ओपीडी परामर्श कार्यक्षेत्र", subtitle: "अपने लिए निर्धारित परामर्श देखें, मुलाक़ात के नोट अपडेट करें और स्वीकृत प्रारंभ/समापन प्रक्रिया पूरी करें।",
    worklistTitle: "आपके लिए निर्धारित परामर्श सूची", activeMode: "सक्रिय सूची", historyMode: "सभी मुलाक़ातें", statusFilter: "स्थिति", visitTypeFilter: "मुलाक़ात का प्रकार", searchPlaceholder: "UHID, मरीज़, मुलाक़ात संख्या खोजें", refresh: "रीफ़्रेश करें", loadingList: "निर्धारित ओपीडी परामर्श लोड हो रहे हैं...", loadingDetail: "मुलाक़ात का विवरण लोड हो रहा है...", emptyTitle: "कोई निर्धारित परामर्श नहीं", emptyDesc: "आपके लिए निर्धारित चेक-इन या वॉक-इन मुलाक़ातें यहाँ दिखाई देंगी।", selectAction: "परामर्श खोलें", detailTitle: "चयनित परामर्श विवरण", patientBanner: "मरीज़ और मुलाक़ात की पहचान", reasonLabel: "मुलाक़ात का कारण / मुख्य शिकायत", followUpLabel: "चिकित्सकीय फ़ॉलो-अप निर्देश", saveNotes: "नोट सहेजें", savingNotes: "सहेजा जा रहा है...", startAction: "परामर्श शुरू करें", startingAction: "शुरू हो रहा है...", completeAction: "परामर्श पूरा करें", completingAction: "पूरा हो रहा है...", confirmCompleteTitle: "ओपीडी परामर्श पूरा करें?", confirmCompleteMessage: "पूरा करने पर मुलाक़ात के बदलाव अंतिम होंगे, जुड़ी अपॉइंटमेंट/टोकन पूरी होगी और ओपीडी बिलिंग अनुरोध भेजा जाएगा।", confirmButton: "पूरा करने की पुष्टि करें", selectPrompt: "मरीज़ का संदर्भ देखने और परामर्श दर्ज करने के लिए अपनी निर्धारित सूची से मुलाक़ात चुनें।", completedImmutableNote: "यह मुलाक़ात पूरी हो चुकी है; परिचालन नोट अंतिम और केवल-पढ़ने योग्य हैं।", totalWorklistKpi: "निर्धारित सूची", listedActiveKpi: "मसौदा / जारी (पृष्ठ)", listedDoneKpi: "पूरे (पृष्ठ)", openOrdersBtn: "प्रिस्क्रिप्शन खोलें", allStatuses: "सभी स्थितियाँ", draftOpt: "मसौदा", inProgressOpt: "जारी", completedOpt: "पूरा", allVisitTypes: "सभी प्रकार", newVisitOpt: "नया परामर्श", followUpOpt: "फ़ॉलो-अप", urgentOpt: "अत्यावश्यक", colEncounter: "मुलाक़ात", colPatient: "मरीज़", colToken: "कतार टोकन", colService: "सेवा विवरण", colStatus: "स्थिति", colAction: "कार्रवाई", vitalsHeading: "नर्सिंग महत्वपूर्ण संकेत और हस्तांतरण", vitalsLoading: "पूरे किए गए नर्सिंग संकेत लोड हो रहे हैं...", vitalsEmptyTitle: "नर्सिंग हस्तांतरण पूरा नहीं हुआ", vitalsEmptyDesc: "नर्सिंग आकलन और हस्तांतरण पूरा होने पर संकेत और टिप्पणियाँ यहाँ दिखाई देंगी।", unavailable: "उपलब्ध नहीं", tempLabel: "तापमान", pulseLabel: "नाड़ी", respLabel: "श्वसन दर", bpLabel: "रक्तचाप", spo2Label: "ऑक्सीजन स्तर", weightLabel: "वज़न", heightLabel: "लंबाई", painLabel: "दर्द अंक", observationsLabel: "नर्सिंग टिप्पणियाँ", escalationWarning: "चिकित्सकीय समीक्षा के लिए चिह्नित", escalationNoteLabel: "एस्केलेशन टिप्पणी", handoffConfirmedLabel: "हस्तांतरण की पुष्टि हुई", handoffPendingLabel: "हस्तांतरण लंबित", handoffNoteLabel: "हस्तांतरण टिप्पणी", recordedByLabel: "दर्ज किया", completedByLabel: "पूरा किया", recordedAtLabel: "दर्ज समय", completedAtLabel: "पूरा होने का समय", upcomingAppointmentsTitle: "आगामी अपॉइंटमेंट", upcomingAppointmentsDescription: "आपके लिए निर्धारित पुष्ट अपॉइंटमेंट यहाँ हैं। चेक-इन की प्रतीक्षा कर रहे मरीज़ यहीं दिखेंगे; चेक-इन के बाद वे नीचे परामर्श सूची में आएँगे।", appointmentsLoading: "आगामी अपॉइंटमेंट लोड हो रहे हैं...", appointmentsEmptyTitle: "कोई आगामी अपॉइंटमेंट नहीं", appointmentsEmptyDescription: "चेक-इन तक आपके लिए निर्धारित पुष्ट भविष्य की अपॉइंटमेंट यहाँ दिखाई देंगी।", appointmentPatient: "मरीज़", appointmentWhen: "तारीख और समय", appointmentDepartment: "विभाग", appointmentStatus: "स्थिति", awaitingCheckIn: "पुष्ट · चेक-इन लंबित", appointmentRefresh: "अपॉइंटमेंट रीफ़्रेश करें", consultationSections: "परामर्श अनुभाग", sectionOverview: "मरीज़ का अवलोकन", sectionClinical: "चिकित्सकीय दस्तावेज़", sectionPrescriptions: "प्रिस्क्रिप्शन", sectionHistory: "चिकित्सकीय इतिहास और पिछले PDF", sectionActions: "जाँच और अन्य कार्रवाइयाँ", sectionReview: "समीक्षा और पूरा करें", appointmentDetails: "अपॉइंटमेंट और कतार विवरण", appointmentIdLabel: "अपॉइंटमेंट", appointmentDateLabel: "अपॉइंटमेंट का समय", appointmentStatusLabel: "अपॉइंटमेंट स्थिति", queueTokenLabel: "कतार टोकन", previousVisits: "पिछली मुलाक़ातें और PDF खोलें", clinicalDocHeading: "मुलाक़ात के नोट", reviewHeading: "मुलाक़ात की समीक्षा", reviewDescription: "परामर्श पूरा करने से पहले मरीज़, मुलाक़ात और प्रक्रिया की स्थिति की पुष्टि करें।", summaryPdfTitle: "परामर्श सारांश", summaryPdfDescription: "स्वीकृत ओपीडी सेवा निजी परामर्श सारांश PDF बनाती है और पहुँच को ऑडिट रिकॉर्ड में दर्ज करती है।", summaryPdfButton: "परामर्श सारांश PDF डाउनलोड करें", summaryPdfLoading: "PDF तैयार हो रही है...", summaryPdfError: "परामर्श सारांश PDF प्राप्त नहीं हो सकी।", sectionDraftNotice: "अनुभाग बदलने पर पैनल खुले रहते हैं। बिना सहेजे नोट या प्रिस्क्रिप्शन बदलाव अपने आप सहेजे नहीं जाते; Save बटन का उपयोग करें।", walkInAppointment: "कोई जुड़ी अपॉइंटमेंट नहीं (वॉक-इन)",
  },
  ur: {
    heading: "ڈاکٹر او پی ڈی مشاورت کا ورک اسپیس", subtitle: "اپنے لیے مختص مشاورت دیکھیں، دورے کے نوٹس اپ ڈیٹ کریں، اور منظور شدہ آغاز/اختتام کا عمل مکمل کریں۔",
    worklistTitle: "آپ کے لیے مختص مشاورت کی فہرست", activeMode: "فعال فہرست", historyMode: "تمام دورے", statusFilter: "حالت", visitTypeFilter: "دورے کی قسم", searchPlaceholder: "UHID، مریض یا دورہ نمبر تلاش کریں", refresh: "تازہ کریں", loadingList: "مختص او پی ڈی مشاورت لوڈ ہو رہی ہیں...", loadingDetail: "دورے کی تفصیل لوڈ ہو رہی ہے...", emptyTitle: "کوئی مختص مشاورت نہیں", emptyDesc: "آپ کے لیے مختص چیک اِن یا واک اِن دورے یہاں دکھائی دیں گے۔", selectAction: "مشاورت کھولیں", detailTitle: "منتخب مشاورت کی تفصیل", patientBanner: "مریض اور دورے کی شناخت", reasonLabel: "دورے کی وجہ / بنیادی شکایت", followUpLabel: "طبی فالو اَپ ہدایات", saveNotes: "نوٹس محفوظ کریں", savingNotes: "محفوظ ہو رہے ہیں...", startAction: "مشاورت شروع کریں", startingAction: "شروع ہو رہی ہے...", completeAction: "مشاورت مکمل کریں", completingAction: "مکمل ہو رہی ہے...", confirmCompleteTitle: "او پی ڈی مشاورت مکمل کریں؟", confirmCompleteMessage: "مکمل کرنے سے دورے کی ترامیم حتمی ہوں گی، منسلک اپائنٹمنٹ/ٹوکن مکمل ہوگا اور او پی ڈی بلنگ کی درخواست بھیجی جائے گی۔", confirmButton: "مکمل کرنے کی تصدیق کریں", selectPrompt: "مریض کی معلومات دیکھنے اور مشاورت درج کرنے کے لیے اپنی مختص فہرست سے ایک دورہ منتخب کریں۔", completedImmutableNote: "یہ دورہ مکمل ہو چکا ہے؛ عملی نوٹس حتمی اور صرف پڑھنے کے لیے ہیں۔", totalWorklistKpi: "مختص فہرست", listedActiveKpi: "مسودہ / جاری (صفحہ)", listedDoneKpi: "مکمل (صفحہ)", openOrdersBtn: "نسخے کھولیں", allStatuses: "تمام حالتیں", draftOpt: "مسودہ", inProgressOpt: "جاری", completedOpt: "مکمل", allVisitTypes: "تمام اقسام", newVisitOpt: "نئی مشاورت", followUpOpt: "فالو اَپ", urgentOpt: "فوری", colEncounter: "دورہ", colPatient: "مریض", colToken: "قطار ٹوکن", colService: "سروس کی تفصیل", colStatus: "حالت", colAction: "عمل", vitalsHeading: "نرسنگ اہم علامات اور حوالگی", vitalsLoading: "مکمل نرسنگ علامات لوڈ ہو رہی ہیں...", vitalsEmptyTitle: "نرسنگ حوالگی مکمل نہیں", vitalsEmptyDesc: "نرسنگ جائزہ اور حوالگی مکمل ہونے پر علامات اور مشاہدات یہاں دکھائے جائیں گے۔", unavailable: "دستیاب نہیں", tempLabel: "درجہ حرارت", pulseLabel: "نبض", respLabel: "سانس کی رفتار", bpLabel: "بلڈ پریشر", spo2Label: "آکسیجن کی سطح", weightLabel: "وزن", heightLabel: "قد", painLabel: "درد کا اسکور", observationsLabel: "نرسنگ مشاہدات", escalationWarning: "طبی جائزے کے لیے نشان زد", escalationNoteLabel: "ایسکلیشن نوٹ", handoffConfirmedLabel: "حوالگی کی تصدیق ہو گئی", handoffPendingLabel: "حوالگی زیرِ التوا", handoffNoteLabel: "حوالگی کا نوٹ", recordedByLabel: "درج کیا", completedByLabel: "مکمل کیا", recordedAtLabel: "درج کرنے کا وقت", completedAtLabel: "مکمل ہونے کا وقت", upcomingAppointmentsTitle: "آئندہ اپائنٹمنٹس", upcomingAppointmentsDescription: "آپ کے لیے مختص تصدیق شدہ اپائنٹمنٹس یہاں ہیں۔ چیک اِن کے منتظر مریض یہیں دکھیں گے؛ چیک اِن کے بعد وہ نیچے مشاورت کی فہرست میں آئیں گے۔", appointmentsLoading: "آئندہ اپائنٹمنٹس لوڈ ہو رہی ہیں...", appointmentsEmptyTitle: "کوئی آئندہ اپائنٹمنٹ نہیں", appointmentsEmptyDescription: "چیک اِن تک آپ کے لیے مختص تصدیق شدہ مستقبل کی اپائنٹمنٹس یہاں دکھائی دیں گی۔", appointmentPatient: "مریض", appointmentWhen: "تاریخ اور وقت", appointmentDepartment: "شعبہ", appointmentStatus: "حالت", awaitingCheckIn: "تصدیق شدہ · چیک اِن زیرِ التوا", appointmentRefresh: "اپائنٹمنٹس تازہ کریں", consultationSections: "مشاورت کے حصے", sectionOverview: "مریض کا جائزہ", sectionClinical: "طبی دستاویزات", sectionPrescriptions: "نسخے", sectionHistory: "طبی تاریخ اور سابقہ PDF", sectionActions: "ٹیسٹ اور دیگر اقدامات", sectionReview: "جائزہ اور تکمیل", appointmentDetails: "اپائنٹمنٹ اور قطار کی تفصیل", appointmentIdLabel: "اپائنٹمنٹ", appointmentDateLabel: "اپائنٹمنٹ کا وقت", appointmentStatusLabel: "اپائنٹمنٹ کی حالت", queueTokenLabel: "قطار ٹوکن", previousVisits: "پچھلے دورے اور PDF کھولیں", clinicalDocHeading: "دورے کے نوٹس", reviewHeading: "دورے کا جائزہ", reviewDescription: "مشاورت مکمل کرنے سے پہلے مریض، دورے اور عمل کی حالت کی تصدیق کریں۔", summaryPdfTitle: "مشاورت کا خلاصہ", summaryPdfDescription: "منظور شدہ او پی ڈی سروس نجی مشاورت کا خلاصہ PDF بناتی ہے اور رسائی کو آڈٹ میں درج کرتی ہے۔", summaryPdfButton: "مشاورت کا خلاصہ PDF ڈاؤن لوڈ کریں", summaryPdfLoading: "PDF تیار ہو رہی ہے...", summaryPdfError: "مشاورت کا خلاصہ PDF حاصل نہیں ہو سکی۔", sectionDraftNotice: "حصے بدلنے پر پینل کھلے رہتے ہیں۔ غیر محفوظ نوٹس یا نسخے کی ترامیم خود محفوظ نہیں ہوتیں؛ موجودہ Save بٹن استعمال کریں۔", walkInAppointment: "کوئی منسلک اپائنٹمنٹ نہیں (واک اِن)",
  },
};

function extractErr(err: unknown, language: DashboardLanguage): string {
  if (err && typeof err === "object" && "error" in err) {
    const apiErr = err as ApiErrorEnvelope;
    return apiErr.error?.message || "OPD request failed.";
  }
  return language === "hi"
    ? "NextCare OPD सेवा से संपर्क नहीं हो सका।"
    : language === "ur"
      ? "NextCare OPD سروس سے رابطہ نہیں ہو سکا۔"
      : language === "te"
        ? "NextCare OPD APIని చేరుకోలేకపోయాం."
        : "Unable to reach NextCare OPD API.";
}

function savePrivatePdf(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = "noreferrer";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

type ConsultationSection = "overview" | "clinical" | "prescriptions" | "history" | "actions" | "review";

function encounterTone(
  status: OpdEncounterStatus,
): "ok" | "warn" | "error" | "neutral" {
  switch (status) {
    case "completed":
      return "ok";
    case "in_progress":
      return "warn";
    default:
      return "neutral";
  }
}

function displayEncounterStatus(status: OpdEncounterStatus, language: DashboardLanguage): string {
  const labels: Record<DashboardLanguage, Record<OpdEncounterStatus, string>> = {
    en: { draft: "Draft", in_progress: "In progress", completed: "Completed" },
    te: { draft: "డ్రాఫ్ట్", in_progress: "కొనసాగుతోంది", completed: "పూర్తయింది" },
    hi: { draft: "मसौदा", in_progress: "जारी", completed: "पूरा" },
    ur: { draft: "مسودہ", in_progress: "جاری", completed: "مکمل" },
  };
  return labels[language][status];
}

function snapshotTone(
  snapStatus: OpdEncounterItem["consultation_service_snapshot_status"],
): "ok" | "warn" | "neutral" {
  if (snapStatus === "captured") return "ok";
  if (snapStatus === "unconfigured") return "warn";
  return "neutral";
}

export function DoctorWorkspace({
  language = "en",
  defaultMode = "worklist",
  portal,
  roleCode,
  onOpenOrders,
  consultationId,
  onOpenConsultation,
}: {
  language?: DashboardLanguage;
  defaultMode?: "worklist" | "all";
  portal?: V4PortalMeta;
  roleCode?: string;
  onOpenOrders?: () => void;
  consultationId?: string;
  onOpenConsultation?: (encounterId: string) => void;
}) {
  const selectedUiLanguage = usePreferences().lang;
  const activeLanguage = (selectedUiLanguage === 2 ? "hi" : selectedUiLanguage === 3 ? "ur" : selectedUiLanguage === 1 ? "te" : language) as DashboardLanguage;
  const t = LABELS[activeLanguage];
  const moduleDirection = activeLanguage === "ur" ? "rtl" : "ltr";
  const legacyLanguage: PreferredLanguage = activeLanguage === "te" ? "te" : "en";
  const activeLanguageRef = useRef(activeLanguage);
  activeLanguageRef.current = activeLanguage;
  const identityLabels = activeLanguage === "hi"
    ? { patient: "मरीज़", clinician: "चिकित्सक और विभाग", encounter: "मुलाक़ात और सेवा", fallbackService: "डिफ़ॉल्ट सेवा कॉन्फ़िगर नहीं है", appointment: "अपॉइंटमेंट" }
    : activeLanguage === "ur"
      ? { patient: "مریض", clinician: "معالج اور شعبہ", encounter: "دورہ اور سروس", fallbackService: "ڈیفالٹ سروس ترتیب نہیں دی گئی", appointment: "اپائنٹمنٹ" }
      : activeLanguage === "te"
        ? { patient: "రోగి", clinician: "వైద్యుడు మరియు విభాగం", encounter: "ఎన్కౌంటర్ మరియు సేవ", fallbackService: "డిఫాల్ట్ సేవ కాన్ఫిగర్ చేయబడలేదు", appointment: "అపాయింట్‌మెంట్" }
        : { patient: "Patient", clinician: "Clinician & Department", encounter: "Encounter & service", fallbackService: "Default service unconfigured", appointment: "Appointment" };
  const dateLocale = activeLanguage === "te" ? "te-IN" : activeLanguage === "hi" ? "hi-IN" : activeLanguage === "ur" ? "ur-IN" : "en-IN";
  const isConsultationOnly = Boolean(consultationId);

  const [listMode, setListMode] = useState<"worklist" | "all">(defaultMode);
  const [statusFilter, setStatusFilter] = useState<OpdEncounterStatus | "">("");
  const [visitTypeFilter, setVisitTypeFilter] = useState<OpdVisitType | "">("");
  const [searchTerm, setSearchTerm] = useState("");

  const [encounters, setEncounters] = useState<OpdEncounterItem[]>([]);
  const [upcomingAppointments, setUpcomingAppointments] = useState<AppointmentItem[]>([]);
  const [loadingAppointments, setLoadingAppointments] = useState(true);
  const [appointmentsError, setAppointmentsError] = useState<string | null>(null);
  const [totalCount, setTotalCount] = useState(0);
  const [selectedId, setSelectedId] = useState<string | null>(consultationId ?? null);
  const [selectedEncounter, setSelectedEncounter] =
    useState<OpdEncounterItem | null>(null);

  const [reasonDraft, setReasonDraft] = useState("");
  const [followUpDraft, setFollowUpDraft] = useState("");
  const [wsConnected, setWsConnected] = useState(false);

  const [loadingList, setLoadingList] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [savingNotes, setSavingNotes] = useState(false);
  const [transitioning, setTransitioning] = useState(false);
  const [confirmCompleteOpen, setConfirmCompleteOpen] = useState(false);
  const [consultationSection, setConsultationSection] = useState<ConsultationSection>("overview");
  const [downloadingSummary, setDownloadingSummary] = useState(false);
  const [summaryPdfError, setSummaryPdfError] = useState("");
  const [historyRefreshKey, setHistoryRefreshKey] = useState(0);
  const [nursingAssessments, setNursingAssessments] = useState<NursingAssessment[]>([]);
  const [loadingVitals, setLoadingVitals] = useState(false);
  const [vitalsError, setVitalsError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const selectedIdRef = useRef<string | null>(null);
  const detailReqSeqRef = useRef(0);
  const nursingReqSeqRef = useRef(0);
  selectedIdRef.current = selectedId;

  const consultationSections: Array<{ id: ConsultationSection; label: string }> = [
    { id: "overview", label: t.sectionOverview },
    { id: "clinical", label: t.sectionClinical },
    { id: "prescriptions", label: t.sectionPrescriptions },
    { id: "history", label: t.sectionHistory },
    { id: "actions", label: t.sectionActions },
    { id: "review", label: t.sectionReview },
  ];

  const loadWorklist = useCallback(async () => {
    setLoadingList(true);
    setError(null);
    try {
      const fetcher =
        listMode === "worklist" ? listOpdWorklistApi : listOpdEncountersApi;
      const res = await fetcher({
        status: statusFilter || undefined,
        visit_type: visitTypeFilter || undefined,
        search: searchTerm.trim() || undefined,
        page_size: 50,
      });
      setEncounters(res.items);
      setTotalCount(res.totalCount);
    } catch (err) {
      setError(extractErr(err, activeLanguageRef.current));
    } finally {
      setLoadingList(false);
    }
  }, [listMode, statusFilter, visitTypeFilter, searchTerm]);

  const loadUpcomingAppointments = useCallback(async () => {
    setLoadingAppointments(true);
    setAppointmentsError(null);
    try {
      const res = await listAppointmentsApi({
        status: "confirmed",
        ordering: "start_at",
        page_size: 100,
      });
      const now = Date.now();
      setUpcomingAppointments(
        res.items.filter(
          (item) => item.status === "confirmed" && new Date(item.start_at).getTime() >= now,
        ),
      );
    } catch (err) {
      setAppointmentsError(extractErr(err, activeLanguageRef.current));
    } finally {
      setLoadingAppointments(false);
    }
  }, []);

  const loadDetail = useCallback(async (encounterId: string) => {
    const reqSeq = ++detailReqSeqRef.current;
    setLoadingDetail(true);
    setError(null);
    try {
      const res = await getOpdEncounterDetailApi(encounterId);
      if (detailReqSeqRef.current !== reqSeq || selectedIdRef.current !== encounterId) {
        return;
      }
      setSelectedEncounter(res.data);
      setReasonDraft(res.data.reason || "");
      setFollowUpDraft(res.data.follow_up || "");
    } catch (err) {
      if (detailReqSeqRef.current !== reqSeq || selectedIdRef.current !== encounterId) {
        return;
      }
      setError(extractErr(err, activeLanguageRef.current));
    } finally {
      if (detailReqSeqRef.current === reqSeq && selectedIdRef.current === encounterId) {
        setLoadingDetail(false);
      }
    }
  }, []);

  const loadNursingVitals = useCallback(async (encounterId: string) => {
    const reqSeq = ++nursingReqSeqRef.current;
    setLoadingVitals(true);
    setVitalsError(null);
    try {
      const res = await listNursingAssessmentsApi({ encounter_id: encounterId });
      if (nursingReqSeqRef.current !== reqSeq || selectedIdRef.current !== encounterId) {
        return;
      }
      setNursingAssessments(
        res.items.filter((item) => item.encounter_id === encounterId),
      );
    } catch (err) {
      if (nursingReqSeqRef.current !== reqSeq || selectedIdRef.current !== encounterId) {
        return;
      }
      setVitalsError(extractNursingApiError(err));
    } finally {
      if (nursingReqSeqRef.current === reqSeq && selectedIdRef.current === encounterId) {
        setLoadingVitals(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadWorklist();
  }, [loadWorklist]);

  useEffect(() => {
    if (!isConsultationOnly) void loadUpcomingAppointments();
  }, [isConsultationOnly, loadUpcomingAppointments]);

  useEffect(() => {
    if (isConsultationOnly || defaultMode !== "worklist" || portal?.slug !== "doctor") return;
    const timer = window.setInterval(() => void loadUpcomingAppointments(), 30_000);
    return () => window.clearInterval(timer);
  }, [defaultMode, isConsultationOnly, loadUpcomingAppointments, portal?.slug]);

  useEffect(() => {
    if (consultationId) setSelectedId(consultationId);
  }, [consultationId]);

  useEffect(() => {
    setNursingAssessments([]);
    setVitalsError(null);
    if (selectedId) {
      void loadDetail(selectedId);
      void loadNursingVitals(selectedId);
    } else {
      setSelectedEncounter(null);
    }
  }, [selectedId, loadDetail, loadNursingVitals]);

  // Scoped doctor WebSocket invalidation listener -> authoritative REST resync
  useEffect(() => {
    if (typeof WebSocket === "undefined") return;
    let socket: WebSocket | null = null;
    try {
      socket = new WebSocket(buildWebSocketUrl("/workspace/doctor/"));
    } catch {
      return;
    }
    socket.onopen = () => {
      setWsConnected(true);
      void loadWorklist();
      void loadUpcomingAppointments();
    };
    socket.onmessage = (event) => {
      try {
        const msg = JSON.parse(String(event.data)) as RealtimeEnvelope;
        if (
          msg.event_type?.startsWith("queue.token.") ||
          msg.event_type === "appointment.status_changed"
        ) {
          void loadWorklist();
          void loadUpcomingAppointments();
          if (selectedId) {
            void loadDetail(selectedId);
          }
        } else if (msg.event_type?.startsWith("appointment.")) {
          void loadUpcomingAppointments();
        } else if (msg.event_type === "nursing.assessment.completed") {
          if (selectedId) {
            void loadNursingVitals(selectedId);
            setHistoryRefreshKey((k) => k + 1);
          }
        }
      } catch {
        // Ignore malformed non-JSON messages
      }
    };
    socket.onclose = () => {
      setWsConnected(false);
    };
    return () => {
      socket?.close();
    };
  }, [loadWorklist, loadUpcomingAppointments, loadDetail, loadNursingVitals, selectedId]);

  const handleSaveNotes = async (e: FormEvent) => {
    e.preventDefault();
    if (!selectedEncounter) return;
    setError(null);
    setNotice(null);
    setSavingNotes(true);
    try {
      const res = await updateOpdEncounterApi(selectedEncounter.id, {
        reason: reasonDraft,
        follow_up: followUpDraft,
      });
      setSelectedEncounter(res.data);
      setReasonDraft(res.data.reason || "");
      setFollowUpDraft(res.data.follow_up || "");
      setNotice(`Notes saved for ${res.data.encounter_number}.`);
      setHistoryRefreshKey((k) => k + 1);
      await loadWorklist();
    } catch (err) {
      setError(extractErr(err, activeLanguageRef.current));
    } finally {
      setSavingNotes(false);
    }
  };

  const handleStart = async () => {
    if (!selectedEncounter) return;
    setError(null);
    setNotice(null);
    setTransitioning(true);
    try {
      const res = await startOpdEncounterApi(selectedEncounter.id);
      setSelectedEncounter(res.data);
      setNotice(`Consultation ${res.data.encounter_number} started.`);
      setHistoryRefreshKey((k) => k + 1);
      await loadWorklist();
    } catch (err) {
      setError(extractErr(err, activeLanguage));
    } finally {
      setTransitioning(false);
    }
  };

  const handleCompleteConfirmed = async () => {
    if (!selectedEncounter) return;
    setConfirmCompleteOpen(false);
    setError(null);
    setNotice(null);
    setTransitioning(true);
    try {
      const res = await completeOpdEncounterApi(selectedEncounter.id);
      setSelectedEncounter(res.data);
      setNotice(
        `Consultation ${res.data.encounter_number} completed and billing outbox queued.`,
      );
      setHistoryRefreshKey((k) => k + 1);
      await loadWorklist();
    } catch (err) {
      setError(extractErr(err, activeLanguage));
    } finally {
      setTransitioning(false);
    }
  };

  const handleDownloadSummary = async () => {
    if (!selectedEncounter) return;
    setDownloadingSummary(true);
    setSummaryPdfError("");
    try {
      const blob = await downloadOpdConsultationSummaryApi(selectedEncounter.id);
      savePrivatePdf(blob, `${selectedEncounter.encounter_number}-summary.pdf`);
    } catch {
      setSummaryPdfError(t.summaryPdfError);
    } finally {
      setDownloadingSummary(false);
    }
  };

  const activeInPageCount = encounters.filter((e) => e.status === "draft" || e.status === "in_progress").length;
  const doneInPageCount = encounters.filter((e) => e.status === "completed").length;

  return (
    <div className="space-y-6" lang={activeLanguage} dir={moduleDirection}>
      {!isConsultationOnly && defaultMode === "worklist" && portal && (
        <>
          <section
            className="v4-hero flex flex-wrap items-center justify-between gap-6 overflow-hidden rounded-3xl p-6 text-white"
            style={{ "--nc-accent": portal.accent } as CSSProperties}
          >
            <div>
              <small className="text-xs font-semibold uppercase tracking-wider text-[#b7f2ee]">
                {getCoreText(activeLanguage, "heroEyebrow")}
              </small>
              <h2 className="mt-1 text-2xl font-bold">
                {getPortalDisplayName(portal.slug, portal.name, activeLanguage)}
              </h2>
              <p className="mt-1 text-sm text-[#e1f6f6]">
                {getPortalDisplayTagline(portal.slug, portal.tagline, activeLanguage)}
              </p>
              {onOpenOrders && (
                <div className="mt-4">
                  <Button type="button" onClick={onOpenOrders}>
                    {t.openOrdersBtn}
                  </Button>
                </div>
              )}
            </div>
            <PortalArt portal={portal} />
          </section>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <Card className="space-y-1">
              <p className="text-xs uppercase tracking-wide text-muted">{t.totalWorklistKpi}</p>
              <p className="text-2xl font-bold text-ink">{totalCount}</p>
            </Card>
            <Card className="space-y-1">
              <p className="text-xs uppercase tracking-wide text-muted">{t.listedActiveKpi}</p>
              <p className="text-2xl font-bold text-ink">{activeInPageCount}</p>
            </Card>
            <Card className="space-y-1">
              <p className="text-xs uppercase tracking-wide text-muted">{t.listedDoneKpi}</p>
              <p className="text-2xl font-bold text-ink">{doneInPageCount}</p>
            </Card>
          </div>
        </>
      )}

      <Card className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Stethoscope className="h-5 w-5 text-primary" aria-hidden="true" />
            <h2 className="text-lg font-bold text-ink">{t.heading}</h2>
          </div>
          <div className="flex items-center gap-3">
            {portal?.slug === "doctor" && roleCode === "R-03" && !isConsultationOnly && (
              <Button type="button" variant="secondary" onClick={() => { window.location.href = "/portal/doctor/emergency-access"; }}>
                {activeLanguage === "hi" ? "आपातकालीन पहुँच" : activeLanguage === "ur" ? "ہنگامی رسائی" : activeLanguage === "te" ? "అత్యవసర యాక్సెస్" : "Emergency Access"}
              </Button>
            )}
            <StatusBadge label="Sync" tone={wsConnected ? "ok" : "neutral"} />
          </div>
        </div>
        <p className="text-sm text-muted">{t.subtitle}</p>
      </Card>

      {!isConsultationOnly && defaultMode === "worklist" && portal?.slug === "doctor" && (
        <Card className="space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-lg font-bold text-ink">{t.upcomingAppointmentsTitle}</h2>
              <p className="mt-1 max-w-3xl text-sm text-muted">{t.upcomingAppointmentsDescription}</p>
            </div>
            <Button
              type="button"
              variant="secondary"
              onClick={() => void loadUpcomingAppointments()}
              disabled={loadingAppointments}
            >
              <RefreshCw className="mr-1.5 h-4 w-4" aria-hidden="true" />
              {t.appointmentRefresh}
            </Button>
          </div>
          {appointmentsError ? (
            <ErrorState message={appointmentsError} onRetry={() => void loadUpcomingAppointments()} />
          ) : loadingAppointments ? (
            <LoadingState message={t.appointmentsLoading} />
          ) : upcomingAppointments.length === 0 ? (
            <EmptyState title={t.appointmentsEmptyTitle} description={t.appointmentsEmptyDescription} />
          ) : (
            <div className="grid gap-3 lg:grid-cols-2">
              {upcomingAppointments.map((appointment) => (
                <article key={appointment.id} className="rounded-xl border border-line bg-canvas p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <p className="text-xs font-mono text-muted">{appointment.appointment_number}</p>
                    </div>
                    <StatusBadge label={t.awaitingCheckIn} tone="neutral" />
                  </div>
                  <dl className="mt-3 grid gap-2 text-sm sm:grid-cols-2">
                    <div>
                      <dt className="text-xs text-muted">{t.appointmentPatient}</dt>
                      <dd className="font-medium text-ink">
                        {appointment.patient_name} <span className="font-normal text-muted">· {appointment.uhid}</span>
                      </dd>
                    </div>
                    <div>
                      <dt className="text-xs text-muted">{t.appointmentWhen}</dt>
                      <dd className="font-medium text-ink">
                        {new Date(appointment.start_at).toLocaleString(
                          dateLocale,
                          { dateStyle: "medium", timeStyle: "short" },
                        )}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-xs text-muted">{t.appointmentDepartment}</dt>
                      <dd className="font-medium text-ink">{appointment.department_name}</dd>
                    </div>
                    <div>
                      <dt className="text-xs text-muted">{t.appointmentStatus}</dt>
                      <dd className="font-medium capitalize text-ink">{appointment.status.replace(/_/g, " ")}</dd>
                    </div>
                  </dl>
                </article>
              ))}
            </div>
          )}
        </Card>
      )}

      {error && <ErrorState message={error} onRetry={() => void loadWorklist()} />}

      {notice && (
        <Card
          role="status"
          className="flex items-center gap-2 border-emerald-300 bg-emerald-50 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span className="text-sm font-medium">{notice}</span>
        </Card>
      )}

      {!isConsultationOnly && <Card className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-base font-semibold text-ink">
            {t.worklistTitle} ({totalCount})
          </h3>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant={listMode === "worklist" ? "default" : "secondary"}
              onClick={() => setListMode("worklist")}
            >
              {t.activeMode}
            </Button>
            <Button
              type="button"
              variant={listMode === "all" ? "default" : "secondary"}
              onClick={() => setListMode("all")}
            >
              {t.historyMode}
            </Button>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <input
            type="search"
            aria-label={t.searchPlaceholder}
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            placeholder={t.searchPlaceholder}
            className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
          />

          <select
            aria-label={t.statusFilter}
            value={statusFilter}
            onChange={(e) =>
              setStatusFilter(e.target.value as OpdEncounterStatus | "")
            }
            className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink [color-scheme:light] dark:[color-scheme:dark]"
          >
            <option value="" className="bg-canvas text-ink">{t.allStatuses}</option>
            <option value="draft" className="bg-canvas text-ink">{t.draftOpt}</option>
            <option value="in_progress" className="bg-canvas text-ink">{t.inProgressOpt}</option>
            <option value="completed" className="bg-canvas text-ink">{t.completedOpt}</option>
          </select>

          <select
            aria-label={t.visitTypeFilter}
            value={visitTypeFilter}
            onChange={(e) =>
              setVisitTypeFilter(e.target.value as OpdVisitType | "")
            }
            className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink [color-scheme:light] dark:[color-scheme:dark]"
          >
            <option value="" className="bg-canvas text-ink">{t.allVisitTypes}</option>
            <option value="new" className="bg-canvas text-ink">{t.newVisitOpt}</option>
            <option value="follow_up" className="bg-canvas text-ink">{t.followUpOpt}</option>
            <option value="urgent" className="bg-canvas text-ink">{t.urgentOpt}</option>
          </select>

          <Button
            type="button"
            variant="secondary"
            onClick={() => {
              void loadWorklist();
              void loadUpcomingAppointments();
              if (selectedId) {
                void loadNursingVitals(selectedId);
                setHistoryRefreshKey((k) => k + 1);
              }
            }}
          >
            <RefreshCw className="mr-1.5 h-4 w-4" aria-hidden="true" />
            {t.refresh}
          </Button>
        </div>

        {loadingList ? (
          <LoadingState message={t.loadingList} />
        ) : encounters.length === 0 ? (
          <EmptyState title={t.emptyTitle} description={t.emptyDesc} />
        ) : (
          <DataTable
            rows={encounters}
            rowKey={(row) => row.id}
            columns={[
              {
                key: "encounter",
                header: t.colEncounter,
                render: (r) => (
                  <div>
                    <div className="font-mono font-semibold text-ink">
                      {r.encounter_number}
                    </div>
                    <div className="text-xs text-muted">
                      {r.visit_type} • {r.department_code}
                    </div>
                  </div>
                ),
              },
              {
                key: "patient",
                header: t.colPatient,
                render: (r) => (
                  <div>
                    <div className="font-medium text-ink">{r.patient_name}</div>
                    <div className="text-xs text-muted">{r.uhid}</div>
                  </div>
                ),
              },
              {
                key: "token",
                header: t.colToken,
                render: (r) =>
                  r.queue_token_number ? (
                    <span className="font-mono text-xs text-ink">
                      {r.queue_token_number} ({r.queue_token_status})
                    </span>
                  ) : (
                    <span className="text-xs text-muted">—</span>
                  ),
              },
              {
                key: "service",
                header: t.colService,
                render: (r) => (
                  <div className="flex flex-col gap-1">
                    <span className="font-mono text-xs text-ink">
                      {r.consultation_service_code || "—"}
                    </span>
                    <StatusBadge
                      label={r.consultation_service_snapshot_status}
                      tone={snapshotTone(r.consultation_service_snapshot_status)}
                    />
                  </div>
                ),
              },
              {
                key: "status",
                header: t.colStatus,
                render: (r) => (
                  <StatusBadge label={displayEncounterStatus(r.status, activeLanguage)} tone={encounterTone(r.status)} />
                ),
              },
              {
                key: "action",
                header: t.colAction,
                render: (r) => (
                  <Button
                    type="button"
                    variant={selectedId === r.id ? "default" : "secondary"}
                    onClick={() => onOpenConsultation ? onOpenConsultation(r.id) : setSelectedId(r.id)}
                  >
                    {t.selectAction}
                  </Button>
                ),
              },
            ]}
          />
        )}
      </Card>}

      {!selectedId ? (
        <Card>
          <p className="text-sm text-muted">{t.selectPrompt}</p>
        </Card>
      ) : loadingDetail ? (
        <LoadingState message={t.loadingDetail} />
      ) : selectedEncounter ? (
        <div className="space-y-4">
          <Card className="space-y-3">
            <div>
              <h3 className="text-base font-semibold text-ink">{t.consultationSections}</h3>
              <p className="mt-1 text-xs text-muted">{t.sectionDraftNotice}</p>
            </div>
            <nav aria-label={t.consultationSections} className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
              {consultationSections.map((section) => (
                <Button
                  key={section.id}
                  id={`opd-consultation-tab-${section.id}`}
                  type="button"
                  variant={consultationSection === section.id ? "default" : "secondary"}
                  aria-pressed={consultationSection === section.id}
                  aria-controls={`opd-consultation-panel-${section.id}`}
                  onClick={() => setConsultationSection(section.id)}
                  className="justify-start"
                >
                  {section.label}
                </Button>
              ))}
            </nav>
          </Card>

          <section
            id="opd-consultation-panel-overview"
            aria-labelledby="opd-consultation-tab-overview"
            hidden={consultationSection !== "overview"}
            className="space-y-4"
          >
          <Card className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <UserCheck className="h-4 w-4 text-primary" aria-hidden="true" />
                <h3 className="text-base font-semibold text-ink">
                  {t.detailTitle} — {selectedEncounter.encounter_number}
                </h3>
              </div>
              <StatusBadge
                label={displayEncounterStatus(selectedEncounter.status, activeLanguage)}
                tone={encounterTone(selectedEncounter.status)}
              />
            </div>

            <div
              aria-label={t.patientBanner}
              className="grid grid-cols-1 gap-3 rounded-xl border border-line bg-canvas p-4 text-sm sm:grid-cols-2 lg:grid-cols-3"
            >
              <div>
                <div className="text-xs text-muted">{identityLabels.patient}</div>
                <div className="font-semibold text-ink">
                  {selectedEncounter.patient_name}
                </div>
                <div className="font-mono text-xs text-muted">
                  {selectedEncounter.uhid}
                </div>
              </div>
              <div>
                <div className="text-xs text-muted">{identityLabels.clinician}</div>
                <div className="font-medium text-ink">
                  {selectedEncounter.doctor_name || "—"}
                </div>
                <div className="text-xs text-muted">
                  {selectedEncounter.department_name} ({selectedEncounter.visit_type})
                </div>
              </div>
              <div>
                <div className="text-xs text-muted">{identityLabels.encounter}</div>
                <div className="font-medium text-ink">
                  {selectedEncounter.encounter_number}
                </div>
                <div className="text-xs text-muted">
                  {selectedEncounter.consultation_service_name || identityLabels.fallbackService}
                </div>
              </div>
              <div>
                <div className="text-xs text-muted">{t.appointmentDetails}</div>
                <div className="font-mono text-xs text-ink">
                  {selectedEncounter.appointment_id || t.walkInAppointment}
                </div>
                {selectedEncounter.appointment_start_at && (
                  <div className="text-xs text-muted">
                    {new Date(selectedEncounter.appointment_start_at).toLocaleString(dateLocale)}
                  </div>
                )}
                {selectedEncounter.appointment_status && (
                  <div className="text-xs text-muted">{selectedEncounter.appointment_status}</div>
                )}
                {selectedEncounter.queue_token_number && (
                  <div className="mt-1 font-mono text-xs text-ink">
                    {t.queueTokenLabel}: {selectedEncounter.queue_token_number} · {selectedEncounter.queue_token_status}
                  </div>
                )}
              </div>
            </div>
            <DoctorPatientAllergyAlerts patientId={selectedEncounter.patient_id} language={activeLanguage} />
            <Button type="button" variant="secondary" onClick={() => setConsultationSection("history")}>
              {t.previousVisits}
            </Button>
          </Card>
          </section>

          <section
            id="opd-consultation-panel-clinical"
            aria-labelledby="opd-consultation-tab-clinical"
            hidden={consultationSection !== "clinical"}
            className="space-y-4"
          >
          <Card className="space-y-4">
            <div>
              <h3 className="text-base font-semibold text-ink">{t.clinicalDocHeading}</h3>
              <p className="mt-1 text-xs text-muted">{selectedEncounter.encounter_number} · {selectedEncounter.patient_name}</p>
            </div>

            <form
              onSubmit={(e) => void handleSaveNotes(e)}
              className="space-y-4"
            >
              <FormField id="opd-reason" label={t.reasonLabel}>
                <input
                  id="opd-reason"
                  type="text"
                  maxLength={300}
                  disabled={selectedEncounter.status === "completed"}
                  value={reasonDraft}
                  onChange={(e) => setReasonDraft(e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink disabled:opacity-60"
                />
              </FormField>

              <FormField id="opd-follow-up" label={t.followUpLabel}>
                <textarea
                  id="opd-follow-up"
                  rows={4}
                  maxLength={4000}
                  disabled={selectedEncounter.status === "completed"}
                  value={followUpDraft}
                  onChange={(e) => setFollowUpDraft(e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink disabled:opacity-60"
                />
              </FormField>

              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-2">
                  {selectedEncounter.status !== "completed" && (
                    <Button
                      type="submit"
                      variant="secondary"
                      disabled={savingNotes || transitioning}
                    >
                      <Save className="mr-1.5 h-4 w-4" aria-hidden="true" />
                      {savingNotes ? t.savingNotes : t.saveNotes}
                    </Button>
                  )}
                </div>

              </div>
            </form>
          </Card>

          <div dir="ltr"><EmrClinicalPanel
            encounter={selectedEncounter}
            refreshTrigger={historyRefreshKey}
            onClinicalUpdated={() => setHistoryRefreshKey((k) => k + 1)}
            language={legacyLanguage}
          /></div>
          </section>

          <section
            id="opd-consultation-panel-overview-vitals"
            aria-labelledby="opd-consultation-tab-overview"
            hidden={consultationSection !== "overview"}
            className="space-y-4"
          >
          <Card className="space-y-4" aria-label={t.vitalsHeading}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Activity className="h-4 w-4 text-primary" aria-hidden="true" />
                <h4 className="text-base font-semibold text-ink">
                  {t.vitalsHeading}
                </h4>
              </div>
              <StatusBadge label="FR-NUR • Read-only" tone="neutral" />
            </div>

            {loadingVitals ? (
              <LoadingState message={t.vitalsLoading} />
            ) : vitalsError ? (
              <ErrorState
                message={vitalsError}
                onRetry={() => void loadNursingVitals(selectedEncounter.id)}
              />
            ) : (() => {
              const encounterVitals = nursingAssessments.filter(
                (item) => item.encounter_id === selectedEncounter.id,
              );
              if (encounterVitals.length === 0) {
                return (
                  <EmptyState
                    title={t.vitalsEmptyTitle}
                    description={t.vitalsEmptyDesc}
                  />
                );
              }
              return (
                <div className="space-y-4">
                  {encounterVitals.map((assmt) => {
                    const hasBp =
                      assmt.systolic_bp_mmhg !== null ||
                      assmt.diastolic_bp_mmhg !== null;
                    const bpDisplay = hasBp
                      ? `${assmt.systolic_bp_mmhg ?? t.unavailable}/${assmt.diastolic_bp_mmhg ?? t.unavailable} mmHg`
                      : t.unavailable;
                    const vitalMetrics = [
                      {
                        key: "temp",
                        label: t.tempLabel,
                        value:
                          assmt.temperature_c !== null &&
                          assmt.temperature_c !== ""
                            ? `${assmt.temperature_c} °C`
                            : t.unavailable,
                      },
                      {
                        key: "pulse",
                        label: t.pulseLabel,
                        value:
                          assmt.pulse_bpm !== null
                            ? `${assmt.pulse_bpm} bpm`
                            : t.unavailable,
                      },
                      {
                        key: "resp",
                        label: t.respLabel,
                        value:
                          assmt.respiratory_rate !== null
                            ? `${assmt.respiratory_rate} /min`
                            : t.unavailable,
                      },
                      {
                        key: "bp",
                        label: t.bpLabel,
                        value: bpDisplay,
                      },
                      {
                        key: "spo2",
                        label: t.spo2Label,
                        value:
                          assmt.spo2_percent !== null &&
                          assmt.spo2_percent !== ""
                            ? `${assmt.spo2_percent}%`
                            : t.unavailable,
                      },
                      {
                        key: "weight",
                        label: t.weightLabel,
                        value:
                          assmt.weight_kg !== null && assmt.weight_kg !== ""
                            ? `${assmt.weight_kg} kg`
                            : t.unavailable,
                      },
                      {
                        key: "height",
                        label: t.heightLabel,
                        value:
                          assmt.height_cm !== null && assmt.height_cm !== ""
                            ? `${assmt.height_cm} cm`
                            : t.unavailable,
                      },
                      {
                        key: "pain",
                        label: t.painLabel,
                        value:
                          assmt.pain_score !== null
                            ? `${assmt.pain_score}/10`
                            : t.unavailable,
                      },
                    ];

                    return (
                      <div
                        key={assmt.id}
                        className="space-y-3 rounded-xl border border-line bg-canvas p-4 text-sm"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-mono font-semibold text-ink">
                              {assmt.assessment_number}
                            </span>
                            <StatusBadge
                              label={assmt.status}
                              tone={assmt.status === "completed" ? "ok" : "warn"}
                            />
                            <StatusBadge
                              label={
                                assmt.handoff_confirmed
                                  ? t.handoffConfirmedLabel
                                  : t.handoffPendingLabel
                              }
                              tone={assmt.handoff_confirmed ? "ok" : "neutral"}
                            />
                          </div>
                        </div>

                        {assmt.escalation_flag ? (
                          <div
                            role="alert"
                            className="flex flex-wrap items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-ink"
                          >
                            <AlertTriangle
                              className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400"
                              aria-hidden="true"
                            />
                            <div>
                              <div className="font-semibold">
                                {t.escalationWarning}
                              </div>
                              <div>
                                {t.escalationNoteLabel}:{" "}
                                {assmt.escalation_note.trim() || t.unavailable}
                              </div>
                            </div>
                          </div>
                        ) : null}

                        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                          {vitalMetrics.map((metric) => (
                            <div
                              key={metric.key}
                              className="rounded-lg border border-line bg-surface px-3 py-2"
                            >
                              <div className="text-xs text-muted">
                                {metric.label}
                              </div>
                              <div className="mt-0.5 font-mono text-sm font-semibold text-ink">
                                {metric.value}
                              </div>
                            </div>
                          ))}
                        </div>

                        <div className="grid grid-cols-1 gap-2 text-xs sm:grid-cols-2">
                          <div>
                            <span className="font-medium text-muted">
                              {t.observationsLabel}:{" "}
                            </span>
                            <span className="text-ink">
                              {assmt.observations.trim() || t.unavailable}
                            </span>
                          </div>
                          <div>
                            <span className="font-medium text-muted">
                              {t.handoffNoteLabel}:{" "}
                            </span>
                            <span className="text-ink">
                              {assmt.handoff_note.trim() || t.unavailable}
                            </span>
                          </div>
                        </div>

                        <div className="grid grid-cols-1 gap-2 border-t border-line pt-2 text-xs text-muted sm:grid-cols-2 lg:grid-cols-4">
                          <div>
                            <span className="font-medium">{t.recordedByLabel}: </span>
                            <span className="text-ink">
                              {assmt.recorded_by_name || t.unavailable}
                            </span>
                          </div>
                          <div>
                            <span className="font-medium">{t.recordedAtLabel}: </span>
                            <span className="text-ink">
                              {assmt.recorded_at
                                ? new Date(assmt.recorded_at).toLocaleString(dateLocale)
                                : t.unavailable}
                            </span>
                          </div>
                          <div>
                            <span className="font-medium">{t.completedByLabel}: </span>
                            <span className="text-ink">
                              {assmt.completed_by_name || t.unavailable}
                            </span>
                          </div>
                          <div>
                            <span className="font-medium">{t.completedAtLabel}: </span>
                            <span className="text-ink">
                              {assmt.completed_at
                                ? new Date(assmt.completed_at).toLocaleString(dateLocale)
                                : t.unavailable}
                            </span>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              );
            })()}
          </Card>
          </section>

          <section
            id="opd-consultation-panel-prescriptions"
            aria-labelledby="opd-consultation-tab-prescriptions"
            hidden={consultationSection !== "prescriptions"}
            className="space-y-4"
          >
            <div dir="ltr"><ConsultationPrescriptionSection key={selectedEncounter.id} encounter={selectedEncounter} language={legacyLanguage} /></div>
          </section>

          <section
            id="opd-consultation-panel-history"
            aria-labelledby="opd-consultation-tab-history"
            hidden={consultationSection !== "history"}
            className="space-y-4"
          >
          <div dir="ltr"><EncounterHistoryPanel
            patientId={selectedEncounter.patient_id}
            activeEncounterId={selectedEncounter.id}
            refreshTrigger={historyRefreshKey}
            language={legacyLanguage}
          /></div>
          <DoctorPatientHistoryPanel
            patientId={selectedEncounter.patient_id}
            activeEncounterId={selectedEncounter.id}
            refreshTrigger={historyRefreshKey}
            language={activeLanguage}
          />
          </section>

          <section
            id="opd-consultation-panel-actions"
            aria-labelledby="opd-consultation-tab-actions"
            hidden={consultationSection !== "actions"}
            className="space-y-4"
          >
          <div dir="ltr"><BloodRequests key={selectedEncounter.id} encounterId={selectedEncounter.id}
            language={language} canSubmit={selectedEncounter.status === "in_progress"} />
          <DoctorRadiologyOrderPanel patientId={selectedEncounter.patient_id} encounterId={selectedEncounter.id} disabled={selectedEncounter.status === "completed"} /></div>
          <DoctorOpdActionsPanel
            key={`actions-${selectedEncounter.id}`}
            encounter={selectedEncounter}
            language={activeLanguage}
            showSummaryAction={false}
            onUpdated={() => {
              void loadDetail(selectedEncounter.id);
              setHistoryRefreshKey((key) => key + 1);
            }}
          />
          </section>

          <section
            id="opd-consultation-panel-review"
            aria-labelledby="opd-consultation-tab-review"
            hidden={consultationSection !== "review"}
          >
            <Card className="space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h3 className="text-lg font-semibold text-ink">{t.reviewHeading}</h3>
                  <p className="mt-1 text-sm text-muted">{t.reviewDescription}</p>
                </div>
                <StatusBadge label={displayEncounterStatus(selectedEncounter.status, activeLanguage)} tone={encounterTone(selectedEncounter.status)} />
              </div>
              <dl className="grid gap-3 rounded-xl border border-line bg-canvas p-4 text-sm sm:grid-cols-2 lg:grid-cols-3">
                <div><dt className="text-xs text-muted">{identityLabels.patient}</dt><dd className="font-medium text-ink">{selectedEncounter.patient_name} · {selectedEncounter.uhid}</dd></div>
                <div><dt className="text-xs text-muted">{t.colEncounter}</dt><dd className="font-mono text-ink">{selectedEncounter.encounter_number}</dd></div>
                <div><dt className="text-xs text-muted">{identityLabels.appointment}</dt><dd className="font-mono text-ink">{selectedEncounter.appointment_id || t.walkInAppointment}</dd></div>
              </dl>
              {selectedEncounter.status === "completed" ? (
                <p className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-muted">{t.completedImmutableNote}</p>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {selectedEncounter.status === "draft" && (
                    <Button type="button" disabled={transitioning || savingNotes} onClick={() => void handleStart()}>
                      <Play className="mr-1.5 h-4 w-4" aria-hidden="true" />
                      {transitioning ? t.startingAction : t.startAction}
                    </Button>
                  )}
                  {selectedEncounter.status === "in_progress" && (
                    <Button type="button" disabled={transitioning || savingNotes} onClick={() => setConfirmCompleteOpen(true)}>
                      <CheckCircle2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
                      {transitioning ? t.completingAction : t.completeAction}
                    </Button>
                  )}
                </div>
              )}
              <div className="space-y-3 border-t border-line pt-4">
                <div>
                  <h4 className="font-semibold text-ink">{t.summaryPdfTitle}</h4>
                  <p className="mt-1 text-sm text-muted">{t.summaryPdfDescription}</p>
                </div>
                {summaryPdfError && <ErrorState message={summaryPdfError} />}
                <Button type="button" variant="secondary" onClick={() => void handleDownloadSummary()} disabled={downloadingSummary}>
                  <Download className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  {downloadingSummary ? t.summaryPdfLoading : t.summaryPdfButton}
                </Button>
              </div>
            </Card>
          </section>
        </div>
      ) : null}

      <ConfirmDialog
        open={confirmCompleteOpen}
        title={t.confirmCompleteTitle}
        message={t.confirmCompleteMessage}
        confirmLabel={t.confirmButton}
        onConfirm={() => void handleCompleteConfirmed()}
        onCancel={() => setConfirmCompleteOpen(false)}
      />
    </div>
  );
}
