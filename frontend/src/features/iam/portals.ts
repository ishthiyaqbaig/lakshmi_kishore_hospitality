export interface V4PortalMeta {
  index: number;
  slug: string;
  name: string;
  symbol: string;
  accent: string;
  tagline: string;
  tabs: string[];
  audience: "staff" | "patient" | "public";
  requiresGrant: boolean;
  demoPriority: "P0" | "P1" | "P2";
}

// Exact 24 V4 portal definitions matching docs/design/nextcare_v4.html
export const V4_PORTALS: V4PortalMeta[] = [
  { index: 0, slug: "administration", name: "Administration", symbol: "⚙", accent: "#102d43", tagline: "Users, access, audit", tabs: ["Overview", "Accounts", "Audit", "Configuration", "Emergency Access"], audience: "staff", requiresGrant: true, demoPriority: "P0" },
  { index: 1, slug: "management", name: "Management", symbol: "▥", accent: "#087f80", tagline: "Executive intelligence", tabs: ["Overview", "Performance", "Reports"], audience: "staff", requiresGrant: true, demoPriority: "P1" },
  { index: 2, slug: "reception", name: "Reception", symbol: "▣", accent: "#087f80", tagline: "Patient access and appointments", tabs: ["Overview", "Patients", "Appointments", "Queue"], audience: "staff", requiresGrant: true, demoPriority: "P0" },
  { index: 3, slug: "doctor", name: "Doctor", symbol: "✚", accent: "#087f80", tagline: "Consultations and clinical orders", tabs: ["Overview", "Patients", "Consultations", "Orders"], audience: "staff", requiresGrant: true, demoPriority: "P0" },
  { index: 4, slug: "emergency", name: "Emergency", symbol: "✦", accent: "#b42335", tagline: "Triage and urgent care", tabs: ["Overview", "Triage", "Patients", "Capacity"], audience: "staff", requiresGrant: true, demoPriority: "P2" },
  { index: 5, slug: "nursing", name: "Nursing", symbol: "♡", accent: "#2563eb", tagline: "Care tasks and handovers", tabs: ["Overview", "Assigned patients", "Care tasks", "Handover"], audience: "staff", requiresGrant: true, demoPriority: "P2" },
  { index: 6, slug: "ipd", name: "IPD", symbol: "▤", accent: "#2563eb", tagline: "Admissions and beds", tabs: ["Overview", "Admissions", "Beds", "Discharge"], audience: "staff", requiresGrant: true, demoPriority: "P2" },
  { index: 7, slug: "icu", name: "ICU", symbol: "♡", accent: "#4756a8", tagline: "Critical care", tabs: ["Overview", "Census", "Observations"], audience: "staff", requiresGrant: true, demoPriority: "P2" },
  { index: 8, slug: "operation-theatre", name: "Operation Theatre", symbol: "✚", accent: "#52638c", tagline: "Surgical coordination", tabs: ["Overview", "Schedule", "Checklists"], audience: "staff", requiresGrant: true, demoPriority: "P2" },
  { index: 9, slug: "maternity", name: "Maternity", symbol: "♡", accent: "#a34778", tagline: "Maternal and newborn care", tabs: ["Overview", "Patients", "Delivery"], audience: "staff", requiresGrant: true, demoPriority: "P2" },
  { index: 10, slug: "laboratory", name: "Laboratory", symbol: "⚗", accent: "#7c3aed", tagline: "Samples and verified results", tabs: ["Overview", "Test Catalog", "Orders", "Samples", "Processing", "Results", "Verification", "Result Approval", "Reports", "Critical Results"], audience: "staff", requiresGrant: true, demoPriority: "P0" },
  { index: 11, slug: "radiology", name: "Radiology", symbol: "◎", accent: "#6755a5", tagline: "Imaging and reports", tabs: ["Overview", "Orders", "Schedule", "Reports"], audience: "staff", requiresGrant: true, demoPriority: "P2" },
  { index: 12, slug: "blood-bank", name: "Blood Bank", symbol: "◈", accent: "#b42335", tagline: "Blood requests and traceability", tabs: ["Overview", "Requests", "Units"], audience: "staff", requiresGrant: true, demoPriority: "P2" },
  { index: 13, slug: "pharmacy", name: "Pharmacy", symbol: "✚", accent: "#15803d", tagline: "Dispensing and medicine stock", tabs: ["Overview", "Prescriptions", "Stock"], audience: "staff", requiresGrant: true, demoPriority: "P0" },
  { index: 14, slug: "billing", name: "Billing", symbol: "₹", accent: "#087f80", tagline: "Invoices and collections", tabs: ["Overview", "Invoices", "Payments", "Refunds"], audience: "staff", requiresGrant: true, demoPriority: "P0" },
  { index: 15, slug: "insurance", name: "Insurance", symbol: "▣", accent: "#4656a0", tagline: "Claims and schemes", tabs: ["Overview", "Claims", "Authorizations"], audience: "staff", requiresGrant: true, demoPriority: "P2" },
  { index: 16, slug: "finance", name: "Finance", symbol: "₹", accent: "#4338ca", tagline: "Accounting and reconciliation", tabs: ["Overview", "Ledger", "Expenses", "Reports"], audience: "staff", requiresGrant: true, demoPriority: "P2" },
  { index: 17, slug: "hrms", name: "HRMS", symbol: "♙", accent: "#52638c", tagline: "Employee lifecycle", tabs: ["Overview", "Employees", "Attendance", "Payroll"], audience: "staff", requiresGrant: true, demoPriority: "P2" },
  { index: 18, slug: "supply-chain", name: "Supply Chain", symbol: "▦", accent: "#15803d", tagline: "Procurement and inventory", tabs: ["Overview", "Stock", "Purchase orders"], audience: "staff", requiresGrant: true, demoPriority: "P2" },
  { index: 19, slug: "facilities", name: "Facilities", symbol: "⌂", accent: "#526879", tagline: "Assets and hospital services", tabs: ["Overview", "Assets", "Cleaning", "Dietary", "CSSD"], audience: "staff", requiresGrant: true, demoPriority: "P2" },
  { index: 20, slug: "medical-records", name: "Medical Records", symbol: "▤", accent: "#087f80", tagline: "Authorized records", tabs: ["Overview", "Records", "Disclosure"], audience: "staff", requiresGrant: true, demoPriority: "P2" },
  { index: 21, slug: "quality", name: "Quality", symbol: "✓", accent: "#087f80", tagline: "Incidents and improvement", tabs: ["Overview", "Incidents", "Actions"], audience: "staff", requiresGrant: true, demoPriority: "P2" },
  { index: 22, slug: "patient", name: "Patient", symbol: "♡", accent: "#087f80", tagline: "Your health services", tabs: ["Overview", "My Profile", "Appointments", "Queue Status", "Prescriptions", "Bills & Receipts", "Help & Support"], audience: "patient", requiresGrant: true, demoPriority: "P1" },
  { index: 23, slug: "public-website", name: "Public Website", symbol: "⌂", accent: "#087f80", tagline: "Hospital information", tabs: ["Services", "Contact"], audience: "public", requiresGrant: false, demoPriority: "P1" },
];

export function findPortalBySlug(slug: string | undefined): V4PortalMeta | undefined {
  return V4_PORTALS.find((p) => p.slug === slug);
}
