export const HR_INPUT_CLASS =
  "w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink";

export type EmploymentStatus =
  | "active"
  | "probation"
  | "on_leave"
  | "suspended"
  | "notice_period"
  | "resigned"
  | "terminated"
  | "retired"
  | "inactive";

export type RecruitmentStatus =
  | "applied"
  | "screening"
  | "interview"
  | "offered"
  | "accepted"
  | "rejected"
  | "withdrawn"
  | "hired";

export type OnboardingStatus = "pending" | "in_progress" | "completed" | "cancelled";

export type VerificationStatus = "pending" | "verified" | "rejected" | "expired";

export interface HrOverviewMetrics {
  total_employees: number;
  active_employees: number;
  on_probation: number;
  on_leave: number;
  expiring_credentials_30d: number;
  pending_onboarding: number;
  open_recruitments: number;
  department_headcount: Array<{
    department_code: string;
    department_name: string;
    count: number;
  }>;
}

export interface HrDepartment {
  id: string;
  code: string;
  name: string;
  is_clinical: boolean;
  is_active: boolean;
}

export interface HrDesignation {
  id: string;
  code: string;
  name: string;
  department: string | null;
  department_name: string;
  category: string;
  grade_level: string;
  description: string;
  is_active: boolean;
}

export interface HrEmploymentType {
  id: string;
  code: string;
  name: string;
  description: string;
  is_active: boolean;
}

export interface HrEmployeeSummary {
  id: string;
  employee_code: string;
  full_name: string;
  first_name: string;
  last_name: string;
  work_email: string;
  phone: string;
  department: string;
  department_code: string;
  department_name: string;
  designation: string;
  designation_name: string;
  employment_type: string;
  employment_type_name: string;
  employment_status: EmploymentStatus;
  joining_date: string;
  user: string | null;
  user_username: string | null;
  doctor_profile_id: string | null;
  is_active: boolean;
}

export interface HrEmployeeDetail extends HrEmployeeSummary {
  middle_name: string;
  date_of_birth: string | null;
  gender: string;
  blood_group: string;
  personal_email: string;
  alternate_phone: string;
  address_line: string;
  city: string;
  district: string;
  state: string;
  pin_code: string;
  reporting_manager: string | null;
  reporting_manager_name: string | null;
  confirmation_date: string | null;
  separation_date: string | null;
  separation_reason: string;
  pan_number?: string;
  aadhaar_last4?: string;
  bank_account_last4?: string;
  confidential_notes?: string;
}

export interface HrLifecycleEvent {
  id: string;
  employee: string;
  event_type: string;
  effective_date: string;
  from_department_name: string | null;
  to_department_name: string | null;
  from_designation_name: string | null;
  to_designation_name: string | null;
  from_status: string;
  to_status: string;
  reason: string;
  created_at: string;
}

export interface HrEmployeeDocument {
  id: string;
  employee: string;
  document_type: string;
  title: string;
  original_filename: string;
  mime_type: string;
  file_size_bytes: number;
  version: number;
  replaces_document: string | null;
  is_latest: boolean;
  is_confidential: boolean;
  notes: string;
  created_at: string;
}

export interface HrQualification {
  id: string;
  employee: string;
  qualification_type: string;
  degree_or_certificate: string;
  specialization: string;
  institution: string;
  year_completed: number | null;
  verification_status: VerificationStatus;
}

export interface HrCredential {
  id: string;
  employee: string;
  employee_code: string;
  employee_name: string;
  department_name: string;
  credential_name: string;
  registration_number: string;
  issuing_authority: string;
  issued_date: string | null;
  expiry_date: string | null;
  verification_status: VerificationStatus;
  notes: string;
}

export interface HrRecruitmentRecord {
  id: string;
  requisition_code: string;
  candidate_name: string;
  candidate_email: string;
  candidate_phone: string;
  department: string;
  department_name: string;
  designation: string;
  designation_name: string;
  employment_type: string;
  employment_type_name: string;
  status: RecruitmentStatus;
  source: string;
  applied_date: string;
  expected_joining_date: string | null;
  interviewer_notes: string;
  hired_employee: string | null;
}

export interface HrOnboardingRecord {
  id: string;
  employee: string;
  employee_code: string;
  employee_name: string;
  department_name: string;
  recruitment_record: string | null;
  joining_date: string;
  status: OnboardingStatus;
  checklist: Record<string, boolean>;
  iam_access_requested: boolean;
  completed_at: string | null;
  notes: string;
}

export interface HrLeaveRecord {
  can_approve?: boolean;
  can_reject?: boolean;
  id: string;
  employee: string;
  leave_type: string;
  start_date: string;
  end_date: string;
  days_count: string;
  status: string;
  external_att_reference: string;
  reason: string;
  notes: string;
  created_at: string;
}

export interface HrTrainingRecord {
  id: string;
  employee: string;
  program_name: string;
  category: string;
  provider: string;
  start_date: string;
  completion_date: string | null;
  status: string;
  certificate_reference: string;
  notes: string;
}

export interface HrPerformanceReview {
  id: string;
  employee: string;
  review_period: string;
  review_date: string;
  reviewer_name: string;
  rating: number | null;
  status: string;
  summary: string;
  goals: string;
}

export interface HrEmergencyContact {
  id: string;
  employee: string;
  contact_name: string;
  relationship: string;
  phone: string;
  alternate_phone: string;
  address: string;
  is_primary: boolean;
}
