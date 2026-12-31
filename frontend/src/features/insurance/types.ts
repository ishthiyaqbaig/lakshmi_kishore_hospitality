export interface InsuranceClaimDocument {
  id: string;
  document_number: string;
  document_category: string;
  title: string;
  file_name: string;
  created_at: string;
}

export interface InsuranceClaimHistoryEvent {
  id: string;
  from_status: string;
  to_status: string;
  event_type: string;
  actor: string | null;
  notes: string;
  occurred_at: string;
}

export interface InsuranceSettlement {
  settlement_number: string;
  approved_amount_snapshot: string;
  settled_amount: string;
  tds_deducted_amount: string;
  disallowed_amount: string;
  patient_copay_amount: string;
  payment_reference: string;
  settlement_date: string;
  finance_posting_status: string;
}

export interface InsurerMaster {
  id: string;
  insurer_code: string;
  name: string;
  insurer_type: string;
  payer_category: string;
  irdai_registration_no: string;
  supports_cashless: boolean;
  contact_email: string;
  helpline_number: string;
  is_active: boolean;
}

export interface InsurerUpsertPayload {
  insurer_code: string;
  name: string;
  insurer_type: string;
  payer_category: string;
  irdai_registration_no?: string;
  supports_cashless: boolean;
  external_adapter_key?: string;
  contact_email?: string;
  helpline_number?: string;
  is_active?: boolean;
}

export interface TpaMaster {
  id: string;
  tpa_code: string;
  name: string;
  license_number: string;
  insurer: string | null;
  insurer_code: string | null;
  helpline_number: string;
  is_active: boolean;
}

export interface TpaUpsertPayload {
  tpa_code: string;
  name: string;
  license_number?: string;
  insurer_id?: string | null;
  helpline_number?: string;
  is_active?: boolean;
}

export interface PatientInsurancePolicy {
  id: string;
  policy_record_number: string;
  patient: string;
  patient_uhid: string;
  insurer: string;
  insurer_code: string;
  tpa: string | null;
  tpa_code: string | null;
  policy_number: string;
  member_id: string;
  group_policy_name: string;
  plan_name: string;
  holder_relationship: string;
  sum_insured: string;
  copay_percentage: string;
  valid_from: string;
  valid_to: string;
  cashless_eligible: boolean;
  status: string;
}

export interface PatientInsurancePolicyCreatePayload {
  patient_id: string;
  insurer_id: string;
  tpa_id?: string | null;
  policy_number: string;
  member_id?: string;
  group_policy_name?: string;
  plan_name?: string;
  holder_relationship: string;
  sum_insured: string;
  copay_percentage: string;
  valid_from: string;
  valid_to: string;
  cashless_eligible: boolean;
}

export interface InsuranceEligibility {
  id: string;
  eligibility_number: string;
  patient: string;
  patient_uhid: string;
  policy: string;
  policy_number: string;
  verification_mode: string;
  eligibility_status: string;
  is_coverage_approved: boolean;
  external_reference: string;
  remarks: string;
  checked_at: string;
}

export interface InsuranceEligibilityCreatePayload {
  patient_id: string;
  policy_id: string;
  admission_id?: string | null;
  encounter_id?: string | null;
  verification_mode: string;
  eligibility_status: string;
  external_reference?: string;
  remarks?: string;
}

export interface InsuranceClaimReconciliation {
  claim_number: string;
  claim_status: string;
  invoice_number: string;
  invoice_status: string;
  currency: string;
  invoice_net_amount: string;
  invoice_balance_due: string;
  net_patient_payments: string;
  patient_copay_amount: string;
  copay_collected_amount: string;
  copay_outstanding: string;
  approved_amount: string;
  settled_amount: string;
  tds_deducted_amount: string;
  disallowed_amount: string;
  insurer_receivable_outstanding: string;
  residual_unreconciled_balance: string;
  reconciliation_status: string;
}

export interface InsuranceReceivableSummary {
  insurer_id: string;
  insurer_code: string;
  insurer_name: string;
  total_claims: number;
  total_claimed_amount: string;
  total_approved_amount: string;
  total_settled_amount: string;
  total_receivable_outstanding: string;
  total_disallowed_amount: string;
}

export interface InsuranceReportRow {
  key: string;
  name: string;
  count: number;
  claimed_amount: string;
  approved_amount: string;
  settled_amount: string;
  receivable_amount: string;
  disallowed_amount: string;
}

export interface InsuranceClaimStatusReport {
  filters: Record<string, string>;
  claim_count: number;
  claims_by_status: InsuranceReportRow[];
  claims_by_insurer: InsuranceReportRow[];
  claims_by_tpa: InsuranceReportRow[];
  preauthorizations_by_status: Array<{ status: string; count: number }>;
  eligibility_checks_by_status: Array<{ status: string; count: number }>;
  policy_expiries: Array<{
    policy_record_number: string;
    policy_number: string;
    patient_uhid: string;
    insurer_code: string;
    valid_to: string;
    status: string;
  }>;
  policy_expiry_range_required: boolean;
  amount_basis: string;
}

export interface InsuranceClaim {
  id: string;
  claim_number: string;
  patient: string;
  patient_uhid: string;
  policy: string;
  insurer: string;
  insurer_code: string;
  tpa: string | null;
  admission: string | null;
  encounter: string | null;
  invoice: string;
  invoice_number: string;
  preauth: string | null;
  is_cashless: boolean;
  claimed_amount: string;
  approved_amount: string;
  patient_copay_amount: string;
  copay_collected_amount: string;
  disallowed_amount: string;
  settled_amount: string;
  receivable_amount: string;
  status: string;
  resubmission_count: number;
  payer_claim_reference: string;
  rejection_reason: string;
  submitted_at: string | null;
  settled_at: string | null;
  version: number;
  documents: InsuranceClaimDocument[];
  history_events: InsuranceClaimHistoryEvent[];
  settlement: InsuranceSettlement | null;
  created_at: string;
  updated_at: string;
}

export interface InsurancePreAuthorization {
  id: string;
  preauth_number: string;
  patient: string;
  patient_uhid: string;
  policy: string;
  insurer: string;
  insurer_code: string;
  tpa: string | null;
  admission: string | null;
  encounter: string | null;
  eligibility_record: string | null;
  is_cashless_requested: boolean;
  requested_amount: string;
  approved_amount: string;
  insurer_auth_reference: string;
  clinical_justification: string;
  status: string;
  submitted_at: string | null;
  decided_at: string | null;
  decision_notes: string;
  version: number;
  created_at: string;
  updated_at: string;
}

// Kept for the shared mock API's legacy demo fixtures. The live insurance
// workspace uses the canonical backend contracts above.
export type InsuranceClaimStatus =
  | "draft"
  | "submitted"
  | "correction_requested"
  | "resubmitted"
  | "approved"
  | "rejected"
  | "closed";
export type InsuranceClaimAction =
  | "submit"
  | "request_correction"
  | "resubmit"
  | "record_response"
  | "close"
  | "billing_approve"
  | "billing_request_correction";
export type InsurancePayerOutcome =
  "approved" | "correction_requested" | "rejected";
export type InsuranceBillingReviewStatus =
  "pending" | "approved" | "correction_requested";

export interface DemoInsuranceClaim {
  id: string;
  claim_reference: string;
  patient_label: string;
  insurer_name: string;
  authorization_reference: string;
  billing_review_status: InsuranceBillingReviewStatus;
  billing_review_note: string | null;
  billing_reviewed_at: string | null;
  total_amount: string;
  currency: "INR";
  submitted_at: string | null;
  status: InsuranceClaimStatus;
  document_references: string[];
  services: Array<{
    service: string;
    service_date: string;
    amount: string;
    treatment_summary: string;
    charge_breakdown: Array<{ item: string; amount: string }>;
  }>;
  payer_response: string | null;
  resubmission_reason: string | null;
  history: Array<{
    action: string;
    actor: string;
    occurred_at: string;
    detail: string;
  }>;
}

export interface DemoInsuranceAuthorization {
  reference: string;
  patient_label: string;
  insurer_name: string;
  service_summary: string;
  requested_amount: string;
  requested_at: string;
  status: "pending" | "approved" | "correction_requested" | "rejected";
}
