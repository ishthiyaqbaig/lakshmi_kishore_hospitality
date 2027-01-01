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

export type OpdReferralType = "internal_department" | "internal_doctor" | "external";
export type OpdReferralUrgency = "routine" | "urgent" | "emergency";
export type OpdReferralStatus = "active" | "accepted" | "completed" | "cancelled";

export interface OpdReferralDepartment {
  id: string;
  code: string;
  name: string;
}

export interface OpdReferralDoctor {
  id: string;
  display_name: string;
  department_id: string;
  department_code: string;
  department_name: string;
  specialization_name: string | null;
}

export interface OpdReferralTargets {
  departments: OpdReferralDepartment[];
  doctors: OpdReferralDoctor[];
}

export interface OpdReferral {
  id: string;
  referral_number: string;
  encounter_id: string;
  encounter_number: string;
  patient_id: string;
  uhid: string;
  patient_name: string;
  referring_doctor_id: string;
  referring_doctor_name: string;
  referring_department_id: string;
  referring_department_name: string;
  referral_type: OpdReferralType;
  target_department_id: string | null;
  target_department_name: string | null;
  target_doctor_id: string | null;
  target_doctor_name: string | null;
  external_specialist_name: string;
  external_facility_name: string;
  urgency: OpdReferralUrgency;
  reason: string;
  clinical_summary: string;
  status: OpdReferralStatus;
  acknowledged_at: string | null;
  acknowledgement_note: string;
  cancel_reason: string;
  cancelled_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface OpdReferralCreatePayload {
  referral_type: OpdReferralType;
  target_department_id?: string | null;
  target_doctor_id?: string | null;
  external_specialist_name?: string;
  external_facility_name?: string;
  urgency: OpdReferralUrgency;
  reason: string;
  clinical_summary?: string;
}

export interface OpdAdmissionRecommendation {
  id: string;
  recommendation_number: string;
  encounter_id: string;
  encounter_number: string;
  patient_id: string;
  uhid: string;
  patient_name: string;
  recommended_by_doctor_id: string;
  recommended_by_doctor_name: string;
  originating_department_id: string;
  originating_department_name: string;
  recommended_department_id: string;
  recommended_department_name: string;
  admission_type: "elective" | "urgent" | "emergency" | "day_care";
  preferred_ward_type: "general" | "semi_private" | "private" | "icu" | "isolation" | "maternity";
  provisional_diagnosis: string;
  clinical_indication: string;
  estimated_length_of_stay_days: number | null;
  isolation_required: boolean;
  status: "recommended" | "ipd_acknowledged" | "admitted" | "cancelled";
  cancel_reason: string;
  cancelled_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface OpdAdmissionRecommendationCreatePayload {
  recommended_department_id?: string | null;
  admission_type: "elective" | "urgent" | "emergency" | "day_care";
  preferred_ward_type: "general" | "semi_private" | "private" | "icu" | "isolation" | "maternity";
  provisional_diagnosis: string;
  clinical_indication: string;
  estimated_length_of_stay_days?: number | null;
  isolation_required?: boolean;
}

export interface OpdMedicalCertificate {
  id: string;
  certificate_number: string;
  encounter_id: string;
  encounter_number: string;
  patient_id: string;
  uhid: string;
  patient_name: string;
  doctor_id: string;
  department_id: string;
  certificate_type: "sick_leave" | "fitness" | "attendance" | "medical_unfitness";
  valid_from: string;
  valid_to: string | null;
  rest_days: number | null;
  fitness_status: string;
  clinical_remarks: string;
  status: "issued" | "cancelled";
  doctor_name_snapshot: string;
  doctor_registration_snapshot: string;
  department_name_snapshot: string;
  issued_at: string;
  cancel_reason: string;
  cancelled_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface OpdMedicalCertificateCreatePayload {
  certificate_type: "sick_leave" | "fitness" | "attendance" | "medical_unfitness";
  valid_from: string;
  valid_to?: string | null;
  rest_days?: number | null;
  fitness_status?: string;
  clinical_remarks: string;
}

export interface OpdFollowUpPlan {
  id: string;
  encounter_id: string;
  patient_id: string;
  doctor_id: string;
  department_id: string;
  follow_up_date: string;
  follow_up_department_id: string | null;
  follow_up_department_name: string | null;
  instructions: string;
  warning_signs: string;
  status: "scheduled" | "completed" | "cancelled";
  created_at: string;
  updated_at: string;
}

export interface OpdFollowUpPlanPayload {
  follow_up_date: string;
  follow_up_department_id?: string | null;
  instructions: string;
  warning_signs?: string;
}
