import {
  createContext,
  createElement,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";

export type UiLanguage = "en" | "te";
export type DashboardLanguage = UiLanguage | "hi" | "ur";

export const UI_LANGUAGE_STORAGE_KEY = "nextcare.ui.language";

export function readStoredUiLanguage(): UiLanguage {
  try {
    const raw = window.localStorage.getItem(UI_LANGUAGE_STORAGE_KEY);
    return raw === "te" ? raw : "en";
  } catch {
    return "en";
  }
}

export function writeStoredUiLanguage(lang: UiLanguage): void {
  try {
    window.localStorage.setItem(UI_LANGUAGE_STORAGE_KEY, lang);
  } catch {
    // Ignore storage unavailability in restricted browser contexts
  }
}

type PortalTranslation = {
  enName: string;
  teName: string;
  enTagline: string;
  teTagline: string;
  hiName?: string;
  urName?: string;
  hiTagline?: string;
  urTagline?: string;
};

export const PORTAL_TRANSLATIONS: Record<string, PortalTranslation> = {
  administration: {
    enName: "Administration",
    teName: "పరిపాలన (Administration)",
    enTagline: "Users, access, audit",
    teTagline: "వినియోగదారులు, యాక్సెస్, ఆడిట్",
    hiName: "प्रशासन",
    urName: "انتظامیہ",
    hiTagline: "उपयोगकर्ता, पहुँच और ऑडिट",
    urTagline: "صارفین، رسائی اور آڈٹ",
  },
  management: {
    enName: "Management",
    teName: "యాజమాన్యం (Management)",
    enTagline: "Executive intelligence",
    teTagline: "నిర్వాహక నివేదికలు",
  },
  reception: {
    enName: "Reception",
    teName: "రిసెప్షన్ (Reception)",
    enTagline: "Patient access and appointments",
    teTagline: "రోగుల నమోదు మరియు అపాయింట్‌మెంట్లు",
  },
  doctor: {
    enName: "Doctor",
    teName: "డాక్టర్ (Doctor)",
    enTagline: "Consultations and clinical orders",
    teTagline: "సంప్రదింపులు మరియు వైద్య ఆదేశాలు",
  },
  emergency: {
    enName: "Emergency",
    teName: "అత్యవసర విభాగం (Emergency)",
    enTagline: "Triage and urgent care",
    teTagline: "ట్రయేజ్ మరియు అత్యవసర సేవలు",
  },
  nursing: {
    enName: "Nursing",
    teName: "నర్సింగ్ (Nursing)",
    enTagline: "Care tasks and handovers",
    teTagline: "నర్సింగ్ సంరక్షణ మరియు హ్యాండోవర్",
  },
  ipd: {
    enName: "IPD",
    teName: "ఇన్‌పేషెంట్ (IPD)",
    enTagline: "Admissions and beds",
    teTagline: "అడ్మిషన్లు మరియు పడకలు",
  },
  icu: {
    enName: "ICU",
    teName: "ఐసియు (ICU)",
    enTagline: "Critical care",
    teTagline: "క్రిటికల్ కేర్",
  },
  "operation-theatre": {
    enName: "Operation Theatre",
    teName: "ఆపరేషన్ థియేటర్",
    hiName: "ऑपरेशन थिएटर",
    urName: "آپریشن تھیٹر",
    enTagline: "Surgical coordination",
    teTagline: "శస్త్రచికిత్స సమన్వయం",
    hiTagline: "शस्त्रक्रिया समन्वय",
    urTagline: "جراحی کی ہم آہنگی",
  },
  maternity: {
    enName: "Maternity",
    teName: "ప్రసూతి విభాగం (Maternity)",
    hiName: "प्रसूति एवं नवजात",
    urName: "زچگی اور نومولود",
    enTagline: "Maternal and newborn care",
    teTagline: "తల్లి మరియు నవజాత శిశు సంరక్షణ",
    hiTagline: "मातृ एवं नवजात देखभाल",
    urTagline: "زچگی اور نومولود کی دیکھ بھال",
  },
  laboratory: {
    enName: "Laboratory",
    teName: "ప్రయోగశాల (Laboratory)",
    hiName: "प्रयोगशाला",
    urName: "لیبارٹری",
    enTagline: "Samples and verified results",
    teTagline: "నమూనాలు మరియు పరీక్ష ఫలితాలు",
    hiTagline: "नमूने और सत्यापित परिणाम",
    urTagline: "نمونے اور تصدیق شدہ نتائج",
  },
  radiology: {
    enName: "Radiology",
    teName: "రేడియాలజీ (Radiology)",
    hiName: "रेडियोलॉजी",
    urName: "ریڈیولوجی",
    enTagline: "Imaging and reports",
    teTagline: "స్కానింగ్ మరియు నివేదికలు",
    hiTagline: "इमेजिंग और रिपोर्ट",
    urTagline: "امیجنگ اور رپورٹس",
  },
  "blood-bank": {
    enName: "Blood Bank",
    teName: "బ్లడ్ బ్యాంక్",
    hiName: "रक्त बैंक",
    urName: "بلڈ بینک",
    enTagline: "Blood requests and traceability",
    teTagline: "రక్త అభ్యర్థనలు మరియు నిల్వ",
    hiTagline: "रक्त अनुरोध और स्थिति",
    urTagline: "خون کی درخواستیں اور صورتحال",
  },
  pharmacy: {
    enName: "Pharmacy",
    teName: "ఫార్మసీ (Pharmacy)",
    hiName: "फ़ार्मेसी",
    urName: "فارمیسی",
    enTagline: "Dispensing and medicine stock",
    teTagline: "మందుల జాబితా మరియు ప్రిస్క్రిప్షన్లు",
    hiTagline: "दवा वितरण और स्टॉक",
    urTagline: "دوا کی فراہمی اور اسٹاک",
  },
  billing: {
    enName: "Billing",
    teName: "బిల్లింగ్ (Billing)",
    enTagline: "Invoices and collections",
    teTagline: "బిల్లులు మరియు వసూళ్లు",
  },
  insurance: {
    enName: "Insurance",
    teName: "భీమా (Insurance)",
    enTagline: "Claims and schemes",
    teTagline: "క్లెయిమ్స్ మరియు పథకాలు",
  },
  finance: {
    enName: "Finance",
    teName: "ఫైనాన్స్ (Finance)",
    enTagline: "Accounting and reconciliation",
    teTagline: "ఖాతాలు మరియు రీఫండ్ ఆమోదం",
  },
  hrms: {
    enName: "HRMS",
    teName: "మానవ వనరులు (HRMS)",
    enTagline: "Employee lifecycle",
    teTagline: "ఉద్యోగుల నిర్వహణ",
  },
  "supply-chain": {
    enName: "Supply Chain",
    teName: "సరఫరా విభాగం",
    enTagline: "Procurement and inventory",
    teTagline: "కొనుగోళ్లు మరియు నిల్వలు",
  },
  facilities: {
    enName: "Facilities",
    teName: "వసతులు (Facilities)",
    hiName: "सुविधाएँ",
    urName: "سہولیات",
    enTagline: "Assets and hospital services",
    teTagline: "ఆస్తులు మరియు ఆసుపత్రి సేవలు",
    hiTagline: "संपत्ति और अस्पताल सेवाएँ",
    urTagline: "اثاثے اور ہسپتال خدمات",
  },
  "medical-records": {
    enName: "Medical Records",
    teName: "వైద్య రికార్డులు (MRD)",
    enTagline: "Authorized records",
    teTagline: "వైద్య రికార్డుల నిర్వహణ",
  },
  quality: {
    enName: "Quality",
    teName: "నాణ్యత (Quality)",
    enTagline: "Incidents and improvement",
    teTagline: "నాణ్యత మరియు మెరుగుదల",
  },
  patient: {
    enName: "Patient",
    teName: "రోగి పోర్టల్ (Patient)",
    enTagline: "Your health services",
    teTagline: "మీ ఆరోగ్య సేవలు",
  },
  "public-website": {
    enName: "Public Website",
    teName: "పబ్లిక్ వెబ్‌సైట్",
    enTagline: "Hospital information",
    teTagline: "ఆసుపత్రి సమాచారం",
  },
};

const TAB_TRANSLATIONS: Record<string, { en: string; te: string; hi?: string; ur?: string }> = {
  "Emergency Intake": { en: "Emergency Intake", te: "అత్యవసర నమోదు", hi: "आपातकालीन पंजीकरण", ur: "ہنگامی اندراج" },
  "Emergency Status": { en: "Emergency Status", te: "అత్యవసర స్థితి", hi: "आपातकालीन स्थिति", ur: "ہنگامی حیثیت" },
  "Emergency Cases": { en: "Emergency Cases", te: "అత్యవసర కేసులు", hi: "आपातकालीन मामले", ur: "ہنگامی کیسز" },
  "Emergency Access": { en: "Emergency Access", te: "అత్యవసర యాక్సెస్", hi: "आपातकालीन पहुँच", ur: "ہنگامی رسائی" },
  Overview: { en: "Overview", te: "అవలోకనం (Overview)", hi: "अवलोकन", ur: "جائزہ" },
  "Laboratory Reports": { en: "Laboratory Reports", te: "ప్రయోగశాల నివేదికలు", hi: "प्रयोगशाला रिपोर्ट", ur: "لیبارٹری رپورٹس" },
  "Radiology Reports": { en: "Radiology Reports", te: "రేడియాలజీ నివేదికలు", hi: "रेडियोलॉजी रिपोर्ट", ur: "ریڈیولوجی رپورٹس" },
  "Health Progress": { en: "Health Progress", te: "ఆరోగ్య పురోగతి", hi: "स्वास्थ्य प्रगति", ur: "صحت کی پیش رفت" },
  "Insurance Information": { en: "Insurance Information", te: "బీమా సమాచారం", hi: "बीमा जानकारी", ur: "انشورنس کی معلومات" },
  "Contact Reception": { en: "Contact Reception", te: "రిసెప్షన్‌ను సంప్రదించండి", hi: "रिसेप्शन से संपर्क", ur: "ریسیپشن سے رابطہ" },
  "Help & Contact": { en: "Help & Contact", te: "సహాయం & సంప్రదింపు", hi: "सहायता और संपर्क", ur: "مدد اور رابطہ" },
  Accounts: { en: "Accounts", te: "ఖాతాలు & పాత్రలు", hi: "खाते और भूमिकाएँ", ur: "اکاؤنٹس اور کردار" },
  Audit: { en: "Audit", te: "ఆడిట్ లాగ్", hi: "ऑडिट लॉग", ur: "آڈٹ لاگ" },
  Configuration: { en: "Configuration", te: "సెట్టింగులు", hi: "सेटिंग्स", ur: "ترتیبات" },
  Patients: { en: "Patients", te: "రోగులు" },
  Appointments: { en: "Appointments", te: "అపాయింట్‌మెంట్లు", hi: "अपॉइंटमेंट", ur: "اپائنٹمنٹس" },
  Queue: { en: "Queue", te: "క్యూ & టోకెన్లు" },
  Consultations: { en: "Consultations", te: "సంప్రదింపులు" },
  Orders: { en: "Orders", te: "ఆర్డర్లు", hi: "ऑर्डर", ur: "آرڈرز" },
  "Assigned patients": { en: "Assigned patients", te: "కేటాయించిన రోగులు" },
  "Care tasks": { en: "Care tasks", te: "సంరక్షణ పనులు" },
  Handover: { en: "Handover", te: "హ్యాండోవర్" },
  Prescriptions: { en: "Prescriptions", te: "ప్రిస్క్రిప్షన్లు", hi: "नुस्खे", ur: "نسخے" },
  Stock: { en: "Stock", te: "స్టాక్ & పంపిణీ", hi: "स्टॉक और वितरण", ur: "اسٹاک اور فراہمی" },
  Invoices: { en: "Invoices", te: "బిల్లులు (Invoices)" },
  Payments: { en: "Payments", te: "చెల్లింపులు" },
  Refunds: { en: "Refunds", te: "రీఫండ్లు" },
  Ledger: { en: "Ledger", te: "లెడ్జర్" },
  Expenses: { en: "Expenses", te: "ఖర్చులు (ప్రణాళికలో)" },
  Reports: { en: "Reports", te: "నివేదికలు", hi: "रिपोर्ट", ur: "رپورٹس" },
  Performance: { en: "Performance", te: "పనితీరు" },
  Triage: { en: "Triage", te: "ట్రయేజ్" },
  Capacity: { en: "Capacity", te: "సామర్థ్యం" },
  Admissions: { en: "Admissions", te: "అడ్మిషన్లు" },
  Beds: { en: "Beds", te: "పడకలు" },
  Discharge: { en: "Discharge", te: "డిశ్చార్జ్" },
  Census: { en: "Census", te: "రోగుల సంఖ్య" },
  Observations: { en: "Observations", te: "పరిశీలనలు" },
  Schedule: { en: "Schedule", te: "షెడ్యూల్", hi: "अनुसूची", ur: "شیڈول" },
  Checklists: { en: "Checklists", te: "చెక్‌లిస్ట్‌లు", hi: "जाँच सूची", ur: "چیک لسٹ" },
  "Theatre Rooms": { en: "Theatre Rooms", te: "థియేటర్ గదులు", hi: "थिएटर कक्ष", ur: "تھیٹر کمرے" },
  "Availability Check": { en: "Availability Check", te: "లభ్యత తనిఖీ", hi: "उपलब्धता जाँच", ur: "دستیابی کی جانچ" },
  "Utilization Report": { en: "Utilization Report", te: "వినియోగ నివేదిక", hi: "उपयोग रिपोर्ट", ur: "استعمال کی رپورٹ" },
  Delivery: { en: "Delivery", te: "ప్రసవం", hi: "प्रसव", ur: "زچگی" },
  "Maternity Episodes": { en: "Maternity Episodes", te: "ప్రసూతి కేసులు", hi: "प्रसूति प्रकरण", ur: "زچگی کے کیسز" },
  "Newborn Register": { en: "Newborn Register", te: "నవజాత శిశు రిజిస్టర్", hi: "नवजात रजिस्टर", ur: "نومولود رجسٹر" },
  "Postnatal Checkups": { en: "Postnatal Checkups", te: "ప్రసవానంతర పరీక్షలు", hi: "प्रसवोत्तर जाँच", ur: "زچگی کے بعد معائنہ" },
  "Blood Requests": { en: "Blood Requests", te: "రక్త అభ్యర్థనలు", hi: "रक्त अनुरोध", ur: "خون کی درخواستیں" },
  "Billing Traces": { en: "Billing Traces", te: "బిల్లింగ్ వివరాలు", hi: "बिलिंग विवरण", ur: "بلنگ تفصیلات" },
  "Test Catalog": { en: "Test Catalog", te: "పరీక్షల జాబితా", hi: "परीक्षण सूची", ur: "ٹیسٹ کیٹلاگ" },
  Samples: { en: "Samples", te: "నమూనాలు", hi: "नमूने", ur: "نمونے" },
  Processing: { en: "Processing", te: "ప్రాసెసింగ్", hi: "प्रोसेसिंग", ur: "پروسیسنگ" },
  Results: { en: "Results", te: "ఫలితాలు", hi: "परिणाम", ur: "نتائج" },
  Verification: { en: "Verification", te: "ధృవీకరణ", hi: "सत्यापन", ur: "تصدیق" },
  "Result Approval": { en: "Result Approval", te: "ఫలిత ఆమోదం", hi: "परिणाम स्वीकृति", ur: "نتائج کی منظوری" },
  "Critical Results": { en: "Critical Results", te: "క్రిటికల్ ఫలితాలు", hi: "गंभीर परिणाम", ur: "نازک نتائج" },
  Requests: { en: "Requests", te: "అభ్యర్థనలు", hi: "अनुरोध", ur: "درخواستیں" },
  Units: { en: "Units", te: "యూనిట్లు", hi: "इकाइयाँ", ur: "یونٹس" },
  Claims: { en: "Claims", te: "క్లెయిమ్స్" },
  Authorizations: { en: "Authorizations", te: "అనుమతులు" },
  Employees: { en: "Employees", te: "ఉద్యోగులు" },
  Attendance: { en: "Attendance", te: "హాజరు" },
  Payroll: { en: "Payroll", te: "వేతనాలు" },
  "Purchase orders": { en: "Purchase orders", te: "కొనుగోలు ఆర్డర్లు" },
  Assets: { en: "Assets", te: "ఆస్తులు", hi: "संपत्ति", ur: "اثاثے" },
  Cleaning: { en: "Cleaning", te: "శుభ్రత" },
  Dietary: { en: "Dietary", te: "ఆహారం" },
  CSSD: { en: "CSSD", te: "స్టెరైల్ సేవలు", hi: "सीएसएसडी", ur: "سی ایس ایس ڈی" },
  Records: { en: "Records", te: "రికార్డులు" },
  Disclosure: { en: "Disclosure", te: "బహిర్గతం" },
  Incidents: { en: "Incidents", te: "సంఘటనలు" },
  Actions: { en: "Actions", te: "చర్యలు" },
  "My reports": { en: "My reports", te: "నా నివేదికలు" },
  "My bills": { en: "My bills", te: "నా బిల్లులు" },
  "My Profile": { en: "My Profile", te: "నా వివరాలు (Profile)", hi: "मेरी प्रोफ़ाइल", ur: "میری پروفائل" },
  "Queue Status": { en: "Queue Status", te: "క్యూ స్థితి", hi: "कतार स्थिति", ur: "قطار کی حالت" },
  "Bills & Receipts": { en: "Bills & Receipts", te: "బిల్లులు & రసీదులు", hi: "बिल और रसीदें", ur: "بل اور رسیدیں" },
  "Help & Support": { en: "Help & Support", te: "సహాయం & మద్దతు", hi: "सहायता", ur: "مدد اور معاونت" },
  Services: { en: "Services", te: "సేవలు" },
  Contact: { en: "Contact", te: "సంప్రదించండి" },
};

const CORE_STRINGS = {
  en: {
    themeToggle: "Theme",
    workspaceGateway: "Workspace gateway",
    signOut: "Sign out",
    footerCopy:
      "NextCare • Lakshmi Kishore Super Speciality Hospital • Fictional demonstration only",
    heroEyebrow: "CONNECTED CARE • ONE HOSPITAL",
    gatewayTitle: "Every department. One connected hospital.",
    gatewaySubtitle:
      "Choose a dedicated workspace to explore the NextCare digital ecosystem.",
    chooseWorkspaceTitle: "Choose your workspace",
    chooseWorkspaceDesc:
      "Separate experiences, centralized Django IAM identity, and shared patient records.",
    portalSuffix: "portal",
    portalTaglineSuffix: "Secure workspace access",
    patientSignInTitle: "Patient Portal Sign In",
    staffSignInTitle: "Sign in",
    iamBannerDescPrefix: "Central NextCare IAM • Server-verified",
    usernameLabel: "Username",
    passwordLabel: "Password",
    signingIn: "Signing in...",
    backToGateway: "Back to gateway",
    credentialsRequiredError: "Username and password are required.",
    patientPortalHint:
      "Patient portal accounts are isolated from staff workspaces. Assisted registration is available at Reception without an email address.",
    staffPortalHint:
      "Staff credentials and workspace grants are validated by the centralized Django IAM service. Unauthorized portal access is denied and audited.",
    switchWorkspace: "Switch workspace",
    workspacePrefix: "WORKSPACE",
    authenticatedSession: "Authenticated session",
    loadingDefault: "Loading workspace...",
    verifyingSession: "Verifying authenticated session...",
    errorDefaultTitle: "Unable to complete request",
    tryAgain: "Try again",
    confirm: "Confirm",
    cancel: "Cancel",
    deferredPreviewHeading: "Deferred module — layout preview only",
    deferredPreviewBadge: "Deferred / Preview",
    deferredPreviewBody:
      "This workspace is tracked in the 44-module register for subsequent phases and does not execute clinical or financial transactions in Sprint 1.",
    tabPreviewTitle: "Deferred tab — layout preview",
    tabPreviewBody:
      "Module layout preview for this deferred section — transaction workflows remain scheduled for subsequent phases; active Sprint 1 workflows remain available in implemented tabs.",
  },
  te: {
    themeToggle: "థీమ్",
    workspaceGateway: "పోర్టల్ గేట్‌వే",
    signOut: "లాగ్ అవుట్",
    footerCopy:
      "నెక్స్ట్‌కేర్ • లక్ష్మీ కిషోర్ సూపర్ స్పెషాలిటీ ఆసుపత్రి • ప్రదర్శన కోసం మాత్రమే",
    heroEyebrow: "సమన్వయ వైద్యం • ఒకే ఆసుపత్రి",
    gatewayTitle: "ప్రతి విభాగం. ఒకే అనుసంధానిత ఆసుపత్రి.",
    gatewaySubtitle:
      "నెక్స్ట్‌కేర్ డిజిటల్ వ్యవస్థను వీక్షించడానికి మీ విభాగ వర్క్‌స్పేస్‌ను ఎంచుకోండి.",
    chooseWorkspaceTitle: "మీ విభాగాన్ని ఎంచుకోండి",
    chooseWorkspaceDesc:
      "వేర్వేరు విభాగ పోర్టల్స్, కేంద్రీకృత Django IAM గుర్తింపు మరియు ఉమ్మడి రోగి రికార్డులు.",
    portalSuffix: "పోర్టల్",
    portalTaglineSuffix: "సురక్షిత వర్క్‌స్పేస్ ప్రవేశం",
    patientSignInTitle: "రోగి పోర్టల్ సైన్ ఇన్",
    staffSignInTitle: "సైన్ ఇన్",
    iamBannerDescPrefix: "కేంద్రీకృత NextCare IAM • సర్వర్-ధృవీకృత ప్రవేశం:",
    usernameLabel: "వినియోగదారు పేరు (Username)",
    passwordLabel: "పాస్‌వర్డ్ (Password)",
    signingIn: "లాగిన్ అవుతోంది...",
    backToGateway: "గేట్‌వేకు తిరిగి వెళ్ళండి",
    credentialsRequiredError: "వినియోగదారు పేరు మరియు పాస్‌వర్డ్ తప్పనిసరి.",
    patientPortalHint:
      "రోగి పోర్టల్ ఖాతాలు సిబ్బంది వర్క్‌స్పేస్‌ల నుండి వేరుగా ఉంటాయి. ఇమెయిల్ లేకుండా రిసెప్షన్‌లో నమోదు చేసుకోవచ్చు.",
    staffPortalHint:
      "సిబ్బంది ఆధారాలు మరియు వర్క్‌స్పేస్ అనుమతులు కేంద్రీకృత IAM సర్వీస్ ద్వారా ధృవీకరించబడతాయి.",
    switchWorkspace: "వర్క్‌స్పేస్ మార్చండి",
    workspacePrefix: "వర్క్‌స్పేస్",
    authenticatedSession: "ధృవీకరించబడిన సెషన్",
    loadingDefault: "వర్క్‌స్పేస్ లోడ్ అవుతోంది...",
    verifyingSession: "సెషన్ ధృవీకరించబడుతోంది...",
    errorDefaultTitle: "అభ్యర్థన పూర్తి కాలేదు",
    tryAgain: "మళ్ళీ ప్రయత్నించండి",
    confirm: "నిర్ధారించండి",
    cancel: "రద్దు చేయండి",
    deferredPreviewHeading: "వాయిదా వేసిన మాడ్యూల్ — లేఅవుట్ ప్రివ్యూ మాత్రమే",
    deferredPreviewBadge: "వాయిదా / ప్రివ్యూ",
    deferredPreviewBody:
      "ఈ వర్క్‌స్పేస్ తదుపరి దశల కోసం నమోదు చేయబడింది; Sprint 1 లో ఇక్కడ లావాదేవీలు అమలు చేయబడలేదు.",
    tabPreviewTitle: "వాయిదా వేసిన ట్యాబ్ — ప్రివ్యూ మాత్రమే",
    tabPreviewBody:
      "ఈ విభాగం తదుపరి దశలకు వాయిదా వేయబడింది; అందుబాటులో ఉన్న ట్యాబ్‌లలో Sprint 1 సేవలను ఉపయోగించండి.",
  },
} as const;

export type CoreStringKey = keyof typeof CORE_STRINGS.en;

const EXTRA_CORE_STRINGS: Record<Exclude<DashboardLanguage, UiLanguage>, Partial<Record<CoreStringKey, string>>> = {
  hi: {
    workspacePrefix: "कार्यस्थान",
    heroEyebrow: "एकीकृत देखभाल • एक अस्पताल",
    switchWorkspace: "कार्यस्थान बदलें",
    signOut: "साइन आउट",
  },
  ur: {
    workspacePrefix: "ورک اسپیس",
    heroEyebrow: "مربوط نگہداشت • ایک ہسپتال",
    switchWorkspace: "ورک اسپیس تبدیل کریں",
    signOut: "سائن آؤٹ",
  },
};

export function getCoreText(lang: DashboardLanguage, key: CoreStringKey): string {
  if (lang === "en" || lang === "te") return CORE_STRINGS[lang][key];
  return EXTRA_CORE_STRINGS[lang][key] ?? CORE_STRINGS.en[key];
}

export function getPortalDisplayName(slug: string, fallbackName: string, lang: DashboardLanguage): string {
  if (slug === "patient" && lang === "hi") return "मरीज";
  if (slug === "patient" && lang === "ur") return "مریض";
  if (slug === "blood-bank" && lang === "hi") return "रक्त बैंक";
  if (slug === "blood-bank" && lang === "ur") return "بلڈ بینک";
  if (slug === "insurance" && lang === "hi") return "बीमा";
  if (slug === "insurance" && lang === "ur") return "انشورنس";
  const entry = PORTAL_TRANSLATIONS[slug];
  if (!entry) return fallbackName;
  if (lang === "te") return entry.teName;
  if (lang === "hi") return entry.hiName ?? entry.enName;
  if (lang === "ur") return entry.urName ?? entry.enName;
  return entry.enName;
}

export function getPortalDisplayTagline(
  slug: string,
  fallbackTagline: string,
  lang: DashboardLanguage,
): string {
  if (slug === "patient" && lang === "hi") return "स्वास्थ्य सेवाएँ और रिकॉर्ड";
  if (slug === "patient" && lang === "ur") return "صحت کی خدمات اور ریکارڈ";
  if (slug === "blood-bank" && lang === "hi") return "रक्त अनुरोध और स्थिति";
  if (slug === "blood-bank" && lang === "ur") return "خون کی درخواستیں اور صورتحال";
  if (slug === "insurance" && lang === "hi") return "दावे और योजनाएँ";
  if (slug === "insurance" && lang === "ur") return "کلیمز اور اسکیمیں";
  const entry = PORTAL_TRANSLATIONS[slug];
  if (!entry) return fallbackTagline;
  if (lang === "te") return entry.teTagline;
  if (lang === "hi") return entry.hiTagline ?? entry.enTagline;
  if (lang === "ur") return entry.urTagline ?? entry.enTagline;
  return entry.enTagline;
}

export function getTabDisplayLabel(tabKey: string, lang: DashboardLanguage): string {
  if (lang === "hi" && tabKey === "Requests") return "अनुरोध";
  if (lang === "hi" && tabKey === "Units") return "इकाइयाँ";
  if (lang === "ur" && tabKey === "Requests") return "درخواستیں";
  if (lang === "ur" && tabKey === "Units") return "یونٹس";
  if (lang === "hi" && tabKey === "Claims") return "दावे";
  if (lang === "hi" && tabKey === "Authorizations") return "पूर्व-अनुमतियाँ";
  if (lang === "ur" && tabKey === "Claims") return "کلیمز";
  if (lang === "ur" && tabKey === "Authorizations") return "پیشگی منظوری";
  const entry = TAB_TRANSLATIONS[tabKey];
  if (!entry) return tabKey;
  return entry[lang] ?? entry.en;
}

interface I18nContextValue {
  language: UiLanguage;
  setLanguage: (lang: UiLanguage) => void;
  toggleLanguage: () => void;
  t: (key: CoreStringKey) => string;
}

const I18nContext = createContext<I18nContextValue>({
  language: "en",
  setLanguage: () => {},
  toggleLanguage: () => {},
  t: (key) => CORE_STRINGS.en[key],
});

export function I18nProvider({ children }: { children: ReactNode }) {
  const [language, setLanguageState] = useState<UiLanguage>(() => readStoredUiLanguage());

  const setLanguage = useCallback((next: UiLanguage) => {
    setLanguageState(next);
    writeStoredUiLanguage(next);
    if (typeof document !== "undefined") {
      document.documentElement.lang = next;
      document.documentElement.dir = "ltr";
    }
  }, []);

  const toggleLanguage = useCallback(() => {
    setLanguageState((prev) => {
      const next: UiLanguage = prev === "en" ? "te" : "en";
      writeStoredUiLanguage(next);
      if (typeof document !== "undefined") {
        document.documentElement.lang = next;
        document.documentElement.dir = "ltr";
      }
      return next;
    });
  }, []);

  useEffect(() => {
    if (typeof document !== "undefined") {
      document.documentElement.lang = language;
      document.documentElement.dir = "ltr";
    }
  }, [language]);

  const t = useCallback(
    (key: CoreStringKey) => getCoreText(language, key),
    [language],
  );

  return createElement(
    I18nContext.Provider,
    { value: { language, setLanguage, toggleLanguage, t } },
    children,
  );
}

export function useI18n(): I18nContextValue {
  return useContext(I18nContext);
}
