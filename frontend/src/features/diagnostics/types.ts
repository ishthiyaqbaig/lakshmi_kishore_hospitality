export type LabPriority = "routine" | "urgent" | "stat";
export type LabSampleStatus =
  | "pending_collection"
  | "collected"
  | "received"
  | "accepted"
  | "rejected"
  | "processing"
  | "completed";
export type LabResultStatus =
  | "draft"
  | "submitted"
  | "verified"
  | "approved"
  | "released"
  | "amended";
export type LabReportStatus = "draft" | "approved" | "released" | "corrected";

export interface LabDashboardSummary {
  total_orders: number;
  pending_orders: number;
  samples_awaiting_collection: number;
  samples_awaiting_processing: number;
  samples_rejected: number;
  results_awaiting_verification: number;
  results_awaiting_approval: number;
  reports_awaiting_approval: number;
  released_reports: number;
  critical_results: number;
  average_turnaround_minutes: number | null;
}

export interface LabTestCategory {
  id: string;
  code: string;
  name: string;
  description: string;
  is_active: boolean;
}

export interface LabTariffOption {
  payer_category: string;
  unit_price: string;
}

export interface LabBillingService {
  id: string;
  service_code: string;
  name: string;
  tax_code: string;
  tariff_options: LabTariffOption[];
}

export interface LabTest {
  id: string;
  category: string;
  category_name: string;
  service: string;
  service_code: string;
  service_name: string;
  tariff_options: LabTariffOption[];
  test_code: string;
  test_name: string;
  description: string;
  sample_type: string;
  container_requirement: string;
  preparation_instructions: string;
  processing_instructions: string;
  unit: string;
  result_type: "numeric" | "text" | "qualitative";
  result_options: string[];
  reference_range: Record<string, unknown>;
  is_critical_capable: boolean;
  turnaround_minutes: number | null;
  samples_required: number;
  is_active: boolean;
}

export interface LabTestPackage {
  id: string;
  package_code: string;
  package_name: string;
  description: string;
  is_active: boolean;
  tests: Array<{ id: string; test_code: string; test_name: string }>;
}

export interface LabOrderItem {
  id: string;
  test_id: string;
  sequence: number;
  test_code_snapshot: string;
  test_name_snapshot: string;
  sample_type_snapshot: string;
  status: string;
  assigned_technician: string | null;
  processing_started_at: string | null;
}

export interface LabOrder {
  id: string;
  order_number: string;
  patient: string;
  patient_uhid: string;
  patient_name: string;
  encounter: string | null;
  ordered_by: string;
  ordering_clinician: string;
  ordering_department: string;
  lab_department: string;
  lab_department_name: string;
  priority: LabPriority;
  status: string;
  ordered_at: string;
  clinical_notes: string;
  items: LabOrderItem[];
}

export interface LabSampleEvent {
  id: string;
  from_status: string;
  to_status: LabSampleStatus;
  event_type: string;
  reason: string;
  actor: string;
  actor_name: string;
  occurred_at: string;
  metadata: Record<string, unknown>;
}

export interface LabSample {
  id: string;
  order_item: string;
  order_number: string;
  patient_uhid: string;
  test_name: string;
  assigned_technician_id: string | null;
  assigned_technician_name: string | null;
  processing_started_at: string | null;
  result_type: "numeric" | "text" | "qualitative";
  result_options: string[];
  unit: string;
  sample_number: string;
  barcode: string;
  specimen_type: string;
  container_requirement: string;
  status: LabSampleStatus;
  collected_at: string | null;
  collected_by: string | null;
  collected_by_name: string | null;
  received_at: string | null;
  received_by: string | null;
  accepted_at: string | null;
  accepted_by: string | null;
  rejected_at: string | null;
  rejected_by: string | null;
  rejection_reason: string;
  collection_notes: string;
  recollects_sample: string | null;
  active_result_id?: string | null;
  active_result_status?: LabResultStatus | null;
}

export interface LabResultHistory {
  revisions: Array<{ id: string; revision_number: number; snapshot: Record<string, unknown>; reason: string; changed_by_name: string; created_at: string }>;
  verification_decisions: Array<{ id: string; decision: string; decision_reason: string; decided_at: string; approver_name: string }>;
}

export interface LabResult {
  id: string;
  order_item: string;
  sample: string;
  order_number: string;
  encounter_id: string | null;
  test_name: string;
  patient_uhid: string;
  result_type?: "numeric" | "text" | "qualitative";
  result_options?: string[];
  result_value: string;
  numeric_value: string | null;
  unit: string;
  reference_range_snapshot: Record<string, unknown>;
  abnormal_flag: "normal" | "low" | "high" | "critical" | "";
  is_critical: boolean;
  status: LabResultStatus;
  entered_by: string;
  updated_by: string | null;
  verified_by: string | null;
  verified_at: string | null;
  entered_at: string;
  processing_notes: string;
  result_version: number;
  is_acknowledged?: boolean;
  acknowledged_at?: string | null;
  acknowledged_by_name?: string | null;
}

export interface LabReportVersion {
  id: string;
  version: number;
  status: LabReportStatus;
  snapshot: Record<string, unknown>;
  correction_reason: string;
  created_at: string;
  approved_at: string | null;
  released_at: string | null;
  approvals?: Array<{ id: string; decision: string; reason: string; decided_at: string; approver_name: string }>;
}

export interface LabReport {
  id: string;
  report_number: string;
  order: string;
  encounter_id: string | null;
  order_number: string;
  patient_uhid: string;
  status: LabReportStatus;
  current_version: number;
  current_version_detail: LabReportVersion | null;
  versions: LabReportVersion[];
  approved_at: string | null;
  released_at: string | null;
  created_at: string;
}
export type LabPaginationMeta = {
  count: number;
  page: number;
  page_size: number;
  total_pages: number;
  next: string | null;
  previous: string | null;
};

export interface LabTurnaroundRow {
  report_number: string;
  order_number: string;
  released_at: string;
  turnaround_minutes: number;
}

export interface LabWorkloadRow {
  assigned_technician_id: string | null;
  assigned_technician__first_name: string | null;
  assigned_technician__last_name: string | null;
  total_items: number;
  pending_items: number;
  completed_items: number;
}