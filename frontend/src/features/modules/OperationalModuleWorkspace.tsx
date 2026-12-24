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
  optionsFromRecord?: string;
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
  pathIdField?: string;
  recordDetailEndpoint?: string;
  recordFlag?: string;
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

const IPD_INCOMING_RECOMMENDATIONS: ResourceConfig = {
  title: "Incoming Recommendations",
  permissionResource: "admission",
  endpoint: "/ipd/recommendations/?page_size=50",
  columns: [
    { key: "recommendation_number", label: "Recommendation" },
    { key: "patient_name", label: "Patient" },
    { key: "originating_doctor", label: "Originating doctor" },
    { key: "clinical_department", label: "Clinical department" },
    { key: "admission_type", label: "Admission type" },
    { key: "preferred_ward_type", label: "Preferred ward" },
    { key: "status", label: "Status" },
  ],
  rowActions: [{
    label: "Acknowledge recommendation",
    endpointSuffix: "acknowledge/",
    idempotencyHeader: "Idempotency-Key",
    permissionResource: "admission",
    permissionAction: "create",
    confirmation: "Acknowledge this OPD admission recommendation. This only updates recommendation status; it does not create an admission or allocate a bed.",
    fields: [],
  }],
};

const RESOURCES: Record<ModuleCode, readonly ResourceConfig[]> = {
  ER: [
    {
      title: "Emergency visits", permissionResource: "visit", endpoint: "/emergency/visits/?page_size=50",
      columns: [{ key: "visit_number", label: "Emergency visit reference" }, { key: "patient_uhid", label: "Patient identifier" }, { key: "patient_name", label: "Patient" }, { key: "arrival_mode", label: "Arrival" }, { key: "arrived_at", label: "Intake time" }, { key: "chief_complaint", label: "Presenting complaint" }, { key: "status", label: "Status" }, { key: "current_triage_category", label: "Triage" }, { key: "attending_doctor_name", label: "Assigned clinician" }],
      create: { title: "Register emergency visit", endpoint: "/emergency/visits/", permissionResource: "visit", idempotencyHeader: "Idempotency-Key", note: "Provide either a known patient UUID or a temporary_patient JSON object for an unidentified patient. The server enforces exactly one identity path.", fields: [{ key: "patient_id", label: "Known patient ID (UUID)" }, { key: "temporary_patient", label: "Temporary patient details (JSON)", type: "json", placeholder: "{\"unknown_patient_descriptor\":\"Adult male, brought by ambulance\"}" }, { key: "department_id", label: "Department ID (UUID)" }, { key: "arrival_mode", label: "Arrival mode", type: "select", options: [{ value: "walk_in", label: "Walk in" }, { value: "ambulance", label: "Ambulance" }, { value: "police_escort", label: "Police escort / MLC" }, { value: "referred", label: "Referred from outside facility" }, { value: "brought_unconscious", label: "Brought unconscious / unknown" }, { value: "other", label: "Other" }] }, { key: "chief_complaint", label: "Presenting complaint", required: true }] },
      rowActions: [
        { label: "Record triage", endpointSuffix: "triage/", idempotencyHeader: "Idempotency-Key", permissionResource: "triage", permissionAction: "create", confirmation: "Record triage for this emergency visit. Enter the assessed urgency; the backend validates and audits this clinical decision.", fields: [{ key: "triage_category", label: "Triage category", type: "select", required: true, options: [{ value: "red", label: "Red — immediate" }, { value: "orange", label: "Orange — very urgent" }, { value: "yellow", label: "Yellow — urgent" }, { value: "green", label: "Green — standard" }, { value: "black", label: "Expectant / deceased" }] }, { key: "priority_score", label: "Priority score (1–5)", type: "number" }, { key: "is_retriage", label: "This is a re-triage", type: "checkbox" }, { key: "temperature_c", label: "Temperature (°C)", type: "number" }, { key: "pulse_bpm", label: "Pulse (bpm)", type: "number" }, { key: "respiratory_rate", label: "Respiratory rate", type: "number" }, { key: "systolic_bp_mmhg", label: "Systolic BP", type: "number" }, { key: "diastolic_bp_mmhg", label: "Diastolic BP", type: "number" }, { key: "spo2_percent", label: "SpO₂ (%)", type: "number" }, { key: "gcs_score", label: "GCS score", type: "number" }, { key: "pain_score", label: "Pain score", type: "number" }] },
        { label: "Record clinical assessment", endpointSuffix: "assessments/", idempotencyHeader: "Idempotency-Key", permissionResource: "assessment", permissionAction: "create", confirmation: "Record clinician-authored assessment and treatment actually provided. EMR synchronization is audited by the API.", fields: [{ key: "assessment_summary", label: "Assessment", type: "textarea", required: true }, { key: "treatment_given", label: "Treatment given", type: "textarea" }, { key: "provisional_diagnosis_text", label: "Provisional diagnosis" }, { key: "sync_to_emr", label: "Sync finalized note to EMR", type: "checkbox", submitFalse: true }] },
        { label: "Create STAT order", endpointSuffix: "stat-orders/", idempotencyHeader: "Idempotency-Key", permissionResource: "stat_order", permissionAction: "create", confirmation: "Create an ER STAT laboratory, radiology, or medication order. Enter JSON arrays for test/package IDs or medication items as required; procedure orders are not offered because the API does not yet link them to the procedure workflow.", fields: [{ key: "order_type", label: "Order type", type: "select", required: true, options: [{ value: "laboratory", label: "Laboratory" }, { value: "radiology", label: "Radiology" }, { value: "medication", label: "Medication" }] }, { key: "clinical_indication", label: "Clinical indication", required: true }, { key: "instructions", label: "Instructions", type: "textarea" }, { key: "service_code", label: "Service code" }, { key: "lab_department_id", label: "Lab department UUID" }, { key: "test_ids", label: "Test IDs (JSON array)", type: "json", placeholder: "[\"uuid\"]" }, { key: "package_ids", label: "Package IDs (JSON array)", type: "json", placeholder: "[\"uuid\"]" }, { key: "radiology_department_id", label: "Radiology department UUID" }, { key: "procedure_id", label: "Radiology procedure UUID" }, { key: "items", label: "Medication items (JSON array)", type: "json", placeholder: "[{\"medicine_id\":\"uuid\",\"dose\":\"1\",\"dose_unit\":\"mg\",\"route\":\"oral\",\"frequency\":\"once\"}]" }] },
        { label: "Request identity reconciliation", endpointSuffix: "reconcile/", idempotencyHeader: "Idempotency-Key", permissionResource: "reconciliation", permissionAction: "create", confirmation: "Request reconciliation for this temporary patient. Provide verification method and evidence. A separate authorized reviewer must decide the request.", fields: [{ key: "mode", label: "Reconciliation mode", type: "select", required: true, options: [{ value: "merge_into_existing", label: "Merge into existing patient" }, { value: "promote_new_permanent", label: "Create permanent patient" }] }, { key: "verification_method", label: "Verification method", required: true }, { key: "verification_evidence", label: "Verification evidence", type: "textarea", required: true }, { key: "target_patient_id", label: "Existing target patient UUID" }, { key: "first_name", label: "First name (new patient)" }, { key: "middle_name", label: "Middle name" }, { key: "last_name", label: "Last name" }, { key: "date_of_birth", label: "Date of birth", type: "date" }, { key: "approximate_age", label: "Approximate age", type: "number" }, { key: "sex", label: "Sex at registration", type: "select", options: [{ value: "male", label: "Male" }, { value: "female", label: "Female" }, { value: "other", label: "Other" }, { value: "unspecified", label: "Unspecified" }] }, { key: "phone", label: "Phone" }] },
        { label: "Approve or reject reconciliation", endpointBase: "/emergency/reconciliations/{id}/", pathIdField: "reconciliation_id", recordDetailEndpoint: "/emergency/visits/{id}/", recordFlag: "is_temporary_identity", endpointSuffix: "decide/", idempotencyHeader: "Idempotency-Key", permissionResource: "reconciliation", permissionAction: "approve", confirmation: "Review a pending identity reconciliation. Rejection requires a reason in notes.", fields: [{ key: "reconciliation_id", label: "Reconciliation request", type: "select", required: true, optionsFromRecord: "reconciliation_records" }, { key: "decision", label: "Decision", type: "select", required: true, options: [{ value: "approve", label: "Approve" }, { value: "reject", label: "Reject" }] }, { key: "notes", label: "Notes (required for rejection)", type: "textarea" }] },
      ],
    },
    { title: "Emergency disposition", permissionResource: "visit", endpoint: "/emergency/visits/?page_size=50", columns: [{ key: "visit_number", label: "Visit" }, { key: "patient_name", label: "Patient" }, { key: "status", label: "Status" }, { key: "admitted_admission_id", label: "Linked admission" }], rowActions: [{ label: "Assign observation bed", endpointSuffix: "observation-bed/", idempotencyHeader: "Idempotency-Key", permissionResource: "observation_bed", permissionAction: "create", confirmation: "Assign a real, clean observation bed. The API validates bed readiness, patient state and access; dirty beds are rejected.", fields: [{ key: "bed_id", label: "Clean ER bed ID (UUID)", required: true }] }, { label: "Complete clinical disposition", endpointSuffix: "disposition/", idempotencyHeader: "Idempotency-Key", permissionResource: "disposition", permissionAction: "create", confirmation: "Submit the treating clinician's disposition. Admission requires a clean target bed and valid department; the backend performs the transfer atomically and prevents duplicate decisions.", fields: [{ key: "disposition_type", label: "Disposition", type: "select", required: true, options: [{ value: "discharge_home", label: "Discharge home" }, { value: "admit_ipd", label: "Admit to inpatient care" }, { value: "refer_internal_opd", label: "Refer to internal OPD" }, { value: "refer_external", label: "Transfer externally" }, { value: "lama", label: "Left without being seen" }, { value: "absconded", label: "Absconded" }, { value: "expired", label: "Expired" }] }, { key: "target_department_id", label: "Destination department UUID" }, { key: "target_doctor_id", label: "Destination doctor UUID" }, { key: "admission_category", label: "Admission category", type: "select", options: [{ value: "medical", label: "Medical" }, { value: "surgical", label: "Surgical" }, { value: "icu", label: "ICU" }, { value: "maternity", label: "Maternity" }, { value: "pediatric", label: "Pediatric" }, { value: "observation", label: "Observation" }, { value: "isolation", label: "Isolation" }] }, { key: "bed_id", label: "Clean destination bed UUID" }, { key: "destination", label: "External destination" }, { key: "provisional_diagnosis", label: "Provisional diagnosis", type: "textarea" }, { key: "clinical_summary", label: "Clinical summary", type: "textarea" }, { key: "notes", label: "Disposition notes", type: "textarea" }] }] },
  ],
  IPD: [{ title: "Admissions", permissionResource: "admission", endpoint: "/ipd/admissions/?page_size=50", columns: [{ key: "admission_number", label: "Admission" }, { key: "patient_name", label: "Patient" }, { key: "status", label: "Status" }, { key: "current_ward_name", label: "Ward" }, { key: "current_bed_code", label: "Bed" }, { key: "discharge_summary.summary_number", label: "Discharge summary" }], create: { title: "Create admission request", endpoint: "/ipd/admissions/", permissionResource: "admission", note: "The server validates admission eligibility, active department/doctor/bed records, conflicts and required approval. IDs must refer to records visible to this workspace.", fields: [{ key: "admission_source", label: "Admission source", type: "select", required: true, options: [{ value: "opd_recommendation", label: "OPD recommendation" }, { value: "emergency_referral", label: "Emergency referral" }, { value: "direct_inpatient", label: "Direct planned admission" }] }, { key: "admission_category", label: "Admission category", type: "select", required: true, options: [{ value: "medical", label: "Medical" }, { value: "surgical", label: "Surgical" }, { value: "icu", label: "Critical care / ICU" }, { value: "maternity", label: "Maternity" }, { value: "pediatric", label: "Pediatric" }, { value: "observation", label: "Observation" }, { value: "isolation", label: "Isolation care" }] }, { key: "patient_id", label: "Patient ID (UUID)", required: true }, { key: "department_id", label: "Department ID (UUID)", required: true }, { key: "admitting_doctor_id", label: "Admitting doctor ID (UUID)" }, { key: "provisional_diagnosis", label: "Provisional diagnosis", required: true }, { key: "chief_complaint", label: "Chief complaint", required: true }, { key: "clinical_summary", label: "Clinical summary", required: true }, { key: "bed_id", label: "Requested bed ID (UUID)" }] }, rowActions: [{ label: "Transfer to clean bed", endpointSuffix: "transfer-bed/", idempotencyHeader: "Idempotency-Key", permissionResource: "admission", permissionAction: "transfer", confirmation: "Transfer this inpatient to a clean bed. The API checks availability and releases the prior bed into cleaning.", fields: [{ key: "to_bed_id", label: "Destination bed UUID", required: true }, { key: "reason", label: "Transfer reason", type: "textarea", required: true }] }, { label: "Record ward progress note", endpointSuffix: "progress-notes/", permissionResource: "progress_note", permissionAction: "create", confirmation: "Enter the responsible clinician's documented assessment. The note is mirrored to EMR only when Sync to EMR is selected.", fields: [{ key: "note_type", label: "Note type", type: "select", required: true, options: [{ value: "round_note", label: "Ward round" }, { value: "nursing_note", label: "Inpatient nursing note" }, { value: "icu_note", label: "ICU clinical progress" }, { value: "consultant_review", label: "Consultant review" }, { value: "clinical_progress", label: "Clinical progress" }, { value: "procedure_note", label: "Procedure note" }] }, { key: "subjective", label: "Subjective", type: "textarea" }, { key: "objective", label: "Objective", type: "textarea" }, { key: "assessment", label: "Assessment", type: "textarea", required: true }, { key: "plan", label: "Plan", type: "textarea" }, { key: "vitals_snapshot", label: "Vitals snapshot (JSON)", type: "json", placeholder: "{\"pulse_bpm\":72}" }, { key: "sync_to_emr", label: "Sync to EMR", type: "checkbox", submitFalse: true }] }, { label: "Create inpatient order", endpointSuffix: "orders/", permissionResource: "order", permissionAction: "create", confirmation: "Create a clinically indicated order. Link a lab, radiology or medication order when applicable; the API enforces its prerequisites.", fields: [{ key: "order_category", label: "Category", type: "select", required: true, options: [{ value: "laboratory", label: "Laboratory" }, { value: "radiology", label: "Radiology" }, { value: "medication", label: "Medication" }, { value: "nursing_task", label: "Nursing task" }, { value: "icu_consult", label: "ICU consult" }, { value: "ot_procedure", label: "OT procedure" }, { value: "maternity_care", label: "Maternity" }, { value: "dietary", label: "Dietary" }, { value: "physiotherapy", label: "Physiotherapy" }, { value: "other", label: "Other" }] }, { key: "title", label: "Order", required: true }, { key: "instructions", label: "Instructions", type: "textarea" }, { key: "priority", label: "Priority", type: "select", options: [{ value: "routine", label: "Routine" }, { value: "urgent", label: "Urgent" }, { value: "stat", label: "STAT" }] }, { key: "linked_resource_id", label: "Existing order UUID" }, { key: "service_code", label: "Approved service code" }, { key: "target_specialty_code", label: "Target specialty code" }, { key: "post_charge", label: "Post approved charge", type: "checkbox" }] }, { label: "Initiate discharge", endpointSuffix: "initiate-discharge/", permissionResource: "admission", permissionAction: "update", confirmation: "Start discharge readiness for this inpatient. This does not finalize discharge or release the bed.", fields: [{ key: "discharge_notes", label: "Readiness notes", type: "textarea" }] }, { label: "Complete discharge", endpointSuffix: "discharge/", idempotencyHeader: "Idempotency-Key", permissionResource: "admission", permissionAction: "release", confirmation: "Finalize discharge, create the final summary, complete the encounter and release the bed into cleaning. The API enforces clinical and financial prerequisites.", fields: [{ key: "discharge_type", label: "Discharge type", type: "select", required: true, options: [{ value: "routine", label: "Routine medical discharge" }, { value: "lama", label: "Left against medical advice" }, { value: "referred", label: "Referred to higher center" }, { value: "absconded", label: "Absconded" }, { value: "expired", label: "Expired" }, { value: "transfer_out", label: "Transferred out" }] }, { key: "final_diagnosis", label: "Final diagnosis", type: "textarea", required: true }, { key: "hospital_course", label: "Hospital course", type: "textarea", required: true }, { key: "procedures_performed", label: "Procedures performed", type: "textarea" }, { key: "discharge_medications_note", label: "Discharge medication instructions", type: "textarea" }, { key: "follow_up_instructions", label: "Follow-up instructions", type: "textarea" }, { key: "follow_up_date", label: "Follow-up date", type: "date" }, { key: "condition_at_discharge", label: "Condition at discharge" }, { key: "discharge_notes", label: "Discharge notes", type: "textarea" }] }] }],
  BED: [
    { title: "Bed occupancy", permissionResource: "bed", endpoint: "/beds/occupancy/", columns: [{ key: "ward_name", label: "Ward" }, { key: "room_number", label: "Room" }, { key: "bed_code", label: "Bed" }, { key: "status", label: "Status" }, { key: "patient_name", label: "Patient" }] },
    { title: "Beds", permissionResource: "bed", endpoint: "/beds/?page_size=50", columns: [{ key: "bed_code", label: "Bed" }, { key: "bed_label", label: "Label" }, { key: "room_number", label: "Room" }, { key: "ward_name", label: "Ward" }, { key: "status", label: "Status" }, { key: "version", label: "Version" }], create: { title: "Register bed", endpoint: "/beds/", permissionResource: "bed", permissionAction: "configure", note: "A room UUID must refer to an active room in an authorized department. The backend enforces uniqueness, capacity and policy.", fields: [{ key: "room_id", label: "Room ID (UUID)", required: true }, { key: "bed_code", label: "Bed code", required: true }, { key: "bed_label", label: "Bed label", required: true }, { key: "bed_type", label: "Bed type", type: "select", required: true, options: [{ value: "standard", label: "Standard" }, { value: "electric", label: "Electric" }, { value: "icu_ventilator", label: "ICU / ventilator" }, { value: "pediatric", label: "Pediatric" }, { value: "maternity", label: "Maternity" }, { value: "er_trolley", label: "ER trolley" }] }, { key: "is_isolation_bed", label: "Isolation bed", type: "checkbox" }] }, rowActions: [{ label: "Reserve for patient", endpointSuffix: "reserve/", idempotencyHeader: "Idempotency-Key", permissionResource: "bed", permissionAction: "allocate", confirmation: "Reserve a clean available bed for the identified patient. The API enforces state, identity and department scope.", fields: [{ key: "patient_id", label: "Patient UUID", required: true }, { key: "notes", label: "Reservation note" }] }, { label: "Allocate to patient", endpointSuffix: "allocate/", idempotencyHeader: "Idempotency-Key", permissionResource: "bed", permissionAction: "allocate", confirmation: "Allocate this clean bed to the identified patient. Existing reservations must match and backend conflict checks remain authoritative.", fields: [{ key: "patient_id", label: "Patient UUID", required: true }, { key: "notes", label: "Allocation note" }] }, { label: "Cancel reservation", endpointSuffix: "cancel-reservation/", idempotencyHeader: "Idempotency-Key", permissionResource: "bed", permissionAction: "allocate", confirmation: "Cancel the selected bed reservation. The API restores availability only when the reservation state permits it.", fields: [{ key: "reason", label: "Cancellation reason", type: "textarea", required: true }] }, { label: "Release occupied bed", endpointSuffix: "release/", idempotencyHeader: "Idempotency-Key", permissionResource: "bed", permissionAction: "release", confirmation: "Release the occupied bed into the cleaning workflow. It will remain unavailable until cleaning is approved.", fields: [{ key: "reason", label: "Release reason", type: "textarea", required: true }] }, { label: "Transition bed status", endpointSuffix: "status/", idempotencyHeader: "Idempotency-Key", permissionResource: "bed", permissionAction: "update", confirmation: "Request a cleaning, isolation, or maintenance transition. The API checks the current status, permission, and version before applying it.", fields: [{ key: "action", label: "Transition", type: "select", required: true, options: [{ value: "request_cleaning", label: "Request cleaning" }, { value: "start_cleaning", label: "Start cleaning" }, { value: "complete_cleaning", label: "Complete cleaning" }, { value: "set_isolation", label: "Place isolation hold" }, { value: "clear_isolation", label: "Clear isolation hold" }, { value: "set_maintenance", label: "Place under maintenance" }, { value: "clear_maintenance", label: "Clear maintenance" }] }, { key: "reason", label: "Reason / audit note", type: "textarea" }, { key: "expected_version", label: "Current record version", type: "number", required: true, defaultFromRecord: "version" }] }] },
  ],
  OT: [
    { title: "Surgery schedule", permissionResource: "surgery", endpoint: "/ot/surgeries/?page_size=50", columns: [{ key: "surgery_number", label: "Surgery" }, { key: "procedure_name", label: "Procedure" }, { key: "patient_name", label: "Patient" }, { key: "scheduled_start_at", label: "Scheduled start" }, { key: "consent_verified", label: "Consent verified" }, { key: "preop_assessment_completed", label: "Pre-op complete" }, { key: "cssd_sterile_verified", label: "CSSD verified" }, { key: "who_checklist_completed", label: "WHO checks complete" }, { key: "status", label: "Status" }], create: { title: "Schedule surgery", endpoint: "/ot/surgeries/", permissionResource: "surgery", idempotencyHeader: "Idempotency-Key", note: "The backend validates theatre availability, staff assignments and schedule conflicts; booking a slot is not confirmed until accepted by the API.", fields: [{ key: "patient_id", label: "Patient ID (UUID)", required: true }, { key: "admission_id", label: "Admission ID (UUID)" }, { key: "encounter_id", label: "Encounter ID (UUID)" }, { key: "ot_room_id", label: "Theatre room ID (UUID)", required: true }, { key: "primary_surgeon_id", label: "Primary surgeon ID (UUID)", required: true }, { key: "anaesthetist_id", label: "Anaesthetist ID (UUID)" }, { key: "procedure_name", label: "Procedure", required: true }, { key: "preop_diagnosis", label: "Pre-operative diagnosis", required: true }, { key: "scheduled_start_at", label: "Scheduled start", type: "datetime-local", required: true }, { key: "scheduled_end_at", label: "Scheduled end", type: "datetime-local", required: true }, { key: "urgency", label: "Urgency", type: "select", required: true, options: [{ value: "elective", label: "Elective" }, { value: "urgent", label: "Urgent" }, { value: "emergency", label: "Emergency" }] }, { key: "laterality", label: "Laterality", type: "select", options: [{ value: "not_applicable", label: "Not applicable" }, { value: "left", label: "Left" }, { value: "right", label: "Right" }, { value: "bilateral", label: "Bilateral" }] }, { key: "service_code", label: "Approved service code (optional)" }, { key: "notes", label: "Scheduling notes", type: "textarea" }] }, rowActions: [
      { label: "Verify surgical consent", endpointSuffix: "verify-consent/", permissionResource: "consent", permissionAction: "approve", confirmation: "Link and verify the patient's existing granted consent. The API checks patient identity, withdrawal and expiry; it cannot capture consent. Leave the ID blank to use the latest surgical consent for this patient.", fields: [{ key: "consent_id", label: "Patient consent ID (UUID, optional)" }] },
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
    { title: "Schemes", permissionResource: "scheme_rule", endpoint: "/government-schemes/schemes/?page_size=50", columns: [{ key: "id", label: "ID" }, { key: "scheme_code", label: "Scheme" }, { key: "name_en", label: "Name" }, { key: "scheme_category", label: "Category" }, { key: "is_active", label: "Active" }] },
    { title: "Beneficiaries", permissionResource: "beneficiary", endpoint: "/government-schemes/beneficiaries/?page_size=50", columns: [{ key: "beneficiary_number", label: "Beneficiary" }, { key: "patient_name", label: "Patient" }, { key: "scheme_name", label: "Scheme" }, { key: "verification_status", label: "Verification" }], create: { title: "Register beneficiary for verification", endpoint: "/government-schemes/beneficiaries/", permissionResource: "beneficiary", note: "New entries remain documented-unverified until an authorized verification workflow completes. This does not confirm scheme eligibility.", fields: [{ key: "patient_id", label: "Patient ID (UUID)", required: true }, { key: "scheme_info_id", label: "Scheme ID (UUID)", required: true }, { key: "beneficiary_scheme_id", label: "Scheme beneficiary reference", required: true }, { key: "valid_from", label: "Valid from", type: "date", required: true }, { key: "valid_to", label: "Valid to", type: "date", required: true }] } },
    { title: "Authorizations", permissionResource: "authorization", endpoint: "/government-schemes/authorizations/?page_size=50", columns: [{ key: "authorization_number", label: "Authorization" }, { key: "beneficiary_name", label: "Beneficiary" }, { key: "status", label: "Status" }, { key: "requested_amount", label: "Requested" }], rowActions: [{ label: "Submit for authorization", endpointSuffix: "submit/", permissionResource: "authorization", permissionAction: "update", confirmation: "Submit this request to the locally configured authorization review queue? No external scheme response will be fabricated." }, { label: "Record decision", endpointSuffix: "decide/", permissionResource: "authorization", permissionAction: "approve", confirmation: "Record the scheme authorization decision. Confirm the decision and any approved amount; backend policy will validate the transition.", fields: [{ key: "decision", label: "Decision", type: "select", required: true, options: [{ value: "query_raised", label: "Raise query" }, { value: "approved", label: "Approve" }, { value: "partially_approved", label: "Partially approve" }, { value: "rejected", label: "Reject" }, { value: "cancelled", label: "Cancel" }] }, { key: "approved_amount", label: "Approved amount", type: "number" }, { key: "govt_auth_reference", label: "Government authorization reference" }, { key: "decision_notes", label: "Decision notes", type: "textarea" }] }] },
    { title: "Scheme claims", permissionResource: "claim", endpoint: "/government-schemes/claims/?page_size=50", columns: [{ key: "claim_number", label: "Claim" }, { key: "patient_name", label: "Patient" }, { key: "scheme_name", label: "Scheme" }, { key: "status", label: "Status" }, { key: "claim_amount", label: "Amount" }] },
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
    { title: "Health camps", permissionResource: "camp", endpoint: "/rural/camps/?page_size=50", columns: [{ key: "camp_number", label: "Camp" }, { key: "title_en", label: "Title" }, { key: "village_or_locality", label: "Village/locality" }, { key: "scheduled_date", label: "Date" }, { key: "status", label: "Status" }], create: { title: "Schedule a health camp", endpoint: "/rural/camps/", permissionResource: "camp", note: "Camp creation is a live operational record. The API checks department and lead-user authorization.", fields: [{ key: "department_id", label: "Department ID (UUID)", required: true }, { key: "title_en", label: "Camp title", required: true }, { key: "village_or_locality", label: "Village or locality", required: true }, { key: "district", label: "District", required: true }, { key: "scheduled_date", label: "Date", type: "date", required: true }] } },
    { title: "Referrals", permissionResource: "referral", endpoint: "/rural/referrals/?page_size=50", columns: [{ key: "referral_number", label: "Referral" }, { key: "patient_name", label: "Patient" }, { key: "target_department_name", label: "Referred to" }, { key: "status", label: "Status" }] },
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
    for (const key of ["results", "items", "records", "slots", "data", "beds"]) {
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
  beneficiary_id: { endpoint: "/government-schemes/beneficiaries/?page_size=100", labelFields: ["beneficiary_number", "patient_name", "scheme_name"] },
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
  if (error instanceof Error) return error.message;
  const apiError = error as Partial<ApiErrorEnvelope> | undefined;
  const details = apiError?.error;
  if (!details) return "The live workspace could not load. Check access and retry.";
  const fieldMessages = Object.entries(details.field_errors ?? {})
    .flatMap(([field, messages]) => messages.map((message) => `${field}: ${message}`));
  return [details.message, ...fieldMessages].filter(Boolean).join(" ");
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
  initialResource,
}: {
  moduleCode: ModuleCode;
  effectivePermissions: readonly EffectivePermission[];
  initialResource?: string;
}) {
  const visibleResources = useMemo(
    () => (moduleCode === "IPD" ? [RESOURCES[moduleCode][0], IPD_INCOMING_RECOMMENDATIONS, ...RESOURCES[moduleCode].slice(1)] : RESOURCES[moduleCode]).filter((resource) => (resource.permissionResources ?? [resource.permissionResource]).every((permissionResource) => hasResourcePermission(effectivePermissions, moduleCode, permissionResource, "view"))),
    [effectivePermissions, moduleCode],
  );
  const requestedResource = initialResource === "Discharge" ? "Admissions" : initialResource;
  const [activeTitle, setActiveTitle] = useState(requestedResource ?? visibleResources[0]?.title ?? "");
  const [records, setRecords] = useState<JsonRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("");
  const [erStatus, setErStatus] = useState("");
  const [erTriage, setErTriage] = useState("");
  const [erPage, setErPage] = useState(1);
  const [erPages, setErPages] = useState(1);
  const [selectedErVisitId, setSelectedErVisitId] = useState<string | null>(null);
  const [selectedErVisit, setSelectedErVisit] = useState<JsonRecord | null>(null);
  const [erDetailLoading, setErDetailLoading] = useState(false);
  const [erDetailError, setErDetailError] = useState("");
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
  const isDischargeView = initialResource === "Discharge" && moduleCode === "IPD";
  const createConfigs = isDischargeView
    ? []
    : activeResource
      ? [activeResource.create, ...(activeResource.additionalCreates ?? [])]
        .filter((config): config is CreateConfig => Boolean(config))
        .map((config) => moduleCode === "IPD" && activeResource.title === "Admissions" && config.endpoint === "/ipd/admissions/"
          ? { ...config, fields: [{ key: "admission_recommendation_id", label: "Incoming recommendation (select when using OPD recommendation)" }, ...config.fields] }
          : config)
      : [];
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
      if (moduleCode === "ER" && createConfig.endpoint === "/emergency/visits/") {
        const hasPatientId = typeof payload.patient_id === "string" && payload.patient_id.trim() !== "";
        const hasTemporaryPatient = isRecord(payload.temporary_patient);
        if (payload.temporary_patient !== undefined && !hasTemporaryPatient) {
          throw new Error("Temporary patient details must be a JSON object.");
        }
        if (hasPatientId === hasTemporaryPatient) {
          throw new Error("Provide exactly one identity: a known patient ID or temporary patient details.");
        }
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

  async function beginRowAction(action: RowActionConfig, record: JsonRecord) {
    setRowActionError("");
    try {
      let detailRecord = record;
      if (action.recordDetailEndpoint) {
        const visitId = record.id ?? record.uuid;
        if (!visitId) throw new Error("This visit has no ID.");
        const detailPath = action.recordDetailEndpoint.replace("{id}", encodeURIComponent(String(visitId)));
        const response = await apiRequestLive<JsonRecord>(detailPath);
        detailRecord = response.data;
      }
      const fields = (action.fields ?? []).map((field) => {
        if (!field.optionsFromRecord) return field;
        const recordsForOptions = detailRecord[field.optionsFromRecord];
        const options = Array.isArray(recordsForOptions)
          ? recordsForOptions.filter(isRecord).flatMap((item) => {
              const id = item.id;
              if (typeof id !== "string") return [];
              const number = typeof item.reconciliation_number === "string" ? item.reconciliation_number : id;
              const status = typeof item.status === "string" ? item.status : "";
              return [{ value: id, label: status ? `${number} — ${status}` : number }];
            })
          : [];
        return { ...field, options };
      });
      const configuredAction = { ...action, fields };
      setRowActionValues(Object.fromEntries(fields.map((field) => {
        const recordValue = field.defaultFromRecord ? record[field.defaultFromRecord] : undefined;
        return [rowActionValueKey(configuredAction, field.key), recordValue === null || recordValue === undefined ? "" : String(recordValue)];
      })));
      setPendingRowAction({ action: configuredAction, record, ...(action.idempotencyHeader ? { idempotencyKey: globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}` } : {}) });
    } catch (requestError) {
      setRowActionError(getErrorMessage(requestError));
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
      const action = pendingRowAction.action;
      const selectedId = action.pathIdField
        ? String(rowActionValues[rowActionValueKey(action, action.pathIdField)] ?? "")
        : String(rowId);
      if (!selectedId) throw new Error("Select the record this action applies to.");
      const configuredEndpointBase = action.endpointBase ?? activeResource.endpoint.split("?")[0];
      const endpointBase = configuredEndpointBase.replace("{id}", encodeURIComponent(selectedId));
      const endpoint = action.pathIdField
        ? `${endpointBase}${action.endpointSuffix}`
        : action.collectionEndpoint
          ? endpointBase
          : `${endpointBase}${String(rowId)}/${action.endpointSuffix}`;
      const payload: JsonRecord = {};
      for (const field of pendingRowAction.action.fields ?? []) {
        if (field.key === pendingRowAction.action.pathIdField) continue;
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
    const query = new URLSearchParams();
    let endpoint = activeResource.endpoint;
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
          if (isEmergencyVisitList) {
            const pagination = response.meta.pagination;
            const totalPages = pagination && typeof pagination.total_pages === "number" ? pagination.total_pages : 1;
            setErPages(Math.max(1, totalPages));
          }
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
  }, [activeResource, queryReady, queryValues, refreshKey, isEmergencyVisitList, erPage, erStatus, erTriage, filter]);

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
    (isEmergencyVisitList ||
    activeResource?.columns
      .map((column) => cellValue(record, column.key))
      .join(" ")
      .toLowerCase()
      .includes(filter.trim().toLowerCase())),
  );

  useEffect(() => {
    if (requestedResource && visibleResources.some((resource) => resource.title === requestedResource)) {
      setActiveTitle(requestedResource);
      return;
    }
    if (visibleResources.length && !visibleResources.some((resource) => resource.title === activeTitle)) {
      setActiveTitle(visibleResources[0].title);
    }
  }, [activeTitle, requestedResource, visibleResources]);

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
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold">{isDischargeView ? "Discharge readiness" : activeResource?.title}</h3>
          <p className="mt-1 text-sm text-muted">Live records from the authorized workspace API. API errors are shown directly; this screen does not replace them with demo rows.</p>
        </div>
        <button className="rounded-lg border border-line px-3 py-2 text-sm font-semibold" type="button" onClick={() => setRefreshKey((key) => key + 1)}>
          Refresh
        </button>
      </div>
      <nav className="flex flex-wrap gap-2" aria-label={`${moduleCode} live resources`}>
        {visibleResources.map((resource) => (
          <button key={resource.title} type="button" className={`rounded-full border px-3 py-1.5 text-sm ${activeResource?.title === resource.title ? "border-teal bg-teal text-white" : "border-line text-ink"}`} onClick={() => { setActiveTitle(resource.title); setFilter(""); setQueryReady(false); }}>
            {resource.title}
          </button>
        ))}
      </nav>
      <label className="block max-w-md text-sm">
        {isEmergencyVisitList ? "Search emergency cases (visit, patient or complaint)" : "Search loaded records"}
        <input className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={filter} onChange={(event) => { setFilter(event.target.value); if (isEmergencyVisitList) setErPage(1); }} />
      </label>
      {isEmergencyVisitList && <div className="grid gap-3 sm:grid-cols-2">
        <label className="block text-sm">Case status
          <select className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={erStatus} onChange={(event) => { setErStatus(event.target.value); setErPage(1); }}>
            <option value="">All statuses</option><option value="active">Active cases</option><option value="registered">Registered</option><option value="triaged">Triaged</option><option value="in_treatment">In treatment</option><option value="under_observation">Under observation</option><option value="admitted_to_ipd">Admitted to IPD</option><option value="referred_out">Referred out</option><option value="discharged">Discharged</option><option value="lama">LAMA</option><option value="expired">Expired</option><option value="absconded">Absconded</option>
          </select>
        </label>
        <label className="block text-sm">Triage category
          <select className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={erTriage} onChange={(event) => { setErTriage(event.target.value); setErPage(1); }}>
            <option value="">All triage categories</option><option value="red">Red</option><option value="orange">Orange</option><option value="yellow">Yellow</option><option value="green">Green</option><option value="black">Black</option>
          </select>
        </label>
      </div>}
      {isEmergencyVisitList && selectedErVisit && <Card className="space-y-2 border-teal-300 bg-teal-50/40" aria-label="Emergency visit details">
        <div className="flex flex-wrap items-start justify-between gap-3"><div><h4 className="font-semibold">Emergency visit details</h4><p className="text-sm text-muted">Visit {String(selectedErVisit.visit_number ?? "")}</p></div><button type="button" className="rounded-lg border border-line px-3 py-2 text-sm" onClick={() => { setSelectedErVisitId(null); setSelectedErVisit(null); setErDetailError(""); }}>Close details</button></div>
        {erDetailLoading ? <p role="status" className="text-sm text-muted">Loading authorized visit details…</p> : null}
        {erDetailError ? <p role="alert" className="text-sm text-red-700">{erDetailError}</p> : null}
        {!erDetailLoading && !erDetailError ? <dl className="grid gap-2 text-sm sm:grid-cols-2"><div><dt className="text-muted">Patient</dt><dd>{String(selectedErVisit.patient_name ?? selectedErVisit.unknown_patient_descriptor ?? "Not supplied")}</dd></div><div><dt className="text-muted">Patient identifier</dt><dd>{String(selectedErVisit.patient_uhid ?? "Not assigned")}</dd></div><div><dt className="text-muted">Patient record ID</dt><dd className="break-all font-mono text-xs">{String(selectedErVisit.patient_id ?? "Not supplied")}</dd></div><div><dt className="text-muted">Case status / triage</dt><dd>{String(selectedErVisit.status ?? "—")} / {String(selectedErVisit.current_triage_category ?? "Not triaged")}</dd></div><div className="sm:col-span-2"><dt className="text-muted">Presenting complaint</dt><dd>{String(selectedErVisit.chief_complaint ?? "Not supplied")}</dd></div><div><dt className="text-muted">Assigned clinician</dt><dd>{String(selectedErVisit.attending_doctor_name ?? "Unassigned")}</dd></div></dl> : null}
      </Card>}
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
          <button className="rounded-lg bg-teal px-4 py-2 text-sm font-semibold text-white disabled:opacity-60" type="submit" disabled={creating}>{creating ? "Saving…" : "Submit to live API"}</button>
        </form>
      ) : createConfig ? (
        <p key={createConfig.endpoint} className="rounded-lg border border-line p-3 text-sm text-muted">{createConfig.title} requires the backend “{action}” permission for {createConfig.permissionResource}; no action is available for this account.</p>
      ) : null;
      })}
      {!loading && !error ? (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[680px] text-left text-sm">
            <thead><tr className="border-b border-line text-xs uppercase text-muted">{activeResource?.columns.map((column) => <th className="p-2" key={column.key}>{column.label}</th>)}{availableRowActions.length || isEmergencyVisitList ? <th className="p-2">Actions</th> : null}</tr></thead>
            <tbody>
              {filteredRecords.map((record, index) => (
                <tr className="border-b border-line/70" key={String(record.id ?? record.uuid ?? record.record_number ?? index)}>
                  {activeResource?.columns.map((column) => <td className="p-2 align-top" key={column.key}>{cellValue(record, column.key)}</td>)}
                  {availableRowActions.length || isEmergencyVisitList ? <td className="p-2 align-top"><div className="flex flex-wrap gap-2">{isEmergencyVisitList && <button type="button" className="rounded-lg border border-line px-2 py-1 text-xs font-semibold disabled:opacity-60" disabled={!record.id && !record.uuid} onClick={() => { const id = record.id ?? record.uuid; if (typeof id === "string") { setSelectedErVisit(record); setSelectedErVisitId(id); setErDetailError(""); } }}>View details</button>}{availableRowActions.filter((action) => !action.recordFlag || record[action.recordFlag] === true).map((action) => <button key={action.label} className="rounded-lg border border-line px-2 py-1 text-xs font-semibold disabled:opacity-60" type="button" disabled={!record.id && !record.uuid} onClick={() => { void beginRowAction(action, record); }}>{action.label}</button>)}</div></td> : null}
                </tr>
              ))}
              {!filteredRecords.length ? <tr><td className="p-4 text-muted" colSpan={(activeResource?.columns.length ?? 1) + (availableRowActions.length || isEmergencyVisitList ? 1 : 0)}>No live records match this view.</td></tr> : null}
            </tbody>
          </table>
        </div>
      ) : null}
      {isEmergencyVisitList && !error && <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3"><span className="text-sm text-muted">Page {erPage} of {erPages}</span><div className="flex gap-2"><button type="button" className="rounded-lg border border-line px-3 py-2 text-sm disabled:opacity-50" disabled={loading || erPage <= 1} onClick={() => setErPage((page) => Math.max(1, page - 1))}>Previous</button><button type="button" className="rounded-lg border border-line px-3 py-2 text-sm disabled:opacity-50" disabled={loading || erPage >= erPages} onClick={() => setErPage((page) => Math.min(erPages, page + 1))}>Next</button></div></div>}
    </Card>
  );
}
