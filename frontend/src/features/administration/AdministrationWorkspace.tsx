import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ChevronDown, ChevronUp, Eye, EyeOff, Pencil, UserCheck, UserX } from "lucide-react";

import { DataTable } from "@/components/shared/DataTable";
import { CurrencyDisplay, FormField, SearchInput } from "@/components/shared/FormControls";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { GovernanceCard as Card } from "./GovernanceCard";
import { GovernanceHeading, GovernanceSectionHeading } from "./GovernanceCard";
import { Building2, ArrowRight, Layers3, IndianRupee, ShieldCheck, ScrollText, UsersRound, UserRoundPlus, KeyRound, ContactRound } from "lucide-react";
import type { V4PortalMeta } from "@/features/iam/portals";
import {
  getCoreText,
  getPortalDisplayName,
  getPortalDisplayTagline,
  useI18n,
  type UiLanguage,
  type DashboardLanguage,
} from "@/lib/i18n/translations";
import { NumberingPanel } from "./NumberingPanel";
import { PermissionCatalogPanel } from "./PermissionCatalogPanel";
import { RolePolicyPanel } from "./RolePolicyPanel";
import { AuditExportButton } from "./AuditExportButton";
import { ApprovalPolicyPanel } from "./ApprovalPolicyPanel";
import { ClosurePanel } from "./ClosurePanel";
import { PresentationPanel } from "./PresentationPanel";
import { HospitalProfilePage } from "./HospitalProfilePage";
import { WebsiteManagement } from "./WebsiteManagement";
import { usePreferences } from "@/app/usePreferences";
import { useAuth } from "@/features/iam/authContextHelpers";

import {
  createDepartment,
  createServiceCatalogItem,
  createSpecialization,
  createTariff,
  extractApiErrorMessage,
  listAuditEventsPage,
  listDepartments,
  listIamRoles,
  listRoleDashboardAssignments,
  type RoleDashboardAssignment,
  listIamUsers,
  listIamWorkspaces,
  provisionIamUser,
  patchIamUser,
  grantIamWorkspace,
  assignIamUserRole,
  listIamUserRoles,
  listServiceCatalog,
  listSpecializations,
  listTariffs,
  patchDepartment,
  resolveTariff,
  type AdminDepartment,
  type AdminServiceCatalogItem,
  type AdminSpecialization,
  type AdminTariff,
  type AuditEventItem,
  type IamRoleCatalogItem,
  type IamUserSummary,
  type IamWorkspaceCatalogItem,
  type ResolvedTariff,
} from "./api";

type ConfigSection =
  | "website"
  | "approval-policies"
  | "numbering"
  | "closures"
  | "presentation"
  | "hospital-profile"
  | "departments"
  | "specializations"
  | "service-catalog"
  | "tariffs"
  ;

const CONFIG_SUBTABS: { key: ConfigSection; label: string; teLabel: string; hiLabel: string; urLabel: string }[] = [
  { key: "website", label: "Website management", teLabel: "వెబ్‌సైట్ నిర్వహణ", hiLabel: "वेबसाइट प्रबंधन", urLabel: "ویب سائٹ کا انتظام" },
  { key: "approval-policies", label: "Approval policies", teLabel: "ఆమోద విధానాలు", hiLabel: "अनुमोदन नीतियाँ", urLabel: "منظوری کی پالیسیاں" },
  { key: "numbering", label: "Document numbering", teLabel: "Document numbering", hiLabel: "Document numbering", urLabel: "Document numbering" },
  { key: "closures", label: "Operational closures", teLabel: "Operational closures", hiLabel: "Operational closures", urLabel: "Operational closures" },
  { key: "presentation", label: "Branding & templates", teLabel: "Branding & templates", hiLabel: "Branding & templates", urLabel: "Branding & templates" },
  { key: "hospital-profile", label: "Hospital Profile", teLabel: "Hospital Profile", hiLabel: "Hospital Profile", urLabel: "Hospital Profile" },
  { key: "departments", label: "Departments", teLabel: "విభాగాలు", hiLabel: "विभाग", urLabel: "شعبے" },
  { key: "specializations", label: "Specializations", teLabel: "స్పెషలైజేషన్లు", hiLabel: "विशेषज्ञताएँ", urLabel: "خصوصیات" },
  { key: "service-catalog", label: "Service Catalog", teLabel: "సేవల జాబితా", hiLabel: "सेवा सूची", urLabel: "خدمات کا کیٹلاگ" },
  { key: "tariffs", label: "Tariffs & Resolve", teLabel: "టారిఫ్ & ధరలు", hiLabel: "शुल्क और समाधान", urLabel: "نرخ اور حل" },
];

const AUDIT_AREAS = [
  { value: "FR-IAM", label: "User access" },
  { value: "FR-ADM", label: "Hospital administration" },
  { value: "FR-PAT", label: "Patient registration" },
  { value: "FR-APT", label: "Appointments" },
  { value: "FR-QUE", label: "Patient queue" },
  { value: "FR-OPD", label: "Outpatient care" },
  { value: "FR-EMR", label: "Clinical records" },
  { value: "FR-RX", label: "Prescriptions" },
  { value: "FR-NUR", label: "Nursing" },
  { value: "FR-BIL", label: "Billing" },
  { value: "FR-PAY", label: "Payments" },
  { value: "FR-SYS", label: "System settings" },
];

function MultiSelectDropdown({
  id,
  items,
  value,
  onChange,
  placeholder,
}: {
  id: string;
  items: { id: string; label: string }[];
  value: string[];
  onChange: (value: string[]) => void;
  placeholder: string;
}) {
  const [open, setOpen] = useState(false);
  const toggle = (itemId: string) => onChange(value.includes(itemId) ? value.filter((id) => id !== itemId) : [...value, itemId]);
  const summary = value.length === 0 ? placeholder : value.length === 1 ? items.find((item) => item.id === value[0])?.label || "1 selected" : `${value.length} selected`;
  return <div className="relative">
    <button id={id} type="button" aria-haspopup="listbox" aria-expanded={open} onClick={() => setOpen((shown) => !shown)} className="flex w-full items-center justify-between rounded-lg border border-line bg-canvas px-3 py-2 text-left text-sm text-ink">
      <span className={value.length === 0 ? "text-muted" : ""}>{summary}</span><ChevronDown className={`h-4 w-4 transition ${open ? "rotate-180" : ""}`} />
    </button>
    {open && <div role="listbox" aria-multiselectable="true" className="absolute z-30 mt-1 max-h-64 w-full overflow-y-auto rounded-lg border border-line bg-surface p-1.5 shadow-xl">
      {items.map((item) => <label key={item.id} className="flex w-full cursor-pointer items-center justify-start gap-3 rounded-md px-3 py-2.5 text-left text-sm font-medium text-ink hover:bg-primary/10"><input className="h-4 w-4 shrink-0 accent-primary" type="checkbox" checked={value.includes(item.id)} onChange={() => toggle(item.id)} /><span className="min-w-0 flex-1 truncate">{item.label}</span></label>)}
    </div>}
  </div>;
}

const ADMIN_TEXT = {
  en: {
    roleAccess: "Roles & access",
    roleAccessDesc: "Set up the people who can use each part of the hospital workspace.",
    accountActivity: "Account activity",
    accountActivityDesc: "Successful application logins recorded by the authentication service.",
    hospitalSetup: "Hospital setup",
    hospitalSetupDesc: "Choose the information you want to manage.",
    depts: "Departments",
    services: "Service Catalog",
    tariffs: "Active Tariffs",
    roles: "Roles",
    perms: "Permissions",
    auditTotal: "Recorded Audit Events",
    viewDetails: "View details",
    quickActions: "Quick Governance Links",
    openAccounts: "Accounts & Roles",
    openAudit: "Open Audit Trail",
    openConfig: "Master Configuration",
    auditTitle: "Audit Trail Explorer",
    auditSubtitle:
      "Read-only, PHI-redacted immutable ledger enforced by FR-SYS:audit:view (Asia/Kolkata IST).",
    auditSearchPlaceholder: "Search actor, action, module, or resource...",
    allModules: "All hospital areas",
    allOutcomes: "All outcomes",
    refresh: "Refresh",
    loadingAudit: "Loading audit events...",
    emptyAuditTitle: "No audit events match current filters",
    emptyAuditDesc: "Clear or adjust filters to inspect recorded security and operational events.",
    colTime: "Date & Time (IST)",
    colActor: "Actor & Role",
    colModule: "Hospital area",
    colAction: "Action",
    colResource: "Resource",
    colOutcome: "Outcome",
    prev: "Previous",
    next: "Next",
  },
  te: {
    roleAccess: "పాత్రలు & యాక్సెస్",
    roleAccessDesc: "ఆసుపత్రి వర్క్‌స్పేస్‌లోని భాగాలను ఉపయోగించే వ్యక్తులను ఏర్పాటు చేయండి.",
    accountActivity: "ఖాతా కార్యకలాపం",
    accountActivityDesc: "ప్రమాణీకరణ సేవ నమోదు చేసిన విజయవంతమైన లాగిన్‌లు.",
    hospitalSetup: "ఆసుపత్రి సెటప్",
    hospitalSetupDesc: "మీరు నిర్వహించాలనుకునే సమాచారాన్ని ఎంచుకోండి.",
    depts: "విభాగాలు",
    services: "సేవల జాబితా",
    tariffs: "సక్రియ టారిఫ్‌లు",
    roles: "పాత్రలు",
    perms: "అనుమతులు",
    auditTotal: "నమోదైన ఆడిట్ సంఘటనలు",
    viewDetails: "వివరాలు చూడండి",
    quickActions: "త్వరిత నిర్వహణ లింకులు",
    openAccounts: "ఖాతాలు & పాత్రలు",
    openAudit: "ఆడిట్ లాగ్ చూడండి",
    openConfig: "మాస్టర్ సెట్టింగులు",
    auditTitle: "ఆడిట్ ట్రైల్ ఎక్స్‌ప్లోరర్",
    auditSubtitle:
      "FR-SYS:audit:view ద్వారా అనుమతించబడిన సురక్షిత మార్పులేని ఆడిట్ లాగ్ (IST).",
    auditSearchPlaceholder: "నమోదుదారు, చర్య లేదా మాడ్యూల్ వెతకండి...",
    allModules: "అన్ని మాడ్యూల్స్",
    allOutcomes: "అన్ని ఫలితాలు",
    refresh: "రిఫ్రెష్",
    loadingAudit: "ఆడిట్ సంఘటనలు లోడ్ అవుతున్నాయి...",
    emptyAuditTitle: "సరిపోయే ఆడిట్ సంఘటనలు లేవు",
    emptyAuditDesc: "ఆడిట్ రికార్డులను చూడటానికి ఫిల్టర్లను మార్చండి.",
    colTime: "తేదీ & సమయం (IST)",
    colActor: "వినియోగదారు & పాత్ర",
    colModule: "మాడ్యూల్",
    colAction: "చర్య",
    colResource: "వనరు",
    colOutcome: "ఫలితం",
    prev: "మునుపటి",
    next: "తర్వాత",
  },
  hi: {
    roleAccess: "भूमिकाएँ और पहुँच",
    roleAccessDesc: "अस्पताल कार्यक्षेत्र के प्रत्येक भाग का उपयोग करने वाले लोगों को व्यवस्थित करें।",
    accountActivity: "खाता गतिविधि",
    accountActivityDesc: "प्रमाणीकरण सेवा द्वारा दर्ज सफल लॉगिन।",
    hospitalSetup: "अस्पताल सेटअप",
    hospitalSetupDesc: "प्रबंधित करने वाली जानकारी चुनें।",
    depts: "विभाग", services: "सेवा सूची", tariffs: "सक्रिय शुल्क", roles: "भूमिकाएँ", perms: "अनुमतियाँ", auditTotal: "दर्ज ऑडिट घटनाएँ", viewDetails: "विवरण देखें",
    quickActions: "त्वरित प्रशासन लिंक", openAccounts: "खाते और भूमिकाएँ", openAudit: "ऑडिट लॉग खोलें", openConfig: "मुख्य सेटिंग्स",
    auditTitle: "ऑडिट ट्रेल", auditSubtitle: "सुरक्षित और अपरिवर्तनीय ऑडिट रिकॉर्ड (IST).", auditSearchPlaceholder: "उपयोगकर्ता, कार्रवाई या क्षेत्र खोजें...",
    allModules: "सभी अस्पताल क्षेत्र", allOutcomes: "सभी परिणाम", refresh: "रीफ़्रेश", loadingAudit: "ऑडिट घटनाएँ लोड हो रही हैं...",
    emptyAuditTitle: "कोई ऑडिट घटना नहीं मिली", emptyAuditDesc: "रिकॉर्ड देखने के लिए फ़िल्टर बदलें.", colTime: "तारीख और समय (IST)", colActor: "उपयोगकर्ता और भूमिका", colModule: "अस्पताल क्षेत्र", colAction: "कार्रवाई", colResource: "संसाधन", colOutcome: "परिणाम", prev: "पिछला", next: "अगला",
  },
  ur: {
    roleAccess: "کردار اور رسائی",
    roleAccessDesc: "ہسپتال ورک اسپیس کے حصوں کو استعمال کرنے والے افراد ترتیب دیں۔",
    accountActivity: "اکاؤنٹ سرگرمی",
    accountActivityDesc: "تصدیقی سروس کے درج کردہ کامیاب لاگ اِن۔",
    hospitalSetup: "ہسپتال سیٹ اپ",
    hospitalSetupDesc: "منتظم کرنے کے لیے معلومات منتخب کریں۔",
    depts: "شعبے", services: "خدمات کا کیٹلاگ", tariffs: "فعال نرخ", roles: "کردار", perms: "اجازتیں", auditTotal: "درج شدہ آڈٹ واقعات", viewDetails: "تفصیلات دیکھیں",
    quickActions: "فوری انتظامی لنکس", openAccounts: "اکاؤنٹس اور کردار", openAudit: "آڈٹ لاگ کھولیں", openConfig: "مرکزی ترتیبات",
    auditTitle: "آڈٹ ٹریل", auditSubtitle: "محفوظ اور ناقابلِ تبدیلی آڈٹ ریکارڈ (IST).", auditSearchPlaceholder: "صارف، کارروائی یا شعبہ تلاش کریں...",
    allModules: "ہسپتال کے تمام شعبے", allOutcomes: "تمام نتائج", refresh: "ریفریش", loadingAudit: "آڈٹ واقعات لوڈ ہو رہے ہیں...",
    emptyAuditTitle: "کوئی آڈٹ واقعہ نہیں ملا", emptyAuditDesc: "ریکارڈ دیکھنے کے لیے فلٹر تبدیل کریں۔", colTime: "تاریخ اور وقت (IST)", colActor: "صارف اور کردار", colModule: "ہسپتال شعبہ", colAction: "کارروائی", colResource: "وسیلہ", colOutcome: "نتیجہ", prev: "پچھلا", next: "اگلا",
  },
};

export function AdministrationWorkspace({
  portal,
  activeTab,
  language,
  onNavigateTab,
}: {
  portal: V4PortalMeta;
  activeTab: string;
  language?: UiLanguage;
  onNavigateTab?: (tab: string) => void;
}) {
  const { language: ctxLang } = useI18n();
  const { lang: preferenceLang } = usePreferences();
  const lang = (["en", "te", "hi", "ur"][preferenceLang] ?? language ?? ctxLang) as DashboardLanguage;
  const t = ADMIN_TEXT[lang];
  const [configSection, setConfigSection] = useState<ConfigSection>("departments");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [statusNotice, setStatusNotice] = useState<string | null>(null);

  const [departments, setDepartments] = useState<AdminDepartment[]>([]);
  const [specializations, setSpecializations] = useState<AdminSpecialization[]>([]);
  const [services, setServices] = useState<AdminServiceCatalogItem[]>([]);
  const [tariffs, setTariffs] = useState<AdminTariff[]>([]);
  const { user: actor, activeWorkspace } = useAuth();
  const canInspectAssignments = activeWorkspace?.role_code === "R-01" && !!actor?.effective_permissions?.some(
    p => p.module_code === "FR-IAM" && p.resource_code === "users" && p.action === "administer_access");
  const [roleDashboards, setRoleDashboards] = useState<RoleDashboardAssignment[] | null>(null);
  const [roles, setRoles] = useState<IamRoleCatalogItem[]>([]);
  const [iamUsers, setIamUsers] = useState<IamUserSummary[]>([]);
  const [workspaces, setWorkspaces] = useState<IamWorkspaceCatalogItem[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditEventItem[]>([]);
  const [auditCount, setAuditCount] = useState<number | null>(null);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditError, setAuditError] = useState<string | null>(null);
  const [auditPreset, setAuditPreset] = useState("");
  const [auditSearch, setAuditSearch] = useState("");
  const [auditModuleFilter, setAuditModuleFilter] = useState("");
  const [auditOutcomeFilter, setAuditOutcomeFilter] = useState("");
  const [auditActor, setAuditActor] = useState("");
  const [auditFrom, setAuditFrom] = useState("");
  const [auditTo, setAuditTo] = useState("");
  const [auditPage, setAuditPage] = useState(1);
  const [accountLoginWindow, setAccountLoginWindow] = useState<"all" | "1" | "7" | "14" | "30">("all");
  const [newAccountUsername, setNewAccountUsername] = useState("");
  const [newAccountFirstName, setNewAccountFirstName] = useState("");
  const [newAccountLastName, setNewAccountLastName] = useState("");
  const [newAccountEmail, setNewAccountEmail] = useState("");
  const [newAccountPhone, setNewAccountPhone] = useState("");
  const [newAccountPassword, setNewAccountPassword] = useState("");
  const [showNewAccountPassword, setShowNewAccountPassword] = useState(false);
  const [newAccountRoleId, setNewAccountRoleId] = useState("");
  const [newAccountWorkspaceIds, setNewAccountWorkspaceIds] = useState<string[]>([]);
  const [newAccountDepartmentIds, setNewAccountDepartmentIds] = useState<string[]>([]);
  const [provisioningAccount, setProvisioningAccount] = useState(false);
  const [rolesExpanded, setRolesExpanded] = useState(false);
  const [accountsExpanded, setAccountsExpanded] = useState(true);

  // Search filters
  const [deptSearch, setDeptSearch] = useState("");
  const [specSearch, setSpecSearch] = useState("");
  const [svcSearch, setSvcSearch] = useState("");
  const [tariffSearch, setTariffSearch] = useState("");
  const [roleSearch, setRoleSearch] = useState("");

  // Create form states
  const [newDeptCode, setNewDeptCode] = useState("");
  const [newDeptName, setNewDeptName] = useState("");
  const [newDeptClinical, setNewDeptClinical] = useState(true);
  const [newDeptAppts, setNewDeptAppts] = useState(true);

  const [newSpecCode, setNewSpecCode] = useState("");
  const [newSpecName, setNewSpecName] = useState("");
  const [newSpecDepartmentIds, setNewSpecDepartmentIds] = useState<string[]>([]);

  const [newSvcCode, setNewSvcCode] = useState("");
  const [newSvcName, setNewSvcName] = useState("");
  const [newSvcCategory, setNewSvcCategory] = useState("CONSULTATION");
  const [newSvcDeptIds, setNewSvcDeptIds] = useState<string[]>([]);

  const [newTariffSvcId, setNewTariffSvcId] = useState("");
  const [newTariffPayer, setNewTariffPayer] = useState("SELF_PAY");
  const [newTariffPrice, setNewTariffPrice] = useState("500.00");

  const [resolveCode, setResolveCode] = useState("CONS-OPD-GEN");
  const [resolvePayer, setResolvePayer] = useState("SELF_PAY");
  const [resolvedResult, setResolvedResult] = useState<ResolvedTariff | null>(null);
  const [resolveError, setResolveError] = useState<string | null>(null);


  // Inline edit targets
  const [editingDeptId, setEditingDeptId] = useState<string | null>(null);
  const [editDeptName, setEditDeptName] = useState("");
  const [editingSvcId, setEditingSvcId] = useState<string | null>(null);
  const [editSvcName, setEditSvcName] = useState("");
  const [editingTariffId] = useState<string | null>(null);
  const [editTariffPrice, setEditTariffPrice] = useState("");

  useEffect(() => {
    let cancelled = false;
    setRoleDashboards(null);
    if (activeTab === "Accounts" && canInspectAssignments) {
      void listRoleDashboardAssignments().then(rows => { if (!cancelled) setRoleDashboards(rows); })
        .catch(() => { if (!cancelled) setRoleDashboards(null); });
    }
    return () => { cancelled = true; };
  }, [activeTab, canInspectAssignments, activeWorkspace?.grant_id]);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [depts, specs, svcs, tfs, roleList, workspaceList] = await Promise.all([
        listDepartments(),
        listSpecializations(),
        listServiceCatalog(),
        listTariffs(),
        listIamRoles(),
        listIamWorkspaces(),
      ]);
      setDepartments(depts);
      setSpecializations(specs);
      setServices(svcs);
      setTariffs(tfs);
      setRoles(roleList);
      setWorkspaces(workspaceList);
      setNewAccountRoleId((current) => current || roleList[0]?.id || "");
      setNewAccountWorkspaceIds((current) =>
        current.length === 0 && workspaceList[0] ? [workspaceList[0].id] : current,
      );
      void listIamUsers()
        .then((users) => setIamUsers([...users].sort((a, b) => Date.parse(b.created_at ?? '') - Date.parse(a.created_at ?? ''))))
        .catch(() => setIamUsers([]));
      setNewTariffSvcId((current) => current || svcs[0]?.id || "");
      listAuditEventsPage({ page: 1, page_size: 1 })
        .then((auditRes) => setAuditCount(auditRes.totalCount))
        .catch(() => {});
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  const loadAudit = useCallback(async () => {
    setAuditLoading(true);
    setAuditError(null);
    try {
      const res = await listAuditEventsPage({
        preset: auditPreset,
        search: auditSearch,
        module_code: auditModuleFilter,
        outcome: auditOutcomeFilter,
        actor: auditActor, date_from: auditFrom, date_to: auditTo,
        page: auditPage,
        page_size: 20,
      });
      setAuditEvents(res.items);
      setAuditCount(res.totalCount);
    } catch (err) {
      setAuditError(extractApiErrorMessage(err));
    } finally {
      setAuditLoading(false);
    }
  }, [auditPreset, auditModuleFilter, auditOutcomeFilter, auditPage, auditSearch, auditActor, auditFrom, auditTo]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (activeTab === "Audit") {
      void loadAudit();
    }
  }, [activeTab, loadAudit]);

  async function handleCreateDepartment(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setStatusNotice(null);
    try {
      const created = await createDepartment({
        code: newDeptCode,
        name: newDeptName,
        is_clinical: newDeptClinical,
        allows_appointments: newDeptAppts,
      });
      setDepartments((prev) => [...prev, created]);
      setNewDeptCode("");
      setNewDeptName("");
      setStatusNotice(`Created department ${created.code} (${created.name}).`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  }

  async function handleProvisionAccount(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setStatusNotice(null);
    setProvisioningAccount(true);
    try {
      const created = await provisionIamUser({
        username: newAccountUsername,
        first_name: newAccountFirstName,
        last_name: newAccountLastName,
        email: newAccountEmail,
        phone: newAccountPhone,
        initial_password: newAccountPassword,
        role_id: newAccountRoleId,
        workspace_id: newAccountWorkspaceIds[0],
        department_id: newAccountDepartmentIds[0] || null,
      });
      const assignments = await listIamUserRoles(created.id);
      const primaryAssignment = assignments.find((assignment) => assignment.is_active && assignment.role === newAccountRoleId);
      if (primaryAssignment) {
        await Promise.all(newAccountWorkspaceIds.slice(1).map((workspaceId) => grantIamWorkspace(created.id, primaryAssignment.id, workspaceId)));
        await Promise.all(newAccountDepartmentIds.slice(1).map(async (departmentId) => {
          const assignment = await assignIamUserRole(created.id, { role_id: newAccountRoleId, department_id: departmentId, valid_from: new Date().toISOString() });
          await Promise.all(newAccountWorkspaceIds.map((workspaceId) => grantIamWorkspace(created.id, assignment.id, workspaceId)));
        }));
      }
      setIamUsers((previous) => [created, ...previous]);
      setNewAccountUsername("");
      setNewAccountFirstName("");
      setNewAccountLastName("");
      setNewAccountEmail("");
      setNewAccountPhone("");
      setNewAccountPassword("");
      setNewAccountDepartmentIds([]);
      setStatusNotice(`Created ${created.username}. Share the initial password securely and ask the account holder to change it after their first sign-in.`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setProvisioningAccount(false);
    }
  }

  async function toggleAccountAccess(account: IamUserSummary) {
    setError(null);
    try {
      const updated = await patchIamUser(account.id, { account_state: account.is_active ? "disabled" : "active" });
      setIamUsers((accounts) => accounts.map((item) => item.id === updated.id ? updated : item));
      setStatusNotice(`${updated.username} is now ${updated.is_active ? "active" : "deactivated"}.`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  }

  async function handleSaveDepartmentEdit(dept: AdminDepartment) {
    setError(null);
    setStatusNotice(null);
    try {
      const updated = await patchDepartment(dept.id, { name: editDeptName });
      setDepartments((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));
      setEditingDeptId(null);
      setStatusNotice(`Updated department ${updated.code}.`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  }

  async function handleToggleDepartmentActive(dept: AdminDepartment) {
    setError(null);
    try {
      const updated = await patchDepartment(dept.id, { is_active: !dept.is_active });
      setDepartments((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  }

  async function handleCreateSpecialization(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setStatusNotice(null);
    try {
      const created = await createSpecialization({
        code: newSpecCode,
        name: newSpecName,
      });
      setSpecializations((prev) => [...prev, created]);
      if (newSpecDepartmentIds.length > 0) {
        const updatedDepartments = await Promise.all(newSpecDepartmentIds.map(async (departmentId) => {
          const department = departments.find((item) => item.id === departmentId);
          if (!department) return null;
          return patchDepartment(departmentId, { specialization_ids: [...department.specializations.map((item) => item.id), created.id] });
        }));
        setDepartments((current) => current.map((department) => updatedDepartments.find((updated) => updated?.id === department.id) || department));
      }
      setNewSpecCode("");
      setNewSpecName("");
      setNewSpecDepartmentIds([]);
      setStatusNotice(`Created specialization ${created.code}.`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  }

  async function handleCreateService(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setStatusNotice(null);
    try {
      const created = await createServiceCatalogItem({
        service_code: newSvcCode,
        name: newSvcName,
        service_category: newSvcCategory,
        department_ids: newSvcDeptIds,
      });
      setServices((prev) => [...prev, created]);
      setNewSvcCode("");
      setNewSvcName("");
      setStatusNotice(`Created service ${created.service_code}.`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  }

  async function handleCreateTariff(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setStatusNotice(null);
    try {
      const created = await createTariff({
        service_id: newTariffSvcId,
        payer_category: newTariffPayer,
        unit_price: newTariffPrice,
        effective_from: new Date().toISOString(),
      });
      setTariffs((prev) => [created, ...prev]);
      setStatusNotice(`Created INR tariff for ${created.service_code}.`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  }

  async function handleResolveTariff(event: FormEvent) {
    event.preventDefault();
    setResolveError(null);
    setResolvedResult(null);
    try {
      const result = await resolveTariff(resolveCode, resolvePayer);
      setResolvedResult(result);
    } catch (err) {
      setResolveError(extractApiErrorMessage(err));
    }
  }

  const filteredDepartments = departments.filter(
    (d) =>
      !deptSearch.trim() ||
      d.code.toLowerCase().includes(deptSearch.trim().toLowerCase()) ||
      d.name.toLowerCase().includes(deptSearch.trim().toLowerCase()),
  );
  const filteredSpecializations = specializations.filter(
    (s) =>
      !specSearch.trim() ||
      s.code.toLowerCase().includes(specSearch.trim().toLowerCase()) ||
      s.name.toLowerCase().includes(specSearch.trim().toLowerCase()),
  );
  const filteredServices = services.filter(
    (s) =>
      !svcSearch.trim() ||
      s.service_code.toLowerCase().includes(svcSearch.trim().toLowerCase()) ||
      s.name.toLowerCase().includes(svcSearch.trim().toLowerCase()),
  );
  const filteredTariffs = tariffs.filter(
    (t) =>
      !tariffSearch.trim() ||
      t.service_code.toLowerCase().includes(tariffSearch.trim().toLowerCase()) ||
      t.payer_category.toLowerCase().includes(tariffSearch.trim().toLowerCase()),
  );
  const filteredRoles = roles.filter(
    (r) =>
      !roleSearch.trim() ||
      r.code.toLowerCase().includes(roleSearch.trim().toLowerCase()) ||
      r.name.toLowerCase().includes(roleSearch.trim().toLowerCase()),
  );
  const filteredIamUsers = [...iamUsers]
    .filter((account) => {
      if (accountLoginWindow === "all" || !account.last_login_at) return accountLoginWindow === "all";
      const cutoff = Date.now() - Number(accountLoginWindow) * 24 * 60 * 60 * 1000;
      return Date.parse(account.last_login_at) >= cutoff;
    })
    .sort((a, b) => {
      const aTime = a.last_login_at ? Date.parse(a.last_login_at) : 0;
      const bTime = b.last_login_at ? Date.parse(b.last_login_at) : 0;
      return bTime - aTime;
    });
  const auditPageSize = 20;
  const auditTotalPages = Math.max(1, Math.ceil((auditCount ?? auditEvents.length) / auditPageSize));
  const auditFirstVisiblePage = Math.max(1, Math.min(auditPage - 2, auditTotalPages - 4));
  const auditVisiblePages = Array.from(
    { length: Math.min(5, auditTotalPages) },
    (_, index) => auditFirstVisiblePage + index,
  );
  return (
    <div className="governance-workspace space-y-5">
      {error && <ErrorState message={error} onRetry={() => void loadAll()} />}
      {statusNotice && (
        <Card role="status" className="border-emerald-300 bg-emerald-50 text-emerald-950 text-sm">
          {statusNotice}
        </Card>
      )}

      {activeTab === "Overview" && (
        <>
          <GovernanceHeading icon={Building2} eyebrow={getCoreText(lang, "heroEyebrow")}
            title={getPortalDisplayName(portal.slug, portal.name, lang)}
            description={getPortalDisplayTagline(portal.slug, portal.tagline, lang)} />

          {loading ? (
            <LoadingState message="Loading administration master registers..." />
          ) : (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {[
                { label: t.depts, value: departments.length, tab: "Configuration", section: "departments" as ConfigSection },
                { label: t.services, value: services.length, tab: "Configuration", section: "service-catalog" as ConfigSection },
                { label: t.tariffs, value: tariffs.filter((item) => item.is_active).length, tab: "Configuration", section: "tariffs" as ConfigSection },
                { label: t.roles, value: roles.length, tab: "Accounts" },
                { label: t.auditTotal, value: auditCount !== null ? auditCount : "—", tab: "Audit" },
              ].map((metric, index) => (
                <button key={metric.label} type="button" onClick={() => { if (metric.section) setConfigSection(metric.section); onNavigateTab?.(metric.tab); }} className="governance-metric">
                  <div className="governance-metric-top">
                    <p className="governance-metric-label">{metric.label}</p>
                    {(() => { const Icon = [Building2, Layers3, IndianRupee, ShieldCheck, ScrollText][index]; return <Icon size={17} aria-hidden="true" />; })()}
                  </div>
                  <strong>{metric.value}</strong>
                  <span className="governance-metric-link">{t.viewDetails} <ArrowRight size={13} aria-hidden="true" /></span>
                </button>
              ))}
            </div>
          )}

        </>
      )}

      {activeTab === "Accounts" && (
        <div className="account-workspace space-y-4">
          <GovernanceHeading icon={UsersRound} eyebrow="Identity & access" title="Accounts & access"
            description="Manage staff identities, workspace access and role permissions." />
          {loading ? (
            <LoadingState message="Loading IAM role and permission catalog..." />
          ) : (
            <>
              <Card className="account-panel-card space-y-4">
                <GovernanceSectionHeading icon={UserRoundPlus} title="Create staff account"
                  description="Add a staff identity and assign its authorized access." />
                <form id="create-staff-account-form" onSubmit={(event) => void handleProvisionAccount(event)} className="account-create-form">
                  <fieldset className="account-form-section">
                    <legend>Identity details</legend>
                    <div className="account-fields">
                  <FormField id="account-username" label="Username" required><input id="account-username" autoComplete="off" value={newAccountUsername} onChange={(event) => setNewAccountUsername(event.target.value)} required className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" /></FormField>
                  <FormField id="account-first-name" label="First name" required><input id="account-first-name" value={newAccountFirstName} onChange={(event) => setNewAccountFirstName(event.target.value)} required className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" /></FormField>
                  <FormField id="account-last-name" label="Last name"><input id="account-last-name" value={newAccountLastName} onChange={(event) => setNewAccountLastName(event.target.value)} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" /></FormField>
                  <FormField id="account-email" label="Email"><input id="account-email" type="email" value={newAccountEmail} onChange={(event) => setNewAccountEmail(event.target.value)} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" /></FormField>
                  <FormField id="account-phone" label="Phone"><input id="account-phone" value={newAccountPhone} onChange={(event) => setNewAccountPhone(event.target.value)} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" /></FormField>
                  <FormField id="account-password" label="Initial password" required>
                    <div className="relative">
                      <input id="account-password" autoComplete="new-password" type={showNewAccountPassword ? "text" : "password"} value={newAccountPassword} onChange={(event) => setNewAccountPassword(event.target.value)} minLength={12} required className="w-full rounded-lg border border-line bg-canvas px-3 py-2 pr-10 text-sm" />
                      <button type="button" onClick={() => setShowNewAccountPassword((shown) => !shown)} aria-label={showNewAccountPassword ? "Hide initial password" : "Show initial password"} className="absolute inset-y-0 right-0 flex items-center px-3 text-muted hover:text-ink">
                        {showNewAccountPassword ? <EyeOff className="h-4 w-4" aria-hidden="true" /> : <Eye className="h-4 w-4" aria-hidden="true" />}
                      </button>
                    </div>
                  </FormField>
                    </div>
                  </fieldset>
                </form>
                <fieldset className="account-form-section">
                    <legend>Access scope</legend>
                    <div className="account-fields">
                  <FormField id="account-role" label="Role" required><select form="create-staff-account-form" id="account-role" value={newAccountRoleId} onChange={(event) => { setNewAccountRoleId(event.target.value); setNewAccountWorkspaceIds([]); }} required className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm">{roles.filter((role) => role.is_active).map((role) => <option key={role.id} value={role.id}>{role.code} — {role.name}</option>)}</select></FormField>
                  <FormField id="account-workspace" label="Authorised dashboards" required><MultiSelectDropdown id="account-workspace" items={workspaces.map((workspace) => ({ id: workspace.id, label: workspace.name }))} value={newAccountWorkspaceIds} onChange={setNewAccountWorkspaceIds} placeholder="Choose authorised dashboards" /><p className="mt-1 text-xs text-muted">Choose one or more dashboards for this account.</p>
                    {roleDashboards?.find(row => row.role_id === newAccountRoleId)?.dashboards.length ? <>
                      <p className="account-associated-note">{roleDashboards.find(row => row.role_id === newAccountRoleId)?.dashboards.length} dashboards currently associated with this role.</p>
                      <button type="button" className="account-associated-action" onClick={() => {
                        const ids = roleDashboards?.find(row => row.role_id === newAccountRoleId)?.dashboards.map(d => d.id) ?? [];
                        setNewAccountWorkspaceIds(workspaceListIds => [...new Set([...workspaceListIds, ...ids.filter(id => workspaces.some(w => w.id === id))])]);
                      }}>Select associated dashboards</button>
                    </> : null}</FormField>
                  <FormField id="account-department" label="Departments"><MultiSelectDropdown id="account-department" items={departments.filter((department) => department.is_active).map((department) => ({ id: department.id, label: `${department.code} — ${department.name}` }))} value={newAccountDepartmentIds} onChange={setNewAccountDepartmentIds} placeholder="Hospital-wide (no department selected)" /><p className="mt-1 text-xs text-muted">Optional. Multiple department assignments are created with the selected role and dashboards.</p></FormField>
                    </div>
                    <RolePolicyPanel roles={roles} roleId={newAccountRoleId} embedded />
                </fieldset>
                <div className="account-form-footer"><p>Share the initial password securely and ask the account holder to change it after signing in.</p><Button type="submit" form="create-staff-account-form" disabled={provisioningAccount || newAccountWorkspaceIds.length === 0}>{provisioningAccount ? "Creating account…" : "Create account and grant access"}</Button></div>
              </Card>

              <Card className="account-panel-card space-y-4">
                <div className="grid grid-cols-1 gap-3 lg:grid-cols-[1fr_260px_auto] lg:items-end">
                  <div className="account-list-heading">
                    <span className="account-section-icon"><KeyRound size={19} aria-hidden="true" /></span>
                    <div><button type="button" onClick={() => setRolesExpanded((expanded) => !expanded)} aria-expanded={rolesExpanded} className="inline-flex items-center gap-2 rounded-lg text-left text-lg font-semibold text-ink hover:text-primary">
                      {rolesExpanded ? <ChevronUp className="h-5 w-5" /> : <ChevronDown className="h-5 w-5" />}{t.roleAccess}
                    </button>
                    <p className="text-xs text-muted">
                      {t.roleAccessDesc} <span className="font-medium text-primary">{rolesExpanded ? "Hide catalogue" : "View catalogue"}</span>
                    </p></div>
                  </div>
                  {rolesExpanded && <div>
                    <SearchInput
                      value={roleSearch}
                      onChange={setRoleSearch}
                      placeholder="Filter role code or name"
                      ariaLabel="Filter roles"
                    />
                  </div>}
                </div>
                {rolesExpanded && <PermissionCatalogPanel />}
                {rolesExpanded && (filteredRoles.length === 0 ? (
                  <EmptyState title="No matching roles" description="Adjust your search filter." />
                ) : (
                  <DataTable
                    columns={[
                      { key: "code", header: "Role code", render: (r) => <code>{r.code}</code> },
                      { key: "name", header: "Role Name", render: (r) => r.name },
                      { key: "dashboards", header: "Assigned dashboards", render: (r) => roleDashboards === null ? "Unavailable" :
                        roleDashboards.find(row => row.role_id === r.id)?.dashboards.map(d => d.name).join(", ") || "No active grants" },
                      { key: "desc", header: "Description", render: (r) => r.description },
                      {
                        key: "status",
                        header: "Status",
                        render: (r) => (
                          <StatusBadge
                            label={r.is_active ? "Active" : "Inactive"}
                            tone={r.is_active ? "ok" : "warn"}
                          />
                        ),
                      },
                    ]}
                    rows={filteredRoles}
                    rowKey={(r) => r.id}
                  />
                ))}
              </Card>

              <Card className="account-panel-card space-y-4">
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="account-list-heading">
                      <span className="account-section-icon"><ContactRound size={19} aria-hidden="true" /></span>
                      <div><button type="button" onClick={() => setAccountsExpanded((expanded) => !expanded)} aria-expanded={accountsExpanded} className="inline-flex items-center gap-2 rounded-lg text-left text-base font-semibold text-ink hover:text-primary">
                        {accountsExpanded ? <ChevronUp className="h-5 w-5" /> : <ChevronDown className="h-5 w-5" />}{t.accountActivity}
                      </button>
                      <p className="text-xs text-muted">{t.accountActivityDesc} Live IAM records, including account creation and last successful login.</p>
                      </div>
                    </div>
                    {accountsExpanded && <div className="flex flex-wrap items-center gap-2">
                      <label className="text-xs font-medium text-muted" htmlFor="account-login-window">Login window</label>
                      <select
                        id="account-login-window"
                        aria-label="Filter logins by day"
                        value={accountLoginWindow}
                        onChange={(event) => setAccountLoginWindow(event.target.value as typeof accountLoginWindow)}
                        className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                      >
                        <option value="all">All accounts</option>
                        <option value="1">Last 1 day</option>
                        <option value="7">Last 7 days</option>
                        <option value="14">Last 14 days</option>
                        <option value="30">Last 30 days</option>
                      </select>
                      <Button type="button" variant="secondary" onClick={() => void loadAll()}>Refresh</Button>
                    </div>}
                  </div>
                </div>
                {accountsExpanded && (filteredIamUsers.length === 0 ? (
                  <EmptyState title="No accounts available" description="Authorized IAM accounts will appear here." />
                ) : (
                  <DataTable
                    columns={[
                      { key: "account", header: "Account", render: (account) => {
                        const fullName = `${account.first_name} ${account.last_name}`.trim();
                        const identifier = account.identity_type === "patient"
                          ? (account.phone || account.username || fullName)
                          : (account.username || account.phone || fullName);
                        return (
                          <span>
                            {fullName || identifier}
                            <span className="block text-xs text-muted">
                              {account.identity_type === "patient" && account.phone
                                ? `Username: ${identifier} · Phone: ${account.phone}`
                                : identifier}
                            </span>
                          </span>
                        );
                      } },
                      { key: "identity", header: "Identity", render: (account) => account.identity_type },
                      { key: "state", header: "State", render: (account) => <StatusBadge label={account.account_state} tone={account.is_active ? "ok" : "warn"} /> },
                      { key: "created", header: "Created (IST)", render: (account) => account.created_at ? new Date(account.created_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }) : "Unavailable" },
                      { key: "lastLogin", header: "Last successful login (IST)", render: (account) => account.last_login_at ? new Date(account.last_login_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }) : "Never" },
                      { key: "actions", header: "Manage", render: (account) => <div className="flex flex-wrap gap-2"><Button type="button" variant="secondary" onClick={() => window.location.assign(`/portal/administration/accounts/${account.id}`)}><Pencil className="mr-1 h-3.5 w-3.5" />Manage access</Button><Button type="button" variant="secondary" onClick={() => void toggleAccountAccess(account)}>{account.is_active ? <UserX className="mr-1 h-3.5 w-3.5" /> : <UserCheck className="mr-1 h-3.5 w-3.5" />}{account.is_active ? "Deactivate" : "Restore"}</Button></div> },
                    ]}
                    rows={filteredIamUsers}
                    rowKey={(account) => account.id}
                  />
                ))}
              </Card>

            </>
          )}
        </div>
      )}

      {activeTab === "Audit" && (
        <Card className="admin-audit-panel">
          <div className="admin-audit-header">
            <div className="admin-audit-heading">
              <span className="account-section-icon" aria-hidden="true"><ScrollText size={21} /></span>
              <div>
                <p className="governance-eyebrow">Security &amp; compliance</p>
                <h2>{t.auditTitle}</h2>
                <p className="admin-audit-subtitle">{t.auditSubtitle}</p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <AuditExportButton preset={auditPreset} search={auditSearch} module={auditModuleFilter} outcome={auditOutcomeFilter} actor={auditActor} from={auditFrom} to={auditTo} />
              <StatusBadge label="FR-SYS • Read-Only" tone="ok" />
              <Button type="button" variant="secondary" onClick={() => void loadAudit()}>
                {t.refresh}
              </Button>
            </div>
          </div>

          <section className="admin-audit-filters" aria-label="Audit filters">
          <div className="admin-audit-section-title"><h3>Filter audit events</h3><p>Search by activity, actor or date range.</p></div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <SearchInput
              id="audit-search"
              value={auditSearch}
              onChange={(val) => {
                setAuditSearch(val);
                setAuditPage(1);
              }}
              placeholder={t.auditSearchPlaceholder}
              ariaLabel={t.auditSearchPlaceholder}
            />
            <select
              aria-label="Filter hospital area"
              value={auditModuleFilter}
              onChange={(e) => {
                setAuditModuleFilter(e.target.value);
                setAuditPage(1);
              }}
              className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink [color-scheme:light] dark:[color-scheme:dark]"
            >
              <option value="" className="bg-canvas text-ink">{t.allModules}</option>
              {AUDIT_AREAS.map((area) => (
                <option key={area.value} value={area.value} className="bg-canvas text-ink">{area.label}</option>
              ))}
            </select>
            <select
              aria-label="Filter audit outcome"
              value={auditOutcomeFilter}
              onChange={(e) => {
                setAuditOutcomeFilter(e.target.value);
                setAuditPage(1);
              }}
              className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink [color-scheme:light] dark:[color-scheme:dark]"
            >
              <option value="" className="bg-canvas text-ink">{t.allOutcomes}</option>
              <option value="success" className="bg-canvas text-ink">success</option>
              <option value="denied" className="bg-canvas text-ink">denied</option>
              <option value="failure" className="bg-canvas text-ink">failure</option>
            </select>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <label>Actor<input className="block w-full rounded-lg border border-line bg-canvas p-2" value={auditActor}
              onChange={e => { setAuditActor(e.target.value); setAuditPage(1); }} /></label>
            <label>From<input type="date" className="block w-full rounded-lg border border-line bg-canvas p-2" value={auditFrom}
              onChange={e => { setAuditFrom(e.target.value); setAuditPage(1); }} /></label>
            <label>Through<input type="date" className="block w-full rounded-lg border border-line bg-canvas p-2" value={auditTo}
              onChange={e => { setAuditTo(e.target.value); setAuditPage(1); }} /></label>
          </div>
          <div className="admin-audit-presets" aria-label="Quick audit filters">
            {[["All events", ""], ["Login", "login"], ["Clinical record views", "clinical"],
              ["Financial", "financial"], ["Permission changes", "permissions"],
              ["Exports", "exports"], ["Document access", "documents"], ["System failures", "system_failures"]].map(([label, preset]) =>
              <Button key={label} type="button" variant={auditPreset === preset ? "default" : "secondary"} aria-pressed={auditPreset === preset} onClick={() => {
                setAuditPreset(preset); setAuditModuleFilter(""); setAuditSearch(""); setAuditOutcomeFilter("");
                setAuditActor(""); setAuditFrom(""); setAuditTo(""); setAuditPage(1);
              }}>{label}</Button>)}
          </div>

          </section>
          <section className="admin-audit-results" aria-label="Audit event results">
          <div className="admin-audit-results-heading">
            <h3>Recorded events</h3>
            {auditCount !== null && <span className="admin-audit-count">{auditCount.toLocaleString()} events</span>}
          </div>
          {auditError && <ErrorState message={auditError} onRetry={() => void loadAudit()} />}

          {auditLoading ? (
            <LoadingState message={t.loadingAudit} />
          ) : auditEvents.length === 0 ? (
            <EmptyState title={t.emptyAuditTitle} description={t.emptyAuditDesc} />
          ) : (
            <>
              <DataTable
                rowKey={(ev) => ev.id}
                rows={auditEvents}
                columns={[
                  { key: "time", header: t.colTime, render: (ev) => <span className="text-xs">{ev.event_time_ist}</span> },
                  {
                    key: "actor",
                    header: t.colActor,
                    render: (ev) => (
                      <span className="text-xs">
                        {ev.actor_username} {ev.actor_role_code ? `(${ev.actor_role_code})` : ""}
                      </span>
                    ),
                  },
                  { key: "module", header: t.colModule, render: (ev) => <code>{ev.module_code}</code> },
                  { key: "action", header: t.colAction, render: (ev) => <code>{ev.action}</code> },
                  { key: "resource", header: t.colResource, render: (ev) => ev.resource_type },
                  {
                    key: "outcome",
                    header: t.colOutcome,
                    render: (ev) => (
                      <StatusBadge
                        label={ev.outcome}
                        tone={ev.outcome === "success" ? "ok" : ev.outcome === "denied" ? "warn" : "error"}
                      />
                    ),
                  },
                ]}
              />
              <div className="rounded-lg border border-line bg-canvas px-3 py-3 sm:flex sm:items-center sm:justify-between sm:gap-4">
                <div className="mb-3 text-xs text-muted sm:mb-0">
                  <span className="font-medium text-ink">{t.auditTotal}: {auditCount ?? auditEvents.length}</span>
                  <span className="mx-2 text-line">|</span>
                  <span>Page {auditPage} of {auditTotalPages}</span>
                </div>
                <nav className="flex flex-wrap items-center gap-1.5" aria-label="Audit log pages">
                  <Button
                    type="button"
                    variant="secondary"
                    className="px-3 py-2"
                    disabled={auditPage <= 1}
                    onClick={() => setAuditPage((p) => Math.max(1, p - 1))}
                  >
                    {t.prev}
                  </Button>
                  {auditVisiblePages.map((page) => (
                    <Button
                      key={page}
                      type="button"
                      variant={page === auditPage ? "default" : "secondary"}
                      className="min-w-10 px-3 py-2"
                      aria-current={page === auditPage ? "page" : undefined}
                      onClick={() => setAuditPage(page)}
                    >
                      {page}
                    </Button>
                  ))}
                  <Button
                    type="button"
                    variant="secondary"
                    className="px-3 py-2"
                    disabled={auditPage >= auditTotalPages}
                    onClick={() => setAuditPage((p) => p + 1)}
                  >
                    {t.next}
                  </Button>
                </nav>
              </div>
            </>
          )}
          </section>
        </Card>
      )}

      {activeTab === "Configuration" && (
        <div className="space-y-5">
          <section className="governance-card">
            <div className="mb-5 flex flex-wrap items-end justify-between gap-2">
              <div>
                <p className="text-base font-semibold text-ink">{t.hospitalSetup}</p>
                <p className="mt-1 text-sm text-muted">{t.hospitalSetupDesc}</p>
              </div>
            </div>
            <div className="admin-config-nav" role="tablist" aria-label="Hospital setup sections">
              {CONFIG_SUBTABS.map((sub) => (
                <Button
                  key={sub.key}
                  type="button"
                  role="tab"
                  aria-selected={configSection === sub.key}
                  variant={configSection === sub.key ? "default" : "secondary"}
                  className="governance-tab"
                  onClick={() => setConfigSection(sub.key)}
                >
                  {sub.key && (lang === "te" ? sub.teLabel : lang === "hi" ? sub.hiLabel : lang === "ur" ? sub.urLabel : sub.label)}
                </Button>
              ))}
            </div>
          </section>

          {loading ? (
            <LoadingState message="Loading master configuration..." />
          ) : configSection === "approval-policies" ? (
            <ApprovalPolicyPanel language={lang} />
          ) : configSection === "numbering" ? (
            <NumberingPanel />
          ) : configSection === "closures" ? (
            <ClosurePanel />
          ) : configSection === "presentation" ? (
            <PresentationPanel />
          ) : configSection === "website" ? (
            <WebsiteManagement onHospitalProfile={()=>setConfigSection("hospital-profile")} />
          ) : configSection === "hospital-profile" ? (
            <HospitalProfilePage />
          ) : configSection === "departments" ? (
            <div className="space-y-5">
              <Card>
                <h2 className="text-base font-semibold mb-3">Create Department</h2>
                <form
                  onSubmit={(e) => void handleCreateDepartment(e)}
                  className="grid grid-cols-1 gap-4 md:grid-cols-2"
                >
                  <FormField id="dept-code" label="Code" required>
                    <input
                      id="dept-code"
                      value={newDeptCode}
                      onChange={(e) => setNewDeptCode(e.target.value)}
                      required
                      maxLength={30}
                      placeholder="CARD"
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="dept-name" label="Department Name" required>
                    <input
                      id="dept-name"
                      value={newDeptName}
                      onChange={(e) => setNewDeptName(e.target.value)}
                      required
                      maxLength={120}
                      placeholder="Cardiology"
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <div className="flex flex-wrap gap-4 text-sm md:col-span-2">
                    <label className="flex items-center gap-2 whitespace-nowrap">
                      <input
                        type="checkbox"
                        checked={newDeptClinical}
                        onChange={(e) => setNewDeptClinical(e.target.checked)}
                      />
                      Clinical
                    </label>
                    <label className="flex items-center gap-2 whitespace-nowrap">
                      <input
                        type="checkbox"
                        checked={newDeptAppts}
                        onChange={(e) => setNewDeptAppts(e.target.checked)}
                      />
                      Allows Appointments
                    </label>
                  </div>
                  <div className="md:col-span-2 md:flex md:justify-end"><Button type="submit">Add Department</Button></div>
                </form>
              </Card>

              <Card className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <h3 className="text-base font-semibold">Departments</h3>
                  <div className="w-64">
                    <SearchInput
                      value={deptSearch}
                      onChange={setDeptSearch}
                      placeholder="Search department code or name"
                      ariaLabel="Search departments"
                    />
                  </div>
                </div>
                {filteredDepartments.length === 0 ? (
                  <EmptyState
                    title="No matching departments"
                    description="Adjust your search filter or add a new department."
                  />
                ) : (
                  <DataTable
                  columns={[
                    { key: "code", header: "Code", render: (d) => <code>{d.code}</code> },
                    {
                      key: "name",
                      header: "Name",
                      render: (d) =>
                        editingDeptId === d.id ? (
                          <input
                            aria-label={`Edit name for ${d.code}`}
                            value={editDeptName}
                            onChange={(e) => setEditDeptName(e.target.value)}
                            className="rounded border border-line px-2 py-1 text-sm"
                          />
                        ) : (
                          d.name
                        ),
                    },
                    { key: "specializations", header: "Specializations", render: (d) => d.specializations.length > 0 ? <div className="flex flex-wrap gap-1">{d.specializations.map((specialization) => <span key={specialization.id} className="rounded-full bg-primary/10 px-2 py-0.5 text-xs text-primary">{specialization.name}</span>)}</div> : <span className="text-xs text-muted">None allocated</span> },
                    {
                      key: "status",
                      header: "Status",
                      render: (d) => (
                        <StatusBadge
                          label={d.is_active ? "Active" : "Inactive"}
                          tone={d.is_active ? "ok" : "warn"}
                        />
                      ),
                    },
                    {
                      key: "actions",
                      header: "Actions",
                      render: (d) => (
                        <div className="flex gap-2">
                          {editingDeptId === d.id ? (
                            <>
                              <Button
                                type="button"
                                onClick={() => void handleSaveDepartmentEdit(d)}
                              >
                                Save
                              </Button>
                              <Button
                                type="button"
                                variant="secondary"
                                onClick={() => setEditingDeptId(null)}
                              >
                                Cancel
                              </Button>
                            </>
                          ) : (
                            <>
                              <Button
                                type="button"
                                variant="secondary"
                                onClick={() => {
                                  setEditingDeptId(d.id);
                                  setEditDeptName(d.name);
                                }}
                              >
                                Edit
                              </Button>
                              <Button
                                type="button"
                                variant="secondary"
                                onClick={() => void handleToggleDepartmentActive(d)}
                              >
                                {d.is_active ? "Deactivate" : "Activate"}
                              </Button>
                            </>
                          )}
                        </div>
                      ),
                    },
                  ]}
                  rows={filteredDepartments}
                  rowKey={(d) => d.id}
                />
                )}
              </Card>
            </div>
          ) : configSection === "specializations" ? (
            <div className="space-y-5">
              <Card>
                <h2 className="text-base font-semibold mb-3">Create Specialization</h2>
                <form
                  onSubmit={(e) => void handleCreateSpecialization(e)}
                  className="grid grid-cols-1 gap-4 md:grid-cols-3 md:items-start"
                >
                  <FormField id="spec-code" label="Code" required>
                    <input
                      id="spec-code"
                      value={newSpecCode}
                      onChange={(e) => setNewSpecCode(e.target.value)}
                      required
                      maxLength={30}
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="spec-name" label="Specialization Name" required>
                    <input
                      id="spec-name"
                      value={newSpecName}
                      onChange={(e) => setNewSpecName(e.target.value)}
                      required
                      maxLength={120}
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="spec-departments" label="Allocate to departments">
                    <MultiSelectDropdown id="spec-departments" items={departments.filter((department) => department.is_active).map((department) => ({ id: department.id, label: `${department.code} — ${department.name}` }))} value={newSpecDepartmentIds} onChange={setNewSpecDepartmentIds} placeholder="Choose departments (optional)" />
                    <p className="mt-1 text-xs text-muted">Select every department that provides this specialization.</p>
                  </FormField>
                  <Button type="submit" className="w-full md:col-span-3">Add Specialization</Button>
                </form>
              </Card>
              <Card className="space-y-3">
                <div className="w-64">
                  <SearchInput
                    value={specSearch}
                    onChange={setSpecSearch}
                    placeholder="Search specializations"
                    ariaLabel="Search specializations"
                  />
                </div>
                {filteredSpecializations.length === 0 ? (
                  <EmptyState
                    title="No matching specializations"
                    description="Adjust your search filter or add a specialization."
                  />
                ) : (
                  <DataTable
                    columns={[
                      { key: "code", header: "Code", render: (s) => <code>{s.code}</code> },
                      { key: "name", header: "Name", render: (s) => s.name },
                      {
                        key: "active",
                        header: "Status",
                        render: (s) => (
                          <StatusBadge
                            label={s.is_active ? "Active" : "Inactive"}
                            tone={s.is_active ? "ok" : "warn"}
                          />
                        ),
                      },
                    ]}
                    rows={filteredSpecializations}
                    rowKey={(s) => s.id}
                  />
                )}
              </Card>
            </div>
          ) : configSection === "service-catalog" ? (
            <div className="space-y-5">
              <Card>
                <h2 className="text-base font-semibold mb-3">Create Service Catalog Item</h2>
                <p className="mb-4 text-sm text-muted">The service catalog is the hospital’s master list of clinical and operational services. Each item can be linked to one or more departments and is used when setting tariffs and billing.</p>
                <form
                  onSubmit={(e) => void handleCreateService(e)}
                  className="grid grid-cols-1 gap-3 md:grid-cols-5 items-end"
                >
                  <FormField id="svc-code" label="Service Code" required>
                    <input
                      id="svc-code"
                      value={newSvcCode}
                      onChange={(e) => setNewSvcCode(e.target.value)}
                      required
                      maxLength={60}
                      placeholder="REG-OPD-CARD"
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="svc-name" label="Service Name" required>
                    <input
                      id="svc-name"
                      value={newSvcName}
                      onChange={(e) => setNewSvcName(e.target.value)}
                      required
                      maxLength={200}
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="svc-cat" label="Category" required>
                    <input
                      id="svc-cat"
                      value={newSvcCategory}
                      onChange={(e) => setNewSvcCategory(e.target.value)}
                      required
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="svc-dept" label="Department">
                    <MultiSelectDropdown id="svc-dept" items={departments.filter((department) => department.is_active).map((department) => ({ id: department.id, label: `${department.code} — ${department.name}` }))} value={newSvcDeptIds} onChange={setNewSvcDeptIds} placeholder="Hospital-wide (no department selected)" />
                  </FormField>
                  <Button type="submit">Add Service</Button>
                </form>
              </Card>

              <Card className="space-y-3">
                <div className="w-64">
                  <SearchInput
                    value={svcSearch}
                    onChange={setSvcSearch}
                    placeholder="Search service catalog"
                    ariaLabel="Search service catalog"
                  />
                </div>
                {filteredServices.length === 0 ? (
                  <EmptyState
                    title="No matching services"
                    description="Adjust your search filter or add a service item."
                  />
                ) : (
                  <DataTable
                  columns={[
                    { key: "code", header: "Code", render: (s) => <code>{s.service_code}</code> },
                    {
                      key: "name",
                      header: "Name",
                      render: (s) =>
                        editingSvcId === s.id ? (
                          <input
                            value={editSvcName}
                            onChange={(e) => setEditSvcName(e.target.value)}
                            className="rounded border border-line px-2 py-1 text-sm"
                          />
                        ) : (
                          s.name
                        ),
                    },
                    { key: "cat", header: "Category", render: (s) => s.service_category },
                    {
                      key: "dept",
                      header: "Department",
                      render: (s) => s.department_name || "Hospital-wide",
                    },
                    {
                      key: "actions",
                      header: "Actions",
                      render: (s) => <Button type="button" variant="secondary" onClick={() => { setEditingSvcId(s.id); setEditSvcName(s.name); }}>Edit</Button>,
                    },
                  ]}
                  rows={filteredServices}
                  rowKey={(s) => s.id}
                />
                )}
              </Card>
            </div>
          ) : configSection === "tariffs" ? (
            <div className="space-y-5">
              <Card>
                <h2 className="text-base font-semibold mb-3">Resolve Active INR Tariff</h2>
                <form
                  onSubmit={(e) => void handleResolveTariff(e)}
                  className="grid grid-cols-1 gap-3 md:grid-cols-3 items-end"
                >
                  <FormField id="resolve-code" label="Service Code" required>
                    <input
                      id="resolve-code"
                      value={resolveCode}
                      onChange={(e) => setResolveCode(e.target.value)}
                      required
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="resolve-payer" label="Payer Category">
                    <input
                      id="resolve-payer"
                      value={resolvePayer}
                      onChange={(e) => setResolvePayer(e.target.value)}
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <Button type="submit">Resolve Tariff</Button>
                </form>
                {resolveError && (
                  <p role="alert" className="mt-3 text-sm font-medium text-danger">
                    {resolveError}
                  </p>
                )}
                {resolvedResult && (
                  <div className="mt-3 rounded-lg border border-line bg-canvas p-3 text-sm">
                    Resolved <strong>{resolvedResult.service_code}</strong> ({resolvedResult.payer_category}):{" "}
                    <CurrencyDisplay amount={resolvedResult.unit_price} />
                  </div>
                )}
              </Card>

              <Card>
                <h3 className="text-base font-semibold mb-3">Create INR Tariff (R-01)</h3>
                <form
                  onSubmit={(e) => void handleCreateTariff(e)}
                  className="grid grid-cols-1 gap-3 md:grid-cols-4 items-end"
                >
                  <FormField id="tariff-svc" label="Service" required>
                    <select
                      id="tariff-svc"
                      value={newTariffSvcId}
                      onChange={(e) => setNewTariffSvcId(e.target.value)}
                      required
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    >
                      {services.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.service_code} — {s.name}
                        </option>
                      ))}
                    </select>
                  </FormField>
                  <FormField id="tariff-payer" label="Payer Category" required>
                    <input
                      id="tariff-payer"
                      value={newTariffPayer}
                      onChange={(e) => setNewTariffPayer(e.target.value)}
                      required
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="tariff-price" label="Unit Price (INR)" required>
                    <input
                      id="tariff-price"
                      type="number"
                      step="0.01"
                      min="0"
                      value={newTariffPrice}
                      onChange={(e) => setNewTariffPrice(e.target.value)}
                      required
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <Button type="submit">Add Tariff</Button>
                </form>
              </Card>

              <Card className="space-y-3">
                <div className="w-64">
                  <SearchInput
                    value={tariffSearch}
                    onChange={setTariffSearch}
                    placeholder="Search tariff service code"
                    ariaLabel="Search tariffs"
                  />
                </div>
                {filteredTariffs.length === 0 ? (
                  <EmptyState
                    title="No matching tariffs"
                    description="Adjust your search filter or add an INR tariff."
                  />
                ) : (
                  <DataTable
                  columns={[
                    { key: "code", header: "Service", render: (t) => <code>{t.service_code}</code> },
                    { key: "payer", header: "Payer", render: (t) => t.payer_category },
                    {
                      key: "price",
                      header: "Price (INR)",
                      render: (t) =>
                        editingTariffId === t.id ? (
                          <input
                            type="number"
                            step="0.01"
                            min="0"
                            value={editTariffPrice}
                            onChange={(e) => setEditTariffPrice(e.target.value)}
                            className="w-28 rounded border border-line px-2 py-1 text-sm"
                          />
                        ) : (
                          <CurrencyDisplay amount={t.unit_price} />
                        ),
                    },
                    {
                      key: "actions",
                      header: "Actions",
                      render: (t) => <Button type="button" variant="secondary" onClick={() => window.location.assign(`/portal/administration/tariffs/${t.id}`)}>Manage tariff</Button>,
                    },
                  ]}
                  rows={filteredTariffs}
                  rowKey={(t) => t.id}
                />
                )}
              </Card>
             </div>
          ) : null}
        </div>
      )}
    </div>
  );
}
