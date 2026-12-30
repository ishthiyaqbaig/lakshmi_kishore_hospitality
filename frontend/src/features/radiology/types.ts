export type ImagingPriority = "routine" | "urgent" | "stat";

export type ImagingOrderStatus =
  | "ordered"
  | "scheduled"
  | "prepared"
  | "in_progress"
  | "completed"
  | "reported"
  | "approved"
  | "released"
  | "cancelled";

export type ImagingReportStatus = "draft" | "approved" | "released" | "superseded";

export type AttachmentStatus = "quarantined" | "safe" | "rejected";

export interface ImagingTariffOption {
  payer_category: string;
  unit_price: string;
}

export interface ImagingModality {
  id: string;
  code: string;
  name: string;
  is_active: boolean;
  created_at: string;
}

export interface ImagingProcedure {
  id: string;
  modality: string;
  modality_code: string;
  modality_name: string;
  service: string;
  service_code: string;
  service_name: string;
  tariff_options: ImagingTariffOption[];
  code: string;
  name: string;
  description: string;
  preparation_instructions: string;
  duration_minutes: number | null;
  is_active: boolean;
  created_at: string;
}

export interface ImagingOrder {
  id: string;
  order_number: string;
  patient: string;
  patient_uhid: string;
  patient_name: string;
  encounter: string;
  procedure: string;
  procedure_code: string;
  procedure_name: string;
  modality_id: string;
  modality_name: string;
  duration_minutes: number | null;
  service_code: string;
  ordering_clinician: string;
  radiology_department: string;
  priority: ImagingPriority;
  status: ImagingOrderStatus;
  clinical_indication: string;
  instructions: string;
  scheduled_for: string | null;
  preparation_status: "pending" | "complete" | "not_required" | string;
  preparation_notes: string;
  completed_at: string | null;
  cancelled_at: string | null;
  cancellation_reason: string;
  created_at: string;
  preparation_instructions: string;
}

export interface ImagingOrderEvent {
  id: string;
  from_status: string;
  to_status: ImagingOrderStatus;
  reason: string;
  actor_name: string;
  occurred_at: string;
}

export interface ImagingReportVersion {
  id: string;
  version: number;
  status: ImagingReportStatus;
  technique: string;
  findings: string;
  impression: string;
  recommendations: string;
  amendment_reason: string;
  authored_by: string;
  authored_by_name: string;
  approved_by: string | null;
  approved_by_name: string | null;
  approved_at: string | null;
  released_at: string | null;
  created_at: string;
}

export interface ImagingReport {
  id: string;
  report_number: string;
  order: string;
  order_number: string;
  encounter_id: string;
  patient_uhid: string;
  procedure_name: string;
  order_status: ImagingOrderStatus;
  status: ImagingReportStatus;
  current_version: number;
  current_version_detail: ImagingReportVersion | null;
  approved_by: string | null;
  approved_by_name: string | null;
  approved_at: string | null;
  released_by: string | null;
  released_by_name: string | null;
  released_at: string | null;
  versions: ImagingReportVersion[];
  created_at: string;
}

export interface ImagingAttachment {
  id: string;
  order: string;
  order_number: string;
  patient_uhid: string;
  report: string | null;
  original_filename: string;
  content_type: string;
  byte_size: number;
  sha256: string;
  status: AttachmentStatus;
  uploaded_by: string;
  uploaded_by_name: string;
  scanned_at: string | null;
  created_at: string;
}

export interface RadPaginationMeta {
  page: number;
  page_size: number;
  count: number;
  total_pages: number;
  next: string | null;
  previous: string | null;
}
