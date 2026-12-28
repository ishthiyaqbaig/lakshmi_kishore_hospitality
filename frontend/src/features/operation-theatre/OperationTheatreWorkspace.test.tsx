import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { EffectivePermission } from "@/features/modules/moduleRegistry";
import * as apiClient from "@/lib/api/client";
import { OperationTheatreWorkspace } from "./OperationTheatreWorkspace";

const FULL_OT_PERMS: EffectivePermission[] = [
  { module_code: "FR-OT", resource_code: "room", action: "view", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "room", action: "configure", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "room", action: "update", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "surgery", action: "view", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "surgery", action: "create", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "surgery", action: "update", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "surgery", action: "cancel", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "consent", action: "approve", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "preop", action: "view", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "preop", action: "create", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "sterile_batch", action: "approve", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "checklist", action: "view", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "checklist", action: "update", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "anaesthesia", action: "view", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "anaesthesia", action: "create", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "operative_note", action: "view", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "operative_note", action: "create", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "consumable", action: "create", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "charge", action: "create", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "recovery", action: "view", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "recovery", action: "update", scope_type: "hospital" },
  { module_code: "FR-OT", resource_code: "recovery", action: "release", scope_type: "hospital" },
];

const SAMPLE_ROOMS = [
  {
    id: "room-1",
    hospital: "hosp-1",
    department: "dept-ot",
    department_code: "OT",
    department_name: "Operation Theatre",
    room_code: "OT-MAJ-01",
    name: "Major Laminar OT 1",
    room_type: "modular_laminar",
    floor_label: "1F",
    sterile_zone_certified: true,
    status: "cleaning_required",
    status_reason: "Post-op cleanup",
    last_cleaned_at: null,
    last_cleaned_by: null,
    is_active: true,
    version: 1,
    created_at: "2026-12-14T08:00:00Z",
    updated_at: "2026-12-14T08:00:00Z",
  },
];

const SAMPLE_SURGERY = {
  id: "surg-1",
  surgery_number: "OT-2026-000101",
  hospital: "hosp-1",
  patient: "pat-1",
  patient_uhid: "NC-00101",
  patient_name: "Ananya Rao",
  admission: "adm-1",
  encounter: "enc-1",
  inpatient_order: null,
  department: "dept-ot",
  department_code: "OT",
  ot_room: "room-1",
  ot_room_code: "OT-MAJ-01",
  ot_room_name: "Major Laminar OT 1",
  primary_surgeon: "doc-1",
  primary_surgeon_name: "Dr. Meera Krishnan",
  anaesthetist: "doc-2",
  anaesthetist_name: "Dr. Vivek Kulkarni",
  service: null,
  procedure_name: "Laparoscopic Appendectomy",
  procedure_code: "APP-01",
  urgency: "elective",
  laterality: "not_applicable",
  preop_diagnosis: "Acute Appendicitis",
  scheduled_start_at: "2026-12-17T09:00:00Z",
  scheduled_end_at: "2026-12-17T11:00:00Z",
  actual_start_at: null,
  actual_end_at: null,
  status: "recovery",
  consent_verified: true,
  preop_assessment_completed: true,
  who_checklist_completed: true,
  cssd_sterile_verified: true,
  cancellation_reason: "",
  version: 2,
  created_at: "2026-12-17T08:00:00Z",
  updated_at: "2026-12-17T09:00:00Z",
};

const SAMPLE_DETAIL = {
  ...SAMPLE_SURGERY,
  verified_consent: "consent-1",
  consent_verified_at: "2026-12-17T08:30:00Z",
  notes: "Fast-track theatre case",
  team_members: [
    {
      id: "tm-1",
      role_in_ot: "scrub_nurse",
      doctor_profile: null,
      user: "user-nurse",
      username: "ot.nurse",
      is_active: true,
      notes: "Lead scrub",
      created_at: "2026-12-17T08:00:00Z",
    },
  ],
  preop_assessment: null,
  safety_checklist: null,
  sterile_validations: [
    {
      id: "sv-1",
      validation_number: "OTCSS-001",
      surgery: "surg-1",
      batch_number: "CSSD-09",
      instrument_pack_code: "GEN-SET",
      validation_status: "verified",
      contract_source: "cssd.contract",
      sterilized_at: "2026-12-17T06:00:00Z",
      expires_at: "2026-12-24T06:00:00Z",
      validation_details: {},
      validated_by: "user-nurse",
      validated_by_username: "ot.nurse",
      validated_at: "2026-12-17T08:35:00Z",
    },
  ],
  anaesthesia_record: null,
  operative_note: null,
  consumable_usages: [],
  postop_recovery: null,
  billing_traces: [],
};

describe("OperationTheatreWorkspace", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("loads surgery detail and dedicated pre-op, checklist, anaesthesia, operative-note and recovery GET viewers", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path.startsWith("/ot/surgeries/?")) {
        return {
          data: [SAMPLE_SURGERY],
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: { page: 1, page_size: 20, total_count: 1, total_pages: 1, has_next: false, has_previous: false } },
          links: null,
        } as never;
      }
      if (path.startsWith("/ot/rooms/?")) {
        return {
          data: SAMPLE_ROOMS,
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: { page: 1, page_size: 100, total_count: 1, total_pages: 1, has_next: false, has_previous: false } },
          links: null,
        } as never;
      }
      if (path === "/ot/surgeries/surg-1/") {
        return { data: SAMPLE_DETAIL, meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
      }
      if (path === "/ot/surgeries/surg-1/preop-assessment/") {
        return {
          data: {
            id: "pre-1",
            assessment_number: "OTPRE-0001",
            surgery: "surg-1",
            patient: "pat-1",
            asa_class: "asa_ii",
            is_emergency_asa: false,
            npo_status_confirmed: true,
            npo_hours: 8,
            airway_assessment: "Mallampati I",
            allergy_review_confirmed: true,
            active_allergy_snapshot: [{ substance: "Penicillin", severity: "high", reaction: "Anaphylaxis" }],
            baseline_vitals: { bp: "120/80" },
            fitness_status: "fit",
            clinical_notes: "Cleared for surgery",
            assessed_by: "doc-1",
            assessed_by_username: "dr.meera",
            assessed_at: "2026-12-17T08:15:00Z",
          },
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null },
          links: null,
        } as never;
      }
      if (path === "/ot/surgeries/surg-1/checklist/") {
        return {
          data: {
            id: "chk-1",
            surgery: "surg-1",
            sign_in_completed: true,
            sign_in_identity_site_confirmed: true,
            sign_in_consent_confirmed: true,
            sign_in_allergy_airway_checked: true,
            sign_in_anaesthesia_safety_checked: true,
            sign_in_by: "n1",
            sign_in_at: "2026-12-17T08:50:00Z",
            time_out_completed: true,
            time_out_team_introduced: true,
            time_out_procedure_site_confirmed: true,
            time_out_antibiotic_prophylaxis_confirmed: true,
            time_out_critical_events_reviewed: true,
            time_out_sterile_batch_verified: "sv-1",
            time_out_by: "n1",
            time_out_at: "2026-12-17T08:55:00Z",
            sign_out_completed: false,
            sign_out_procedure_recorded: false,
            sign_out_counts_reconciled: false,
            sign_out_specimens_labelled: false,
            sign_out_equipment_issues_notes: "",
            sign_out_by: null,
            sign_out_at: null,
            notes: "",
          },
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null },
          links: null,
        } as never;
      }
      if (path === "/ot/surgeries/surg-1/anaesthesia/") {
        return {
          data: {
            id: "an-1",
            record_number: "OTAN-0001",
            surgery: "surg-1",
            anaesthetist: "doc-2",
            anaesthetist_username: "dr.vivek",
            anaesthesia_type: "general",
            induction_at: null,
            emergence_at: null,
            airway_device: "ETT 7.0",
            monitoring_summary: "SpO2 99%, ETCO2 35",
            medications_administered: [],
            iv_fluids_ml: 900,
            estimated_blood_loss_ml: 45,
            complications: "",
            recorded_by: "doc-2",
            created_at: "2026-12-17T09:10:00Z",
          },
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null },
          links: null,
        } as never;
      }
      if (path === "/ot/surgeries/surg-1/operative-note/") {
        return {
          data: {
            id: "op-1",
            note_number: "OTOP-0001",
            surgery: "surg-1",
            surgeon: "doc-1",
            preop_diagnosis: "Acute Appendicitis",
            postop_diagnosis: "Suppurative Appendicitis",
            procedure_performed: "Three-port laparoscopic appendectomy",
            operative_findings: "Intact base",
            implants_used: "",
            specimens_collected: "Appendix",
            blood_loss_ml: 45,
            complications: "",
            postop_orders: "IV Paracetamol",
            emr_clinical_note: "emr-note-1",
            ipd_progress_note: "ipd-note-1",
            is_finalized: true,
            authored_by: "doc-1",
            authored_by_username: "dr.meera",
            recorded_at: "2026-12-17T10:30:00Z",
          },
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null },
          links: null,
        } as never;
      }
      if (path === "/ot/surgeries/surg-1/recovery/") {
        return {
          data: {
            id: "rec-1",
            recovery_number: "OTREC-0001",
            surgery: "surg-1",
            admitted_to_pacu_at: "2026-12-17T10:35:00Z",
            aldrete_score: 9,
            pain_score: 2,
            vital_signs_snapshot: { spo2: 99 },
            bleeding_checked: true,
            nausea_vomiting_controlled: true,
            recovery_notes: "Warm and stable",
            disposition: "",
            discharged_from_pacu_at: null,
            discharged_by: null,
            recorded_by: "n1",
          },
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null },
          links: null,
        } as never;
      }
      return { data: [], meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
    });

    render(<OperationTheatreWorkspace effectivePermissions={FULL_OT_PERMS} roleCode="R-01" />);
    await screen.findByText("OT-2026-000101");
    fireEvent.click(screen.getByRole("button", { name: "Open clinical detail" }));

    // Overview viewer
    await screen.findByText(/Dr\. Vivek Kulkarni/);
    expect(screen.getByText(/ot\.nurse/)).toBeInTheDocument();

    // Consent, Pre-op & WHO Gates viewer
    fireEvent.click(screen.getByRole("button", { name: "Consent, Pre-Op & WHO Gates" }));
    await screen.findByText(/OTPRE-0001/);
    expect(screen.getByText(/Penicillin \(high\) — Anaphylaxis/)).toBeInTheDocument();
    expect(screen.getByText(/Sign-In: Complete/)).toBeInTheDocument();
    expect(screen.getByText(/Time-Out: Complete/)).toBeInTheDocument();

    // Intra-Op & Notes viewer
    fireEvent.click(screen.getByRole("button", { name: "Intra-Op, Notes & Billing" }));
    await screen.findByText(/OTAN-0001/);
    expect(screen.getByText(/ETT 7\.0/)).toBeInTheDocument();
    expect(screen.getByText(/OTOP-0001/)).toBeInTheDocument();
    expect(screen.getByText(/Suppurative Appendicitis/)).toBeInTheDocument();

    // PACU Recovery viewer
    fireEvent.click(screen.getByRole("button", { name: "PACU Recovery" }));
    await screen.findByText(/OTREC-0001/);
    expect(screen.getByText(/Warm and stable/)).toBeInTheDocument();
    expect(screen.getByText(/424 ICU_HANDOFF_DEFERRED/)).toBeInTheDocument();
  });

  it("supports server pagination, OT room create/edit guards, and utilization reporting", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path, init) => {
      if (path.startsWith("/ot/surgeries/?") && path.includes("page=2")) {
        return {
          data: [{ ...SAMPLE_SURGERY, id: "surg-2", surgery_number: "OT-2026-000202" }],
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: { page: 2, page_size: 20, total_count: 21, total_pages: 2, has_next: false, has_previous: true } },
          links: null,
        } as never;
      }
      if (path.startsWith("/ot/surgeries/?")) {
        return {
          data: [SAMPLE_SURGERY],
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: { page: 1, page_size: 20, total_count: 21, total_pages: 2, has_next: true, has_previous: false } },
          links: null,
        } as never;
      }
      if (path.startsWith("/ot/rooms/?")) {
        return {
          data: SAMPLE_ROOMS,
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: { page: 1, page_size: 20, total_count: 1, total_pages: 1, has_next: false, has_previous: false } },
          links: null,
        } as never;
      }
      if (path === "/ot/rooms/" && init?.method === "POST") {
        return {
          data: { ...SAMPLE_ROOMS[0], id: "room-2", room_code: "OT-NEW-02", name: "Minor OT 2", status: "available" },
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null },
          links: null,
        } as never;
      }
      if (path.startsWith("/ot/utilization/")) {
        return {
          data: {
            filters: { date_from: "2026-12-01", date_to: "2026-12-17", ot_room_id: null, department_id: null },
            summary: {
              total_rooms: 1,
              total_surgeries: 4,
              scheduled_count: 1,
              preop_ready_count: 0,
              in_theatre_count: 0,
              recovery_count: 0,
              completed_count: 2,
              postponed_count: 0,
              cancelled_count: 1,
              elective_count: 3,
              urgent_count: 1,
              emergency_count: 0,
              total_scheduled_minutes: 360,
              total_actual_theatre_minutes: 270,
              utilization_rate_percent: 75,
            },
            rooms: [
              {
                ot_room_id: "room-1",
                room_code: "OT-MAJ-01",
                name: "Major Laminar OT 1",
                room_type: "modular_laminar",
                current_status: "cleaning_required",
                is_active: true,
                total_surgeries: 4,
                scheduled_count: 1,
                preop_ready_count: 0,
                in_theatre_count: 0,
                recovery_count: 0,
                completed_count: 2,
                postponed_count: 0,
                cancelled_count: 1,
                scheduled_minutes: 360,
                actual_theatre_minutes: 270,
                utilization_rate_percent: 75,
              },
            ],
            metrics_basis: {
              scheduled_minutes: "Sum of scheduled durations for non-cancelled surgeries.",
              actual_theatre_minutes: "Sum of actual durations where both timestamps exist.",
              utilization_rate_percent: "actual / scheduled * 100",
              room_status_history_note: "No historical room transition ledger.",
            },
          },
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null },
          links: null,
        } as never;
      }
      return { data: [], meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
    });

    render(<OperationTheatreWorkspace effectivePermissions={FULL_OT_PERMS} roleCode="R-01" />);
    await screen.findByText("Page 1 of 2 (21 surgeries)");
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByText("OT-2026-000202");

    // Rooms tab: create room
    fireEvent.click(screen.getByRole("button", { name: "Theatre Rooms" }));
    await screen.findByText("OT-MAJ-01");
    fireEvent.click(screen.getByRole("button", { name: "Add OT room" }));
    fireEvent.change(screen.getByLabelText("Room code *"), { target: { value: "OT-NEW-02" } });
    fireEvent.change(screen.getByLabelText("Room name *"), { target: { value: "Minor OT 2" } });
    fireEvent.click(screen.getByRole("button", { name: "Create OT room" }));
    await screen.findByText("OT room OT-NEW-02 created.");
    expect(apiRequest).toHaveBeenCalledWith(
      "/ot/rooms/",
      expect.objectContaining({ method: "POST" }),
    );

    // Edit dirty room guard: uncertified / cleaning_required cannot become available via edit
    fireEvent.click(screen.getByRole("button", { name: "Edit room" }));
    expect(
      screen.getByRole("option", { name: "Available (requires certification & clean state)" }),
    ).toBeDisabled();

    // Utilization tab
    fireEvent.click(screen.getByRole("button", { name: "Utilization Report" }));
    const pctMatches = await screen.findAllByText("75%");
    expect(pctMatches.length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/No historical room transition ledger/)).toBeInTheDocument();
  });

  it("debounces availability checks and preserves boolean availability and error states", async () => {
    const apiRequest = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path.startsWith("/ot/surgeries/?") || path.startsWith("/ot/rooms/?")) {
        return { data: path.includes("rooms") ? SAMPLE_ROOMS : [], meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
      }
      if (path.startsWith("/ot/availability/")) {
        return {
          data: {
            start_at: "2026-12-18T10:00:00",
            end_at: "2026-12-18T12:00:00",
            room_available: false,
            room_conflicts: [
              {
                surgery_id: "c1",
                surgery_number: "OT-CONFLICT-1",
                scheduled_start_at: "2026-12-18T10:30:00Z",
                scheduled_end_at: "2026-12-18T11:30:00Z",
                status: "scheduled",
              },
            ],
            surgeon_available: true,
            surgeon_conflicts: [],
            opd_schedules: [],
          },
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null },
          links: null,
        } as never;
      }
      return { data: [], meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
    });

    render(<OperationTheatreWorkspace effectivePermissions={FULL_OT_PERMS} roleCode="R-01" />);
    await screen.findByText(/No matching OT surgeries/);
    fireEvent.click(screen.getByRole("button", { name: "Availability Check" }));

    vi.useFakeTimers();
    fireEvent.change(screen.getByLabelText("Availability start time"), {
      target: { value: "2026-12-18T10:00" },
    });
    fireEvent.change(screen.getByLabelText("Availability end time"), {
      target: { value: "2026-12-18T12:00" },
    });
    // Must not call API before submit
    expect(apiRequest.mock.calls.filter(([p]) => p.startsWith("/ot/availability/"))).toHaveLength(0);

    fireEvent.click(screen.getByRole("button", { name: "Check availability" }));
    await act(async () => {
      await Promise.resolve();
    });
    expect(apiRequest.mock.calls.filter(([p]) => p.startsWith("/ot/availability/"))).toHaveLength(1);

    // Rapid filter changes after initial search are debounced into 1 call after 350ms
    fireEvent.change(screen.getByLabelText("Availability OT room"), {
      target: { value: "room-1" },
    });
    fireEvent.change(screen.getByLabelText("Availability end time"), {
      target: { value: "2026-12-18T12:30" },
    });
    expect(apiRequest.mock.calls.filter(([p]) => p.startsWith("/ot/availability/"))).toHaveLength(1);
    await act(async () => {
      vi.advanceTimersByTime(400);
      await Promise.resolve();
    });
    expect(apiRequest.mock.calls.filter(([p]) => p.startsWith("/ot/availability/"))).toHaveLength(2);
    vi.useRealTimers();
    expect(await screen.findByText("Room Conflict")).toBeInTheDocument();
    expect(screen.getByText("Clinician Available")).toBeInTheDocument();
  });

  it("reuses the exact same Idempotency-Key when retrying a failed surgery schedule and rotates after edit", async () => {
    let failNext = true;
    const keys: string[] = [];
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path, init) => {
      if (path.startsWith("/ot/rooms/?")) {
        return { data: SAMPLE_ROOMS, meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
      }
      if (path.startsWith("/ot/surgeries/?")) {
        return { data: [], meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
      }
      if (path === "/ot/surgeries/" && init?.method === "POST") {
        const key = new Headers(init.headers).get("Idempotency-Key") ?? "";
        keys.push(key);
        if (failNext) {
          failNext = false;
          throw { error: { code: "OT_ROOM_TIME_CONFLICT", message: "Transient conflict", details: null, request_id: null, retryable: true, field_errors: null } };
        }
        return { data: SAMPLE_DETAIL, meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
      }
      return { data: [], meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
    });

    render(<OperationTheatreWorkspace effectivePermissions={FULL_OT_PERMS} roleCode="R-01" />);
    await screen.findByText(/No matching OT surgeries/);
    fireEvent.click(screen.getByRole("button", { name: "Schedule surgery" }));
    fireEvent.change(screen.getByLabelText("Schedule patient UUID"), { target: { value: "pat-1" } });
    fireEvent.change(screen.getByLabelText("Schedule OT room selector"), { target: { value: "room-1" } });
    fireEvent.change(screen.getByLabelText("Schedule primary surgeon UUID"), { target: { value: "doc-1" } });
    fireEvent.change(screen.getByLabelText("Procedure name *"), { target: { value: "Hernia Repair" } });
    fireEvent.change(screen.getByLabelText("Pre-operative diagnosis *"), { target: { value: "Inguinal Hernia" } });
    fireEvent.change(screen.getByLabelText("Scheduled start *"), { target: { value: "2026-12-18T10:00" } });
    fireEvent.change(screen.getByLabelText("Scheduled end *"), { target: { value: "2026-12-18T12:00" } });

    // 1st attempt fails
    fireEvent.click(screen.getByRole("button", { name: "Confirm surgery schedule" }));
    await screen.findByText("Transient conflict");

    // 2nd attempt (exact retry) reuses SAME Idempotency-Key
    fireEvent.click(screen.getByRole("button", { name: "Confirm surgery schedule" }));
    await screen.findByText(/Surgery OT-2026-000101 scheduled/);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBeTruthy();
    expect(keys[1]).toBe(keys[0]);

    // Opening form for a genuinely new booking gets a NEW key
    fireEvent.click(screen.getByRole("button", { name: "Schedule surgery" }));
    fireEvent.change(screen.getByLabelText("Procedure name *"), { target: { value: "Cholecystectomy" } });
    fireEvent.change(screen.getByLabelText("Pre-operative diagnosis *"), { target: { value: "Gallstones" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm surgery schedule" }));
    await waitFor(() => expect(keys).toHaveLength(3));
    expect(keys[2]).not.toBe(keys[0]);
  });

  it("displays API error envelope cleanly on server failure and rejects malformed responses", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path.startsWith("/ot/surgeries/?")) {
        throw {
          error: {
            code: "PERMISSION_DENIED",
            message: "Required FR-OT permission is not granted.",
            details: null,
            request_id: null,
            retryable: false,
            field_errors: null,
          },
        };
      }
      if (path.startsWith("/ot/rooms/?")) {
        return { data: "malformed-string" } as never;
      }
      return { data: [], meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
    });

    render(<OperationTheatreWorkspace effectivePermissions={FULL_OT_PERMS} roleCode="R-01" />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Required FR-OT permission is not granted.",
    );

    fireEvent.click(screen.getByRole("button", { name: "Theatre Rooms" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Unexpected list format returned for OT rooms.",
    );
  });

  it("surfaces external selector permission errors clearly alongside UUID fallback inputs", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (
        path.startsWith("/patients/") ||
        path.startsWith("/ipd/admissions/") ||
        path.startsWith("/appointments/doctors/")
      ) {
        throw {
          error: {
            code: "PERMISSION_DENIED",
            message: "Workspace 'operation-theatre' is not permitted for this directory endpoint.",
            details: null,
            request_id: null,
            retryable: false,
            field_errors: null,
          },
        };
      }
      if (path.startsWith("/ot/rooms/?")) {
        return { data: SAMPLE_ROOMS, meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
      }
      if (path.startsWith("/ot/surgeries/?")) {
        return { data: [SAMPLE_SURGERY], meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
      }
      return { data: [], meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
    });

    render(<OperationTheatreWorkspace effectivePermissions={FULL_OT_PERMS} roleCode="R-04" />);
    await screen.findByText("OT-2026-000101");

    fireEvent.click(screen.getByRole("button", { name: "Schedule surgery" }));
    expect(
      await screen.findByText(/Patient lookup \(`\/patients\/`\): Workspace 'operation-theatre' is not permitted/),
    ).toBeInTheDocument();
    expect(screen.getByText(/Admission lookup \(`\/ipd\/admissions\/`\): Workspace 'operation-theatre'/)).toBeInTheDocument();
    expect(screen.getByText(/Doctor lookup \(`\/appointments\/doctors\/`\): Workspace 'operation-theatre'/)).toBeInTheDocument();
    expect(screen.getByLabelText("Schedule patient UUID")).toBeInTheDocument();
    expect(screen.getByLabelText("Schedule primary surgeon UUID")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Availability Check" }));
    expect(
      await screen.findByText(/Clinician directory lookup restricted\/unavailable/),
    ).toBeInTheDocument();
  });

  it("renders OT room status history pagination and verified room-history utilization metrics", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path.startsWith("/ot/surgeries/?")) {
        return { data: [SAMPLE_SURGERY], meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
      }
      if (path.startsWith("/ot/rooms/?")) {
        return { data: SAMPLE_ROOMS, meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
      }
      if (path.startsWith("/ot/rooms/room-1/history/") && path.includes("page=2")) {
        return {
          data: [
            {
              id: "hist-2",
              ot_room: "room-1",
              ot_room_code: "OT-MAJ-01",
              ot_room_name: "Major Laminar OT 1",
              hospital: "hosp-1",
              previous_status: null,
              new_status: "available",
              surgery: null,
              surgery_number: null,
              reason: "Initial OT room registration",
              source_action: "room_created",
              idempotency_key: null,
              changed_by: "u-1",
              changed_by_username: "admin",
              changed_by_name: "Admin User",
              recorded_at: "2026-12-17T06:00:00Z",
              created_at: "2026-12-17T06:00:00Z",
            },
          ],
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: { page: 2, page_size: 10, count: 2, total_pages: 2, next: null, previous: "/api/v1/ot/rooms/room-1/history/?page=1" } },
          links: null,
        } as never;
      }
      if (path.startsWith("/ot/rooms/room-1/history/")) {
        return {
          data: [
            {
              id: "hist-1",
              ot_room: "room-1",
              ot_room_code: "OT-MAJ-01",
              ot_room_name: "Major Laminar OT 1",
              hospital: "hosp-1",
              previous_status: "available",
              new_status: "in_use",
              surgery: "surg-1",
              surgery_number: "OT-2026-000101",
              reason: "Surgery OT-2026-000101 started",
              source_action: "surgery_started",
              idempotency_key: null,
              changed_by: "u-2",
              changed_by_username: "dr.meera",
              changed_by_name: "Dr. Meera",
              recorded_at: "2026-12-17T09:00:00Z",
              created_at: "2026-12-17T09:00:00Z",
            },
          ],
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: { page: 1, page_size: 10, count: 2, total_pages: 2, next: "/api/v1/ot/rooms/room-1/history/?page=2", previous: null } },
          links: null,
        } as never;
      }
      if (path.startsWith("/ot/utilization/")) {
        return {
          data: {
            filters: { date_from: null, date_to: null, ot_room_id: null, department_id: null },
            summary: {
              total_rooms: 1,
              total_surgeries: 2,
              scheduled_count: 0,
              preop_ready_count: 0,
              in_theatre_count: 0,
              recovery_count: 0,
              completed_count: 2,
              postponed_count: 0,
              cancelled_count: 0,
              elective_count: 2,
              urgent_count: 0,
              emergency_count: 0,
              total_scheduled_minutes: 180,
              total_actual_theatre_minutes: 120,
              utilization_rate_percent: 66.67,
              total_verified_available_minutes: 360,
              total_verified_occupied_minutes: 120,
              total_verified_cleaning_minutes: 30,
              total_verified_out_of_service_minutes: 0,
              total_unrecorded_minutes: 90,
              history_coverage_status: "partial",
              history_utilization_rate_percent: 25,
            },
            rooms: [
              {
                ot_room_id: "room-1",
                room_code: "OT-MAJ-01",
                name: "Major Laminar OT 1",
                room_type: "modular_laminar",
                current_status: "available",
                is_active: true,
                total_surgeries: 2,
                scheduled_count: 0,
                preop_ready_count: 0,
                in_theatre_count: 0,
                recovery_count: 0,
                completed_count: 2,
                postponed_count: 0,
                cancelled_count: 0,
                scheduled_minutes: 180,
                actual_theatre_minutes: 120,
                utilization_rate_percent: 66.67,
                verified_available_minutes: 360,
                verified_occupied_minutes: 120,
                verified_cleaning_minutes: 30,
                verified_out_of_service_minutes: 0,
                unrecorded_minutes: 90,
                history_coverage_status: "partial",
                history_utilization_rate_percent: 25,
              },
            ],
            metrics_basis: {
              scheduled_minutes: "Sum of scheduled duration.",
              actual_theatre_minutes: "Sum of recorded intraoperative duration.",
              utilization_rate_percent: "actual / scheduled * 100",
              room_status_history_note: "Derived strictly from OtRoomStatusHistory without fabricating pre-history intervals.",
            },
          },
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null },
          links: null,
        } as never;
      }
      return { data: [], meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
    });

    render(<OperationTheatreWorkspace effectivePermissions={FULL_OT_PERMS} roleCode="R-01" />);
    fireEvent.click(screen.getByRole("button", { name: "Theatre Rooms" }));
    await screen.findByText("OT-MAJ-01");

    fireEvent.click(screen.getByRole("button", { name: "View history" }));
    await screen.findByText("surgery_started");
    expect(screen.getByText(/History page 1 of 2/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Next history" }));
    await screen.findByText("room_created");

    fireEvent.click(screen.getByRole("button", { name: "Utilization Report" }));
    await screen.findByText("Verified Occupied Mins");
    expect(screen.getByText("25%")).toBeInTheDocument();
    expect(screen.getAllByText("partial").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/120 \/ 360/)).toBeInTheDocument();
  });

  it("switches cleanly between OT Dashboard, Surgery Worklist, and OT Checklists without fabricating checklists", async () => {
    const apiSpy = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path, init) => {
      if (path.startsWith("/ot/surgeries/?")) {
        return {
          data: [{ ...SAMPLE_SURGERY, status: "preop_ready", who_checklist_completed: false }],
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: { page: 1, page_size: 20, total_count: 1, total_pages: 1, has_next: false, has_previous: false } },
          links: null,
        } as never;
      }
      if (path.startsWith("/ot/rooms/?")) {
        return { data: SAMPLE_ROOMS, meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
      }
      if (path === "/ot/surgeries/surg-1/") {
        return { data: SAMPLE_DETAIL, meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
      }
      if (path === "/ot/surgeries/surg-1/checklist/" && init?.method === "POST") {
        return {
          data: {
            id: "chk-1",
            surgery: "surg-1",
            sign_in_completed: true,
            sign_in_identity_site_confirmed: true,
            sign_in_consent_confirmed: true,
            sign_in_allergy_airway_checked: true,
            sign_in_anaesthesia_safety_checked: true,
            sign_in_by: "n1",
            sign_in_at: "2026-12-17T08:50:00Z",
            time_out_completed: false,
            time_out_team_introduced: false,
            time_out_procedure_site_confirmed: false,
            time_out_antibiotic_prophylaxis_confirmed: false,
            time_out_critical_events_reviewed: false,
            time_out_sterile_batch_verified: null,
            time_out_by: null,
            time_out_at: null,
            sign_out_completed: false,
            sign_out_procedure_recorded: false,
            sign_out_counts_reconciled: false,
            sign_out_specimens_labelled: false,
            sign_out_equipment_issues_notes: "",
            sign_out_by: null,
            sign_out_at: null,
            notes: "Verified sign-in",
          },
          meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null },
          links: null,
        } as never;
      }
      if (path === "/ot/surgeries/surg-1/checklist/") {
        return { data: null, meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
      }
      return { data: [], meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null }, links: null } as never;
    });

    const { rerender } = render(
      <OperationTheatreWorkspace
        effectivePermissions={FULL_OT_PERMS}
        roleCode="R-04"
        activeTab="Overview"
      />,
    );

    expect(await screen.findByText("Operation Theatre Dashboard")).toBeInTheDocument();
    expect(screen.queryByText("Surgical Case Schedule")).toBeNull();
    expect(screen.getByText("0 / 1")).toBeInTheDocument();
    expect(screen.getByText("1 cleaning required")).toBeInTheDocument();
    expect(await screen.findByText("WHO Checklist Pending")).toBeInTheDocument();

    rerender(
      <OperationTheatreWorkspace
        effectivePermissions={FULL_OT_PERMS}
        roleCode="R-04"
        activeTab="Schedule"
      />,
    );
    expect(await screen.findByText("Surgical Case Schedule")).toBeInTheDocument();
    expect(screen.queryByText("Operation Theatre Dashboard")).toBeNull();

    rerender(
      <OperationTheatreWorkspace
        effectivePermissions={FULL_OT_PERMS}
        roleCode="R-04"
        activeTab="Checklists"
      />,
    );
    expect(await screen.findByText("WHO Surgical Safety Checklists")).toBeInTheDocument();
    expect(screen.queryByText("Surgical Case Schedule")).toBeNull();
    expect(await screen.findByText("Phase 1 · Sign-In")).toBeInTheDocument();
    expect(screen.getAllByText("Pending").length).toBeGreaterThanOrEqual(3);

    // Must never auto-POST checklist on load
    expect(
      apiSpy.mock.calls.filter(([p, o]) => p.includes("/checklist/") && o?.method === "POST"),
    ).toHaveLength(0);

    // Authorized update submits explicit phase payload
    fireEvent.click(screen.getByLabelText(/Identity & surgical site confirmed/));
    fireEvent.click(screen.getByRole("button", { name: "Save checklist phase" }));
    await screen.findByText("WHO checklist phase 'sign_in' saved.");
    expect(apiSpy).toHaveBeenCalledWith(
      "/ot/surgeries/surg-1/checklist/",
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("enforces checklist permission boundaries and shows empty state when no surgeries exist", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockResolvedValue({
      data: [],
      meta: { request_id: null, timestamp: "2026-12-17T00:00:00Z", pagination: null },
      links: null,
    } as never);

    const readOnlyPerms = FULL_OT_PERMS.filter((p) => p.resource_code !== "checklist");
    const { rerender } = render(
      <OperationTheatreWorkspace
        effectivePermissions={readOnlyPerms}
        roleCode="R-04"
        activeTab="Checklists"
      />,
    );
    expect(await screen.findByText("WHO safety checklists restricted")).toBeInTheDocument();

    rerender(
      <OperationTheatreWorkspace
        effectivePermissions={FULL_OT_PERMS}
        roleCode="R-04"
        activeTab="Checklists"
      />,
    );
    expect(await screen.findByText("No surgical cases available for checklists")).toBeInTheDocument();
  });
});
