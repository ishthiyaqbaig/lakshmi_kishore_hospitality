export type OpdEncounterStatus = "draft" | "in_progress" | "completed";
export type OpdVisitType = "new" | "follow_up" | "urgent";
export type ConsultationServiceSnapshotStatus =
  | "captured"
  | "unconfigured"
  | "legacy_unknown";

export interface OpdEncounterItem {
  id: string;
  encounter_number: string;
  patient_id: string;
  uhid: string;
  patient_name: string;
  appointment_id: string | null;
  appointment_status: string | null;
  appointment_start_at: string | null;
  origin_queue_token_id: string | null;
  doctor_id: string | null;
  doctor_name: string | null;
  department_id: string;
  department_code: string;
  department_name: string;
  consultation_service_code: string | null;
  consultation_service_name: string | null;
  consultation_service_snapshot_status: ConsultationServiceSnapshotStatus;
  consultation_service_snapshot_at: string | null;
  visit_type: OpdVisitType;
  status: OpdEncounterStatus;
  reason: string;
  follow_up: string;
  queue_token_id: string | null;
  queue_token_number: string | null;
  queue_token_status: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_by_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface OpdEncounterUpdatePayload {
  reason?: string;
  follow_up?: string;
}
