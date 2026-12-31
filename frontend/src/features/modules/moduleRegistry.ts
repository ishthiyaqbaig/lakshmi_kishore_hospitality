export type ModuleIntegration = "api" | "partial" | "demo" | "public" | "backend-only";

export interface FunctionalModule {
  code: string;
  name: string;
  description: string;
  portalSlug: string;
  allowedPortalSlugs?: readonly string[];
  screens: readonly string[];
  integration: ModuleIntegration;
  sourceNote: string;
}

export interface EffectivePermission {
  module_code: string;
  resource_code: string;
  action: string;
  scope_type: string;
}

const MODULE_PERMISSION_CODES: Readonly<Record<string, string>> = {
  PAT: "FR-PAT",
  APT: "FR-APT",
  QUE: "FR-QUE",
  OPD: "FR-OPD",
  EMR: "FR-EMR",
  RX: "FR-RX",
  PHM: "FR-PHM",
  POR: "FR-POR",
};

export function modulePermissionCode(code: string): string {
  return MODULE_PERMISSION_CODES[code.toUpperCase()] ?? `FR-${code.toUpperCase()}`;
}

export function hasEffectiveModulePermission(
  code: string,
  permissions: readonly EffectivePermission[],
): boolean {
  const permissionCode = modulePermissionCode(code);
  return permissions.some(
    (permission) => permission.module_code === permissionCode && permission.action === "view",
  );
}

// This register separates frontend connectivity from backend availability.
// "demo" means the frontend route is still a local synthetic preview; it does
// not mean the consolidated backend lacks the module/API.
export const FUNCTIONAL_MODULES: readonly FunctionalModule[] = [
  {
    code: "ADM",
    name: "Hospital Administration",
    description: "Hospital settings and department directory",
    portalSlug: "administration",
    screens: ["Hospital settings", "Department directory"],
    integration: "api",
    sourceNote: "Administration API",
  },
  {
    code: "IAM",
    name: "User Management & Access Control",
    description: "User accounts, roles and access review",
    portalSlug: "administration",
    screens: ["User accounts", "Access review"],
    integration: "api",
    sourceNote:
      "IAM and administration APIs; effective grant-scoped module/action permissions are returned by /auth/me/",
  },
  {
    code: "PAT",
    name: "Patient Registration & Management",
    description: "Patient registration and authorized directory",
    portalSlug: "reception",
    screens: ["Patient directory", "Registration"],
    integration: "api",
    sourceNote: "Patient API",
  },
  {
    code: "APT",
    name: "Appointment Management",
    description: "Appointment calendar and booking requests",
    portalSlug: "reception",
    screens: ["Appointment calendar", "Booking requests"],
    integration: "api",
    sourceNote: "Appointments API",
  },
  {
    code: "QUE",
    name: "Queue & Token Management",
    description: "Token board and waiting queue",
    portalSlug: "reception",
    screens: ["Token board", "Waiting queue"],
    integration: "api",
    sourceNote: "Queue API",
  },
  {
    code: "OPD",
    name: "Outpatient Department Management",
    description: "Consultation queue and visit workflows",
    portalSlug: "doctor",
    screens: ["Consultation queue", "Visit notes"],
    integration: "api",
    sourceNote: "OPD API",
  },
  {
    code: "EMR",
    name: "Electronic Medical Records",
    description: "Encounter history and clinical records",
    portalSlug: "doctor",
    screens: ["Clinical timeline", "Allergies"],
    integration: "api",
    sourceNote: "EMR API; record access remains encounter and role scoped",
  },
  {
    code: "RX",
    name: "Prescription Management",
    description: "Medication orders and prescription review",
    portalSlug: "doctor",
    screens: ["Prescription review", "Medication orders"],
    integration: "api",
    sourceNote: "Prescription API",
  },
  {
    code: "ER",
    name: "Emergency & Casualty Management",
    description: "Emergency triage and census",
    portalSlug: "emergency",
    screens: ["Triage board", "Emergency census"],
    integration: "partial",
    sourceNote: "Emergency visits read and register through scoped APIs; triage is now a confirmed permission-gated API action with an idempotency key; assessment, orders, disposition and reconciliation remain",
  },
  {
    code: "IPD",
    name: "Inpatient Department Management",
    description: "Admissions and discharge readiness",
    portalSlug: "ipd",
    screens: ["Admission board", "Discharge readiness"],
    integration: "partial",
    sourceNote: "Admissions read and accept create requests through scoped APIs; authorized users can initiate discharge or finalize a server-validated summary with bed release; team, orders, progress notes and transfer lifecycles remain",
  },
  {
    code: "BED",
    name: "Ward & Bed Management",
    description: "Ward bed map and transfer requests",
    portalSlug: "ipd",
    screens: ["Bed map", "Transfer requests"],
    integration: "partial",
    sourceNote: "Bed occupancy and records read from scoped APIs with bed configuration; permission-gated cleaning, isolation, and maintenance transitions now use the API version and idempotency checks; reservations, allocation, transfer, and release remain",
  },
  {
    code: "NUR",
    name: "Nursing Management",
    description: "Medication schedule and shift handover",
    portalSlug: "nursing",
    screens: ["Medication schedule", "Shift handover"],
    integration: "api",
    sourceNote: "Nursing API",
  },
  {
    code: "ICU",
    name: "Intensive Care Unit Management",
    description: "Critical observations and ICU census",
    portalSlug: "icu",
    screens: ["Critical observations", "ICU census"],
    integration: "partial",
    sourceNote: "ICU stays, occupancy, flowsheets, and nursing synchronization use live APIs; other workflows remain incomplete",
  },
  {
    code: "OT",
    name: "Operation Theatre Management",
    description: "Surgery schedule and safety checklist",
    portalSlug: "operation-theatre",
    screens: ["Surgery schedule", "Safety checklist"],
    integration: "partial",
    sourceNote: "Surgery schedules and theatre rooms use scoped APIs; guarded consent/pre-op/CSSD/WHO gates, anaesthesia and finalized EMR/IPD operative-note handoff are connected; procedure completion moves to PACU and linked service charges can flow to billing; PACU monitoring and ward/day-care disposition are connected; automated ICU handoff and remaining linked workflows are incomplete",
  },
  {
    code: "MAT",
    name: "Maternity & Newborn Management",
    description: "Maternal census and newborn register",
    portalSlug: "maternity",
    screens: ["Maternal census", "Newborn register"],
    integration: "partial",
    sourceNote: "Maternity episodes read from scoped APIs with episode creation and permission-gated labour/delivery outcome recording; antenatal, newborn, postnatal and discharge workflows remain; blood issue remains policy-gated",
  },
  {
    code: "LAB",
    name: "Laboratory Information System",
    description: "Sample tracking and verified results",
    portalSlug: "laboratory",
    screens: ["Sample tracking", "Result approval"],
    integration: "api",
    sourceNote: "Laboratory/diagnostics API",
  },
  {
    code: "RAD",
    name: "Radiology Management",
    description: "Imaging worklist and report review",
    portalSlug: "radiology",
    screens: ["Imaging worklist", "Report review"],
    integration: "api",
    sourceNote: "Radiology and EMR report APIs",
  },
  {
    code: "PHM",
    name: "Pharmacy Management",
    description: "Dispensing queue and batch expiry",
    portalSlug: "pharmacy",
    screens: ["Dispensing queue", "Batch expiry"],
    integration: "partial",
    sourceNote:
      "Finalized prescriptions, FEFO dispense, persisted issue history, and billing handoff use live APIs; returns and full downstream workflow verification remain",
  },
  {
    code: "BBK",
    name: "Blood Bank Management",
    description: "Blood requests and unit inventory",
    portalSlug: "blood-bank",
    screens: ["Blood requests", "Unit inventory"],
    integration: "partial",
    sourceNote: "Blood request API; unit management awaits approved policies",
  },
  {
    code: "BIL",
    name: "Billing & Invoicing",
    description: "Invoice register and charge review",
    portalSlug: "billing",
    screens: ["Invoice register", "Charge review"],
    integration: "api",
    sourceNote: "Billing API",
  },
  {
    code: "PAY",
    name: "Payments & Refunds",
    description: "Payment register and refund review",
    portalSlug: "billing",
    screens: ["Payment register", "Refund review"],
    integration: "api",
    sourceNote: "Payments API",
  },
  {
    code: "INS",
    name: "Insurance & TPA Management",
    description: "Claims worklist and third-party review",
    portalSlug: "insurance",
    screens: ["Claims worklist", "TPA review"],
    integration: "partial",
    sourceNote: "Claims and pre-authorizations read from canonical insurance APIs; payer connection and write-workflow UI remain incomplete",
  },
  {
    code: "GOV",
    name: "Government Healthcare Schemes",
    description: "Scheme eligibility and authorization tracking",
    portalSlug: "insurance",
    screens: ["Scheme eligibility", "Authorization"],
    integration: "partial",
    sourceNote: "Scheme, beneficiary, authorization and claim records read from canonical APIs; unverified beneficiary capture, authorization submission and permission-gated local authorization decisions are connected; eligibility verification and external scheme/settlement responses are not fabricated",
  },
  {
    code: "FIN",
    name: "Finance & Accounting",
    description: "Journal register and reconciliation",
    portalSlug: "finance",
    screens: ["Journal register", "Reconciliation"],
    integration: "partial",
    sourceNote:
      "Collections and refunds are connected; journal, settlement-mapping and reconciliation screens are not connected",
  },
  {
    code: "HR",
    name: "Human Resource Management",
    description: "Employee directory and onboarding",
    portalSlug: "hrms",
    screens: ["Employee directory", "Onboarding"],
    integration: "api",
    sourceNote: "HR API",
  },
  {
    code: "ATT",
    name: "Attendance & Shift Management",
    description: "Shift roster and attendance",
    portalSlug: "hrms",
    screens: ["Shift roster", "Attendance"],
    integration: "api",
    sourceNote: "Attendance API",
  },
  {
    code: "PRL",
    name: "Payroll Management",
    description: "Payroll review and pay statements",
    portalSlug: "hrms",
    screens: ["Payroll review", "Pay statements"],
    integration: "api",
    sourceNote: "Payroll API",
  },
  {
    code: "PRO",
    name: "Procurement Management",
    description: "Purchase orders and receiving",
    portalSlug: "supply-chain",
    screens: ["Purchase orders", "Receiving"],
    integration: "partial",
    sourceNote: "Supplier, requisition, purchase-order and goods-receipt records read from canonical APIs; requisition creation/submission/approval and PO submission/approval are connected; RFQ/receipt/AP handoffs remain",
  },
  {
    code: "INV",
    name: "Inventory Management",
    description: "Stock register and reorder queue",
    portalSlug: "supply-chain",
    screens: ["Stock register", "Reorder queue"],
    integration: "partial",
    sourceNote: "Items, batches, requests and stock movements read from canonical APIs; issue requests can be issued through the permission-gated, idempotent stock movement API or rejected with a recorded reason; transfer, return and adjustment actions remain",
  },
  {
    code: "AST",
    name: "Asset & Equipment Management",
    description: "Equipment register and maintenance",
    portalSlug: "facilities",
    screens: ["Equipment register", "Maintenance"],
    integration: "api",
    sourceNote: "Assets API",
  },
  {
    code: "HSK",
    name: "Housekeeping & Laundry",
    description: "Cleaning board and laundry",
    portalSlug: "facilities",
    screens: ["Cleaning board", "Laundry"],
    integration: "partial",
    sourceNote:
      "Housekeeping, linen and laundry batch APIs exist; full laundry UI lifecycle remains to be connected",
  },
  {
    code: "DIE",
    name: "Dietary & Kitchen Management",
    description: "Meal requests and diet orders",
    portalSlug: "facilities",
    screens: ["Meal requests", "Diet orders"],
    integration: "api",
    sourceNote: "Dietary API",
  },
  {
    code: "CSSD",
    name: "Central Sterile Services Department",
    description: "Sterilization batches and issue register",
    portalSlug: "facilities",
    screens: ["Sterilization batches", "Issue register"],
    integration: "api",
    sourceNote: "CSSD API",
  },
  {
    code: "AMB",
    name: "Ambulance Management",
    description: "Dispatch and trip register",
    portalSlug: "facilities",
    screens: ["Ambulance dispatch", "Trip register"],
    integration: "api",
    sourceNote: "Ambulance API requires the Facilities workspace grant",
  },
  {
    code: "MOR",
    name: "Mortuary Management",
    description: "Mortuary register and release review",
    portalSlug: "facilities",
    screens: ["Mortuary register", "Release review"],
    integration: "backend-only",
    sourceNote: "Backend-only scope; no authenticated frontend workspace is exposed",
  },
  {
    code: "POR",
    name: "Patient Portal",
    description: "Appointments, reports and bills for the signed-in patient",
    portalSlug: "patient",
    screens: ["My appointments", "My reports", "My bills"],
    integration: "api",
    sourceNote: "Patient portal API",
  },
  {
    code: "TEL",
    name: "Telemedicine Management",
    description: "Teleconsultation schedule and visit requests",
    portalSlug: "doctor",
    allowedPortalSlugs: ["doctor", "reception"],
    screens: ["Teleconsultation schedule", "Visit requests"],
    integration: "partial",
    sourceNote: "Availability, consent, booking, session and history use canonical APIs with consent capture, booking requests and permission-gated booking approval; provider session remains fail-closed and is not simulated",
  },
  {
    code: "COM",
    name: "Communication & Notifications",
    description: "Notification templates and delivery log",
    portalSlug: "administration",
    screens: ["Overview", "Inbox", "Templates", "Announcements", "Deliveries", "Preferences", "Providers"],
    integration: "api",
    sourceNote: "Canonical notification and communication APIs",
  },
  {
    code: "RUR",
    name: "Rural Healthcare & Accessibility",
    description: "Assisted registration and outreach requests",
    portalSlug: "reception",
    screens: ["Assisted registration", "Outreach requests"],
    integration: "partial",
    sourceNote: "Camp, referral and concession records read from canonical APIs with camp scheduling; assisted registration, enrollment, dispatch and offline reconciliation remain",
  },
  {
    code: "MRD",
    name: "Medical Records Department",
    description: "Record requests and disclosure review",
    portalSlug: "medical-records",
    screens: ["Record requests", "Disclosure review"],
    integration: "partial",
    sourceNote:
      "Record index, disclosure requests and access audit read from canonical APIs; request decisions and release use permission-gated API actions with explicit identity and authority checks; document upload and browser-verified disclosure persistence remain incomplete",
  },
  {
    code: "QLT",
    name: "Quality & Incident Management",
    description: "Incident register and corrective actions",
    portalSlug: "quality",
    screens: ["Incident register", "Corrective actions"],
    integration: "partial",
    sourceNote: "Incidents, grievances, infection control, CAPA and indicators read from canonical APIs with incident reporting; incident assignment, investigation and closure now call permission-gated endpoints; corrective-action and broader case workflows remain",
  },
  {
    code: "RPT",
    name: "Management Dashboards & Reports",
    description: "KPI dashboard and report filters",
    portalSlug: "management",
    screens: ["KPI dashboard", "Report filters"],
    integration: "partial",
    sourceNote: "Role-scoped aggregate dashboard reads live reporting APIs; report filters, exports and department-level workflow remain incomplete",
  },
  {
    code: "WEB",
    name: "Hospital Website",
    description: "Public hospital information and contact",
    portalSlug: "public-website",
    screens: ["Hospital services", "Contact"],
    integration: "public",
    sourceNote:
      "Public website and doctor directory frontend; no website administration API",
  },
  {
    code: "SYS",
    name: "Administration, Audit & Backup",
    description: "Audit log and backup status",
    portalSlug: "administration",
    screens: ["Audit log", "Backup status"],
    integration: "partial",
    sourceNote: "Audit and backup APIs exist; backup status and operations are not connected to the frontend",
  },
];

export const MODULE_BY_CODE = new Map(
  FUNCTIONAL_MODULES.map((module) => [module.code, module]),
);
function moduleSupportsPortal(module: FunctionalModule, portalSlug: string): boolean {
  return module.portalSlug === portalSlug || Boolean(module.allowedPortalSlugs?.includes(portalSlug));
}

export const modulesForPortal = (portalSlug: string) =>
  FUNCTIONAL_MODULES.filter(
    (module) => module.code !== "COM" && moduleSupportsPortal(module, portalSlug) && module.integration !== "backend-only",
  );

export function moduleRouteIsAuthorized(
  code: string,
  workspaceSlug: string,
  grantedWorkspaceSlugs: readonly string[],
  effectivePermissions?: readonly EffectivePermission[],
): boolean {
  const module = MODULE_BY_CODE.get(code.toUpperCase());
  const authorized = Boolean(
    module &&
    module.integration !== "backend-only" &&
    moduleSupportsPortal(module, workspaceSlug) &&
    grantedWorkspaceSlugs.includes(workspaceSlug),
  );
  if (!authorized) return false;
  return effectivePermissions === undefined || hasEffectiveModulePermission(code, effectivePermissions);
}
