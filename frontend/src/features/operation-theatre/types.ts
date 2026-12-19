export interface PaginationMeta {
  page: number;
  page_size: number;
  total_count: number;
  total_pages: number;
  has_next: boolean;
  has_previous: boolean;
}

export type OtRoomTypeValue =
  | "major_ot"
  | "minor_ot"
  | "modular_laminar"
  | "emergency_ot"
  | "day_care_ot"
  | "endoscopy_suite";

export type OtRoomStatusValue =
  | "available"
  | "in_use"
  | "cleaning_required"
  | "out_of_service";

export type OtSurgeryStatusValue =
  | "scheduled"
  | "preop_ready"
  | "in_theatre"
  | "recovery"
  | "completed"
  | "postponed"
  | "cancelled";

export type OtUrgencyValue = "elective" | "urgent" | "emergency";
export type OtLateralityValue = "not_applicable" | "left" | "right" | "bilateral";
export type OtTeamRoleValue =
  | "primary_surgeon"
  | "assistant_surgeon"
  | "anaesthetist"
  | "scrub_nurse"
  | "circulating_nurse"
  | "ot_technician";

export interface OtRoomRecord {
  id: string;
  hospital: string;
  department: string;
  department_code: string;
  department_name: string;
  room_code: string;
  name: string;
  room_type: OtRoomTypeValue;
  floor_label: string;
  sterile_zone_certified: boolean;
  status: OtRoomStatusValue;
  status_reason: string;
  last_cleaned_at: string | null;
  last_cleaned_by: string | null;
  is_active: boolean;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface OtTeamMemberRecord {
  id: string;
  role_in_ot: OtTeamRoleValue;
  doctor_profile: string | null;
  user: string;
  username: string;
  is_active: boolean;
  notes: string;
  created_at: string;
}

export interface OtPreopAssessmentRecord {
  id: string;
  assessment_number: string;
  surgery: string;
  patient: string;
  asa_class: string;
  is_emergency_asa: boolean;
  npo_status_confirmed: boolean;
  npo_hours: number | null;
  airway_assessment: string;
  allergy_review_confirmed: boolean;
  active_allergy_snapshot: Array<{
    substance?: string;
    severity?: string;
    reaction?: string;
  }>;
  baseline_vitals: Record<string, unknown>;
  fitness_status: "fit" | "fit_with_precautions" | "unfit_deferred";
  clinical_notes: string;
  assessed_by: string;
  assessed_by_username: string;
  assessed_at: string;
}

export interface OtSterileBatchValidationRecord {
  id: string;
  validation_number: string;
  surgery: string;
  batch_number: string;
  instrument_pack_code: string;
  validation_status: "verified" | "failed" | "recalled" | "expired";
  contract_source: string;
  sterilized_at: string | null;
  expires_at: string | null;
  validation_details: Record<string, unknown>;
  validated_by: string;
  validated_by_username: string;
  validated_at: string;
}

export interface OtSafetyChecklistRecord {
  id: string;
  surgery: string;
  sign_in_completed: boolean;
  sign_in_identity_site_confirmed: boolean;
  sign_in_consent_confirmed: boolean;
  sign_in_allergy_airway_checked: boolean;
  sign_in_anaesthesia_safety_checked: boolean;
  sign_in_by: string | null;
  sign_in_at: string | null;
  time_out_completed: boolean;
  time_out_team_introduced: boolean;
  time_out_procedure_site_confirmed: boolean;
  time_out_antibiotic_prophylaxis_confirmed: boolean;
  time_out_critical_events_reviewed: boolean;
  time_out_sterile_batch_verified: string | null;
  time_out_by: string | null;
  time_out_at: string | null;
  sign_out_completed: boolean;
  sign_out_procedure_recorded: boolean;
  sign_out_counts_reconciled: boolean;
  sign_out_specimens_labelled: boolean;
  sign_out_equipment_issues_notes: string;
  sign_out_by: string | null;
  sign_out_at: string | null;
  notes: string;
}

export interface OtAnaesthesiaRecord {
  id: string;
  record_number: string;
  surgery: string;
  anaesthetist: string;
  anaesthetist_username: string;
  anaesthesia_type: string;
  induction_at: string | null;
  emergence_at: string | null;
  airway_device: string;
  monitoring_summary: string;
  medications_administered: Array<Record<string, unknown>>;
  iv_fluids_ml: number | null;
  estimated_blood_loss_ml: number | null;
  complications: string;
  recorded_by: string;
  created_at: string;
}

export interface OtOperativeNoteRecord {
  id: string;
  note_number: string;
  surgery: string;
  surgeon: string;
  preop_diagnosis: string;
  postop_diagnosis: string;
  procedure_performed: string;
  operative_findings: string;
  implants_used: string;
  specimens_collected: string;
  blood_loss_ml: number | null;
  complications: string;
  postop_orders: string;
  emr_clinical_note: string | null;
  ipd_progress_note: string | null;
  is_finalized: boolean;
  authored_by: string;
  authored_by_username: string;
  recorded_at: string;
}

export interface OtConsumableUsageRecord {
  id: string;
  usage_number: string;
  surgery: string;
  item_code: string;
  item_name: string;
  lot_number: string;
  quantity: string;
  unit_of_measure: string;
  contract_source: string;
  contract_reference: string;
  service: string | null;
  billing_outbox_event_id: string | null;
  recorded_by: string;
  recorded_at: string;
}

export interface OtPostopRecoveryRecord {
  id: string;
  recovery_number: string;
  surgery: string;
  admitted_to_pacu_at: string;
  aldrete_score: number | null;
  pain_score: number | null;
  vital_signs_snapshot: Record<string, unknown>;
  bleeding_checked: boolean;
  nausea_vomiting_controlled: boolean;
  recovery_notes: string;
  disposition: "ward_return" | "day_care_discharge" | "high_acuity_deferred_icu" | "";
  discharged_from_pacu_at: string | null;
  discharged_by: string | null;
  recorded_by: string;
}

export interface OtBillingTraceRecord {
  id: string;
  surgery: string;
  charge_key: string;
  service: string;
  service_code: string;
  quantity: string;
  description: string;
  outbox_event_id: string;
  ordered_by: string;
  created_at: string;
}

export interface OtSurgeryRecord {
  id: string;
  surgery_number: string;
  hospital: string;
  patient: string;
  patient_uhid: string;
  patient_name: string;
  admission: string | null;
  encounter: string;
  inpatient_order: string | null;
  department: string;
  department_code: string;
  ot_room: string;
  ot_room_code: string;
  ot_room_name: string;
  primary_surgeon: string;
  primary_surgeon_name: string;
  anaesthetist: string | null;
  anaesthetist_name?: string | null;
  service: string | null;
  procedure_name: string;
  procedure_code: string;
  urgency: OtUrgencyValue;
  laterality: OtLateralityValue;
  preop_diagnosis: string;
  scheduled_start_at: string;
  scheduled_end_at: string;
  actual_start_at: string | null;
  actual_end_at: string | null;
  status: OtSurgeryStatusValue;
  consent_verified: boolean;
  preop_assessment_completed: boolean;
  who_checklist_completed: boolean;
  cssd_sterile_verified: boolean;
  cancellation_reason: string;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface OtSurgeryDetailRecord extends OtSurgeryRecord {
  verified_consent: string | null;
  consent_verified_at: string | null;
  notes: string;
  team_members: OtTeamMemberRecord[];
  preop_assessment: OtPreopAssessmentRecord | null;
  safety_checklist: OtSafetyChecklistRecord | null;
  sterile_validations: OtSterileBatchValidationRecord[];
  anaesthesia_record: OtAnaesthesiaRecord | null;
  operative_note: OtOperativeNoteRecord | null;
  consumable_usages: OtConsumableUsageRecord[];
  postop_recovery: OtPostopRecoveryRecord | null;
  billing_traces: OtBillingTraceRecord[];
}

export interface OtAvailabilityResult {
  start_at: string;
  end_at: string;
  room_available: boolean;
  room_conflicts: Array<{
    surgery_id: string;
    surgery_number: string;
    scheduled_start_at: string;
    scheduled_end_at: string;
    status: string;
  }>;
  surgeon_available: boolean;
  surgeon_conflicts: Array<{
    surgery_id: string;
    surgery_number: string;
    ot_room_code: string;
    scheduled_start_at: string;
    scheduled_end_at: string;
  }>;
  opd_schedules: Array<{
    weekday: number;
    start_time: string;
    end_time: string;
  }>;
}

export interface OtRoomStatusHistoryRecord {
  id: string;
  ot_room: string;
  ot_room_code: string;
  ot_room_name: string;
  hospital: string;
  previous_status: OtRoomStatusValue | null;
  new_status: OtRoomStatusValue;
  surgery: string | null;
  surgery_number: string | null;
  reason: string;
  source_action: string;
  idempotency_key: string | null;
  changed_by: string;
  changed_by_username: string;
  changed_by_name: string;
  recorded_at: string;
  created_at: string;
}

export type OtHistoryCoverageStatus = "complete" | "partial" | "unavailable";

export interface OtUtilizationRoomRow {
  ot_room_id: string;
  room_code: string;
  name: string;
  room_type: string;
  current_status: string;
  is_active: boolean;
  total_surgeries: number;
  scheduled_count: number;
  preop_ready_count: number;
  in_theatre_count: number;
  recovery_count: number;
  completed_count: number;
  postponed_count: number;
  cancelled_count: number;
  scheduled_minutes: number;
  actual_theatre_minutes: number;
  utilization_rate_percent: number | null;
  verified_available_minutes?: number;
  verified_occupied_minutes?: number;
  verified_cleaning_minutes?: number;
  verified_out_of_service_minutes?: number;
  unrecorded_minutes?: number;
  history_coverage_status?: OtHistoryCoverageStatus;
  history_coverage_start_at?: string | null;
  history_utilization_rate_percent?: number | null;
}

export interface OtUtilizationReport {
  filters: {
    date_from: string | null;
    date_to: string | null;
    ot_room_id: string | null;
    department_id: string | null;
  };
  summary: {
    total_rooms: number;
    total_surgeries: number;
    scheduled_count: number;
    preop_ready_count: number;
    in_theatre_count: number;
    recovery_count: number;
    completed_count: number;
    postponed_count: number;
    cancelled_count: number;
    elective_count: number;
    urgent_count: number;
    emergency_count: number;
    total_scheduled_minutes: number;
    total_actual_theatre_minutes: number;
    utilization_rate_percent: number | null;
    total_verified_available_minutes?: number;
    total_verified_occupied_minutes?: number;
    total_verified_cleaning_minutes?: number;
    total_verified_out_of_service_minutes?: number;
    total_unrecorded_minutes?: number;
    history_coverage_status?: OtHistoryCoverageStatus;
    history_utilization_rate_percent?: number | null;
  };
  rooms: OtUtilizationRoomRow[];
  metrics_basis: {
    scheduled_minutes: string;
    actual_theatre_minutes: string;
    utilization_rate_percent: string;
    room_status_history_note: string;
  };
}

export interface LinkedOptionItem {
  id: string;
  label: string;
  extra?: Record<string, unknown>;
}

export interface OtLookupResult {
  items: LinkedOptionItem[];
  unavailable: boolean;
  errorMessage: string | null;
}
