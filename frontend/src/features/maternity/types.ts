export interface PaginationMeta {
  page: number;
  page_size: number;
  total_count: number;
  total_pages: number;
  has_next: boolean;
  has_previous: boolean;
}

export type MaternityRiskCategoryValue =
  | "low_risk"
  | "moderate_risk"
  | "high_risk"
  | "critical";

export type MaternityEpisodeStatusValue =
  | "antenatal_admitted"
  | "in_labour"
  | "delivered_postnatal"
  | "discharged"
  | "referred_out"
  | "cancelled";

export type NewbornCareStatusValue =
  | "rooming_in_stable"
  | "observation_nursery"
  | "nicu_admitted"
  | "discharged"
  | "referred_out"
  | "expired";

export interface MaternityDashboardSummary {
  active_episodes_count: number;
  antenatal_admitted_count: number;
  in_labour_count: number;
  delivered_postnatal_count: number;
  discharged_count: number;
  high_risk_active_count: number;
  total_newborns_count: number | null;
  rooming_in_newborns_count: number | null;
  nicu_admitted_newborns_count: number | null;
  postnatal_escalations_count: number;
  blood_requests_count: number;
  bbk_fulfillment_available: boolean;
}

export interface MaternityEpisodeRecord {
  id: string;
  episode_number: string;
  hospital: string;
  mother_patient: string;
  mother_uhid: string;
  mother_name: string;
  admission: string;
  admission_number: string;
  encounter: string;
  department: string;
  department_code: string;
  department_name: string;
  attending_obstetrician: string;
  obstetrician_name: string;
  current_bed: string | null;
  current_bed_code: string | null;
  active_bed_allocation: string | null;
  gravida: number;
  para: number;
  living_children: number;
  abortions: number;
  lmp_date: string | null;
  edd_date: string | null;
  gestational_age_weeks: number | null;
  gestational_age_days: number | null;
  fetus_count_expected: number;
  presentation: string;
  maternal_blood_group: string | null;
  rh_status: "positive" | "negative" | "unknown";
  risk_category: MaternityRiskCategoryValue;
  high_risk_factors: string;
  antenatal_notes: string;
  admission_indication: string;
  status: MaternityEpisodeStatusValue;
  admitted_at: string;
  labour_started_at: string | null;
  delivered_at: string | null;
  discharged_at: string | null;
  discharge_notes: string;
  follow_up_date: string | null;
  newborn_count: number;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface LabourDeliveryRecord {
  id: string;
  delivery_number: string;
  episode: string;
  hospital: string;
  mother_patient: string;
  labour_onset_type: string;
  labour_started_at: string;
  membranes_ruptured_at: string | null;
  full_dilation_at: string | null;
  delivery_completed_at: string | null;
  delivery_mode: string | null;
  partogram_summary: Record<string, unknown>;
  oxytocin_used: boolean;
  analgesia_type: string;
  episiotomy_performed: boolean;
  estimated_blood_loss_ml: number | null;
  placenta_delivered_complete: boolean;
  third_stage_notes: string;
  maternal_outcome: string;
  delivered_by: string;
  delivered_by_name: string;
  assisted_by: string | null;
  emr_clinical_note: string | null;
  ipd_progress_note: string | null;
  recorded_by: string;
  recorded_by_username: string;
  created_at: string;
  updated_at: string;
}

export interface NewbornRecord {
  id: string;
  newborn_record_number: string;
  hospital: string;
  episode: string;
  episode_number?: string;
  labour_record: string | null;
  mother_patient: string;
  mother_uhid: string;
  mother_name: string;
  newborn_patient: string;
  newborn_uhid: string;
  newborn_name: string;
  newborn_encounter: string;
  mother_guardian_record: string | null;
  birth_order: number;
  plurality_total: number;
  delivery_outcome: string;
  sex: string;
  delivered_at: string;
  birth_weight_grams: number | null;
  birth_length_cm: string | null;
  head_circumference_cm: string | null;
  apgar_1_min: number | null;
  apgar_5_min: number | null;
  resuscitation_notes: string;
  congenital_anomalies_notes: string;
  vitamin_k_given: boolean;
  bcg_given: boolean;
  opv_zero_given: boolean;
  hep_b_zero_given: boolean;
  feeding_initiated: string;
  crib_bed: string | null;
  crib_bed_code: string | null;
  crib_allocation: string | null;
  care_status: NewbornCareStatusValue;
  discharge_notes: string;
  follow_up_date: string | null;
  discharged_at: string | null;
  discharged_by: string | null;
  emr_clinical_note: string | null;
  recorded_by: string;
  recorded_by_username: string;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface MaternityPostnatalCheckRecord {
  id: string;
  check_number: string;
  episode: string;
  episode_number?: string;
  newborn: string | null;
  newborn_record_number?: string | null;
  subject_type: "maternal" | "newborn";
  recorded_at: string;
  temperature_c: string | null;
  pulse_bpm: number | null;
  respiratory_rate: number | null;
  systolic_bp_mmhg: number | null;
  diastolic_bp_mmhg: number | null;
  spo2_percent: string | null;
  fundus_status: string;
  lochia_status: string;
  wound_status: string;
  newborn_jaundice_checked: boolean;
  newborn_cord_clean: boolean;
  feeding_adequacy_notes: string;
  clinical_observations: string;
  escalation_needed: boolean;
  nursing_assessment: string | null;
  recorded_by: string;
  recorded_by_username: string;
  created_at: string;
}

export interface MaternityBillingTraceRecord {
  id: string;
  episode: string;
  newborn: string | null;
  newborn_record_number?: string | null;
  charge_key: string;
  service: string;
  service_code: string;
  quantity: string;
  description: string;
  outbox_event_id: string;
  ordered_by: string;
  ordered_by_username?: string;
  created_at: string;
}

export interface MaternityBloodBankLinkRecord {
  id: string;
  episode: string;
  episode_number?: string;
  mother_uhid?: string;
  blood_request: string;
  indication_category: string;
  component: string;
  quantity: number;
  indication: string;
  priority: "routine" | "urgent";
  submission_id: string;
  status: string;
  notes: string;
  requested_by: string;
  created_at: string;
}

export interface MaternityEpisodeDetailRecord extends MaternityEpisodeRecord {
  labour_record: LabourDeliveryRecord | null;
  newborns: NewbornRecord[];
  postnatal_checks: MaternityPostnatalCheckRecord[];
  billing_traces: MaternityBillingTraceRecord[];
  blood_requests: MaternityBloodBankLinkRecord[];
}

export interface LinkedOptionItem {
  id: string;
  label: string;
  extra?: Record<string, unknown>;
}

export interface MatLookupResult {
  items: LinkedOptionItem[];
  unavailable: boolean;
  errorMessage: string | null;
}
