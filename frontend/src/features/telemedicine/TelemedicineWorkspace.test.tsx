import { createElement } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as apiClient from "@/lib/api/client";
import type { OpdEncounterItem } from "@/features/opd/types";
import { TelemedicineWorkspace } from "./TelemedicineWorkspace";
import type { TelemedicineConsultation, TelemedicineConsent } from "./api";

vi.mock("@/features/prescriptions/PrescriptionPanel", () => ({
  PrescriptionPanel: (props: {
    encounterId: string;
    encounterSummary: { patient_id: string };
  }) =>
    createElement(
      "output",
      { "data-testid": "tel-prescription-panel" },
      `${props.encounterId}|${props.encounterSummary.patient_id}`,
    ),
}));

const envelope = <T,>(data: T) => ({
  data,
  meta: {
    request_id: null,
    timestamp: "2026-12-20T00:00:00Z",
    pagination: null,
  },
  links: null,
});
const doctor = {
  id: "doctor-1",
  department_id: "dept-1",
  display_name: "Dr Example",
  department_name: "General",
  is_available_for_booking: true,
};
const consent = {
  id: "consent-1",
  patient: "patient-1",
  consent_type: "telemedicine",
  consent_status: "granted",
  captured_at: "2026-12-20T00:00:00Z",
  valid_until: null,
} as TelemedicineConsent;
const consultation = {
  id: "consultation-1",
  consultation_number: "TEL-001",
  patient: "patient-1",
  patient_uhid: "UHID-1",
  patient_name: "Synthetic Patient",
  doctor: "doctor-1",
  doctor_registration_number: "REG-1",
  department: "dept-1",
  department_name: "General",
  appointment: "appointment-1",
  appointment_number: "APT-001",
  appointment_start_at: "2026-12-21T10:00:00Z",
  appointment_end_at: null,
  encounter: null,
  encounter_number: null,
  consent_record: "consent-1",
  consent_status: "granted",
  status: "confirmed",
  modality: "video",
  provider_adapter_key: "fail_closed",
  external_room_ref: "",
  chief_complaint: "",
  clinical_summary: "",
  started_at: null,
  ended_at: null,
} satisfies TelemedicineConsultation;
const linkedConsultation = {
  ...consultation,
  status: "in_progress",
  encounter: "encounter-1",
  encounter_number: "OPD-001",
} satisfies TelemedicineConsultation;
const encounter = {
  id: "encounter-1",
  encounter_number: "OPD-001",
  patient_id: "patient-1",
  uhid: "UHID-1",
  patient_name: "Synthetic Patient",
  appointment_id: "appointment-1",
  appointment_status: "confirmed",
  appointment_start_at: "2026-12-21T10:00:00Z",
  origin_queue_token_id: null,
  doctor_id: "doctor-1",
  doctor_name: "Dr Example",
  department_id: "dept-1",
  department_code: "GEN",
  department_name: "General",
  consultation_service_code: null,
  consultation_service_name: null,
  consultation_service_snapshot_status: "unconfigured",
  consultation_service_snapshot_at: null,
  visit_type: "new",
  status: "in_progress",
  reason: "Synthetic consultation",
  follow_up: "",
  queue_token_id: null,
  queue_token_number: null,
  queue_token_status: null,
  started_at: "2026-12-21T10:00:00Z",
  completed_at: null,
  created_by_id: "staff-1",
  created_at: "2026-12-21T09:00:00Z",
  updated_at: "2026-12-21T10:00:00Z",
} satisfies OpdEncounterItem;
const permission = (resource_code: string, action: string) => ({
  module_code: "FR-TEL",
  resource_code,
  action,
  scope_type: "hospital",
});
const permissions = [
  permission("availability", "view"),
  permission("consent", "view"),
  permission("consent", "create"),
  permission("booking", "create"),
  permission("session", "view"),
  permission("session", "create"),
];

describe("TelemedicineWorkspace", () => {
  beforeEach(() => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(
      async () => envelope([]) as never,
    );
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.clearAllMocks();
  });

  it("submits a booking with active consent, selected patient and only an available slot through the canonical endpoint", async () => {
    let bookingCalls = 0;
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path === "/patients/?page_size=100" || path.endsWith("search=UHID-1"))
        return envelope([
          { id: "patient-1", uhid: "UHID-1", full_name: "Synthetic Patient" },
        ]) as never;
      if (path === "/appointments/doctors/?available_only=true&page_size=100")
        return envelope([doctor]) as never;
      if (path.startsWith("/telemedicine/consents/"))
        return envelope([consent]) as never;
      if (path.startsWith("/telemedicine/availability/"))
        return envelope({
          doctor_id: "doctor-1",
          doctor_name: "Dr Example",
          department_id: "dept-1",
          department_name: "General",
          date_ist: "2026-12-21",
          timezone: "Asia/Kolkata",
          slots: [
            {
              schedule_id: "schedule-1",
              start_at: "2026-12-21T04:30:00Z",
              end_at: "2026-12-21T05:00:00Z",
              start_ist: "10:00",
              end_ist: "10:30",
              status: "available",
              remaining_capacity: 1,
            },
          ],
        }) as never;
      if (path === "/telemedicine/bookings/") {
        bookingCalls += 1;
        if (bookingCalls === 1)
          throw {
            error: {
              code: "APPOINTMENT_SLOT_UNAVAILABLE",
              message: "Doctor slot overlaps an active booking.",
            },
          };
        return envelope(consultation) as never;
      }
      return envelope([]) as never;
    });
    render(
      <TelemedicineWorkspace
        roleCode="R-01"
        language="en"
        effectivePermissions={permissions}
      />,
    );
    await screen.findByRole("option", { name: /Synthetic Patient/ });
    fireEvent.change(screen.getByLabelText("Search patient by UHID"), {
      target: { value: "UHID-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search patients" }));
    await waitFor(() =>
      expect(apiClient.apiRequestLive).toHaveBeenCalledWith(
        "/patients/?page_size=100&search=UHID-1",
      ),
    );
    fireEvent.change(screen.getByLabelText("Patient"), {
      target: { value: "patient-1" },
    });
    fireEvent.change(screen.getByLabelText("Doctor"), {
      target: { value: "doctor-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Check availability" }));
    await screen.findByRole("option", { name: /10:00/ });
    fireEvent.change(screen.getByLabelText("Available slot"), {
      target: { value: "0" },
    });
    fireEvent.change(screen.getByLabelText("Granted consent"), {
      target: { value: "consent-1" },
    });
    fireEvent.change(screen.getByLabelText("Reason for consultation"), {
      target: { value: "Synthetic test reason" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Request appointment" }),
    );
    await screen.findByText(
      "This time slot is already booked. Please choose another available slot.",
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Request appointment" }),
    );
    await screen.findByText("Booking request submitted. TEL-001 | CONFIRMED");
    await waitFor(() => {
      const calls = vi
        .mocked(apiClient.apiRequestLive)
        .mock.calls.filter(
          ([candidate]) => candidate === "/telemedicine/bookings/",
        );
      expect(calls).toHaveLength(2);
      expect(JSON.parse(String(calls[0]?.[1]?.body))).toMatchObject({
        patient_id: "patient-1",
        doctor_id: "doctor-1",
        department_id: "dept-1",
        consent_record_id: "consent-1",
        start_at: "2026-12-21T04:30:00Z",
        modality: "video",
        chief_complaint: "Synthetic test reason",
      });
      const firstKey = new Headers(calls[0]?.[1]?.headers).get(
        "Idempotency-Key",
      );
      expect(firstKey).toMatch(/^tel-booking-/);
      expect(new Headers(calls[1]?.[1]?.headers).get("Idempotency-Key")).toBe(
        firstKey,
      );
    });
  });

  it("creates a patient portal request without sending a patient identifier and shows the persisted request status", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path === "/appointments/doctors/?available_only=true&page_size=100")
        return envelope([doctor]) as never;
      if (path.startsWith("/telemedicine/consents/"))
        return envelope([consent]) as never;
      if (path.startsWith("/telemedicine/availability/"))
        return envelope({
          doctor_id: "doctor-1",
          doctor_name: "Dr Example",
          department_id: "dept-1",
          department_name: "General",
          date_ist: "2026-12-21",
          timezone: "Asia/Kolkata",
          slots: [{
            schedule_id: "schedule-1",
            start_at: "2026-12-21T04:30:00Z",
            end_at: "2026-12-21T05:00:00Z",
            start_ist: "10:00",
            end_ist: "10:30",
            status: "available",
            remaining_capacity: 1,
          }],
        }) as never;
      if (path === "/telemedicine/bookings/")
        return envelope({ ...consultation, status: "requested" }) as never;
      return envelope([]) as never;
    });

    render(
      <TelemedicineWorkspace
        roleCode="R-14"
        language="en"
        effectivePermissions={[
          permission("availability", "view"),
          permission("consent", "view"),
          permission("consent", "create"),
          permission("booking", "create"),
        ]}
      />,
    );

    fireEvent.change(await screen.findByLabelText("Doctor"), { target: { value: "doctor-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Check availability" }));
    await screen.findByRole("option", { name: /10:00/ });
    fireEvent.change(screen.getByLabelText("Available slot"), { target: { value: "0" } });
    fireEvent.change(screen.getByLabelText("Granted consent"), { target: { value: "consent-1" } });
    fireEvent.change(screen.getByLabelText("Reason for consultation"), {
      target: { value: "Synthetic self-scope test" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Request appointment" }));

    expect(await screen.findByText("Booking request submitted. TEL-001 | REQUESTED")).toBeInTheDocument();
    const bookingCall = vi.mocked(apiClient.apiRequestLive).mock.calls.find(
      ([path]) => path === "/telemedicine/bookings/",
    );
    expect(bookingCall).toBeDefined();
    expect(JSON.parse(String(bookingCall?.[1]?.body))).not.toHaveProperty("patient_id");
  });

  it("hides clinical writes without permission while retaining authorized session reads and join access", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) =>
      path === `/telemedicine/sessions/${consultation.id}/`
        ? (envelope(consultation) as never)
        : path.startsWith("/telemedicine/sessions/")
        ? (envelope([consultation]) as never)
        : (envelope([]) as never),
    );
    render(
      <TelemedicineWorkspace
        roleCode="R-03"
        language="en"
        effectivePermissions={[permission("session", "view")]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Consultations" }));
    await screen.findByText("TEL-001");
    fireEvent.click(screen.getByRole("button", { name: /TEL-001/ }));
    expect(
      screen.queryByRole("button", { name: "Start consultation" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Clinical documentation" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Request secure session access" }),
    ).not.toBeInTheDocument();
  });

  it("keeps phone start unavailable without a phone contract and does not call the video start endpoint", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) =>
      path.startsWith("/telemedicine/sessions/?")
        ? (envelope([consultation]) as never)
        : (envelope([]) as never),
    );
    render(
      <TelemedicineWorkspace
        roleCode="R-03"
        language="en"
        effectivePermissions={[
          permission("session", "view"),
          permission("session", "create"),
        ]}
      />,
    );
    await screen.findByText("TEL-001");
    fireEvent.click(screen.getByRole("button", { name: /TEL-001/ }));
    expect(screen.getByRole("button", { name: "Start Telemedicine" })).toBeDisabled();
    expect(screen.getByText(/manual telephone start is awaiting hospital approval/i)).toBeInTheDocument();
    expect(screen.getByText(/patient identity and current consent must be verified/i)).toBeInTheDocument();
    expect(apiClient.apiRequestLive).not.toHaveBeenCalledWith(
      "/telemedicine/sessions/consultation-1/start/",
      expect.anything(),
    );
  });

  it("shows only assigned confirmed Doctor consultations and never shows Doctor booking controls", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path.startsWith("/telemedicine/consents/?")) return envelope([consent]) as never;
      if (path === `/telemedicine/sessions/${consultation.id}/`)
        return envelope({ ...consultation, patient_phone: "+919876543210" }) as never;
      if (path.startsWith("/telemedicine/sessions/?"))
        return envelope([
            consultation,
            { ...consultation, id: "requested-1", consultation_number: "TEL-REQUESTED", status: "requested" },
          ]) as never;
      return envelope([]) as never;
    });
    render(
      <TelemedicineWorkspace
        roleCode="R-03"
        language="en"
        effectivePermissions={[
          permission("booking", "create"),
          permission("availability", "view"),
          permission("consent", "view"),
          permission("session", "view"),
        ]}
      />,
    );
    expect(await screen.findByRole("heading", { name: "Consultations" })).toBeInTheDocument();
    expect(screen.getByText("TEL-001")).toBeInTheDocument();
    expect(screen.queryByText("TEL-REQUESTED")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Availability & booking" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Doctor")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Search patient by UHID")).not.toBeInTheDocument();
    expect(apiClient.apiRequestLive).not.toHaveBeenCalledWith("/appointments/doctors/?available_only=true&page_size=100");
    expect(apiClient.apiRequestLive).not.toHaveBeenCalledWith("/patients/?page_size=100");
    fireEvent.click(screen.getByRole("button", { name: /TEL-001/ }));
    expect(await screen.findByRole("link", { name: "+919876543210" })).toHaveAttribute("href", "tel:+919876543210");
    expect(await screen.findByText(/Consent type: telemedicine · captured/)).toBeInTheDocument();
    expect(apiClient.apiRequestLive).toHaveBeenCalledWith("/telemedicine/consents/?patient_id=patient-1&page_size=100");
  });

  it("loads completed Doctor history through the assigned-session API", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path === "/telemedicine/sessions/?status=completed&page_size=100")
        return envelope([{ ...consultation, status: "completed" }]) as never;
      if (path.startsWith("/telemedicine/sessions/?")) return envelope([]) as never;
      return envelope([]) as never;
    });
    render(
      <TelemedicineWorkspace
        roleCode="R-03"
        language="en"
        effectivePermissions={[permission("session", "view")]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Telemedicine history" }));
    expect(await screen.findByText("TEL-001")).toBeInTheDocument();
    expect(apiClient.apiRequestLive).toHaveBeenCalledWith(
      "/telemedicine/sessions/?status=completed&page_size=100",
    );
    expect(apiClient.apiRequestLive).not.toHaveBeenCalledWith(
      "/telemedicine/history/?page_size=100",
    );
  });

  it("shows patient account linkage guidance when the secured API reports no linked patient profile", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path.startsWith("/telemedicine/sessions/?"))
        throw {
          error: {
            code: "AUTH_PERMISSION_DENIED",
            message: "No active patient profile is linked to this account.",
          },
        };
      return envelope([]) as never;
    });
    render(
      <TelemedicineWorkspace
        roleCode="R-14"
        language="en"
        effectivePermissions={[permission("booking", "create"), permission("session", "view")]}
      />,
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("Patient account linkage required.");
  });

  it("loads the linked OPD encounter and passes its patient and encounter identity to the shared prescription panel", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path === `/telemedicine/sessions/${linkedConsultation.id}/`)
        return envelope(linkedConsultation) as never;
      return path.startsWith("/telemedicine/sessions/?")
        ? (envelope([linkedConsultation]) as never)
        : (envelope([]) as never);
    });
    const opdRequest = vi
      .spyOn(apiClient, "apiRequest")
      .mockResolvedValue(envelope(encounter) as never);
    render(
      <TelemedicineWorkspace
        roleCode="R-03"
        language="en"
        effectivePermissions={[
          permission("session", "view"),
          permission("prescription", "create"),
        ]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Consultations" }));
    fireEvent.click(await screen.findByRole("button", { name: /TEL-001/ }));
    expect(await screen.findByTestId("tel-prescription-panel")).toHaveTextContent(
      "encounter-1|patient-1",
    );
    expect(opdRequest).toHaveBeenCalledWith("/opd/encounters/encounter-1/");
  });

  it("keeps patient portal context self-scoped and does not load the staff patient directory", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) =>
      path === "/appointments/doctors/?available_only=true&page_size=100"
        ? (envelope([doctor]) as never)
        : (envelope([]) as never),
    );
    render(
      <TelemedicineWorkspace
        roleCode="R-14"
        language="en"
        effectivePermissions={[
          permission("availability", "view"),
          permission("consent", "view"),
          permission("consent", "create"),
          permission("booking", "create"),
        ]}
      />,
    );
    await waitFor(() =>
      expect(screen.getByLabelText("Doctor")).toBeInTheDocument(),
    );
    expect(screen.queryByLabelText("Patient")).not.toBeInTheDocument();
    expect(apiClient.apiRequestLive).not.toHaveBeenCalledWith(
      "/patients/?page_size=100",
    );
    expect(apiClient.apiRequestLive).toHaveBeenCalledWith(
      "/telemedicine/consents/?page_size=100",
    );
  });
});
