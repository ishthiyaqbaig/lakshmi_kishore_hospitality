import {
  Calendar,
  Clock,
  Download,
  FileText,
  Heart,
  LifeBuoy,
  MapPin,
  Pill,
  Receipt,
  RefreshCw,
  User as UserIcon,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import { Link } from "react-router-dom";

import { CurrencyDisplay, FormField } from "@/components/shared/FormControls";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { extractApiErrorMessage } from "@/features/administration/api";
import type { V4PortalMeta } from "@/features/iam/portals";
import { triggerBlobDownload } from "@/features/payments/paymentUtils";
import {
  getTabDisplayLabel,
  useI18n,
  type DashboardLanguage,
} from "@/lib/i18n/translations";
import { PatientPortalDependencyPanel } from "./PatientPortalDependencyPanel";
import {
  PatientPortalClinicalSections,
  type PatientPortalClinicalSection,
} from "./PatientPortalClinicalSections";

import {
  cancelPatientPortalAppointment,
  createPatientAppointmentIdempotencyKey,
  downloadPatientInvoicePdf,
  downloadPatientLabReportPdf,
  downloadPatientRadiologyReportPdf,
  downloadPatientPaymentPdf,
  downloadPatientPrescriptionPdf,
  getPatientPortalAvailability,
  getPatientPortalMe,
  getPatientPortalOverview,
  listPatientPortalAppointments,
  listPatientPortalDoctors,
  listPatientPortalInvoices,
  listPatientPortalLabReports,
  listPatientPortalRadiologyReports,
  listPatientPortalPayments,
  listPatientPortalPrescriptions,
  listPatientPortalQueueStatus,
  requestPatientPortalAppointment,
  type PatientPortalAppointment,
  type PatientPortalAvailabilitySlot,
  type PatientPortalDoctorOption,
  type PatientPortalInvoice,
  type PatientPortalLabReport,
  type PatientPortalRadiologyReport,
  type PatientPortalOverview,
  type PatientPortalPayment,
  type PatientPortalPrescription,
  type PatientPortalQueueToken,
  type PatientPortalContextSelection,
  type PatientPortalProfile,
} from "./patientPortalApi";

const TEXT = {
  en: {
    eyebrow: "MY HEALTH SERVICES",
    welcomePrefix: "Welcome,",
    uhidLabel: "UHID",
    heroDesc:
      "Review your upcoming appointments, waiting queue status, verified prescriptions, and billing receipts.",
    refresh: "Refresh",
    loading: "Loading your health records...",
    loadErrorTitle: "Unable to load patient records",
    patientProfileNotLinked:
      "Your authenticated account is not linked to an active, identity-verified patient record. Portal records are unavailable. Contact Reception to complete the hospital-approved identity and account-ownership verification process. A UHID or phone number alone is not proof.",
    kpiAppointments: "Upcoming Appointments",
    kpiQueue: "Active Queue Tokens",
    kpiPrescriptions: "Finalized Prescriptions",
    kpiOutstanding: "Outstanding Balance",
    quickNavTitle: "Quick Access",
    openAppointments: "Appointments",
    openQueue: "Queue Status",
    openPrescriptions: "Prescriptions",
    openBills: "Bills & Receipts",
    openHealthProgress: "Health Progress",
    openInsurance: "Insurance Information",
    openReception: "Contact Reception",
    contactChannelsNote:
      "Verified Reception phone and email are not configured in this preview. Use the demo request form below.",
    callReception: "Call Reception",
    emailReception: "Email Reception",
    nextAppointmentTitle: "Next Scheduled Appointment",
    activeTokenTitle: "Today's Queue Token",
    noUpcomingAppointment: "No upcoming confirmed appointments found.",
    noActiveToken: "No active queue token issued for today.",
    profileTitle: "My Profile & Health Identifier",
    editContact: "Edit mobile and address",
    saveContact: "Save demo changes",
    cancelEdit: "Cancel",
    demoEditNote: "These edits are saved only in this preview session.",
    nameField: "Full Name",
    dobAgeField: "Date of Birth / Age",
    sexField: "Gender",
    bloodField: "Blood Group",
    phoneField: "Registered Mobile",
    emailField: "Email",
    addressField: "Address",
    languageField: "Preferred Language",
    registeredAtField: "Registered On (IST)",
    appointmentsTitle: "My Appointments",
    appointmentsEmpty: "No appointments are recorded on your profile yet.",
    requestHeading: "Request an Appointment",
    requestNotice:
      "Submitted appointment requests remain pending until reviewed and approved by hospital Reception.",
    requestDoctor: "Doctor & Department",
    requestDate: "Preferred Date (IST)",
    requestVisitType: "Visit Type",
    requestSlots: "Available IST Slots",
    requestRemarks: "Symptoms / Reason (optional)",
    submitRequestBtn: "Submit Appointment Request",
    submittingRequestBtn: "Submitting...",
    cancelSelfBtn: "Cancel",
    cancelReasonPrompt: "Reason for cancelling appointment",
    confirmCancelSelfBtn: "Confirm Cancel",
    queueTitle: "My Queue Status",
    queueEmpty: "No queue tokens have been issued on your profile.",
    prescriptionsTitle: "My Finalized Prescriptions",
    prescriptionsEmpty: "No finalized prescriptions are available yet.",
    nonFormularyBadge: "Non-Formulary",
    nfReasonPrefix: "Reason",
    downloadPdf: "Download PDF",
    downloading: "Preparing PDF...",
    invoicesTitle: "My Finalized Invoices",
    invoicesEmpty: "No finalized invoices are recorded on your profile.",
    paymentsTitle: "My Payments & Receipts",
    paymentsEmpty: "No completed payments or receipts are recorded yet.",
    downloadInvoicePdf: "Invoice PDF",
    downloadReceiptPdf: "Receipt PDF",
    helpTitle: "Hospital Help & Support",
    helpHospital: "Lakshmi Kishore Super Speciality Hospital",
    helpLocation: "Andhra Pradesh, India",
    helpGuidance:
      "For new appointment bookings, profile corrections, diagnostic inquiries, or in-person payment assistance, please visit the hospital Reception or Billing desk.",
    helpPortalNote:
      "Only your finalized prescriptions, finalized invoices, and completed payment receipts are displayed here for safety and accuracy.",
    publicSiteLink: "Visit Public Hospital Website",
    unavailableNoticeTitle: "Services Handled at Hospital Counters",
    unavailableNoticeBody:
      "Online payments and inpatient records are handled through hospital counters until enabled for online access. Appointment booking requests and released laboratory and radiology reports are available in your portal.",
    notRecorded: "Not recorded",
  },
  te: {
    eyebrow: "నా ఆరోగ్య సేవలు",
    welcomePrefix: "స్వాగతం,",
    uhidLabel: "UHID",
    heroDesc:
      "మీ రాబోయే అపాయింట్‌మెంట్లు, క్యూ స్థితి, ఖరారు చేసిన ప్రిస్క్రిప్షన్లు మరియు బిల్లు రసీదులను ఇక్కడ చూడవచ్చు.",
    refresh: "రిఫ్రెష్",
    loading: "మీ ఆరోగ్య వివరాలు లోడ్ అవుతున్నాయి...",
    loadErrorTitle: "వివరాలు లోడ్ చేయడంలో సమస్య ఏర్పడింది",
    patientProfileNotLinked:
      "మీ ఖాతా చెల్లుబాటు అయ్యే, గుర్తింపు ధృవీకరించిన రోగి రికార్డుతో అనుసంధానించబడలేదు. పోర్టల్ రికార్డులు అందుబాటులో లేవు. ఆసుపత్రి ఆమోదించిన గుర్తింపు మరియు ఖాతా యాజమాన్య ధృవీకరణ కోసం రిసెప్షన్‌ను సంప్రదించండి. UHID లేదా ఫోన్ నంబర్ ఒక్కటే గుర్తింపు రుజువు కాదు.",
    kpiAppointments: "రాబోయే అపాయింట్‌మెంట్లు",
    kpiQueue: "యాక్టివ్ క్యూ టోకెన్లు",
    kpiPrescriptions: "ఖరారు ప్రిస్క్రిప్షన్లు",
    kpiOutstanding: "చెల్లించాల్సిన బకాయి",
    quickNavTitle: "త్వరిత ప్రవేశం",
    openAppointments: "అపాయింట్‌మెంట్లు",
    openQueue: "క్యూ స్థితి",
    openPrescriptions: "ప్రిస్క్రిప్షన్లు",
    openBills: "బిల్లులు & రసీదులు",
    openHealthProgress: "ఆరోగ్య పురోగతి",
    openInsurance: "బీమా సమాచారం",
    openReception: "రిసెప్షన్‌ను సంప్రదించండి",
    contactChannelsNote:
      "ఈ ప్రివ్యూలో ధృవీకరించిన రిసెప్షన్ ఫోన్, ఇమెయిల్ ఏర్పాటు చేయలేదు. క్రింది డెమో ఫారమ్ ఉపయోగించండి.",
    callReception: "రిసెప్షన్‌కు కాల్ చేయండి",
    emailReception: "రిసెప్షన్‌కు ఇమెయిల్ చేయండి",
    nextAppointmentTitle: "తదుపరి అపాయింట్‌మెంట్",
    activeTokenTitle: "నేటి క్యూ టోకెన్",
    noUpcomingAppointment: "రాబోయే అపాయింట్‌మెంట్లు లేవు.",
    noActiveToken: "నేటి కోసం యాక్టివ్ క్యూ టోకెన్ లేదు.",
    profileTitle: "నా వివరాలు & ఆరోగ్య గుర్తింపు (UHID)",
    editContact: "మొబైల్, చిరునామా సవరించండి",
    saveContact: "డెమో మార్పులు సేవ్ చేయండి",
    cancelEdit: "రద్దు చేయండి",
    demoEditNote: "ఈ మార్పులు ఈ ప్రివ్యూ సెషన్‌లో మాత్రమే ఉంటాయి.",
    nameField: "పూర్తి పేరు",
    dobAgeField: "పుట్టిన తేదీ / వయస్సు",
    sexField: "లింగం",
    bloodField: "బ్లడ్ గ్రూప్",
    phoneField: "నమోదైన ఫోన్",
    emailField: "ఇమెయిల్",
    addressField: "చిరునామా",
    languageField: "భాష",
    registeredAtField: "నమోదైన తేదీ (IST)",
    appointmentsTitle: "నా అపాయింట్‌మెంట్లు",
    appointmentsEmpty: "మీ ప్రొఫైల్‌లో అపాయింట్‌మెంట్లు నమోదు కాలేదు.",
    requestHeading: "కొత్త అపాయింట్‌మెంట్ అభ్యర్థన",
    requestNotice: "మీరు పంపిన అపాయింట్‌మెంట్ అభ్యర్థన రిసెప్షన్ ఆమోదించే వరకు పెండింగ్‌లో ఉంటుంది.",
    requestDoctor: "వైద్యుడు & విభాగం",
    requestDate: "తేదీ (IST)",
    requestVisitType: "సందర్శన రకం",
    requestSlots: "అందుబాటులో ఉన్న IST సమయాలు",
    requestRemarks: "కారణం / వ్యాఖ్యలు (ఐచ్ఛికం)",
    submitRequestBtn: "అపాయింట్‌మెంట్ అభ్యర్థన పంపండి",
    submittingRequestBtn: "పంపుతోంది...",
    cancelSelfBtn: "రద్దు చేయి",
    cancelReasonPrompt: "రద్దు చేయడానికి కారణం",
    confirmCancelSelfBtn: "రద్దు నిర్ధారించండి",
    queueTitle: "నా క్యూ స్థితి",
    queueEmpty: "మీ ప్రొఫైల్‌లో క్యూ టోకెన్లు లేవు.",
    prescriptionsTitle: "నా ఖరారు ప్రిస్క్రిప్షన్లు",
    prescriptionsEmpty: "ఖరారు చేసిన ప్రిస్క్రిప్షన్లు ఇంకా అందుబాటులో లేవు.",
    nonFormularyBadge: "నాన్-ఫార్ములరీ",
    nfReasonPrefix: "కారణం",
    downloadPdf: "PDF డౌన్‌లోడ్",
    downloading: "సిద్ధమవుతోంది...",
    invoicesTitle: "నా బిల్లులు (Invoices)",
    invoicesEmpty: "ఖరారు చేసిన బిల్లులు ఇంకా లేవు.",
    paymentsTitle: "నా చెల్లింపులు & రసీదులు",
    paymentsEmpty: "పూర్తయిన చెల్లింపు రసీదులు ఇంకా లేవు.",
    downloadInvoicePdf: "బిల్లు PDF",
    downloadReceiptPdf: "రసీదు PDF",
    helpTitle: "ఆసుపత్రి సహాయం & మద్దతు",
    helpHospital: "లక్ష్మీ కిషోర్ సూపర్ స్పెషాలిటీ ఆసుపత్రి",
    helpLocation: "ఆంధ్రప్రదేశ్, భారతదేశం",
    helpGuidance:
      "కొత్త అపాయింట్‌మెంట్ బుకింగ్, వివరాల సవరణ లేదా కౌంటర్ చెల్లింపు సహాయం కోసం ఆసుపత్రి రిసెప్షన్ లేదా బిల్లింగ్ డెస్క్‌ను సంప్రదించండి.",
    helpPortalNote:
      "భద్రత మరియు ఖచ్చితత్వం కోసం ఖరారు చేసిన ప్రిస్క్రిప్షన్లు, బిల్లులు మరియు రసీదులు మాత్రమే ఇక్కడ చూపబడతాయి.",
    publicSiteLink: "ఆసుపత్రి పబ్లిక్ వెబ్‌సైట్ చూడండి",
    unavailableNoticeTitle: "ఆసుపత్రి కౌంటర్లలో అందించే సేవలు",
    unavailableNoticeBody:
      "ఆన్‌లైన్ చెల్లింపులు మరియు ఇన్‌పేషెంట్ రికార్డులు ప్రస్తుతం ఆసుపత్రి కౌంటర్ల ద్వారా నిర్వహించబడుతున్నాయి. అపాయింట్‌మెంట్ అభ్యర్థనలు మరియు విడుదలైన ల్యాబ్, రేడియాలజీ నివేదికలు పోర్టల్‌లో అందుబాటులో ఉన్నాయి.",
    notRecorded: "నమోదు కాలేదు",
  },
};

const CLINICAL_SECTIONS: PatientPortalClinicalSection[] = [
  "Clinical History",
  "Discharge Summaries",
  "Follow-up Reminders",
  "Feedback",
  "Dependents & Authorized Access",
];

const CLINICAL_SECTION_LABELS: Record<
  DashboardLanguage,
  Record<PatientPortalClinicalSection, string>
> = {
  en: {
    "Clinical History": "Clinical History",
    "Discharge Summaries": "Discharge Summaries",
    "Follow-up Reminders": "Follow-up Reminders",
    Feedback: "Feedback",
    "Dependents & Authorized Access": "Dependents & Authorized Access",
  },
  te: {
    "Clinical History": "వైద్య చరిత్ర",
    "Discharge Summaries": "డిశ్చార్జ్ సారాంశాలు",
    "Follow-up Reminders": "తదుపరి సందర్శన గుర్తింపులు",
    Feedback: "అభిప్రాయం",
    "Dependents & Authorized Access": "ఆధారితులు మరియు అధీకృత ప్రాప్తత",
  },
  hi: {
    "Clinical History": "चिकित्सकीय इतिहास",
    "Discharge Summaries": "डिस्चार्ज सारांश",
    "Follow-up Reminders": "अनुवर्ती स्मरणपत्र",
    Feedback: "प्रतिक्रिया",
    "Dependents & Authorized Access": "आश्रित और अधिकृत पहुँच",
  },
  ur: {
    "Clinical History": "طبی تاریخ",
    "Discharge Summaries": "ڈسچارج خلاصے",
    "Follow-up Reminders": "فالو اَپ یاددہانیاں",
    Feedback: "رائے",
    "Dependents & Authorized Access": "زیرِ کفالت افراد اور مجاز رسائی",
  },
};

const PATIENT_HI = {
  eyebrow: "मेरी स्वास्थ्य सेवाएँ",
  welcomePrefix: "स्वागत है,",
  heroDesc: "आगामी अपॉइंटमेंट, कतार की स्थिति, सत्यापित नुस्खे और बिल रसीदें देखें।",
  refresh: "रीफ़्रेश",
  loading: "स्वास्थ्य रिकॉर्ड लोड हो रहे हैं…",
  loadErrorTitle: "मरीज के रिकॉर्ड लोड नहीं हो सके",
  patientProfileNotLinked:
    "आपका लॉगिन खाता किसी सक्रिय और पहचान-सत्यापित रोगी रिकॉर्ड से जुड़ा नहीं है। पोर्टल रिकॉर्ड उपलब्ध नहीं हैं। अस्पताल की स्वीकृत पहचान और खाते के स्वामित्व की जाँच पूरी करने के लिए रिसेप्शन से संपर्क करें। केवल UHID या फ़ोन नंबर पहचान का प्रमाण नहीं है।",
  kpiAppointments: "आगामी अपॉइंटमेंट",
  kpiQueue: "सक्रिय कतार टोकन",
  kpiPrescriptions: "अंतिम नुस्खे",
  kpiOutstanding: "बकाया राशि",
  nextAppointmentTitle: "अगला तय अपॉइंटमेंट",
  activeTokenTitle: "आज का कतार टोकन",
  noUpcomingAppointment: "कोई आगामी पुष्ट अपॉइंटमेंट नहीं है।",
  noActiveToken: "आज के लिए सक्रिय कतार टोकन जारी नहीं हुआ।",
  openHealthProgress: "स्वास्थ्य प्रगति",
  openInsurance: "बीमा जानकारी",
  openReception: "रिसेप्शन से संपर्क",
  contactChannelsNote:
    "इस प्रीव्यू के लिए सत्यापित रिसेप्शन फोन और ईमेल उपलब्ध नहीं हैं। नीचे डेमो अनुरोध फ़ॉर्म का उपयोग करें।",
  callReception: "रिसेप्शन को कॉल करें",
  emailReception: "रिसेप्शन को ईमेल करें",
  profileTitle: "मेरी प्रोफ़ाइल और स्वास्थ्य पहचान",
  editContact: "मोबाइल और पता संपादित करें",
  saveContact: "डेमो बदलाव सहेजें",
  cancelEdit: "रद्द करें",
  demoEditNote: "ये बदलाव केवल इस प्रीव्यू सत्र में सहेजे जाते हैं।",
  nameField: "पूरा नाम",
  dobAgeField: "जन्म तिथि / आयु",
  sexField: "लिंग",
  bloodField: "रक्त समूह",
  phoneField: "पंजीकृत मोबाइल",
  emailField: "ईमेल",
  addressField: "पता",
  languageField: "पसंदीदा भाषा",
  registeredAtField: "पंजीकरण तिथि (IST)",
  notRecorded: "दर्ज नहीं",
  appointmentsTitle: "मेरे अपॉइंटमेंट",
  appointmentsEmpty: "प्रोफ़ाइल में अभी कोई अपॉइंटमेंट दर्ज नहीं है।",
  requestHeading: "अपॉइंटमेंट का अनुरोध",
  requestNotice: "अनुरोध रिसेप्शन की समीक्षा और स्वीकृति तक लंबित रहेगा।",
  requestDoctor: "डॉक्टर और विभाग",
  requestDate: "पसंदीदा तारीख (IST)",
  requestVisitType: "विज़िट का प्रकार",
  requestSlots: "उपलब्ध समय (IST)",
  requestRemarks: "लक्षण / कारण (वैकल्पिक)",
  submitRequestBtn: "अपॉइंटमेंट अनुरोध भेजें",
  submittingRequestBtn: "भेज रहे हैं…",
  cancelSelfBtn: "रद्द करें",
  cancelReasonPrompt: "रद्द करने का कारण",
  confirmCancelSelfBtn: "रद्द करना पक्का करें",
  queueTitle: "मेरी कतार स्थिति",
  queueEmpty: "आपकी प्रोफ़ाइल पर कोई कतार टोकन जारी नहीं हुआ।",
  prescriptionsTitle: "मेरे अंतिम नुस्खे",
  prescriptionsEmpty: "अभी कोई अंतिम नुस्खा उपलब्ध नहीं है।",
  nonFormularyBadge: "सूची-बाह्य दवा",
  nfReasonPrefix: "कारण",
  downloadPdf: "PDF डाउनलोड",
  downloading: "PDF तैयार हो रहा है…",
  invoicesTitle: "मेरे अंतिम बिल",
  invoicesEmpty: "कोई अंतिम बिल दर्ज नहीं है।",
  paymentsTitle: "मेरे भुगतान और रसीदें",
  paymentsEmpty: "अभी कोई पूर्ण भुगतान या रसीद दर्ज नहीं है।",
  downloadInvoicePdf: "बिल PDF",
  downloadReceiptPdf: "रसीद PDF",
  helpTitle: "अस्पताल सहायता",
  helpHospital: "लक्ष्मी किशोर सुपर स्पेशियलिटी अस्पताल",
  helpLocation: "आंध्र प्रदेश, भारत",
  helpGuidance:
    "नई बुकिंग, प्रोफ़ाइल सुधार, जांच संबंधी प्रश्न या भुगतान सहायता के लिए रिसेप्शन या बिलिंग डेस्क से संपर्क करें।",
  helpPortalNote: "यहाँ केवल अंतिम नुस्खे, बिल और पूर्ण भुगतान रसीदें दिखाई जाती हैं।",
  publicSiteLink: "अस्पताल की सार्वजनिक वेबसाइट देखें",
  unavailableNoticeTitle: "अस्पताल काउंटर पर उपलब्ध सेवाएँ",
  unavailableNoticeBody:
    "ऑनलाइन भुगतान और भर्ती रिकॉर्ड काउंटर से उपलब्ध हैं। अपॉइंटमेंट अनुरोध और जारी जांच रिपोर्ट पोर्टल में उपलब्ध हैं।",
} satisfies Partial<typeof TEXT.en>;
const PATIENT_UR = {
  eyebrow: "میری صحت کی خدمات",
  welcomePrefix: "خوش آمدید،",
  heroDesc:
    "آنے والی اپائنٹمنٹس، قطار کی حالت، تصدیق شدہ نسخے اور بل رسیدیں دیکھیں۔",
  refresh: "ریفریش",
  loading: "صحت کے ریکارڈ لوڈ ہو رہے ہیں…",
  loadErrorTitle: "مریض کا ریکارڈ لوڈ نہیں ہو سکا",
  patientProfileNotLinked:
    "آپ کا لاگ اِن اکاؤنٹ کسی فعال اور شناخت کی تصدیق شدہ مریض ریکارڈ سے منسلک نہیں ہے۔ پورٹل ریکارڈ دستیاب نہیں ہیں۔ ہسپتال کے منظور شدہ شناخت اور اکاؤنٹ کی ملکیت کی تصدیق کے لیے ریسپشن سے رابطہ کریں۔ صرف UHID یا فون نمبر شناخت کا ثبوت نہیں ہے۔",
  kpiAppointments: "آنے والی اپائنٹمنٹس",
  kpiQueue: "فعال قطار ٹوکن",
  kpiPrescriptions: "حتمی نسخے",
  kpiOutstanding: "بقایا رقم",
  nextAppointmentTitle: "اگلی طے شدہ اپائنٹمنٹ",
  activeTokenTitle: "آج کا قطار ٹوکن",
  noUpcomingAppointment: "کوئی آنے والی تصدیق شدہ اپائنٹمنٹ نہیں۔",
  noActiveToken: "آج کے لیے فعال قطار ٹوکن جاری نہیں ہوا۔",
  openHealthProgress: "صحت کی پیش رفت",
  openInsurance: "انشورنس کی معلومات",
  openReception: "ریسیپشن سے رابطہ",
  contactChannelsNote:
    "اس پیش نظارہ کے لیے تصدیق شدہ ریسیپشن فون اور ای میل موجود نہیں۔ نیچے ڈیمو درخواست فارم استعمال کریں۔",
  callReception: "ریسیپشن کو کال کریں",
  emailReception: "ریسیپشن کو ای میل کریں",
  profileTitle: "میری پروفائل اور صحت شناخت",
  editContact: "موبائل اور پتہ ترمیم کریں",
  saveContact: "ڈیمو تبدیلیاں محفوظ کریں",
  cancelEdit: "منسوخ کریں",
  demoEditNote: "یہ تبدیلیاں صرف اسی پیش نظارہ سیشن میں محفوظ ہوتی ہیں۔",
  nameField: "پورا نام",
  dobAgeField: "تاریخ پیدائش / عمر",
  sexField: "جنس",
  bloodField: "بلڈ گروپ",
  phoneField: "رجسٹرڈ موبائل",
  emailField: "ای میل",
  addressField: "پتہ",
  languageField: "پسندیدہ زبان",
  registeredAtField: "رجسٹریشن کی تاریخ (IST)",
  notRecorded: "درج نہیں",
  appointmentsTitle: "میری اپائنٹمنٹس",
  appointmentsEmpty: "پروفائل پر ابھی کوئی اپائنٹمنٹ درج نہیں۔",
  requestHeading: "اپائنٹمنٹ کی درخواست",
  requestNotice: "درخواست ریسیپشن کی منظوری تک زیرِ التوا رہے گی۔",
  requestDoctor: "ڈاکٹر اور شعبہ",
  requestDate: "پسندیدہ تاریخ (IST)",
  requestVisitType: "ملاقات کی قسم",
  requestSlots: "دستیاب اوقات (IST)",
  requestRemarks: "علامات / وجہ (اختیاری)",
  submitRequestBtn: "اپائنٹمنٹ درخواست بھیجیں",
  submittingRequestBtn: "بھیجا جا رہا ہے…",
  cancelSelfBtn: "منسوخ کریں",
  cancelReasonPrompt: "منسوخی کی وجہ",
  confirmCancelSelfBtn: "منسوخی کی تصدیق",
  queueTitle: "میری قطار کی حالت",
  queueEmpty: "آپ کی پروفائل پر کوئی قطار ٹوکن جاری نہیں ہوا۔",
  prescriptionsTitle: "میرے حتمی نسخے",
  prescriptionsEmpty: "ابھی کوئی حتمی نسخہ دستیاب نہیں۔",
  nonFormularyBadge: "غیر فہرستی",
  nfReasonPrefix: "وجہ",
  downloadPdf: "PDF ڈاؤن لوڈ",
  downloading: "PDF تیار ہو رہا ہے…",
  invoicesTitle: "میرے حتمی بل",
  invoicesEmpty: "کوئی حتمی بل درج نہیں۔",
  paymentsTitle: "میری ادائیگیاں اور رسیدیں",
  paymentsEmpty: "ابھی کوئی مکمل ادائیگی یا رسید درج نہیں۔",
  downloadInvoicePdf: "بل PDF",
  downloadReceiptPdf: "رسید PDF",
  helpTitle: "ہسپتال مدد اور معاونت",
  helpHospital: "لکشمی کشور سپر اسپیشلٹی ہسپتال",
  helpLocation: "آندھرا پردیش، بھارت",
  helpGuidance:
    "نئی بکنگ، پروفائل کی درستگی، تشخیصی سوالات یا ادائیگی کی مدد کے لیے ریسیپشن یا بلنگ ڈیسک سے رابطہ کریں۔",
  helpPortalNote:
    "یہاں صرف حتمی نسخے، بل اور مکمل ادائیگی کی رسیدیں دکھائی جاتی ہیں۔",
  publicSiteLink: "ہسپتال کی عوامی ویب سائٹ دیکھیں",
  unavailableNoticeTitle: "ہسپتال کاؤنٹر پر دستیاب خدمات",
  unavailableNoticeBody:
    "آن لائن ادائیگیاں اور داخلے کے ریکارڈ کاؤنٹر پر دستیاب ہیں۔ اپائنٹمنٹ درخواستیں اور جاری شدہ رپورٹیں پورٹل میں ہیں۔",
} satisfies Partial<typeof TEXT.en>;

function todayIstIso(): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

function statusTone(status: string): "ok" | "warn" | "error" {
  const s = status.toLowerCase();
  if (
    [
      "finalized",
      "paid",
      "completed",
      "confirmed",
      "verified",
      "checked_in",
    ].includes(s)
  ) {
    return "ok";
  }
  if (["cancelled", "rejected", "no_show", "failed"].includes(s)) {
    return "error";
  }
  return "warn";
}

export function PatientPortalWorkspace({
  portal,
  activeTab,
  language,
  onNavigateTab,
}: {
  portal: V4PortalMeta;
  activeTab: string;
  language?: DashboardLanguage;
  onNavigateTab?: (tab: string) => void;
}) {
  const { language: ctxLang } = useI18n();
  const lang: DashboardLanguage = language ?? (ctxLang === "te" ? "te" : "en");
  const t = {
    ...TEXT[lang === "te" ? "te" : "en"],
    ...(lang === "hi" ? PATIENT_HI : lang === "ur" ? PATIENT_UR : {}),
  };
  const [clinicalSection, setClinicalSection] =
    useState<PatientPortalClinicalSection | null>(null);
  const [patientContext, setPatientContext] =
    useState<PatientPortalContextSelection | null>(null);
  useEffect(() => setClinicalSection(null), [activeTab]);
  const selectedTab = clinicalSection ?? activeTab;
  const [editingContact, setEditingContact] = useState(false);
  const [phoneDraft, setPhoneDraft] = useState("");
  const [addressDraft, setAddressDraft] = useState("");
  const [phoneOverride, setPhoneOverride] = useState<string | null>(null);
  const [addressOverride, setAddressOverride] = useState<string | null>(null);
  const [contactSaved, setContactSaved] = useState(false);

  const [overview, setOverview] = useState<PatientPortalOverview | null>(null);
  const [dependentProfile, setDependentProfile] =
    useState<PatientPortalProfile | null>(null);
  const [appointments, setAppointments] = useState<
    PatientPortalAppointment[] | null
  >(null);
  const [queueTokens, setQueueTokens] = useState<
    PatientPortalQueueToken[] | null
  >(null);
  const [prescriptions, setPrescriptions] = useState<
    PatientPortalPrescription[] | null
  >(null);
  const [labReports, setLabReports] = useState<PatientPortalLabReport[] | null>(
    null,
  );
  const [radiologyReports, setRadiologyReports] = useState<
    PatientPortalRadiologyReport[] | null
  >(null);
  const [prescriptionPage, setPrescriptionPage] = useState(1);
  const [prescriptionCount, setPrescriptionCount] = useState(0);
  const [prescriptionLoading, setPrescriptionLoading] = useState(false);
  const [invoices, setInvoices] = useState<PatientPortalInvoice[] | null>(null);
  const [payments, setPayments] = useState<PatientPortalPayment[] | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);

  const [doctorOptions, setDoctorOptions] = useState<
    PatientPortalDoctorOption[]
  >([]);
  const [reqDoctorId, setReqDoctorId] = useState("");
  const [reqDateIst, setReqDateIst] = useState(todayIstIso);
  const [reqVisitType, setReqVisitType] = useState<"new" | "follow_up">("new");
  const [reqSlots, setReqSlots] = useState<PatientPortalAvailabilitySlot[]>([]);
  const [reqStartAt, setReqStartAt] = useState("");
  const [reqEndAt, setReqEndAt] = useState("");
  const [reqRemarks, setReqRemarks] = useState("");
  const [submittingReq, setSubmittingReq] = useState(false);

  const [cancelApptTarget, setCancelApptTarget] =
    useState<PatientPortalAppointment | null>(null);
  const [cancelApptReason, setCancelApptReason] = useState("");
  const [submittingSelfCancel, setSubmittingSelfCancel] = useState(false);
  const reqIdempRef = useRef<{ fp: string; key: string } | null>(null);
  const cancelIdempRef = useRef<{ fp: string; key: string } | null>(null);
  const currentPatientContextRef = useRef<string | null>(null);
  const contextLoadGenerationRef = useRef(0);

  const selectPatientContext = useCallback(
    (selection: PatientPortalContextSelection) => {
      if ((patientContext?.patientId ?? null) === selection.patientId) return;
      currentPatientContextRef.current = selection.patientId;
      contextLoadGenerationRef.current += 1;
      setPatientContext(selection.patientId ? selection : null);
      setOverview(null);
      setDependentProfile(null);
      setAppointments(null);
      setQueueTokens(null);
      setPrescriptions(null);
      setLabReports(null);
      setRadiologyReports(null);
      setInvoices(null);
      setPayments(null);
      setPrescriptionPage(1);
      setPrescriptionCount(0);
      setDoctorOptions([]);
      setReqDoctorId("");
      setReqSlots([]);
      setReqStartAt("");
      setReqEndAt("");
      setReqRemarks("");
      setCancelApptTarget(null);
      setCancelApptReason("");
      setActionNotice(null);
      setError(null);
      setEditingContact(false);
      setPhoneDraft("");
      setAddressDraft("");
      setPhoneOverride(null);
      setAddressOverride(null);
      setContactSaved(false);
      setDownloadingId(null);
      setLoading(true);
      reqIdempRef.current = null;
      cancelIdempRef.current = null;
    },
    [patientContext],
  );

  useEffect(() => {
    if (!patientContext?.validUntil) return;
    const delay = Date.parse(patientContext.validUntil) - Date.now();
    if (delay <= 0) {
      selectPatientContext({
        patientId: null,
        scopeClinical: true,
        scopeAppointments: true,
        scopeBilling: true,
      });
      return;
    }
    const timer = window.setTimeout(
      () => {
        if (Date.parse(patientContext.validUntil ?? "") <= Date.now()) {
          selectPatientContext({
            patientId: null,
            scopeClinical: true,
            scopeAppointments: true,
            scopeBilling: true,
          });
        } else {
          setPatientContext((current) => (current ? { ...current } : null));
        }
      },
      Math.min(delay, 2_147_000_000),
    );
    return () => window.clearTimeout(timer);
  }, [patientContext, selectPatientContext]);

  const loadData = useCallback(async () => {
    const generation = ++contextLoadGenerationRef.current;
    const expectedContext = patientContext?.patientId ?? null;
    setLoading(true);
    setError(null);
    try {
      const contextId = patientContext?.patientId ?? undefined;
      const canAppointments =
        !patientContext || patientContext.scopeAppointments;
      const canClinical = !patientContext || patientContext.scopeClinical;
      const canBilling = !patientContext || patientContext.scopeBilling;
      const [
        ov,
        dependentMe,
        appts,
        qTokens,
        rxs,
        labs,
        radiology,
        invs,
        pays,
      ] = await Promise.all([
        !patientContext || (canAppointments && canClinical && canBilling)
          ? contextId
            ? getPatientPortalOverview(contextId)
            : getPatientPortalOverview()
          : Promise.resolve(null),
        patientContext ? getPatientPortalMe(contextId) : Promise.resolve(null),
        canAppointments
          ? listPatientPortalAppointments(1, contextId)
          : Promise.resolve({ items: [], totalCount: 0 }),
        canAppointments
          ? listPatientPortalQueueStatus(1, contextId)
          : Promise.resolve({ items: [], totalCount: 0 }),
        canClinical
          ? listPatientPortalPrescriptions(1, contextId)
          : Promise.resolve({ items: [], totalCount: 0 }),
        canClinical
          ? listPatientPortalLabReports(1, contextId)
          : Promise.resolve({ items: [], totalCount: 0 }),
        canClinical
          ? listPatientPortalRadiologyReports(1, contextId)
          : Promise.resolve({ items: [], totalCount: 0 }),
        canBilling
          ? listPatientPortalInvoices(1, contextId)
          : Promise.resolve({ items: [], totalCount: 0 }),
        canBilling
          ? listPatientPortalPayments(1, contextId)
          : Promise.resolve({ items: [], totalCount: 0 }),
      ]);
      if (
        generation !== contextLoadGenerationRef.current ||
        expectedContext !== currentPatientContextRef.current
      ) {
        return;
      }
      setOverview(ov);
      setDependentProfile(dependentMe);
      setAppointments(appts.items);
      setQueueTokens(qTokens.items);
      setPrescriptions(rxs.items);
      setLabReports(labs.items);
      setRadiologyReports(radiology.items);
      setPrescriptionPage(1);
      setPrescriptionCount(rxs.totalCount);
      setInvoices(invs.items);
      setPayments(pays.items);
    } catch (err) {
      if (
        generation === contextLoadGenerationRef.current &&
        expectedContext === currentPatientContextRef.current
      ) {
        const apiError = (err as { error?: { code?: string; message?: string } })
          ?.error;
        const unlinkedPatientProfile =
          apiError?.code === "PERMISSION_DENIED" &&
          /no active patient profile is linked/i.test(apiError.message ?? "");
        setError(
          unlinkedPatientProfile
            ? t.patientProfileNotLinked
            : extractApiErrorMessage(err),
        );
      }
    } finally {
      if (generation === contextLoadGenerationRef.current) setLoading(false);
    }
  }, [patientContext, t.patientProfileNotLinked]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    if (
      activeTab !== "Appointments" ||
      (patientContext && !patientContext.scopeAppointments)
    )
      return;
    let active = true;
    void (
      patientContext?.patientId
        ? listPatientPortalDoctors(1, patientContext.patientId)
        : listPatientPortalDoctors(1)
    )
      .then((res) => {
        if (!active) return;
        setDoctorOptions(res.items);
        if (res.items.length > 0) {
          setReqDoctorId((prev) => prev || res.items[0].id);
        }
      })
      .catch(() => {
        // Ignore if test mocks omit doctor list; error state shows on submit
      });
    return () => {
      active = false;
    };
  }, [activeTab, patientContext]);

  useEffect(() => {
    if (
      activeTab !== "Appointments" ||
      !reqDoctorId ||
      !reqDateIst ||
      (patientContext && !patientContext.scopeAppointments)
    )
      return;
    let active = true;
    void (
      patientContext?.patientId
        ? getPatientPortalAvailability(
            reqDoctorId,
            reqDateIst,
            patientContext.patientId,
          )
        : getPatientPortalAvailability(reqDoctorId, reqDateIst)
    )
      .then((res) => {
        if (!active) return;
        setReqSlots(res.slots);
        const firstOpen = res.slots.find((s) => s.status === "available");
        setReqStartAt(firstOpen ? firstOpen.start_at : "");
        setReqEndAt(firstOpen ? firstOpen.end_at : "");
      })
      .catch(() => {
        if (active) setReqSlots([]);
      });
    return () => {
      active = false;
    };
  }, [activeTab, patientContext, reqDateIst, reqDoctorId]);

  const handleSubmitAppointmentRequest = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setActionNotice(null);
    if (!reqDoctorId || !reqStartAt) {
      setError("Select a doctor and available IST time slot.");
      return;
    }
    const doc = doctorOptions.find((d) => d.id === reqDoctorId);
    const payload = {
      doctor_id: reqDoctorId,
      department_id: doc?.department_id,
      start_at: reqStartAt,
      end_at: reqEndAt || undefined,
      visit_type: reqVisitType,
      remarks: reqRemarks.trim(),
    };
    const fp = JSON.stringify(payload);
    if (!reqIdempRef.current || reqIdempRef.current.fp !== fp) {
      reqIdempRef.current = {
        fp,
        key: createPatientAppointmentIdempotencyKey("request"),
      };
    }
    setSubmittingReq(true);
    try {
      const created = await (patientContext?.patientId
        ? requestPatientPortalAppointment(
            payload,
            reqIdempRef.current.key,
            patientContext.patientId,
          )
        : requestPatientPortalAppointment(payload, reqIdempRef.current.key));
      reqIdempRef.current = null;
      setReqRemarks("");
      setActionNotice(
        `Request ${created.appointment_number} submitted with status '${created.status}' (pending Reception approval).`,
      );
      await loadData();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setSubmittingReq(false);
    }
  };

  const handleSelfCancelSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!cancelApptTarget) return;
    const reason = cancelApptReason.trim();
    if (!reason) {
      setError("Cancellation reason is required.");
      return;
    }
    const fp = `${cancelApptTarget.id}:${reason}`;
    if (!cancelIdempRef.current || cancelIdempRef.current.fp !== fp) {
      cancelIdempRef.current = {
        fp,
        key: createPatientAppointmentIdempotencyKey("cancel"),
      };
    }
    setSubmittingSelfCancel(true);
    setError(null);
    try {
      const updated = await (patientContext?.patientId
        ? cancelPatientPortalAppointment(
            cancelApptTarget.id,
            reason,
            cancelIdempRef.current.key,
            patientContext.patientId,
          )
        : cancelPatientPortalAppointment(
            cancelApptTarget.id,
            reason,
            cancelIdempRef.current.key,
          ));
      cancelIdempRef.current = null;
      setCancelApptTarget(null);
      setCancelApptReason("");
      setActionNotice(`Appointment ${updated.appointment_number} cancelled.`);
      await loadData();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setSubmittingSelfCancel(false);
    }
  };

  async function loadPrescriptionPage(page: number) {
    const expectedContext = patientContext?.patientId ?? null;
    setPrescriptionLoading(true);
    setError(null);
    try {
      const response = patientContext?.patientId
        ? await listPatientPortalPrescriptions(page, patientContext.patientId)
        : await listPatientPortalPrescriptions(page);
      if (expectedContext !== currentPatientContextRef.current) return;
      setPrescriptions(response.items);
      setPrescriptionCount(response.totalCount);
      setPrescriptionPage(page);
    } catch (err) {
      if (expectedContext === currentPatientContextRef.current) {
        setError(extractApiErrorMessage(err));
      }
    } finally {
      if (expectedContext === currentPatientContextRef.current) {
        setPrescriptionLoading(false);
      }
    }
  }

  const handleDownloadPdf = async (
    id: string,
    filename: string,
    fetcher: () => Promise<Blob>,
  ) => {
    const expectedContext = patientContext?.patientId ?? null;
    setDownloadingId(id);
    setError(null);
    try {
      const blob = await fetcher();
      if (expectedContext !== currentPatientContextRef.current) return;
      triggerBlobDownload(blob, filename);
    } catch (err) {
      if (expectedContext === currentPatientContextRef.current) {
        setError(extractApiErrorMessage(err));
      }
    } finally {
      if (expectedContext === currentPatientContextRef.current) {
        setDownloadingId(null);
      }
    }
  };

  const profile = overview?.profile ?? dependentProfile;
  const contextViewingLabel =
    lang === "ur"
      ? "زیرِ کفالت فرد کا ریکارڈ دیکھ رہے ہیں"
      : lang === "hi"
        ? "आश्रित का रिकॉर्ड देख रहे हैं"
        : lang === "te"
          ? "ఆధారితుడి రికార్డును చూస్తున్నారు"
          : "Viewing dependent record";
  const contextReturnLabel =
    lang === "ur"
      ? "میرے ریکارڈ پر واپس جائیں"
      : lang === "hi"
        ? "मेरे रिकॉर्ड पर लौटें"
        : lang === "te"
          ? "నా రికార్డులకు తిరిగి వెళ్లండి"
          : "Return to my records";
  const deniedContextScope =
    patientContext &&
    (((selectedTab === "Appointments" ||
      selectedTab === "Queue Status" ||
      selectedTab === "Follow-up Reminders") &&
      !patientContext.scopeAppointments) ||
      ((selectedTab === "Prescriptions" ||
        selectedTab === "Laboratory Reports" ||
        selectedTab === "Radiology Reports" ||
        selectedTab === "Clinical History" ||
        selectedTab === "Discharge Summaries" ||
        selectedTab === "Feedback") &&
        !patientContext.scopeClinical) ||
      (selectedTab === "Bills & Receipts" && !patientContext.scopeBilling) ||
      (selectedTab === "Overview" &&
        !(
          patientContext.scopeClinical &&
          patientContext.scopeAppointments &&
          patientContext.scopeBilling
        )));

  if (deniedContextScope) {
    const title =
      lang === "ur"
        ? "اس رسائی میں یہ حصہ شامل نہیں"
        : lang === "hi"
          ? "इस अनुमति में यह अनुभाग शामिल नहीं है"
          : lang === "te"
            ? "ఈ అనుమతిలో ఈ విభాగం లేదు"
            : "This section is outside the granted access scopes.";
    return (
      <div className="space-y-5">
        <Card
          role="status"
          className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm"
        >
          <span>
            {contextViewingLabel}: {patientContext.patientName} ·{" "}
            {patientContext.patientUhid}
          </span>
          <Button
            type="button"
            variant="secondary"
            onClick={() =>
              selectPatientContext({
                patientId: null,
                scopeClinical: true,
                scopeAppointments: true,
                scopeBilling: true,
              })
            }
          >
            {contextReturnLabel}
          </Button>
        </Card>
        <nav
          dir={lang === "ur" ? "rtl" : "ltr"}
          aria-label="Patient health records"
          className="flex flex-wrap gap-2"
        >
          {CLINICAL_SECTIONS.map((section) => (
            <button
              key={section}
              type="button"
              aria-pressed={clinicalSection === section}
              onClick={() => setClinicalSection(section)}
              className={`rounded-lg border px-3 py-2 text-sm font-medium transition-colors ${clinicalSection === section ? "border-primary bg-primary text-white" : "border-line bg-canvas text-ink hover:border-primary"}`}
            >
              {CLINICAL_SECTION_LABELS[lang][section]}
            </button>
          ))}
        </nav>
        <Card className="p-5">
          <p className="text-sm text-muted">{title}</p>
        </Card>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      {patientContext && (
        <Card
          role="status"
          className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm"
        >
          <span>
            {contextViewingLabel}: {patientContext.patientName} ·{" "}
            {patientContext.patientUhid}
          </span>
          <Button
            type="button"
            variant="secondary"
            onClick={() =>
              selectPatientContext({
                patientId: null,
                scopeClinical: true,
                scopeAppointments: true,
                scopeBilling: true,
              })
            }
          >
            {contextReturnLabel}
          </Button>
        </Card>
      )}
      <nav
        dir={lang === "ur" ? "rtl" : "ltr"}
        aria-label="Patient health records"
        className="flex flex-wrap gap-2"
      >
        {CLINICAL_SECTIONS.map((section) => (
          <button
            key={section}
            type="button"
            aria-pressed={clinicalSection === section}
            onClick={() => setClinicalSection(section)}
            className={`rounded-lg border px-3 py-2 text-sm font-medium transition-colors ${clinicalSection === section ? "border-primary bg-primary text-white" : "border-line bg-canvas text-ink hover:border-primary"}`}
          >
            {CLINICAL_SECTION_LABELS[lang][section]}
          </button>
        ))}
      </nav>
      {error && (
        <ErrorState
          title={t.loadErrorTitle}
          message={error}
          onRetry={() => void loadData()}
        />
      )}

      {selectedTab === "Overview" && (
        <>
          <Card className="flex flex-wrap items-center justify-between gap-4 p-4">
            <div className="space-y-1">
              <p className="text-xs font-semibold uppercase tracking-wide text-muted">
                {t.eyebrow}
              </p>
              <h2 className="text-xl font-bold text-ink">
                {profile
                  ? `${t.welcomePrefix} ${profile.full_name}`
                  : portal.name}
              </h2>
              {profile && (
                <p className="text-sm text-muted">
                  {t.uhidLabel}:{" "}
                  <span className="font-mono">{profile.uhid}</span>
                </p>
              )}
              <p className="text-sm text-muted">{t.heroDesc}</p>
            </div>
            <Button
              type="button"
              variant="secondary"
              disabled={loading}
              onClick={() => void loadData()}
            >
              <RefreshCw
                className={`mr-1.5 h-4 w-4 ${loading ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              {t.refresh}
            </Button>
          </Card>

          {loading ? (
            <LoadingState message={t.loading} />
          ) : overview ? (
            <>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                <Card className="space-y-1 p-4">
                  <p className="text-xs font-semibold uppercase tracking-wide text-muted">
                    {t.kpiAppointments}
                  </p>
                  <p className="text-2xl font-bold text-ink">
                    {overview.upcoming_appointments_count}
                  </p>
                </Card>
                <Card className="space-y-1 p-4">
                  <p className="text-xs font-semibold uppercase tracking-wide text-muted">
                    {t.kpiQueue}
                  </p>
                  <p className="text-2xl font-bold text-ink">
                    {overview.active_queue_tokens_count}
                  </p>
                </Card>
                <Card className="space-y-1 p-4">
                  <p className="text-xs font-semibold uppercase tracking-wide text-muted">
                    {t.kpiPrescriptions}
                  </p>
                  <p className="text-2xl font-bold text-ink">
                    {overview.finalized_prescriptions_count}
                  </p>
                </Card>
              </div>

              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <Card className="space-y-2 p-5">
                  <div className="flex items-center justify-between">
                    <h3 className="text-base font-semibold text-ink flex items-center gap-2">
                      <Calendar
                        className="h-4 w-4 text-primary"
                        aria-hidden="true"
                      />
                      {t.nextAppointmentTitle}
                    </h3>
                    {overview.latest_appointment && (
                      <StatusBadge
                        label={overview.latest_appointment.status}
                        tone={statusTone(overview.latest_appointment.status)}
                      />
                    )}
                  </div>
                  {overview.latest_appointment ? (
                    <div className="text-sm space-y-1 text-muted">
                      <p className="font-medium text-ink">
                        {overview.latest_appointment.department_name} •{" "}
                        {overview.latest_appointment.doctor_name}
                      </p>
                      <p>{overview.latest_appointment.start_at_ist}</p>
                      <p className="text-xs">
                        {overview.latest_appointment.appointment_number}
                      </p>
                    </div>
                  ) : (
                    <p className="text-sm text-muted">
                      {t.noUpcomingAppointment}
                    </p>
                  )}
                </Card>

                <Card className="space-y-2 p-5">
                  <div className="flex items-center justify-between">
                    <h3 className="text-base font-semibold text-ink flex items-center gap-2">
                      <Clock
                        className="h-4 w-4 text-primary"
                        aria-hidden="true"
                      />
                      {t.activeTokenTitle}
                    </h3>
                    {overview.active_queue_token && (
                      <StatusBadge
                        label={overview.active_queue_token.status}
                        tone={statusTone(overview.active_queue_token.status)}
                      />
                    )}
                  </div>
                  {overview.active_queue_token ? (
                    <div className="text-sm space-y-1 text-muted">
                      <p className="text-xl font-bold text-ink">
                        {overview.active_queue_token.token_number}
                      </p>
                      <p>
                        {overview.active_queue_token.department_name}
                        {overview.active_queue_token.counter_label
                          ? ` • ${overview.active_queue_token.counter_label}`
                          : ""}
                      </p>
                    </div>
                  ) : (
                    <p className="text-sm text-muted">{t.noActiveToken}</p>
                  )}
                </Card>
              </div>
              {onNavigateTab && (
                <div className="flex flex-wrap gap-2">
                  <Button
                    type="button"
                    onClick={() => onNavigateTab("Appointments")}
                  >
                    {t.openAppointments}
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => onNavigateTab("Help & Contact")}
                  >
                    {t.openReception}
                  </Button>
                </div>
              )}
            </>
          ) : null}
        </>
      )}

      {selectedTab === "My Profile" && (
        <Card className="space-y-4 p-6">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-lg font-bold text-ink flex items-center gap-2">
              <UserIcon className="h-5 w-5 text-primary" aria-hidden="true" />
              {t.profileTitle}
            </h2>
            {profile && (
              <div className="flex items-center gap-2">
                <StatusBadge label={profile.uhid} tone="ok" />
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => {
                    setPhoneDraft(phoneOverride ?? profile.phone ?? "");
                    setAddressDraft(
                      addressOverride ??
                        [
                          profile.address_line,
                          profile.village,
                          profile.district,
                          profile.state,
                        ]
                          .filter(Boolean)
                          .join(", "),
                    );
                    setEditingContact((value) => !value);
                    setContactSaved(false);
                  }}
                >
                  {editingContact ? t.cancelEdit : t.editContact}
                </Button>
              </div>
            )}
          </div>
          {loading ? (
            <LoadingState message={t.loading} />
          ) : profile ? (
            <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 text-sm">
              <div>
                <dt className="text-xs font-semibold uppercase text-muted">
                  {t.nameField}
                </dt>
                <dd className="mt-0.5 font-medium text-ink">
                  {profile.full_name}
                </dd>
              </div>
              <div>
                <dt className="text-xs font-semibold uppercase text-muted">
                  {t.dobAgeField}
                </dt>
                <dd className="mt-0.5 text-ink">
                  {profile.date_of_birth ??
                    (profile.approximate_age !== null
                      ? `${profile.approximate_age} yrs`
                      : t.notRecorded)}
                </dd>
              </div>
              <div>
                <dt className="text-xs font-semibold uppercase text-muted">
                  {t.sexField}
                </dt>
                <dd className="mt-0.5 text-ink capitalize">
                  {profile.sex ?? t.notRecorded}
                </dd>
              </div>
              <div>
                <dt className="text-xs font-semibold uppercase text-muted">
                  {t.bloodField}
                </dt>
                <dd className="mt-0.5 text-ink">
                  {profile.blood_group ?? t.notRecorded}
                </dd>
              </div>
              <div>
                <dt className="text-xs font-semibold uppercase text-muted">
                  {t.phoneField}
                </dt>
                {editingContact ? (
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    type="tel"
                    maxLength={20}
                    aria-label={t.phoneField}
                    value={phoneDraft}
                    onChange={(event) => setPhoneDraft(event.target.value)}
                  />
                ) : (
                  <dd className="mt-0.5 text-ink">
                    {phoneOverride ?? profile.phone ?? t.notRecorded}
                  </dd>
                )}
              </div>
              <div>
                <dt className="text-xs font-semibold uppercase text-muted">
                  {t.emailField}
                </dt>
                <dd className="mt-0.5 text-ink">
                  {profile.email ?? t.notRecorded}
                </dd>
              </div>
              <div>
                <dt className="text-xs font-semibold uppercase text-muted">
                  {t.addressField}
                </dt>
                {editingContact ? (
                  <textarea
                    className="mt-1 w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    rows={2}
                    maxLength={300}
                    aria-label={t.addressField}
                    value={addressDraft}
                    onChange={(event) => setAddressDraft(event.target.value)}
                  />
                ) : (
                  <dd className="mt-0.5 text-ink">
                    {addressOverride ??
                      ([
                        profile.address_line,
                        profile.village,
                        profile.district,
                        profile.state,
                      ]
                        .filter(Boolean)
                        .join(", ") ||
                        t.notRecorded)}
                  </dd>
                )}
              </div>
              <div>
                <dt className="text-xs font-semibold uppercase text-muted">
                  {t.languageField}
                </dt>
                <dd className="mt-0.5 text-ink uppercase">
                  {profile.preferred_language}
                </dd>
              </div>
              <div>
                <dt className="text-xs font-semibold uppercase text-muted">
                  {t.registeredAtField}
                </dt>
                <dd className="mt-0.5 text-ink">{profile.registered_at_ist}</dd>
              </div>
            </dl>
          ) : null}
          {editingContact && (
            <div className="space-y-2 border-t border-line pt-4">
              <p className="text-xs text-muted">{t.demoEditNote}</p>
              <Button
                type="button"
                onClick={() => {
                  setPhoneOverride(phoneDraft.trim());
                  setAddressOverride(addressDraft.trim());
                  setEditingContact(false);
                  setContactSaved(true);
                }}
              >
                {t.saveContact}
              </Button>
            </div>
          )}
          {contactSaved && (
            <p role="status" className="text-sm text-emerald-700">
              {t.demoEditNote}
            </p>
          )}
        </Card>
      )}

      {selectedTab === "Appointments" && (
        <div className="space-y-4">
          {actionNotice && (
            <div
              role="status"
              className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900"
            >
              {actionNotice}
            </div>
          )}

          <Card className="space-y-4 p-6">
            <div>
              <h2 className="text-lg font-bold text-ink flex items-center gap-2">
                <Calendar className="h-5 w-5 text-primary" aria-hidden="true" />
                {t.requestHeading}
              </h2>
              <p className="mt-1 text-xs text-muted">{t.requestNotice}</p>
            </div>
            {doctorOptions.length > 0 && (
              <form
                onSubmit={(e) => void handleSubmitAppointmentRequest(e)}
                className="space-y-4"
              >
                <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                  <FormField
                    id="pat-req-doctor"
                    label={t.requestDoctor}
                    required
                  >
                    <select
                      id="pat-req-doctor"
                      value={reqDoctorId}
                      onChange={(e) => setReqDoctorId(e.target.value)}
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                    >
                      {doctorOptions.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.display_name} ({d.department_name})
                        </option>
                      ))}
                    </select>
                  </FormField>
                  <FormField id="pat-req-date" label={t.requestDate} required>
                    <input
                      id="pat-req-date"
                      type="date"
                      value={reqDateIst}
                      onChange={(e) => setReqDateIst(e.target.value)}
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                    />
                  </FormField>
                  <FormField id="pat-req-visit-type" label={t.requestVisitType}>
                    <select
                      id="pat-req-visit-type"
                      value={reqVisitType}
                      onChange={(e) =>
                        setReqVisitType(e.target.value as "new" | "follow_up")
                      }
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                    >
                      <option value="new">New Consultation</option>
                      <option value="follow_up">Follow-up</option>
                    </select>
                  </FormField>
                </div>

                <div className="space-y-2">
                  <span className="text-sm font-medium text-ink">
                    {t.requestSlots}
                  </span>
                  {reqSlots.length === 0 ? (
                    <p className="text-xs text-muted">
                      No active OPD schedule slots found on {reqDateIst}.
                    </p>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      {reqSlots.map((slot) => {
                        const selected = reqStartAt === slot.start_at;
                        const disabled = slot.status !== "available";
                        return (
                          <button
                            key={slot.start_at}
                            type="button"
                            disabled={disabled}
                            aria-pressed={selected}
                            onClick={() => {
                              setReqStartAt(slot.start_at);
                              setReqEndAt(slot.end_at);
                            }}
                            className={`rounded-lg border px-3 py-1.5 text-xs font-medium ${
                              disabled
                                ? "cursor-not-allowed border-line bg-canvas/50 text-muted line-through opacity-60"
                                : selected
                                  ? "border-primary bg-primary text-white"
                                  : "border-line bg-canvas text-ink hover:border-primary"
                            }`}
                          >
                            {slot.start_ist}–{slot.end_ist}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>

                <FormField id="pat-req-remarks" label={t.requestRemarks}>
                  <input
                    id="pat-req-remarks"
                    type="text"
                    maxLength={300}
                    value={reqRemarks}
                    onChange={(e) => setReqRemarks(e.target.value)}
                    className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                  />
                </FormField>

                <div className="flex justify-end">
                  <Button type="submit" disabled={submittingReq || !reqStartAt}>
                    {submittingReq
                      ? t.submittingRequestBtn
                      : t.submitRequestBtn}
                  </Button>
                </div>
              </form>
            )}
          </Card>

          {cancelApptTarget && (
            <Card className="space-y-3 border-red-300 p-5">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-ink">
                  {t.cancelSelfBtn} {cancelApptTarget.appointment_number}
                </h3>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => setCancelApptTarget(null)}
                >
                  Close
                </Button>
              </div>
              <form
                onSubmit={(e) => void handleSelfCancelSubmit(e)}
                className="space-y-3"
              >
                <FormField
                  id="pat-cancel-reason"
                  label={t.cancelReasonPrompt}
                  required
                >
                  <input
                    id="pat-cancel-reason"
                    type="text"
                    value={cancelApptReason}
                    onChange={(e) => setCancelApptReason(e.target.value)}
                    className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                  />
                </FormField>
                <div className="flex justify-end">
                  <Button type="submit" disabled={submittingSelfCancel}>
                    {t.confirmCancelSelfBtn}
                  </Button>
                </div>
              </form>
            </Card>
          )}

          <Card className="space-y-4 p-6">
            <h2 className="text-lg font-bold text-ink flex items-center gap-2">
              <Calendar className="h-5 w-5 text-primary" aria-hidden="true" />
              {t.appointmentsTitle}
            </h2>
            {loading ? (
              <LoadingState message={t.loading} />
            ) : !appointments || appointments.length === 0 ? (
              <EmptyState
                title={t.appointmentsTitle}
                description={t.appointmentsEmpty}
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-line text-xs uppercase text-muted">
                    <tr>
                      <th className="py-2 pr-4">Reference</th>
                      <th className="py-2 pr-4">Date & Time (IST)</th>
                      <th className="py-2 pr-4">Department & Doctor</th>
                      <th className="py-2 pr-4">Status</th>
                      <th className="py-2">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {appointments.map((appt) => (
                      <tr key={appt.id}>
                        <td className="py-3 pr-4 font-mono text-xs">
                          {appt.appointment_number}
                        </td>
                        <td className="py-3 pr-4">{appt.start_at_ist}</td>
                        <td className="py-3 pr-4">
                          <div className="font-medium text-ink">
                            {appt.department_name}
                          </div>
                          <div className="text-xs text-muted">
                            {appt.doctor_name}
                            {appt.consultation_room_label
                              ? ` • ${appt.consultation_room_label}`
                              : ""}
                          </div>
                        </td>
                        <td className="py-3 pr-4">
                          <StatusBadge
                            label={appt.status}
                            tone={statusTone(appt.status)}
                          />
                          {appt.reject_reason ? (
                            <div className="mt-1 text-xs text-red-700">
                              {appt.reject_reason}
                            </div>
                          ) : null}
                          {appt.cancel_reason ? (
                            <div className="mt-1 text-xs text-muted">
                              {appt.cancel_reason}
                            </div>
                          ) : null}
                        </td>
                        <td className="py-3">
                          {appt.status === "requested" ||
                          appt.status === "confirmed" ? (
                            <Button
                              type="button"
                              variant="secondary"
                              onClick={() => {
                                setCancelApptTarget(appt);
                                setCancelApptReason("");
                              }}
                            >
                              {t.cancelSelfBtn}
                            </Button>
                          ) : (
                            <span className="text-xs text-muted">—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}

      {selectedTab === "Queue Status" && (
        <Card className="space-y-4 p-6">
          <h2 className="text-lg font-bold text-ink flex items-center gap-2">
            <Clock className="h-5 w-5 text-primary" aria-hidden="true" />
            {t.queueTitle}
          </h2>
          {loading ? (
            <LoadingState message={t.loading} />
          ) : !queueTokens || queueTokens.length === 0 ? (
            <EmptyState title={t.queueTitle} description={t.queueEmpty} />
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {queueTokens.map((tok) => (
                <div
                  key={tok.id}
                  className="rounded-xl border border-line bg-canvas p-4 space-y-2"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-lg font-bold text-ink">
                      {tok.token_number}
                    </span>
                    <StatusBadge
                      label={tok.status}
                      tone={statusTone(tok.status)}
                    />
                  </div>
                  <p className="text-sm font-medium text-ink">
                    {tok.department_name}
                  </p>
                  <p className="text-xs text-muted">
                    {tok.queue_date}
                    {tok.counter_label ? ` • ${tok.counter_label}` : ""}
                  </p>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {selectedTab === "Prescriptions" && (
        <Card className="space-y-4 p-6">
          <h2 className="text-lg font-bold text-ink flex items-center gap-2">
            <Pill className="h-5 w-5 text-primary" aria-hidden="true" />
            {t.prescriptionsTitle}
          </h2>
          {loading || prescriptionLoading ? (
            <LoadingState message={t.loading} />
          ) : !prescriptions || prescriptions.length === 0 ? (
            <EmptyState
              title={t.prescriptionsTitle}
              description={t.prescriptionsEmpty}
            />
          ) : (
            <div className="space-y-4">
              {prescriptions.map((rx) => (
                <div
                  key={rx.id}
                  className="rounded-xl border border-line bg-canvas p-4 space-y-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="font-mono text-sm font-bold text-ink">
                        {rx.prescription_number}
                      </div>
                      <div className="text-xs text-muted">
                        {rx.prescriber_name_snapshot} •{" "}
                        {rx.department_name_snapshot}
                        {rx.finalized_at_ist ? ` • ${rx.finalized_at_ist}` : ""}
                      </div>
                    </div>
                    <Button
                      type="button"
                      variant="secondary"
                      disabled={downloadingId === rx.id}
                      onClick={() =>
                        void handleDownloadPdf(
                          rx.id,
                          `${rx.prescription_number}.pdf`,
                          () =>
                            patientContext?.patientId
                              ? downloadPatientPrescriptionPdf(
                                  rx.id,
                                  true,
                                  patientContext.patientId,
                                )
                              : downloadPatientPrescriptionPdf(rx.id, true),
                        )
                      }
                    >
                      <Download className="mr-1.5 h-4 w-4" aria-hidden="true" />
                      {downloadingId === rx.id ? t.downloading : t.downloadPdf}
                    </Button>
                  </div>
                  <ul className="space-y-1.5 text-xs text-ink">
                    {rx.items.map((item) => (
                      <li key={item.id} className="space-y-0.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-semibold">
                            {item.medicine_name_snapshot}
                          </span>{" "}
                          {item.strength_snapshot
                            ? `(${item.strength_snapshot})`
                            : ""}{" "}
                          — {item.dose} {item.dose_unit}, {item.route},{" "}
                          {item.frequency}, {item.duration} {item.duration_unit}
                          {item.is_non_formulary && (
                            <StatusBadge
                              label={t.nonFormularyBadge}
                              tone="warn"
                            />
                          )}
                        </div>
                        {item.is_non_formulary &&
                        item.non_formulary_reason?.trim() ? (
                          <div className="text-muted">
                            {t.nfReasonPrefix}:{" "}
                            {item.non_formulary_reason.trim()}
                          </div>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          )}
          {prescriptionCount > 25 && (
            <div className="flex items-center gap-2">
              <Button
                variant="secondary"
                disabled={
                  loading || prescriptionLoading || prescriptionPage === 1
                }
                onClick={() => void loadPrescriptionPage(prescriptionPage - 1)}
              >
                {lang === "te"
                  ? "మునుపటి"
                  : lang === "hi"
                    ? "पिछला"
                    : lang === "ur"
                      ? "پچھلا"
                      : "Previous"}
              </Button>
              <span className="text-sm">
                {prescriptionPage} / {Math.ceil(prescriptionCount / 25)}
              </span>
              <Button
                variant="secondary"
                disabled={
                  loading ||
                  prescriptionLoading ||
                  prescriptionPage * 25 >= prescriptionCount
                }
                onClick={() => void loadPrescriptionPage(prescriptionPage + 1)}
              >
                {lang === "te"
                  ? "తదుపరి"
                  : lang === "hi"
                    ? "अगला"
                    : lang === "ur"
                      ? "اگلا"
                      : "Next"}
              </Button>
            </div>
          )}
        </Card>
      )}

      {selectedTab === "Laboratory Reports" && (
        <Card className="space-y-4 p-6">
          <h2 className="text-lg font-bold text-ink flex items-center gap-2">
            <FileText className="h-5 w-5 text-primary" aria-hidden="true" />
            {getTabDisplayLabel("Laboratory Reports", lang)}
          </h2>
          {loading ? (
            <LoadingState message={t.loading} />
          ) : !labReports || labReports.length === 0 ? (
            <EmptyState
              title={getTabDisplayLabel("Laboratory Reports", lang)}
              description={
                lang === "te"
                  ? "విడుదలైన ల్యాబ్ నివేదికలు అందుబాటులో లేవు."
                  : lang === "hi"
                    ? "कोई जारी प्रयोगशाला रिपोर्ट उपलब्ध नहीं है।"
                    : lang === "ur"
                      ? "کوئی جاری شدہ لیبارٹری رپورٹ دستیاب نہیں۔"
                      : "No released laboratory reports are available."
              }
            />
          ) : (
            <div className="space-y-4">
              {labReports.map((report) => (
                <div
                  key={report.id}
                  className="rounded-xl border border-line bg-canvas p-4 space-y-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="font-mono text-sm font-bold text-ink">
                        {report.report_number}
                      </div>
                      <div className="text-xs text-muted">
                        Order {report.order_number}
                        {report.release_date_ist
                          ? ` â€¢ Released ${report.release_date_ist}`
                          : ""}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge label={report.status} tone="ok" />
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={downloadingId === report.id}
                        onClick={() =>
                          void handleDownloadPdf(
                            report.id,
                            `${report.report_number}.pdf`,
                            () =>
                              patientContext?.patientId
                                ? downloadPatientLabReportPdf(
                                    report.id,
                                    true,
                                    patientContext.patientId,
                                  )
                                : downloadPatientLabReportPdf(report.id, true),
                          )
                        }
                      >
                        <Download
                          className="mr-1.5 h-4 w-4"
                          aria-hidden="true"
                        />
                        {downloadingId === report.id
                          ? t.downloading
                          : t.downloadPdf}
                      </Button>
                    </div>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-line uppercase text-muted">
                        <tr>
                          <th className="py-2 pr-3">Investigation</th>
                          <th className="py-2 pr-3">Result</th>
                          <th className="py-2 pr-3">Reference range</th>
                          <th className="py-2">Flag</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line">
                        {report.results.map((result) => (
                          <tr key={result.result_id}>
                            <td className="py-2 pr-3 font-medium text-ink">
                              {result.test_name}
                            </td>
                            <td className="py-2 pr-3">
                              {result.result_value}
                              {result.unit ? ` ${result.unit}` : ""}
                            </td>
                            <td className="py-2 pr-3">
                              {Object.values(result.reference_range || {})
                                .filter(
                                  (value) => value !== null && value !== "",
                                )
                                .join(" â€“ ") || "â€”"}
                            </td>
                            <td className="py-2">
                              {result.abnormal_flag ? (
                                <StatusBadge
                                  label={result.abnormal_flag}
                                  tone={result.is_critical ? "error" : "warn"}
                                />
                              ) : (
                                "â€”"
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {selectedTab === "Radiology Reports" && (
        <Card className="space-y-4 p-6">
          <h2 className="text-lg font-bold text-ink flex items-center gap-2">
            <FileText className="h-5 w-5 text-primary" aria-hidden="true" />
            {getTabDisplayLabel("Radiology Reports", lang)}
          </h2>
          {loading ? (
            <LoadingState message={t.loading} />
          ) : !radiologyReports || radiologyReports.length === 0 ? (
            <EmptyState
              title={getTabDisplayLabel("Radiology Reports", lang)}
              description={
                lang === "te"
                  ? "విడుదలైన రేడియాలజీ నివేదికలు అందుబాటులో లేవు."
                  : lang === "hi"
                    ? "कोई जारी रेडियोलॉजी रिपोर्ट उपलब्ध नहीं है।"
                    : lang === "ur"
                      ? "کوئی جاری شدہ ریڈیولوجی رپورٹ دستیاب نہیں۔"
                      : "No released radiology reports are available."
              }
            />
          ) : (
            <div className="space-y-3">
              {radiologyReports.map((report) => (
                <div
                  key={report.id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-canvas p-4"
                >
                  <div>
                    <div className="font-mono text-sm font-bold text-ink">
                      {report.report_number}
                    </div>
                    <div className="text-sm text-muted">
                      {report.procedure} · {report.modality}
                    </div>
                    <div className="text-xs text-muted">
                      {lang === "te" ? "ఆర్డర్" : "Order"} {report.order_number} ·{" "}
                      {lang === "te" ? "విడుదల చేసినవి" : "Released"}{" "}
                      {new Date(report.released_at).toLocaleString(
                        lang === "te" ? "te-IN" : "en-IN",
                        { dateStyle: "medium", timeStyle: "short" },
                      )}
                    </div>
                  </div>
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={downloadingId === report.id}
                    onClick={() =>
                      void handleDownloadPdf(
                        report.id,
                        `${report.report_number}.pdf`,
                        () =>
                          patientContext?.patientId
                            ? downloadPatientRadiologyReportPdf(
                                report.id,
                                true,
                                patientContext.patientId,
                              )
                            : downloadPatientRadiologyReportPdf(
                                report.id,
                                true,
                              ),
                      )
                    }
                  >
                    <Download className="mr-1.5 h-4 w-4" aria-hidden="true" />
                    {downloadingId === report.id
                      ? t.downloading
                      : t.downloadPdf}
                  </Button>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {selectedTab === "Bills & Receipts" && (
        <div className="space-y-5">
          <Card className="space-y-4 p-6">
            <h2 className="text-lg font-bold text-ink flex items-center gap-2">
              <FileText className="h-5 w-5 text-primary" aria-hidden="true" />
              {t.invoicesTitle}
            </h2>
            {loading ? (
              <LoadingState message={t.loading} />
            ) : !invoices || invoices.length === 0 ? (
              <EmptyState
                title={t.invoicesTitle}
                description={t.invoicesEmpty}
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-line text-xs uppercase text-muted">
                    <tr>
                      <th className="py-2 pr-4">Invoice #</th>
                      <th className="py-2 pr-4">Date (IST)</th>
                      <th className="py-2 pr-4">Net Amount</th>
                      <th className="py-2 pr-4">Balance Due</th>
                      <th className="py-2 pr-4">Status</th>
                      <th className="py-2">Document</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {invoices.map((inv) => (
                      <tr key={inv.id}>
                        <td className="py-3 pr-4 font-mono text-xs">
                          {inv.invoice_number}
                        </td>
                        <td className="py-3 pr-4 text-xs">
                          {inv.finalized_at_ist ?? "—"}
                        </td>
                        <td className="py-3 pr-4">
                          <CurrencyDisplay amount={inv.net_amount} />
                        </td>
                        <td className="py-3 pr-4">
                          <CurrencyDisplay amount={inv.balance_due} />
                        </td>
                        <td className="py-3 pr-4">
                          <StatusBadge
                            label={inv.status}
                            tone={statusTone(inv.status)}
                          />
                        </td>
                        <td className="py-3">
                          <Button
                            type="button"
                            variant="secondary"
                            disabled={downloadingId === inv.id}
                            onClick={() =>
                              void handleDownloadPdf(
                                inv.id,
                                `${inv.invoice_number}.pdf`,
                                () =>
                                  patientContext?.patientId
                                    ? downloadPatientInvoicePdf(
                                        inv.id,
                                        true,
                                        patientContext.patientId,
                                      )
                                    : downloadPatientInvoicePdf(inv.id, true),
                              )
                            }
                          >
                            <Download
                              className="mr-1.5 h-3.5 w-3.5"
                              aria-hidden="true"
                            />
                            {t.downloadInvoicePdf}
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card className="space-y-4 p-6">
            <h2 className="text-lg font-bold text-ink flex items-center gap-2">
              <Receipt className="h-5 w-5 text-primary" aria-hidden="true" />
              {t.paymentsTitle}
            </h2>
            {loading ? (
              <LoadingState message={t.loading} />
            ) : !payments || payments.length === 0 ? (
              <EmptyState
                title={t.paymentsTitle}
                description={t.paymentsEmpty}
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-line text-xs uppercase text-muted">
                    <tr>
                      <th className="py-2 pr-4">Receipt #</th>
                      <th className="py-2 pr-4">Invoice #</th>
                      <th className="py-2 pr-4">Method</th>
                      <th className="py-2 pr-4">Amount</th>
                      <th className="py-2 pr-4">Paid At (IST)</th>
                      <th className="py-2">Document</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {payments.map((pay) => (
                      <tr key={pay.id}>
                        <td className="py-3 pr-4 font-mono text-xs">
                          {pay.receipt_number}
                        </td>
                        <td className="py-3 pr-4 font-mono text-xs">
                          {pay.invoice_number}
                        </td>
                        <td className="py-3 pr-4 uppercase text-xs">
                          {pay.payment_method}
                        </td>
                        <td className="py-3 pr-4">
                          <CurrencyDisplay amount={pay.amount} />
                        </td>
                        <td className="py-3 pr-4 text-xs">{pay.paid_at_ist}</td>
                        <td className="py-3">
                          <Button
                            type="button"
                            variant="secondary"
                            disabled={downloadingId === pay.id}
                            onClick={() =>
                              void handleDownloadPdf(
                                pay.id,
                                `${pay.receipt_number}.pdf`,
                                () =>
                                  patientContext?.patientId
                                    ? downloadPatientPaymentPdf(
                                        pay.id,
                                        true,
                                        patientContext.patientId,
                                      )
                                    : downloadPatientPaymentPdf(pay.id, true),
                              )
                            }
                          >
                            <Download
                              className="mr-1.5 h-3.5 w-3.5"
                              aria-hidden="true"
                            />
                            {t.downloadReceiptPdf}
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}

      {selectedTab === "Help & Support" && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <Card className="space-y-3 p-6">
            <h2 className="text-lg font-bold text-ink flex items-center gap-2">
              <LifeBuoy className="h-5 w-5 text-primary" aria-hidden="true" />
              {t.helpTitle}
            </h2>
            <p className="font-semibold text-ink">{t.helpHospital}</p>
            <p className="text-xs text-muted flex items-center gap-1.5">
              <MapPin className="h-3.5 w-3.5 text-primary" aria-hidden="true" />
              {t.helpLocation}
            </p>
            <p className="text-sm leading-relaxed text-muted">
              {t.helpGuidance}
            </p>
            <p className="text-xs text-muted">{t.helpPortalNote}</p>
            <div className="pt-1">
              <Link
                to="/public"
                className="inline-flex items-center rounded-lg border border-line bg-canvas px-3 py-2 text-xs font-medium text-ink hover:border-primary"
              >
                {t.publicSiteLink}
              </Link>
            </div>
          </Card>

          <Card className="space-y-3 p-6">
            <h2 className="text-lg font-bold text-ink flex items-center gap-2">
              <Heart className="h-5 w-5 text-primary" aria-hidden="true" />
              {t.unavailableNoticeTitle}
            </h2>
            <p className="text-sm leading-relaxed text-muted">
              {t.unavailableNoticeBody}
            </p>
          </Card>
        </div>
      )}

      {(selectedTab === "Health Progress" ||
        selectedTab === "Insurance Information" ||
        selectedTab === "Help & Contact") && (
        <>
          {selectedTab === "Help & Contact" && (
            <Card className="space-y-3 p-5">
              <div>
                <h2 className="text-lg font-bold text-ink">{t.helpTitle}</h2>
                <p className="mt-1 font-medium">{t.helpHospital}</p>
                <p className="text-sm text-muted">{t.helpLocation}</p>
              </div>
              <p className="text-sm text-muted">{t.contactChannelsNote}</p>
              <div className="flex flex-wrap gap-2">
                {import.meta.env.VITE_HOSPITAL_RECEPTION_PHONE ? (
                  <a
                    className="rounded-lg border border-line px-4 py-2 text-sm font-medium text-primary"
                    href={`tel:${String(import.meta.env.VITE_HOSPITAL_RECEPTION_PHONE).replace(/[^+\d]/g, "")}`}
                  >
                    {t.callReception}
                  </a>
                ) : (
                  <Button type="button" variant="secondary" disabled>
                    {t.callReception}
                  </Button>
                )}
                {import.meta.env.VITE_HOSPITAL_RECEPTION_EMAIL ? (
                  <a
                    className="rounded-lg border border-line px-4 py-2 text-sm font-medium text-primary"
                    href={`mailto:${import.meta.env.VITE_HOSPITAL_RECEPTION_EMAIL}`}
                  >
                    {t.emailReception}
                  </a>
                ) : (
                  <Button type="button" variant="secondary" disabled>
                    {t.emailReception}
                  </Button>
                )}
              </div>
            </Card>
          )}
          <PatientPortalDependencyPanel tab={selectedTab} language={lang} />
        </>
      )}
      <PatientPortalClinicalSections
        key={patientContext?.patientId ?? "self"}
        section={
          CLINICAL_SECTIONS.includes(
            selectedTab as PatientPortalClinicalSection,
          )
            ? (selectedTab as PatientPortalClinicalSection)
            : null
        }
        language={lang}
        patientContextId={patientContext?.patientId ?? null}
        onSelectPatientContext={selectPatientContext}
      />
    </div>
  );
}
