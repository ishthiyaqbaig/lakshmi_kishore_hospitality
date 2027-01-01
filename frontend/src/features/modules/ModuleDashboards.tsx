import { useState, type ReactNode } from "react";
import { Navigate, useNavigate } from "react-router-dom";

import { AppointmentsWorkspace } from "@/features/appointments/AppointmentsWorkspace";
import { PublicCare } from "@/app/PublicCare";
import { AmbulanceWorkspace } from "@/features/ambulance/AmbulanceWorkspace";
import { AdministrationWorkspace } from "@/features/administration/AdministrationWorkspace";
import { SystemOperationsPanel } from "@/features/administration/SystemOperationsPanel";
import { AssetWorkspace } from "@/features/assets/AssetWorkspace";
import { AttendanceWorkspace } from "@/features/attendance/AttendanceWorkspace";
import { BillingWorkspace } from "@/features/billing/BillingWorkspace";
import { BloodRequests } from "@/features/blood-bank/BloodRequests";
import { CssdWorkspace } from "@/features/cssd/CssdWorkspace";
import { DiagnosticsWorkspace } from "@/features/diagnostics/DiagnosticsWorkspace";
import { DietaryWorkspace } from "@/features/dietary/DietaryWorkspace";
import { HousekeepingWorkspace } from "@/features/housekeeping/HousekeepingWorkspace";
import { HrWorkspace } from "@/features/hr/HrWorkspace";
import type { WorkspaceGrantSummary } from "@/features/iam/authContextHelpers";
import type { V4PortalMeta } from "@/features/iam/portals";
import { PatientPortalWorkspace } from "@/features/patients/PatientPortalWorkspace";
import { PatientDirectoryPanel } from "@/features/patients/PatientDirectoryPanel";
import { PatientRegistrationForm } from "@/features/patients/PatientRegistrationForm";
import type { PatientRegistrationResult, PreferredLanguage } from "@/features/patients/types";
import { FinanceWorkspace } from "@/features/payments/FinanceWorkspace";
import { FinanceJournalPanel } from "@/features/payments/FinanceJournalPanel";
import { PharmacyQueue, type PharmacySubView } from "@/features/pharmacy/PharmacyQueue";
import { PharmacyOverviewPanel } from "@/features/prescriptions/PharmacyOverviewPanel";
import { PrescriptionPanel } from "@/features/prescriptions/PrescriptionPanel";
import { DoctorWorkspace } from "@/features/opd/DoctorWorkspace";
import { QueueWorkspace } from "@/features/queue/QueueWorkspace";
import { NursingWorkspace } from "@/features/nursing/NursingWorkspace";
import { IcuWorkspace } from "@/features/icu/IcuWorkspace";
import { InsuranceWorkspace } from "@/features/insurance/InsuranceWorkspace";
import { ReportingDashboard } from "@/features/reporting/ReportingDashboard";
import { RadiologyWorkspace } from "@/features/radiology/RadiologyWorkspace";
import { PayrollWorkspace } from "@/features/payroll/PayrollWorkspace";
import { InventoryWorkspace } from "@/features/inventory/InventoryWorkspace";
import { TelemedicineWorkspace } from "@/features/telemedicine/TelemedicineWorkspace";
import { RuralAssistedTelemedicinePanel } from "@/features/telemedicine/RuralAssistedTelemedicinePanel";
import { Card } from "@/components/ui/card";
import {
  moduleRouteIsAuthorized,
  modulesForPortal,
  type FunctionalModule,
  type EffectivePermission,
} from "./moduleRegistry";
import { OperationalModuleWorkspace } from "./OperationalModuleWorkspace";

const INTEGRATION_LABELS = {
  api: "Connected feature workflow",
  partial: "Connected APIs with remaining workflow gaps",
  demo: "Isolated browser demo",
  public: "Public website workflow",
  "backend-only": "Backend-only module",
} as const;

export function ModuleDirectory({
  portal,
  effectivePermissions,
}: {
  portal: V4PortalMeta;
  effectivePermissions: readonly EffectivePermission[];
}) {
  const navigate = useNavigate();
  const modules = modulesForPortal(portal.slug);
  return (
    <div className="space-y-5">
      <Card className="space-y-2">
        <h2 className="text-lg font-semibold">Functional modules</h2>
        <p className="text-sm text-muted">
          Open the module workspaces available through this signed-in portal
          grant. API screens keep their backend authorization checks.
        </p>
      </Card>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {modules.map((module) => {
          const allowed = moduleRouteIsAuthorized(module.code, portal.slug, [portal.slug], effectivePermissions);
          const integrationLabel = INTEGRATION_LABELS[module.integration];
          return (
            <Card className="flex h-full flex-col gap-3" key={module.code}>
              <div className="flex items-start justify-between gap-3">
                <span className="rounded-lg bg-primary/10 px-2 py-1 text-xs font-bold text-primary">
                  {module.code}
                </span>
                <span
                  className={`rounded-full px-2.5 py-1 text-[11px] font-semibold ${module.integration === "demo" ? "bg-amber-100 text-amber-900" : module.integration === "partial" ? "bg-blue-100 text-blue-900" : "bg-emerald-100 text-emerald-900"}`}
                >
                  {integrationLabel}
                </span>
              </div>
              <div>
                <h3 className="font-semibold text-ink">{module.name}</h3>
                <p className="mt-1 text-sm text-muted">{module.description}</p>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {module.screens.map((screen) => (
                  <span
                    className="rounded-full border border-line px-2 py-1 text-xs text-muted"
                    key={screen}
                  >
                    {screen}
                  </span>
                ))}
              </div>
              <p className="mt-auto text-xs text-muted">{module.sourceNote}</p>
              <button
                className="rounded-xl border border-line px-3 py-2 text-sm font-semibold text-ink disabled:cursor-not-allowed disabled:opacity-50"
                disabled={!allowed}
                type="button"
                onClick={() =>
                  navigate(`/portal/${portal.slug}/modules/${module.code}`)
                }
              >
                {allowed ? "Open workspace" : "Permission restricted"}
              </button>
            </Card>
          );
        })}
      </div>
      {modules.length === 0 && (
        <Card>
          <p className="text-sm text-muted">
            No functional modules are registered for this workspace.
          </p>
        </Card>
      )}
    </div>
  );
}

export function ModuleDashboard({
  module,
  portal,
  roleCode,
  language,
  grants,
  effectivePermissions,
  onNavigatePath,
  currentUserId,
}: {
  currentUserId?: string;
  module: FunctionalModule;
  portal: V4PortalMeta;
  roleCode: string;
  departmentId?: string | null;
  language: PreferredLanguage;
  grants: WorkspaceGrantSummary[];
  effectivePermissions: readonly EffectivePermission[];
  onNavigatePath: (path: string) => void;
}) {
  const [patientRevision, setPatientRevision] = useState(0);
  const [selectedPatient, setSelectedPatient] = useState<string | null>(null);
  const [phmView, setPhmView] = useState<PharmacySubView>("dispense");
  const [phmNavNonce, setPhmNavNonce] = useState(0);
  const [registeredForTel, setRegisteredForTel] = useState<PatientRegistrationResult | null>(null);
  const searchParams =
    typeof window !== "undefined"
      ? new URLSearchParams(window.location.search)
      : new URLSearchParams();
  const returnToTelemedicine = searchParams.get("returnTo") === "telemedicine";
  const telPatientId = searchParams.get("patient_id") ?? "";
  if (!moduleRouteIsAuthorized(module.code, portal.slug, [portal.slug], effectivePermissions)) {
    return (
      <Card className="space-y-2">
        <h2 className="font-semibold">Module access restricted</h2>
        <p className="text-sm text-muted">This workspace grant does not include an effective view permission for this module.</p>
      </Card>
    );
  }
  let content: ReactNode;
  switch (module.code) {
    case "ICU":
      content = <IcuWorkspace />;
      break;
    case "INS":
      content = (
        <InsuranceWorkspace
          activeTab="Claims"
          language={language}
          onNavigateTab={() => undefined}
        />
      );
      break;
    case "ADM":
      content = (
        <AdministrationWorkspace
          portal={portal}
          activeTab="Configuration"
          language={language}
        />
      );
      break;
    case "IAM":
      content = (
        <AdministrationWorkspace
          portal={portal}
          activeTab="Accounts"
          language={language}
        />
      );
      break;
    case "PAT":
      content = (
        <div className="space-y-5">
          {returnToTelemedicine && portal.slug === "reception" && (
            <Card className="flex flex-wrap items-center justify-between gap-3 border-primary/40 bg-primary/10">
              <div className="text-sm text-ink">
                {registeredForTel
                  ? `Patient ${registeredForTel.full_name} (${registeredForTel.uhid}) registered. Return to Reception Telemedicine to select consent and book.`
                  : "Register the walk-in patient below, then continue the Reception Telemedicine booking workflow."}
              </div>
              <div className="flex flex-wrap gap-2">
                {registeredForTel && (
                  <button
                    type="button"
                    className="rounded-lg bg-primary px-3 py-1.5 text-sm font-semibold text-primary-foreground hover:opacity-90"
                    onClick={() =>
                      onNavigatePath(
                        `/portal/reception/modules/TEL?patient_id=${encodeURIComponent(registeredForTel.id)}`,
                      )
                    }
                  >
                    Continue Telemedicine for {registeredForTel.uhid}
                  </button>
                )}
                <button
                  type="button"
                  className="rounded-lg border border-line bg-surface px-3 py-1.5 text-sm font-medium text-ink"
                  onClick={() => onNavigatePath("/portal/reception/modules/TEL")}
                >
                  Return to Telemedicine
                </button>
              </div>
            </Card>
          )}
          <PatientRegistrationForm
            language={language}
            onRegistered={(patient) => {
              setPatientRevision((value) => value + 1);
              if (returnToTelemedicine) setRegisteredForTel(patient);
            }}
            onOpenPatient={setSelectedPatient}
          />
          <PatientDirectoryPanel
            language={language}
            refreshTrigger={patientRevision}
            externalPatientId={selectedPatient}
            onClearExternalPatient={() => setSelectedPatient(null)}
            canRequestPortalEnrollment={
              portal.slug === "reception" && roleCode === "R-05" &&
              effectivePermissions.some((permission) =>
                permission.module_code === "FR-PAT" && permission.resource_code === "patient" && permission.action === "update"
              )
            }
            canProvisionPortalAccount={
              portal.slug === "reception" && roleCode === "R-05" &&
              effectivePermissions.some((permission) =>
                permission.module_code === "FR-IAM" && permission.resource_code === "patient_portal_account" && permission.action === "create"
              )
            }
          />
        </div>
      );
      break;
    case "APT":
      content = <AppointmentsWorkspace language={language} />;
      break;
    case "QUE":
      content = <QueueWorkspace language={language} />;
      break;
    case "OPD":
    case "EMR":
      content = (
        <DoctorWorkspace
          language={language}
          defaultMode="worklist"
          portal={portal}
        />
      );
      break;
    case "RX":
      content = <PrescriptionPanel language={language} roleCode={roleCode} />;
      break;
    case "NUR":
      content = (
        <NursingWorkspace
          portal={portal}
          activeTab="Care tasks"
          language={language}
          roleCode={roleCode}
        />
      );
      break;
    case "LAB":
      content = (
        <DiagnosticsWorkspace
          activeTab="Samples"
          roleCode={roleCode}
          language={language}
        />
      );
      break;
    case "RAD":
      content = <RadiologyWorkspace activeTab="Reports" />;
      break;
    case "PHM":
      content = (
        <div className="space-y-4">
          <PharmacyOverviewPanel
            portal={portal}
            language={language}
            onNavigateTab={(tab) => {
              if (tab === "Prescriptions") {
                onNavigatePath(`/portal/${portal.slug}/modules/RX`);
              } else if (tab === "Stock") {
                setPhmView("dispense");
                setPhmNavNonce((n) => n + 1);
              }
            }}
          />
          <PharmacyQueue
            language={language}
            initialView={phmView}
            navigationNonce={phmNavNonce}
            onOpenPrescriptions={() =>
              onNavigatePath(`/portal/${portal.slug}/modules/RX`)
            }
          />
        </div>
      );
      break;
    case "BBK":
      content = (
        <div className="space-y-4">
          <BloodRequests language={language} />
          <p className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
            Unit inventory remains unavailable until screening, quarantine and
            release policies are approved and implemented.
          </p>
        </div>
      );
      break;
    case "BIL":
      content = (
        <BillingWorkspace
          portal={portal}
          activeTab="Invoices"
          language={language}
        />
      );
      break;
    case "PAY":
      content = (
        <BillingWorkspace
          portal={portal}
          activeTab="Payments"
          language={language}
        />
      );
      break;
    case "FIN":
      content = (
        <div className="space-y-4">
          <FinanceWorkspace
            portal={portal}
            activeTab="Reports"
            language={language}
          />
          <FinanceJournalPanel permissions={effectivePermissions} />
        </div>
      );
      break;
    case "HR":
      content = (
        <HrWorkspace
          portal={portal}
          activeTab="Employees"
          onNavigateTab={() => {}}
        />
      );
      break;
    case "ATT":
      content = <AttendanceWorkspace roleCode={roleCode} language={language} />;
      break;
    case "PRL":
      content = <PayrollWorkspace portal={portal} />;
      break;
    case "AST":
      content = <AssetWorkspace portal={portal} />;
      break;
    case "HSK":
      content = (
        <div className="space-y-4">
          <HousekeepingWorkspace portal={portal} />
          <p className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
            The connected backend covers housekeeping. Laundry workflows have no
            API contract and are not represented with live data.
          </p>
        </div>
      );
      break;
    case "DIE":
      content = <DietaryWorkspace portal={portal} />;
      break;
    case "CSSD":
      content = <CssdWorkspace portal={portal} />;
      break;
    case "AMB":
      content = <AmbulanceWorkspace portal={portal} />;
      break;
    case "POR":
      content = (
        <PatientPortalWorkspace
          portal={portal}
          activeTab="Overview"
          language={language}
        />
      );
      break;
    case "RPT":
      content = <ReportingDashboard language={language} />;
      break;
    case "COM":
      content = <Navigate to="/portal/administration?tab=Communications" replace />;
      break;
    case "SYS":
      content = (
        <div className="space-y-5">
          <AdministrationWorkspace
            portal={portal}
            activeTab="Audit"
            language={language}
          />
          <SystemOperationsPanel />
        </div>
      );
      break;
    case "WEB":
      content = <PublicCare />;
      break;
    case "TEL": {
      const isAuthorizedDoctorTel =
        portal.slug === "doctor" &&
        roleCode === "R-03" &&
        moduleRouteIsAuthorized("TEL", portal.slug, [portal.slug], effectivePermissions);
      const isAuthorizedReceptionTel =
        portal.slug === "reception" &&
        roleCode === "R-05" &&
        moduleRouteIsAuthorized("TEL", portal.slug, [portal.slug], effectivePermissions);
      content =
        isAuthorizedDoctorTel || isAuthorizedReceptionTel ? (
          <TelemedicineWorkspace
            roleCode={roleCode}
            language={language}
            effectivePermissions={effectivePermissions}
            initialPatientId={isAuthorizedReceptionTel ? telPatientId : ""}
            onRegisterPatient={
              isAuthorizedReceptionTel
                ? (query) =>
                    onNavigatePath(
                      `/portal/reception/modules/PAT?returnTo=telemedicine${query ? `&search=${encodeURIComponent(query)}` : ""}`,
                    )
                : undefined
            }
          />
        ) : (
          <Card>
            <p>
              {portal.slug === "reception"
                ? "Reception Telemedicine access is restricted."
                : "Doctor Telemedicine access is restricted."}
            </p>
          </Card>
        );
      break;
    }
    case "RUR":
      content = (
        <div className="space-y-5">
          <OperationalModuleWorkspace
            moduleCode="RUR"
            effectivePermissions={effectivePermissions}
          />
          <RuralAssistedTelemedicinePanel effectivePermissions={effectivePermissions} />
        </div>
      );
      break;
    case "INV":
      content = <InventoryWorkspace
        activeTab={searchParams.get("inventory_view") ? "Stock" : "Overview"}
        section={searchParams.get("inventory_view")}
        permissions={effectivePermissions}
        currentUserId={currentUserId}
        onNavigateSection={section => {
          const params = new URLSearchParams();
          if (section !== "Overview") params.set("inventory_view", section);
          onNavigatePath(`/portal/${portal.slug}/modules/INV${params.size ? `?${params}` : ""}`);
        }}
      />;
      break;
    case "ER":
    case "IPD":
    case "BED":
    case "OT":
    case "MAT":
    case "GOV":
    case "PRO":
    case "MRD":
    case "QLT":
      content = (
        <OperationalModuleWorkspace
          moduleCode={module.code as "ER" | "IPD" | "BED" | "OT" | "MAT" | "GOV" | "PRO" | "TEL" | "RUR" | "MRD" | "QLT"}
          effectivePermissions={effectivePermissions}
        />
      );
      break;
    default:
      content = (
        <Card>
          <p>No dashboard component is registered for {module.code}.</p>
        </Card>
      );
  }

  if (module.code === "TEL") {
    return <div className="space-y-4">{content}</div>;
  }

  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-semibold">{module.name}</h2>
          <p className="mt-1 text-sm text-muted">{module.description}</p>
        </div>
        <span className="rounded-full bg-emerald-100 px-3 py-1 text-xs font-semibold text-emerald-900">
          {INTEGRATION_LABELS[module.integration]}
        </span>
        <p className="w-full text-xs text-muted">{module.sourceNote}</p>
      </Card>
      {content}
      {grants.length > 1 && (
        <p className="text-xs text-muted">
          The active workspace grant determines the department context. Switch
          workspaces in the navigation to open other assigned modules.
        </p>
      )}
    </div>
  );
}
