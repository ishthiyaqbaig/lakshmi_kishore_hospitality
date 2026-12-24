import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as emrApi from "@/features/emr/api";
import * as nursingApi from "@/features/nursing/api";
import * as appointmentApi from "@/features/appointments/api";
import * as prescriptionApi from "@/features/prescriptions/api";
import * as apiClient from "@/lib/api/client";
import type { AppointmentItem } from "@/features/appointments/types";
import { V4_PORTALS } from "@/features/iam/portals";
import { PreferencesContext } from "@/app/preferencesContext";
import type { NursingAssessment } from "@/features/nursing/types";
import type { MedicineRecord } from "@/features/prescriptions/types";
import * as opdApi from "./api";
import { DoctorWorkspace } from "./DoctorWorkspace";
import { DoctorEmergencyCasesPanel } from "./DoctorEmergencyCasesPanel";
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

const sampleUpcomingAppointment: AppointmentItem = {
  id: "apt-future-1",
  appointment_number: "APT-2027-000101",
  patient_id: "pat-future-1",
  uhid: "NC-2027-000101",
  patient_name: "Anita Rao",
  doctor_id: "doc-1",
  doctor_name: "Dr. Arjun Sharma",
  doctor_registration_number: "MED-101",
  consultation_room_label: "OPD Room 1",
  department_id: "dept-opd",
  department_code: "OPD-GEN",
  department_name: "General Medicine",
  schedule_id: "schedule-1",
  service_code: "CONS-OPD-GEN",
  service_name: "General Medicine OPD Consultation",
  appointment_date: "2099-01-04",
  start_at: "2099-01-04T03:30:00Z",
  end_at: "2099-01-04T03:45:00Z",
  visit_type: "new",
  booking_source: "counter",
  status: "confirmed",
  remarks: "",
  booked_by_id: "u-rec",
  approved_by_id: null,
  cancelled_by_id: null,
  cancelled_at: null,
  cancel_reason: "",
  version: 1,
  created_at: "2098-12-20T04:00:00Z",
  updated_at: "2098-12-20T04:00:00Z",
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
    vi.spyOn(appointmentApi, "listAppointmentsApi").mockResolvedValue({
      items: [],
      totalCount: 0,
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
    vi.spyOn(prescriptionApi, "listMedicinesApi").mockResolvedValue({
      items: [],
      totalCount: 0,
      page: 1,
      pageSize: 50,
      totalPages: 1,
      hasNext: false,
      hasPrevious: false,
    });
    vi.spyOn(prescriptionApi, "listPrescriptionsApi").mockResolvedValue({ items: [], totalCount: 0 });
  });

  it("does not duplicate Emergency navigation controls inside the Doctor workspace", () => {
    const doctorPortal = V4_PORTALS.find((item) => item.slug === "doctor");
    expect(doctorPortal).toBeDefined();
    render(<DoctorWorkspace language="en" portal={doctorPortal} />);
    expect(screen.queryByRole("button", { name: "Emergency Access" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Emergency Cases" })).not.toBeInTheDocument();
  });

  it("shows scoped Emergency Cases for a Doctor with FR-ER view permission and hands off the verified visit ID", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => ({
      data: path.includes("/visit-1/")
        ? { id: "visit-1", visit_number: "ER-SYN-1", patient_id: "patient-1", patient_name: "Synthetic Patient", patient_uhid: "UH-SYN-1", identity_status: "verified", is_temporary_identity: false, chief_complaint: "Synthetic review", arrived_at: "2026-12-23T00:00:00Z", status: "registered", current_triage_category: "yellow", attending_doctor_name: "Dr Synthetic" }
        : [{ id: "visit-1", visit_number: "ER-SYN-1", patient_id: "patient-1", patient_name: "Synthetic Patient", patient_uhid: "UH-SYN-1", identity_status: "verified", is_temporary_identity: false, chief_complaint: "Synthetic review", arrived_at: "2026-12-23T00:00:00Z", status: "registered", current_triage_category: "yellow", attending_doctor_name: "Dr Synthetic" }],
      meta: { request_id: null, timestamp: "", pagination: { page: 1, total_pages: 1, count: 1 } },
      links: null,
    } as never));
    function CurrentLocation() { const location = useLocation(); return <output data-testid="current-location">{location.pathname}{location.search}</output>; }
    render(<MemoryRouter><DoctorEmergencyCasesPanel language="en" /><CurrentLocation /></MemoryRouter>);
    expect(await screen.findByText("ER-SYN-1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "View details" }));
    expect(await screen.findByText("Synthetic review")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open Emergency Access" }));
    expect(screen.getByTestId("current-location")).toHaveTextContent("/portal/doctor/emergency-access?visit_id=visit-1");
  });

  it("uses the selected Hindi and Urdu preference without losing the active encounter or unsaved notes", async () => {
    const preferences = (lang: number) => ({
      lang,
      setLang: vi.fn(),
      dark: false,
      setDark: vi.fn(),
      controls: null,
    });
    const { rerender } = render(
      <PreferencesContext.Provider value={preferences(0)}>
        <DoctorWorkspace language="en" />
      </PreferencesContext.Provider>,
    );

    expect(await screen.findByText("Doctor OPD Consultation Workspace")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open consultation" }));
    fireEvent.click(await screen.findByRole("button", { name: "Clinical Documentation" }));
    const followUp = screen.getByLabelText("Clinical follow-up instructions");
    fireEvent.change(followUp, { target: { value: "Keep this unsaved clinical note" } });

    rerender(
      <PreferencesContext.Provider value={preferences(2)}>
        <DoctorWorkspace language="en" />
      </PreferencesContext.Provider>,
    );
    expect(await screen.findByText("डॉक्टर ओपीडी परामर्श कार्यक्षेत्र")).toBeInTheDocument();
    expect(document.querySelector('[lang="hi"][dir="ltr"]')).toBeInTheDocument();
    expect(screen.getAllByText("Kiran Rao").length).toBeGreaterThan(0);
    expect(screen.getByLabelText("चिकित्सकीय फ़ॉलो-अप निर्देश")).toHaveValue("Keep this unsaved clinical note");
    expect(screen.getByRole("button", { name: "चिकित्सकीय दस्तावेज़" })).toBeInTheDocument();

    rerender(
      <PreferencesContext.Provider value={preferences(3)}>
        <DoctorWorkspace language="en" />
      </PreferencesContext.Provider>,
    );
    expect(await screen.findByText("ڈاکٹر او پی ڈی مشاورت کا ورک اسپیس")).toBeInTheDocument();
    expect(document.querySelector('[lang="ur"][dir="rtl"]')).toBeInTheDocument();
    expect(screen.getAllByText("Kiran Rao").length).toBeGreaterThan(0);
    expect(screen.getByLabelText("طبی فالو اَپ ہدایات")).toHaveValue("Keep this unsaved clinical note");
    for (const section of ["مریض کا جائزہ", "طبی دستاویزات", "نسخے", "طبی تاریخ اور سابقہ PDF", "ٹیسٹ اور دیگر اقدامات", "جائزہ اور تکمیل"]) {
      expect(screen.getByRole("button", { name: section })).toBeInTheDocument();
    }
  });

  it("keeps unsaved OPD notes and an open prescription draft editor mounted while switching sections", async () => {
    const { rerender } = render(<DoctorWorkspace language="en" />);
    fireEvent.click(await screen.findByRole("button", { name: "Open consultation" }));

    fireEvent.click(await screen.findByRole("button", { name: "Clinical Documentation" }));
    const reason = screen.getByLabelText(/Reason for visit|Visit reason|Chief complaint/i);
    fireEvent.change(reason, { target: { value: "Follow-up cough" } });

    fireEvent.click(await screen.findByRole("button", { name: "Prescriptions" }));
    fireEvent.click(screen.getByText("Prescriptions for this consultation"));
    const instructions = await screen.findByLabelText("General Clinical & Patient Instructions");
    fireEvent.change(instructions, { target: { value: "Take with water for five days" } });

    fireEvent.click(await screen.findByRole("button", { name: "Patient Overview" }));
    fireEvent.click(await screen.findByRole("button", { name: "Clinical Documentation" }));
    expect(screen.getByLabelText(/Visit reason|Chief complaint/i)).toHaveValue("Follow-up cough");

    fireEvent.click(await screen.findByRole("button", { name: "Prescriptions" }));
    expect(screen.getByLabelText("General Clinical & Patient Instructions")).toHaveValue("Take with water for five days");

    rerender(<DoctorWorkspace language="hi" />);
    expect(screen.getByLabelText("General Clinical & Patient Instructions")).toHaveValue("Take with water for five days");
    expect(screen.getByRole("button", { name: "प्रिस्क्रिप्शन" })).toBeInTheDocument();
    rerender(<DoctorWorkspace language="ur" />);
    expect(screen.getByLabelText("General Clinical & Patient Instructions")).toHaveValue("Take with water for five days");
    expect(screen.getByRole("button", { name: "نسخے" })).toBeInTheDocument();
  });

  it("uses the existing active Medicine Master search and carries the selected canonical medicine into the Rx draft", async () => {
    const medicine: MedicineRecord = {
      id: "med-amox-500",
      medicine_code: "AMOX-500-CAP",
      generic_name: "Amoxicillin",
      brand_name: "MoxiCare",
      strength: "500 mg",
      dosage_form: "capsule",
      applicable_routes: ["oral"],
      default_route: "oral",
      manufacturer: "Synthetic Pharma",
      schedule_category: "general",
      is_active: true,
      created_at: "2026-12-01T00:00:00Z",
      updated_at: "2026-12-01T00:00:00Z",
    };
    const searchApi = vi.spyOn(prescriptionApi, "listMedicinesApi").mockResolvedValue({
      items: [medicine],
      totalCount: 1,
      page: 1,
      pageSize: 50,
      totalPages: 1,
      hasNext: false,
      hasPrevious: false,
    });
    render(<DoctorWorkspace language="en" />);
    fireEvent.click(await screen.findByRole("button", { name: "Open consultation" }));
    fireEvent.click(await screen.findByRole("button", { name: "Prescriptions" }));
    fireEvent.click(screen.getByText("Prescriptions for this consultation"));

    const medicineSearch = await screen.findByLabelText("Search active formulary medicines");
    fireEvent.change(medicineSearch, { target: { value: "AMOX-500" } });
    await waitFor(() => expect(searchApi).toHaveBeenCalledWith(expect.objectContaining({ search: "AMOX-500" })));
    expect(await screen.findByText(/Amoxicillin \(MoxiCare\).*500 mg/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Add to Rx/i }));
    expect(screen.getByText(/#1 .*AMOX-500-CAP/)).toBeInTheDocument();
    expect(screen.getAllByText(/Amoxicillin \(MoxiCare\).*500 mg/)).toHaveLength(2);
  });

  it("shows confirmed future appointments separately from the consultation worklist and refreshes them", async () => {
    const listSpy = vi.spyOn(appointmentApi, "listAppointmentsApi");
    listSpy.mockResolvedValueOnce({ items: [sampleUpcomingAppointment], totalCount: 1 });
    render(
      <DoctorWorkspace
        language="en"
        portal={V4_PORTALS.find((portal) => portal.slug === "doctor")}
      />,
    );

    expect(await screen.findByRole("heading", { name: "Upcoming Appointments" })).toBeInTheDocument();
    const appointmentCard = (await screen.findByText("Anita Rao")).closest("article");
    expect(appointmentCard).toHaveTextContent("NC-2027-000101");
    expect(appointmentCard).toHaveTextContent("General Medicine");
    expect(appointmentCard).toHaveTextContent("Confirmed · awaiting check-in");
    expect(screen.getByRole("heading", { name: /Assigned-doctor consultation worklist/i })).toBeInTheDocument();
    expect(listSpy).toHaveBeenCalledWith({ status: "confirmed", ordering: "start_at", page_size: 100 });

    listSpy.mockResolvedValueOnce({ items: [], totalCount: 0 });
    fireEvent.click(screen.getByRole("button", { name: "Refresh appointments" }));
    expect(await screen.findByText("No upcoming appointments")).toBeInTheDocument();
    expect(listSpy).toHaveBeenCalledTimes(2);
  });

  it("shows appointment API errors with a retry action", async () => {
    vi.spyOn(appointmentApi, "listAppointmentsApi").mockRejectedValueOnce(new Error("API unavailable"));
    render(
      <DoctorWorkspace
        language="en"
        portal={V4_PORTALS.find((portal) => portal.slug === "doctor")}
      />,
    );

    expect(await screen.findByRole("alert")).toHaveTextContent("Unable to reach NextCare OPD API.");
    expect(screen.getByRole("button", { name: "Refresh appointments" })).toBeInTheDocument();
  });

  it("refreshes upcoming appointments after an appointment status event", async () => {
    const listSpy = vi.spyOn(appointmentApi, "listAppointmentsApi");
    render(
      <DoctorWorkspace
        language="en"
        portal={V4_PORTALS.find((portal) => portal.slug === "doctor")}
      />,
    );
    await screen.findByRole("heading", { name: "Upcoming Appointments" });
    await waitFor(() => expect(listSpy).toHaveBeenCalledTimes(1));

    MockDoctorWebSocket.instances[0].onmessage?.({
      data: JSON.stringify({ event_type: "appointment.status_changed" }),
    });
    await waitFor(() => expect(listSpy).toHaveBeenCalledTimes(2));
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
    fireEvent.click(screen.getByRole("button", { name: "Clinical Documentation" }));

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
    fireEvent.click(screen.getByRole("button", { name: "Review & Complete" }));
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
