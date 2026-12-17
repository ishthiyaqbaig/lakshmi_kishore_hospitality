import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as patientApi from "@/features/patients/api";
import * as aptApi from "./api";
import { AppointmentsWorkspace } from "./AppointmentsWorkspace";
import type { AppointmentItem, DoctorProfileItem } from "./types";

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

  it("searches the live PAT API and books with the returned patient id", async () => {
    const searchedPatient = {
      id: "pat-newly-registered",
      uhid: "NC-2026-009999",
      patient_type: "regular" as const,
      first_name: "Newly",
      last_name: "Registered",
      full_name: "Newly Registered",
      date_of_birth: null,
      approximate_age: 37,
      sex: "female",
      phone: null,
      email: null,
      village: null,
      district: null,
      identity_status: "unverified" as const,
      registered_at: "2026-12-17T10:00:00Z",
    };
    const searchSpy = vi.spyOn(patientApi, "listPatientsApi").mockResolvedValue({
      data: [searchedPatient],
      meta: { request_id: "search-live-contract", timestamp: "", pagination: { count: 1 } },
      links: null,
    });
    const bookSpy = vi.spyOn(aptApi, "bookAppointmentApi").mockResolvedValue({
      data: { ...sampleAppointment, patient_id: searchedPatient.id },
      meta: { request_id: "book-searched-patient", timestamp: "", pagination: null },
      links: null,
    });

    render(<AppointmentsWorkspace language="en" />);
    expect(await screen.findByText("Appointment Management")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Search patient (UHID / name / phone)"), {
      target: { value: "Newly Registered" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Find" }));

    await waitFor(() => {
      expect(searchSpy).toHaveBeenLastCalledWith({
        search: "Newly Registered",
        page_size: 20,
      });
    });
    const patientSelect = screen.getByRole("combobox", { name: /Patient/ }) as HTMLSelectElement;
    await waitFor(() => expect(patientSelect.value).toBe(searchedPatient.id));
    expect(screen.getByRole("option", { name: /NC-2026-009999.*Newly Registered/ })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Book appointment" }));
    await waitFor(() => {
      expect(bookSpy).toHaveBeenCalledWith(
        expect.objectContaining({ patient_id: searchedPatient.id }),
        expect.stringMatching(/^book-/),
      );
    });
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
});
