import { useCallback, useEffect, useState, type CSSProperties, type FormEvent } from "react";
import { Eye, EyeOff } from "lucide-react";

import { DataTable } from "@/components/shared/DataTable";
import { CurrencyDisplay, FormField, SearchInput } from "@/components/shared/FormControls";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { PortalArt } from "@/features/iam/PortalArt";
import type { V4PortalMeta } from "@/features/iam/portals";
import {
  getCoreText,
  getPortalDisplayName,
  getPortalDisplayTagline,
  useI18n,
  type UiLanguage,
  type DashboardLanguage,
} from "@/lib/i18n/translations";
import { usePreferences } from "@/app/usePreferences";

import {
  createDepartment,
  createDocumentSequence,
  createServiceCatalogItem,
  createSpecialization,
  updateSpecialization,
  createTariff,
  extractApiErrorMessage,
  listAuditEventsPage,
  listDepartments,
  listDocumentSequences,
  listIamPermissions,
  listIamRoles,
  listIamUsers,
  listIamWorkspaces,
  listServiceCatalog,
  listSpecializations,
  listTariffs,
  patchDepartment,
  patchDocumentSequence,
  patchServiceCatalogItem,
  patchTariff,
  provisionIamUser,
  resolveTariff,
  type AdminDepartment,
  type AdminDocumentSequence,
  type AdminServiceCatalogItem,
  type AdminSpecialization,
  type AdminTariff,
  type AuditEventItem,
  type IamPermissionCatalogItem,
  type IamRoleCatalogItem,
  type IamUserSummary,
  type IamWorkspaceCatalogItem,
  type ResolvedTariff,
} from "./api";

type ConfigSection =
  | "departments"
  | "specializations"
  | "service-catalog"
  | "tariffs"
  | "sequences";

const CONFIG_SUBTABS: { key: ConfigSection; label: string; teLabel: string; hiLabel: string; urLabel: string }[] = [
  { key: "departments", label: "Departments", teLabel: "విభాగాలు", hiLabel: "विभाग", urLabel: "شعبے" },
  { key: "specializations", label: "Specializations", teLabel: "స్పెషలైజేషన్లు", hiLabel: "विशेषज्ञताएँ", urLabel: "خصوصیات" },
  { key: "service-catalog", label: "Service Catalog", teLabel: "సేవల జాబితా", hiLabel: "सेवा सूची", urLabel: "خدمات کا کیٹلاگ" },
  { key: "tariffs", label: "Tariffs & Resolve", teLabel: "టారిఫ్ & ధరలు", hiLabel: "शुल्क और समाधान", urLabel: "نرخ اور حل" },
  { key: "sequences", label: "Document Sequences", teLabel: "నంబర్ శ్రేణులు", hiLabel: "दस्तावेज़ क्रम", urLabel: "دستاویزی سلسلے" },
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

const ADMIN_TEXT = {
  en: {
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
    depts: "विभाग", services: "सेवा सूची", tariffs: "सक्रिय शुल्क", roles: "भूमिकाएँ", perms: "अनुमतियाँ", auditTotal: "दर्ज ऑडिट घटनाएँ", viewDetails: "विवरण देखें",
    quickActions: "त्वरित प्रशासन लिंक", openAccounts: "खाते और भूमिकाएँ", openAudit: "ऑडिट लॉग खोलें", openConfig: "मुख्य सेटिंग्स",
    auditTitle: "ऑडिट ट्रेल", auditSubtitle: "सुरक्षित और अपरिवर्तनीय ऑडिट रिकॉर्ड (IST).", auditSearchPlaceholder: "उपयोगकर्ता, कार्रवाई या क्षेत्र खोजें...",
    allModules: "सभी अस्पताल क्षेत्र", allOutcomes: "सभी परिणाम", refresh: "रीफ़्रेश", loadingAudit: "ऑडिट घटनाएँ लोड हो रही हैं...",
    emptyAuditTitle: "कोई ऑडिट घटना नहीं मिली", emptyAuditDesc: "रिकॉर्ड देखने के लिए फ़िल्टर बदलें.", colTime: "तारीख और समय (IST)", colActor: "उपयोगकर्ता और भूमिका", colModule: "अस्पताल क्षेत्र", colAction: "कार्रवाई", colResource: "संसाधन", colOutcome: "परिणाम", prev: "पिछला", next: "अगला",
  },
  ur: {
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
  const [sequences, setSequences] = useState<AdminDocumentSequence[]>([]);
  const [roles, setRoles] = useState<IamRoleCatalogItem[]>([]);
  const [iamUsers, setIamUsers] = useState<IamUserSummary[]>([]);
  const [workspaces, setWorkspaces] = useState<IamWorkspaceCatalogItem[]>([]);
  const [permissions, setPermissions] = useState<IamPermissionCatalogItem[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditEventItem[]>([]);
  const [auditCount, setAuditCount] = useState<number | null>(null);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditError, setAuditError] = useState<string | null>(null);
  const [auditSearch, setAuditSearch] = useState("");
  const [auditModuleFilter, setAuditModuleFilter] = useState("");
  const [auditOutcomeFilter, setAuditOutcomeFilter] = useState("");
  const [auditActorFilter, setAuditActorFilter] = useState("");
  const [auditResourceFilter, setAuditResourceFilter] = useState("");
  const [auditDateFrom, setAuditDateFrom] = useState("");
  const [auditDateTo, setAuditDateTo] = useState("");
  const [auditPage, setAuditPage] = useState(1);

  // Search filters
  const [deptSearch, setDeptSearch] = useState("");
  const [specSearch, setSpecSearch] = useState("");
  const [svcSearch, setSvcSearch] = useState("");
  const [tariffSearch, setTariffSearch] = useState("");
  const [roleSearch, setRoleSearch] = useState("");
  const [permModuleFilter, setPermModuleFilter] = useState("");

  // Create form states
  const [newDeptCode, setNewDeptCode] = useState("");
  const [newDeptName, setNewDeptName] = useState("");
  const [newDeptClinical, setNewDeptClinical] = useState(true);
  const [newDeptAppts, setNewDeptAppts] = useState(true);

  const [newSpecCode, setNewSpecCode] = useState("");
  const [newSpecName, setNewSpecName] = useState("");

  const [newSvcCode, setNewSvcCode] = useState("");
  const [newSvcName, setNewSvcName] = useState("");
  const [newSvcCategory, setNewSvcCategory] = useState("CONSULTATION");
  const [newSvcDeptId, setNewSvcDeptId] = useState("");

  const [newTariffSvcId, setNewTariffSvcId] = useState("");
  const [newTariffPayer, setNewTariffPayer] = useState("SELF_PAY");
  const [newTariffPrice, setNewTariffPrice] = useState("500.00");

  const [resolveCode, setResolveCode] = useState("CONS-OPD-GEN");
  const [resolvePayer, setResolvePayer] = useState("SELF_PAY");
  const [resolvedResult, setResolvedResult] = useState<ResolvedTariff | null>(null);
  const [resolveError, setResolveError] = useState<string | null>(null);

  const [newSeqType, setNewSeqType] = useState("");
  const [newSeqPrefix, setNewSeqPrefix] = useState("");
  const [newSeqFy, setNewSeqFy] = useState("2026-27");
  const [newSeqPad, setNewSeqPad] = useState("6");

  const [newAccountUsername, setNewAccountUsername] = useState("");
  const [newAccountFirstName, setNewAccountFirstName] = useState("");
  const [newAccountLastName, setNewAccountLastName] = useState("");
  const [newAccountEmail, setNewAccountEmail] = useState("");
  const [newAccountPhone, setNewAccountPhone] = useState("");
  const [newAccountPassword, setNewAccountPassword] = useState("");
  const [showNewAccountPassword, setShowNewAccountPassword] = useState(false);
  const [newAccountRoleId, setNewAccountRoleId] = useState("");
  const [newAccountWorkspaceId, setNewAccountWorkspaceId] = useState("");
  const [newAccountDepartmentId, setNewAccountDepartmentId] = useState("");
  const [provisioningAccount, setProvisioningAccount] = useState(false);

  // Inline edit targets
  const [editingDeptId, setEditingDeptId] = useState<string | null>(null);
  const [editDeptName, setEditDeptName] = useState("");
  const [editingSvcId, setEditingSvcId] = useState<string | null>(null);
  const [editSvcName, setEditSvcName] = useState("");
  const [editingTariffId, setEditingTariffId] = useState<string | null>(null);
  const [editTariffPrice, setEditTariffPrice] = useState("");
  const [editingSeqId, setEditingSeqId] = useState<string | null>(null);
  const [editSeqPrefix, setEditSeqPrefix] = useState("");
  const [editSeqPad, setEditSeqPad] = useState("6");

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [depts, specs, svcs, tfs, seqs, roleList, permList] = await Promise.all([
        listDepartments(),
        listSpecializations(),
        listServiceCatalog(),
        listTariffs(),
        listDocumentSequences(),
        listIamRoles(),
        listIamPermissions(),
      ]);
      setDepartments(depts);
      setSpecializations(specs);
      setServices(svcs);
      setTariffs(tfs);
      setSequences(seqs);
      setRoles(roleList);
      setPermissions(permList);
      setNewAccountRoleId((prev) => prev || roleList.find((r) => r.is_active)?.id || "");
      void listIamUsers().then(setIamUsers).catch(() => setIamUsers([]));
      void listIamWorkspaces()
        .then((wsList) => {
          setWorkspaces(wsList);
          setNewAccountWorkspaceId((prev) => prev || wsList[0]?.id || "");
        })
        .catch(() => setWorkspaces([]));
      if (!newTariffSvcId && svcs.length > 0) {
        setNewTariffSvcId(svcs[0].id);
      }
      listAuditEventsPage({ page: 1, page_size: 1 })
        .then((auditRes) => setAuditCount(auditRes.totalCount))
        .catch(() => {});
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [newTariffSvcId]);

  const loadAudit = useCallback(async () => {
    setAuditLoading(true);
    setAuditError(null);
    try {
      const res = await listAuditEventsPage({
        search: auditSearch,
        module_code: auditModuleFilter,
        outcome: auditOutcomeFilter,
        actor: auditActorFilter,
        resource_type: auditResourceFilter,
        date_from: auditDateFrom,
        date_to: auditDateTo,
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
  }, [auditActorFilter, auditDateFrom, auditDateTo, auditModuleFilter, auditOutcomeFilter, auditPage, auditResourceFilter, auditSearch]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (activeTab === "Audit") {
      void loadAudit();
    }
  }, [activeTab, loadAudit]);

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
        workspace_id: newAccountWorkspaceId,
        department_id: newAccountDepartmentId || null,
      });
      setIamUsers((previous) => [created, ...previous]);
      setNewAccountUsername("");
      setNewAccountFirstName("");
      setNewAccountLastName("");
      setNewAccountEmail("");
      setNewAccountPhone("");
      setNewAccountPassword("");
      setNewAccountDepartmentId("");
      setStatusNotice(`Created ${created.username}. The account can now sign in to its assigned workspace.`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setProvisioningAccount(false);
    }
  }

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
      setNewSpecCode("");
      setNewSpecName("");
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
        department_id: newSvcDeptId || null,
      });
      setServices((prev) => [...prev, created]);
      setNewSvcCode("");
      setNewSvcName("");
      setStatusNotice(`Created service ${created.service_code}.`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  }

  async function handleSaveServiceEdit(svc: AdminServiceCatalogItem) {
    setError(null);
    try {
      const updated = await patchServiceCatalogItem(svc.id, { name: editSvcName });
      setServices((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      setEditingSvcId(null);
      setStatusNotice(`Updated service ${updated.service_code}.`);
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

  async function handleSaveTariffEdit(tariff: AdminTariff) {
    setError(null);
    try {
      const updated = await patchTariff(tariff.id, { unit_price: editTariffPrice });
      setTariffs((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
      setEditingTariffId(null);
      setStatusNotice(`Updated tariff for ${updated.service_code}.`);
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

  async function handleCreateSequence(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setStatusNotice(null);
    try {
      const created = await createDocumentSequence({
        document_type: newSeqType,
        prefix: newSeqPrefix,
        financial_year: newSeqFy,
        current_value: 0,
        padding_length: Number(newSeqPad) || 6,
      });
      setSequences((prev) => [...prev, created]);
      setNewSeqType("");
      setNewSeqPrefix("");
      setStatusNotice(`Created document sequence ${created.document_type}.`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    }
  }

  async function handleSaveSequenceEdit(seq: AdminDocumentSequence) {
    setError(null);
    try {
      const updated = await patchDocumentSequence(seq.id, {
        prefix: editSeqPrefix,
        padding_length: Number(editSeqPad) || seq.padding_length,
      });
      setSequences((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      setEditingSeqId(null);
      setStatusNotice(`Updated document sequence ${updated.document_type}.`);
    } catch (err) {
      setError(extractApiErrorMessage(err));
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
  const filteredPermissions = permissions.filter(
    (p) =>
      !permModuleFilter.trim() ||
      p.module_code.toLowerCase().includes(permModuleFilter.trim().toLowerCase()),
  );

  const uhidSeq = sequences.find((s) => s.document_type === "UHID");

  return (
    <div className="space-y-5">
      {error && <ErrorState message={error} onRetry={() => void loadAll()} />}
      {statusNotice && (
        <Card role="status" className="border-emerald-300 bg-emerald-50 text-emerald-950 text-sm">
          {statusNotice}
        </Card>
      )}

      {activeTab === "Overview" && (
        <>
          <section
            className="v4-hero flex items-center justify-between gap-6 overflow-hidden rounded-3xl p-7 text-white"
            style={{ "--nc-accent": portal.accent } as CSSProperties}
          >
            <div>
              <small className="text-xs font-semibold uppercase tracking-wider text-[#b7f2ee]">
                {getCoreText(lang, "heroEyebrow")}
              </small>
              <h2 className="mt-2 text-2xl md:text-3xl font-bold">
                {getPortalDisplayName(portal.slug, portal.name, lang)}
              </h2>
              <p className="mt-2 text-sm text-[#e1f6f6]">
                {getPortalDisplayTagline(portal.slug, portal.tagline, lang)}
              </p>
            </div>
            <PortalArt portal={portal} />
          </section>

          {loading ? (
            <LoadingState message="Loading administration master registers..." />
          ) : (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {[
                { label: t.depts, value: departments.length, tab: "Configuration", section: "departments" as ConfigSection },
                { label: t.services, value: services.length, tab: "Configuration", section: "service-catalog" as ConfigSection },
                { label: t.tariffs, value: tariffs.filter((item) => item.is_active).length, tab: "Configuration", section: "tariffs" as ConfigSection },
                { label: t.roles, value: roles.length, tab: "Accounts" },
                { label: t.perms, value: permissions.length, tab: "Accounts" },
                { label: t.auditTotal, value: auditCount !== null ? auditCount : "—", tab: "Audit" },
              ].map((metric) => (
                <button key={metric.label} type="button" onClick={() => { if (metric.section) setConfigSection(metric.section); onNavigateTab?.(metric.tab); }} className="rounded-xl border border-line bg-surface p-5 text-left shadow-sm transition hover:-translate-y-0.5 hover:border-primary hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
                  <p className="text-xs uppercase tracking-wide text-muted">{metric.label}</p>
                  <p className="mt-1 text-2xl font-bold text-ink">{metric.value}</p>
                  <span className="mt-2 block text-xs text-primary">{t.viewDetails} →</span>
                </button>
              ))}
            </div>
          )}

          {onNavigateTab && (
            <Card className="space-y-3">
              <h3 className="text-base font-semibold text-ink">{t.quickActions}</h3>
              <div className="flex flex-wrap gap-2">
                <Button type="button" onClick={() => onNavigateTab("Accounts")}>
                  {t.openAccounts}
                </Button>
                <Button type="button" variant="secondary" onClick={() => onNavigateTab("Audit")}>
                  {t.openAudit}
                </Button>
                <Button type="button" variant="secondary" onClick={() => onNavigateTab("Configuration")}>
                  {t.openConfig}
                </Button>
              </div>
            </Card>
          )}

          <Card className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold">
                Shared UHID &amp; Request Idempotency Foundation
              </h3>
              <StatusBadge label="Live (P01-A-CP01)" tone="ok" />
            </div>
            <p className="text-sm text-muted">
              Atomic PostgreSQL <code>SELECT FOR UPDATE</code> sequence allocator and two-phase
              fenced request idempotency are active.
              {uhidSeq
                ? ` UHID sequence (${uhidSeq.prefix}, FY ${uhidSeq.financial_year || "default"}) current value: ${uhidSeq.current_value}.`
                : ""}
            </p>
          </Card>
        </>
      )}

      {activeTab === "Accounts" && (
        <div className="space-y-5">
          {loading ? (
            <LoadingState message="Loading IAM role and permission catalog..." />
          ) : (
            <>
              <Card className="space-y-4">
                <div>
                  <h2 className="text-lg font-semibold">Create staff account</h2>
                  <p className="text-xs text-muted">
                    Create the account, assign its role and grant one workspace. Initial password requires at least 12 characters with letters and numbers, and is never displayed or stored in the dashboard.
                  </p>
                </div>
                <form
                  onSubmit={(event) => void handleProvisionAccount(event)}
                  className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3"
                >
                  <FormField id="account-username" label="Username" required>
                    <input
                      id="account-username"
                      value={newAccountUsername}
                      onChange={(event) => setNewAccountUsername(event.target.value)}
                      required
                      maxLength={150}
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="account-first-name" label="First name" required>
                    <input
                      id="account-first-name"
                      value={newAccountFirstName}
                      onChange={(event) => setNewAccountFirstName(event.target.value)}
                      required
                      maxLength={100}
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="account-last-name" label="Last name">
                    <input
                      id="account-last-name"
                      value={newAccountLastName}
                      onChange={(event) => setNewAccountLastName(event.target.value)}
                      maxLength={100}
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="account-email" label="Email">
                    <input
                      id="account-email"
                      type="email"
                      value={newAccountEmail}
                      onChange={(event) => setNewAccountEmail(event.target.value)}
                      maxLength={254}
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="account-phone" label="Phone">
                    <input
                      id="account-phone"
                      value={newAccountPhone}
                      onChange={(event) => setNewAccountPhone(event.target.value)}
                      maxLength={20}
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="account-password" label="Initial password" required>
                    <div className="relative">
                      <input
                        id="account-password"
                        type={showNewAccountPassword ? "text" : "password"}
                        value={newAccountPassword}
                        onChange={(event) => setNewAccountPassword(event.target.value)}
                        minLength={12}
                        maxLength={256}
                        required
                        className="w-full rounded-lg border border-line bg-canvas px-3 py-2 pr-10 text-sm"
                      />
                      <button
                        type="button"
                        onClick={() => setShowNewAccountPassword((shown) => !shown)}
                        aria-label={showNewAccountPassword ? "Hide initial password" : "Show initial password"}
                        className="absolute inset-y-0 right-0 flex items-center px-3 text-muted hover:text-ink"
                      >
                        {showNewAccountPassword ? (
                          <EyeOff className="h-4 w-4" aria-hidden="true" />
                        ) : (
                          <Eye className="h-4 w-4" aria-hidden="true" />
                        )}
                      </button>
                    </div>
                  </FormField>
                  <FormField id="account-role" label="Role" required>
                    <select
                      id="account-role"
                      value={newAccountRoleId}
                      onChange={(event) => setNewAccountRoleId(event.target.value)}
                      required
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    >
                      {roles
                        .filter((role) => role.is_active)
                        .map((role) => (
                          <option key={role.id} value={role.id}>
                            {role.code} — {role.name}
                          </option>
                        ))}
                    </select>
                  </FormField>
                  <FormField id="account-workspace" label="Authorised workspace" required>
                    <select
                      id="account-workspace"
                      value={newAccountWorkspaceId}
                      onChange={(event) => setNewAccountWorkspaceId(event.target.value)}
                      required
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    >
                      {workspaces.map((workspace) => (
                        <option key={workspace.id} value={workspace.id}>
                          {workspace.name}
                        </option>
                      ))}
                    </select>
                  </FormField>
                  <FormField id="account-department" label="Department">
                    <select
                      id="account-department"
                      value={newAccountDepartmentId}
                      onChange={(event) => setNewAccountDepartmentId(event.target.value)}
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    >
                      <option value="">Hospital-wide</option>
                      {departments
                        .filter((department) => department.is_active)
                        .map((department) => (
                          <option key={department.id} value={department.id}>
                            {department.code} — {department.name}
                          </option>
                        ))}
                    </select>
                  </FormField>
                  <div className="md:col-span-2 xl:col-span-3">
                    <Button
                      type="submit"
                      disabled={provisioningAccount || !newAccountRoleId || !newAccountWorkspaceId}
                    >
                      {provisioningAccount ? "Creating account…" : "Create account and grant access"}
                    </Button>
                  </div>
                </form>
              </Card>

              <Card className="space-y-4">
                <div className="grid grid-cols-1 gap-3 lg:grid-cols-[1fr_260px_auto] lg:items-end">
                  <div>
                    <h2 className="text-lg font-semibold">Roles &amp; access</h2>
                    <p className="text-xs text-muted">
                      Set up the people who can use each part of the hospital workspace.
                    </p>
                  </div>
                  <div>
                    <SearchInput
                      value={roleSearch}
                      onChange={setRoleSearch}
                      placeholder="Filter role code or name"
                      ariaLabel="Filter roles"
                    />
                  </div>
                </div>
                {filteredRoles.length === 0 ? (
                  <EmptyState title="No matching roles" description="Adjust your search filter." />
                ) : (
                  <DataTable
                    columns={[
                      { key: "code", header: "Code", render: (r) => <code>{r.code}</code> },
                      { key: "name", header: "Role Name", render: (r) => r.name },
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
                )}
              </Card>

              <Card className="space-y-4">
                <div>
                  <h3 className="text-base font-semibold">Account activity</h3>
                  <p className="text-xs text-muted">Successful application logins recorded by the authentication service.</p>
                </div>
                {iamUsers.length === 0 ? (
                  <EmptyState title="No accounts available" description="Authorized IAM accounts will appear here." />
                ) : (
                  <DataTable
                    columns={[
                      { key: "account", header: "Account", render: (account) => <span>{account.first_name} {account.last_name}<span className="block text-xs text-muted">{account.username}</span></span> },
                      { key: "identity", header: "Identity", render: (account) => account.identity_type },
                      { key: "state", header: "State", render: (account) => <StatusBadge label={account.account_state} tone={account.is_active ? "ok" : "warn"} /> },
                      { key: "lastLogin", header: "Last successful login (IST)", render: (account) => account.last_login_at ? new Date(account.last_login_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }) : "Never" },
                    ]}
                    rows={iamUsers}
                    rowKey={(account) => account.id}
                  />
                )}
              </Card>

              <Card className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <h3 className="text-base font-semibold">Access permissions</h3>
                  <div className="w-64">
                    <SearchInput
                      value={permModuleFilter}
                      onChange={setPermModuleFilter}
                      placeholder="Filter hospital area"
                      ariaLabel="Filter permissions by hospital area"
                    />
                  </div>
                </div>
                {filteredPermissions.length === 0 ? (
                  <EmptyState
                    title="No matching permissions"
                    description="No permissions match the supplied module filter."
                  />
                ) : (
                  <DataTable
                    columns={[
                      { key: "mod", header: "Module", render: (p) => <code>{p.module_code}</code> },
                      { key: "res", header: "Resource", render: (p) => p.resource_code },
                      { key: "act", header: "Action", render: (p) => p.action },
                    ]}
                    rows={filteredPermissions}
                    rowKey={(p) => p.id}
                  />
                )}
              </Card>
            </>
          )}
        </div>
      )}

      {activeTab === "Audit" && (
        <Card className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold text-ink">{t.auditTitle}</h2>
              <p className="text-xs text-muted">{t.auditSubtitle}</p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge label="FR-SYS • Read-Only" tone="ok" />
              <Button type="button" variant="secondary" onClick={() => void loadAudit()}>
                {t.refresh}
              </Button>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 lg:grid-cols-4">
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
            <SearchInput id="audit-actor" value={auditActorFilter} onChange={(val) => { setAuditActorFilter(val); setAuditPage(1); }} placeholder="Filter actor or role" ariaLabel="Filter actor or role" />
            <SearchInput id="audit-resource" value={auditResourceFilter} onChange={(val) => { setAuditResourceFilter(val); setAuditPage(1); }} placeholder="Filter record type" ariaLabel="Filter record type" />
            <label className="text-xs text-muted">From<input type="date" value={auditDateFrom} onChange={(e) => { setAuditDateFrom(e.target.value); setAuditPage(1); }} className="mt-1 w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink" /></label>
            <label className="text-xs text-muted">To<input type="date" value={auditDateTo} onChange={(e) => { setAuditDateTo(e.target.value); setAuditPage(1); }} className="mt-1 w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink" /></label>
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
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
                <span>
                  {t.auditTotal}: {auditCount ?? auditEvents.length}
                </span>
                <div className="flex gap-2">
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={auditPage <= 1}
                    onClick={() => setAuditPage((p) => Math.max(1, p - 1))}
                  >
                    {t.prev}
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={auditCount !== null ? auditPage * 20 >= auditCount : auditEvents.length < 20}
                    onClick={() => setAuditPage((p) => p + 1)}
                  >
                    {t.next}
                  </Button>
                </div>
              </div>
            </>
          )}
        </Card>
      )}

      {activeTab === "Configuration" && (
        <div className="space-y-5">
          <section className="rounded-xl border border-line bg-surface p-3 shadow-sm">
            <p className="mb-3 text-sm font-semibold text-ink">Hospital setup</p>
            <p className="mb-3 text-xs text-muted">Choose the information you want to manage.</p>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-5" role="tablist" aria-label="Hospital setup sections">
            {CONFIG_SUBTABS.map((sub) => (
              <Button
                key={sub.key}
                type="button"
                role="tab"
                aria-selected={configSection === sub.key}
                variant={configSection === sub.key ? "default" : "secondary"}
                onClick={() => setConfigSection(sub.key)}
              >
                {sub.key && (lang === "te" ? sub.teLabel : lang === "hi" ? sub.hiLabel : lang === "ur" ? sub.urLabel : sub.label)}
              </Button>
            ))}
          </div>
          </section>

          {loading ? (
            <LoadingState message="Loading master configuration..." />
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
                  className="grid grid-cols-1 gap-3 md:grid-cols-3 items-end"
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
                  <Button type="submit">Add Specialization</Button>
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
                      {
                        key: "actions",
                        header: "",
                        render: (s) => (
                          <Button
                            type="button"
                            variant="secondary"
                            onClick={() =>
                              void updateSpecialization(s.id, { is_active: !s.is_active }).then((updated) => {
                                setSpecializations((prev) => prev.map((item) => item.id === updated.id ? updated : item));
                                setStatusNotice(`${updated.code} ${updated.is_active ? "activated" : "deactivated"}.`);
                              }).catch((error) => setError(error instanceof Error ? error.message : "Unable to update specialization."))
                            }
                          >
                            {s.is_active ? "Deactivate" : "Activate"}
                          </Button>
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
                    <select
                      id="svc-dept"
                      value={newSvcDeptId}
                      onChange={(e) => setNewSvcDeptId(e.target.value)}
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    >
                      <option value="">Hospital-wide</option>
                      {departments.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.code} — {d.name}
                        </option>
                      ))}
                    </select>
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
                      render: (s) =>
                        editingSvcId === s.id ? (
                          <Button type="button" onClick={() => void handleSaveServiceEdit(s)}>
                            Save
                          </Button>
                        ) : (
                          <Button
                            type="button"
                            variant="secondary"
                            onClick={() => {
                              setEditingSvcId(s.id);
                              setEditSvcName(s.name);
                            }}
                          >
                            Edit
                          </Button>
                        ),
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
                      render: (t) =>
                        editingTariffId === t.id ? (
                          <Button type="button" onClick={() => void handleSaveTariffEdit(t)}>
                            Save
                          </Button>
                        ) : (
                          <Button
                            type="button"
                            variant="secondary"
                            onClick={() => {
                              setEditingTariffId(t.id);
                              setEditTariffPrice(t.unit_price);
                            }}
                          >
                            Edit Price
                          </Button>
                        ),
                    },
                  ]}
                  rows={filteredTariffs}
                  rowKey={(t) => t.id}
                />
                )}
              </Card>
            </div>
          ) : (
            <div className="space-y-5">
              <Card>
                <h2 className="text-base font-semibold mb-3">Create Document Sequence</h2>
                <form
                  onSubmit={(e) => void handleCreateSequence(e)}
                  className="grid grid-cols-1 gap-3 md:grid-cols-5 items-end"
                >
                  <FormField id="seq-type" label="Document Type" required>
                    <input
                      id="seq-type"
                      value={newSeqType}
                      onChange={(e) => setNewSeqType(e.target.value)}
                      required
                      placeholder="RAD_ORDER"
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="seq-prefix" label="Prefix" required>
                    <input
                      id="seq-prefix"
                      value={newSeqPrefix}
                      onChange={(e) => setNewSeqPrefix(e.target.value)}
                      required
                      placeholder="RAD"
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="seq-fy" label="Financial Year">
                    <input
                      id="seq-fy"
                      value={newSeqFy}
                      onChange={(e) => setNewSeqFy(e.target.value)}
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <FormField id="seq-pad" label="Padding (4..10)">
                    <input
                      id="seq-pad"
                      type="number"
                      min={4}
                      max={10}
                      value={newSeqPad}
                      onChange={(e) => setNewSeqPad(e.target.value)}
                      className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                    />
                  </FormField>
                  <Button type="submit">Add Sequence</Button>
                </form>
              </Card>

              <Card className="space-y-2">
                <p className="text-xs text-muted">
                  Counters allocate atomically via PostgreSQL <code>SELECT FOR UPDATE</code>;{" "}
                  <code>current_value</code> decrement or rollback is strictly blocked.
                </p>
                {sequences.length === 0 ? (
                  <EmptyState
                    title="No document sequences configured"
                    description="Create a sequence to enable atomic numbering."
                  />
                ) : (
                  <DataTable
                  columns={[
                    { key: "type", header: "Document Type", render: (s) => <code>{s.document_type}</code> },
                    {
                      key: "prefix",
                      header: "Prefix",
                      render: (s) =>
                        editingSeqId === s.id ? (
                          <input
                            value={editSeqPrefix}
                            onChange={(e) => setEditSeqPrefix(e.target.value)}
                            className="w-24 rounded border border-line px-2 py-1 text-sm"
                          />
                        ) : (
                          s.prefix
                        ),
                    },
                    { key: "fy", header: "Financial Year", render: (s) => s.financial_year || "—" },
                    { key: "val", header: "Current Value", render: (s) => s.current_value },
                    {
                      key: "pad",
                      header: "Padding",
                      render: (s) =>
                        editingSeqId === s.id ? (
                          <input
                            type="number"
                            min={4}
                            max={10}
                            value={editSeqPad}
                            onChange={(e) => setEditSeqPad(e.target.value)}
                            className="w-20 rounded border border-line px-2 py-1 text-sm"
                          />
                        ) : (
                          s.padding_length
                        ),
                    },
                    {
                      key: "actions",
                      header: "Actions",
                      render: (s) =>
                        editingSeqId === s.id ? (
                          <Button type="button" onClick={() => void handleSaveSequenceEdit(s)}>
                            Save
                          </Button>
                        ) : (
                          <Button
                            type="button"
                            variant="secondary"
                            onClick={() => {
                              setEditingSeqId(s.id);
                              setEditSeqPrefix(s.prefix);
                              setEditSeqPad(String(s.padding_length));
                            }}
                          >
                            Edit Prefix/Pad
                          </Button>
                        ),
                    },
                  ]}
                  rows={sequences}
                  rowKey={(s) => s.id}
                />
                )}
              </Card>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
