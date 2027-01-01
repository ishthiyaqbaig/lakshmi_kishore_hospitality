export type PatientSex = "male" | "female" | "other" | "unspecified";
export type PreferredLanguage = "en" | "te";
export type RegistrationSourceInput = "counter" | "rural";
export type ReferralSourceType =
  | "self"
  | "doctor"
  | "clinic_hospital"
  | "outreach_camp"
  | "government_scheme"
  | "other";

export interface GuardianInput {
  full_name: string;
  relationship: string | null;
  phone: string | null;
  email?: string | null;
  address?: string | null;
  is_primary?: boolean;
  is_legal_guardian?: boolean;
}

export interface EmergencyContactInput {
  contact_name: string;
  relationship: string | null;
  phone: string | null;
  priority_order?: number;
}

export interface ConsentInput {
  consent_type: string;
  consent_status: "granted" | "denied";
  witness_name: string | null;
  valid_until?: string | null;
}

export interface IdentifierInput {
  identifier_type: string;
  identifier_value: string;
  issuing_authority?: string | null;
  is_verified?: boolean;
  valid_from?: string | null;
  valid_to?: string | null;
}

export interface PatientRegistrationPayload {
  first_name: string;
  middle_name: string | null;
  last_name: string | null;
  date_of_birth: string | null;
  approximate_age: number | null;
  sex: PatientSex | null;
  blood_group: string | null;
  phone: string | null;
  mobile_secondary: string | null;
  email: string | null;
  preferred_language: PreferredLanguage;
  address_line: string | null;
  address_line_2: string | null;
  village: string | null;
  mandal: string | null;
  district: string | null;
  state: string | null;
  pin_code: string | null;
  registration_source: RegistrationSourceInput;
  is_assisted_registration?: boolean;
  shared_phone_belongs_to?: string | null;
  referral_source_type?: ReferralSourceType | null;
  referring_party_name?: string | null;
  referring_contact?: string | null;
  referral_notes?: string | null;
  guardian: GuardianInput | null;
  emergency_contact: EmergencyContactInput | null;
  consents: ConsentInput[];
  identifiers?: IdentifierInput[];
}

export interface AdvisoryDuplicateCandidate {
  patient_id: string;
  uhid: string;
  full_name: string;
  date_of_birth: string | null;
  approximate_age: number | null;
  sex: string | null;
  phone_masked: string | null;
  village: string | null;
  district: string | null;
  match_score: number;
  matched_on: string[];
  advisory_only: boolean;
}

export interface PatientSummary {
  id: string;
  uhid: string;
  patient_type: string;
  first_name: string | null;
  last_name: string | null;
  full_name: string;
  date_of_birth: string | null;
  approximate_age: number | null;
  sex: string | null;
  phone: string | null;
  email: string | null;
  village: string | null;
  district: string | null;
  identity_status: string;
  merged_into_patient_id?: string | null;
  registered_at: string;
}

export interface PatientGuardianItem {
  id: string;
  full_name: string;
  relationship: string | null;
  phone: string | null;
  email: string | null;
  address: string | null;
  is_primary: boolean;
  is_legal_guardian: boolean;
  is_active: boolean;
}

export interface PatientEmergencyContactItem {
  id: string;
  contact_name: string;
  relationship: string | null;
  phone: string | null;
  priority_order: number;
  is_active: boolean;
}

export interface PatientConsentItem {
  id: string;
  consent_type: string;
  consent_status: "granted" | "denied" | "withdrawn" | string;
  captured_at: string;
  captured_by_id?: string | null;
  witness_name: string | null;
  document_id?: string | null;
  valid_until?: string | null;
  withdrawn_at?: string | null;
  withdrawal_reason?: string | null;
}

export interface PatientIdentifierItem {
  id: string;
  identifier_type: string;
  identifier_value: string;
  issuing_authority: string | null;
  is_verified: boolean;
  verification_source?: "none" | "manual_staff_sighting" | "external_abdm" | string;
  verified_by_id?: string | null;
  verified_at?: string | null;
  valid_from?: string | null;
  valid_to?: string | null;
  is_active?: boolean;
  created_at?: string;
}

export interface PatientDetail extends PatientSummary {
  hospital_name?: string;
  /** Whether this canonical PAT record has a Patient.portal_user link. */
  portal_account_linked?: boolean | null;
  middle_name: string | null;
  gender_identity: string | null;
  blood_group: string | null;
  mobile_secondary: string | null;
  preferred_language: PreferredLanguage;
  address_line: string | null;
  address_line_2: string | null;
  mandal: string | null;
  state: string | null;
  pin_code: string | null;
  registration_source: string;
  is_assisted_registration?: boolean;
  shared_phone_belongs_to?: string | null;
  referral_source_type?: ReferralSourceType | null;
  referring_party_name?: string | null;
  referring_contact?: string | null;
  referral_notes?: string | null;
  guardians: PatientGuardianItem[];
  emergency_contacts: PatientEmergencyContactItem[];
  consents: PatientConsentItem[];
  identifiers: PatientIdentifierItem[];
}

export interface PatientRegistrationResult extends PatientDetail {
  duplicate_candidates: AdvisoryDuplicateCandidate[];
}

export interface PatientPatchPayload {
  first_name?: string;
  middle_name?: string | null;
  last_name?: string | null;
  date_of_birth?: string | null;
  approximate_age?: number | null;
  sex?: PatientSex | null;
  gender_identity?: string | null;
  blood_group?: string | null;
  phone?: string | null;
  mobile_secondary?: string | null;
  email?: string | null;
  preferred_language?: PreferredLanguage;
  address_line?: string | null;
  address_line_2?: string | null;
  village?: string | null;
  mandal?: string | null;
  district?: string | null;
  state?: string | null;
  pin_code?: string | null;
  is_assisted_registration?: boolean;
  shared_phone_belongs_to?: string | null;
  referral_source_type?: ReferralSourceType | null;
  referring_party_name?: string | null;
  referring_contact?: string | null;
  referral_notes?: string | null;
  guardian?: GuardianInput | null;
  emergency_contact?: EmergencyContactInput | null;
}

export interface GuardianPatchPayload {
  full_name?: string;
  relationship?: string | null;
  phone?: string | null;
  email?: string | null;
  address?: string | null;
  is_primary?: boolean;
  is_legal_guardian?: boolean;
  is_active?: boolean;
}

export interface EmergencyContactPatchPayload {
  contact_name?: string;
  relationship?: string | null;
  phone?: string | null;
  priority_order?: number;
  is_active?: boolean;
}

export interface IdentifierPatchPayload {
  issuing_authority?: string | null;
  is_verified?: boolean;
  valid_from?: string | null;
  valid_to?: string | null;
  is_active?: boolean;
}

export interface PatientPaginationMeta {
  page: number;
  page_size: number;
  count: number;
  total_pages: number;
  next: string | null;
  previous: string | null;
}
