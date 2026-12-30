export interface DoctorScheduleSummary {
  id: string;
  department_id: string;
  weekday: number;
  start_time: string;
  end_time: string;
  slot_duration_minutes: number;
  effective_from: string;
  effective_to: string | null;
  is_active: boolean;
}

export interface DoctorProfileItem {
  id: string;
  user_id: string;
  display_name: string;
  registration_number: string;
  department_id: string;
  department_code: string;
  department_name: string;
  specialization_id: string | null;
  specialization_name: string | null;
  consultation_duration_minutes: number;
  consultation_room_label: string | null;
  default_service_code: string | null;
  is_available_for_booking: boolean;
  schedules: DoctorScheduleSummary[];
}

export interface AvailabilitySlot {
  schedule_id: string;
  start_at: string;
  end_at: string;
  start_ist: string;
  end_ist: string;
  status: "available" | "booked" | "blocked";
  remaining_capacity: number;
}

export interface DoctorAvailabilityResponse {
  doctor_id: string;
  doctor_name: string;
  department_id: string;
  department_name: string;
  date_ist: string;
  timezone: string;
  slots: AvailabilitySlot[];
}

export type AppointmentStatus =
  | "requested"
  | "confirmed"
  | "rejected"
  | "checked_in"
  | "waiting"
  | "in_consultation"
  | "completed"
  | "cancelled"
  | "no_show";

export type VisitType = "new" | "follow_up" | "urgent";

export type BookingSource = "counter" | "phone" | "walk_in" | "portal" | "assisted";

export interface AppointmentItem {
  id: string;
  appointment_number: string;
  patient_id: string | null;
  portal_user_id?: string | null;
  uhid: string | null;
  patient_name: string | null;
  doctor_id: string;
  doctor_name: string;
  doctor_registration_number: string;
  consultation_room_label: string | null;
  department_id: string;
  department_code: string;
  department_name: string;
  schedule_id: string | null;
  service_code: string;
  service_name: string | null;
  appointment_date: string;
  start_at: string;
  end_at: string;
  visit_type: VisitType;
  booking_source: BookingSource;
  status: AppointmentStatus;
  remarks: string;
  booked_by_id: string | null;
  approved_by_id?: string | null;
  approved_at?: string | null;
  rejected_by_id?: string | null;
  rejected_at?: string | null;
  reject_reason?: string;
  cancelled_by_id: string | null;
  cancelled_at: string | null;
  cancel_reason: string;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface FirstVisitVerificationStatus {
  id: string;
  appointment_id: string;
  candidate_patient_id: string;
  candidate_patient_name: string;
  candidate_patient_uhid: string;
  candidate_identity_status: string;
  hospital_id: string;
  state: "requested" | "verified" | "rejected";
  requested_by_id: string;
  requested_at: string;
  reviewed_by_id: string | null;
  reviewed_at: string | null;
  decision_code: string;
  policy_version: string;
  portal_account_owner_confirmed_at: string | null;
  link_available: boolean;
  link_blocker: string;
  linked_by_id: string | null;
  linked_at: string | null;
  created?: boolean;
}

export interface FirstVisitVerificationQueueItem extends FirstVisitVerificationStatus {
  appointment_number: string;
  portal_user_id: string;
  evidence_references: string[];
}

export interface EligibleStaffUser {
  id: string;
  username: string;
  full_name: string;
}

export interface DoctorProfileCreatePayload {
  user_id: string;
  registration_number: string;
  department_id: string;
  specialization_id?: string | null;
  consultation_duration_minutes?: number;
  consultation_room_label?: string;
  default_service_code?: string;
  is_available_for_booking?: boolean;
}

export interface DoctorProfileUpdatePayload {
  registration_number?: string;
  department_id?: string;
  specialization_id?: string | null;
  consultation_duration_minutes?: number;
  consultation_room_label?: string;
  default_service_code?: string;
  is_available_for_booking?: boolean;
}

export interface DoctorScheduleCreatePayload {
  weekday: number;
  start_time: string;
  end_time: string;
  slot_duration_minutes?: number;
  effective_from: string;
  effective_to?: string | null;
  is_active?: boolean;
}

export interface DoctorScheduleUpdatePayload {
  weekday?: number;
  start_time?: string;
  end_time?: string;
  slot_duration_minutes?: number;
  effective_from?: string;
  effective_to?: string | null;
  is_active?: boolean;
}

export interface AppointmentHistoryEvent {
  id: string;
  action: string;
  outcome: string;
  actor_role_code: string;
  occurred_at: string;
  reason: string;
  before_snapshot: Record<string, unknown> | null;
  after_snapshot: Record<string, unknown> | null;
}

export interface AppointmentHistoryResponse {
  appointment: AppointmentItem;
  events: AppointmentHistoryEvent[];
}

export interface AppointmentRescheduleRequest {
  id: string;
  request_number: string;
  appointment: string;
  appointment_number: string;
  patient: string | null;
  portal_user_id: string | null;
  requested_doctor: string | null;
  requested_department: string | null;
  requested_department_name: string | null;
  requested_start_at: string;
  requested_end_at: string;
  reason: string;
  status: "pending" | "approved" | "rejected";
  requested_at: string;
  decided_at: string | null;
  decision_remarks: string;
}

export interface AppointmentReminderResponse {
  appointment_id: string;
  appointment_number: string;
  queued: boolean;
  channel: string;
  outbox_event_type: string;
  template_code: string;
}

export interface AppointmentBookingPayload {
  patient_id: string;
  doctor_id: string;
  department_id: string;
  start_at: string;
  end_at?: string | null;
  visit_type: VisitType;
  booking_source: BookingSource;
  remarks?: string;
  service_code: string;
}

export interface AppointmentReschedulePayload {
  new_doctor_id?: string | null;
  new_department_id?: string | null;
  new_start_at: string;
  new_end_at?: string | null;
  reason?: string;
}

export interface AppointmentCancelPayload {
  reason: string;
}
