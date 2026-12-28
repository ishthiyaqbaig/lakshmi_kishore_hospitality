import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from "react";

import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { extractApiErrorMessage } from "@/features/administration/api";
import type { DashboardLanguage } from "@/lib/i18n/translations";

import {
  listPatientPortalDelegations,
  listPatientPortalDependents,
  requestPatientPortalDelegation,
  revokePatientPortalDelegation,
  verifyPatientPortalDelegation,
  type PatientPortalDelegation,
  type PatientPortalContextSelection,
} from "./patientPortalApi";

const COPY = {
  en: {
    title: "Dependents & Authorized Access",
    intro:
      "Switch only to a dependent with active, verified consent. Access is checked again by the server for every record request.",
    self: "My records",
    switchTo: "View dependent",
    selected: "Current record context",
    noDependents: "No active authorized dependents are available.",
    noDelegations: "No delegation requests or grants are recorded.",
    loading: "Loading authorized access…",
    error: "Unable to load authorized access",
    retry: "Retry",
    grants: "Delegations and consent",
    relationship: "Relationship",
    scopes: "Granted scopes",
    clinical: "Clinical records",
    appointments: "Appointments",
    billing: "Billing",
    expires: "Expires",
    noExpiry: "No expiry date",
    approve: "Approve consent",
    reject: "Reject request",
    revoke: "Revoke access",
    revokeReason: "Reason for revoking access",
    confirmRevoke: "Confirm revocation",
    cancel: "Cancel",
    actionError: "Unable to update this delegation",
    pending: "Pending consent / verification",
    active: "Active",
    expired: "Expired",
    revoked: "Revoked",
    rejected: "Rejected",
    requestBlocked:
      "New delegation requests require a safe patient and portal-account selection contract. This portal does not search or link accounts by mobile number.",
    requestTitle: "Request dependent access",
    patientId: "Patient record ID",
    chooseRelationship: "Select relationship",
    expiryInput: "Optional expiry",
    submitRequest: "Submit access request",
    submittingRequest: "Submitting?",
    scopeRequired: "Select at least one access scope.",
    requested:
      "Access request submitted. No record access is granted until verification.",
    requestHelp:
      "Requests remain pending until the subject patient or authorized staff verifies them. This portal does not search or link accounts by mobile number.",
  },
  te: {
    title: "ఆధారితులు మరియు అధీకృత ప్రాప్యత",
    intro:
      "సక్రియంగా ధృవీకరించిన సమ్మతి ఉన్న ఆధారితుడిని మాత్రమే ఎంచుకోండి. ప్రతి రికార్డు అభ్యర్థనను సర్వర్ మళ్లీ తనిఖీ చేస్తుంది.",
    self: "నా రికార్డులు",
    switchTo: "ఆధారితుడి రికార్డులు",
    selected: "ప్రస్తుత రికార్డు సందర్భం",
    noDependents: "సక్రియ అధీకృత ఆధారితులు లేరు.",
    noDelegations: "ప్రాప్యత అభ్యర్థనలు లేదా అనుమతులు లేవు.",
    loading: "అధీకృత ప్రాప్యతను లోడ్ చేస్తోంది…",
    error: "అధీకృత ప్రాప్యతను లోడ్ చేయలేకపోయాం",
    retry: "మళ్లీ ప్రయత్నించండి",
    grants: "ప్రాప్యత మరియు సమ్మతి",
    relationship: "సంబంధం",
    scopes: "అనుమతించిన పరిధులు",
    clinical: "వైద్య రికార్డులు",
    appointments: "అపాయింట్‌మెంట్లు",
    billing: "బిల్లింగ్",
    expires: "గడువు",
    noExpiry: "గడువు లేదు",
    approve: "సమ్మతిని ఆమోదించండి",
    reject: "అభ్యర్థనను తిరస్కరించండి",
    revoke: "ప్రాప్యతను రద్దు చేయండి",
    revokeReason: "రద్దు కారణం",
    confirmRevoke: "రద్దును నిర్ధారించండి",
    cancel: "రద్దు చేయండి",
    actionError: "ఈ అనుమతిని మార్చలేకపోయాం",
    pending: "సమ్మతి / ధృవీకరణ పెండింగ్‌లో ఉంది",
    active: "సక్రియం",
    expired: "గడువు ముగిసింది",
    revoked: "రద్దు చేయబడింది",
    rejected: "తిరస్కరించబడింది",
    requestBlocked:
      "కొత్త ప్రాప్యత అభ్యర్థనలకు రోగి మరియు పోర్టల్ ఖాతాను సురక్షితంగా ఎంచుకునే ఒప్పందం అవసరం. మొబైల్ నంబర్‌తో ఖాతాలను వెతకడం లేదా అనుసంధానించడం లేదు.",
    requestTitle:
      "\u0c06\u0c27\u0c3e\u0c30\u0c3f\u0c24\u0c41\u0c32\u0c41 \u0c2a\u0c4d\u0c30\u0c3e\u0c2a\u0c4d\u0c24\u0c24\u0c28\u0c41 \u0c05\u0c2d\u0c4d\u0c2f\u0c30\u0c4d\u0c25\u0c3f\u0c02\u0c1a\u0c02\u0c21\u0c3f",
    patientId:
      "\u0c30\u0c4b\u0c17\u0c3f \u0c30\u0c3f\u0c15\u0c3e\u0c30\u0c4d\u0c21\u0c41 ID",
    chooseRelationship:
      "\u0c38\u0c02\u0c2c\u0c02\u0c27\u0c3e\u0c28\u0c4d\u0c28\u0c3f \u0c0e\u0c02\u0c1a\u0c41\u0c15\u0c4b\u0c02\u0c21\u0c3f",
    expiryInput:
      "\u0c10\u0c1a\u0c4d\u0c1b\u0c3f\u0c15 \u0c17\u0c21\u0c41\u0c35\u0c41",
    submitRequest:
      "\u0c2a\u0c4d\u0c30\u0c3e\u0c2a\u0c4d\u0c24\u0c24 \u0c05\u0c2d\u0c4d\u0c2f\u0c30\u0c4d\u0c25\u0c28 \u0c2a\u0c02\u0c2a\u0c02\u0c21\u0c3f",
    submittingRequest:
      "\u0c2a\u0c02\u0c2a\u0c41\u0c24\u0c4b\u0c02\u0c26\u0c3f?",
    scopeRequired:
      "\u0c15\u0c28\u0c40\u0c38\u0c02 \u0c12\u0c15 \u0c2a\u0c4d\u0c30\u0c3e\u0c2a\u0c4d\u0c24\u0c24 \u0c2a\u0c30\u0c3f\u0c27\u0c3f\u0c28\u0c3f \u0c0e\u0c02\u0c1a\u0c41\u0c15\u0c4b\u0c02\u0c21\u0c3f.",
    requested:
      "\u0c2a\u0c4d\u0c30\u0c3e\u0c2a\u0c4d\u0c24\u0c24 \u0c05\u0c2d\u0c4d\u0c2f\u0c30\u0c4d\u0c25\u0c28 \u0c2a\u0c02\u0c2a\u0c2c\u0c21\u0c3f\u0c02\u0c26\u0c3f. \u0c27\u0c43\u0c35\u0c40\u0c15\u0c30\u0c3f\u0c02\u0c1a\u0c47 \u0c35\u0c30\u0c15\u0c41 \u0c30\u0c3f\u0c15\u0c3e\u0c30\u0c4d\u0c21\u0c41 \u0c2a\u0c4d\u0c30\u0c3e\u0c2a\u0c4d\u0c24\u0c24 \u0c09\u0c02\u0c21\u0c26\u0c41.",
    requestHelp:
      "\u0c30\u0c4b\u0c17\u0c3f \u0c32\u0c47\u0c26\u0c3e \u0c05\u0c27\u0c40\u0c15\u0c43\u0c24 \u0c38\u0c3f\u0c2c\u0c4d\u0c2c\u0c02\u0c26\u0c3f \u0c27\u0c43\u0c35\u0c40\u0c15\u0c30\u0c3f\u0c02\u0c1a\u0c47 \u0c35\u0c30\u0c15\u0c41 \u0c05\u0c2d\u0c4d\u0c2f\u0c30\u0c4d\u0c25\u0c28 \u0c2a\u0c46\u0c02\u0c21\u0c3f\u0c02\u0c17\u0c4d\u0c32\u0c4b \u0c09\u0c02\u0c1f\u0c41\u0c02\u0c26\u0c3f. \u0c2e\u0c4a\u0c2c\u0c48\u0c32\u0c4d \u0c28\u0c02\u0c2c\u0c30\u0c4d \u0c26\u0c4d\u0c35\u0c3e\u0c30\u0c3e \u0c16\u0c3e\u0c24\u0c3e\u0c32\u0c28\u0c41 \u0c35\u0c46\u0c24\u0c15\u0c26\u0c41.",
  },
  hi: {
    title: "आश्रित और अधिकृत पहुँच",
    intro:
      "केवल सक्रिय, सत्यापित सहमति वाले आश्रित को चुनें। सर्वर हर रिकॉर्ड अनुरोध पर अनुमति फिर जाँचता है।",
    self: "मेरे रिकॉर्ड",
    switchTo: "आश्रित के रिकॉर्ड देखें",
    selected: "वर्तमान रिकॉर्ड संदर्भ",
    noDependents: "कोई सक्रिय अधिकृत आश्रित उपलब्ध नहीं है।",
    noDelegations: "कोई पहुँच अनुरोध या अनुमति दर्ज नहीं है।",
    loading: "अधिकृत पहुँच लोड हो रही है…",
    error: "अधिकृत पहुँच लोड नहीं हो सकी",
    retry: "फिर कोशिश करें",
    grants: "अनुमति और सहमति",
    relationship: "संबंध",
    scopes: "दी गई अनुमतियाँ",
    clinical: "चिकित्सा रिकॉर्ड",
    appointments: "अपॉइंटमेंट",
    billing: "बिलिंग",
    expires: "समाप्ति",
    noExpiry: "समाप्ति तिथि नहीं",
    approve: "सहमति दें",
    reject: "अनुरोध अस्वीकार करें",
    revoke: "पहुँच रद्द करें",
    revokeReason: "रद्द करने का कारण",
    confirmRevoke: "रद्द करने की पुष्टि करें",
    cancel: "रद्द करें",
    actionError: "यह अनुमति अपडेट नहीं हो सकी",
    pending: "सहमति / सत्यापन लंबित",
    active: "सक्रिय",
    expired: "समाप्त",
    revoked: "रद्द",
    rejected: "अस्वीकृत",
    requestBlocked:
      "नए अनुमति अनुरोध के लिए रोगी और पोर्टल खाते को सुरक्षित रूप से चुनने का अनुबंध आवश्यक है। यह पोर्टल मोबाइल नंबर से खाते नहीं खोजता या जोड़ता।",
    requestTitle:
      "\u0906\u0936\u094d\u0930\u093f\u0924 \u092a\u0939\u0941\u0901\u091a \u0915\u093e \u0905\u0928\u0941\u0930\u094b\u0927 \u0915\u0930\u0947\u0902",
    patientId:
      "\u0930\u094b\u0917\u0940 \u0930\u093f\u0915\u0949\u0930\u094d\u0921 ID",
    chooseRelationship:
      "\u0938\u0902\u092c\u0902\u0927 \u091a\u0941\u0928\u0947\u0902",
    expiryInput:
      "\u0935\u0948\u0915\u0932\u094d\u092a\u093f\u0915 \u0938\u092e\u093e\u092a\u094d\u0924\u093f",
    submitRequest:
      "\u092a\u0939\u0941\u0901\u091a \u0915\u093e \u0905\u0928\u0941\u0930\u094b\u0927 \u092d\u0947\u091c\u0947\u0902",
    submittingRequest:
      "\u092d\u0947\u091c\u093e \u091c\u093e \u0930\u0939\u093e \u0939\u0948?",
    scopeRequired:
      "\u0915\u092e \u0938\u0947 \u0915\u092e \u090f\u0915 \u092a\u0939\u0941\u0901\u091a \u0905\u0928\u0941\u092e\u0924\u093f \u091a\u0941\u0928\u0947\u0902.",
    requested:
      "\u092a\u0939\u0941\u0901\u091a \u0915\u093e \u0905\u0928\u0941\u0930\u094b\u0927 \u092d\u0947\u091c\u093e \u0917\u092f\u093e. \u0938\u0924\u094d\u092f\u093e\u092a\u0928 \u0924\u0915 \u0930\u093f\u0915\u093e\u0930\u094d\u0921 \u092a\u0939\u0941\u0901\u091a \u0928\u0939\u0940\u0902 \u092e\u093f\u0932\u0947\u0917\u0940.",
    requestHelp:
      "\u0930\u094b\u0917\u0940 \u092f\u093e \u0905\u0927\u093f\u0915\u0943\u0924 \u0915\u0930\u094d\u092e\u091a\u093e\u0930\u0940 \u0926\u094d\u0935\u093e\u0930\u093e \u0938\u0924\u094d\u092f\u093e\u092a\u0928 \u0924\u0915 \u0905\u0928\u0941\u0930\u094b\u0927 \u0932\u0902\u092c\u093f\u0924 \u0930\u0939\u0947\u0917\u093e. \u092f\u0939 \u092a\u094b\u0930\u094d\u091f\u0932 \u092e\u094b\u092c\u093e\u0907\u0932 \u0928\u0902\u092c\u0930 \u0938\u0947 \u0916\u093e\u0924\u0947 \u0928\u0939\u0940\u0902 \u0916\u094b\u091c\u0924\u093e.",
  },
  ur: {
    title: "زیرِ کفالت افراد اور مجاز رسائی",
    intro:
      "صرف فعال اور تصدیق شدہ رضامندی والے زیرِ کفالت فرد کو منتخب کریں۔ سرور ہر ریکارڈ درخواست پر اجازت دوبارہ جانچتا ہے۔",
    self: "میرے ریکارڈ",
    switchTo: "زیرِ کفالت فرد کے ریکارڈ دیکھیں",
    selected: "موجودہ ریکارڈ سیاق",
    noDependents: "کوئی فعال مجاز زیرِ کفالت فرد دستیاب نہیں۔",
    noDelegations: "رسائی کی کوئی درخواست یا اجازت موجود نہیں۔",
    loading: "مجاز رسائی لوڈ ہو رہی ہے…",
    error: "مجاز رسائی لوڈ نہیں ہو سکی",
    retry: "دوبارہ کوشش",
    grants: "رسائی اور رضامندی",
    relationship: "رشتہ",
    scopes: "دی گئی حدود",
    clinical: "طبی ریکارڈ",
    appointments: "ملاقاتیں",
    billing: "بلنگ",
    expires: "میعاد",
    noExpiry: "میعاد مقرر نہیں",
    approve: "رضامندی منظور کریں",
    reject: "درخواست مسترد کریں",
    revoke: "رسائی منسوخ کریں",
    revokeReason: "منسوخی کی وجہ",
    confirmRevoke: "منسوخی کی تصدیق",
    cancel: "منسوخ کریں",
    actionError: "یہ اجازت تبدیل نہیں ہو سکی",
    pending: "رضامندی / تصدیق زیرِ التوا",
    active: "فعال",
    expired: "میعاد ختم",
    revoked: "منسوخ",
    rejected: "مسترد",
    requestBlocked:
      "نئی رسائی کی درخواست کے لیے مریض اور پورٹل اکاؤنٹ کا محفوظ انتخاب درکار ہے۔ یہ پورٹل موبائل نمبر سے اکاؤنٹس تلاش یا منسلک نہیں کرتا۔",
    requestTitle:
      "\u0632\u06cc\u0631\u0650 \u06a9\u0641\u0627\u0644\u062a \u0641\u0631\u062f \u06a9\u06cc \u0631\u0633\u0627\u0626\u06cc \u06a9\u06cc \u062f\u0631\u062e\u0648\u0627\u0633\u062a",
    patientId:
      "\u0645\u0631\u06cc\u0636 \u06a9\u0627 \u0631\u06cc\u06a9\u0627\u0631\u0688 ID",
    chooseRelationship:
      "\u0631\u0634\u062a\u06c1 \u0645\u0646\u062a\u062e\u0628 \u06a9\u0631\u06cc\u06ba",
    expiryInput:
      "\u0627\u062e\u062a\u06cc\u0627\u0631\u06cc \u0645\u06cc\u0639\u0627\u062f",
    submitRequest:
      "\u0631\u0633\u0627\u0626\u06cc \u06a9\u06cc \u062f\u0631\u062e\u0648\u0627\u0633\u062a \u0628\u06be\u06cc\u062c\u06cc\u06ba",
    submittingRequest:
      "\u0628\u06be\u06cc\u062c\u06cc \u062c\u0627 \u0631\u06c1\u06cc \u06c1\u06d2?",
    scopeRequired:
      "\u06a9\u0645 \u0627\u0632 \u06a9\u0645 \u0627\u06cc\u06a9 \u0631\u0633\u0627\u0626\u06cc \u06a9\u06cc \u062d\u062f \u0645\u0646\u062a\u062e\u0628 \u06a9\u0631\u06cc\u06ba.",
    requested:
      "\u0631\u0633\u0627\u0626\u06cc \u06a9\u06cc \u062f\u0631\u062e\u0648\u0627\u0633\u062a \u0628\u06be\u06cc\u062c \u062f\u06cc \u06af\u0626\u06cc. \u062a\u0635\u062f\u06cc\u0642 \u062a\u06a9 \u0631\u06cc\u06a9\u0627\u0631\u0688 \u062a\u06a9 \u0631\u0633\u0627\u0626\u06cc \u0646\u06c1\u06cc\u06ba \u06c1\u0648\u06af\u06cc.",
    requestHelp:
      "\u0645\u0631\u06cc\u0636 \u06cc\u0627 \u0645\u062c\u0627\u0632 \u0639\u0645\u0644\u06d2 \u06a9\u06cc \u062a\u0635\u062f\u06cc\u0642 \u062a\u06a9 \u062f\u0631\u062e\u0648\u0627\u0633\u062a \u0632\u06cc\u0631\u0650 \u0627\u0644\u062a\u0648\u0627 \u0631\u06c1\u06d2 \u06af\u06cc. \u06cc\u06c1 \u067e\u0648\u0631\u0679\u0644 \u0645\u0648\u0628\u0627\u0626\u0644 \u0646\u0645\u0628\u0631 \u0633\u06d2 \u0627\u06a9\u0627\u0624\u0646\u0679 \u062a\u0644\u0627\u0634 \u0646\u06c1\u06cc\u06ba \u06a9\u0631\u062a\u0627.",
  },
} as const;

const RELATIONSHIP_LABELS: Record<
  DashboardLanguage,
  Record<PatientPortalDelegation["relationship"], string>
> = {
  en: {
    parent: "Parent",
    legal_guardian: "Legal guardian",
    spouse: "Spouse",
    child: "Adult child / caregiver",
    caregiver: "Authorized caregiver",
  },
  te: {
    parent: "తల్లిదండ్రి",
    legal_guardian: "చట్టబద్ధ సంరక్షకుడు",
    spouse: "జీవిత భాగస్వామి",
    child: "వయోజన సంతానం / సంరక్షకుడు",
    caregiver: "అధీకృత సంరక్షకుడు",
  },
  hi: {
    parent: "माता-पिता",
    legal_guardian: "कानूनी अभिभावक",
    spouse: "जीवनसाथी",
    child: "वयस्क संतान / देखभालकर्ता",
    caregiver: "अधिकृत देखभालकर्ता",
  },
  ur: {
    parent: "والدین",
    legal_guardian: "قانونی سرپرست",
    spouse: "شریکِ حیات",
    child: "بالغ اولاد / نگہداشت کرنے والا",
    caregiver: "مجاز نگہداشت کرنے والا",
  },
};

function key(): string {
  return typeof crypto !== "undefined" &&
    typeof crypto.randomUUID === "function"
    ? `por-delegation-${crypto.randomUUID()}`
    : `por-delegation-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function isCurrentlyAuthorized(
  row: PatientPortalDelegation,
  now = Date.now(),
): boolean {
  const from = Date.parse(row.valid_from);
  const until = row.valid_until
    ? Date.parse(row.valid_until)
    : Number.POSITIVE_INFINITY;
  return (
    row.status === "active" &&
    row.verification_status === "verified" &&
    row.consent_status === "granted" &&
    Number.isFinite(from) &&
    from <= now &&
    until > now
  );
}

export function PatientPortalAccessSection({
  language,
  selectedPatientId,
  onSelectContext,
}: {
  language: DashboardLanguage;
  selectedPatientId: string | null;
  onSelectContext: (selection: PatientPortalContextSelection) => void;
}) {
  const t = COPY[language];
  const [dependents, setDependents] = useState<PatientPortalDelegation[]>([]);
  const [lists, setLists] = useState<{
    as_guardian: PatientPortalDelegation[];
    as_grantor: PatientPortalDelegation[];
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [revokeId, setRevokeId] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [patientId, setPatientId] = useState("");
  const [relationship, setRelationship] =
    useState<PatientPortalDelegation["relationship"]>("parent");
  const [requestScopes, setRequestScopes] = useState({
    clinical: true,
    appointments: false,
    billing: false,
  });
  const [expiry, setExpiry] = useState("");
  const [requestNotice, setRequestNotice] = useState("");
  const requestKey = useRef<{ fingerprint: string; value: string } | null>(
    null,
  );
  const verifyKey = useRef<{ fingerprint: string; value: string } | null>(null);
  const revokeKey = useRef<{ fingerprint: string; value: string } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [activeRows, delegationRows] = await Promise.all([
        listPatientPortalDependents(),
        listPatientPortalDelegations(),
      ]);
      setDependents(activeRows.filter((row) => isCurrentlyAuthorized(row)));
      setLists(delegationRows);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const rows = useMemo(() => {
    if (!lists) return [];
    return [...lists.as_guardian, ...lists.as_grantor].filter(
      (row, index, all) =>
        all.findIndex((candidate) => candidate.id === row.id) === index,
    );
  }, [lists]);

  const act = async (
    row: PatientPortalDelegation,
    decision: "approve" | "reject",
  ) => {
    const fingerprint = `${row.id}:${decision}`;
    if (!verifyKey.current || verifyKey.current.fingerprint !== fingerprint) {
      verifyKey.current = { fingerprint, value: key() };
    }
    setBusyId(row.id);
    setActionError(null);
    try {
      await verifyPatientPortalDelegation(row.id, decision, verifyKey.current.value);
      verifyKey.current = null;
      await load();
    } catch (err) {
      setActionError(extractApiErrorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  const revoke = async (row: PatientPortalDelegation) => {
    const cleaned = reason.trim();
    if (!cleaned) return;
    const fingerprint = `${row.id}:${cleaned}`;
    if (!revokeKey.current || revokeKey.current.fingerprint !== fingerprint) {
      revokeKey.current = { fingerprint, value: key() };
    }
    setBusyId(row.id);
    setActionError(null);
    try {
      await revokePatientPortalDelegation(row.id, cleaned, revokeKey.current.value);
      revokeKey.current = null;
      if (selectedPatientId === row.patient)
        onSelectContext({
          patientId: null,
          scopeClinical: true,
          scopeAppointments: true,
          scopeBilling: true,
        });
      setRevokeId(null);
      setReason("");
      await load();
    } catch (err) {
      setActionError(extractApiErrorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  const submitRequest = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setActionError(null);
    setRequestNotice("");
    if (
      !requestScopes.clinical &&
      !requestScopes.appointments &&
      !requestScopes.billing
    ) {
      setActionError(t.scopeRequired);
      return;
    }
    const payload = {
      patient_id: patientId.trim(),
      relationship,
      scope_clinical: requestScopes.clinical,
      scope_appointments: requestScopes.appointments,
      scope_billing: requestScopes.billing,
      ...(expiry ? { valid_until: new Date(expiry).toISOString() } : {}),
    };
    const fingerprint = JSON.stringify(payload);
    if (!requestKey.current || requestKey.current.fingerprint !== fingerprint) {
      requestKey.current = { fingerprint, value: key() };
    }
    setBusyId("new-request");
    try {
      await requestPatientPortalDelegation(payload, requestKey.current.value);
      requestKey.current = null;
      setPatientId("");
      setRequestNotice(t.requested);
      await load();
    } catch (err) {
      setActionError(extractApiErrorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  const statusLabel = (row: PatientPortalDelegation) => {
    if (row.valid_until && Date.parse(row.valid_until) <= Date.now())
      return t.expired;
    if (row.status === "active" && !isCurrentlyAuthorized(row))
      return t.expired;
    if (row.status === "active") return t.active;
    if (row.status === "revoked")
      return row.verification_status === "rejected" ? t.rejected : t.revoked;
    return t.pending;
  };

  return (
    <section
      className="space-y-4"
      dir={language === "ur" ? "rtl" : "ltr"}
      aria-labelledby="por-access-title"
    >
      <Card className="space-y-3 p-5">
        <div>
          <h2 id="por-access-title" className="text-lg font-bold text-ink">
            {t.title}
          </h2>
          <p className="mt-1 text-sm text-muted">{t.intro}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant={selectedPatientId === null ? "default" : "secondary"}
            aria-pressed={selectedPatientId === null}
            onClick={() =>
              onSelectContext({
                patientId: null,
                scopeClinical: true,
                scopeAppointments: true,
                scopeBilling: true,
              })
            }
          >
            {t.self}
          </Button>
          {dependents.map((row) => (
            <Button
              key={row.id}
              type="button"
              variant={
                selectedPatientId === row.patient ? "default" : "secondary"
              }
              aria-pressed={selectedPatientId === row.patient}
              onClick={() =>
                onSelectContext({
                  patientId: row.patient,
                  validUntil: row.valid_until,
                  patientName: row.patient_name,
                  patientUhid: row.patient_uhid,
                  scopeClinical: row.scope_clinical,
                  scopeAppointments: row.scope_appointments,
                  scopeBilling: row.scope_billing,
                })
              }
            >
              {t.switchTo}: {row.patient_name} · {row.patient_uhid}
            </Button>
          ))}
        </div>
        {selectedPatientId && (
          <p className="text-xs text-muted">
            {t.selected}:{" "}
            {dependents.find((row) => row.patient === selectedPatientId)
              ?.patient_name ?? ""}
          </p>
        )}
        {!loading && dependents.length === 0 && (
          <p className="text-sm text-muted">{t.noDependents}</p>
        )}
      </Card>

      {loading ? (
        <LoadingState message={t.loading} />
      ) : error ? (
        <ErrorState
          title={t.error}
          message={error}
          onRetry={() => void load()}
        />
      ) : null}
      {actionError && (
        <ErrorState title={t.actionError} message={actionError} />
      )}

      {!loading && !error && (
        <Card className="space-y-4 p-5">
          <h3 className="text-base font-bold text-ink">{t.grants}</h3>
          {rows.length === 0 ? (
            <EmptyState title={t.noDelegations} description={t.noDelegations} />
          ) : (
            rows.map((row) => {
              const isGrantor =
                lists?.as_grantor.some(
                  (candidate) => candidate.id === row.id,
                ) ?? false;
              const pendingApproval =
                isGrantor &&
                !(
                  row.valid_until && Date.parse(row.valid_until) <= Date.now()
                ) &&
                selectedPatientId === null &&
                row.status === "pending_consent" &&
                row.verification_status === "pending";
              const canRevoke =
                row.status === "active" || row.status === "pending_consent";
              return (
                <article
                  key={row.id}
                  className="space-y-3 rounded-lg border border-line p-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <strong>{row.patient_name}</strong>
                      <p className="text-xs text-muted">
                        {row.patient_uhid} · {t.relationship}:{" "}
                        {RELATIONSHIP_LABELS[language][row.relationship]}
                      </p>
                    </div>
                    <StatusBadge
                      label={statusLabel(row)}
                      tone={
                        row.status === "active" && isCurrentlyAuthorized(row)
                          ? "ok"
                          : row.status === "revoked"
                            ? "error"
                            : "warn"
                      }
                    />
                  </div>
                  <p className="text-sm">
                    <strong>{t.scopes}:</strong>{" "}
                    {[
                      row.scope_clinical && t.clinical,
                      row.scope_appointments && t.appointments,
                      row.scope_billing && t.billing,
                    ]
                      .filter(Boolean)
                      .join(" · ") || "—"}
                  </p>
                  <p className="text-xs text-muted">
                    {t.expires}:{" "}
                    {row.valid_until
                      ? new Date(row.valid_until).toLocaleString()
                      : t.noExpiry}
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {pendingApproval && (
                      <>
                        <Button
                          type="button"
                          disabled={busyId === row.id}
                          onClick={() => void act(row, "approve")}
                        >
                          {t.approve}
                        </Button>
                        <Button
                          type="button"
                          variant="secondary"
                          disabled={busyId === row.id}
                          onClick={() => void act(row, "reject")}
                        >
                          {t.reject}
                        </Button>
                      </>
                    )}
                    {canRevoke && (
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={busyId === row.id}
                        onClick={() => {
                          setRevokeId(row.id);
                          setReason("");
                        }}
                      >
                        {t.revoke}
                      </Button>
                    )}
                  </div>
                  {revokeId === row.id && (
                    <form
                      className="space-y-2"
                      onSubmit={(event) => {
                        event.preventDefault();
                        void revoke(row);
                      }}
                    >
                      <label
                        className="block text-sm"
                        htmlFor={`por-revoke-${row.id}`}
                      >
                        {t.revokeReason}
                      </label>
                      <input
                        id={`por-revoke-${row.id}`}
                        value={reason}
                        maxLength={300}
                        required
                        onChange={(event) => setReason(event.target.value)}
                        className="w-full rounded-md border border-line bg-canvas px-3 py-2 text-sm"
                      />
                      <div className="flex gap-2">
                        <Button
                          type="submit"
                          disabled={!reason.trim() || busyId === row.id}
                        >
                          {t.confirmRevoke}
                        </Button>
                        <Button
                          type="button"
                          variant="secondary"
                          onClick={() => setRevokeId(null)}
                        >
                          {t.cancel}
                        </Button>
                      </div>
                    </form>
                  )}
                </article>
              );
            })
          )}
          <form
            className="space-y-3 rounded-lg border border-line p-4"
            onSubmit={(event) => void submitRequest(event)}
          >
            <h4 className="font-semibold text-ink">{t.requestTitle}</h4>
            <p className="text-xs text-muted">{t.requestHelp}</p>
            <label className="block space-y-1 text-sm">
              <span>{t.patientId}</span>
              <input
                required
                type="text"
                pattern="[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
                title="Use the patient record UUID supplied by the hospital."
                value={patientId}
                onChange={(event) => setPatientId(event.target.value)}
                className="w-full rounded-md border border-line bg-canvas px-3 py-2"
              />
            </label>
            <label className="block space-y-1 text-sm">
              <span>{t.chooseRelationship}</span>
              <select
                value={relationship}
                onChange={(event) =>
                  setRelationship(
                    event.target
                      .value as PatientPortalDelegation["relationship"],
                  )
                }
                className="w-full rounded-md border border-line bg-canvas px-3 py-2"
              >
                {Object.entries(RELATIONSHIP_LABELS[language]).map(
                  ([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ),
                )}
              </select>
            </label>
            <fieldset className="space-y-2 text-sm">
              <legend className="font-medium">{t.scopes}</legend>
              {(["clinical", "appointments", "billing"] as const).map(
                (scope) => (
                  <label key={scope} className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={requestScopes[scope]}
                      onChange={(event) =>
                        setRequestScopes((current) => ({
                          ...current,
                          [scope]: event.target.checked,
                        }))
                      }
                    />
                    {t[scope]}
                  </label>
                ),
              )}
            </fieldset>
            <label className="block space-y-1 text-sm">
              <span>{t.expiryInput}</span>
              <input
                type="datetime-local"
                min={new Date(
                  Date.now() - new Date().getTimezoneOffset() * 60_000,
                )
                  .toISOString()
                  .slice(0, 16)}
                value={expiry}
                onChange={(event) => setExpiry(event.target.value)}
                className="w-full rounded-md border border-line bg-canvas px-3 py-2"
              />
            </label>
            <Button
              type="submit"
              disabled={!patientId.trim() || busyId === "new-request"}
            >
              {busyId === "new-request" ? t.submittingRequest : t.submitRequest}
            </Button>
            {requestNotice && (
              <p role="status" className="text-sm text-success">
                {requestNotice}
              </p>
            )}
          </form>
        </Card>
      )}
    </section>
  );
}
