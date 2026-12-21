export type PrescriptionStatus = "draft" | "finalized" | "cancelled";

export type MedicineDosageForm =
  | "tablet"
  | "capsule"
  | "syrup"
  | "suspension"
  | "injection"
  | "inhaler"
  | "drops"
  | "ointment"
  | "powder"
  | "solution";

export type PrescriptionDurationUnit = "hours" | "days" | "weeks" | "months" | "doses";

export interface PrescriptionAmendmentHistoryItem {
  id: string;
  prescription_number: string;
  status: PrescriptionStatus;
  version: number;
  amendment_reason: string;
  created_at: string | null;
  finalized_at: string | null;
  cancelled_at: string | null;
}

export interface MedicineRecord {
  id: string;
  medicine_code: string;
  generic_name: string;
  brand_name: string;
  strength: string;
  dosage_form: MedicineDosageForm;
  applicable_routes: string[];
  default_route: string;
  manufacturer: string;
  schedule_category: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface PrescriptionItemRecord {
  id: string;
  line_number: number;
  medicine_id: string | null;
  is_non_formulary?: boolean;
  non_formulary_reason?: string;
  medicine_code_snapshot: string;
  medicine_name_snapshot: string;
  generic_name_snapshot: string;
  brand_name_snapshot: string;
  strength_snapshot: string;
  dosage_form_snapshot: string;
  dose: string;
  dose_unit: string;
  route: string;
  frequency: string;
  duration: number;
  duration_unit: PrescriptionDurationUnit;
  quantity: string | null;
  instructions: string;
  substitution_allowed: boolean;
  created_at: string;
  updated_at: string;
}

export interface PrescriptionRecord {
  id: string;
  prescription_number: string;
  encounter_id: string;
  encounter_number: string;
  encounter_status: string;
  patient_id: string;
  patient_uhid: string;
  patient_name: string;
  patient_date_of_birth: string | null;
  patient_approximate_age: number | null;
  patient_sex: string | null;
  doctor_id: string;
  department_id: string;
  department_code: string;
  department_name_snapshot: string;
  prescribed_by_id: string;
  prescribed_by_name: string;
  prescriber_name_snapshot: string;
  prescriber_registration_number_snapshot: string;
  status: PrescriptionStatus;
  clinical_instructions: string;
  valid_until: string | null;
  has_non_formulary?: boolean;
  non_formulary_review_confirmed?: boolean;
  finalized_by_id: string | null;
  finalized_by_name: string | null;
  finalized_at: string | null;
  cancelled_by_id: string | null;
  cancelled_by_name: string | null;
  cancelled_at: string | null;
  cancellation_reason: string;
  amended_from_id?: string | null;
  amended_from_number?: string | null;
  amendment_reason?: string;
  superseded_by_id?: string | null;
  superseded_by_number?: string | null;
  superseded_by_status?: PrescriptionStatus | null;
  amendment_history?: PrescriptionAmendmentHistoryItem[];
  version: number;
  items: PrescriptionItemRecord[];
  created_at: string;
  updated_at: string;
}

export interface PrescriptionEncounterSummary {
  encounter_id: string;
  encounter_number: string;
  encounter_status: string;
  visit_type: string;
  reason: string;
  department_id: string;
  department_code: string;
  department_name: string;
  patient_id: string;
  patient_uhid: string;
  patient_name: string;
  patient_date_of_birth: string | null;
  patient_approximate_age: number | null;
  patient_sex: string | null;
  doctor_id: string | null;
  doctor_name: string | null;
  created_at: string;
}

export interface PrescriptionItemInput {
  is_non_formulary?: boolean;
  medicine_id?: string | null;
  generic_name?: string;
  brand_name?: string;
  strength?: string;
  dosage_form?: string;
  non_formulary_reason?: string;
  dose: string;
  dose_unit: string;
  route: string;
  frequency: string;
  duration: number;
  duration_unit: PrescriptionDurationUnit;
  quantity?: string | null;
  instructions?: string;
  substitution_allowed?: boolean;
}

export interface CreatePrescriptionPayload {
  encounter_id: string;
  patient_id?: string | null;
  department_id?: string | null;
  clinical_instructions?: string;
  valid_until?: string | null;
  items: PrescriptionItemInput[];
}

export interface UpdatePrescriptionPayload {
  clinical_instructions?: string;
  valid_until?: string | null;
  items?: PrescriptionItemInput[];
  expected_version?: number;
}
