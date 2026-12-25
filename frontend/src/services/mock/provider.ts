import type { ApiSuccessEnvelope } from "@/lib/api/client";
import type { DemoInsuranceAuthorization, DemoInsuranceClaim, InsuranceClaimAction, InsurancePayerOutcome } from "@/features/insurance/types";
import type { RefundRecord } from "@/features/payments/api";

export const isMockMode = import.meta.env.VITE_API_MODE === "mock";

export interface MockRecord {
  id: string;
  title: string;
  status: "pending" | "active" | "approved" | "completed" | "cancelled";
  updated_at: string;
  owner_role?: string;
}

export interface MockStore {
  records: Record<string, MockRecord[]>;
  audit: Array<{ id: string; action: string; at: string }>;
}

const storageKey = "nextcare.mock.store.v1";
const initialStore: MockStore = {
  records: {
    appointments: [
      { id: "APT-24001", title: "Ananya Rao — General Medicine", status: "pending", updated_at: "2026-12-12T09:30:00Z" },
      { id: "APT-24002", title: "Rahul Kumar — Cardiology", status: "approved", updated_at: "2026-12-12T08:45:00Z" },
    ],
    patients: [
      { id: "PAT-10021", title: "Ananya Rao / UHID LKSH-10021", status: "active", updated_at: "2026-12-12T09:00:00Z" },
      { id: "PAT-10022", title: "Rahul Kumar / UHID LKSH-10022", status: "active", updated_at: "2026-12-12T08:00:00Z" },
    ],
    tasks: [
      { id: "TSK-100", title: "Review pending operational work", status: "pending", updated_at: "2026-12-12T09:15:00Z" },
    ],
    inventory: [
      { id: "STK-1001", title: "Paracetamol 500 mg — 180 tablets available", status: "active", updated_at: "2026-12-13T09:15:00Z" },
      { id: "STK-1003", title: "Pantoprazole 40 mg — 60 tablets available", status: "active", updated_at: "2026-12-13T09:15:00Z" },
      { id: "PO-1007", title: "Purchase order: gloves and syringes", status: "pending", updated_at: "2026-12-13T09:30:00Z" },
      { id: "STK-1002", title: "IV cannulas — stock count completed", status: "completed", updated_at: "2026-12-13T08:45:00Z" },
    ],
    facilities: [
      { id: "FAC-1001", title: "ICU air-conditioning preventive maintenance", status: "pending", updated_at: "2026-12-13T08:30:00Z" },
      { id: "FAC-1002", title: "Ward 2 cleaning completed", status: "completed", updated_at: "2026-12-13T09:10:00Z" },
    ],
    "medical-records": [
      { id: "MR-10021", title: "Ananya Rao — OPD consultation and laboratory report", status: "active", updated_at: "2026-12-13T09:20:00Z" },
      { id: "MR-10022", title: "Rahul Kumar — Cardiology follow-up record", status: "active", updated_at: "2026-12-13T08:50:00Z" },
      { id: "MR-10023", title: "Sana Begum — Discharge summary ready for filing", status: "pending", updated_at: "2026-12-13T08:30:00Z" },
    ],
    "record-disclosures": [
      { id: "DISC-1001", title: "Ananya Rao — Release copy requested by patient", status: "pending", updated_at: "2026-12-13T09:25:00Z" },
      { id: "DISC-1002", title: "Rahul Kumar — Record copy collected", status: "completed", updated_at: "2026-12-13T08:10:00Z" },
    ],
    "quality-incidents": [
      { id: "INC-1001", title: "Medication label mismatch reported from Ward 2", status: "pending", updated_at: "2026-12-13T09:05:00Z" },
      { id: "INC-1002", title: "Patient identification check completed", status: "completed", updated_at: "2026-12-13T08:20:00Z" },
    ],
    "quality-actions": [
      { id: "QI-1001", title: "Refresh patient identification checklist", status: "active", updated_at: "2026-12-13T09:15:00Z" },
      { id: "QI-1002", title: "Review pharmacy label handover process", status: "pending", updated_at: "2026-12-13T08:45:00Z" },
    ],
    "emergency-triage": [
      { id: "TRI-1001", title: "Ananya Rao — Priority 2 assessment in progress", status: "active", updated_at: "2026-12-13T09:30:00Z" },
      { id: "TRI-1002", title: "Rahul Kumar — Priority 3 waiting for clinician", status: "pending", updated_at: "2026-12-13T09:10:00Z" },
    ],
    "emergency-capacity": [
      { id: "CAP-1001", title: "Emergency observation beds — 2 available", status: "active", updated_at: "2026-12-13T09:25:00Z" },
      { id: "CAP-1002", title: "Resuscitation bay readiness check", status: "completed", updated_at: "2026-12-13T08:40:00Z" },
    ],
    admissions: [
      { id: "ADM-1001", title: "Ananya Rao — General Medicine, Bed GM-12", status: "active", updated_at: "2026-12-13T09:20:00Z" },
      { id: "ADM-1002", title: "Rahul Kumar — Cardiology, admission awaiting bed", status: "pending", updated_at: "2026-12-13T09:00:00Z" },
      { id: "ADM-1003", title: "Sana Begum — Discharge summary completed", status: "completed", updated_at: "2026-12-13T08:10:00Z" },
    ],
    "ipd-beds": [
      { id: "BED-GM-12", title: "General Medicine Bed 12 — occupied", status: "active", updated_at: "2026-12-13T09:20:00Z" },
      { id: "BED-GM-14", title: "General Medicine Bed 14 — ready for admission", status: "approved", updated_at: "2026-12-13T09:05:00Z" },
      { id: "BED-CARD-03", title: "Cardiology Bed 03 — cleaning completed", status: "completed", updated_at: "2026-12-13T08:30:00Z" },
    ],
    "icu-census": [
      { id: "ICU-1001", title: "Bed ICU-01 — Ananya Rao, monitoring in progress", status: "active", updated_at: "2026-12-13T09:25:00Z" },
      { id: "ICU-1002", title: "Bed ICU-04 — available after cleaning", status: "approved", updated_at: "2026-12-13T09:05:00Z" },
    ],
    "icu-observations": [
      { id: "OBS-1001", title: "ICU-01 — 09:00 observation recorded", status: "completed", updated_at: "2026-12-13T09:00:00Z" },
      { id: "OBS-1002", title: "ICU-01 — 10:00 observation due", status: "pending", updated_at: "2026-12-13T09:30:00Z" },
    ],
    "ot-schedule": [
      { id: "OT-1001", title: "OT 1 — Laparoscopic cholecystectomy, 10:00", status: "approved", updated_at: "2026-12-13T09:15:00Z" },
      { id: "OT-1002", title: "OT 2 — Orthopaedic procedure, 14:00", status: "pending", updated_at: "2026-12-13T09:00:00Z" },
    ],
    "ot-checklists": [
      { id: "CHK-1001", title: "OT 1 — Safety checklist verified", status: "completed", updated_at: "2026-12-13T09:20:00Z" },
      { id: "CHK-1002", title: "OT 2 — Pre-procedure checklist awaiting review", status: "pending", updated_at: "2026-12-13T09:10:00Z" },
    ],
    "maternity-patients": [
      { id: "MAT-1001", title: "Lakshmi Devi — 38 weeks, observation ward", status: "active", updated_at: "2026-12-13T09:15:00Z" },
      { id: "MAT-1002", title: "Meera Shah — scheduled antenatal review", status: "approved", updated_at: "2026-12-13T08:45:00Z" },
    ],
    "maternity-delivery": [
      { id: "DEL-1001", title: "Lakshmi Devi — delivery room prepared", status: "approved", updated_at: "2026-12-13T09:20:00Z" },
      { id: "DEL-1002", title: "Post-delivery observation completed", status: "completed", updated_at: "2026-12-13T08:00:00Z" },
    ],
    "lab-orders": [
      { id: "LAB-1001", title: "Ananya Rao — Complete blood count", status: "pending", updated_at: "2026-12-13T09:15:00Z" },
      { id: "LAB-1002", title: "Rahul Kumar — Lipid profile", status: "approved", updated_at: "2026-12-13T08:40:00Z" },
    ],
    "lab-samples": [
      { id: "SMP-1001", title: "LAB-1001 — blood sample received", status: "active", updated_at: "2026-12-13T09:20:00Z" },
      { id: "SMP-1002", title: "LAB-1002 — sample processing completed", status: "completed", updated_at: "2026-12-13T08:55:00Z" },
    ],
    "lab-results": [
      { id: "RES-1001", title: "LAB-1002 — lipid profile ready for review", status: "pending", updated_at: "2026-12-13T09:05:00Z" },
      { id: "RES-1002", title: "LAB-0998 — thyroid panel verified", status: "completed", updated_at: "2026-12-13T08:30:00Z" },
    ],
  },
  audit: [],
};

function clone<T>(value: T): T { return JSON.parse(JSON.stringify(value)) as T; }

export function getMockStore(): MockStore {
  const raw = localStorage.getItem(storageKey);
  if (!raw) return clone(initialStore);
  try {
    const parsed = JSON.parse(raw) as MockStore;
    return {
      ...parsed,
      records: {
        ...clone(initialStore.records),
        ...(parsed.records ?? {}),
        inventory: parsed.records?.inventory?.length
          ? parsed.records.inventory
          : clone(initialStore.records.inventory),
        "medical-records": parsed.records?.["medical-records"]?.length
          ? parsed.records["medical-records"]
          : clone(initialStore.records["medical-records"]),
        "record-disclosures": parsed.records?.["record-disclosures"]?.length
          ? parsed.records["record-disclosures"]
          : clone(initialStore.records["record-disclosures"]),
        "quality-incidents": parsed.records?.["quality-incidents"]?.length
          ? parsed.records["quality-incidents"]
          : clone(initialStore.records["quality-incidents"]),
        "quality-actions": parsed.records?.["quality-actions"]?.length
          ? parsed.records["quality-actions"]
          : clone(initialStore.records["quality-actions"]),
        "emergency-triage": parsed.records?.["emergency-triage"]?.length
          ? parsed.records["emergency-triage"]
          : clone(initialStore.records["emergency-triage"]),
        "emergency-capacity": parsed.records?.["emergency-capacity"]?.length
          ? parsed.records["emergency-capacity"]
          : clone(initialStore.records["emergency-capacity"]),
        admissions: parsed.records?.admissions?.length
          ? parsed.records.admissions
          : clone(initialStore.records.admissions),
        "ipd-beds": parsed.records?.["ipd-beds"]?.length
          ? parsed.records["ipd-beds"]
          : clone(initialStore.records["ipd-beds"]),
        "icu-census": parsed.records?.["icu-census"]?.length
          ? parsed.records["icu-census"]
          : clone(initialStore.records["icu-census"]),
        "icu-observations": parsed.records?.["icu-observations"]?.length
          ? parsed.records["icu-observations"]
          : clone(initialStore.records["icu-observations"]),
        "ot-schedule": parsed.records?.["ot-schedule"]?.length
          ? parsed.records["ot-schedule"]
          : clone(initialStore.records["ot-schedule"]),
        "ot-checklists": parsed.records?.["ot-checklists"]?.length
          ? parsed.records["ot-checklists"]
          : clone(initialStore.records["ot-checklists"]),
        "maternity-patients": parsed.records?.["maternity-patients"]?.length
          ? parsed.records["maternity-patients"]
          : clone(initialStore.records["maternity-patients"]),
        "maternity-delivery": parsed.records?.["maternity-delivery"]?.length
          ? parsed.records["maternity-delivery"]
          : clone(initialStore.records["maternity-delivery"]),
        "lab-orders": parsed.records?.["lab-orders"]?.length
          ? parsed.records["lab-orders"]
          : clone(initialStore.records["lab-orders"]),
        "lab-samples": parsed.records?.["lab-samples"]?.length
          ? parsed.records["lab-samples"]
          : clone(initialStore.records["lab-samples"]),
        "lab-results": parsed.records?.["lab-results"]?.length
          ? parsed.records["lab-results"]
          : clone(initialStore.records["lab-results"]),
      },
      audit: parsed.audit ?? [],
    };
  } catch { return clone(initialStore); }
}

function save(store: MockStore) { localStorage.setItem(storageKey, JSON.stringify(store)); }

export function resetMockStore() { localStorage.removeItem(storageKey); }

export async function mockList(resource: string): Promise<MockRecord[]> {
  await new Promise((resolve) => setTimeout(resolve, 180));
  return getMockStore().records[resource] ?? [];
}

export async function mockCreate(resource: string, title: string): Promise<MockRecord> {
  const store = getMockStore();
  const record: MockRecord = { id: `${resource.slice(0, 3).toUpperCase()}-${Date.now()}`, title, status: "pending", updated_at: new Date().toISOString() };
  store.records[resource] = [record, ...(store.records[resource] ?? [])];
  store.audit.unshift({ id: crypto.randomUUID(), action: `Created ${resource}: ${title}`, at: record.updated_at });
  save(store);
  return record;
}

export async function mockTransition(resource: string, id: string, status: MockRecord["status"]): Promise<MockRecord> {
  const store = getMockStore();
  const record = (store.records[resource] ?? []).find((item) => item.id === id);
  if (!record) throw new Error("Mock record was not found.");
  record.status = status;
  record.updated_at = new Date().toISOString();
  store.audit.unshift({ id: crypto.randomUUID(), action: `${id} changed to ${status}`, at: record.updated_at });
  save(store);
  return record;
}

export async function mockRemoveRecord(resource: string, id: string): Promise<void> {
  const store = getMockStore();
  const records = store.records[resource] ?? [];
  const record = records.find((item) => item.id === id);
  if (!record) throw new Error("Demo record was not found.");
  store.records[resource] = records.filter((item) => item.id !== id);
  store.audit.unshift({ id: crypto.randomUUID(), action: `Removed ${resource}: ${record.title}`, at: new Date().toISOString() });
  save(store);
}

export async function mockDispensePrescription(
  prescriptionNumber: string,
  items: Array<{ medicine: string; quantity: number }>,
): Promise<Array<{ medicine: string; quantity: number; remaining: number }>> {
  const store = getMockStore();
  if (store.audit.some((entry) => entry.action === `Dispensed ${prescriptionNumber}`)) {
    throw new Error("This invoice has already been saved; stock was not deducted again.");
  }

  const deductions = items.map((item) => {
    const record = store.records.inventory.find((entry) =>
      entry.title.toLowerCase().startsWith(item.medicine.toLowerCase()),
    );
    if (!record) throw new Error(`${item.medicine} is not available in inventory.`);
    const match = record.title.match(/(\d+) tablets available/i);
    const available = match ? Number(match[1]) : 0;
    if (available < item.quantity) throw new Error(`Only ${available} ${item.medicine} tablets are available.`);
    return { item, record, available, remaining: available - item.quantity };
  });

  const now = new Date().toISOString();
  for (const deduction of deductions) {
    deduction.record.title = deduction.record.title.replace(
      /\d+ tablets available/i,
      `${deduction.remaining} tablets available`,
    );
    deduction.record.updated_at = now;
  }
  store.audit.unshift({ id: crypto.randomUUID(), action: `Dispensed ${prescriptionNumber}`, at: now });
  save(store);
  return deductions.map(({ item, remaining }) => ({ medicine: item.medicine, quantity: item.quantity, remaining }));
}

const mockSessionKey = "nextcare.mock.session.v1";
const provisionedAccountsKey = "nextcare.preview.provisioned-accounts.v1";
const adminDemo = {
  departments: [
    { id: "dept-card", code: "CARD", name: "Cardiology", is_clinical: true, allows_appointments: true, specializations: [], is_active: true },
    { id: "dept-gen", code: "GENMED", name: "General Medicine", is_clinical: true, allows_appointments: true, specializations: [], is_active: true },
    { id: "dept-lab", code: "LAB", name: "Laboratory Services", is_clinical: true, allows_appointments: false, specializations: [], is_active: true },
  ],
  specializations: [
    { id: "spec-card", code: "CARDIOLOGY", name: "Cardiology", is_active: true },
    { id: "spec-gen", code: "GENERAL-MED", name: "General Medicine", is_active: true },
  ],
  services: [
    { id: "svc-card", service_code: "CARD-CONSULT", name: "Cardiology consultation", service_category: "CONSULTATION", department_id: "dept-card", department_name: "Cardiology", tax_code: "HEALTH", is_active: true },
    { id: "svc-gen", service_code: "GEN-CONSULT", name: "General medicine consultation", service_category: "CONSULTATION", department_id: "dept-gen", department_name: "General Medicine", tax_code: "HEALTH", is_active: true },
    { id: "svc-ecg", service_code: "ECG-12", name: "12-lead ECG", service_category: "DIAGNOSTIC", department_id: "dept-card", department_name: "Cardiology", tax_code: "HEALTH", is_active: true },
  ],
  tariffs: [
    { id: "tariff-card", service_id: "svc-card", service_code: "CARD-CONSULT", service_name: "Cardiology consultation", payer_category: "SELF_PAY", unit_price: "700.00", currency: "INR", effective_from: "2026-04-01T00:00:00Z", effective_to: null, is_active: true },
    { id: "tariff-gen", service_id: "svc-gen", service_code: "GEN-CONSULT", service_name: "General medicine consultation", payer_category: "SELF_PAY", unit_price: "500.00", currency: "INR", effective_from: "2026-04-01T00:00:00Z", effective_to: null, is_active: true },
  ],
  sequences: [{ id: "seq-uhid", document_type: "UHID", prefix: "LKSH", financial_year: "2026-27", current_value: 1024, padding_length: 6 }],
  roles: [
    { id: "role-admin", code: "ADMIN", name: "Hospital Administrator", description: "Hospital settings, users and operational governance.", is_active: true },
    { id: "role-reception", code: "RECEPTION", name: "Receptionist", description: "Patient registration, appointments and queue operations.", is_active: true },
    { id: "role-doctor", code: "DOCTOR", name: "Doctor", description: "Assigned patient care, encounters and orders.", is_active: true },
  ],
  permissions: [
    { id: "perm-dept", module_code: "Hospital administration", resource_code: "Department directory", action: "Manage", description: "Create and maintain hospital departments." },
    { id: "perm-service", module_code: "Hospital administration", resource_code: "Service catalog", action: "Manage", description: "Maintain services and prices." },
    { id: "perm-user", module_code: "User access", resource_code: "Role assignment", action: "Review", description: "Review access assignments." },
  ],
  audit: [
    { id: "audit-1", event_time: "2026-12-12T08:30:00Z", event_time_ist: "12 Dec 2026, 14:00 IST", actor_username: "admin@gmail", actor_role_code: "Hospital Administrator", module_code: "Hospital administration", action: "Updated service price", resource_type: "Service catalog", resource_id: "svc-card", outcome: "success" },
    { id: "audit-2", event_time: "2026-12-12T07:15:00Z", event_time_ist: "12 Dec 2026, 12:45 IST", actor_username: "admin@gmail", actor_role_code: "Hospital Administrator", module_code: "User access", action: "Reviewed role access", resource_type: "Role", resource_id: "role-reception", outcome: "success" },
  ],
};
const iamWorkspaceDemo = [
  { id: "workspace-administration", portal_index: 1, slug: "administration", name: "Administration", audience: "staff", requires_grant: true },
  { id: "workspace-reception", portal_index: 2, slug: "reception", name: "Reception", audience: "staff", requires_grant: true },
  { id: "workspace-doctor", portal_index: 3, slug: "doctor", name: "Doctor", audience: "staff", requires_grant: true },
];
const iamUserDemo: Array<{ id: string; username: string; email: string | null; phone: string | null; first_name: string; last_name: string; identity_type: "staff"; account_state: string; is_active: boolean; last_login_at: string | null; created_at: string }> = [
  { id: "user-admin", username: "demo.admin", email: "admin@nextcare.local", phone: null, first_name: "Hospital", last_name: "Administrator", identity_type: "staff", account_state: "active", is_active: true, last_login_at: "2026-12-17T09:00:00Z", created_at: "2026-12-01T09:00:00Z" },
];
type ProvisionedPreviewAccount = {
  user: (typeof iamUserDemo)[number];
  password: string;
  profile: { slug: string; code: string; name: string; identity: "staff" };
};
const provisionedPreviewAccounts: ProvisionedPreviewAccount[] = (() => {
  try {
    const stored = localStorage.getItem(provisionedAccountsKey);
    return stored ? JSON.parse(stored) as ProvisionedPreviewAccount[] : [];
  } catch {
    return [];
  }
})();
const receptionDemo = {
  patients: [
    { id: "pat-ananya", uhid: "LKSH-10021", patient_type: "OPD", first_name: "Ananya", last_name: "Rao", full_name: "Ananya Rao", date_of_birth: "1987-05-14", approximate_age: null, sex: "female", phone: "9876543210", email: null, village: "Miyapur", district: "Hyderabad", identity_status: "verified", registered_at: "2026-12-12T08:10:00Z" },
    { id: "pat-rahul", uhid: "LKSH-10022", patient_type: "OPD", first_name: "Rahul", last_name: "Kumar", full_name: "Rahul Kumar", date_of_birth: "1978-11-02", approximate_age: null, sex: "male", phone: "9876543211", email: null, village: "Kondapur", district: "Hyderabad", identity_status: "verified", registered_at: "2026-12-12T08:30:00Z" },
    { id: "pat-sana", uhid: "LKSH-10023", patient_type: "OPD", first_name: "Sana", last_name: "Begum", full_name: "Sana Begum", date_of_birth: "1992-02-18", approximate_age: null, sex: "female", phone: "9876543212", email: null, village: "Gachibowli", district: "Hyderabad", identity_status: "verified", registered_at: "2026-12-12T09:00:00Z" },
  ],
  appointments: [
    { id: "apt-1001", appointment_number: "APT-1001", patient_id: "pat-ananya", uhid: "LKSH-10021", patient_name: "Ananya Rao", doctor_id: "doc-1", doctor_name: "Dr. K. Sharma", doctor_registration_number: "TSMC-11221", consultation_room_label: "OPD 2", department_id: "dept-gen", department_code: "GENMED", department_name: "General Medicine", schedule_id: "sch-1", service_code: "GEN-CONSULT", service_name: "General consultation", appointment_date: "2026-12-13", start_at: "2026-12-13T09:30:00+05:30", end_at: "2026-12-13T09:45:00+05:30", visit_type: "new", booking_source: "counter", status: "checked_in", remarks: "", booked_by_id: "mock-R-05" },
    { id: "apt-1002", appointment_number: "APT-1002", patient_id: "pat-rahul", uhid: "LKSH-10022", patient_name: "Rahul Kumar", doctor_id: "doc-2", doctor_name: "Dr. A. Reddy", doctor_registration_number: "TSMC-11742", consultation_room_label: "Cardiology 1", department_id: "dept-card", department_code: "CARD", department_name: "Cardiology", schedule_id: "sch-2", service_code: "CARD-CONSULT", service_name: "Cardiology consultation", appointment_date: "2026-12-13", start_at: "2026-12-13T10:00:00+05:30", end_at: "2026-12-13T10:15:00+05:30", visit_type: "follow_up", booking_source: "counter", status: "confirmed", remarks: "", booked_by_id: "mock-R-05" },
  ],
  tokens: [
    { id: "token-1", token_number: "1", display_token: "A-001", sequence_number: 1, queue_date: "2026-12-13", department_id: "dept-gen", department_code: "GENMED", department_name: "General Medicine", doctor_id: "doc-1", doctor_name: "Dr. K. Sharma", patient_id: "pat-ananya", uhid: "LKSH-10021", patient_name: "Ananya Rao", appointment_id: "apt-1001", encounter_id: null, priority: 0, counter_label: "Counter 1", status: "waiting", skip_reason: "", called_at: null, started_at: null, completed_at: null, version: 1, created_at: "2026-12-13T09:31:00+05:30", updated_at: "2026-12-13T09:31:00+05:30" },
    { id: "token-2", token_number: "2", display_token: "C-014", sequence_number: 14, queue_date: "2026-12-13", department_id: "dept-card", department_code: "CARD", department_name: "Cardiology", doctor_id: "doc-2", doctor_name: "Dr. A. Reddy", patient_id: "pat-rahul", uhid: "LKSH-10022", patient_name: "Rahul Kumar", appointment_id: "apt-1002", encounter_id: null, priority: 0, counter_label: "Counter 2", status: "waiting", skip_reason: "", called_at: null, started_at: null, completed_at: null, version: 1, created_at: "2026-12-13T09:45:00+05:30", updated_at: "2026-12-13T09:45:00+05:30" },
  ],
  doctors: [
    { id: "doc-1", user_id: "staff-dr-sharma", display_name: "Dr. K. Sharma", registration_number: "TSMC-11221", department_id: "dept-gen", department_code: "GENMED", department_name: "General Medicine", specialization_id: "spec-gen", specialization_name: "General Medicine", consultation_duration_minutes: 15, consultation_room_label: "OPD 2", default_service_code: "GEN-CONSULT", is_available_for_booking: true, schedules: [] },
    { id: "doc-2", user_id: "staff-dr-reddy", display_name: "Dr. A. Reddy", registration_number: "TSMC-11742", department_id: "dept-card", department_code: "CARD", department_name: "Cardiology", specialization_id: "spec-card", specialization_name: "Cardiology", consultation_duration_minutes: 20, consultation_room_label: "Cardiology 1", default_service_code: "CARD-CONSULT", is_available_for_booking: true, schedules: [] },
  ],
  staff: [{ id: "staff-dr-khan", full_name: "Dr. N. Khan", username: "dr.khan", email: "dr.khan@nextcare.demo" }],
  schedules: [
    { id: "sch-1", doctor_id: "doc-1", department_id: "dept-gen", weekday: 6, start_time: "09:00", end_time: "13:00", slot_duration_minutes: 15, effective_from: "2026-01-01", effective_to: null, is_active: true },
    { id: "sch-2", doctor_id: "doc-2", department_id: "dept-card", weekday: 6, start_time: "10:00", end_time: "14:00", slot_duration_minutes: 20, effective_from: "2026-01-01", effective_to: null, is_active: true },
  ],
};
const doctorDemo = [{ id: "enc-1001", encounter_number: "ENC-1001", patient_id: "pat-ananya", uhid: "LKSH-10021", patient_name: "Ananya Rao", appointment_id: "apt-1001", appointment_status: "checked_in", appointment_start_at: "2026-12-13T09:30:00+05:30", origin_queue_token_id: "token-1", doctor_id: "doc-1", doctor_name: "Dr. K. Sharma", department_id: "dept-gen", department_code: "GENMED", department_name: "General Medicine", consultation_service_code: "GEN-CONSULT", consultation_service_name: "General consultation", consultation_service_snapshot_status: "captured", consultation_service_snapshot_at: "2026-12-13T09:31:00+05:30", visit_type: "new", status: "draft", reason: "Fever and fatigue for two days", follow_up: "", queue_token_id: "token-1", queue_token_number: "A-001", queue_token_status: "waiting", started_at: null, completed_at: null, created_by_id: "mock-R-05", created_at: "2026-12-13T09:31:00+05:30", updated_at: "2026-12-13T09:31:00+05:30" }];
const bloodDemo: Array<{ id: string; patient_uhid: string; encounter_number: string; clinician: string; component: string; quantity: number; indication: string; priority: "routine" | "urgent"; created_at: string }> = [{ id: "blood-1001", patient_uhid: "LKSH-10021", encounter_number: "ENC-1001", clinician: "Dr. K. Sharma", component: "Packed red cells", quantity: 1, indication: "Review if clinically indicated after assessment.", priority: "routine", created_at: "2026-12-13T09:34:00+05:30" }];
const bloodUnitDemo = [
  { unit_reference: "DEMO-UNIT-001", component: "Packed red cells", blood_group: "O+", status: "available", screening_status: "Not cleared", expires_on: "2027-02-15" },
  { unit_reference: "DEMO-UNIT-002", component: "Platelets", blood_group: "A+", status: "quarantined", screening_status: "Screening pending", expires_on: "2027-01-04" },
  { unit_reference: "DEMO-UNIT-003", component: "Fresh frozen plasma", blood_group: "B+", status: "reserved", screening_status: "Demo scenario only", request_reference: "DEMO-REQ-002", expires_on: "2027-02-28" },
  { unit_reference: "DEMO-UNIT-004", component: "Packed red cells", blood_group: "AB+", status: "issued", screening_status: "Demo scenario only", request_reference: "DEMO-REQ-003", expires_on: "2027-01-18" },
  { unit_reference: "DEMO-UNIT-005", component: "Platelets", blood_group: "O-", status: "returned", screening_status: "Awaiting review", expires_on: "2027-03-01" },
] as const;
type BloodDemoAction = "doctor_review" | "lab_process" | "lab_verify" | "doctor_authorize" | "reserve" | "issue" | "return" | "reset";
type BloodDemoActor = "doctor" | "lab_technician" | "lab_approver" | "blood_bank";
const bloodWorkflowActions: Array<{ action: Exclude<BloodDemoAction, "reset">; actor: BloodDemoActor }> = [
  { action: "doctor_review", actor: "doctor" },
  { action: "lab_process", actor: "lab_technician" },
  { action: "lab_verify", actor: "lab_approver" },
  { action: "doctor_authorize", actor: "doctor" },
  { action: "reserve", actor: "blood_bank" },
  { action: "issue", actor: "blood_bank" },
  { action: "return", actor: "blood_bank" },
];
let bloodWorkflowStep = 0;
let bloodWorkflowUnitStatus: "available" | "reserved" | "issued" | "returned" = "available";
let bloodWorkflowTimeline: Array<{ actor: BloodDemoActor; action: Exclude<BloodDemoAction, "reset">; at: string }> = [];
function getBloodDemoWorkflow() {
  return {
    request_reference: "DEMO-REQ-001",
    unit_reference: "DEMO-UNIT-001",
    patient_label: "Synthetic patient",
    component: "Packed red cells",
    quantity: 1,
    unit_blood_group: "O+",
    unit_status: bloodWorkflowUnitStatus,
    steps: bloodWorkflowActions.map((step, index) => ({ ...step, complete: index < bloodWorkflowStep })),
    next_action: bloodWorkflowActions[bloodWorkflowStep]?.action ?? null,
    timeline: bloodWorkflowTimeline.map((event) => ({ ...event })),
  };
}
function runBloodDemoAction(action: BloodDemoAction) {
  if (action === "reset") {
    bloodWorkflowStep = 0;
    bloodWorkflowUnitStatus = "available";
    bloodWorkflowTimeline = [];
    return getBloodDemoWorkflow();
  }
  const expected = bloodWorkflowActions[bloodWorkflowStep];
  if (!expected || expected.action !== action) {
    throw { error: { code: "DEMO_STEP_OUT_OF_ORDER", message: "Complete the previous demo approval step first." } };
  }
  bloodWorkflowStep += 1;
  if (action === "reserve") bloodWorkflowUnitStatus = "reserved";
  if (action === "issue") bloodWorkflowUnitStatus = "issued";
  if (action === "return") bloodWorkflowUnitStatus = "returned";
  bloodWorkflowTimeline.push({ actor: expected.actor, action, at: new Date().toISOString() });
  return getBloodDemoWorkflow();
}
function getBloodDemoUnits() {
  return bloodUnitDemo.map((unit) => unit.unit_reference === "DEMO-UNIT-001"
    ? { ...unit, status: bloodWorkflowUnitStatus, screening_status: "Demo simulation only", request_reference: "DEMO-REQ-001" }
    : unit);
}const insuranceDemoClaims: DemoInsuranceClaim[] = [
  {
    id: "insurance-demo-1001", claim_reference: "CLM-DEMO-1001", patient_label: "Demo Patient A", insurer_name: "Northstar Health TPA", authorization_reference: "AUTH-DEMO-2041", billing_review_status: "approved", billing_review_note: "Demo billing review cleared the service lines and total.", billing_reviewed_at: "2026-12-11T08:45:00+05:30", total_amount: "18400.00", currency: "INR", submitted_at: "2026-12-11T09:30:00+05:30", status: "correction_requested", document_references: ["DEMO-DOC-1001", "DEMO-DOC-1002"], services: [{ service: "Inpatient ward care", service_date: "2026-12-10", amount: "16000.00", treatment_summary: "Two-day demo admission with routine ward monitoring and nursing care.", charge_breakdown: [{ item: "Ward accommodation", amount: "10000.00" }, { item: "Nursing and monitoring", amount: "6000.00" }] }, { service: "Diagnostic services", service_date: "2026-12-10", amount: "2400.00", treatment_summary: "Demo blood count and metabolic panel ordered during the stay.", charge_breakdown: [{ item: "Blood count panel", amount: "900.00" }, { item: "Metabolic panel", amount: "1500.00" }] }], payer_response: "Demo payer requested an itemized service note.", resubmission_reason: "Attach the requested itemized service note before resubmission.", history: [{ action: "Billing review approved", actor: "Demo Billing", occurred_at: "2026-12-11T08:45:00+05:30", detail: "Demo billing review cleared the service lines and total." }, { action: "Claim submitted", actor: "Demo Insurance Staff", occurred_at: "2026-12-11T09:30:00+05:30", detail: "Sent to the simulated payer queue." }, { action: "Correction requested", actor: "Demo Payer", occurred_at: "2026-12-12T10:00:00+05:30", detail: "An itemized service note was requested." }],
  },
  {
    id: "insurance-demo-1002", claim_reference: "CLM-DEMO-1002", patient_label: "Demo Patient B", insurer_name: "Cedar Mutual Health", authorization_reference: "AUTH-DEMO-2042", billing_review_status: "pending", billing_review_note: null, billing_reviewed_at: null, total_amount: "6200.00", currency: "INR", submitted_at: null, status: "draft", document_references: ["DEMO-DOC-1003"], services: [{ service: "Day care procedure", service_date: "2026-12-12", amount: "6200.00", treatment_summary: "Demo short-stay procedure with observation and routine recovery monitoring.", charge_breakdown: [{ item: "Procedure and consumables", amount: "4200.00" }, { item: "Day-care observation", amount: "1500.00" }, { item: "Medication", amount: "500.00" }] }], payer_response: null, resubmission_reason: null, history: [],
  },
  {
    id: "insurance-demo-1003", claim_reference: "CLM-DEMO-1003", patient_label: "Demo Patient C", insurer_name: "Northstar Health TPA", authorization_reference: "AUTH-DEMO-2039", billing_review_status: "approved", billing_review_note: "Demo billing review cleared the service lines and total.", billing_reviewed_at: "2026-12-08T10:30:00+05:30", total_amount: "9800.00", currency: "INR", submitted_at: "2026-12-08T11:15:00+05:30", status: "approved", document_references: ["DEMO-DOC-0991"], services: [{ service: "Emergency consultation and imaging", service_date: "2026-12-07", amount: "9800.00", treatment_summary: "Demo emergency assessment followed by physician consultation, chest imaging, and laboratory checks.", charge_breakdown: [{ item: "Emergency assessment", amount: "2800.00" }, { item: "Physician consultation", amount: "1800.00" }, { item: "Chest imaging", amount: "3200.00" }, { item: "Laboratory checks", amount: "2000.00" }] }], payer_response: "Demo payer approved the submitted claim.", resubmission_reason: null, history: [{ action: "Billing review approved", actor: "Demo Billing", occurred_at: "2026-12-08T10:30:00+05:30", detail: "Demo billing review cleared the service lines and total." }, { action: "Claim submitted", actor: "Demo Insurance Staff", occurred_at: "2026-12-08T11:15:00+05:30", detail: "Sent to the simulated payer queue." }, { action: "Approved", actor: "Demo Payer", occurred_at: "2026-12-09T14:20:00+05:30", detail: "Demo response only; no payment or settlement was created." }],
  },
];
const insuranceDemoAuthorizations: DemoInsuranceAuthorization[] = [
  { reference: "AUTH-DEMO-2039", patient_label: "Demo Patient C", insurer_name: "Northstar Health TPA", service_summary: "Emergency consultation and imaging", requested_amount: "9800.00", requested_at: "2026-12-07T08:00:00+05:30", status: "approved" },
  { reference: "AUTH-DEMO-2041", patient_label: "Demo Patient A", insurer_name: "Northstar Health TPA", service_summary: "Inpatient care bundle", requested_amount: "18400.00", requested_at: "2026-12-10T15:00:00+05:30", status: "approved" },
  { reference: "AUTH-DEMO-2042", patient_label: "Demo Patient B", insurer_name: "Cedar Mutual Health", service_summary: "Day care procedure", requested_amount: "6200.00", requested_at: "2026-12-12T09:10:00+05:30", status: "pending" },
  { reference: "AUTH-DEMO-2043", patient_label: "Demo Patient C", insurer_name: "Northstar Health TPA", service_summary: "Follow-up imaging", requested_amount: "3200.00", requested_at: "2026-12-13T08:45:00+05:30", status: "correction_requested" },
];
function createInsuranceDemoClaim(): DemoInsuranceClaim {
  const serial = insuranceDemoClaims.length + 1001;
  const authorizationReference = `AUTH-DEMO-${serial + 1040}`;
  if (!insuranceDemoAuthorizations.some((authorization) => authorization.reference === authorizationReference)) insuranceDemoAuthorizations.unshift({ reference: authorizationReference, patient_label: "Demo Patient D", insurer_name: "Cedar Mutual Health", service_summary: "Outpatient service bundle", requested_amount: "3200.00", requested_at: new Date().toISOString(), status: "pending" });
  const claim: DemoInsuranceClaim = {
    id: `insurance-demo-${serial}`, claim_reference: `CLM-DEMO-${serial}`, patient_label: "Demo Patient D", insurer_name: "Cedar Mutual Health", authorization_reference: authorizationReference, billing_review_status: "pending", billing_review_note: null, billing_reviewed_at: null, total_amount: "3200.00", currency: "INR", submitted_at: null, status: "draft", document_references: ["DEMO-DOC-1004"], services: [{ service: "Outpatient service bundle", service_date: "2026-12-13", amount: "3200.00", treatment_summary: "Demo outpatient evaluation with a diagnostic panel and routine procedure supplies.", charge_breakdown: [{ item: "Outpatient evaluation", amount: "1200.00" }, { item: "Diagnostic panel", amount: "800.00" }, { item: "Procedure supplies", amount: "1200.00" }] }], payer_response: null, resubmission_reason: null, history: [],
  };
  insuranceDemoClaims.unshift(claim);
  return claim;
}
function recordInsuranceDemoAuthorizationResponse(reference: string, outcome: InsurancePayerOutcome): DemoInsuranceAuthorization {
  const authorization = insuranceDemoAuthorizations.find((entry) => entry.reference === reference);
  if (!authorization) throw { error: { code: "AUTHORIZATION_NOT_FOUND", message: "The demo authorization was not found." } };
  if (!["pending", "correction_requested"].includes(authorization.status)) throw { error: { code: "INVALID_AUTHORIZATION_TRANSITION", message: "Only pending demo authorizations can receive a response." } };
  authorization.status = outcome;
  return authorization;
}
function actOnInsuranceDemoClaim(id: string, action: InsuranceClaimAction, outcome?: InsurancePayerOutcome): DemoInsuranceClaim {
  const claim = insuranceDemoClaims.find((entry) => entry.id === id);
  if (!claim) throw { error: { code: "CLAIM_NOT_FOUND", message: "The demo claim was not found." } };
  const now = new Date().toISOString();
  const billingAction = action === "billing_approve" || action === "billing_request_correction";
  if (action === "billing_approve" && claim.billing_review_status !== "approved") {
    claim.billing_review_status = "approved"; claim.billing_reviewed_at = now; claim.billing_review_note = "Demo billing review cleared the service lines and total.";
  } else if (action === "billing_request_correction" && claim.billing_review_status !== "approved") {
    claim.billing_review_status = "correction_requested"; claim.billing_reviewed_at = now; claim.billing_review_note = "Demo billing review requested a service-line correction.";
  } else if (action === "submit" && claim.status === "draft") {
    const authorization = insuranceDemoAuthorizations.find((entry) => entry.reference === claim.authorization_reference);
    if (claim.billing_review_status !== "approved") throw { error: { code: "BILLING_REVIEW_REQUIRED", message: "Demo billing review must approve the claim before submission." } };
    if (authorization?.status !== "approved") throw { error: { code: "PREAUTHORIZATION_REQUIRED", message: "A demo payer pre-authorization must be approved before submission." } };
    claim.status = "submitted"; claim.submitted_at = now; claim.payer_response = "Awaiting demo payer response.";
  } else if (action === "request_correction" && ["submitted", "resubmitted"].includes(claim.status)) {
    claim.status = "correction_requested"; claim.payer_response = "Demo payer requested an itemized service note."; claim.resubmission_reason = "Attach the requested itemized service note before resubmission.";
  } else if (action === "resubmit" && claim.status === "correction_requested") {
    const authorization = insuranceDemoAuthorizations.find((entry) => entry.reference === claim.authorization_reference);
    if (claim.billing_review_status !== "approved") throw { error: { code: "BILLING_REVIEW_REQUIRED", message: "Demo billing review must approve the claim before resubmission." } };
    if (authorization?.status !== "approved") throw { error: { code: "PREAUTHORIZATION_REQUIRED", message: "A demo payer pre-authorization must be approved before resubmission." } };
    claim.status = "resubmitted"; claim.submitted_at = now; claim.payer_response = "Updated demo claim returned to payer review."; claim.resubmission_reason = "Attached the requested demo service note.";
  } else if (action === "record_response" && ["submitted", "resubmitted"].includes(claim.status) && outcome) {
    claim.status = outcome;
    claim.payer_response = outcome === "approved" ? "Demo payer approved the claim." : outcome === "rejected" ? "Demo payer declined the claim." : "Demo payer requested an itemized service note.";
    if (outcome === "correction_requested") claim.resubmission_reason = "Attach the requested itemized service note before resubmission.";
  } else if (action === "close" && ["approved", "rejected"].includes(claim.status)) {
    claim.status = "closed";
  } else {
    throw { error: { code: "INVALID_DEMO_CLAIM_TRANSITION", message: "That action is not available for the current demo claim status." } };
  }
  const actionLabels: Record<InsuranceClaimAction, string> = { submit: "Claim submitted", request_correction: "Correction requested", resubmit: "Claim resubmitted", record_response: `Demo payer response recorded${outcome ? `: ${outcome}` : ""}`, close: "Claim closed", billing_approve: "Billing review approved", billing_request_correction: "Billing correction requested" };
  claim.history.push({ action: actionLabels[action], actor: billingAction ? "Demo Billing" : action === "request_correction" || action === "record_response" ? "Demo Payer" : "Demo Insurance Staff", occurred_at: now, detail: billingAction ? claim.billing_review_note ?? "Simulated billing review event." : "Simulated demo event; no payer system was contacted." });
  return claim;
}const nursingDemo = [{ id: "nur-1001", assessment_number: "NUR-1001", encounter_id: "enc-1001", encounter_number: "ENC-1001", encounter_status: "draft", patient_id: "pat-ananya", patient_uhid: "LKSH-10021", patient_name: "Ananya Rao", patient_date_of_birth: "1987-05-14", patient_approximate_age: null, patient_sex: "female", department_id: "dept-gen", department_code: "GENMED", department_name: "General Medicine", assigned_doctor_id: "doc-1", assigned_doctor_name: "Dr. K. Sharma", recorded_by_id: "mock-R-04", recorded_by_name: "Nurse Priya", completed_by_id: "mock-R-04", completed_by_name: "Nurse Priya", assessment_type: "outpatient_vitals", status: "completed" as const, temperature_c: "98.6", pulse_bpm: 84, respiratory_rate: 18, systolic_bp_mmhg: 118, diastolic_bp_mmhg: 76, spo2_percent: "98", weight_kg: "57", height_cm: "162", pain_score: 2, observations: "Patient alert and comfortable.", escalation_flag: false, escalation_note: "", handoff_confirmed: true, handoff_note: "Vitals handed off to the assigned doctor.", recorded_at: "2026-12-13T09:33:00+05:30", completed_at: "2026-12-13T09:34:00+05:30", version: 1, created_at: "2026-12-13T09:33:00+05:30", updated_at: "2026-12-13T09:34:00+05:30" }];
const pharmacyMedicines = [
  { id: "med-paracetamol", medicine_code: "PARA-500", generic_name: "Paracetamol", brand_name: "Dolo-500", strength: "500 mg", dosage_form: "tablet", applicable_routes: ["oral"], default_route: "oral", manufacturer: "Micro Labs", schedule_category: "General", is_active: true, created_at: "2026-12-13T09:00:00+05:30", updated_at: "2026-12-13T09:00:00+05:30" },
  { id: "med-pantoprazole", medicine_code: "PANTO-40", generic_name: "Pantoprazole", brand_name: "Pantocid", strength: "40 mg", dosage_form: "tablet", applicable_routes: ["oral"], default_route: "oral", manufacturer: "Sun Pharma", schedule_category: "General", is_active: true, created_at: "2026-12-13T09:00:00+05:30", updated_at: "2026-12-13T09:00:00+05:30" },
  { id: "med-amoxicillin", medicine_code: "AMOX-500", generic_name: "Amoxicillin", brand_name: "Mox", strength: "500 mg", dosage_form: "capsule", applicable_routes: ["oral"], default_route: "oral", manufacturer: "Cipla", schedule_category: "Prescription", is_active: true, created_at: "2026-12-13T09:00:00+05:30", updated_at: "2026-12-13T09:00:00+05:30" },
];
const pharmacyPrescriptions = [
  { id: "rx-1001", prescription_number: "RX-1001", encounter_id: "enc-1001", encounter_number: "ENC-1001", encounter_status: "draft", patient_id: "pat-ananya", patient_uhid: "LKSH-10021", patient_name: "Ananya Rao", patient_date_of_birth: "1987-05-14", patient_approximate_age: null, patient_sex: "female", doctor_id: "doc-1", department_id: "dept-gen", department_code: "GENMED", department_name_snapshot: "General Medicine", prescribed_by_id: "doc-1", prescribed_by_name: "Dr. K. Sharma", prescriber_name_snapshot: "Dr. K. Sharma", prescriber_registration_number_snapshot: "TSMC-11221", status: "finalized" as const, clinical_instructions: "Take after food and return if symptoms continue.", valid_until: null, finalized_by_id: "doc-1", finalized_by_name: "Dr. K. Sharma", finalized_at: "2026-12-13T09:35:00+05:30", cancelled_by_id: null, cancelled_by_name: null, cancelled_at: null, cancellation_reason: "", version: 1, items: [{ id: "rx-item-1", line_number: 1, medicine_id: "med-paracetamol", medicine_code_snapshot: "PARA-500", medicine_name_snapshot: "Paracetamol", generic_name_snapshot: "Paracetamol", brand_name_snapshot: "Dolo-500", strength_snapshot: "500 mg", dosage_form_snapshot: "tablet", dose: "1", dose_unit: "tablet", route: "oral", frequency: "TID", duration: 3, duration_unit: "days" as const, quantity: "9", instructions: "After food", substitution_allowed: true, created_at: "2026-12-13T09:35:00+05:30", updated_at: "2026-12-13T09:35:00+05:30" }], created_at: "2026-12-13T09:35:00+05:30", updated_at: "2026-12-13T09:35:00+05:30" },
  { id: "rx-1002", prescription_number: "RX-1002", encounter_id: "enc-1002", encounter_number: "ENC-1002", encounter_status: "completed", patient_id: "pat-rahul", patient_uhid: "LKSH-10022", patient_name: "Rahul Kumar", patient_date_of_birth: "1978-11-02", patient_approximate_age: null, patient_sex: "male", doctor_id: "doc-2", department_id: "dept-card", department_code: "CARD", department_name_snapshot: "Cardiology", prescribed_by_id: "doc-2", prescribed_by_name: "Dr. A. Reddy", prescriber_name_snapshot: "Dr. A. Reddy", prescriber_registration_number_snapshot: "TSMC-11742", status: "finalized" as const, clinical_instructions: "Take as directed.", valid_until: null, finalized_by_id: "doc-2", finalized_by_name: "Dr. A. Reddy", finalized_at: "2026-12-13T09:50:00+05:30", cancelled_by_id: null, cancelled_by_name: null, cancelled_at: null, cancellation_reason: "", version: 1, items: [{ id: "rx-item-2", line_number: 1, medicine_id: "med-pantoprazole", medicine_code_snapshot: "PANTO-40", medicine_name_snapshot: "Pantoprazole", generic_name_snapshot: "Pantoprazole", brand_name_snapshot: "Pantocid", strength_snapshot: "40 mg", dosage_form_snapshot: "tablet", dose: "1", dose_unit: "tablet", route: "oral", frequency: "OD", duration: 5, duration_unit: "days" as const, quantity: "5", instructions: "Before breakfast", substitution_allowed: true, created_at: "2026-12-13T09:50:00+05:30", updated_at: "2026-12-13T09:50:00+05:30" }], created_at: "2026-12-13T09:50:00+05:30", updated_at: "2026-12-13T09:50:00+05:30" },
];
const financePayments = [
  { id: "pay-1001", payment_number: "PAY-1001", receipt_number: "RCPT-1001", invoice_id: "inv-1001", invoice_number: "INV-1001", invoice_status: "paid", invoice_balance_due: "0.00", patient_id: "pat-ananya", uhid_label: "LKSH-10021", payment_method: "upi" as const, amount: "450.00", currency: "INR", transaction_reference: "UPI-13DEC-1001", status: "completed" as const, invoice_net_amount_snapshot: "450.00", invoice_balance_before: "450.00", invoice_balance_after: "0.00", refunded_amount: "0.00", pending_refund_amount: "0.00", refundable_remaining: "450.00", notes: "Consultation payment", recorded_by_id: "mock-R-10", recorded_by_name: "Billing Executive", paid_at: "2026-12-13T09:40:00+05:30", created_at: "2026-12-13T09:40:00+05:30" },
  { id: "pay-1002", payment_number: "PAY-1002", receipt_number: "RCPT-1002", invoice_id: "inv-1002", invoice_number: "INV-1002", invoice_status: "paid", invoice_balance_due: "0.00", patient_id: "pat-rahul", uhid_label: "LKSH-10022", payment_method: "cash" as const, amount: "700.00", currency: "INR", transaction_reference: "CASH-1002", status: "completed" as const, invoice_net_amount_snapshot: "700.00", invoice_balance_before: "700.00", invoice_balance_after: "0.00", refunded_amount: "0.00", pending_refund_amount: "0.00", refundable_remaining: "700.00", notes: "Cardiology consultation payment", recorded_by_id: "mock-R-10", recorded_by_name: "Billing Executive", paid_at: "2026-12-13T10:15:00+05:30", created_at: "2026-12-13T10:15:00+05:30" },
];
const financeRefunds: RefundRecord[] = [
  { id: "refund-1001", refund_number: "REF-1001", payment_id: "pay-1002", payment_number: "PAY-1002", receipt_number: "RCPT-1002", payment_amount: "700.00", payment_method: "cash" as const, payment_status: "completed" as const, invoice_id: "inv-1002", invoice_number: "INV-1002", invoice_status: "paid", invoice_balance_due: "0.00", patient_id: "pat-rahul", uhid_label: "LKSH-10022", amount: "100.00", currency: "INR", reason: "Duplicate counter charge", status: "requested" as const, requested_by_id: "mock-R-10", requested_by_name: "Billing Executive", requested_at: "2026-12-13T10:20:00+05:30", approved_by_id: null, approved_by_name: "", approved_at: null, rejected_by_id: null, rejected_by_name: "", rejected_at: null, rejection_reason: "", completed_by_id: null, completed_by_name: "", completed_at: null, refund_method: "" as const, transaction_reference: "", completion_confirmed: false, notes: "Awaiting Finance review", created_at: "2026-12-13T10:20:00+05:30" },
];
const financeSummary = {
  timezone: "IST",
  from_date: "2026-12-13",
  to_date: "2026-12-13",
  currency: "INR",
  gross_collected: "1150.00",
  refunded_total: "0.00",
  net_collected: "1150.00",
  total_collected: "1150.00",
  payment_count: 2,
  refund_count: 0,
  methods: { cash: { amount: "700.00", count: 1 }, card: { amount: "0.00", count: 0 }, upi: { amount: "450.00", count: 1 } },
  refund_methods: { cash: { amount: "0.00", count: 0 }, card: { amount: "0.00", count: 0 }, upi: { amount: "0.00", count: 0 } },
  net_methods: { cash: { amount: "700.00", count: 1 }, card: { amount: "0.00", count: 0 }, upi: { amount: "450.00", count: 1 } },
  refund_adjusted: true,
  note: "Payments received today, after completed refunds.",
};
const hrDemo = {
  designations: [
    { id: "hr-desig-doctor", code: "DOCTOR", name: "Consultant Doctor", department: "dept-gen", department_name: "General Medicine", category: "medical", grade_level: "", description: "Outpatient consultant", is_active: true },
    { id: "hr-desig-nurse", code: "STAFF-NURSE", name: "Staff Nurse", department: "dept-gen", department_name: "General Medicine", category: "nursing", grade_level: "", description: "Clinical nursing", is_active: true },
    { id: "hr-desig-front", code: "FRONT-DESK", name: "Front Desk Executive", department: null, department_name: "", category: "administrative", grade_level: "", description: "Patient reception", is_active: true },
  ],
  employmentTypes: [
    { id: "hr-type-full", code: "FULL_TIME", name: "Full-time", description: "Regular employment", is_active: true },
    { id: "hr-type-contract", code: "CONTRACT", name: "Contract", description: "Fixed-term employment", is_active: true },
  ],
  employees: [
    { id: "hr-emp-1", employee_code: "EMP-1001", full_name: "Dr. K. Sharma", first_name: "K.", last_name: "Sharma", work_email: "k.sharma@lakshmihospital.in", phone: "9876543201", department: "dept-gen", department_code: "GENMED", department_name: "General Medicine", designation: "hr-desig-doctor", designation_name: "Consultant Doctor", employment_type: "hr-type-full", employment_type_name: "Full-time", employment_status: "active", joining_date: "2024-05-01", user: "staff-dr-sharma", user_username: "doctor@gmail", doctor_profile_id: "doc-1", is_active: true },
    { id: "hr-emp-2", employee_code: "EMP-1002", full_name: "Priya Nair", first_name: "Priya", last_name: "Nair", work_email: "priya.nair@lakshmihospital.in", phone: "9876543202", department: "dept-gen", department_code: "GENMED", department_name: "General Medicine", designation: "hr-desig-nurse", designation_name: "Staff Nurse", employment_type: "hr-type-full", employment_type_name: "Full-time", employment_status: "active", joining_date: "2025-02-10", user: null, user_username: null, doctor_profile_id: null, is_active: true },
    { id: "hr-emp-3", employee_code: "EMP-1003", full_name: "Vikram Das", first_name: "Vikram", last_name: "Das", work_email: "vikram.das@lakshmihospital.in", phone: "9876543203", department: "dept-card", department_code: "CARD", department_name: "Cardiology", designation: "hr-desig-front", designation_name: "Front Desk Executive", employment_type: "hr-type-contract", employment_type_name: "Contract", employment_status: "probation", joining_date: "2026-11-01", user: null, user_username: null, doctor_profile_id: null, is_active: true },
  ],
  credentials: [
    { id: "hr-cred-1", employee: "hr-emp-1", employee_code: "EMP-1001", employee_name: "Dr. K. Sharma", department_name: "General Medicine", credential_name: "Medical registration", registration_number: "TSMC-11221", issuing_authority: "TSMC", issued_date: "2021-01-01", expiry_date: "2026-12-28", verification_status: "verified", notes: "Renewal reminder sent." },
  ],
};
const attendanceDemo = {
  overview: { date: "2026-12-13", present_today: 2, late_today: 1, on_leave_today: 0, active_shift_definitions: 2, active_shift_assignments: 3, pending_corrections: 1, geofence: { enabled: false } },
  shifts: [{ id: "shift-day", code: "DAY", name: "Day shift", department: null, department_name: "All departments", start_time: "08:00", end_time: "16:00", is_overnight: false, grace_minutes: 15, break_minutes: 30, standard_hours: "8.00", description: "Regular day shift", is_active: true }],
  records: [
    { id: "att-1", employee: "hr-emp-1", employee_code: "EMP-1001", employee_name: "Dr. K. Sharma", department: "dept-gen", department_name: "General Medicine", attendance_date: "2026-12-13", shift_assignment: "assign-1", shift_name: "Day shift", status: "present", source: "Manual entry", check_in_at: "2026-12-13T08:55:00+05:30", check_out_at: null, worked_minutes: 245, overtime_minutes: 0, remarks: "", created_at: "2026-12-13T08:55:00+05:30" },
    { id: "att-2", employee: "hr-emp-2", employee_code: "EMP-1002", employee_name: "Priya Nair", department: "dept-gen", department_name: "General Medicine", attendance_date: "2026-12-13", shift_assignment: "assign-2", shift_name: "Day shift", status: "late", source: "Manual entry", check_in_at: "2026-12-13T09:18:00+05:30", check_out_at: null, worked_minutes: 222, overtime_minutes: 0, remarks: "Traffic delay", created_at: "2026-12-13T09:18:00+05:30" },
  ],
  assignments: [{ id: "assign-1", employee: "hr-emp-1", employee_code: "EMP-1001", employee_name: "Dr. K. Sharma", shift: "shift-day", shift_code: "DAY", shift_name: "Day shift", start_time: "08:00", end_time: "16:00", department: "dept-gen", department_name: "General Medicine", effective_from: "2026-01-01", effective_to: null, roster_role: "Doctor", status: "active", notes: "" }],
  corrections: [{ id: "corr-1", attendance_record: "att-2", employee_code: "EMP-1002", employee_name: "Priya Nair", attendance_date: "2026-12-13", requested_status: "present", requested_check_in_at: "2026-12-13T09:05:00+05:30", requested_check_out_at: null, reason: "Attendance kiosk delay", status: "pending", review_notes: "" }],
};
const payrollDemo = {
  overview: { eligible_employees_count: 3, active_advances_count: 1, pending_approvals_count: 1, latest_period: { id: "pay-period-1", code: "2026-12", name: "December 2026", status: "open" }, latest_run: { id: "pay-run-1", run_number: "RUN-DEC-01", status: "calculated", employee_count: 3, flagged_count: 0, total_gross: "145000.00", total_deductions: "9800.00", total_net_pay: "135200.00" } },
  periods: [{ id: "pay-period-1", code: "2026-12", name: "December 2026", period_year: 2026, period_month: 12, start_date: "2026-12-01", end_date: "2026-12-31", payment_due_date: "2026-12-31", standard_working_days: 30, status: "open" }],
  runs: [{ id: "pay-run-1", run_number: "RUN-DEC-01", period: "pay-period-1", period_code: "2026-12", period_name: "December 2026", is_adjustment_run: false, status: "calculated", employee_count: 3, flagged_count: 0, total_gross: "145000.00", total_deductions: "9800.00", total_net_pay: "135200.00", total_employer_contributions: "4200.00", rejection_reason: "", notes: "Monthly payroll" , created_at: "2026-12-13T10:30:00+05:30" }],
  records: [{ id: "pay-record-1", payroll_run: "pay-run-1", run_number: "RUN-DEC-01", run_status: "calculated", period: "pay-period-1", period_code: "2026-12", employee: "hr-emp-1", employee_code: "EMP-1001", employee_name: "Dr. K. Sharma", department_name: "General Medicine", designation_name: "Consultant Doctor", payslip_number: "PS-1001", working_days: 30, payable_days: "30", present_days: "30", paid_leave_days: "0", unpaid_leave_days: "0", overtime_hours: "0", night_shifts_count: 0, validation_flags: [], has_blocking_flags: false, earnings_breakdown: { Basic: "75000.00" }, deductions_breakdown: { PF: "1800.00" }, base_salary: "75000.00", gross_earnings: "75000.00", statutory_deductions: "1800.00", other_deductions: "0.00", total_deductions: "1800.00", net_pay: "73200.00", is_paid: false, paid_at: null }],
};
const roleByIdentifier: Record<string, { slug: string; code: string; name: string; identity: "staff" | "patient" }> = {
  "demo.admin": { slug: "administration", code: "R-01", name: "Hospital Administrator", identity: "staff" },
  "demo.director": { slug: "management", code: "R-02", name: "Hospital Director", identity: "staff" },
  "demo.doctor": { slug: "doctor", code: "R-03", name: "Doctor", identity: "staff" },
  "demo.nurse": { slug: "nursing", code: "R-04", name: "Nurse", identity: "staff" },
  "demo.reception": { slug: "reception", code: "R-05", name: "Receptionist", identity: "staff" },
  "demo.pharmacist": { slug: "pharmacy", code: "R-06", name: "Pharmacist", identity: "staff" },
  "demo.labtech": { slug: "laboratory", code: "R-07", name: "Laboratory Technician", identity: "staff" },
  "demo.labapprover": { slug: "laboratory", code: "R-08", name: "Laboratory Approver", identity: "staff" },
  "demo.radiologist": { slug: "radiology", code: "R-09", name: "Radiologist", identity: "staff" },
  "demo.billing": { slug: "billing", code: "R-10", name: "Billing Executive", identity: "staff" },
  "demo.finance": { slug: "finance", code: "R-11", name: "Accountant", identity: "staff" },
  "demo.hr": { slug: "hrms", code: "R-12", name: "HR Manager", identity: "staff" },
  "demo.inventory": { slug: "supply-chain", code: "R-13", name: "Inventory Manager", identity: "staff" },
  "demo.facilities": { slug: "facilities", code: "R-18", name: "Facilities Manager", identity: "staff" },
  "demo.medicalrecords": { slug: "medical-records", code: "R-19", name: "Medical Records Officer", identity: "staff" },
  "demo.quality": { slug: "quality", code: "R-20", name: "Quality Manager", identity: "staff" },
  "demo.emergency": { slug: "emergency", code: "R-17", name: "Emergency Coordinator", identity: "staff" },
  "demo.ipd": { slug: "ipd", code: "R-21", name: "IPD Coordinator", identity: "staff" },
  "demo.icu": { slug: "icu", code: "R-22", name: "ICU Coordinator", identity: "staff" },
  "demo.ot": { slug: "operation-theatre", code: "R-23", name: "OT Coordinator", identity: "staff" },
  "demo.maternity": { slug: "maternity", code: "R-24", name: "Maternity Coordinator", identity: "staff" },
  "demo.bloodbank": { slug: "blood-bank", code: "DEMO-BBK", name: "Blood Bank Staff", identity: "staff" },
  "demo.insurance": { slug: "insurance", code: "DEMO-INS", name: "Insurance Staff", identity: "staff" },
  "demo.patient": { slug: "patient", code: "R-14", name: "Patient", identity: "patient" },
  "demo.auditor": { slug: "administration", code: "R-15", name: "Auditor", identity: "staff" },
  "demo.itadmin": { slug: "administration", code: "R-16", name: "IT Administrator", identity: "staff" },
  "admin@gmail": { slug: "administration", code: "R-01", name: "Hospital Administrator", identity: "staff" },
  "director@gmail": { slug: "management", code: "R-02", name: "Hospital Director", identity: "staff" },
  "doctor@gmail": { slug: "doctor", code: "R-03", name: "Doctor", identity: "staff" },
  "nurse@gmail": { slug: "nursing", code: "R-04", name: "Nurse", identity: "staff" },
  "reception@gmail": { slug: "reception", code: "R-05", name: "Receptionist", identity: "staff" },
  "pharmacist@gmail": { slug: "pharmacy", code: "R-06", name: "Pharmacist", identity: "staff" },
  "labtech@gmail": { slug: "laboratory", code: "R-07", name: "Laboratory Technician", identity: "staff" },
  "labapprover@gmail": { slug: "laboratory", code: "R-08", name: "Laboratory Approver", identity: "staff" },
  "radiologist@gmail": { slug: "radiology", code: "R-09", name: "Radiologist", identity: "staff" },
  "billing@gmail": { slug: "billing", code: "R-10", name: "Billing Executive", identity: "staff" },
  "accountant@gmail": { slug: "finance", code: "R-11", name: "Accountant", identity: "staff" },
  "hr@gmail": { slug: "hrms", code: "R-12", name: "HR Manager", identity: "staff" },
  "inventory@gmail": { slug: "supply-chain", code: "R-13", name: "Inventory Manager", identity: "staff" },
  "facilities@gmail": { slug: "facilities", code: "R-18", name: "Facilities Manager", identity: "staff" },
  "medicalrecords@gmail": { slug: "medical-records", code: "R-19", name: "Medical Records Officer", identity: "staff" },
  "quality@gmail": { slug: "quality", code: "R-20", name: "Quality Manager", identity: "staff" },
  "emergency@gmail": { slug: "emergency", code: "R-17", name: "Emergency Coordinator", identity: "staff" },
  "ipd@gmail": { slug: "ipd", code: "R-21", name: "IPD Coordinator", identity: "staff" },
  "icu@gmail": { slug: "icu", code: "R-22", name: "ICU Coordinator", identity: "staff" },
  "ot@gmail": { slug: "operation-theatre", code: "R-23", name: "OT Coordinator", identity: "staff" },
  "maternity@gmail": { slug: "maternity", code: "R-24", name: "Maternity Coordinator", identity: "staff" },
  "bloodbank@gmail": { slug: "blood-bank", code: "DEMO-BBK", name: "Blood Bank Staff", identity: "staff" },
  "insurance@gmail": { slug: "insurance", code: "DEMO-INS", name: "Insurance Staff", identity: "staff" },
  "patient@gmail": { slug: "patient", code: "R-14", name: "Patient", identity: "patient" },
  "auditor@gmail": { slug: "administration", code: "R-15", name: "Auditor", identity: "staff" },
  "itadmin@gmail": { slug: "administration", code: "R-16", name: "IT Administrator", identity: "staff" },
};
const passwordByIdentifier: Record<string, string> = {};

for (const account of provisionedPreviewAccounts) {
  iamUserDemo.unshift(account.user);
  roleByIdentifier[account.user.username.toLowerCase()] = account.profile;
  passwordByIdentifier[account.user.username.toLowerCase()] = account.password;
}

function saveProvisionedPreviewAccounts() {
  localStorage.setItem(provisionedAccountsKey, JSON.stringify(provisionedPreviewAccounts));
}

const patientPortalDemoProfile = {
  id: "demo-patient-self", uhid: "DEMO-PATIENT-001", first_name: "Demo", middle_name: null, last_name: "Patient", full_name: "Demo Patient", date_of_birth: null, approximate_age: 32, sex: "unspecified", blood_group: null, phone: null, email: null, preferred_language: "en", address_line: null, village: null, mandal: null, district: "Demo District", state: "Andhra Pradesh", pin_code: null, identity_status: "verified", registered_at: "2026-12-01T09:00:00+05:30", registered_at_ist: "01 Dec 2026, 09:00 AM IST",
};
const patientPortalDemoAppointments = [{ id: "demo-appointment-001", appointment_number: "APT-DEMO-1001", appointment_date: "2026-12-15", start_at: "2026-12-15T10:00:00+05:30", end_at: "2026-12-15T10:15:00+05:30", start_at_ist: "15 Dec 2026, 10:00 AM IST", end_at_ist: "15 Dec 2026, 10:15 AM IST", visit_type: "follow_up", booking_source: "patient_portal", status: "confirmed", remarks: "", cancel_reason: "", department_name: "General Medicine", doctor_name: "Demo Doctor", consultation_room_label: "OPD Room 1" }];
const patientPortalDemoQueue = [{ id: "demo-queue-001", token_number: "D-001", sequence_number: 1, queue_date: "2026-12-13", department_name: "General Medicine", doctor_name: "Demo Doctor", counter_label: "OPD Desk 1", status: "waiting", called_at: null, called_at_ist: null, started_at: null, started_at_ist: null, completed_at: null, completed_at_ist: null }];
const patientPortalDemoDoctors = [
  { id: "demo-doctor-001", display_name: "Dr. Asha Rao", department_id: "demo-dept-general", department_name: "General Medicine", specialization_name: "General Medicine", consultation_duration_minutes: 15, consultation_room_label: "OPD Room 1" },
  { id: "demo-doctor-002", display_name: "Dr. Meera Reddy", department_id: "demo-dept-cardio", department_name: "Cardiology", specialization_name: "Cardiology", consultation_duration_minutes: 20, consultation_room_label: "OPD Room 3" },
  { id: "demo-doctor-003", display_name: "Dr. Naveen Kumar", department_id: "demo-dept-pediatrics", department_name: "Pediatrics", specialization_name: "Pediatrics", consultation_duration_minutes: 15, consultation_room_label: "OPD Room 5" },
];
const patientPortalDemoSlots = [{ schedule_id: "demo-schedule-general", start_at: "2026-12-16T10:00:00+05:30", end_at: "2026-12-16T10:15:00+05:30", start_ist: "10:00 AM", end_ist: "10:15 AM", status: "available", remaining_capacity: 1 }];
const patientPortalDemoSlotsByDoctor: Record<string, typeof patientPortalDemoSlots> = {
  "demo-doctor-001": patientPortalDemoSlots,
  "demo-doctor-002": [{ schedule_id: "demo-schedule-cardio", start_at: "2026-12-16T11:00:00+05:30", end_at: "2026-12-16T11:20:00+05:30", start_ist: "11:00 AM", end_ist: "11:20 AM", status: "available", remaining_capacity: 1 }],
  "demo-doctor-003": [{ schedule_id: "demo-schedule-pediatrics", start_at: "2026-12-16T12:00:00+05:30", end_at: "2026-12-16T12:15:00+05:30", start_ist: "12:00 PM", end_ist: "12:15 PM", status: "available", remaining_capacity: 1 }],
};
const patientPortalDemoSlotTimes: Record<string, string[]> = {
  "demo-doctor-001": ["09:00", "10:30", "12:00", "14:00", "15:30"],
  "demo-doctor-002": ["09:30", "11:00", "13:00", "14:30", "16:00"],
  "demo-doctor-003": ["09:00", "10:30", "12:00", "14:00", "15:30"],
};
function getPatientPortalDemoSlots(doctorId: string, dateIst: string) {
  const doctor = patientPortalDemoDoctors.find((item) => item.id === doctorId) ?? patientPortalDemoDoctors[0];
  const schedule = patientPortalDemoSlotsByDoctor[doctor.id] ?? patientPortalDemoSlots;
  const times = patientPortalDemoSlotTimes[doctor.id] ?? ["09:00", "10:30", "12:00", "14:00", "15:30"];
  return times.map((time, index) => {
    const start = new Date(`${dateIst}T${time}:00+05:30`);
    const end = new Date(start.getTime() + doctor.consultation_duration_minutes * 60_000);
    const timeLabel = (value: Date) => value.toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit", hour12: true });
    return {
      schedule_id: schedule[0]?.schedule_id ?? `demo-schedule-${doctor.id}`,
      start_at: start.toISOString(),
      end_at: end.toISOString(),
      start_ist: timeLabel(start),
      end_ist: timeLabel(end),
      status: "available" as const,
      remaining_capacity: 1,
      demo_slot_id: `${doctor.id}-${dateIst}-${index + 1}`,
    };
  });
}
const patientPortalDemoCoverage = { payer_name: "Cedar Mutual Health (Demo)", plan_name: "Silver Family Demo Plan", policy_number: "POL-DEMO-3001", member_id: "MEM-DEMO-001", status: "active (demo only)", valid_from: "2026-01-01", valid_to: "2026-12-31", coverage_limit_inr: "500000.00", note: "Synthetic demo coverage only. This is not an eligibility check, approval, or payment guarantee." };
const patientPortalDemoHealthProgress = [
  { id: "progress-demo-004", occurred_at: "2026-12-14T10:30:00+05:30", category: "Follow-up", title: "Demo recovery check", summary: "Sample follow-up note: patient reports improved energy; continue the clinician's documented plan and return for the listed review. No real clinical decision is represented.", provider: "Dr. Asha Rao", status: "completed" },
  { id: "progress-demo-005", occurred_at: "2026-12-13T09:20:00+05:30", category: "Treatment", title: "Demo treatment plan reviewed", summary: "The sample consultation includes hydration guidance, a finalized prescription record, and follow-up instructions. Review the Prescription section for the synthetic medication list.", provider: "Dr. Asha Rao", status: "documented" },
  { id: "progress-demo-006", occurred_at: "2026-12-12T12:15:00+05:30", category: "Billing", title: "Demo visit charge recorded", summary: "Sample outpatient consultation charge: ₹650.00. This demo amount is not an invoice or a payable balance; use Bills & Receipts for finalized billing records.", provider: "Demo Billing", status: "sample only" },
  { id: "progress-demo-001", occurred_at: "2026-12-13T09:00:00+05:30", category: "Consultation", title: "General Medicine follow-up", summary: "Demo visit recorded; finalized prescription is available in Prescriptions.", provider: "Dr. Asha Rao", status: "completed" },
  { id: "progress-demo-002", occurred_at: "2026-12-12T09:00:00+05:30", category: "Laboratory", title: "Demo blood count", summary: "A released demo result is available in Laboratory Reports.", provider: "Demo Laboratory", status: "released" },
  { id: "progress-demo-003", occurred_at: "2026-12-12T11:00:00+05:30", category: "Radiology", title: "Demo chest imaging", summary: "A released demo report is available in Radiology Reports.", provider: "Demo Radiology", status: "released" },
];
const patientPortalDemoContactRequests: Array<{ id: string; reference: string; patient_uhid: string; patient_name: string; category: string; message: string; status: "received" | "under_review" | "resolved"; created_at: string; created_at_ist: string }> = [];
const patientPortalDemoPrescriptions = [{ id: "demo-prescription-001", prescription_number: "RX-DEMO-1001", status: "finalized", prescriber_name_snapshot: "Demo Doctor", department_name_snapshot: "General Medicine", clinical_instructions: "Demo prescription record.", valid_until: "2027-01-13", finalized_at: "2026-12-13T09:00:00+05:30", finalized_at_ist: "13 Dec 2026, 09:00 AM IST", items: [{ id: "demo-prescription-item-001", line_number: 1, medicine_name_snapshot: "Demo medicine", generic_name_snapshot: "Demo generic", strength_snapshot: "500 mg", dosage_form_snapshot: "tablet", dose: "1", dose_unit: "tablet", route: "oral", frequency: "once daily", duration: 3, duration_unit: "days", instructions: "Demo only." }] }];
const patientPortalDemoLabs = [{ id: "demo-lab-report-001", report_number: "LAB-DEMO-1001", order_number: "LAB-ORDER-DEMO-1001", encounter_id: null, status: "released", released_at: "2026-12-12T09:00:00+05:30", release_date_ist: "12 Dec 2026, 09:00 AM IST", results: [{ result_id: "demo-lab-result-001", test_code: "DEMO-CBC", test_name: "Demo blood count", result_value: "Demo result", numeric_value: null, unit: "", reference_range: {}, abnormal_flag: "", is_critical: false, entered_at: "2026-12-12T08:45:00+05:30" }] }];
const patientPortalDemoRadiology = [{ id: "00000000-0000-4000-8000-000000000101", report_number: "RAD-DEMO-1001", order_number: "RAD-ORDER-DEMO-1001", procedure: "Demo chest imaging", modality: "X-ray", released_at: "2026-12-12T11:00:00+05:30", version: 1 }];
const patientPortalDemoInvoices = [{ id: "demo-invoice-001", invoice_number: "INV-DEMO-1001", invoice_type: "OPD", gross_amount: "1500.00", discount_amount: "0.00", tax_amount: "0.00", net_amount: "1500.00", balance_due: "500.00", currency: "INR", status: "part_paid", finalized_at: "2026-12-12T10:00:00+05:30", finalized_at_ist: "12 Dec 2026, 10:00 AM IST", items: [{ id: "demo-invoice-item-001", line_number: 1, service_code: "DEMO-CONSULT", description: "Demo consultation", quantity: "1", unit_price: "1500.00", discount_amount: "0.00", tax_amount: "0.00", net_amount: "1500.00" }] }];
const patientPortalDemoPayments = [{ id: "demo-payment-001", payment_number: "PAY-DEMO-1001", receipt_number: "RCP-DEMO-1001", invoice_id: "demo-invoice-001", invoice_number: "INV-DEMO-1001", payment_method: "upi", amount: "1000.00", currency: "INR", status: "completed", paid_at: "2026-12-12T10:05:00+05:30", paid_at_ist: "12 Dec 2026, 10:05 AM IST", notes: "Demo payment record." }];
function requirePatientDemoSession() {
  const session = activeSession();
  if (!session || session.profile.identity !== "patient" || session.active_slug !== "patient") {
    throw { error: { code: "PATIENT_PORTAL_FORBIDDEN", message: "Sign in to your own patient demo account." } };
  }
  return session;
}function requireReceptionDemoSession() {
  const session = activeSession();
  if (!session || session.profile.identity !== "staff" || session.active_slug !== "reception") {
    throw { error: { code: "RECEPTION_DEMO_FORBIDDEN", message: "Sign in to the Reception demo workspace." } };
  }
  return session;
}
function activeSession() { const raw = localStorage.getItem(mockSessionKey); return raw ? JSON.parse(raw) as { username: string; profile: typeof roleByIdentifier[string]; active_slug?: string } : null; }
function activeProfile(session: NonNullable<ReturnType<typeof activeSession>>) {
  return session.profile.slug === "pharmacy" && session.active_slug === "billing"
    ? roleByIdentifier["demo.billing"]
    : session.profile;
}

export async function mockApiRequest<T>(path: string, options: RequestInit = {}): Promise<ApiSuccessEnvelope<T>> {
  const now = new Date().toISOString();
  const [route] = path.split("?");
  const method = (options.method || "GET").toUpperCase();
  let data: unknown = path === "/auth/portals/" ? [] : null;
  if (route.startsWith("/patient/")) {
    requirePatientDemoSession();
    if (method === "GET" && route === "/patient/overview/") {
      data = { profile: patientPortalDemoProfile, upcoming_appointments_count: patientPortalDemoAppointments.filter((item) => item.status === "confirmed" || item.status === "requested").length, active_queue_tokens_count: patientPortalDemoQueue.length, finalized_prescriptions_count: patientPortalDemoPrescriptions.length, finalized_invoices_count: patientPortalDemoInvoices.length, outstanding_balance_inr: "500.00", payments_count: patientPortalDemoPayments.length, total_paid_inr: "1000.00", latest_appointment: patientPortalDemoAppointments[0] ?? null, active_queue_token: patientPortalDemoQueue[0] ?? null };
    } else if (method === "GET" && route === "/patient/me/") data = patientPortalDemoProfile;
    else if (method === "GET" && route === "/patient/doctors/") data = patientPortalDemoDoctors;
    else if (method === "GET" && route === "/patient/availability/") {
      const query = new URLSearchParams(path.split("?")[1] ?? "");
      const doctor = patientPortalDemoDoctors.find((item) => item.id === query.get("doctor_id")) ?? patientPortalDemoDoctors[0];
      const dateIst = query.get("date") ?? "2026-12-16";
      data = { doctor_id: doctor.id, doctor_name: doctor.display_name, department_id: doctor.department_id, department_name: doctor.department_name, date_ist: dateIst, timezone: "Asia/Kolkata", slots: getPatientPortalDemoSlots(doctor.id, dateIst) };
    } else if (method === "GET" && route === "/patient/appointments/") data = patientPortalDemoAppointments;
    else if (method === "POST" && route === "/patient/appointments/") {
      const payload = JSON.parse(String(options.body || "{}")) as { doctor_id?: string; start_at?: string; end_at?: string; visit_type?: string; remarks?: string };
      if (!patientPortalDemoDoctors.some((doctor) => doctor.id === payload.doctor_id) || !payload.start_at) throw { error: { code: "INVALID_DEMO_APPOINTMENT", message: "Choose an available demo slot." } };
      const created = { id: `demo-appointment-${Date.now()}`, appointment_number: `APT-DEMO-${Date.now()}`, appointment_date: payload.start_at.slice(0, 10), start_at: payload.start_at, end_at: payload.end_at ?? payload.start_at, start_at_ist: new Date(payload.start_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }), end_at_ist: new Date(payload.end_at ?? payload.start_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }), visit_type: payload.visit_type ?? "new", booking_source: "patient_portal", status: "requested", remarks: payload.remarks ?? "", cancel_reason: "", department_name: (patientPortalDemoDoctors.find((doctor) => doctor.id === payload.doctor_id) ?? patientPortalDemoDoctors[0]).department_name, doctor_name: (patientPortalDemoDoctors.find((doctor) => doctor.id === payload.doctor_id) ?? patientPortalDemoDoctors[0]).display_name, consultation_room_label: (patientPortalDemoDoctors.find((doctor) => doctor.id === payload.doctor_id) ?? patientPortalDemoDoctors[0]).consultation_room_label ?? "" };
      patientPortalDemoAppointments.unshift(created); data = created;
    } else if (method === "POST" && /^\/patient\/appointments\/[^/]+\/cancel\/$/.test(route)) {
      const appointmentId = route.split("/").filter(Boolean)[2];
      const appointment = patientPortalDemoAppointments.find((item) => item.id === appointmentId);
      if (!appointment || !["requested", "confirmed"].includes(appointment.status)) throw { error: { code: "APPOINTMENT_NOT_CANCELLABLE", message: "This demo appointment cannot be cancelled." } };
      const payload = JSON.parse(String(options.body || "{}")) as { reason?: string };
      appointment.status = "cancelled"; appointment.cancel_reason = payload.reason ?? "Cancelled in patient demo."; data = appointment;
    } else if (method === "GET" && route === "/patient/queue-status/") data = patientPortalDemoQueue;
    else if (method === "GET" && route === "/patient/prescriptions/") data = patientPortalDemoPrescriptions;
    else if (method === "GET" && route === "/patient/lab-reports/") data = patientPortalDemoLabs;
    else if (method === "GET" && route === "/patient/radiology-reports/") data = patientPortalDemoRadiology;
    else if (method === "GET" && route === "/patient/invoices/") data = patientPortalDemoInvoices;
    else if (method === "GET" && route === "/patient/payments/") data = patientPortalDemoPayments;
    else if (method === "GET" && route === "/patient/insurance/") data = patientPortalDemoCoverage;
    else if (method === "GET" && route === "/patient/health-progress/") data = patientPortalDemoHealthProgress;
    else if (method === "GET" && route === "/patient/contact-requests/") data = patientPortalDemoContactRequests.filter((request) => request.patient_uhid === patientPortalDemoProfile.uhid);
    else if (method === "POST" && route === "/patient/contact-requests/") {
      const payload = JSON.parse(String(options.body || "{}")) as { category?: string; message?: string };
      const message = payload.message?.trim() ?? "";
      if (!message || message.length > 1000) throw { error: { code: "INVALID_CONTACT_REQUEST", message: "Enter a message up to 1000 characters." } };
      const createdAt = new Date().toISOString();
      const request = { id: `demo-contact-${Date.now()}`, reference: `REC-DEMO-${Date.now()}`, patient_uhid: patientPortalDemoProfile.uhid, patient_name: patientPortalDemoProfile.full_name, category: payload.category ?? "other", message, status: "received" as const, created_at: createdAt, created_at_ist: new Date(createdAt).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }) };
      patientPortalDemoContactRequests.unshift(request); data = request;
    }
    else if (method === "GET" && /\/pdf\/$/.test(route)) {
      const recordId = route.split("/").filter(Boolean).at(-2);
      const allowedIds = [...patientPortalDemoPrescriptions, ...patientPortalDemoLabs, ...patientPortalDemoRadiology, ...patientPortalDemoInvoices, ...patientPortalDemoPayments].map((item) => item.id);
      if (!recordId || !allowedIds.includes(recordId)) throw { error: { code: "PATIENT_DOCUMENT_NOT_FOUND", message: "Released demo document not found." } };
      data = { allowed: true };
    }
  }
  if (route.startsWith("/reception/patient-contact-requests/")) {
    requireReceptionDemoSession();
    if (method === "GET" && route === "/reception/patient-contact-requests/") data = patientPortalDemoContactRequests;
    else if (method === "POST" && /^\/reception\/patient-contact-requests\/[^/]+\/acknowledge\/$/.test(route)) {
      const requestId = route.split("/").filter(Boolean)[2];
      const request = patientPortalDemoContactRequests.find((item) => item.id === requestId);
      if (!request) throw { error: { code: "CONTACT_REQUEST_NOT_FOUND", message: "The demo contact request was not found." } };
      if (request.status === "received") request.status = "under_review";
      data = request;
    }
  }
  if (method === "GET" && route === "/patients/") data = receptionDemo.patients;
  else if (method === "GET" && /^\/patients\/[^/]+\/$/.test(route)) {
    const patientId = route.split("/").filter(Boolean)[1];
    const patient = receptionDemo.patients.find((entry) => entry.id === patientId) ?? receptionDemo.patients[0];
    data = {
      ...patient,
      middle_name: null,
      gender_identity: null,
      blood_group: "O+",
      mobile_secondary: null,
      preferred_language: "en",
      address_line: null,
      address_line_2: null,
      mandal: null,
      state: "Andhra Pradesh",
      pin_code: "500049",
      registration_source: "counter",
      is_assisted_registration: false,
      shared_phone_belongs_to: null,
      referral_source_type: "self",
      referring_party_name: null,
      referring_contact: null,
      referral_notes: null,
      guardians: [],
      emergency_contacts: [],
      consents: [],
      identifiers: [],
    };
  }
  else if (method === "PATCH" && /^\/patients\/[^/]+\/$/.test(route)) {
    const patientId = route.split("/").filter(Boolean)[1];
    const patient = receptionDemo.patients.find((entry) => entry.id === patientId) ?? receptionDemo.patients[0];
    const payload = JSON.parse(String(options.body || "{}")) as Record<string, unknown>;
    data = { ...patient, ...payload, full_name: `${String(payload.first_name ?? patient.first_name)}${payload.last_name ? ` ${String(payload.last_name)}` : patient.last_name ? ` ${patient.last_name}` : ""}`, middle_name: null, gender_identity: null, blood_group: "O+", mobile_secondary: null, preferred_language: "en", address_line: null, address_line_2: null, mandal: null, state: "Andhra Pradesh", pin_code: "500049", registration_source: "counter", guardians: [], emergency_contacts: [], consents: [], identifiers: [] };
  }
  else if (method === "GET" && route === "/prescriptions/medicines/") data = pharmacyMedicines;
  else if (method === "GET" && route === "/prescriptions/encounters/") data = doctorDemo;
  else if (method === "GET" && route === "/prescriptions/") {
    const status = new URLSearchParams(path.split("?")[1] ?? "").get("status");
    data = status ? pharmacyPrescriptions.filter((prescription) => prescription.status === status) : pharmacyPrescriptions;
  }
  else if (method === "GET" && route === "/billing/charges/") data = [];
  else if (method === "GET" && route === "/billing/reconciliation/rejected/") data = [];
  else if (method === "GET" && route === "/billing/invoices/") data = [];
  else if (method === "POST" && /^\/payments\/refunds\/[^/]+\/approve\/$/.test(route)) {
    const refundId = route.split("/").filter(Boolean)[2];
    const refund = financeRefunds.find((entry) => entry.id === refundId) ?? financeRefunds[0];
    refund.status = "approved";
    refund.approved_by_id = "mock-R-11";
    refund.approved_by_name = "Accountant";
    refund.approved_at = now;
    refund.notes = "Approved by Finance.";
    data = refund;
  }
  else if (method === "POST" && /^\/payments\/refunds\/[^/]+\/reject\/$/.test(route)) {
    const refundId = route.split("/").filter(Boolean)[2];
    const refund = financeRefunds.find((entry) => entry.id === refundId) ?? financeRefunds[0];
    const payload = JSON.parse(String(options.body || "{}")) as { rejection_reason?: string };
    refund.status = "rejected";
    refund.rejected_by_id = "mock-R-11";
    refund.rejected_by_name = "Accountant";
    refund.rejected_at = now;
    refund.rejection_reason = payload.rejection_reason || "Not approved";
    refund.notes = "Reviewed by Finance.";
    data = refund;
  }
  else if (method === "GET" && route === "/payments/refunds/") data = financeRefunds;
  else if (method === "GET" && route === "/payments/collections/summary/") data = financeSummary;
  else if (method === "GET" && route === "/payments/") data = financePayments;
  else if (method === "GET" && route === "/hr/overview/") data = { total_employees: 3, active_employees: 2, on_probation: 1, on_leave: 0, expiring_credentials_30d: 1, pending_onboarding: 1, open_recruitments: 2, department_headcount: [{ department_code: "GENMED", department_name: "General Medicine", count: 2 }, { department_code: "CARD", department_name: "Cardiology", count: 1 }] };
  else if (method === "GET" && route === "/hr/designations/") data = hrDemo.designations;
  else if (method === "GET" && route === "/hr/employment-types/") data = hrDemo.employmentTypes;
  else if (method === "GET" && route === "/hr/credentials/expiring/") data = hrDemo.credentials;
  else if (method === "GET" && route === "/hr/employees/") data = hrDemo.employees;
  else if (method === "GET" && route === "/attendance/overview/") data = attendanceDemo.overview;
  else if (method === "GET" && route === "/attendance/records/") data = attendanceDemo.records;
  else if (method === "GET" && route === "/attendance/shifts/") data = attendanceDemo.shifts;
  else if (method === "GET" && route === "/attendance/shift-assignments/") data = attendanceDemo.assignments;
  else if (method === "GET" && route === "/attendance/corrections/") data = attendanceDemo.corrections;
  else if (method === "GET" && route === "/attendance/reports/monthly/") data = { month: "2026-12", start_date: "2026-12-01", end_date: "2026-12-31", rows: [{ employee_id: "hr-emp-1", employee_code: "EMP-1001", employee_name: "Dr. K. Sharma", department_name: "General Medicine", total_days: 13, present_days: 12, late_days: 1, half_days: 0, absent_days: 0, on_leave_days: 0, holiday_days: 0, week_off_days: 0, on_duty_days: 0, total_worked_minutes: 5760, total_overtime_minutes: 0, approved_leave_records: [] }], approved_leave_records: [] };
  else if (method === "GET" && route === "/payroll/overview/") data = payrollDemo.overview;
  else if (method === "GET" && route === "/payroll/periods/") data = payrollDemo.periods;
  else if (method === "GET" && route === "/payroll/runs/") data = payrollDemo.runs;
  else if (method === "GET" && route === "/payroll/records/") data = payrollDemo.records;
  else if (method === "GET" && ["/payroll/components/", "/payroll/structures/", "/payroll/statutory-configs/", "/payroll/profiles/", "/payroll/compensations/", "/payroll/deductions/", "/payroll/accounting-batches/"].includes(route)) data = [];
  else if (method === "GET" && route.startsWith("/emr/patients/") && route.endsWith("/allergies/")) data = [];
  else if (method === "GET" && route.startsWith("/emr/encounters/") && (route.endsWith("/diagnoses/") || route.endsWith("/notes/"))) data = [];
  else if (method === "GET" && route === "/radiology/procedures/") data = [{ id: "rad-xray-chest", code: "XR-CHEST", name: "Chest X-ray", modality: "XRAY", is_active: true }];
  else if (method === "GET" && route === "/radiology/orders/") data = [
    { id: "rad-1001", order_number: "RAD-2026-1001", patient_name: "Ananya Rao", procedure_name: "Chest X-ray", priority: "Routine", status: "Scheduled", scheduled_for: "2026-12-13T10:30:00+05:30" },
    { id: "rad-1002", order_number: "RAD-2026-1002", patient_name: "Rahul Kumar", procedure_name: "Abdominal ultrasound", priority: "Urgent", status: "Report pending", scheduled_for: "2026-12-13T11:15:00+05:30" },
  ];
  else if (method === "POST" && route === "/radiology/orders/") data = { id: `rad-${Date.now()}`, order_number: "RAD-2026-1001" };
  else if (method === "GET" && route === "/nursing/assessments/") data = nursingDemo;
  else if (method === "GET" && route === "/nursing/worklist/") data = [];
  else if (method === "GET" && route === "/insurance/demo/claims/") data = insuranceDemoClaims;
  else if (method === "GET" && route === "/insurance/demo/authorizations/") data = insuranceDemoAuthorizations;
  else if (method === "POST" && route === "/insurance/demo/claims/") data = createInsuranceDemoClaim();
  else if (method === "POST" && /^\/insurance\/demo\/authorizations\/[^/]+\/actions\/$/.test(route)) {
    const reference = decodeURIComponent(route.split("/").filter(Boolean)[3]);
    const payload = JSON.parse(String(options.body || "{}")) as { outcome?: InsurancePayerOutcome };
    if (!payload.outcome) throw { error: { code: "AUTHORIZATION_OUTCOME_REQUIRED", message: "A demo authorization outcome is required." } };
    data = recordInsuranceDemoAuthorizationResponse(reference, payload.outcome);
  }
  else if (method === "POST" && /^\/insurance\/demo\/claims\/[^/]+\/actions\/$/.test(route)) {
    const claimId = decodeURIComponent(route.split("/").filter(Boolean)[3]);
    const payload = JSON.parse(String(options.body || "{}")) as { action?: InsuranceClaimAction; outcome?: InsurancePayerOutcome };
    if (!payload.action) throw { error: { code: "CLAIM_ACTION_REQUIRED", message: "A demo claim action is required." } };
    data = actOnInsuranceDemoClaim(claimId, payload.action, payload.outcome);
  }  else if (method === "GET" && route === "/blood-bank/demo-workflow/") data = getBloodDemoWorkflow();
  else if (method === "POST" && route === "/blood-bank/demo-workflow/actions/") {
    const payload = JSON.parse(String(options.body || "{}")) as { action?: BloodDemoAction };
    if (!payload.action) throw { error: { code: "DEMO_ACTION_REQUIRED", message: "A demo action is required." } };
    data = runBloodDemoAction(payload.action);
  }
  else if (method === "GET" && route === "/blood-bank/units/") data = getBloodDemoUnits();
  else if (method === "GET" && (route === "/blood-bank/requests/" || (route.startsWith("/blood-bank/encounters/") && route.endsWith("/requests/")))) data = bloodDemo;
  else if (method === "POST" && (route === "/blood-bank/requests/" || (route.startsWith("/blood-bank/encounters/") && route.endsWith("/requests/")))) {
    const payload = JSON.parse(String(options.body || "{}")) as { component?: string; quantity?: number; indication?: string; priority?: "routine" | "urgent" };
    const created = { id: `blood-${Date.now()}`, patient_uhid: "LKSH-10021", encounter_number: "ENC-1001", clinician: "Dr. K. Sharma", component: payload.component || "Requested component", quantity: payload.quantity || 1, indication: payload.indication || "Clinical review requested.", priority: payload.priority || "routine", created_at: now };
    bloodDemo.unshift(created);
    data = created;
  }
  else if (method === "GET" && (route === "/opd/worklist/" || route === "/opd/encounters/")) data = doctorDemo;
  else if (method === "GET" && route.startsWith("/opd/encounters/")) data = doctorDemo.find((entry) => entry.id === route.split("/").filter(Boolean)[2]) ?? doctorDemo[0];
  else if (method === "GET" && route === "/appointments/") data = receptionDemo.appointments;
  else if (method === "GET" && route === "/appointments/doctors/") data = receptionDemo.doctors;
  else if (method === "GET" && route === "/appointments/doctors/eligible-staff/") data = receptionDemo.staff;
  else if (method === "GET" && route === "/appointments/availability/") {
    const doctorId = new URLSearchParams(path.split("?")[1] ?? "").get("doctor_id") ?? "doc-1";
    const doctor = receptionDemo.doctors.find((entry) => entry.id === doctorId) ?? receptionDemo.doctors[0];
    data = { doctor_id: doctor.id, doctor_name: doctor.display_name, department_id: doctor.department_id, department_name: doctor.department_name, date_ist: "2026-12-13", timezone: "Asia/Kolkata", slots: [
      { schedule_id: doctor.id === "doc-1" ? "sch-1" : "sch-2", start_at: "2026-12-13T10:30:00+05:30", end_at: "2026-12-13T10:45:00+05:30", start_ist: "10:30", end_ist: "10:45", status: "available", remaining_capacity: 1 },
      { schedule_id: doctor.id === "doc-1" ? "sch-1" : "sch-2", start_at: "2026-12-13T11:00:00+05:30", end_at: "2026-12-13T11:15:00+05:30", start_ist: "11:00", end_ist: "11:15", status: "available", remaining_capacity: 1 },
    ] };
  }
  else if (method === "GET" && route.startsWith("/appointments/doctors/") && route.endsWith("/schedules/")) {
    const doctorId = route.split("/").filter(Boolean)[2];
    data = receptionDemo.schedules.filter((schedule) => schedule.doctor_id === doctorId);
  }
  else if (method === "GET" && route === "/queue/tokens/") {
    const status = new URLSearchParams(path.split("?")[1] ?? "").get("status");
    data = status ? receptionDemo.tokens.filter((token) => token.status === status) : receptionDemo.tokens;
  }
  else if (method === "GET" && route === "/queue/display/") {
    const activeTokens = receptionDemo.tokens.filter((token) => ["waiting", "called", "recalled", "in_service"].includes(token.status));
    data = {
      department_id: "all",
      department_code: "OPD",
      department_name: "Today's queue",
      queue_date: "2026-12-13",
      timezone: "Asia/Kolkata",
      tokens: activeTokens.map((token) => ({
        id: token.id,
        token_number: token.token_number,
        display_token: token.display_token,
        status: token.status,
        priority: token.priority,
        counter_label: token.counter_label,
        updated_at: token.updated_at,
      })),
    };
  }
  else if (method === "GET" && route === "/admin/departments/") data = adminDemo.departments;
  else if (method === "POST" && route === "/admin/departments/") {
    const payload = JSON.parse(String(options.body || "{}")) as { code?: string; name?: string; is_clinical?: boolean; allows_appointments?: boolean };
    const created = { id: `dept-${Date.now()}`, code: payload.code || "NEW", name: payload.name || "New department", is_clinical: Boolean(payload.is_clinical), allows_appointments: Boolean(payload.allows_appointments), specializations: [], is_active: true };
    adminDemo.departments.push(created);
    data = created;
  }
  else if (method === "PATCH" && route.startsWith("/admin/departments/")) {
    const id = route.split("/").filter(Boolean).at(-1);
    const current = adminDemo.departments.find((department) => department.id === id);
    if (!current) throw { error: { message: "Demo department was not found.", code: "NOT_FOUND" } };
    const payload = JSON.parse(String(options.body || "{}")) as Partial<typeof current>;
    Object.assign(current, payload);
    data = current;
  }
  else if (method === "GET" && route === "/admin/specializations/") data = adminDemo.specializations;
  else if (method === "GET" && route === "/admin/service-catalog/") data = adminDemo.services;
  else if (method === "GET" && route === "/admin/tariffs/") data = adminDemo.tariffs;
  else if (method === "GET" && route === "/admin/document-sequences/") data = adminDemo.sequences;
  else if (method === "GET" && route === "/iam/roles/") data = adminDemo.roles;
  else if (method === "GET" && route === "/iam/workspaces/") data = iamWorkspaceDemo;
  else if (method === "GET" && route === "/iam/users/") data = iamUserDemo;
  else if (method === "POST" && route === "/iam/users/") {
    const payload = JSON.parse(String(options.body || "{}")) as { username?: string; first_name?: string; last_name?: string; email?: string | null; phone?: string | null; initial_password?: string; role_id?: string; workspace_id?: string };
    if (!payload.username || !payload.first_name || !payload.initial_password || !payload.role_id || !payload.workspace_id) throw { error: { code: "VALIDATION_ERROR", message: "Account, password, role, and workspace are required." } };
    if (iamUserDemo.some((user) => user.username.toLowerCase() === payload.username!.toLowerCase())) throw { error: { code: "CONFLICT", message: "A user with this username already exists." } };
    const role = adminDemo.roles.find((item) => item.id === payload.role_id);
    const workspace = iamWorkspaceDemo.find((item) => item.id === payload.workspace_id);
    if (!role || !workspace) throw { error: { code: "VALIDATION_ERROR", message: "Selected role or workspace is not available." } };
    const created = { id: `user-${Date.now()}`, username: payload.username, email: payload.email || null, phone: payload.phone || null, first_name: payload.first_name, last_name: payload.last_name || "", identity_type: "staff" as const, account_state: "active", is_active: true, last_login_at: null, created_at: now };
    iamUserDemo.unshift(created);
    const identifier = payload.username.toLowerCase();
    const profile = { slug: workspace.slug, code: role.code, name: role.name, identity: "staff" as const };
    roleByIdentifier[identifier] = profile;
    passwordByIdentifier[identifier] = payload.initial_password;
    provisionedPreviewAccounts.unshift({ user: created, password: payload.initial_password, profile });
    saveProvisionedPreviewAccounts();
    data = created;
  }
  else if (method === "POST" && /^\/iam\/users\/[^/]+\/roles\/$/.test(route)) data = { id: `role-assignment-${Date.now()}` };
  else if (method === "POST" && /^\/iam\/users\/[^/]+\/roles\/[^/]+\/workspaces\/$/.test(route)) data = { id: `workspace-grant-${Date.now()}` };
  else if (method === "GET" && route === "/iam/permissions/") data = adminDemo.permissions;
  else if (method === "GET" && route === "/audit/events/") data = adminDemo.audit;
  else if (method === "GET" && route === "/admin/tariffs/resolve/") data = adminDemo.tariffs[0];
  else if (path === "/auth/portals/") data = [];
  else if (path === "/auth/unified-login/" || path === "/auth/login/") {
    const body = JSON.parse(String(options.body || "{}")) as { identifier?: string; username?: string; password?: string };
    const username = body.identifier || body.username || "";
    const normalizedIdentifier = username.toLowerCase();
    const profile = roleByIdentifier[normalizedIdentifier] ?? roleByIdentifier[normalizedIdentifier.replace(/@gmail\.com$/, "@gmail")];
    if (!profile || body.password !== (passwordByIdentifier[normalizedIdentifier] ?? "Demo@123")) throw { error: { message: "Invalid demonstration credentials.", code: "INVALID_CREDENTIALS" } };
    localStorage.setItem(mockSessionKey, JSON.stringify({ username, profile, active_slug: profile.slug }));
    data = { user: { id: `mock-${profile.code}`, username, full_name: profile.name, identity_type: profile.identity }, active_workspace: { grant_id: `mock-${profile.code}`, slug: profile.slug, name: profile.name, portal_index: 0, audience: profile.identity === "patient" ? "patient" : "staff", role_code: profile.code } };
  } else if (path === "/auth/me/") {
    const session = activeSession();
    if (!session) throw { error: { message: "Sign in required.", code: "AUTH_REQUIRED" } };
    const profile = activeProfile(session);
    data = { id: `mock-${profile.code}`, username: session.username, full_name: profile.name, identity_type: profile.identity, active_workspace: { grant_id: `mock-${profile.code}`, slug: profile.slug, name: profile.name, portal_index: 0, audience: profile.identity === "patient" ? "patient" : "staff", role_code: profile.code } };
  } else if (path === "/auth/workspaces/") {
    const session = activeSession();
    data = session ? [
      { grant_id: `mock-${session.profile.code}`, workspace_slug: session.profile.slug, workspace_name: session.profile.name, portal_index: 0, role_code: session.profile.code, department_id: null },
      ...(session.profile.slug === "pharmacy" ? [{ grant_id: "mock-R-10", workspace_slug: "billing", workspace_name: "Billing", portal_index: 0, role_code: "R-10", department_id: null }] : []),
    ] : [];
  } else if (path === "/auth/workspaces/select/") {
    const session = activeSession();
    const body = JSON.parse(String(options.body || "{}")) as { grant_id?: string };
    if (!session) throw { error: { message: "Sign in required.", code: "AUTH_REQUIRED" } };
    if (session.profile.slug === "pharmacy" && body.grant_id === "mock-R-10") session.active_slug = "billing";
    else if (body.grant_id === `mock-${session.profile.code}`) session.active_slug = session.profile.slug;
    else throw { error: { message: "Workspace is not available.", code: "FORBIDDEN" } };
    localStorage.setItem(mockSessionKey, JSON.stringify(session));
    data = {};
  } else if (path === "/auth/logout/") {
    localStorage.removeItem(mockSessionKey); data = {};
  }
  return { data: data as T, meta: { request_id: "mock-request", timestamp: now, pagination: null }, links: null };
}
