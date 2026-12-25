import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as emrApi from "@/features/emr/api";
import * as nursingApi from "@/features/nursing/api";
import type { NursingAssessment } from "@/features/nursing/types";
import * as opdApi from "./api";
import { DoctorWorkspace } from "./DoctorWorkspace";
import type { OpdEncounterItem } from "./types";

const sampleDraftEncounter: OpdEncounterItem = {
  id: "enc-1",
  encounter_number: "ENC-2026-000101",
  patient_id: "pat-1",
  uhid: "NC-2026-001001",
  patient_name: "Kiran Rao",
  appointment_id: null,
  appointment_status: null,
  appointment_start_at: null,
  origin_queue_token_id: "tok-1",
  doctor_id: "doc-1",
  doctor_name: "Dr. Arjun Sharma",
  department_id: "dept-opd",
  department_code: "OPD-GEN",
  department_name: "General Medicine",
  consultation_service_code: "CONS-OPD-GEN",
  consultation_service_name: "General Medicine OPD Consultation",
  consultation_service_snapshot_status: "captured",
  consultation_service_snapshot_at: "2026-12-06T03:00:00Z",
  visit_type: "new",
  status: "draft",
  reason: "Walk-in fever check",
  follow_up: "",
  queue_token_id: "tok-1",
  queue_token_number: "Q-OPD-GEN-001",
  queue_token_status: "waiting",
  started_at: null,
  completed_at: null,
  created_by_id: "u-rec",
  created_at: "2026-12-06T03:00:00Z",
  updated_at: "2026-12-06T03:00:00Z",
};

const sampleSecondEncounter: OpdEncounterItem = {
  ...sampleDraftEncounter,
  id: "enc-2",
  encounter_number: "ENC-2026-000102",
  patient_id: "pat-2",
  uhid: "NC-2026-001002",
  patient_name: "Meena Devi",
  reason: "Routine BP review",
};

const sampleCompletedAssessment: NursingAssessment = {
  id: "nur-1",
  assessment_number: "NUR-2026-000101",
  encounter_id: "enc-1",
  encounter_number: "ENC-2026-000101",
  encounter_status: "draft",
  patient_id: "pat-1",
  patient_uhid: "NC-2026-001001",
  patient_name: "Kiran Rao",
  patient_date_of_birth: null,
  patient_approximate_age: 34,
  patient_sex: "male",
  department_id: "dept-opd",
  department_code: "OPD-GEN",
  department_name: "General Medicine",
  assigned_doctor_id: "doc-1",
  assigned_doctor_name: "Dr. Arjun Sharma",
  recorded_by_id: "u-nur",
  recorded_by_name: "Nurse Kavya Nair",
  completed_by_id: "u-nur",
  completed_by_name: "Nurse Kavya Nair",
  assessment_type: "outpatient_vitals",
  status: "completed",
  temperature_c: "38.20",
  pulse_bpm: 96,
  respiratory_rate: 20,
  systolic_bp_mmhg: 132,
  diastolic_bp_mmhg: 84,
  spo2_percent: "97.50",
  weight_kg: "68.50",
  height_cm: null,
  pain_score: null,
  observations: "Mild febrile distress, hydrated.",
  escalation_flag: true,
  escalation_note: "Elevated temperature; prioritize consultation.",
  handoff_confirmed: true,
  handoff_note: "Vitals verified at OPD desk.",
  recorded_at: "2026-12-06T03:02:00Z",
  completed_at: "2026-12-06T03:05:00Z",
  version: 2,
  created_at: "2026-12-06T03:02:00Z",
  updated_at: "2026-12-06T03:05:00Z",
};

class MockDoctorWebSocket {
  static instances: MockDoctorWebSocket[] = [];
  url: string;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  close = vi.fn();

  constructor(url: string) {
    this.url = url;
    MockDoctorWebSocket.instances.push(this);
  }
}

describe("DoctorWorkspace (FR-OPD)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    MockDoctorWebSocket.instances = [];
    vi.stubGlobal("WebSocket", MockDoctorWebSocket as unknown as typeof WebSocket);
    vi.spyOn(opdApi, "listOpdWorklistApi").mockResolvedValue({
      items: [sampleDraftEncounter],
      totalCount: 1,
    });
    vi.spyOn(opdApi, "listOpdEncountersApi").mockResolvedValue({
      items: [sampleDraftEncounter],
      totalCount: 1,
    });
    vi.spyOn(opdApi, "getOpdEncounterDetailApi").mockResolvedValue({
      data: sampleDraftEncounter,
      meta: { request_id: "1", timestamp: "", pagination: null },
      links: null,
    });
    vi.spyOn(emrApi, "listPatientEncounterHistoryApi").mockResolvedValue({
      patient_id: "pat-1",
      encounters: [sampleDraftEncounter],
      totalCount: 1,
    });
    vi.spyOn(emrApi, "getEmrPatientTimelineApi").mockResolvedValue({
      totalCount: 1,
      page: 1,
      totalPages: 1,
      timeline: {
        patient_id: "pat-1",
        uhid: "NC-2026-001001",
        patient_name: "Kiran Rao",
        identity_status: "active",
        has_active_allergies: false,
        allergies: [],
        encounters: [
          {
            ...sampleDraftEncounter,
            diagnoses: [],
            clinical_notes: [],
          },
        ],
        nursing_integration: {
          integration_status: "pending_integration",
          dependency: "PR #19 pending.",
          items: [],
        },
        prescription_integration: {
          integration_status: "pending_integration",
          dependency: "PR #20 pending branch sync.",
          items: [],
        },
      },
    });
    vi.spyOn(emrApi, "listPatientAllergiesApi").mockResolvedValue({
      items: [],
      totalCount: 0,
    });
    vi.spyOn(emrApi, "listEncounterDiagnosesApi").mockResolvedValue({
      items: [],
      totalCount: 0,
    });
    vi.spyOn(emrApi, "listEncounterNotesApi").mockResolvedValue({
      items: [],
      totalCount: 0,
    });
    vi.spyOn(nursingApi, "listNursingAssessmentsApi").mockResolvedValue({
      items: [],
      totalCount: 0,
    });
  });

  it("renders assigned worklist, saves notes, starts & completes consultation with confirmation, and supports Telugu", async () => {
    const patchSpy = vi.spyOn(opdApi, "updateOpdEncounterApi").mockResolvedValue({
      data: { ...sampleDraftEncounter, follow_up: "Hydration and review in 3 days" },
      meta: { request_id: "2", timestamp: "", pagination: null },
      links: null,
    });
    const startSpy = vi.spyOn(opdApi, "startOpdEncounterApi").mockResolvedValue({
      data: { ...sampleDraftEncounter, status: "in_progress", started_at: "2026-12-06T03:10:00Z" },
      meta: { request_id: "3", timestamp: "", pagination: null },
      links: null,
    });
    const completeSpy = vi.spyOn(opdApi, "completeOpdEncounterApi").mockResolvedValue({
      data: {
        ...sampleDraftEncounter,
        status: "completed",
        started_at: "2026-12-06T03:10:00Z",
        completed_at: "2026-12-06T03:20:00Z",
      },
      meta: { request_id: "4", timestamp: "", pagination: null },
      links: null,
    });

    const { rerender } = render(<DoctorWorkspace language="en" />);

    expect(await screen.findByText("Doctor OPD Consultation Workspace")).toBeInTheDocument();
    expect(await screen.findByText("Kiran Rao")).toBeInTheDocument();
    expect(screen.getByText("CONS-OPD-GEN")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Open consultation" }));
    expect(await screen.findByText(/Selected Consultation Context — ENC-2026-000101/i)).toBeInTheDocument();

    // Update operational follow-up notes via PATCH
    fireEvent.change(screen.getByLabelText(/Clinical follow-up instructions/i), {
      target: { value: "Hydration and review in 3 days" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save notes" }));
    await waitFor(() => {
      expect(patchSpy).toHaveBeenCalledWith("enc-1", {
        reason: "Walk-in fever check",
        follow_up: "Hydration and review in 3 days",
      });
    });

    // Start consultation -> transitions to in_progress
    fireEvent.click(screen.getByRole("button", { name: "Start consultation" }));
    await waitFor(() => {
      expect(startSpy).toHaveBeenCalledWith("enc-1");
    });

    // Complete consultation -> requires confirmation dialog
    fireEvent.click(await screen.findByRole("button", { name: "Complete consultation" }));
    expect(await screen.findByText("Complete OPD consultation?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm completion" }));
    await waitFor(() => {
      expect(completeSpy).toHaveBeenCalledWith("enc-1");
    });

    expect(await screen.findByText(/operational notes are finalized and read-only/i)).toBeInTheDocument();

    rerender(<DoctorWorkspace language="te" />);
    expect(screen.getByText(/డాక్టర్ OPD కన్సల్టేషన్ వర్క్‌స్పేస్/i)).toBeInTheDocument();
  });

  it("shows empty state cleanly when worklist returns no encounters", async () => {
    vi.spyOn(opdApi, "listOpdWorklistApi").mockResolvedValueOnce({
      items: [],
      totalCount: 0,
    });
    render(<DoctorWorkspace language="en" />);
    expect(await screen.findByText("No assigned consultations")).toBeInTheDocument();
  });

  it("fetches and displays completed nursing vitals, escalation, missing fields as unavailable, and Telugu labels", async () => {
    const nurSpy = vi
      .spyOn(nursingApi, "listNursingAssessmentsApi")
      .mockResolvedValue({
        items: [sampleCompletedAssessment],
        totalCount: 1,
      });

    const { rerender } = render(<DoctorWorkspace language="en" />);
    fireEvent.click(await screen.findByRole("button", { name: "Open consultation" }));

    await waitFor(() => {
      expect(nurSpy).toHaveBeenCalledWith({ encounter_id: "enc-1" });
    });

    expect(await screen.findByText("NUR-2026-000101")).toBeInTheDocument();
    expect(screen.getByText("38.20 °C")).toBeInTheDocument();
    expect(screen.getByText("96 bpm")).toBeInTheDocument();
    expect(screen.getByText("20 /min")).toBeInTheDocument();
    expect(screen.getByText("132/84 mmHg")).toBeInTheDocument();
    expect(screen.getByText("97.50%")).toBeInTheDocument();
    expect(screen.getByText("68.50 kg")).toBeInTheDocument();
    expect(screen.getByText("Escalation Flagged")).toBeInTheDocument();
    expect(
      screen.getByText(/Elevated temperature; prioritize consultation\./i),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Mild febrile distress, hydrated\./i),
    ).toBeInTheDocument();
    expect(screen.getByText(/Vitals verified at OPD desk\./i)).toBeInTheDocument();
    expect(screen.getAllByText("Nurse Kavya Nair").length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText("Unavailable").length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText("0/10")).not.toBeInTheDocument();

    rerender(<DoctorWorkspace language="te" />);
    expect(screen.getByText("నర్సింగ్ వైటల్స్ మరియు హ్యాండోవర్")).toBeInTheDocument();
    expect(screen.getByText("వైద్య పరిశీలన అవసరం")).toBeInTheDocument();
    expect(screen.getAllByText("అందుబాటులో లేదు").length).toBeGreaterThanOrEqual(2);
  });

  it("shows honest empty state when no completed nursing handoff exists", async () => {
    render(<DoctorWorkspace language="en" />);
    fireEvent.click(await screen.findByRole("button", { name: "Open consultation" }));

    expect(await screen.findByText("No completed nursing handoff")).toBeInTheDocument();
  });

  it("prevents stale nursing vitals from appearing when switching encounters", async () => {
    vi.spyOn(opdApi, "listOpdWorklistApi").mockResolvedValue({
      items: [sampleDraftEncounter, sampleSecondEncounter],
      totalCount: 2,
    });
    vi.spyOn(opdApi, "getOpdEncounterDetailApi").mockImplementation(
      async (encounterId: string) => ({
        data:
          encounterId === "enc-2" ? sampleSecondEncounter : sampleDraftEncounter,
        meta: { request_id: "1", timestamp: "", pagination: null },
        links: null,
      }),
    );

    let resolveEnc1!: (value: {
      items: NursingAssessment[];
      totalCount: number;
    }) => void;
    const enc1Deferred = new Promise<{
      items: NursingAssessment[];
      totalCount: number;
    }>((resolve) => {
      resolveEnc1 = resolve;
    });

    vi.spyOn(nursingApi, "listNursingAssessmentsApi").mockImplementation(
      async ({ encounter_id } = {}) => {
        if (encounter_id === "enc-1") {
          return enc1Deferred;
        }
        return { items: [], totalCount: 0 };
      },
    );

    render(<DoctorWorkspace language="en" />);
    const openButtons = await screen.findAllByRole("button", {
      name: "Open consultation",
    });
    fireEvent.click(openButtons[0]);
    fireEvent.click(openButtons[1]);

    expect(
      await screen.findByText(/Selected Consultation Context — ENC-2026-000102/i),
    ).toBeInTheDocument();
    expect(await screen.findByText("No completed nursing handoff")).toBeInTheDocument();

    await act(async () => {
      resolveEnc1({ items: [sampleCompletedAssessment], totalCount: 1 });
      await Promise.resolve();
    });

    expect(screen.queryByText("NUR-2026-000101")).not.toBeInTheDocument();
    expect(screen.queryByText("38.20 °C")).not.toBeInTheDocument();
  });

  it("refreshes active consultation vitals and EMR history on nursing.assessment.completed WebSocket event", async () => {
    const nurSpy = vi
      .spyOn(nursingApi, "listNursingAssessmentsApi")
      .mockResolvedValueOnce({ items: [], totalCount: 0 })
      .mockResolvedValueOnce({
        items: [sampleCompletedAssessment],
        totalCount: 1,
      });
    const timelineSpy = vi.spyOn(emrApi, "getEmrPatientTimelineApi");

    render(<DoctorWorkspace language="en" />);
    fireEvent.click(await screen.findByRole("button", { name: "Open consultation" }));

    expect(await screen.findByText("No completed nursing handoff")).toBeInTheDocument();
    const initialTimelineCalls = timelineSpy.mock.calls.length;

    const doctorSocket = MockDoctorWebSocket.instances
      .filter((ws) => ws.url.includes("/workspace/doctor/"))
      .at(-1);
    expect(doctorSocket).toBeDefined();

    await act(async () => {
      doctorSocket?.onmessage?.({
        data: JSON.stringify({
          event_type: "nursing.assessment.completed",
          schema_version: 1,
          resource_type: "nursing_assessment",
          resource_id: "nur-1",
          version: 2,
        }),
      });
    });

    await waitFor(() => {
      expect(nurSpy).toHaveBeenCalledTimes(2);
      expect(timelineSpy.mock.calls.length).toBeGreaterThan(initialTimelineCalls);
    });
    expect(await screen.findByText("38.20 °C")).toBeInTheDocument();
  });
});
