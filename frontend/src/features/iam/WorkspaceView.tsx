import { useContext, useEffect, useRef, useState, type CSSProperties } from "react";
import { Navigate, useLocation, useNavigate, useParams } from "react-router-dom";

import { AppShell } from "@/components/shared/AppShell";
import { LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Card } from "@/components/ui/card";

import { AdministrationWorkspace } from "@/features/administration/AdministrationWorkspace";
import { ManagementWorkspace } from "@/features/management/ManagementWorkspace";
import { MockWorkspace } from "@/features/mock/MockWorkspace";
import { AmbulanceWorkspace } from "@/features/ambulance/AmbulanceWorkspace";
import { AssetWorkspace } from "@/features/assets/AssetWorkspace";
import { AttendanceWorkspace } from "@/features/attendance/AttendanceWorkspace";
import { AppointmentsWorkspace } from "@/features/appointments/AppointmentsWorkspace";
import { BillingWorkspace } from "@/features/billing/BillingWorkspace";
import { CssdWorkspace } from "@/features/cssd/CssdWorkspace";
import { DiagnosticsWorkspace } from "@/features/diagnostics/DiagnosticsWorkspace";
import { DietaryWorkspace } from "@/features/dietary/DietaryWorkspace";
import { HousekeepingWorkspace } from "@/features/housekeeping/HousekeepingWorkspace";
import { HrWorkspace } from "@/features/hr/HrWorkspace";
import { DoctorWorkspace } from "@/features/opd/DoctorWorkspace";
import { DoctorEmergencyCasesPanel } from "@/features/opd/DoctorEmergencyCasesPanel";
import { DoctorPaperPrescriptionPanel } from "@/features/opd/DoctorPaperPrescriptionPanel";
import { NursingWorkspace } from "@/features/nursing/NursingWorkspace";
import { IcuWorkspace } from "@/features/icu/IcuWorkspace";
import { PatientDirectoryPanel } from "@/features/patients/PatientDirectoryPanel";
import { PatientPortalWorkspace } from "@/features/patients/PatientPortalWorkspace";
import { PatientRegistrationForm } from "@/features/patients/PatientRegistrationForm";
import { ReceptionOverviewPanel } from "@/features/patients/ReceptionOverviewPanel";
import { ReceptionEmergencyHandoff } from "@/features/patients/ReceptionEmergencyHandoff";
import type { PreferredLanguage } from "@/features/patients/types";
import { FinanceWorkspace } from "@/features/payments/FinanceWorkspace";
import { FinanceJournalPanel } from "@/features/payments/FinanceJournalPanel";
import { PharmacyOverviewPanel } from "@/features/prescriptions/PharmacyOverviewPanel";
import { PrescriptionPanel } from "@/features/prescriptions/PrescriptionPanel";
import { QueueWorkspace } from "@/features/queue/QueueWorkspace";
import { PharmacyQueue } from "@/features/pharmacy/PharmacyQueue";
import { PharmacyBillingHandoff } from "@/features/pharmacy/PharmacyBillingHandoff";
import { RadiologyWorkspace } from "@/features/radiology/RadiologyWorkspace";
import { BloodRequests } from "@/features/blood-bank/BloodRequests";
import { InsuranceWorkspace } from "@/features/insurance/InsuranceWorkspace";
import { BloodBankOverview } from "@/features/blood-bank/BloodBankOverview";
import { BloodBankUnits } from "@/features/blood-bank/BloodBankUnits";
import { BloodBankWorkflowDependencies } from "@/features/blood-bank/BloodBankWorkflowDependencies";
import { InventoryWorkspace } from "@/features/inventory/InventoryWorkspace";
import { PreferencesContext } from "@/app/preferencesContext";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import { PublicCare } from "@/app/PublicCare";
import { ModuleDashboard, ModuleDirectory } from "@/features/modules/ModuleDashboards";
import { MODULE_BY_CODE, moduleRouteIsAuthorized } from "@/features/modules/moduleRegistry";
import {
  getCoreText,
  getPortalDisplayName,
  getPortalDisplayTagline,
  getTabDisplayLabel,
} from "@/lib/i18n/translations";
import { extractApiErrorMessage, useAuth } from "./authContextHelpers";
import { PortalArt } from "./PortalArt";
import { findPortalBySlug } from "./portals";

const IMPLEMENTED_SPRINT1_SLUGS = new Set([
  "administration",
  "reception",
  "doctor",
  "nursing",
  "pharmacy",
  "billing",
  "finance",
  "hrms",
  "patient",
  "radiology",
]);

export function WorkspaceView({
  language = "en",
}: {
  language?: PreferredLanguage;
} = {}) {
  const { slug, moduleId, encounterId, patientProfileId } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const { loading, user, activeWorkspace, grants, switchWorkspace } = useAuth();
  const uiLanguageIndex = useContext(PreferencesContext)?.lang ?? 0;
  const dashboardLanguage = (["en", "te", "hi", "ur"][uiLanguageIndex] ?? "en") as DashboardLanguage;
  let portal = findPortalBySlug(slug);
  if (portal?.slug === "patient") {
    const tabs = portal.tabs.filter((tab) => tab !== "Help & Support" && tab !== "Contact Reception");
    const patientAdditions = ["Laboratory Reports", "Radiology Reports", "Health Progress", "Insurance Information", "Help & Contact"]
      .filter((tab) => !tabs.includes(tab));
    const helpIndex = tabs.indexOf("Help & Contact");
    tabs.splice(helpIndex < 0 ? tabs.length : helpIndex, 0, ...patientAdditions);
    portal = { ...portal, tabs };
  }
  if (portal?.slug === "facilities" && !portal.tabs.includes("Ambulance")) {
    portal = { ...portal, tabs: [...portal.tabs, "Ambulance"] };
  }
  const [activeTab, setActiveTab] = useState("Overview");
  const [directoryRefreshKey, setDirectoryRefreshKey] = useState(0);
  const [selectedPatientId, setSelectedPatientId] = useState<string | null>(null);
  const [workspaceSwitchError, setWorkspaceSwitchError] = useState<string | null>(null);
  const explicitWorkspaceSwitch = useRef(false);

  const selectedModule = moduleId ? MODULE_BY_CODE.get(moduleId.toUpperCase()) : undefined;
  const isModuleRoute = Boolean(moduleId);
  const isModuleDirectory = !moduleId && location.pathname.endsWith("/modules");

  const authorizedGrant = portal?.requiresGrant
    ? grants.find((g) => g.workspace_slug === portal.slug)
    : undefined;
  const effectivePermissions = user?.effective_permissions ?? [];
  const hasPermission = (moduleCode: string, resourceCode: string, action: string) =>
    effectivePermissions.some((permission) =>
      permission.module_code === moduleCode &&
      permission.resource_code === resourceCode &&
      permission.action === action,
    );
  const additionalTabs = portal?.slug === "reception" && authorizedGrant?.role_code === "R-05"
    ? [
        ...(hasPermission("FR-PAT", "patient", "view") && hasPermission("FR-ER", "visit", "create") ? ["Emergency Intake"] : []),
        ...(hasPermission("FR-ER", "visit", "view") ? ["Emergency Status"] : []),
      ]
    : portal?.slug === "doctor" && authorizedGrant?.role_code === "R-03"
      ? [
          ...(hasPermission("FR-ER", "visit", "view") ? ["Emergency Cases"] : []),
          "Emergency Access",
        ]
      : [];
  const authorizedGrantId = authorizedGrant?.grant_id;
  useEffect(() => {
    if (
      !explicitWorkspaceSwitch.current &&
      !loading &&
      authorizedGrantId &&
      activeWorkspace?.grant_id !== authorizedGrantId
    ) {
      void switchWorkspace(authorizedGrantId).catch(() => undefined);
    }
  }, [activeWorkspace?.grant_id, authorizedGrantId, loading, switchWorkspace]);

  // Normalize stale MAT resource links created before the live-module routing
  // fix.  Resource queries must always be rendered by the live MAT workspace.
  useEffect(() => {
    const resource = new URLSearchParams(location.search).get("resource");
    if (
      portal?.slug === "maternity" &&
      !moduleId &&
      (resource === "Maternity episodes" || resource === "Postnatal checks")
    ) {
      navigate(`/portal/maternity/modules/MAT?resource=${encodeURIComponent(resource)}`, { replace: true });
    }
  }, [location.search, moduleId, navigate, portal?.slug]);

  if (!portal) {
    return <Navigate to="/" replace />;
  }

  if (portal.slug === "public-website") {
    return moduleId === "WEB" || isModuleDirectory ? <PublicCare /> : <Navigate to="/public" replace />;
  }

  if (!portal.requiresGrant) {
    return <Navigate to="/public" replace />;
  }

  if (loading) {
    return (
      <main className="mx-auto w-full max-w-4xl p-6">
        <LoadingState message={getCoreText(language, "verifyingSession")} />
      </main>
    );
  }

  if (!user || !activeWorkspace) {
    return <Navigate to={`/login/${portal.slug}`} replace />;
  }

  if (!authorizedGrant) {
    return <Navigate to={`/login/${portal.slug}`} replace />;
  }

  if (isModuleRoute && !moduleRouteIsAuthorized(moduleId ?? "", portal.slug, grants.map((grant) => grant.workspace_slug), user.effective_permissions ?? [])) {
    return <Navigate to={`/portal/${portal.slug}/modules`} replace />;
  }

  if (activeWorkspace?.grant_id !== authorizedGrant.grant_id) {
    return <main className="mx-auto w-full max-w-4xl p-6"><LoadingState message={getCoreText(language, "verifyingSession")} /></main>;
  }

  const moduleResourceTab = new URLSearchParams(location.search).get("resource");
  const query = new URLSearchParams(location.search);
  const emergencyNavTab = portal.slug === "reception"
    ? query.get("emergency_view") === "intake" ? "Emergency Intake"
      : query.get("emergency_view") === "status" ? "Emergency Status" : null
    : portal.slug === "doctor" && query.get("emergency_cases") === "1"
      ? "Emergency Cases"
      : null;
  const routeTab = isModuleRoute
    ? (portal.slug === "maternity" && moduleResourceTab === "Maternity episodes"
      ? "Patients"
      : portal.slug === "maternity" && moduleResourceTab === "Postnatal checks"
        ? "Delivery"
        : moduleResourceTab === "Admissions" || moduleResourceTab === "Beds" || moduleResourceTab === "Discharge"
          ? moduleResourceTab
          : selectedModule?.code === "BED"
            ? "Beds"
            : "Overview")
    : isModuleDirectory
      ? "Overview"
      : emergencyNavTab ?? (portal.tabs.includes(query.get("tab") ?? "") ? query.get("tab")! : activeTab);
  const availableTabs = [...portal.tabs, ...additionalTabs];
  const safeActiveTab = availableTabs.includes(routeTab) ? routeTab : "Overview";

  const handleSwitchGrant = async (grantId: string) => {
    const target = grants.find((g) => g.grant_id === grantId);
    if (!target || target.grant_id === authorizedGrant.grant_id) return;

    setWorkspaceSwitchError(null);
    explicitWorkspaceSwitch.current = true;
    try {
      await switchWorkspace(grantId);
      setActiveTab("Overview");
      navigate(`/portal/${target.workspace_slug}`);
    } catch (error) {
      setWorkspaceSwitchError(extractApiErrorMessage(error));
    } finally {
      explicitWorkspaceSwitch.current = false;
    }
  };

  const handleSelectTab = (tab: string) => {
    setActiveTab(tab);
    if (portal.slug === "reception" && (tab === "Emergency Intake" || tab === "Emergency Status")) {
      navigate(`/portal/reception?emergency_view=${tab === "Emergency Intake" ? "intake" : "status"}`);
      return;
    }
    if (portal.slug === "doctor" && tab === "Emergency Cases") {
      navigate("/portal/doctor?emergency_cases=1");
      return;
    }
    if (portal.slug === "doctor" && tab === "Emergency Access") {
      navigate("/portal/doctor/emergency-access");
      return;
    }
    if (portal.slug === "reception" && tab === "Overview") {
      navigate("/portal/reception");
      return;
    }
    if (portal.slug === "ipd") {
      if (tab === "Overview") {
        navigate(`/portal/${portal.slug}`);
        return;
      }
      if (tab === "Beds") {
        navigate(`/portal/${portal.slug}/modules/BED`);
        return;
      }
      if (tab === "Admissions" || tab === "Discharge") {
        navigate(`/portal/${portal.slug}/modules/IPD?resource=${encodeURIComponent(tab)}`);
        return;
      }
    }
    if (portal.slug === "maternity") {
      const liveResourceTabs: Record<string, string> = {
        Patients: "Maternity episodes",
        Delivery: "Postnatal checks",
      };
      if (tab === "Overview") {
        navigate(`/portal/${portal.slug}`);
        return;
      }
      const resource = liveResourceTabs[tab];
      if (resource) {
        navigate(`/portal/${portal.slug}/modules/MAT?resource=${encodeURIComponent(resource)}`);
        return;
      }
    }
    // Keep the live module route when a portal tab is clicked.  Previously this
    // always navigated to /portal/:slug, silently replacing the live API view
    // with the demo workspace.
    if (isModuleRoute && selectedModule) {
      const liveResourceTabs: Record<string, string> = {
        Admissions: "Admissions",
        Discharge: "Discharge",
      };
      const resource = liveResourceTabs[tab];
      if (resource) {
        navigate(`${location.pathname}?resource=${encodeURIComponent(resource)}`);
      }
      // Keep every tab click inside the live module. The Overview tab should
      // not silently return to the demo portal route.
      return;
    }
    navigate(`/portal/${portal.slug}`);
  };

  return (
    <AppShell
      portal={portal}
      userName={user.full_name}
      roleCode={authorizedGrant.role_code}
      departmentId={authorizedGrant.department_id}
      language={language}
      onNavigatePath={(targetPath) => navigate(targetPath)}
      activeTab={safeActiveTab}
      onSelectTab={handleSelectTab}
      additionalTabs={additionalTabs}
      grants={grants}
      activeGrantId={authorizedGrant.grant_id}
      onSwitchGrant={handleSwitchGrant}
    >
      {workspaceSwitchError && (
        <Card role="alert" className="border-red-300 bg-red-50 text-red-800">
          {workspaceSwitchError}
        </Card>
      )}
      {isModuleRoute && selectedModule ? (
        <ModuleDashboard
          key={selectedModule.code}
          module={selectedModule}
          portal={portal}
          roleCode={authorizedGrant.role_code}
          departmentId={authorizedGrant.department_id}
          language={language}
          grants={grants}
          effectivePermissions={user.effective_permissions ?? []}
          onNavigatePath={navigate}
          initialResource={new URLSearchParams(location.search).get("resource") ?? undefined}
        />
      ) : isModuleDirectory ? (
        <ModuleDirectory portal={portal} effectivePermissions={user.effective_permissions ?? []} />
      ) : portal.slug === "administration" ? (
        <AdministrationWorkspace
          portal={portal}
          activeTab={safeActiveTab}
          language={language}
          onNavigateTab={setActiveTab}
        />
      ) : portal.slug === "management" ? (
        <ManagementWorkspace
          portal={portal}
          activeTab={safeActiveTab}
        />
      ) : portal.slug === "billing" && new URLSearchParams(location.search).get("prescription") ? (
        <PharmacyBillingHandoff prescriptionId={new URLSearchParams(location.search).get("prescription") ?? ""} />
      ) : portal.slug === "billing" ? (
        <BillingWorkspace
          portal={portal}
          activeTab={safeActiveTab}
          language={language}
          onNavigateTab={setActiveTab}
        />
      ) : portal.slug === "finance" ? (
        safeActiveTab === "Accounting" ? (
          <FinanceJournalPanel permissions={user.effective_permissions ?? []} />
        ) : (
          <FinanceWorkspace
            portal={portal}
            activeTab={safeActiveTab}
            language={language}
            onNavigateTab={setActiveTab}
          />
        )
      ) : portal.slug === "reception" && patientProfileId ? (
        <PatientDirectoryPanel
          language={language}
          externalPatientId={patientProfileId}
          profileOnly
          onCloseProfile={() => navigate("/portal/reception")}
        />
      ) : portal.slug === "reception" && safeActiveTab === "Emergency Intake" ? (
        <ReceptionEmergencyHandoff
          onRegisterPatient={() => handleSelectTab("Patients")}
          view="intake"
          storageKey={`nextcare:reception-emergency-visit:${authorizedGrant.grant_id}`}
        />
      ) : portal.slug === "reception" && safeActiveTab === "Emergency Status" ? (
        <ReceptionEmergencyHandoff
          view="status"
          storageKey={`nextcare:reception-emergency-visit:${authorizedGrant.grant_id}`}
        />
      ) : portal.slug === "reception" && safeActiveTab === "Overview" ? (
        <ReceptionOverviewPanel
          portal={portal}
          language={language}
          onNavigateTab={handleSelectTab}
        />
      ) : portal.slug === "pharmacy" && safeActiveTab === "Overview" ? (
        <PharmacyOverviewPanel
          portal={portal}
          language={language}
          onNavigateTab={setActiveTab}
        />
      ) : portal.slug === "doctor" && safeActiveTab === "Emergency Cases" ? (
        <DoctorEmergencyCasesPanel
          language={dashboardLanguage}
          initialVisitId={new URLSearchParams(location.search).get("visit_id")}
        />
      ) : portal.slug === "doctor" &&
        (safeActiveTab === "Overview" ||
          safeActiveTab === "Consultations" ||
          safeActiveTab === "Patients") ? (
        <DoctorWorkspace
          language={language}
          defaultMode={safeActiveTab === "Overview" ? "worklist" : "all"}
          portal={portal}
          onOpenOrders={() => setActiveTab("Orders")}
          consultationId={encounterId}
          onOpenConsultation={(id) => navigate(`/portal/doctor/consultation/${id}`)}
        />
      ) : portal.slug === "blood-bank" && safeActiveTab === "Overview" ? (
        <BloodBankOverview language={dashboardLanguage} onNavigateTab={setActiveTab} />
      ) : portal.slug === "blood-bank" && safeActiveTab === "Units" ? (
        <div className="space-y-4"><BloodBankUnits language={dashboardLanguage} /><BloodBankWorkflowDependencies language={dashboardLanguage} /></div>
      ) : portal.slug === "blood-bank" ? (
        <div className="space-y-4"><BloodRequests language={dashboardLanguage} /><BloodBankWorkflowDependencies language={dashboardLanguage} /></div>
      ) : portal.slug === "nursing" ? (
        <NursingWorkspace
          portal={portal}
          activeTab={safeActiveTab}
          language={language}
          roleCode={authorizedGrant.role_code}
          onNavigateTab={setActiveTab}
        />
      ) : portal.slug === "hrms" && safeActiveTab === "Attendance" ? (
        <AttendanceWorkspace
          roleCode={authorizedGrant.role_code}
          language={language}
        />
      ) : portal.slug === "hrms" ? (
        <HrWorkspace
          portal={portal}
          activeTab={safeActiveTab}
          language={language}
          onNavigateTab={setActiveTab}
        />
      ) : portal.slug === "laboratory" ? (
        <DiagnosticsWorkspace
          activeTab={safeActiveTab}
          roleCode={authorizedGrant.role_code}
          language={language}
        />
      ) : portal.slug === "medical-records" ? (
        <MockWorkspace portal={portal} activeTab={safeActiveTab} />
      ) : portal.slug === "quality" ? (
        <MockWorkspace portal={portal} activeTab={safeActiveTab} />
      ) : portal.slug === "emergency" ? (
        <ModuleDashboard
          module={MODULE_BY_CODE.get("ER")!}
          portal={portal}
          roleCode={authorizedGrant.role_code}
          departmentId={authorizedGrant.department_id}
          language={language}
          grants={grants}
          effectivePermissions={effectivePermissions}
          onNavigatePath={navigate}
        />
      ) : portal.slug === "ipd" ? (
        <MockWorkspace portal={portal} activeTab={safeActiveTab} />
      ) : portal.slug === "icu" ? (
        <IcuWorkspace />
      ) : portal.slug === "operation-theatre" ? (
        <MockWorkspace portal={portal} activeTab={safeActiveTab} />
      ) : portal.slug === "maternity" ? (
        <MockWorkspace portal={portal} activeTab={safeActiveTab} />
      ) : portal.slug === "facilities" && safeActiveTab === "Assets" ? (
        <AssetWorkspace portal={portal} />
      ) : portal.slug === "facilities" && safeActiveTab === "Cleaning" ? (
        <HousekeepingWorkspace portal={portal} />
      ) : portal.slug === "facilities" && safeActiveTab === "Dietary" ? (
        <DietaryWorkspace portal={portal} />
      ) : portal.slug === "facilities" && safeActiveTab === "CSSD" ? (
        <CssdWorkspace portal={portal} />
      ) : portal.slug === "facilities" && safeActiveTab === "Ambulance" ? (
        <AmbulanceWorkspace portal={portal} />
      ) : portal.slug === "facilities" ? (
        <MockWorkspace portal={portal} activeTab={safeActiveTab} />
      ) : portal.slug === "radiology" ? (
        <RadiologyWorkspace activeTab={safeActiveTab} />
      ) : portal.slug === "insurance" ? (
        <InsuranceWorkspace activeTab={safeActiveTab} language={dashboardLanguage} onNavigateTab={setActiveTab} />
      ) : portal.slug === "patient" ? (
        <PatientPortalWorkspace
          portal={portal}
          activeTab={safeActiveTab}
          language={dashboardLanguage}
          onNavigateTab={setActiveTab}
        />
      ) : portal.slug === "supply-chain" ? (
        <InventoryWorkspace activeTab={safeActiveTab} />
      ) : safeActiveTab === "Overview" ? (
        <div className="space-y-5">
          <section
            className="v4-hero flex items-center justify-between gap-6 overflow-hidden rounded-3xl p-7 text-white"
            style={{ "--nc-accent": portal.accent } as CSSProperties}
          >
            <div>
              <small className="text-xs font-semibold uppercase tracking-wider text-[#b7f2ee]">
                {getCoreText(language, "heroEyebrow")}
              </small>
              <h2 className="mt-2 text-2xl md:text-3xl font-bold">
                {getPortalDisplayName(portal.slug, portal.name, language)}
              </h2>
              <p className="mt-2 text-sm text-[#e1f6f6]">
                {getPortalDisplayTagline(portal.slug, portal.tagline, language)}
              </p>
            </div>
            <PortalArt portal={portal} />
          </section>

          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold">
                {!IMPLEMENTED_SPRINT1_SLUGS.has(portal.slug)
                  ? getCoreText(language, "deferredPreviewHeading")
                  : "Authorized workspace foundation ready"}
              </h3>
              <StatusBadge
                label={
                  portal.demoPriority === "P2"
                    ? "Preview only (P2)"
                    : getCoreText(language, "deferredPreviewBadge")
                }
                tone="warn"
              />
            </div>
            <p className="text-sm text-muted">
              {getCoreText(language, "deferredPreviewBody")}
            </p>
          </Card>
        </div>
      ) : portal.slug === "reception" && safeActiveTab === "Patients" ? (
        <div className="space-y-6">
          <PatientRegistrationForm
            language={language}
            onRegistered={() => setDirectoryRefreshKey((k) => k + 1)}
            onOpenPatient={(patientId) => navigate(`/portal/reception/patients/${patientId}`)}
          />
          <PatientDirectoryPanel
            language={language}
            refreshTrigger={directoryRefreshKey}
            externalPatientId={selectedPatientId}
            onClearExternalPatient={() => setSelectedPatientId(null)}
            onOpenProfile={(patientId) => navigate(`/portal/reception/patients/${patientId}`)}
          />
        </div>
      ) : portal.slug === "reception" && safeActiveTab === "Appointments" ? (
        <AppointmentsWorkspace language={dashboardLanguage === "te" ? "te" : "en"} />
      ) : portal.slug === "reception" && safeActiveTab === "Queue" ? (
        <QueueWorkspace language={dashboardLanguage === "te" ? "te" : "en"} />
      ) : portal.slug === "doctor" && safeActiveTab === "Orders" ? (
        <DoctorPaperPrescriptionPanel language={language} />
      ) : portal.slug === "pharmacy" && safeActiveTab === "Stock" ? (
        <PharmacyQueue
          language={language}
          onOpenPrescriptions={() => setActiveTab("Prescriptions")}
        />
      ) : portal.slug === "pharmacy" && safeActiveTab === "Prescriptions" ? (
        <PrescriptionPanel
          language={language}
          roleCode={authorizedGrant.role_code}
          readOnly
        />
      ) : (
        <Card className="space-y-2">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold">
              {getTabDisplayLabel(safeActiveTab, language)}
            </h2>
            <StatusBadge
              label={
                portal.demoPriority === "P2"
                  ? "Preview only"
                  : getCoreText(language, "deferredPreviewBadge")
              }
              tone="warn"
            />
          </div>
          <p className="text-sm text-muted">
            <strong>{getPortalDisplayName(portal.slug, portal.name, language)}</strong> —{" "}
            {getCoreText(language, "tabPreviewBody")}
          </p>
        </Card>
      )}
    </AppShell>
  );
}
