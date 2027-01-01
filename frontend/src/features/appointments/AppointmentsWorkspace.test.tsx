import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as patientApi from "@/features/patients/api";
import * as aptApi from "./api";
import { AppointmentsWorkspace } from "./AppointmentsWorkspace";
import type { AppointmentItem, AppointmentRescheduleRequest, DoctorProfileItem } from "./types";

const sampleDoctor: DoctorProfileItem = {
  id: "doc-1",
  user_id: "u-doc-1",
  display_name: "Dr. Arjun Sharma",
  registration_number: "MED-001",
  department_id: "dept-opd",
  department_code: "OPD-GEN",
  department_name: "General Medicine",
  specialization_id: "spec-1",
  specialization_name: "General Medicine",
  consultation_duration_minutes: 15,
  consultation_room_label: "OPD Room 1",
  default_service_code: "CONS-OPD-GEN",
  is_available_for_booking: true,
  schedules: [],
};

const sampleAppointment: AppointmentItem = {
  id: "apt-1",
  appointment_number: "APT-2026-001001",
  patient_id: "pat-1",
  uhid: "NC-2026-001001",
  patient_name: "Kiran Rao",
  doctor_id: "doc-1",
  doctor_name: "Dr. Arjun Sharma",
  doctor_registration_number: "MED-001",
  consultation_room_label: "OPD Room 1",
  department_id: "dept-opd",
  department_code: "OPD-GEN",
  department_name: "General Medicine",
  schedule_id: "sched-1",
  service_code: "CONS-OPD-GEN",
  service_name: "General Medicine OPD Consultation",
  appointment_date: "2026-12-07",
  start_at: "2026-12-07T03:30:00Z",
  end_at: "2026-12-07T03:45:00Z",
  visit_type: "new",
  booking_source: "counter",
  status: "confirmed",
  remarks: "Fever check",
  booked_by_id: "u-rec",
  cancelled_by_id: null,
  cancelled_at: null,
  cancel_reason: "",
  version: 1,
  created_at: "2026-12-06T03:00:00Z",
  updated_at: "2026-12-06T03:00:00Z",
};

describe("AppointmentsWorkspace (FR-APT)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(patientApi, "listPatientsApi").mockResolvedValue({
      data: [
        {
          id: "pat-1",
          uhid: "NC-2026-001001",
          patient_type: "regular",
          first_name: "Kiran",
          last_name: "Rao",
          full_name: "Kiran Rao",
          date_of_birth: null,
          approximate_age: 34,
          sex: "male",
          phone: null,
          email: null,
          village: null,
          district: null,
          identity_status: "unverified",
          registered_at: "2026-12-05T10:00:00Z",
        },
      ],
      meta: { request_id: "1", timestamp: "", pagination: { count: 1 } },
      links: null,
    });
    vi.spyOn(aptApi, "listAppointmentDoctorsApi").mockResolvedValue({
      items: [sampleDoctor],
      totalCount: 1,
    });
    vi.spyOn(aptApi, "getDoctorAvailabilityApi").mockResolvedValue({
      data: {
        doctor_id: "doc-1",
        doctor_name: "Dr. Arjun Sharma",
        department_id: "dept-opd",
        department_name: "General Medicine",
        date_ist: "2026-12-07",
        timezone: "Asia/Kolkata",
        slots: [
          {
            schedule_id: "sched-1",
            start_at: "2026-12-07T03:30:00Z",
            end_at: "2026-12-07T03:45:00Z",
            start_ist: "09:00",
            end_ist: "09:15",
            status: "booked",
            remaining_capacity: 0,
          },
          {
            schedule_id: "sched-1",
            start_at: "2026-12-07T03:45:00Z",
            end_at: "2026-12-07T04:00:00Z",
            start_ist: "09:15",
            end_ist: "09:30",
            status: "available",
            remaining_capacity: 1,
          },
        ],
      },
      meta: { request_id: "2", timestamp: "", pagination: null },
      links: null,
    });
    vi.spyOn(aptApi, "listAppointmentsApi").mockResolvedValue({
      items: [sampleAppointment],
      totalCount: 1,
    });
    vi.spyOn(aptApi, "listReceptionRescheduleRequestsApi").mockResolvedValue({ items: [], totalCount: 0 });
  });

  it("books walk-in appointment and renders Telugu localization cleanly", async () => {
    const bookSpy = vi.spyOn(aptApi, "bookAppointmentApi").mockResolvedValue({
      data: { ...sampleAppointment, id: "apt-2", booking_source: "walk_in" },
      meta: { request_id: "3", timestamp: "", pagination: null },
      links: null,
    });

    const { rerender } = render(<AppointmentsWorkspace language="en" />);
    expect(await screen.findByText("Appointment Management")).toBeInTheDocument();
    expect(await screen.findByText("APT-2026-001001")).toBeInTheDocument();

    // Booked 09:00-09:15 is disabled; 09:15-09:30 is available
    expect(
      await screen.findByRole("button", { name: "09:00–09:15" }),
    ).toBeDisabled();
    expect(
      await screen.findByRole("button", { name: "09:15–09:30" }),
    ).toBeEnabled();

    fireEvent.change(screen.getByLabelText("Booking source"), {
      target: { value: "walk_in" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Book appointment" }));

    await waitFor(() => {
      expect(bookSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          patient_id: "pat-1",
          doctor_id: "doc-1",
          booking_source: "walk_in",
          service_code: "CONS-OPD-GEN",
        }),
        expect.stringMatching(/^book-/),
      );
    });

    rerender(<AppointmentsWorkspace language="te" />);
    expect(
      screen.getByText(/అపాయింట్‌మెంట్ నిర్వహణ/i),
    ).toBeInTheDocument();
  });

  it("shows Reception reschedule requests and submits an approval decision", async () => {
    const pending: AppointmentRescheduleRequest = {
      id: "resched-1", request_number: "RREQ-000001", appointment: "apt-1",
      appointment_number: "APT-2026-001001", patient: null, portal_user_id: "portal-1",
      requested_doctor: "doc-1", requested_department: "dept-opd", requested_department_name: "General Medicine",
      requested_start_at: "2026-12-08T04:00:00Z", requested_end_at: "2026-12-08T04:15:00Z",
      reason: "Patient requested a later time", status: "pending", requested_at: "2026-12-07T03:00:00Z",
      decided_at: null, decision_remarks: "",
    };
    const list = vi.spyOn(aptApi, "listReceptionRescheduleRequestsApi").mockResolvedValue({ items: [pending], totalCount: 1 });
    vi.spyOn(aptApi, "decideAppointmentRescheduleRequestApi").mockResolvedValue({
      data: { ...pending, status: "approved" },
      meta: { request_id: "decision-1", timestamp: "", pagination: null },
      links: null,
    });
    render(<AppointmentsWorkspace language="en" />);
    fireEvent.click(await screen.findByRole("button", { name: "Pending Patient Requests" }));
    await waitFor(() => expect(list).toHaveBeenCalled());
    expect(await screen.findByText(/RREQ-000001/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(aptApi.decideAppointmentRescheduleRequestApi).toHaveBeenCalledWith(
      "resched-1", { decision: "approve" }, expect.stringMatching(/^reschedule-approve-/),
    ));
  });

  it("checks in, reschedules, and cancels appointments with mandatory cancel reason", async () => {
    const checkInSpy = vi.spyOn(aptApi, "checkInAppointmentApi").mockResolvedValue({
      data: {
        appointment_id: "apt-1",
        encounter_id: "enc-11111111-2222-4333-8444-555555555555",
        token_id: "tok-1",
        display_token: "Q-OPD-GEN-001",
      },
      meta: { request_id: "3b", timestamp: "", pagination: null },
      links: null,
    });
    const reschedSpy = vi
      .spyOn(aptApi, "rescheduleAppointmentApi")
      .mockResolvedValue({
        data: { ...sampleAppointment, version: 2 },
        meta: { request_id: "4", timestamp: "", pagination: null },
        links: null,
      });
    const cancelSpy = vi.spyOn(aptApi, "cancelAppointmentApi").mockResolvedValue({
      data: { ...sampleAppointment, status: "cancelled", cancel_reason: "Requested by patient" },
      meta: { request_id: "5", timestamp: "", pagination: null },
      links: null,
    });

    render(<AppointmentsWorkspace language="en" />);
    expect(await screen.findByText("APT-2026-001001")).toBeInTheDocument();

    // Check-in flow
    fireEvent.change(screen.getByLabelText("Actions for APT-2026-001001"), { target: { value: "check-in" } });
    await waitFor(() => {
      expect(checkInSpy).toHaveBeenCalledWith(
        "apt-1",
        {},
        expect.stringMatching(/^checkin-/),
      );
    });
    expect(await screen.findByText(/Token Q-OPD-GEN-001/)).toBeInTheDocument();

    // Reschedule flow
    fireEvent.change(screen.getByLabelText("Actions for APT-2026-001001"), { target: { value: "reschedule" } });
    expect(await screen.findByText(/Reschedule APT-2026-001001/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm reschedule" }));
    await waitFor(() => {
      expect(reschedSpy).toHaveBeenCalledTimes(1);
    });

    // Cancel flow validates non-blank reason before hitting API
    fireEvent.change(screen.getByLabelText("Actions for APT-2026-001001"), { target: { value: "cancel" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm cancel" }));
    expect(
      await screen.findByText("Cancellation reason is required."),
    ).toBeInTheDocument();
    expect(cancelSpy).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText(/Cancellation reason/i), {
      target: { value: "Requested by patient" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm cancel" }));
    await waitFor(() => {
      expect(cancelSpy).toHaveBeenCalledWith(
        "apt-1",
        { reason: "Requested by patient" },
        expect.stringMatching(/^cancel-/),
      );
    });
  });

  it("reviews pending patient requests (approve/reject without premature check-in) and renders history", async () => {
    const pendingAppt: AppointmentItem = {
      ...sampleAppointment,
      id: "apt-req-1",
      appointment_number: "APT-2026-009001",
      patient_id: null,
      portal_user_id: "restricted-patient-account-1",
      patient_name: null,
      uhid: null,
      booking_source: "portal",
      status: "requested",
    };
    vi.spyOn(aptApi, "listAppointmentsApi").mockResolvedValue({
      items: [pendingAppt],
      totalCount: 1,
    });
    const approveSpy = vi.spyOn(aptApi, "approveAppointmentApi").mockResolvedValue({
      data: { ...pendingAppt, status: "confirmed" },
      meta: { request_id: "6", timestamp: "", pagination: null },
      links: null,
    });
    const rejectSpy = vi.spyOn(aptApi, "rejectAppointmentApi").mockResolvedValue({
      data: { ...pendingAppt, status: "rejected", reject_reason: "Schedule blocked" },
      meta: { request_id: "7", timestamp: "", pagination: null },
      links: null,
    });
    vi.spyOn(aptApi, "getAppointmentHistoryApi").mockResolvedValue({
      data: {
        appointment: pendingAppt,
        events: [
          {
            id: "ev-1",
            action: "appointment.requested",
            outcome: "success",
            actor_role_code: "R-14",
            occurred_at: "2026-12-07T03:00:00Z",
            reason: "",
            before_snapshot: null,
            after_snapshot: { status: "requested" },
          },
        ],
      },
      meta: { request_id: "8", timestamp: "", pagination: null },
      links: null,
    });

    render(<AppointmentsWorkspace language="en" />);
    expect(await screen.findByText("APT-2026-009001")).toBeInTheDocument();
    expect(screen.getByText("Pre-registration account")).toBeInTheDocument();
    expect(screen.getByText("No UHID assigned")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Check in" })).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Actions for APT-2026-009001"), { target: { value: "history" } });
    expect(await screen.findByText("appointment.requested")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Actions for APT-2026-009001"), { target: { value: "reject" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm reject" }));
    expect(await screen.findByText("Rejection reason is required.")).toBeInTheDocument();
    expect(rejectSpy).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText(/Rejection reason/i), {
      target: { value: "Schedule blocked" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm reject" }));
    await waitFor(() => {
      expect(rejectSpy).toHaveBeenCalledWith(
        "apt-req-1",
        { reason: "Schedule blocked" },
        expect.stringMatching(/^reject-/),
      );
    });

    fireEvent.change(screen.getByLabelText("Actions for APT-2026-009001"), { target: { value: "approve" } });
    await waitFor(() => {
      expect(approveSpy).toHaveBeenCalledWith(
        "apt-req-1",
        {},
        expect.stringMatching(/^approve-/),
      );
    });
  });

  it("starts first-visit verification only after Reception explicitly selects a clinical Patient", async () => {
    const preRegistration: AppointmentItem = {
      ...sampleAppointment,
      id: "apt-first-visit-1",
      appointment_number: "APT-2026-009002",
      patient_id: null,
      portal_user_id: "restricted-patient-account-2",
      patient_name: null,
      uhid: null,
      status: "confirmed",
    };
    vi.spyOn(aptApi, "listAppointmentsApi").mockResolvedValue({
      items: [preRegistration],
      totalCount: 1,
    });
    vi.spyOn(aptApi, "getFirstVisitVerificationStatusApi").mockRejectedValue({
      error: { code: "FIRST_VISIT_VERIFICATION_NOT_FOUND", message: "Not found." },
    });
    const submitSpy = vi.spyOn(aptApi, "requestFirstVisitVerificationApi").mockResolvedValue({
      data: {
        id: "verification-1",
        appointment_id: preRegistration.id,
        candidate_patient_id: "pat-1",
        candidate_patient_name: "Kiran Rao",
        candidate_patient_uhid: "NC-2026-001001",
        candidate_identity_status: "unverified",
        hospital_id: "hospital-1",
        state: "requested",
        requested_by_id: "rec-1",
        requested_at: "2026-12-07T03:00:00Z",
        reviewed_by_id: null,
        reviewed_at: null,
        decision_code: "",
        policy_version: "",
        portal_account_owner_confirmed_at: null,
        link_available: false,
        link_blocker: "FINAL_LINK_POLICY_REQUIRED",
        linked_by_id: null,
        linked_at: null,
        created: true,
      },
      meta: { request_id: "9", timestamp: "", pagination: null },
      links: null,
    });

    render(<AppointmentsWorkspace language="en" />);
    fireEvent.change(await screen.findByLabelText("Actions for APT-2026-009002"), {
      target: { value: "first-visit" },
    });
    expect(await screen.findByText("First-visit identity verification")).toBeInTheDocument();
    expect(screen.getByText("Clinical identity linkage is awaiting hospital policy approval.")).toBeInTheDocument();

    fireEvent.change(screen.getByRole("searchbox", { name: /search existing patients/i }), {
      target: { value: "NC-2026-001001" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search Patients" }));
    await screen.findByRole("option", { name: /Kiran Rao.*NC-2026-001001/ });
    expect(screen.getByLabelText(/Candidate clinical Patient/)).toHaveValue("");
    fireEvent.change(screen.getByLabelText(/Candidate clinical Patient/), {
      target: { value: "pat-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Submit verification request" }));

    await waitFor(() => {
      expect(submitSpy).toHaveBeenCalledWith(
        preRegistration.id,
        "pat-1",
        expect.stringMatching(/^first-visit-verification-/),
      );
    });
    expect((await screen.findAllByText(/separate verifier review is required/i)).length).toBeGreaterThan(0);
    expect(screen.getByText("Clinical identity linkage is awaiting hospital policy approval.")).toBeInTheDocument();
    const selectedPatient = screen.getByText(/Selected clinical Patient/);
    expect(selectedPatient).toHaveTextContent("Kiran Rao");
    expect(selectedPatient).toHaveTextContent("NC-2026-001001");
  });

  it("keeps verifier decisions and final linkage out of the Reception workspace", async () => {
    const preRegistration: AppointmentItem = {
      ...sampleAppointment,
      id: "apt-first-visit-link-1",
      appointment_number: "APT-2026-009003",
      patient_id: null,
      portal_user_id: "restricted-patient-account-3",
      patient_name: null,
      uhid: null,
      status: "confirmed",
    };
    const status = {
      id: "verification-link-1",
      appointment_id: preRegistration.id,
      candidate_patient_id: "pat-verified-1",
      candidate_patient_name: "Mina Rao",
      candidate_patient_uhid: "NC-2026-001002",
      candidate_identity_status: "verified",
      hospital_id: "hospital-1",
      state: "verified" as const,
      requested_by_id: "rec-1",
      requested_at: "2026-12-07T03:00:00Z",
      reviewed_by_id: "verifier-1",
      reviewed_at: "2026-12-07T03:30:00Z",
      decision_code: "IDENTITY_VERIFIED",
      policy_version: "hospital-policy-1",
      portal_account_owner_confirmed_at: "2026-12-07T03:20:00Z",
      link_available: true,
      link_blocker: "",
      linked_by_id: null,
      linked_at: null,
    };
    vi.spyOn(aptApi, "listAppointmentsApi").mockResolvedValue({
      items: [preRegistration],
      totalCount: 1,
    });
    vi.spyOn(aptApi, "getFirstVisitVerificationStatusApi").mockResolvedValue(status);
    render(<AppointmentsWorkspace language="en" />);
    fireEvent.change(await screen.findByLabelText("Actions for APT-2026-009003"), {
      target: { value: "first-visit" },
    });
    expect(await screen.findByText(/Linkage status: Available/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Complete approved Patient linkage" })).not.toBeInTheDocument();
  });

  it("requires a Patient search before canonical registration and returns the new Patient to verification", async () => {
    const preRegistration: AppointmentItem = {
      ...sampleAppointment,
      id: "apt-first-visit-new-1",
      appointment_number: "APT-2026-009004",
      patient_id: null,
      portal_user_id: "restricted-patient-account-4",
      patient_name: null,
      uhid: null,
      status: "confirmed",
    };
    vi.spyOn(aptApi, "listAppointmentsApi").mockResolvedValue({ items: [preRegistration], totalCount: 1 });
    vi.spyOn(aptApi, "getFirstVisitVerificationStatusApi").mockRejectedValue({
      error: { code: "FIRST_VISIT_VERIFICATION_NOT_FOUND", message: "Not found." },
    });
    const patientsSearch = vi.spyOn(patientApi, "listPatientsApi").mockResolvedValue({
      data: [],
      meta: { request_id: "11", timestamp: "", pagination: null },
      links: null,
    });
    const register = vi.spyOn(patientApi, "registerPatientApi").mockResolvedValue({
      data: {
        id: "new-patient-1",
        full_name: "Mina Rao",
        uhid: "NC-2026-001003",
        identity_status: "unverified",
        guardians: [],
        emergency_contacts: [],
        consents: [],
      } as unknown as import("@/features/patients/types").PatientRegistrationResult,
      meta: { request_id: "12", timestamp: "", pagination: null },
      links: null,
    });
    const submit = vi.spyOn(aptApi, "requestFirstVisitVerificationApi").mockResolvedValue({
      data: {
        id: "verification-new-1",
        appointment_id: preRegistration.id,
        candidate_patient_id: "new-patient-1",
        candidate_patient_name: "Mina Rao",
        candidate_patient_uhid: "NC-2026-001003",
        candidate_identity_status: "unverified",
        hospital_id: "hospital-1",
        state: "requested",
        requested_by_id: "rec-1",
        requested_at: "2026-12-07T03:00:00Z",
        reviewed_by_id: null,
        reviewed_at: null,
        decision_code: "",
        policy_version: "",
        portal_account_owner_confirmed_at: null,
        link_available: false,
        link_blocker: "FINAL_LINK_POLICY_REQUIRED",
        linked_by_id: null,
        linked_at: null,
      },
      meta: { request_id: "13", timestamp: "", pagination: null },
      links: null,
    });

    render(<AppointmentsWorkspace language="en" />);
    fireEvent.change(await screen.findByLabelText("Actions for APT-2026-009004"), {
      target: { value: "first-visit" },
    });
    expect(await screen.findByRole("button", { name: "Register new clinical Patient" })).toBeDisabled();
    fireEvent.change(screen.getByRole("searchbox", { name: /search existing patients/i }), {
      target: { value: "Mina Rao" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search Patients" }));
    await waitFor(() => expect(patientsSearch).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: "Register new clinical Patient" }));
    fireEvent.change(screen.getByLabelText(/First name/i), { target: { value: "Mina" } });
    fireEvent.change(screen.getByLabelText(/Approximate age/i), { target: { value: "28" } });
    fireEvent.click(screen.getByRole("button", { name: /^Register patient$/i }));
    await waitFor(() => expect(register).toHaveBeenCalledTimes(1));
    expect(await screen.findByRole("option", { name: /Mina Rao.*NC-2026-001003/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Submit verification request" }));
    await waitFor(() => {
      expect(submit).toHaveBeenCalledWith(
        preRegistration.id,
        "new-patient-1",
        expect.stringMatching(/^first-visit-verification-/),
      );
    });
  });

  it("does not expose the verifier queue to Reception", async () => {
    vi.spyOn(aptApi, "listAppointmentsApi").mockResolvedValue({ items: [], totalCount: 0 });
    render(<AppointmentsWorkspace language="en" />);
    expect(await screen.findByText("Appointment Management")).toBeInTheDocument();
    expect(screen.queryByText("First-visit verifier review queue")).not.toBeInTheDocument();
  });
});
