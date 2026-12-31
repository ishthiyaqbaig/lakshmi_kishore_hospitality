import { PayerClearance } from "../billing/PayerClearance";
import { useEffect, useMemo, useState, type FormEvent } from "react";

import { Card } from "@/components/ui/card";
import { apiRequestLive, type ApiErrorEnvelope } from "@/lib/api/client";
import type { EffectivePermission } from "./moduleRegistry";

type JsonRecord = Record<string, unknown>;
type ModuleCode =
  | "ER" | "IPD" | "BED" | "OT" | "MAT" | "GOV" | "PRO" | "INV"
  | "TEL" | "RUR" | "MRD" | "QLT";

interface ResourceColumn {
  key: string;
  label: string;
}

interface MutationField {
  key: string;
  label: string;
  type?: "text" | "number" | "date" | "datetime-local" | "textarea" | "json" | "checkbox" | "select";
  required?: boolean;
  placeholder?: string;
  defaultFromRecord?: string;
  submitFalse?: boolean;
  options?: readonly { value: string; label: string }[];
}

interface CreateConfig {
  title: string;
  endpoint: string;
  permissionResource: string;
  permissionAction?: string;
  idempotencyHeader?: string;
  fields: readonly MutationField[];
  note: string;
}

interface RowActionConfig {
  label: string;
  method?: "POST" | "PATCH";
  endpointBase?: string;
  collectionEndpoint?: boolean;
  endpointSuffix: string;
  idempotencyHeader?: string;
  permissionResource: string;
  permissionAction: string;
  requiredPermissions?: readonly { resource: string; action: string }[];
  confirmation: string;
  fields?: readonly MutationField[];
}

interface ResourceConfig {
  title: string;
  permissionResource: string;
  permissionResources?: readonly string[];
  endpoint: string;
  columns: readonly ResourceColumn[];
  pagination?: boolean;
  queryFields?: readonly MutationField[];
  pathFields?: readonly string[];
  queryActionLabel?: string;
  create?: CreateConfig;
  additionalCreates?: readonly CreateConfig[];
  rowActions?: readonly RowActionConfig[];
}

interface PendingRowAction {
  action: RowActionConfig;
  record: JsonRecord;
  idempotencyKey?: string;
}

const RESOURCES: Record<ModuleCode, readonly ResourceConfig[]> = {
  ER: [
    { title: "Emergency visits", permissionResource: "visit", endpoint: "/emergency/visits/?page_size=50", columns: [{ key: "visit_number", label: "Visit" }, { key: "patient_name", label: "Patient" }, { key: "arrival_mode", label: "Arrival" }, { key: "chief_complaint", label: "Presenting complaint" }, { key: "status", label: "Status" }], create: { title: "Register emergency visit", endpoint: "/emergency/visits/", permissionResource: "visit", note: "A known patient ID is required here. Unidentified-patient registration has its own identity-review workflow.", fields: [{ key: "patient_id", label: "Patient ID (UUID)", required: true }, { key: "department_id", label: "Department ID (UUID)" }, { key: "chief_complaint", label: "Presenting complaint", required: true }] }, rowActions: [{ label: "Record triage", endpointSuffix: "triage/", idempotencyHeader: "Idempotency-Key", permissionResource: "triage", permissionAction: "create", confirmation: "Record triage for this emergency visit. Enter the assessed urgency; the backend validates and audits this clinical decision.", fields: [{ key: "triage_category", label: "Triage category", type: "select", required: true, options: [{ value: "red", label: "Red — immediate" }, { value: "orange", label: "Orange — very urgent" }, { value: "yellow", label: "Yellow — urgent" }, { value: "green", label: "Green — standard" }, { value: "black", label: "Expectant / deceased" }] }, { key: "priority_score", label: "Priority score (1–5)", type: "number" }, { key: "is_retriage", label: "This is a re-triage", type: "checkbox" }, { key: "temperature_c", label: "Temperature (°C)", type: "number" }, { key: "pulse_bpm", label: "Pulse (bpm)", type: "number" }, { key: "respiratory_rate", label: "Respiratory rate", type: "number" }, { key: "systolic_bp_mmhg", label: "Systolic BP", type: "number" }, { key: "diastolic_bp_mmhg", label: "Diastolic BP", type: "number" }, { key: "spo2_percent", label: "SpO₂ (%)", type: "number" }, { key: "gcs_score", label: "GCS score", type: "number" }, { key: "pain_score", label: "Pain score", type: "number" }] }, { label: "Record clinical assessment", endpointSuffix: "assessments/", permissionResource: "assessment", permissionAction: "create", confirmation: "Record clinician-authored assessment and treatment actually provided. EMR synchronization is audited by the API.", fields: [{ key: "assessment_summary", label: "Assessment", type: "textarea", required: true }, { key: "treatment_given", label: "Treatment given", type: "textarea" }, { key: "provisional_diagnosis_text", label: "Provisional diagnosis" }, { key: "sync_to_emr", label: "Sync finalized note to EMR", type: "checkbox" }] }] },
    { title: "Emergency disposition", permissionResource: "visit", endpoint: "/emergency/visits/?page_size=50", columns: [{ key: "visit_number", label: "Visit" }, { key: "patient_name", label: "Patient" }, { key: "status", label: "Status" }, { key: "admitted_admission_id", label: "Linked admission" }], rowActions: [{ label: "Assign observation bed", endpointSuffix: "observation-bed/", idempotencyHeader: "Idempotency-Key", permissionResource: "observation_bed", permissionAction: "create", confirmation: "Assign a real, clean observation bed. The API validates bed readiness, patient state and access; dirty beds are rejected.", fields: [{ key: "bed_id", label: "Clean ER bed ID (UUID)", required: true }] }, { label: "Complete clinical disposition", endpointSuffix: "disposition/", idempotencyHeader: "Idempotency-Key", permissionResource: "disposition", permissionAction: "create", confirmation: "Submit the treating clinician's disposition. Admission requires a clean target bed and valid department; the backend performs the transfer atomically and prevents duplicate decisions.", fields: [{ key: "disposition_type", label: "Disposition", type: "select", required: true, options: [{ value: "discharge_home", label: "Discharge home" }, { value: "admit_ipd", label: "Admit to inpatient care" }, { value: "refer_internal_opd", label: "Refer to internal OPD" }, { value: "refer_external", label: "Transfer externally" }, { value: "lama", label: "Left without being seen" }, { value: "expired", label: "Expired" }] }, { key: "target_department_id", label: "Destination department UUID" }, { key: "bed_id", label: "Clean destination bed UUID" }, { key: "provisional_diagnosis", label: "Provisional diagnosis", type: "textarea" }, { key: "clinical_summary", label: "Clinical summary", type: "textarea" }, { key: "disposition_notes", label: "Disposition notes", type: "textarea" }] }] },
  ],
  IPD: [{ title: "Admissions", permissionResource: "admission", endpoint: "/ipd/admissions/?page_size=50", columns: [{ key: "admission_number", label: "Admission" }, { key: "patient_name", label: "Patient" }, { key: "admission_status", label: "Status" }, { key: "ward_name", label: "Ward" }, { key: "bed_code", label: "Bed" }], create: { title: "Create admission request", endpoint: "/ipd/admissions/", permissionResource: "admission", note: "The server validates admission eligibility, active department/doctor/bed records, conflicts and required approval. IDs must refer to records visible to this workspace.", fields: [{ key: "admission_source", label: "Admission source", type: "select", required: true, options: [{ value: "opd_recommendation", label: "OPD recommendation" }, { value: "emergency_referral", label: "Emergency referral" }, { value: "direct_inpatient", label: "Direct planned admission" }] }, { key: "admission_category", label: "Admission category", type: "select", required: true, options: [{ value: "medical", label: "Medical" }, { value: "surgical", label: "Surgical" }, { value: "icu", label: "Critical care / ICU" }, { value: "maternity", label: "Maternity" }, { value: "pediatric", label: "Pediatric" }, { value: "observation", label: "Observation" }, { value: "isolation", label: "Isolation care" }] }, { key: "patient_id", label: "Patient ID (UUID)", required: true }, { key: "department_id", label: "Department ID (UUID)", required: true }, { key: "admitting_doctor_id", label: "Admitting doctor ID (UUID)" }, { key: "provisional_diagnosis", label: "Provisional diagnosis", required: true }, { key: "chief_complaint", label: "Chief complaint", required: true }, { key: "clinical_summary", label: "Clinical summary", required: true }, { key: "bed_id", label: "Requested bed ID (UUID)" }] }, rowActions: [{ label: "Transfer to clean bed", endpointSuffix: "transfer-bed/", idempotencyHeader: "Idempotency-Key", permissionResource: "bed_transfer", permissionAction: "create", confirmation: "Transfer this inpatient to a clean bed. The API checks availability and releases the prior bed into cleaning.", fields: [{ key: "to_bed_id", label: "Destination bed UUID", required: true }, { key: "reason", label: "Transfer reason", type: "textarea", required: true }] }, { label: "Record ward progress note", endpointSuffix: "progress-notes/", permissionResource: "progress_note", permissionAction: "create", confirmation: "Enter the responsible clinician's documented assessment and plan. The API synchronizes the finalized note to EMR.", fields: [{ key: "note_type", label: "Note type", type: "select", required: true, options: [{ value: "round_note", label: "Ward round" }, { value: "clinical_progress", label: "Clinical progress" }] }, { key: "subjective", label: "Subjective", type: "textarea" }, { key: "objective", label: "Objective", type: "textarea" }, { key: "assessment", label: "Assessment", type: "textarea", required: true }, { key: "plan", label: "Plan", type: "textarea", required: true }, { key: "sync_to_emr", label: "Sync to EMR", type: "checkbox" }] }, { label: "Create inpatient order", endpointSuffix: "orders/", permissionResource: "order", permissionAction: "create", confirmation: "Create a clinically indicated order. Link a lab, radiology or medication order when applicable; the API enforces its prerequisites.", fields: [{ key: "order_category", label: "Category", type: "select", required: true, options: [{ value: "laboratory", label: "Laboratory" }, { value: "radiology", label: "Radiology" }, { value: "medication", label: "Medication" }, { value: "nursing_task", label: "Nursing task" }, { value: "icu_consult", label: "ICU consult" }, { value: "ot_procedure", label: "OT procedure" }, { value: "maternity_care", label: "Maternity" }, { value: "dietary", label: "Dietary" }, { value: "physiotherapy", label: "Physiotherapy" }, { value: "other", label: "Other" }] }, { key: "title", label: "Order", required: true }, { key: "instructions", label: "Instructions", type: "textarea" }, { key: "priority", label: "Priority", type: "select", options: [{ value: "routine", label: "Routine" }, { value: "urgent", label: "Urgent" }, { value: "stat", label: "STAT" }] }, { key: "linked_resource_id", label: "Existing order UUID" }, { key: "service_code", label: "Approved service code" }, { key: "post_charge", label: "Post approved charge", type: "checkbox" }] }, { label: "Initiate discharge", endpointSuffix: "initiate-discharge/", permissionResource: "admission", permissionAction: "update", confirmation: "Start discharge readiness for this inpatient. This does not finalize discharge or release the bed.", fields: [{ key: "discharge_notes", label: "Readiness notes", type: "textarea" }] }, { label: "Complete discharge", endpointSuffix: "discharge/", idempotencyHeader: "Idempotency-Key", permissionResource: "admission", permissionAction: "release", confirmation: "Finalize discharge, create the final summary, complete the encounter and release the bed into cleaning. The API enforces clinical and financial prerequisites.", fields: [{ key: "discharge_type", label: "Discharge type", type: "select", required: true, options: [{ value: "routine", label: "Routine medical discharge" }, { value: "lama", label: "Left against medical advice" }, { value: "referred", label: "Referred to higher center" }, { value: "absconded", label: "Absconded" }, { value: "expired", label: "Expired" }, { value: "transfer_out", label: "Transferred out" }] }, { key: "final_diagnosis", label: "Final diagnosis", type: "textarea", required: true }, { key: "hospital_course", label: "Hospital course", type: "textarea", required: true }, { key: "procedures_performed", label: "Procedures performed", type: "textarea" }, { key: "discharge_medications_note", label: "Discharge medication instructions", type: "textarea" }, { key: "follow_up_instructions", label: "Follow-up instructions", type: "textarea" }, { key: "follow_up_date", label: "Follow-up date", type: "date" }, { key: "condition_at_discharge", label: "Condition at discharge" }, { key: "discharge_notes", label: "Discharge notes", type: "textarea" }] }] }],
  BED: [
    { title: "Bed occupancy", permissionResource: "bed", endpoint: "/beds/occupancy/", columns: [{ key: "ward_name", label: "Ward" }, { key: "room_number", label: "Room" }, { key: "bed_code", label: "Bed" }, { key: "status", label: "Status" }, { key: "patient_name", label: "Patient" }] },
    { title: "Beds", permissionResource: "bed", endpoint: "/beds/?page_size=50", columns: [{ key: "bed_code", label: "Bed" }, { key: "bed_label", label: "Label" }, { key: "room_number", label: "Room" }, { key: "ward_name", label: "Ward" }, { key: "status", label: "Status" }, { key: "version", label: "Version" }], create: { title: "Register bed", endpoint: "/beds/", permissionResource: "bed", permissionAction: "configure", note: "A room UUID must refer to an active room in an authorized department. The backend enforces uniqueness, capacity and policy.", fields: [{ key: "room_id", label: "Room ID (UUID)", required: true }, { key: "bed_code", label: "Bed code", required: true }, { key: "bed_label", label: "Bed label", required: true }, { key: "bed_type", label: "Bed type", type: "select", required: true, options: [{ value: "standard", label: "Standard" }, { value: "electric", label: "Electric" }, { value: "icu_ventilator", label: "ICU / ventilator" }, { value: "pediatric", label: "Pediatric" }, { value: "maternity", label: "Maternity" }, { value: "er_trolley", label: "ER trolley" }] }, { key: "is_isolation_bed", label: "Isolation bed", type: "checkbox" }] }, rowActions: [{ label: "Reserve for patient", endpointSuffix: "reserve/", idempotencyHeader: "Idempotency-Key", permissionResource: "bed", permissionAction: "allocate", confirmation: "Reserve a clean available bed for the identified patient. The API enforces state, identity and department scope.", fields: [{ key: "patient_id", label: "Patient UUID", required: true }, { key: "notes", label: "Reservation note" }] }, { label: "Allocate to patient", endpointSuffix: "allocate/", idempotencyHeader: "Idempotency-Key", permissionResource: "bed", permissionAction: "allocate", confirmation: "Allocate this clean bed to the identified patient. Existing reservations must match and backend conflict checks remain authoritative.", fields: [{ key: "patient_id", label: "Patient UUID", required: true }, { key: "notes", label: "Allocation note" }] }, { label: "Cancel reservation", endpointSuffix: "cancel-reservation/", idempotencyHeader: "Idempotency-Key", permissionResource: "bed", permissionAction: "allocate", confirmation: "Cancel the selected bed reservation. The API restores availability only when the reservation state permits it.", fields: [{ key: "reason", label: "Cancellation reason", type: "textarea", required: true }] }, { label: "Release occupied bed", endpointSuffix: "release/", idempotencyHeader: "Idempotency-Key", permissionResource: "bed", permissionAction: "release", confirmation: "Release the occupied bed into the cleaning workflow. It will remain unavailable until cleaning is approved.", fields: [{ key: "reason", label: "Release reason", type: "textarea", required: true }] }, { label: "Transition bed status", endpointSuffix: "status/", idempotencyHeader: "Idempotency-Key", permissionResource: "bed", permissionAction: "update", confirmation: "Request a cleaning, isolation, or maintenance transition. The API checks the current status, permission, and version before applying it.", fields: [{ key: "action", label: "Transition", type: "select", required: true, options: [{ value: "request_cleaning", label: "Request cleaning" }, { value: "start_cleaning", label: "Start cleaning" }, { value: "complete_cleaning", label: "Complete cleaning" }, { value: "set_isolation", label: "Place isolation hold" }, { value: "clear_isolation", label: "Clear isolation hold" }, { value: "set_maintenance", label: "Place under maintenance" }, { value: "clear_maintenance", label: "Clear maintenance" }] }, { key: "reason", label: "Reason / audit note", type: "textarea" }, { key: "expected_version", label: "Current record version", type: "number", required: true, defaultFromRecord: "version" }] }] },
  ],
  OT: [
    { title: "Surgery schedule", permissionResource: "surgery", endpoint: "/ot/surgeries/?page_size=50", columns: [{ key: "surgery_number", label: "Surgery" }, { key: "procedure_name", label: "Procedure" }, { key: "patient_name", label: "Patient" }, { key: "scheduled_start_at", label: "Scheduled start" }, { key: "consent_verified", label: "Consent verified" }, { key: "preop_assessment_completed", label: "Pre-op complete" }, { key: "cssd_sterile_verified", label: "CSSD verified" }, { key: "who_checklist_completed", label: "WHO checks complete" }, { key: "status", label: "Status" }], create: { title: "Schedule surgery", endpoint: "/ot/surgeries/", permissionResource: "surgery", idempotencyHeader: "Idempotency-Key", note: "The backend validates theatre availability, staff assignments and schedule conflicts; booking a slot is not confirmed until accepted by the API.", fields: [{ key: "patient_id", label: "Patient ID (UUID)", required: true }, { key: "admission_id", label: "Admission ID (UUID)" }, { key: "encounter_id", label: "Encounter ID (UUID)" }, { key: "ot_room_id", label: "Theatre room ID (UUID)", required: true }, { key: "primary_surgeon_id", label: "Primary surgeon ID (UUID)", required: true }, { key: "anaesthetist_id", label: "Anaesthetist ID (UUID)" }, { key: "procedure_name", label: "Procedure", required: true }, { key: "preop_diagnosis", label: "Pre-operative diagnosis", required: true }, { key: "scheduled_start_at", label: "Scheduled start", type: "datetime-local", required: true }, { key: "scheduled_end_at", label: "Scheduled end", type: "datetime-local", required: true }, { key: "urgency", label: "Urgency", type: "select", required: true, options: [{ value: "elective", label: "Elective" }, { value: "urgent", label: "Urgent" }, { value: "emergency", label: "Emergency" }] }, { key: "laterality", label: "Laterality", type: "select", options: [{ value: "not_applicable", label: "Not applicable" }, { value: "left", label: "Left" }, { value: "right", label: "Right" }, { value: "bilateral", label: "Bilateral" }] }, { key: "service_code", label: "Approved service code (optional)" }, { key: "notes", label: "Scheduling notes", type: "textarea" }] }, rowActions: [
      { label: "Verify surgical consent", endpointSuffix: "verify-consent/", permissionResource: "consent", permissionAction: "approve", confirmation: "Link and verify the patient's existing granted consent. The API checks patient identity, withdrawal and expiry; it cannot capture consent.", fields: [{ key: "consent_id", label: "Patient consent ID (UUID)", required: true }] },
      { label: "Record pre-op assessment", endpointSuffix: "preop-assessment/", permissionResource: "preop", permissionAction: "create", confirmation: "Record a clinician's actual pre-operative assessment. The API snapshots active allergies and may postpone surgery if the patient is assessed unfit.", fields: [{ key: "asa_class", label: "ASA classification", type: "select", required: true, options: [{ value: "asa_i", label: "ASA I" }, { value: "asa_ii", label: "ASA II" }, { value: "asa_iii", label: "ASA III" }, { value: "asa_iv", label: "ASA IV" }, { value: "asa_v", label: "ASA V" }, { value: "asa_vi", label: "ASA VI" }] }, { key: "is_emergency_asa", label: "Emergency ASA classification", type: "checkbox" }, { key: "npo_status_confirmed", label: "NPO status checked and confirmed", type: "checkbox", required: true }, { key: "npo_hours", label: "Hours since oral intake", type: "number", required: true }, { key: "airway_assessment", label: "Airway assessment", type: "textarea", required: true }, { key: "allergy_review_confirmed", label: "Active allergies reviewed", type: "checkbox", required: true }, { key: "baseline_vitals", label: "Baseline vitals (JSON)", type: "json" }, { key: "fitness_status", label: "Fitness decision", type: "select", required: true, options: [{ value: "fit", label: "Fit for surgery / anaesthesia" }, { value: "fit_with_precautions", label: "Fit with documented precautions" }, { value: "unfit_deferred", label: "Unfit / surgery deferred" }] }, { key: "clinical_notes", label: "Clinical notes", type: "textarea", required: true }] },
      { label: "Verify CSSD sterile batch", endpointSuffix: "verify-sterile-batch/", permissionResource: "sterile_batch", permissionAction: "approve", confirmation: "Verify the actual instrument pack and sterilization batch against the hospital CSSD contract. Missing or invalid contracts fail closed and block surgery start.", fields: [{ key: "batch_number", label: "CSSD batch number", required: true }, { key: "instrument_pack_code", label: "Instrument pack code", required: true }] },
      { label: "Record anaesthesia", endpointSuffix: "anaesthesia/", permissionResource: "anaesthesia", permissionAction: "create", confirmation: "Record the anaesthesia actually administered and monitoring observed. Only authorized anaesthesia staff should submit this clinical record.", fields: [{ key: "anaesthesia_type", label: "Anaesthesia type", type: "select", required: true, options: [{ value: "general", label: "General" }, { value: "spinal", label: "Spinal" }, { value: "epidural", label: "Epidural" }, { value: "regional_block", label: "Regional block" }, { value: "local", label: "Local" }, { value: "sedation_monitored", label: "Monitored sedation" }] }, { key: "induction_at", label: "Induction time", type: "datetime-local" }, { key: "emergence_at", label: "Emergence time", type: "datetime-local" }, { key: "airway_device", label: "Airway device" }, { key: "monitoring_summary", label: "Monitoring summary", type: "textarea", required: true }, { key: "medications_administered", label: "Medications administered (JSON array)", type: "json", placeholder: "[]" }, { key: "iv_fluids_ml", label: "IV fluids (mL)", type: "number" }, { key: "estimated_blood_loss_ml", label: "Estimated blood loss (mL)", type: "number" }, { key: "complications", label: "Complications", type: "textarea" }] },
      { label: "Finalize operative note", endpointSuffix: "operative-note/", permissionResource: "operative_note", permissionAction: "create", confirmation: "Finalize this surgeon-authored operative note. The backend also synchronizes the note to the patient's EMR and, when linked, the inpatient progress record. Finalized notes cannot be silently replaced.", fields: [{ key: "postop_diagnosis", label: "Post-operative diagnosis", required: true }, { key: "procedure_performed", label: "Procedure performed", type: "textarea", required: true }, { key: "operative_findings", label: "Operative findings", type: "textarea", required: true }, { key: "implants_used", label: "Implants used", type: "textarea" }, { key: "specimens_collected", label: "Specimens collected", type: "textarea" }, { key: "blood_loss_ml", label: "Blood loss (mL)", type: "number" }, { key: "complications", label: "Complications", type: "textarea" }, { key: "postop_orders", label: "Post-operative orders", type: "textarea" }] },
      { label: "Complete procedure to PACU", endpointSuffix: "complete/", idempotencyHeader: "Idempotency-Key", permissionResource: "surgery", permissionAction: "update", confirmation: "Complete only after the surgical team has recorded WHO Sign-Out and reconciled counts. The backend moves the theatre to cleaning and the patient to PACU; it posts a charge only from an approved linked service or supplied service code.", fields: [{ key: "service_code", label: "Approved billing service code (optional if linked to surgery)" }, { key: "notes", label: "Handoff notes", type: "textarea" }] },
      { label: "Record WHO safety checklist phase", endpointSuffix: "checklist/", permissionResource: "checklist", permissionAction: "update", confirmation: "Record only checks physically completed by the surgical team for the selected WHO phase. The API enforces phase order, consent and sterile-batch dependencies.", fields: [{ key: "phase", label: "Checklist phase", type: "select", required: true, options: [{ value: "sign_in", label: "Sign-In" }, { value: "time_out", label: "Time-Out" }, { value: "sign_out", label: "Sign-Out" }] }, { key: "identity_site_confirmed", label: "Sign-In: identity and site confirmed", type: "checkbox" }, { key: "consent_confirmed", label: "Sign-In: consent confirmed", type: "checkbox" }, { key: "allergy_airway_checked", label: "Sign-In: allergies and airway checked", type: "checkbox" }, { key: "anaesthesia_safety_checked", label: "Sign-In: anaesthesia safety checked", type: "checkbox" }, { key: "team_introduced", label: "Time-Out: team introduced", type: "checkbox" }, { key: "procedure_site_confirmed", label: "Time-Out: procedure and site confirmed", type: "checkbox" }, { key: "antibiotic_prophylaxis_confirmed", label: "Time-Out: antibiotic prophylaxis confirmed", type: "checkbox" }, { key: "critical_events_reviewed", label: "Time-Out: critical events reviewed", type: "checkbox" }, { key: "sterile_validation_id", label: "Verified sterile batch validation ID (UUID)" }, { key: "procedure_recorded", label: "Sign-Out: procedure recorded", type: "checkbox" }, { key: "counts_reconciled", label: "Sign-Out: counts reconciled", type: "checkbox" }, { key: "specimens_labelled", label: "Sign-Out: specimens labelled", type: "checkbox" }, { key: "equipment_issues_notes", label: "Sign-Out: equipment issues", type: "textarea" }, { key: "notes", label: "Checklist notes", type: "textarea" }] },
      { label: "Start surgery", endpointSuffix: "start/", idempotencyHeader: "Idempotency-Key", permissionResource: "surgery", permissionAction: "update", confirmation: "Start this scheduled operation. The API requires verified consent, fit pre-op assessment, verified CSSD batch, completed WHO Sign-In/Time-Out and an available sterile-certified theatre room.", fields: [] },
      { label: "Record PACU recovery", endpointSuffix: "recovery/", permissionResource: "recovery", permissionAction: "update", confirmation: "Enter the patient's actual PACU observations and checks. The API accepts updates only while the surgery is in recovery.", fields: [{ key: "aldrete_score", label: "Aldrete score (0–10)", type: "number" }, { key: "pain_score", label: "Pain score (0–10)", type: "number" }, { key: "vital_signs_snapshot", label: "Vital signs snapshot (JSON)", type: "json" }, { key: "bleeding_checked", label: "Bleeding checked", type: "checkbox" }, { key: "nausea_vomiting_controlled", label: "Nausea/vomiting controlled", type: "checkbox" }, { key: "recovery_notes", label: "Recovery notes", type: "textarea" }] },
      { label: "Discharge from PACU", endpointSuffix: "recovery/discharge-to-ward/", permissionResource: "recovery", permissionAction: "release", confirmation: "Record an authorized PACU disposition. This action does not arrange an ICU bed; high-acuity patients require the separate ICU admission and verified-bed workflow.", fields: [{ key: "disposition", label: "Disposition", type: "select", required: true, options: [{ value: "ward_return", label: "Return to inpatient ward" }, { value: "day_care_discharge", label: "Day-care discharge" }] }, { key: "aldrete_score", label: "Aldrete score (0–10)", type: "number" }, { key: "recovery_notes", label: "Discharge notes", type: "textarea" }] },
      { label: "Record inventory-verified consumable", endpointSuffix: "consumables/", idempotencyHeader: "Idempotency-Key", permissionResource: "consumable", permissionAction: "create", confirmation: "Record an item actually used in this procedure. The API decrements stock only after the configured inventory contract verifies the exact item lot and quantity.", fields: [{ key: "item_code", label: "Inventory item code", required: true }, { key: "lot_number", label: "Lot number", required: true }, { key: "quantity", label: "Quantity used", type: "number", required: true }, { key: "service_code", label: "Approved service code (optional)" }, { key: "description", label: "Usage description" }] },
      { label: "Post approved OT charge", endpointSuffix: "charges/", idempotencyHeader: "Idempotency-Key", permissionResource: "charge", permissionAction: "create", confirmation: "Post only an approved service/tariff charge for this surgery. The API verifies the linked billing contract and uses the charge key for idempotency.", fields: [{ key: "service_code", label: "Approved service code", required: true }, { key: "charge_key", label: "Unique charge key", required: true }, { key: "quantity", label: "Quantity", type: "number", required: true }, { key: "description", label: "Charge description", required: true }] },
      { label: "Reschedule surgery", endpointSuffix: "reschedule/", idempotencyHeader: "Idempotency-Key", permissionResource: "surgery", permissionAction: "update", confirmation: "Reschedule a case only after confirming the patient, surgeon, room and team availability. The backend rejects overlapping bookings and invalid states.", fields: [{ key: "scheduled_start_at", label: "New start time", type: "datetime-local", required: true }, { key: "scheduled_end_at", label: "New end time", type: "datetime-local", required: true }, { key: "ot_room_id", label: "New theatre room ID (UUID)" }, { key: "reason", label: "Reason", type: "textarea" }] },
      { label: "Cancel surgery", endpointSuffix: "cancel/", idempotencyHeader: "Idempotency-Key", permissionResource: "surgery", permissionAction: "cancel", confirmation: "Cancel a case only after confirming the clinical team decision and notifying the patient/team through the hospital workflow. This action is audited and state-limited.", fields: [{ key: "reason", label: "Cancellation reason", type: "textarea", required: true }] },
    ] },
    { title: "Theatre rooms", permissionResource: "room", endpoint: "/ot/rooms/?page_size=50", columns: [{ key: "room_code", label: "Room" }, { key: "name", label: "Name" }, { key: "room_type", label: "Type" }, { key: "status", label: "Status" }], rowActions: [{ label: "Mark room cleaned", endpointSuffix: "mark-cleaned/", permissionResource: "room", permissionAction: "update", confirmation: "Confirm theatre terminal cleaning and release criteria are complete. The server accepts this only from the required cleaning state.", fields: [] }] },
    { title: "Check OT availability", permissionResource: "surgery", endpoint: "/ot/availability/", queryActionLabel: "Check room and surgeon availability", queryFields: [{ key: "start_at", label: "Start time (ISO datetime)", required: true }, { key: "end_at", label: "End time (ISO datetime)", required: true }, { key: "ot_room_id", label: "Theatre room ID (UUID)" }, { key: "doctor_id", label: "Surgeon ID (UUID)" }], columns: [{ key: "room_conflicts", label: "Theatre conflicts" }, { key: "surgeon_conflicts", label: "Surgeon conflicts" }, { key: "opd_schedules", label: "OPD schedule conflicts" }] },
  ],
  MAT: [
    {
      title: "Maternity episodes", permissionResource: "admission", endpoint: "/maternity/episodes/?page_size=50",
      columns: [{ key: "episode_number", label: "Episode" }, { key: "mother_name", label: "Patient" }, { key: "gestational_age_weeks", label: "Gestation (weeks)" }, { key: "edd_date", label: "Estimated due date" }, { key: "risk_category", label: "Risk" }, { key: "status", label: "Status" }],
      create: { title: "Open maternity episode", endpoint: "/maternity/episodes/", permissionResource: "admission", note: "Link this episode to a real patient and clinical admission. The backend enforces department, bed and care-team permissions.", fields: [{ key: "patient_id", label: "Patient ID (UUID)", required: true }, { key: "admission_id", label: "Inpatient admission ID (UUID)" }, { key: "encounter_id", label: "Encounter ID (UUID)" }, { key: "department_id", label: "Department ID (UUID)" }, { key: "bed_id", label: "Maternity bed ID (UUID)" }, { key: "attending_obstetrician_id", label: "Attending obstetrician ID (UUID)" }, { key: "admission_indication", label: "Admission indication", type: "textarea", required: true }, { key: "gravida", label: "Gravida", type: "number" }, { key: "para", label: "Para", type: "number" }, { key: "living_children", label: "Living children", type: "number" }, { key: "abortions", label: "Abortions", type: "number" }, { key: "lmp_date", label: "Last menstrual period", type: "date" }, { key: "edd_date", label: "Estimated due date", type: "date" }, { key: "gestational_age_weeks", label: "Gestational age (weeks)", type: "number" }, { key: "gestational_age_days", label: "Additional days", type: "number" }, { key: "fetus_count_expected", label: "Expected fetus count", type: "number" }, { key: "presentation", label: "Presentation" }, { key: "maternal_blood_group", label: "Maternal blood group" }, { key: "rh_status", label: "Rh status", type: "select", options: [{ value: "positive", label: "Positive" }, { value: "negative", label: "Negative" }, { value: "unknown", label: "Unknown" }] }, { key: "risk_category", label: "Risk category", type: "select", options: [{ value: "low_risk", label: "Low risk" }, { value: "moderate_risk", label: "Moderate risk" }, { value: "high_risk", label: "High risk" }, { value: "critical", label: "Critical" }] }, { key: "high_risk_factors", label: "High-risk factors", type: "textarea" }, { key: "antenatal_notes", label: "Antenatal notes", type: "textarea" }] },
      rowActions: [
        { label: "Update episode and risk", method: "PATCH", endpointSuffix: "", permissionResource: "admission", permissionAction: "update", confirmation: "Update only verified antenatal context and clinician-assessed status/risk. State changes are validated by the API.", fields: [{ key: "status", label: "Episode status", type: "select", options: [{ value: "antenatal_admitted", label: "Antenatal admitted" }, { value: "in_labour", label: "In labour" }, { value: "delivered_postnatal", label: "Delivered / postnatal" }] }, { key: "risk_category", label: "Risk category", type: "select", options: [{ value: "low_risk", label: "Low risk" }, { value: "moderate_risk", label: "Moderate risk" }, { value: "high_risk", label: "High risk" }, { value: "critical", label: "Critical" }] }, { key: "gestational_age_weeks", label: "Gestation (weeks)", type: "number" }, { key: "gestational_age_days", label: "Additional days", type: "number" }, { key: "fetus_count_expected", label: "Expected fetus count", type: "number" }, { key: "presentation", label: "Presentation" }, { key: "maternal_blood_group", label: "Blood group" }, { key: "rh_status", label: "Rh status", type: "select", options: [{ value: "positive", label: "Positive" }, { value: "negative", label: "Negative" }, { value: "unknown", label: "Unknown" }] }, { key: "high_risk_factors", label: "High-risk factors", type: "textarea" }, { key: "antenatal_notes", label: "Antenatal notes", type: "textarea" }] },
        { label: "Record delivery outcome", endpointSuffix: "labour-delivery/", permissionResource: "labour", permissionAction: "create", requiredPermissions: [{ resource: "labour", action: "update" }], confirmation: "Record clinician-confirmed labour and delivery details only. Actual care escalation remains governed by the clinical team and backend safeguards.", fields: [{ key: "labour_onset_type", label: "Labour onset", type: "select", required: true, options: [{ value: "spontaneous", label: "Spontaneous" }, { value: "induced", label: "Induced" }, { value: "elective_caesarean", label: "Elective caesarean" }, { value: "emergency_caesarean", label: "Emergency caesarean" }, { value: "precipitate", label: "Precipitate labour" }] }, { key: "labour_started_at", label: "Labour started at", type: "datetime-local" }, { key: "delivery_mode", label: "Delivery mode", type: "select", required: true, options: [{ value: "normal_vaginal", label: "Normal vaginal" }, { value: "assisted_vaginal_vacuum", label: "Vacuum assisted" }, { value: "assisted_vaginal_forceps", label: "Forceps assisted" }, { value: "lscs_elective", label: "Elective LSCS" }, { value: "lscs_emergency", label: "Emergency LSCS" }, { value: "vbac", label: "VBAC" }] }, { key: "delivery_completed_at", label: "Delivery completed at", type: "datetime-local", required: true }, { key: "maternal_outcome", label: "Maternal outcome", type: "select", required: true, options: [{ value: "stable", label: "Stable" }, { value: "postpartum_hemorrhage", label: "Postpartum hemorrhage" }, { value: "preeclampsia_escalation", label: "Preeclampsia / eclampsia escalation" }, { value: "icu_transfer_needed", label: "Critical / ICU transfer indicated" }, { value: "expired", label: "Maternal mortality" }] }, { key: "estimated_blood_loss_ml", label: "Estimated blood loss (mL)", type: "number" }, { key: "placenta_delivered_complete", label: "Placenta complete", type: "checkbox", submitFalse: true }, { key: "third_stage_notes", label: "Third-stage notes", type: "textarea" }] },
        { label: "Register newborn", endpointBase: "/maternity/episodes/{id}/newborns/", endpointSuffix: "", collectionEndpoint: true, permissionResource: "newborn", permissionAction: "create", confirmation: "Register the newborn from the verified delivery record. A new patient UHID is created and linked; submit actual birth measurements and care status.", fields: [{ key: "birth_order", label: "Birth order", type: "number" }, { key: "plurality_total", label: "Total plurality", type: "number" }, { key: "baby_first_name", label: "Baby first name" }, { key: "baby_middle_name", label: "Baby middle name" }, { key: "delivery_outcome", label: "Delivery outcome", type: "select", options: [{ value: "live_birth", label: "Live birth" }, { value: "stillbirth_fresh", label: "Fresh stillbirth" }, { value: "stillbirth_macerated", label: "Macerated stillbirth" }, { value: "neonatal_resuscitation_required", label: "Live birth requiring resuscitation" }] }, { key: "sex", label: "Sex", type: "select", options: [{ value: "male", label: "Male" }, { value: "female", label: "Female" }, { value: "other", label: "Other" }, { value: "unspecified", label: "Unspecified" }] }, { key: "delivered_at", label: "Delivery time", type: "datetime-local" }, { key: "birth_weight_grams", label: "Birth weight (grams)", type: "number" }, { key: "birth_length_cm", label: "Length (cm)", type: "number" }, { key: "head_circumference_cm", label: "Head circumference (cm)", type: "number" }, { key: "apgar_1_min", label: "APGAR at 1 minute", type: "number" }, { key: "apgar_5_min", label: "APGAR at 5 minutes", type: "number" }, { key: "resuscitation_notes", label: "Resuscitation notes", type: "textarea" }, { key: "congenital_anomalies_notes", label: "Anomaly notes", type: "textarea" }, { key: "vitamin_k_given", label: "Vitamin K given", type: "checkbox", submitFalse: true }, { key: "bcg_given", label: "BCG given", type: "checkbox", submitFalse: true }, { key: "opv_zero_given", label: "OPV zero given", type: "checkbox", submitFalse: true }, { key: "hep_b_zero_given", label: "Hepatitis B birth dose given", type: "checkbox", submitFalse: true }, { key: "feeding_initiated", label: "Feeding", type: "select", options: [{ value: "breastfeeding", label: "Breastfeeding" }, { value: "expressed_breastmilk", label: "Expressed breast milk" }, { value: "formula_medically_indicated", label: "Formula (medically indicated)" }, { value: "npo_nicu", label: "NPO / NICU support" }] }, { key: "crib_bed_id", label: "Crib bed ID (UUID)" }, { key: "care_status", label: "Care status", type: "select", options: [{ value: "rooming_in_stable", label: "Rooming-in stable" }, { value: "observation_nursery", label: "Observation nursery" }, { value: "nicu_admitted", label: "NICU admitted" }, { value: "discharged", label: "Discharged" }, { value: "referred_out", label: "Referred out" }, { value: "expired", label: "Expired" }] }, { key: "service_code", label: "Approved newborn service code" }] },
        { label: "Record postnatal assessment", endpointBase: "/maternity/episodes/{id}/postnatal-checks/", endpointSuffix: "", collectionEndpoint: true, permissionResource: "postnatal", permissionAction: "create", confirmation: "Enter actual maternal or newborn observations. Newborn checks require the newborn UUID, and escalation flags route into nursing workflow where enabled.", fields: [{ key: "subject_type", label: "Assessed subject", type: "select", options: [{ value: "maternal", label: "Mother" }, { value: "newborn", label: "Newborn" }] }, { key: "newborn_id", label: "Newborn record ID (UUID, required for newborn)" }, { key: "temperature_c", label: "Temperature (°C)", type: "number" }, { key: "pulse_bpm", label: "Pulse (bpm)", type: "number" }, { key: "respiratory_rate", label: "Respiratory rate", type: "number" }, { key: "systolic_bp_mmhg", label: "Systolic BP", type: "number" }, { key: "diastolic_bp_mmhg", label: "Diastolic BP", type: "number" }, { key: "spo2_percent", label: "SpO₂ (%)", type: "number" }, { key: "fundus_status", label: "Fundus assessment" }, { key: "lochia_status", label: "Lochia assessment" }, { key: "wound_status", label: "Wound assessment" }, { key: "newborn_jaundice_checked", label: "Newborn jaundice checked", type: "checkbox", submitFalse: true }, { key: "newborn_cord_clean", label: "Newborn cord clean", type: "checkbox", submitFalse: true }, { key: "feeding_adequacy_notes", label: "Feeding assessment", type: "textarea" }, { key: "clinical_observations", label: "Clinical observations", type: "textarea" }, { key: "escalation_needed", label: "Escalation needed", type: "checkbox", submitFalse: true }, { key: "sync_to_nursing", label: "Sync to nursing", type: "checkbox", submitFalse: true }] },
        { label: "Submit blood request to Blood Bank", endpointBase: "/maternity/episodes/{id}/blood-requests/", endpointSuffix: "", collectionEndpoint: true, permissionResource: "blood_request", permissionAction: "create", confirmation: "Submit an obstetric blood request with the actual indication and priority. This creates a Blood Bank intake link; unit allocation and issue remain separate verified workflows.", fields: [{ key: "component", label: "Component", required: true }, { key: "quantity", label: "Units requested", type: "number", required: true }, { key: "indication_category", label: "Indication category", type: "select", options: [{ value: "pph", label: "Postpartum hemorrhage" }, { value: "placenta_previa", label: "Placenta previa / abruption" }, { value: "anaemia_severe", label: "Severe anaemia" }, { value: "surgical_standby", label: "Surgical standby" }, { value: "other", label: "Other" }] }, { key: "indication", label: "Clinical indication", type: "textarea", required: true }, { key: "priority", label: "Priority", type: "select", options: [{ value: "routine", label: "Routine" }, { value: "urgent", label: "Urgent" }] }, { key: "submission_id", label: "Submission UUID", required: true }, { key: "notes", label: "Notes", type: "textarea" }] },
        { label: "Post maternity billing charge", endpointBase: "/maternity/episodes/{id}/charges/", endpointSuffix: "", collectionEndpoint: true, permissionResource: "charge", permissionAction: "create", confirmation: "Submit only an approved delivery/newborn service and charge key. Billing records the charge through the linked IPD service contract; missing tariffs fail closed.", fields: [{ key: "newborn_id", label: "Newborn record ID (UUID, if applicable)" }, { key: "service_code", label: "Approved service code", required: true }, { key: "charge_key", label: "Unique charge key", required: true }, { key: "quantity", label: "Quantity", type: "number" }, { key: "description", label: "Charge description", required: true }] },
        { label: "Discharge mother/newborn", endpointSuffix: "discharge/", idempotencyHeader: "Idempotency-Key", permissionResource: "postnatal", permissionAction: "release", confirmation: "Finalize discharge only after clinician review, required maternal/newborn checks, and linked billing readiness. The backend validates prerequisites and releases beds atomically.", fields: [{ key: "discharge_type", label: "Discharge type", type: "select", options: [{ value: "routine", label: "Routine" }, { value: "lama", label: "LAMA" }, { value: "referred", label: "Referred" }, { value: "absconded", label: "Absconded" }, { value: "expired", label: "Expired" }, { value: "transfer_out", label: "Transfer out" }] }, { key: "final_diagnosis", label: "Final diagnosis", type: "textarea", required: true }, { key: "hospital_course", label: "Hospital course", type: "textarea", required: true }, { key: "procedures_performed", label: "Procedures", type: "textarea" }, { key: "discharge_medications_note", label: "Medication instructions", type: "textarea" }, { key: "follow_up_instructions", label: "Follow-up instructions", type: "textarea" }, { key: "follow_up_date", label: "Follow-up date", type: "date" }, { key: "condition_at_discharge", label: "Condition at discharge" }, { key: "discharge_notes", label: "Discharge notes", type: "textarea" }, { key: "newborn_discharge_notes", label: "Newborn discharge notes", type: "textarea" }] },
      ],
    },
    { title: "Newborn records", permissionResource: "newborn", endpoint: "/maternity/episodes/{episode_id}/newborns/", pathFields: ["episode_id"], queryFields: [{ key: "episode_id", label: "Maternity episode ID (UUID)", required: true }], queryActionLabel: "Load linked newborns", columns: [{ key: "newborn_record_number", label: "Record" }, { key: "newborn_name", label: "Newborn" }, { key: "newborn_uhid", label: "UHID" }, { key: "birth_order", label: "Birth order" }, { key: "birth_weight_grams", label: "Weight (g)" }, { key: "care_status", label: "Care status" }], rowActions: [{ label: "Update newborn care", method: "PATCH", endpointBase: "/maternity/newborns/", endpointSuffix: "", permissionResource: "newborn", permissionAction: "update", confirmation: "Update only observed care status, feeding or immunization fields. Clinical documentation is audited by the maternity API.", fields: [{ key: "care_status", label: "Care status", type: "select", options: [{ value: "rooming_in_stable", label: "Rooming-in stable" }, { value: "observation_nursery", label: "Observation nursery" }, { value: "nicu_admitted", label: "NICU admitted" }, { value: "discharged", label: "Discharged" }, { value: "referred_out", label: "Referred out" }, { value: "expired", label: "Expired" }] }, { key: "feeding_initiated", label: "Feeding", type: "select", options: [{ value: "breastfeeding", label: "Breastfeeding" }, { value: "expressed_breastmilk", label: "Expressed breast milk" }, { value: "formula_medically_indicated", label: "Formula (medically indicated)" }, { value: "npo_nicu", label: "NPO / NICU support" }] }, { key: "vitamin_k_given", label: "Vitamin K given", type: "checkbox", submitFalse: true }, { key: "bcg_given", label: "BCG given", type: "checkbox", submitFalse: true }, { key: "opv_zero_given", label: "OPV zero given", type: "checkbox", submitFalse: true }, { key: "hep_b_zero_given", label: "Hepatitis B birth dose given", type: "checkbox", submitFalse: true }, { key: "discharge_notes", label: "Newborn discharge notes", type: "textarea" }, { key: "follow_up_date", label: "Follow-up date", type: "date" }] }] },
    { title: "Postnatal checks", permissionResource: "postnatal", endpoint: "/maternity/episodes/{episode_id}/postnatal-checks/", pathFields: ["episode_id"], queryFields: [{ key: "episode_id", label: "Maternity episode ID (UUID)", required: true }], queryActionLabel: "Load postnatal checks", columns: [{ key: "check_number", label: "Check" }, { key: "subject_type", label: "Subject" }, { key: "recorded_at", label: "Recorded at" }, { key: "temperature_c", label: "Temp °C" }, { key: "pulse_bpm", label: "Pulse" }, { key: "systolic_bp_mmhg", label: "SBP" }, { key: "spo2_percent", label: "SpO₂" }, { key: "escalation_needed", label: "Escalation" }] },
    { title: "Maternity blood requests", permissionResource: "blood_request", endpoint: "/maternity/episodes/{episode_id}/blood-requests/", pathFields: ["episode_id"], queryFields: [{ key: "episode_id", label: "Maternity episode ID (UUID)", required: true }], queryActionLabel: "Load linked Blood Bank requests", columns: [{ key: "id", label: "Link" }, { key: "component", label: "Component" }, { key: "quantity", label: "Quantity" }, { key: "indication", label: "Indication" }, { key: "priority", label: "Priority" }, { key: "status", label: "Blood Bank status" }] },
  ],
  GOV: [
    {
      title: "Scheme configuration", pagination: true,
      permissionResource: "scheme_rule",
      endpoint: "/government-schemes/schemes/?page_size=50",
      queryFields: [{ key: "is_active", label: "Configuration status", type: "select", options: [{ value: "true", label: "Active" }, { value: "false", label: "Inactive" }] }],
      queryActionLabel: "Filter schemes",
      columns: [
        { key: "scheme_code", label: "Scheme" }, { key: "name_en", label: "Name" },
        { key: "official_authority", label: "Authority (configured)" }, { key: "scheme_category", label: "Category" },
        { key: "effective_from", label: "Effective from" }, { key: "effective_to", label: "Effective to" },
        { key: "is_active", label: "Active" }, { key: "version", label: "Version" },
      ],
      create: {
        title: "Configure a hospital-local scheme record", endpoint: "/government-schemes/schemes/",
        permissionResource: "scheme_rule", permissionAction: "configure", idempotencyHeader: "Idempotency-Key",
        note: "This configures a hospital-local scheme record only. It does not prove government empanelment or official approval. Use only approved hospital policy values; a pre-existing scheme may be linked by scheme_info_id.",
        fields: [
          { key: "scheme_info_id", label: "Existing scheme record ID (UUID, optional)" },
          { key: "scheme_code", label: "Scheme code (required for a new scheme)" },
          { key: "name_en", label: "Scheme name (required for a new scheme)" }, { key: "name_te", label: "Scheme name in Telugu" },
          { key: "official_authority", label: "Named authority from source records" },
          { key: "eligibility_summary_en", label: "Eligibility summary from approved source", type: "textarea" },
          { key: "eligibility_summary_te", label: "Eligibility summary in Telugu", type: "textarea" },
          { key: "required_documents", label: "Required documents (JSON array)", type: "json", placeholder: "[]" },
          { key: "helpline_number", label: "Helpline" },
          { key: "scheme_category", label: "Scheme category", type: "select", required: true, options: [
            { value: "central_health", label: "Central health" }, { value: "state_health", label: "State health" },
            { value: "state_employee", label: "State employee" }, { value: "maternal_child", label: "Maternal and child" },
            { value: "senior_citizen", label: "Senior citizen" },
          ] },
          { key: "payer_category", label: "Payer category", required: true, placeholder: "Use the approved local category" },
          { key: "coverage_cap_per_family_annual", label: "Approved annual family cap", type: "number" },
          { key: "coverage_cap_per_episode", label: "Approved episode cap", type: "number" },
          { key: "default_patient_copay_pct", label: "Approved patient contribution percent", type: "number" },
          { key: "preauth_required", label: "Preauthorization required", type: "checkbox", submitFalse: true },
          { key: "supports_cashless", label: "Cashless supported by approved policy", type: "checkbox", submitFalse: true },
          { key: "effective_from", label: "Effective from", type: "date", required: true },
          { key: "effective_to", label: "Effective to", type: "date" }, { key: "is_active", label: "Active", type: "checkbox", submitFalse: true },
        ],
      },
      rowActions: [
        { label: "Activate scheme", endpointSuffix: "activate/", permissionResource: "scheme_rule", permissionAction: "configure", confirmation: "Activate this hospital-local scheme configuration?", fields: [{ key: "reason", label: "Activation reason" }] },
        { label: "Suspend scheme", endpointSuffix: "suspend/", permissionResource: "scheme_rule", permissionAction: "configure", confirmation: "Suspend this hospital-local scheme configuration?", fields: [{ key: "reason", label: "Suspension reason" }] },
        { label: "Retire scheme", endpointSuffix: "retire/", permissionResource: "scheme_rule", permissionAction: "configure", confirmation: "Retire this hospital-local scheme configuration?", fields: [{ key: "reason", label: "Retirement reason" }] },
      ],
    },
    {
      title: "Treatment packages", pagination: true, permissionResource: "package", endpoint: "/government-schemes/packages/?page_size=50",
      queryFields: [{ key: "scheme_info_id", label: "Scheme ID filter (UUID)" }, { key: "is_active", label: "Package status", type: "select", options: [{ value: "true", label: "Active" }, { value: "false", label: "Inactive" }] }],
      queryActionLabel: "Filter packages",
      columns: [
        { key: "scheme_code", label: "Scheme" }, { key: "package_code", label: "Package" },
        { key: "package_name_en", label: "Treatment/package" }, { key: "procedure_category", label: "Procedure category" },
        { key: "linked_service_code", label: "Linked service" }, { key: "approved_package_rate", label: "Configured approved rate" },
        { key: "is_active", label: "Active" },
      ],
      create: {
        title: "Configure a hospital-approved package mapping", endpoint: "/government-schemes/packages/",
        permissionResource: "package", permissionAction: "configure", idempotencyHeader: "Idempotency-Key",
        note: "Package rates are required by the API. Enter only a rate supplied by an approved hospital tariff or scheme record. No package or price is prefilled.",
        fields: [
          { key: "scheme_info_id", label: "Scheme record ID (UUID)", required: true },
          { key: "package_code", label: "Package code", required: true }, { key: "package_name_en", label: "Package name", required: true },
          { key: "package_name_te", label: "Package name in Telugu" }, { key: "procedure_category", label: "Procedure category" },
          { key: "linked_service_id", label: "Linked active service ID (UUID)" },
          { key: "approved_package_rate", label: "Approved package rate", type: "number", required: true },
          { key: "default_copay_amount", label: "Approved default contribution amount", type: "number" },
          { key: "expected_los_days", label: "Expected length of stay (approved value)", type: "number" },
          { key: "preauth_mandatory", label: "Preauthorization mandatory", type: "checkbox", submitFalse: true },
          { key: "is_active", label: "Active", type: "checkbox", submitFalse: true },
        ],
      },
      rowActions: [{
        label: "Edit package", endpointSuffix: "", method: "PATCH", permissionResource: "package", permissionAction: "configure",
        confirmation: "Update this hospital-configured treatment package?",
        fields: [
          { key: "package_name_en", label: "Package name" },
          { key: "approved_package_rate", label: "Approved package rate", type: "number" },
          { key: "default_copay_amount", label: "Default contribution amount", type: "number" },
          { key: "is_active", label: "Active", type: "checkbox", submitFalse: true },
        ],
      }],
    },
    {
      title: "Beneficiary registrations and local evidence review", pagination: true, permissionResource: "beneficiary",
      endpoint: "/government-schemes/beneficiaries/?page_size=50",
      queryFields: [{ key: "patient_id", label: "Patient ID filter (UUID)" }, { key: "scheme_info_id", label: "Scheme ID filter (UUID)" }],
      queryActionLabel: "Filter beneficiaries",
      columns: [
        { key: "beneficiary_record_number", label: "Hospital record" }, { key: "patient_uhid", label: "Patient UHID" },
        { key: "scheme_code", label: "Scheme" }, { key: "beneficiary_scheme_id", label: "Scheme identifier" },
        { key: "verification_status", label: "Evidence status" }, { key: "is_eligibility_verified", label: "Government eligibility verified" },
        { key: "checked_at", label: "Last review" }, { key: "checked_by", label: "Reviewer" }, { key: "is_active", label: "Active" },
      ],
      create: {
        title: "Register beneficiary evidence (unverified)", endpoint: "/government-schemes/beneficiaries/",
        permissionResource: "beneficiary", idempotencyHeader: "Idempotency-Key",
        note: "Registration always remains documented-unverified. It does not establish eligibility. Patient and scheme identifiers must refer to authorized records.",
        fields: [
          { key: "patient_id", label: "Patient ID (UUID)", required: true }, { key: "scheme_info_id", label: "Scheme ID (UUID)", required: true },
          { key: "rural_concession_tag_id", label: "Linked rural concession ID (UUID, optional)" },
          { key: "beneficiary_scheme_id", label: "Observed scheme beneficiary identifier", required: true },
          { key: "family_card_number", label: "Observed family card number" }, { key: "household_head_name", label: "Household head name" },
          { key: "beneficiary_category", label: "Category as documented" }, { key: "valid_from", label: "Documented validity start", type: "date", required: true },
          { key: "valid_to", label: "Documented validity end", type: "date", required: true },
          { key: "external_reference", label: "Observed external reference (if present)" }, { key: "remarks", label: "Evidence notes", type: "textarea" },
        ],
      },
      rowActions: [
        {
          label: "Correct beneficiary details", endpointSuffix: "", method: "PATCH",
          permissionResource: "beneficiary", permissionAction: "update",
          confirmation: "Update documented beneficiary fields? This creates an audit record and does not verify government eligibility.",
          fields: [
            { key: "family_card_number", label: "Family card number" },
            { key: "household_head_name", label: "Household head name" },
            { key: "valid_from", label: "Validity start", type: "date" },
            { key: "valid_to", label: "Validity end", type: "date" },
            { key: "remarks", label: "Correction notes", type: "textarea" },
          ],
        },
        {
          label: "Record local eligibility evidence review", endpointSuffix: "review/", idempotencyHeader: "Idempotency-Key",
          permissionResource: "beneficiary", permissionAction: "approve",
          confirmation: "Record a hospital reviewer’s evidence assessment. This cannot confirm government eligibility; external verification remains unavailable.",
          fields: [
            { key: "verification_status", label: "Local evidence status", type: "select", required: true, options: [
              { value: "documented_unverified", label: "Documented, unverified" }, { value: "manual_card_sighted", label: "Physical card/document sighted locally" }, { value: "rejected", label: "Rejected by local review" },
            ] },
            { key: "review_notes", label: "Reviewer notes", type: "textarea", required: true },
          ],
        },
      ],
    },
    {
      title: "Authorization requests and local decisions", pagination: true, permissionResource: "authorization",
      endpoint: "/government-schemes/authorizations/?page_size=50",
      queryFields: [{ key: "patient_id", label: "Patient ID filter (UUID)" }, { key: "status", label: "Authorization status filter" }],
      queryActionLabel: "Filter authorizations",
      columns: [
        { key: "authorization_number", label: "Authorization request" }, { key: "patient_uhid", label: "Patient UHID" },
        { key: "scheme_code", label: "Scheme" }, { key: "beneficiary", label: "Beneficiary ID" }, { key: "package", label: "Package ID" },
        { key: "requested_amount", label: "Requested" }, { key: "approved_amount", label: "Locally approved amount" },
        { key: "status", label: "Local workflow status" }, { key: "decision_origin", label: "Decision source" },
      ],
      create: {
        title: "Create local authorization request", endpoint: "/government-schemes/authorizations/",
        permissionResource: "authorization", idempotencyHeader: "Idempotency-Key",
        note: "Enter a requested amount only when supported by the configured approved package/tariff. This creates a local request; it does not send it to a government portal.",
        fields: [
          { key: "patient_id", label: "Patient ID (UUID)", required: true }, { key: "beneficiary_id", label: "Beneficiary ID (UUID)", required: true },
          { key: "package_id", label: "Configured package ID (UUID, optional)" }, { key: "admission_id", label: "Admission ID (UUID, optional)" },
          { key: "encounter_id", label: "Encounter ID (UUID, optional)" }, { key: "is_cashless_requested", label: "Cashless requested per record", type: "checkbox", submitFalse: true },
          { key: "requested_amount", label: "Requested amount from supported source", type: "number", required: true },
          { key: "clinical_justification", label: "Clinical justification", type: "textarea", required: true },
        ],
      },
      rowActions: [
        { label: "Submit to local review queue", endpointSuffix: "submit/", permissionResource: "authorization", permissionAction: "update", confirmation: "Move this request into local hospital review. No government portal transmission occurs.", fields: [] },
        { label: "Record local decision", endpointSuffix: "decide/", permissionResource: "authorization", permissionAction: "approve", confirmation: "Record a local hospital decision only. An optional government reference must be an observed reference; do not invent one.", fields: [
          { key: "decision", label: "Local decision", type: "select", required: true, options: [
            { value: "query_raised", label: "Query raised" }, { value: "approved", label: "Locally approved" }, { value: "partially_approved", label: "Locally partially approved" }, { value: "rejected", label: "Rejected" }, { value: "cancelled", label: "Cancelled" },
          ] },
          { key: "approved_amount", label: "Amount supported by approved package", type: "number" },
          { key: "govt_auth_reference", label: "Observed external reference (optional; not verified by this system)" },
          { key: "decision_notes", label: "Decision notes", type: "textarea" },
        ] },
        { label: "Correct and resubmit", endpointSuffix: "resubmit/", permissionResource: "authorization", permissionAction: "update", confirmation: "Correct and resubmit this local authorization request?", fields: [
          { key: "requested_amount", label: "Updated requested amount", type: "number" },
          { key: "clinical_justification", label: "Updated clinical justification", type: "textarea", required: true },
        ] },
      ],
    },
    {
      title: "Claims, documents and local review", pagination: true, permissionResource: "claim", endpoint: "/government-schemes/claims/?page_size=50",
      queryFields: [{ key: "patient_id", label: "Patient ID filter (UUID)" }, { key: "scheme_info_id", label: "Scheme ID filter (UUID)" }, { key: "status", label: "Claim status filter" }],
      queryActionLabel: "Filter claims",
      columns: [
        { key: "claim_number", label: "Claim" }, { key: "patient_uhid", label: "Patient UHID" }, { key: "scheme_code", label: "Scheme" },
        { key: "invoice_number", label: "Invoice" }, { key: "claimed_amount", label: "Claimed" }, { key: "approved_amount", label: "Locally recorded approved" },
        { key: "settled_amount", label: "Recorded settlement advice" }, { key: "receivable_amount", label: "Recorded receivable" },
        { key: "status", label: "Local workflow status" }, { key: "submission_origin", label: "Submission source" }, { key: "review_origin", label: "Review source" },
      ],
      create: {
        title: "Create a local scheme claim record", endpoint: "/government-schemes/claims/",
        permissionResource: "claim", idempotencyHeader: "Idempotency-Key",
        note: "Claim amount must be supported by the persisted invoice and applicable configured package. Creating this record does not submit it externally or post Finance accounting.",
        fields: [
          { key: "patient_id", label: "Patient ID (UUID)", required: true }, { key: "beneficiary_id", label: "Beneficiary enrollment ID (UUID)", required: true },
          { key: "invoice_id", label: "Canonical invoice ID (UUID)", required: true }, { key: "package_id", label: "Configured package ID (UUID, optional)" },
          { key: "admission_id", label: "Admission ID (UUID, optional)" }, { key: "encounter_id", label: "Encounter ID (UUID, optional)" },
          { key: "authorization_id", label: "Authorization ID (UUID, optional)" }, { key: "claimed_amount", label: "Claim amount supported by invoice", type: "number", required: true },
        ],
      },
      rowActions: [
        { label: "Attach document reference", endpointSuffix: "documents/", permissionResource: "claim_document", permissionAction: "create", idempotencyHeader: "Idempotency-Key", confirmation: "Attach an existing EMR/MRD reference or document metadata. Binary upload requires the protected document service; this form does not upload files.", fields: [
          { key: "document_category", label: "Document category", type: "select", required: true, options: [
            { value: "scheme_card", label: "Scheme card" }, { value: "id_proof", label: "Identity proof" }, { value: "preauth_approval", label: "Preauthorization record" }, { value: "clinical_notes", label: "Clinical notes" }, { value: "discharge_summary", label: "Discharge summary" }, { value: "diagnostic_report", label: "Diagnostic report" }, { value: "final_invoice", label: "Final invoice" }, { value: "query_response", label: "Query response" },
          ] }, { key: "title", label: "Document title", required: true }, { key: "file_name", label: "Observed file name (metadata only)" },
          { key: "mime_type", label: "Observed MIME type (metadata only)" }, { key: "emr_clinical_note_id", label: "Existing EMR clinical note ID (UUID)" },
          { key: "mrd_record_index_id", label: "Existing MRD record index ID (UUID)" }, { key: "external_document_file_id", label: "Document service file ID (UUID, only if actually available)" },
        ] },
        { label: "Submit to local claim review", endpointSuffix: "submit/", permissionResource: "claim", permissionAction: "update", confirmation: "Record submission to the local hospital claim review workflow only. No government portal transmission or acknowledgement is represented.", fields: [ { key: "notes", label: "Local submission notes", type: "textarea" } ] },
        { label: "Record local claim review", endpointSuffix: "review/", permissionResource: "claim", permissionAction: "approve", confirmation: "Record a local review outcome only. Do not treat this as a government approval or settlement.", fields: [
          { key: "decision", label: "Local review outcome", type: "select", required: true, options: [ { value: "under_review", label: "Under local review" }, { value: "query_raised", label: "Query raised" }, { value: "approved", label: "Locally approved" }, { value: "rejected", label: "Rejected" } ] },
          { key: "approved_amount", label: "Locally recorded approved amount", type: "number" }, { key: "patient_contribution_amount", label: "Contribution assessed by local reviewer", type: "number" },
          { key: "disallowed_amount", label: "Locally recorded disallowed amount", type: "number" }, { key: "reason_or_notes", label: "Review notes or reason", type: "textarea" },
        ] },
        { label: "Resubmit to local review", endpointSuffix: "resubmit/", permissionResource: "claim", permissionAction: "update", confirmation: "Return this queried or rejected claim to local review. This does not transmit it to a government portal.", fields: [ { key: "claimed_amount", label: "Updated supported claim amount", type: "number" }, { key: "notes", label: "Correction and resubmission notes", type: "textarea", required: true } ] },
        { label: "Record patient contribution payment", endpointSuffix: "collect-contribution/", permissionResource: "contribution", permissionAction: "create", idempotencyHeader: "Idempotency-Key", confirmation: "This calls the existing Payments collection contract against the canonical invoice. Enter only an actual collection; this does not record a government settlement.", fields: [
          { key: "amount", label: "Collected amount", type: "number", required: true }, { key: "payment_method", label: "Actual payment method", type: "select", required: true, options: [ { value: "cash", label: "Cash" }, { value: "card", label: "Card" }, { value: "upi", label: "UPI" }, { value: "bank_transfer", label: "Bank transfer" }, { value: "cheque", label: "Cheque" } ] },
          { key: "transaction_reference", label: "Observed transaction reference" }, { key: "notes", label: "Collection notes", type: "textarea" },
        ] },
        { label: "Record scheme settlement advice", endpointSuffix: "settle/", permissionResource: "settlement", permissionAction: "approve", idempotencyHeader: "Idempotency-Key", confirmation: "Record actual settlement advice and observed reference. This does not prove bank receipt and does not post Finance unless the explicit Finance contract is available.", fields: [
          { key: "settled_amount", label: "Amount on settlement advice", type: "number", required: true }, { key: "tds_or_deduction_amount", label: "Observed deduction/TDS amount", type: "number" },
          { key: "disallowed_amount", label: "Observed disallowed amount", type: "number" }, { key: "treasury_payment_reference", label: "Observed treasury reference", required: true },
          { key: "settlement_date", label: "Date on settlement advice", type: "date", required: true }, { key: "notes", label: "Settlement notes", type: "textarea" },
        ] },
      ],
    },
    {
      title: "Claim-to-invoice reconciliation", permissionResource: "claim", endpoint: "/government-schemes/claims/{claim_id}/reconcile/",
      pathFields: ["claim_id"], queryFields: [{ key: "claim_id", label: "Claim ID (UUID)", required: true }],
      queryActionLabel: "Reconcile persisted claim and invoice records",
      columns: [ { key: "claim_number", label: "Claim" }, { key: "invoice_number", label: "Invoice" }, { key: "invoice_net_amount", label: "Invoice amount" }, { key: "net_patient_payments", label: "Net patient payments" }, { key: "scheme_receivable_outstanding", label: "Recorded scheme receivable" }, { key: "residual_unreconciled_balance", label: "Residual balance" }, { key: "reconciliation_status", label: "Reconciliation status" } ],
    },
    {
      title: "Scheme utilization report", permissionResource: "report", endpoint: "/government-schemes/utilization/",
      queryFields: [ { key: "scheme_info_id", label: "Scheme ID filter (UUID)" }, { key: "created_from", label: "Records created from", type: "date" }, { key: "created_to", label: "Records created through", type: "date" } ],
      queryActionLabel: "Load scheme utilization", columns: [
        { key: "scheme_code", label: "Scheme" }, { key: "scheme_name_en", label: "Name" }, { key: "is_active", label: "Locally active" },
        { key: "beneficiary_count", label: "Beneficiaries" }, { key: "beneficiary_status_counts", label: "Evidence statuses" }, { key: "package_count", label: "Configured packages" },
        { key: "authorization_count", label: "Authorization requests" }, { key: "authorization_status_counts", label: "Authorization statuses" },
        { key: "claim_count", label: "Claims" }, { key: "claim_status_counts", label: "Claim statuses" }, { key: "total_claimed_amount", label: "Claimed" },
        { key: "total_approved_amount", label: "Locally recorded approved" }, { key: "total_settled_amount", label: "Settlement advice recorded" },
        { key: "total_receivable_outstanding", label: "Recorded receivable" }, { key: "total_patient_contribution_assessed", label: "Contribution assessed" },
        { key: "total_patient_contribution_collected", label: "Contribution collected" }, { key: "settlement_amount_semantics", label: "Settlement meaning" },
      ],
    },
    {
      title: "External portal request log (GOV-023)", pagination: true, permissionResource: "beneficiary",
      endpoint: "/government-schemes/external-requests/?page_size=50",
      queryFields: [{ key: "status", label: "Status filter", type: "select", options: [
        { value: "pending_interface", label: "Pending interface" },
        { value: "failed_unavailable", label: "Failed (portal unavailable)" },
        { value: "reconciled", label: "Locally reconciled" },
      ] }],
      queryActionLabel: "Filter external requests",
      columns: [
        { key: "patient_uhid", label: "Patient UHID" }, { key: "request_type", label: "Request type" },
        { key: "status", label: "Status" }, { key: "attempt_count", label: "Attempts" },
        { key: "last_error_code", label: "Last error" }, { key: "external_reference_id", label: "External reference" },
      ],
      rowActions: [{
        label: "Reconcile locally", endpointSuffix: "reconcile/", permissionResource: "beneficiary", permissionAction: "approve",
        confirmation: "Record local reconciliation notes for this external attempt. This does not confirm external government eligibility.",
        fields: [
          { key: "external_reference_id", label: "Observed external reference" },
          { key: "reconciliation_notes", label: "Reconciliation notes", type: "textarea", required: true },
        ],
      }],
    },
    {
      title: "Scheme financial transactions & settlements (GOV-025)", permissionResource: "claim",
      endpoint: "/government-schemes/financial-transactions/",
      queryFields: [{ key: "scheme_info_id", label: "Scheme ID filter (UUID)" }, { key: "status", label: "Claim status filter" }],
      queryActionLabel: "Load scheme financial transactions",
      columns: [
        { key: "claim_number", label: "Claim" }, { key: "scheme_code", label: "Scheme" },
        { key: "patient_uhid", label: "Patient UHID" }, { key: "invoice_number", label: "Invoice" },
        { key: "claim_status", label: "Claim status" }, { key: "claimed_amount", label: "Claimed" },
        { key: "approved_amount", label: "Approved" }, { key: "patient_contribution_collected", label: "Contribution collected" },
        { key: "settled_amount", label: "Settled" }, { key: "outstanding_receivable", label: "Outstanding receivable" },
        { key: "settlement_reference", label: "Settlement ref" }, { key: "finance_posting_status", label: "Finance posting" },
        { key: "reconciliation_exception", label: "Exception / status" },
      ],
    },
  ],
  PRO: [
    { title: "Suppliers", permissionResource: "suppliers", endpoint: "/procurement/suppliers/?page_size=50", columns: [{ key: "supplier_code", label: "Supplier" }, { key: "name", label: "Name" }, { key: "status", label: "Status" }] },
    { title: "Requisitions", permissionResource: "requisitions", endpoint: "/procurement/requisitions/?page_size=50", columns: [{ key: "requisition_number", label: "Requisition" }, { key: "department_name", label: "Department" }, { key: "status", label: "Status" }, { key: "requested_at", label: "Requested" }], create: { title: "Create purchase requisition", endpoint: "/procurement/requisitions/", permissionResource: "requisitions", note: "Enter lines as a JSON array matching the API schema; the API validates quantities, catalog references and approval policy.", fields: [{ key: "department_id", label: "Department ID (UUID)", required: true }, { key: "needed_by", label: "Needed by", type: "date" }, { key: "justification", label: "Justification", type: "textarea" }, { key: "lines", label: "Requisition lines (JSON array)", type: "json", required: true, placeholder: '[{"inventory_item_id":"…","description":"…","quantity":"1","unit_of_measure":"each"}]' }] }, rowActions: [{ label: "Submit", endpointSuffix: "submit/", permissionResource: "requisitions", permissionAction: "update", confirmation: "Submit this requisition for review? The backend will enforce its approval policy." }, { label: "Approve", endpointSuffix: "approve/", permissionResource: "requisitions", permissionAction: "approve", confirmation: "Approve this requisition? The backend will enforce approval limits and workflow state." }] },
    { title: "Purchase orders", permissionResource: "purchase_orders", endpoint: "/procurement/orders/?page_size=50", columns: [{ key: "order_number", label: "Order" }, { key: "supplier_name", label: "Supplier" }, { key: "status", label: "Status" }, { key: "total_amount", label: "Total" }], rowActions: [{ label: "Submit", endpointSuffix: "submit/", permissionResource: "purchase_orders", permissionAction: "update", confirmation: "Submit this purchase order? The backend will enforce its approval policy." }, { label: "Approve", endpointSuffix: "approve/", permissionResource: "purchase_orders", permissionAction: "approve", confirmation: "Approve this purchase order? This may create a purchasing commitment and is validated by backend policy." }] },
    { title: "Goods receipts", permissionResource: "goods_receipts", endpoint: "/procurement/goods-receipts/?page_size=50", columns: [{ key: "receipt_number", label: "Receipt" }, { key: "purchase_order_number", label: "Purchase order" }, { key: "status", label: "Status" }, { key: "received_at", label: "Received" }] },
  ],
  INV: [
    { title: "Items", permissionResource: "items", endpoint: "/inventory/items/?page_size=50", columns: [{ key: "item_code", label: "Item" }, { key: "name", label: "Name" }, { key: "category_name", label: "Category" }, { key: "unit_of_measure", label: "Unit" }] },
    { title: "Stock batches", permissionResource: "batches", endpoint: "/inventory/batches/?page_size=50", columns: [{ key: "batch_number", label: "Batch" }, { key: "item_name", label: "Item" }, { key: "store_name", label: "Store" }, { key: "quantity_available", label: "Available" }, { key: "expiry_date", label: "Expiry" }] },
    { title: "Department requests", permissionResource: "issue_request", endpoint: "/inventory/requests/?page_size=50", columns: [{ key: "request_number", label: "Request" }, { key: "department_name", label: "Department" }, { key: "status", label: "Status" }, { key: "requested_at", label: "Requested" }], create: { title: "Request stock from a store", endpoint: "/inventory/requests/", permissionResource: "issue_request", note: "This submits a department request for review. It does not issue stock or change available quantities.", fields: [{ key: "store_id", label: "Store ID (UUID)", required: true }, { key: "requesting_department_id", label: "Department ID (UUID)", required: true }, { key: "inventory_item_id", label: "Item ID (UUID)", required: true }, { key: "requested_quantity", label: "Quantity", type: "number", required: true }, { key: "justification", label: "Justification", type: "textarea" }] }, rowActions: [{ label: "Issue requested stock", endpointBase: "/inventory/issues/", collectionEndpoint: true, endpointSuffix: "", idempotencyHeader: "Idempotency-Key", permissionResource: "stock", permissionAction: "update", requiredPermissions: [{ resource: "issue_request", action: "approve" }], confirmation: "Issue inventory against this requisition. This decrements available stock and creates an audited movement; the API enforces store access, request state, quantity and FEFO policy.", fields: [{ key: "issue_request_id", label: "Request ID", required: true, defaultFromRecord: "id" }, { key: "store_id", label: "Store ID", required: true, defaultFromRecord: "store_id" }, { key: "inventory_item_id", label: "Item ID", required: true, defaultFromRecord: "inventory_item_id" }, { key: "quantity", label: "Quantity to issue", type: "number", required: true, defaultFromRecord: "requested_quantity" }, { key: "reason", label: "Issue notes" }] }, { label: "Reject request", endpointBase: "/inventory/requests/", endpointSuffix: "reject/", permissionResource: "issue_request", permissionAction: "reject", requiredPermissions: [{ resource: "stock", action: "update" }], confirmation: "Reject this department stock request. The backend records the reason and validates request state.", fields: [{ key: "reason", label: "Rejection reason", type: "textarea", required: true }] }] },
    { title: "Stock movements", permissionResource: "movement", permissionResources: ["movement", "batches"], endpoint: "/inventory/movements/?page_size=50", columns: [{ key: "movement_number", label: "Movement" }, { key: "movement_type", label: "Type" }, { key: "item_name", label: "Item" }, { key: "quantity", label: "Quantity" }, { key: "created_at", label: "Date" }] },
  ],
  TEL: [
    { title: "Availability", permissionResource: "availability", endpoint: "/telemedicine/availability/", queryFields: [{ key: "doctor_id", label: "Doctor ID (UUID)", required: true }, { key: "date", label: "Date", type: "date", required: true }], columns: [{ key: "doctor_name", label: "Doctor" }, { key: "department_name", label: "Department" }, { key: "starts_at", label: "Available from" }, { key: "ends_at", label: "Available until" }] },
    { title: "Consultation consents", permissionResource: "consent", endpoint: "/telemedicine/consents/?page_size=50", columns: [{ key: "id", label: "Consent ID" }, { key: "patient", label: "Patient ID" }, { key: "consent_type", label: "Type" }, { key: "consent_status", label: "Status" }, { key: "captured_at", label: "Recorded" }], create: { title: "Capture telemedicine consent", endpoint: "/telemedicine/consents/", permissionResource: "consent", note: "Consent is stored through the backend. Booking remains subject to patient, doctor, schedule and provider policy checks.", fields: [{ key: "patient_id", label: "Patient ID (UUID)" }, { key: "consent_type", label: "Consent type", type: "select", options: [{ value: "telemedicine", label: "Telemedicine video consultation" }, { value: "telemedicine_assisted", label: "Assisted telemedicine consultation" }] }, { key: "witness_name", label: "Witness name" }, { key: "valid_until", label: "Valid until", type: "datetime-local" }] }, additionalCreates: [{ title: "Request a telemedicine booking", endpoint: "/telemedicine/bookings/", permissionResource: "booking", note: "A valid patient, doctor, department and recorded consent are required. The backend decides provider availability; this request does not start a video session.", fields: [{ key: "patient_id", label: "Patient ID (UUID)" }, { key: "doctor_id", label: "Doctor ID (UUID)", required: true }, { key: "department_id", label: "Department ID (UUID)", required: true }, { key: "consent_record_id", label: "Consent ID (UUID)", required: true }, { key: "start_at", label: "Start time", type: "datetime-local", required: true }, { key: "chief_complaint", label: "Reason for consultation", type: "textarea" }] }] },
    { title: "Sessions", permissionResource: "session", endpoint: "/telemedicine/sessions/?page_size=50", columns: [{ key: "consultation_number", label: "Consultation" }, { key: "patient_name", label: "Patient" }, { key: "doctor_registration_number", label: "Doctor registration" }, { key: "status", label: "Status" }, { key: "provider_adapter_key", label: "Provider adapter" }], rowActions: [{ label: "Approve booking", endpointBase: "/telemedicine/bookings/", endpointSuffix: "approve/", permissionResource: "booking", permissionAction: "approve", confirmation: "Approve this telemedicine booking? This will not start an external video session." }] },
    { title: "Consultation history", permissionResource: "session", endpoint: "/telemedicine/history/?page_size=50", columns: [{ key: "consultation_number", label: "Consultation" }, { key: "patient_name", label: "Patient" }, { key: "doctor_registration_number", label: "Doctor registration" }, { key: "ended_at", label: "Completed" }] },
  ],
  RUR: [
    { title: "Health camps", permissionResource: "camp", endpoint: "/rural/camps/?page_size=50", columns: [{ key: "camp_number", label: "Camp" }, { key: "title_en", label: "Title" }, { key: "village_or_locality", label: "Village/locality" }, { key: "scheduled_date", label: "Date" }, { key: "status", label: "Status" }], create: { title: "Schedule a health camp", endpoint: "/rural/camps/", permissionResource: "camp", note: "Camp creation is a live operational record. The API checks department and lead-user authorization.", fields: [{ key: "department_id", label: "Department ID (UUID)", required: true }, { key: "title_en", label: "Camp title", required: true }, { key: "village_or_locality", label: "Village or locality", required: true }, { key: "district", label: "District", required: true }, { key: "scheduled_date", label: "Date", type: "date", required: true }] }, rowActions: [
      { label: "Enroll existing patient", endpointSuffix: "enroll/", idempotencyHeader: "Idempotency-Key", permissionResource: "camp", permissionAction: "create", confirmation: "Enroll this canonical hospital Patient in the selected camp. The backend enforces hospital, department and duplicate-registration rules.", fields: [{ key: "patient_id", label: "Existing Patient", required: true }, { key: "chief_complaint", label: "Screening complaint", type: "textarea" }] },
      { label: "Update camp status", method: "PATCH", endpointSuffix: "", permissionResource: "camp", permissionAction: "update", confirmation: "Update this camp using the authorized FR-RUR status endpoint.", fields: [{ key: "status", label: "Camp status", type: "select", required: true, options: [{ value: "active", label: "Active" }, { value: "completed", label: "Completed" }, { value: "cancelled", label: "Cancelled" }] }, { key: "notes", label: "Operational notes", type: "textarea" }] },
    ] },
    { title: "Referrals", permissionResource: "referral", endpoint: "/rural/referrals/?page_size=50", columns: [{ key: "referral_number", label: "Referral" }, { key: "patient_name", label: "Patient" }, { key: "target_department_name", label: "Referred to" }, { key: "status", label: "Status" }], rowActions: [{ label: "Update referral status", method: "PATCH", endpointSuffix: "", permissionResource: "referral", permissionAction: "update", confirmation: "Record the referral's hospital arrival or outcome. The backend validates referral ownership and department scope.", fields: [{ key: "status", label: "Referral status", type: "select", required: true, options: [{ value: "pending_arrival", label: "Pending hospital arrival" }, { value: "arrived_checked_in", label: "Arrived and checked in" }, { value: "completed", label: "Care completed" }, { value: "lost_to_followup", label: "Lost to follow-up" }, { value: "cancelled", label: "Cancelled" }] }, { key: "outcome_notes", label: "Outcome notes", type: "textarea" }] }] },
    { title: "Concessions", permissionResource: "concession_tag", endpoint: "/rural/concessions/?page_size=50", columns: [{ key: "tag_number", label: "Reference" }, { key: "patient_name", label: "Patient" }, { key: "concession_category", label: "Category" }, { key: "verification_status", label: "Review" }] },
  ],
  MRD: [
    { title: "Medical record index", permissionResource: "record_index", endpoint: "/mrd/records/?page_size=50", columns: [{ key: "record_number", label: "Record" }, { key: "patient_uhid", label: "UHID" }, { key: "patient_name", label: "Patient" }, { key: "record_source_type", label: "Source" }, { key: "completeness_status", label: "Completeness" }] },
    { title: "Record requests", permissionResource: "record_request", endpoint: "/mrd/requests/?page_size=50", columns: [{ key: "request_number", label: "Request" }, { key: "record_number", label: "Record" }, { key: "requester_name", label: "Requester" }, { key: "status", label: "Status" }, { key: "requested_at", label: "Requested" }], create: { title: "Request access to a record", endpoint: "/mrd/requests/", permissionResource: "record_request", note: "Access requests are reviewed and released only after identity and authority checks. Submitting a request does not grant record access.", fields: [{ key: "record_id", label: "Medical record ID (UUID)", required: true }, { key: "requester_name", label: "Requester name", required: true }, { key: "requester_type", label: "Requester type", required: true, placeholder: "Use an allowed backend request purpose" }, { key: "requested_scope", label: "Requested scope", required: true, placeholder: "Use an allowed backend scope" }, { key: "justification", label: "Justification", type: "textarea", required: true }] }, rowActions: [{ label: "Decide request", endpointSuffix: "decide/", permissionResource: "record_request", permissionAction: "approve", requiredPermissions: [{ resource: "record_request", action: "reject" }], confirmation: "Approve or reject this medical-record access request. The API requires both decision permissions and validates policy.", fields: [{ key: "decision", label: "Decision", type: "select", required: true, options: [{ value: "approve", label: "Approve" }, { value: "reject", label: "Reject" }] }, { key: "identity_verified", label: "Requester identity verified", type: "checkbox" }, { key: "authority_verified", label: "Authority verified", type: "checkbox" }, { key: "decision_notes", label: "Decision notes", type: "textarea" }] }, { label: "Release record access", endpointSuffix: "release/", permissionResource: "record_request", permissionAction: "release", confirmation: "Authorize release only after completing both checks. The backend will block release unless identity and authority verification are true.", fields: [{ key: "identity_verified", label: "Requester identity verified", type: "checkbox", required: true }, { key: "authority_verified", label: "Authority verified", type: "checkbox", required: true }, { key: "release_notes", label: "Release notes", type: "textarea" }] }] },
    { title: "Access audit", permissionResource: "access_audit", endpoint: "/mrd/access-logs/?page_size=50", columns: [{ key: "record_number", label: "Record" }, { key: "actor_name", label: "User" }, { key: "action", label: "Action" }, { key: "occurred_at", label: "When" }] },
  ],
  QLT: [
    { title: "Incidents", permissionResource: "incident", endpoint: "/quality/incidents/?page_size=50", columns: [{ key: "incident_number", label: "Incident" }, { key: "title", label: "Title" }, { key: "incident_domain", label: "Domain" }, { key: "severity", label: "Severity" }, { key: "status", label: "Status" }], create: { title: "Report a quality incident", endpoint: "/quality/incidents/", permissionResource: "incident", note: "Incident classification is required. Confidentiality and review status follow backend policy; reporting does not close an incident.", fields: [{ key: "category_config_id", label: "Incident category ID (UUID)", required: true }, { key: "occurred_at", label: "Occurred at", type: "datetime-local", required: true }, { key: "title", label: "Title", required: true }, { key: "description", label: "Description", type: "textarea", required: true }] }, rowActions: [{ label: "Assign investigator", endpointSuffix: "assign/", permissionResource: "incident", permissionAction: "update", confirmation: "Assign an authorized investigator to this incident. The API validates the user and scope.", fields: [{ key: "investigator_id", label: "Investigator user ID (UUID)", required: true }, { key: "notes", label: "Assignment notes", type: "textarea" }] }, { label: "Record investigation", endpointSuffix: "investigate/", permissionResource: "incident", permissionAction: "update", requiredPermissions: [{ resource: "incident", action: "approve" }], confirmation: "Record the investigation findings and root-cause analysis. The backend enforces investigator assignment and incident state.", fields: [{ key: "root_cause_analysis", label: "Root-cause analysis", type: "textarea", required: true }, { key: "investigation_findings", label: "Investigation findings", type: "textarea", required: true }, { key: "severity", label: "Revised severity", type: "select", options: [{ value: "low", label: "Low" }, { value: "medium", label: "Medium" }, { value: "high", label: "High" }, { value: "critical", label: "Critical" }] }, { key: "severity_change_reason", label: "Reason for severity change", type: "textarea" }] }, { label: "Close incident", endpointSuffix: "close/", permissionResource: "incident", permissionAction: "approve", confirmation: "Request incident closure. The API will block closure until required corrective-action verification is complete.", fields: [{ key: "closure_summary", label: "Closure summary", type: "textarea", required: true }] }] },
    { title: "Grievances", permissionResource: "grievance", endpoint: "/quality/grievances/?page_size=50", columns: [{ key: "grievance_number", label: "Grievance" }, { key: "subject", label: "Subject" }, { key: "severity", label: "Severity" }, { key: "status", label: "Status" }] },
    { title: "Infection control", permissionResource: "infection_control", endpoint: "/quality/infections/?page_size=50", columns: [{ key: "infection_number", label: "Record" }, { key: "infection_type", label: "Type" }, { key: "severity", label: "Severity" }, { key: "status", label: "Status" }] },
    { title: "Corrective actions", permissionResource: "capa", endpoint: "/quality/capas/?page_size=50", columns: [{ key: "action_number", label: "Action" }, { key: "title", label: "Title" }, { key: "action_type", label: "Type" }, { key: "status", label: "Status" }, { key: "due_date", label: "Due" }] },
    { title: "Quality categories", permissionResource: "category", endpoint: "/quality/categories/?page_size=50", columns: [{ key: "id", label: "Category ID" }, { key: "category_code", label: "Code" }, { key: "name", label: "Name" }, { key: "is_active", label: "Active" }] },
    { title: "Quality indicators", permissionResource: "indicator", endpoint: "/quality/indicators/?page_size=50", columns: [{ key: "indicator_code", label: "Indicator" }, { key: "name", label: "Name" }, { key: "value", label: "Value" }, { key: "period_label", label: "Period" }] },
  ],
};

function hasResourcePermission(
  permissions: readonly EffectivePermission[],
  code: ModuleCode,
  resource: string,
  action: string,
): boolean {
  return permissions.some(
    (permission) =>
      permission.module_code === `FR-${code}` &&
      permission.resource_code === resource &&
      permission.action === action,
  );
}

function normalizeRecords(value: unknown): JsonRecord[] {
  if (Array.isArray(value)) return value.filter(isRecord);
  if (isRecord(value)) {
    for (const key of ["results", "items", "records", "slots", "data"]) {
      if (Array.isArray(value[key])) return (value[key] as unknown[]).filter(isRecord);
    }
    return [value];
  }
  return [];
}

interface LinkedRecordConfig {
  endpoint: string;
  labelFields: readonly string[];
}

const LINKED_RECORD_FIELDS: Record<string, LinkedRecordConfig> = {
  patient_id: { endpoint: "/patients/?page_size=100", labelFields: ["uhid", "full_name", "patient_name"] },
  department_id: { endpoint: "/admin/departments/?page_size=100", labelFields: ["code", "name", "department_name"] },
  requesting_department_id: { endpoint: "/admin/departments/?page_size=100", labelFields: ["code", "name", "department_name"] },
  target_department_id: { endpoint: "/admin/departments/?page_size=100", labelFields: ["code", "name", "department_name"] },
  new_department_id: { endpoint: "/admin/departments/?page_size=100", labelFields: ["code", "name", "department_name"] },
  doctor_id: { endpoint: "/appointments/doctors/?page_size=100", labelFields: ["display_name", "doctor_name", "department_name"] },
  admitting_doctor_id: { endpoint: "/appointments/doctors/?page_size=100", labelFields: ["display_name", "doctor_name", "department_name"] },
  new_doctor_id: { endpoint: "/appointments/doctors/?page_size=100", labelFields: ["display_name", "doctor_name", "department_name"] },
  bed_id: { endpoint: "/beds/?page_size=100", labelFields: ["bed_code", "bed_label", "room_number", "status"] },
  to_bed_id: { endpoint: "/beds/?page_size=100", labelFields: ["bed_code", "bed_label", "room_number", "status"] },
  room_id: { endpoint: "/beds/rooms/?page_size=100", labelFields: ["room_code", "name", "room_number"] },
  inventory_item_id: { endpoint: "/inventory/items/?page_size=100", labelFields: ["item_code", "name"] },
  store_id: { endpoint: "/inventory/stores/?page_size=100", labelFields: ["store_code", "name", "store_name"] },
  category_config_id: { endpoint: "/quality/categories/?page_size=100", labelFields: ["category_code", "name"] },
  investigator_id: { endpoint: "/iam/users/?page_size=100", labelFields: ["username", "full_name"] },
  consent_record_id: { endpoint: "/telemedicine/consents/?page_size=100", labelFields: ["patient_name", "consent_type", "consent_status"] },
  beneficiary_id: { endpoint: "/government-schemes/beneficiaries/?page_size=100", labelFields: ["beneficiary_record_number", "patient_uhid", "scheme_code"] },
  package_id: { endpoint: "/government-schemes/packages/?page_size=100", labelFields: ["package_code", "package_name_en", "scheme_code"] },
  invoice_id: { endpoint: "/billing/invoices/?page_size=100", labelFields: ["invoice_number", "patient_uhid", "status"] },
  authorization_id: { endpoint: "/government-schemes/authorizations/?page_size=100", labelFields: ["authorization_number", "patient_uhid", "status"] },
  admission_id: { endpoint: "/ipd/admissions/?page_size=100", labelFields: ["admission_number", "patient_name", "status"] },
  encounter_id: { endpoint: "/opd/encounters/?page_size=100", labelFields: ["encounter_number", "patient_uhid", "status"] },
  admission_recommendation_id: { endpoint: "/ipd/recommendations/?status=recommended&page_size=100", labelFields: ["recommendation_number", "patient_name", "clinical_department", "admission_type"] },
};

function linkedRecordLabel(record: JsonRecord, fields: readonly string[]): string {
  const label = fields.map((field) => {
    const value = record[field];
    return typeof value === "string" || typeof value === "number" ? String(value) : "";
  }).filter(Boolean).join(" · ");
  return label || String(record.id ?? record.uuid ?? "Linked record");
}

function LinkedRecordSelect({
  field,
  value,
  onChange,
  tone = "normal",
}: {
  field: MutationField;
  value: string;
  onChange: (value: string) => void;
  tone?: "normal" | "confirm";
}) {
  const config = LINKED_RECORD_FIELDS[field.key];
  const [records, setRecords] = useState<JsonRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!config) return;
    let cancelled = false;
    apiRequestLive<unknown>(config.endpoint)
      .then((response) => { if (!cancelled) setRecords(normalizeRecords(response.data)); })
      .catch(() => { if (!cancelled) setFailed(true); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [config]);

  if (!config || failed) {
    return <input className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" type="text" required={field.required} value={value} placeholder={failed ? "Linked records could not load; enter an authorized ID" : field.placeholder} onChange={(event) => onChange(event.target.value)} />;
  }

  const style = tone === "confirm"
    ? "mt-1 w-full rounded-lg border border-amber-300 bg-white px-3 py-2"
    : "mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2";
  return (
    <select className={style} required={field.required} value={value} onChange={(event) => onChange(event.target.value)} disabled={loading || records.length === 0}>
      <option value="">{loading ? "Loading linked records…" : records.length ? "Select a linked record…" : "No linked records available"}</option>
      {records.map((record) => {
        const id = record.id ?? record.uuid;
        if (id === undefined || id === null) return null;
        return <option key={String(id)} value={String(id)}>{linkedRecordLabel(record, config.labelFields)}</option>;
      })}
    </select>
  );
}

function isRecord(value: unknown): value is JsonRecord {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function cellValue(record: JsonRecord, key: string): string {
  const value = key.split(".").reduce<unknown>((current, part) => {
    return isRecord(current) ? current[part] : undefined;
  }, record);
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function getErrorMessage(error: unknown): string {
  const apiError = error as Partial<ApiErrorEnvelope> | undefined;
  return apiError?.error?.message ?? "The live workspace could not load. Check access and retry.";
}

function createValueKey(endpoint: string, fieldKey: string): string {
  return `${endpoint}:${fieldKey}`;
}

function rowActionValueKey(action: RowActionConfig, fieldKey: string): string {
  return `${action.endpointBase ?? ""}:${action.endpointSuffix}:${fieldKey}`;
}

export function OperationalModuleWorkspace({
  moduleCode,
  effectivePermissions,
}: {
  moduleCode: ModuleCode;
  effectivePermissions: readonly EffectivePermission[];
}) {
  const visibleResources = useMemo(
    () => RESOURCES[moduleCode].filter((resource) => (resource.permissionResources ?? [resource.permissionResource]).every((permissionResource) => hasResourcePermission(effectivePermissions, moduleCode, permissionResource, "view"))),
    [effectivePermissions, moduleCode],
  );
  const [activeTitle, setActiveTitle] = useState(visibleResources[0]?.title ?? "");
  const [records, setRecords] = useState<JsonRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("");
  const [erStatus] = useState("");
  const [erTriage] = useState("");
  const [erPage, setErPage] = useState(1);
  const [erPages, setErPages] = useState(1);
  const [resourcePage, setResourcePage] = useState(1);
  const [resourcePages, setResourcePages] = useState(1);
  const [selectedErVisitId] = useState<string | null>(null);
  const [, setSelectedErVisit] = useState<JsonRecord | null>(null);
  const [, setErDetailLoading] = useState(false);
  const [, setErDetailError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  const [createValues, setCreateValues] = useState<Record<string, string | boolean>>({});
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<Record<string, string>>({});
  const [createSuccess, setCreateSuccess] = useState<Record<string, string>>({});
  const [queryValues, setQueryValues] = useState<Record<string, string>>({});
  const [queryReady, setQueryReady] = useState(false);
  const [pendingRowAction, setPendingRowAction] = useState<PendingRowAction | null>(null);
  const [rowActionBusy, setRowActionBusy] = useState(false);
  const [rowActionMessage, setRowActionMessage] = useState("");
  const [rowActionError, setRowActionError] = useState("");
  const [rowActionValues, setRowActionValues] = useState<Record<string, string | boolean>>({});
  const activeResource = visibleResources.find((resource) => resource.title === activeTitle) ?? visibleResources[0];
  const isEmergencyVisitList = moduleCode === "ER" && activeResource?.title === "Emergency visits";
  const createConfigs = activeResource ? [activeResource.create, ...(activeResource.additionalCreates ?? [])].filter((config): config is CreateConfig => Boolean(config)) : [];
  const availableRowActions = (activeResource?.rowActions ?? []).filter((action) => hasResourcePermission(effectivePermissions, moduleCode, action.permissionResource, action.permissionAction) && (action.requiredPermissions ?? []).every(({ resource, action: permissionAction }) => hasResourcePermission(effectivePermissions, moduleCode, resource, permissionAction)));

  async function submitCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const endpoint = event.currentTarget.dataset.endpoint;
    if (!endpoint) return;
    const createConfig = createConfigs.find((config) => config.endpoint === endpoint);
    if (!createConfig || !hasResourcePermission(effectivePermissions, moduleCode, createConfig.permissionResource, createConfig.permissionAction ?? "create")) return;
    setCreating(true);
    setCreateError((current) => ({ ...current, [endpoint]: "" }));
    setCreateSuccess((current) => ({ ...current, [endpoint]: "" }));
    try {
      const payload: JsonRecord = {};
      for (const field of createConfig.fields) {
        const value = createValues[createValueKey(endpoint, field.key)];
        if (field.type === "checkbox") {
          if (value === true || field.submitFalse) payload[field.key] = value === true;
          continue;
        }
        if (typeof value !== "string" || value.trim() === "") continue;
        if (field.type === "number") payload[field.key] = Number(value);
        else if (field.type === "json") payload[field.key] = JSON.parse(value);
        else payload[field.key] = value;
      }
      const response = await apiRequestLive<unknown>(createConfig.endpoint, { method: "POST", ...(createConfig.idempotencyHeader ? { headers: { [createConfig.idempotencyHeader]: globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}` } } : {}), body: JSON.stringify(payload) });
      const created = isRecord(response.data) ? response.data : null;
      const reference = created?.id ?? created?.record_number ?? created?.request_number ?? created?.visit_number ?? created?.admission_number ?? created?.episode_number;
      setCreateSuccess((current) => ({ ...current, [endpoint]: reference ? `Saved successfully (${String(reference)}).` : "Saved successfully." }));
      setCreateValues({});
      setRefreshKey((key) => key + 1);
    } catch (requestError) {
      setCreateError((current) => ({ ...current, [endpoint]: getErrorMessage(requestError) }));
    } finally {
      setCreating(false);
    }
  }

  async function confirmRowAction() {
    if (!pendingRowAction || !activeResource) return;
    const rowId = pendingRowAction.record.id ?? pendingRowAction.record.uuid;
    if (!rowId) return;
    setRowActionBusy(true);
    setRowActionError("");
    setRowActionMessage("");
    try {
      const configuredEndpointBase = pendingRowAction.action.endpointBase ?? activeResource.endpoint.split("?")[0];
      const endpointBase = configuredEndpointBase.replace("{id}", encodeURIComponent(String(rowId)));
      const endpoint = pendingRowAction.action.collectionEndpoint ? endpointBase : `${endpointBase}${String(rowId)}/${pendingRowAction.action.endpointSuffix}`;
      const payload: JsonRecord = {};
      for (const field of pendingRowAction.action.fields ?? []) {
        const value = rowActionValues[rowActionValueKey(pendingRowAction.action, field.key)];
        if (field.type === "checkbox") {
          if (value === true || field.submitFalse) payload[field.key] = value === true;
          continue;
        }
        if (typeof value !== "string" || value.trim() === "") continue;
        if (field.type === "number") payload[field.key] = Number(value);
        else if (field.type === "json") payload[field.key] = JSON.parse(value);
        else payload[field.key] = value;
      }
      const response = await apiRequestLive<unknown>(endpoint, { method: pendingRowAction.action.method ?? "POST", ...(pendingRowAction.action.idempotencyHeader && pendingRowAction.idempotencyKey ? { headers: { [pendingRowAction.action.idempotencyHeader]: pendingRowAction.idempotencyKey } } : {}), ...(Object.keys(payload).length ? { body: JSON.stringify(payload) } : {}) });
      const result = isRecord(response.data) ? response.data : null;
      const reference = result?.authorization_number ?? result?.requisition_number ?? result?.order_number ?? result?.consultation_number ?? result?.request_number ?? result?.admission_number ?? result?.id;
      setRowActionMessage(reference ? `${pendingRowAction.action.label} completed (${String(reference)}).` : `${pendingRowAction.action.label} completed.`);
      setPendingRowAction(null);
      setRowActionValues({});
      setRefreshKey((key) => key + 1);
    } catch (requestError) {
      setRowActionError(getErrorMessage(requestError));
    } finally {
      setRowActionBusy(false);
    }
  }

  useEffect(() => {
    if (!activeResource) {
      setRecords([]);
      setError("");
      return;
    }
    if (activeResource.queryFields && !queryReady) {
      setRecords([]);
      setError("");
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError("");
    const endpointParts = activeResource.endpoint.split("?", 2);
    const query = new URLSearchParams(endpointParts[1] ?? "");
    let endpoint = endpointParts[0];
    if (activeResource.pagination) {
      query.set("page", String(resourcePage));
      if (!query.has("page_size")) query.set("page_size", "50");
    }
    if (isEmergencyVisitList) {
      query.set("page", String(erPage));
      query.set("page_size", "50");
      if (filter.trim()) query.set("search", filter.trim());
      if (erStatus) query.set("status", erStatus);
      if (erTriage) query.set("triage_category", erTriage);
      endpoint = "/emergency/visits/";
    }
    activeResource.queryFields?.forEach((field) => {
      const value = queryValues[field.key]?.trim();
      if (!value) return;
      if (activeResource.pathFields?.includes(field.key)) endpoint = endpoint.replace(`{${field.key}}`, encodeURIComponent(value));
      else query.set(field.key, value);
    });
    const requestEndpoint = query.size ? `${endpoint}?${query.toString()}` : endpoint;
    apiRequestLive<unknown>(requestEndpoint)
      .then((response) => {
        if (!cancelled) {
          setRecords(normalizeRecords(response.data));
          const pagination = response.meta.pagination;
          const totalPages = pagination && typeof pagination.total_pages === "number" ? pagination.total_pages : 1;
          if (isEmergencyVisitList) setErPages(Math.max(1, totalPages));
          if (activeResource.pagination) setResourcePages(Math.max(1, totalPages));
        }
      })
      .catch((requestError: unknown) => {
        if (!cancelled) {
          setRecords([]);
          setError(getErrorMessage(requestError));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeResource, queryReady, queryValues, refreshKey, isEmergencyVisitList, erPage, erStatus, erTriage, filter, resourcePage]);

  useEffect(() => {
    if (!isEmergencyVisitList || !selectedErVisitId) return;
    let cancelled = false;
    setErDetailLoading(true);
    setErDetailError("");
    apiRequestLive<JsonRecord>(`/emergency/visits/${encodeURIComponent(selectedErVisitId)}/`)
      .then((response) => { if (!cancelled) setSelectedErVisit(response.data); })
      .catch((requestError: unknown) => { if (!cancelled) setErDetailError(getErrorMessage(requestError)); })
      .finally(() => { if (!cancelled) setErDetailLoading(false); });
    return () => { cancelled = true; };
  }, [isEmergencyVisitList, selectedErVisitId]);

  const filteredRecords = records.filter((record) =>
    activeResource?.columns
      .map((column) => cellValue(record, column.key))
      .join(" ")
      .toLowerCase()
      .includes(filter.trim().toLowerCase()),
  );

  useEffect(() => {
    if (visibleResources.length && !visibleResources.some((resource) => resource.title === activeTitle)) {
      setActiveTitle(visibleResources[0].title);
    }
  }, [activeTitle, visibleResources]);

  if (!visibleResources.length) {
    return (
      <Card role="status">
        <h3 className="font-semibold">No authorized live views</h3>
        <p className="mt-1 text-sm text-muted">
          The active backend workspace permissions do not include a view grant for this module's resources.
        </p>
      </Card>
    );
  }

  return (
    <Card className="space-y-4">
      {(moduleCode as string) === "FR-GOV" && <PayerClearance module="government-schemes"/>}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold">{activeResource?.title}</h3>
          <p className="mt-1 text-sm text-muted">Live records from the authorized workspace API. API errors are shown directly; this screen does not replace them with demo rows.</p>
        </div>
        <button className="rounded-lg border border-line px-3 py-2 text-sm font-semibold" type="button" onClick={() => setRefreshKey((key) => key + 1)}>
          Refresh
        </button>
      </div>
      <nav className="flex flex-wrap gap-2" aria-label={`${moduleCode} live resources`}>
        {visibleResources.map((resource) => (
          <button key={resource.title} type="button" className={`rounded-full border px-3 py-1.5 text-sm ${activeResource?.title === resource.title ? "border-primary bg-primary text-primary-foreground" : "border-line text-ink"}`} onClick={() => { setActiveTitle(resource.title); setFilter(""); setQueryReady(false); setResourcePage(1); }}>
            {resource.title}
          </button>
        ))}
      </nav>
      <label className="block max-w-md text-sm">
        Search loaded records
        <input className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={filter} onChange={(event) => setFilter(event.target.value)} />
      </label>
      {activeResource?.queryFields ? (
        <form className="grid gap-3 rounded-lg border border-line p-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end" onSubmit={(event) => { event.preventDefault(); setQueryReady(true); setRefreshKey((key) => key + 1); }}>
          {activeResource.queryFields.map((field) => (
            <label className="block text-sm" key={field.key}>
              {field.label}{field.required ? " *" : ""}
              {LINKED_RECORD_FIELDS[field.key] ? <LinkedRecordSelect field={field} value={queryValues[field.key] ?? ""} onChange={(next) => setQueryValues((current) => ({ ...current, [field.key]: next }))} /> : <input className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" type={field.type ?? "text"} required={field.required} value={queryValues[field.key] ?? ""} onChange={(event) => setQueryValues((current) => ({ ...current, [field.key]: event.target.value }))} />}
            </label>
          ))}
          <button className="rounded-lg border border-line px-3 py-2 text-sm font-semibold" type="submit">{activeResource.queryActionLabel ?? "Check availability"}</button>
        </form>
      ) : null}
      {loading ? <p role="status" className="text-sm text-muted">Loading live records…</p> : null}
      {error ? <p role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-900">{error}</p> : null}
      {rowActionMessage ? <p role="status" className="text-sm text-emerald-700">{rowActionMessage}</p> : null}
      {rowActionError ? <p role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-900">{rowActionError}</p> : null}
      {pendingRowAction ? (
        <form className="space-y-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-amber-950" role="group" aria-label="Confirm workflow action" onSubmit={(event) => { event.preventDefault(); void confirmRowAction(); }}>
          <p className="font-semibold">{pendingRowAction.action.confirmation}</p>
          {pendingRowAction.action.fields?.length ? <div className="grid gap-3 sm:grid-cols-2">{pendingRowAction.action.fields.map((field) => {
            const key = rowActionValueKey(pendingRowAction.action, field.key);
            return <label className={`block text-sm ${field.type === "textarea" || field.type === "json" ? "sm:col-span-2" : ""}`} key={key}>
              {field.label}{field.required ? " *" : ""}
              {field.type === "checkbox" ? <input className="ml-2 align-middle" type="checkbox" required={field.required} checked={rowActionValues[key] === true} onChange={(event) => setRowActionValues((current) => ({ ...current, [key]: event.target.checked }))} /> : field.type === "select" ? <select className="mt-1 w-full rounded-lg border border-amber-300 bg-white px-3 py-2" required={field.required} value={String(rowActionValues[key] ?? "")} onChange={(event) => setRowActionValues((current) => ({ ...current, [key]: event.target.value }))}><option value="">Select…</option>{field.options?.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select> : field.type === "textarea" || field.type === "json" ? <textarea className="mt-1 min-h-24 w-full rounded-lg border border-amber-300 bg-white px-3 py-2" required={field.required} value={String(rowActionValues[key] ?? "")} placeholder={field.placeholder} onChange={(event) => setRowActionValues((current) => ({ ...current, [key]: event.target.value }))} /> : LINKED_RECORD_FIELDS[field.key] ? <LinkedRecordSelect field={field} tone="confirm" value={String(rowActionValues[key] ?? "")} onChange={(next) => setRowActionValues((current) => ({ ...current, [key]: next }))} /> : <input className="mt-1 w-full rounded-lg border border-amber-300 bg-white px-3 py-2" type={field.type ?? "text"} step={field.type === "number" ? "any" : undefined} required={field.required} value={String(rowActionValues[key] ?? "")} placeholder={field.placeholder} onChange={(event) => setRowActionValues((current) => ({ ...current, [key]: event.target.value }))} />}
            </label>;
          })}</div> : null}
          <div className="flex flex-wrap gap-2">
            <button className="rounded-lg bg-amber-700 px-3 py-2 text-sm font-semibold text-white disabled:opacity-60" type="submit" disabled={rowActionBusy}>{rowActionBusy ? "Submitting…" : `Confirm ${pendingRowAction.action.label}`}</button>
            <button className="rounded-lg border border-amber-700 px-3 py-2 text-sm font-semibold" type="button" disabled={rowActionBusy} onClick={() => setPendingRowAction(null)}>Cancel</button>
          </div>
        </form>
      ) : null}
      {createConfigs.map((createConfig) => {
        const action = createConfig.permissionAction ?? "create";
        const canCreate = hasResourcePermission(effectivePermissions, moduleCode, createConfig.permissionResource, action);
        return canCreate ? (
        <form className="space-y-3 rounded-xl border border-line p-4" data-endpoint={createConfig.endpoint} key={createConfig.endpoint} onSubmit={submitCreate}>
          <div>
            <h4 className="font-semibold">{createConfig.title}</h4>
            <p className="mt-1 text-sm text-muted">{createConfig.note}</p>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            {createConfig.fields.map((field) => (
                <label className={`block text-sm ${field.type === "textarea" || field.type === "json" ? "sm:col-span-2" : ""}`} key={`${createConfig.endpoint}:${field.key}`}>
                {field.label}{field.required ? " *" : ""}
                {field.type === "checkbox" ? (
                  <input className="ml-2 align-middle" type="checkbox" checked={createValues[createValueKey(createConfig.endpoint, field.key)] === true} onChange={(event) => setCreateValues((current) => ({ ...current, [createValueKey(createConfig.endpoint, field.key)]: event.target.checked }))} />
                ) : field.type === "select" ? (
                  <select className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" required={field.required} value={String(createValues[createValueKey(createConfig.endpoint, field.key)] ?? "")} onChange={(event) => setCreateValues((current) => ({ ...current, [createValueKey(createConfig.endpoint, field.key)]: event.target.value }))}>
                    <option value="">Select…</option>
                    {field.options?.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
                  </select>
                ) : field.type === "textarea" || field.type === "json" ? (
                  <textarea className="mt-1 min-h-24 w-full rounded-lg border border-line bg-surface px-3 py-2 font-mono text-xs" required={field.required} placeholder={field.placeholder} value={String(createValues[createValueKey(createConfig.endpoint, field.key)] ?? "")} onChange={(event) => setCreateValues((current) => ({ ...current, [createValueKey(createConfig.endpoint, field.key)]: event.target.value }))} />
                ) : LINKED_RECORD_FIELDS[field.key] ? (
                  <LinkedRecordSelect field={field} value={String(createValues[createValueKey(createConfig.endpoint, field.key)] ?? "")} onChange={(next) => setCreateValues((current) => ({ ...current, [createValueKey(createConfig.endpoint, field.key)]: next }))} />
                ) : (
                  <input className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" type={field.type ?? "text"} step={field.type === "number" ? "any" : undefined} required={field.required} placeholder={field.placeholder} value={String(createValues[createValueKey(createConfig.endpoint, field.key)] ?? "")} onChange={(event) => setCreateValues((current) => ({ ...current, [createValueKey(createConfig.endpoint, field.key)]: event.target.value }))} />
                )}
              </label>
            ))}
          </div>
          {createError[createConfig.endpoint] ? <p role="alert" className="text-sm text-red-700">{createError[createConfig.endpoint]}</p> : null}
          {createSuccess[createConfig.endpoint] ? <p role="status" className="text-sm text-emerald-700">{createSuccess[createConfig.endpoint]}</p> : null}
          <button className="rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-60" type="submit" disabled={creating}>{creating ? "Saving…" : "Submit to live API"}</button>
        </form>
      ) : createConfig ? (
        <p key={createConfig.endpoint} className="rounded-lg border border-line p-3 text-sm text-muted">{createConfig.title} requires the backend “{action}” permission for {createConfig.permissionResource}; no action is available for this account.</p>
      ) : null;
      })}
      {!loading && !error ? (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[680px] text-left text-sm">
            <thead><tr className="border-b border-line text-xs uppercase text-muted">{activeResource?.columns.map((column) => <th className="p-2" key={column.key}>{column.label}</th>)}{availableRowActions.length ? <th className="p-2">Actions</th> : null}</tr></thead>
            <tbody>
              {filteredRecords.map((record, index) => (
                <tr className="border-b border-line/70" key={String(record.id ?? record.uuid ?? record.record_number ?? index)}>
                  {activeResource?.columns.map((column) => <td className="p-2 align-top" key={column.key}>{cellValue(record, column.key)}</td>)}
                  {availableRowActions.length ? <td className="p-2 align-top"><div className="flex flex-wrap gap-2">{availableRowActions.map((action) => <button key={action.label} className="rounded-lg border border-line px-2 py-1 text-xs font-semibold disabled:opacity-60" type="button" disabled={!record.id && !record.uuid} onClick={() => { setRowActionError(""); setRowActionValues(Object.fromEntries((action.fields ?? []).map((field) => { const recordValue = field.defaultFromRecord ? record[field.defaultFromRecord] : undefined; return [rowActionValueKey(action, field.key), recordValue === null || recordValue === undefined ? "" : String(recordValue)]; }))); setPendingRowAction({ action, record, ...(action.idempotencyHeader ? { idempotencyKey: globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}` } : {}) }); }}>{action.label}</button>)}</div></td> : null}
                </tr>
              ))}
              {!filteredRecords.length ? <tr><td className="p-4 text-muted" colSpan={(activeResource?.columns.length ?? 1) + (availableRowActions.length ? 1 : 0)}>No live records match this view.</td></tr> : null}
            </tbody>
          </table>
        </div>
      ) : null}
      {isEmergencyVisitList && !error && <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3"><span className="text-sm text-muted">Page {erPage} of {erPages}</span><div className="flex gap-2"><button type="button" className="rounded-lg border border-line px-3 py-2 text-sm disabled:opacity-50" disabled={loading || erPage <= 1} onClick={() => setErPage((page) => Math.max(1, page - 1))}>Previous</button><button type="button" className="rounded-lg border border-line px-3 py-2 text-sm disabled:opacity-50" disabled={loading || erPage >= erPages} onClick={() => setErPage((page) => Math.min(erPages, page + 1))}>Next</button></div></div>}
      {activeResource?.pagination && !error && <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3"><span className="text-sm text-muted">Page {resourcePage} of {resourcePages}</span><div className="flex gap-2"><button type="button" className="rounded-lg border border-line px-3 py-2 text-sm disabled:opacity-50" disabled={loading || resourcePage <= 1} onClick={() => setResourcePage((page) => Math.max(1, page - 1))}>Previous</button><button type="button" className="rounded-lg border border-line px-3 py-2 text-sm disabled:opacity-50" disabled={loading || resourcePage >= resourcePages} onClick={() => setResourcePage((page) => Math.min(resourcePages, page + 1))}>Next</button></div></div>}
    </Card>
  );
}
