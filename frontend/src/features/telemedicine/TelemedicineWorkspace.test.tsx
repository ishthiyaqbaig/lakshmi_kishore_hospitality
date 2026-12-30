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
      if (path === "/patient/doctors/?page_size=100")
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
    expect(screen.queryByRole("button", { name: "Assigned queue" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "All" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Completed" })).toBeInTheDocument();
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

  it("requires phone identity verification before Start Telemedicine, then unlocks clinical actions in_session", async () => {
    let started = false;
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path === `/telemedicine/sessions/${consultation.id}/`)
        return envelope({
          ...(started ? { ...linkedConsultation, status: "in_session" } : consultation),
          patient_phone: "+919876543210",
        }) as never;
      if (path === `/telemedicine/sessions/${consultation.id}/start/`) {
        started = true;
        return envelope({ ...linkedConsultation, status: "in_session" }) as never;
      }
      if (path.startsWith("/telemedicine/sessions/?"))
        return envelope([
          started ? { ...linkedConsultation, status: "in_session" } : consultation,
        ]) as never;
      return envelope([]) as never;
    });
    vi.spyOn(apiClient, "apiRequest").mockResolvedValue(envelope(encounter) as never);
    render(
      <TelemedicineWorkspace
        roleCode="R-03"
        language="en"
        effectivePermissions={[
          permission("session", "view"),
          permission("session", "create"),
          permission("clinical_note", "create"),
          permission("prescription", "create"),
        ]}
      />,
    );
    await screen.findByText("TEL-001");
    expect(screen.queryByRole("button", { name: "Assigned queue" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "All" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Completed" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /TEL-001/ }));
    const phoneLinks = await screen.findAllByRole("link", { name: "+919876543210" });
    expect(phoneLinks[0]).toHaveAttribute("href", "tel:+919876543210");
    const startBtn = screen.getByRole("button", { name: "Start Telemedicine" });
    expect(startBtn).toBeDisabled();
    fireEvent.click(screen.getByLabelText(/I verified patient identity and active telemedicine consent/i));
    expect(startBtn).toBeEnabled();
    fireEvent.click(startBtn);
    expect(await screen.findByText("Telemedicine consultation started.")).toBeInTheDocument();
    expect(await screen.findByText("Clinical documentation")).toBeInTheDocument();
    expect(await screen.findByTestId("tel-prescription-panel")).toBeInTheDocument();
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
    const phoneLinks = await screen.findAllByRole("link", { name: "+919876543210" });
    expect(phoneLinks[0]).toHaveAttribute("href", "tel:+919876543210");
    expect(await screen.findByText(/Consent type: telemedicine · captured/)).toBeInTheDocument();
    expect(apiClient.apiRequestLive).toHaveBeenCalledWith("/telemedicine/consents/?patient_id=patient-1&page_size=100");
  });

  it("loads completed and cancelled Doctor history through assigned-session API and excludes active consultations", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path === "/telemedicine/sessions/?status=completed&page_size=100")
        return envelope([
          { ...consultation, id: "c-done", consultation_number: "TEL-DONE", status: "completed", ended_at: "2026-12-29T10:30:00Z" },
        ]) as never;
      if (path === "/telemedicine/sessions/?status=cancelled&page_size=100")
        return envelope([
          { ...consultation, id: "c-canc", consultation_number: "TEL-CANC", status: "cancelled", appointment_start_at: "2026-12-29T11:00:00Z" },
          { ...consultation, id: "c-actv", consultation_number: "TEL-ACTV", status: "in_session" },
        ]) as never;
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
    expect(await screen.findByText("TEL-DONE")).toBeInTheDocument();
    expect(screen.getByText("TEL-CANC")).toBeInTheDocument();
    expect(screen.getByText("completed")).toBeInTheDocument();
    expect(screen.getByText("cancelled")).toBeInTheDocument();
    expect(screen.queryByText("TEL-ACTV")).not.toBeInTheDocument();
    expect(apiClient.apiRequestLive).toHaveBeenCalledWith(
      "/telemedicine/sessions/?status=completed&page_size=100",
    );
    expect(apiClient.apiRequestLive).toHaveBeenCalledWith(
      "/telemedicine/sessions/?status=cancelled&page_size=100",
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
      path === "/patient/doctors/?page_size=100"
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
    expect(apiClient.apiRequestLive).toHaveBeenCalledWith(
      "/patient/doctors/?page_size=100",
    );
    expect(apiClient.apiRequestLive).not.toHaveBeenCalledWith(
      "/appointments/doctors/?available_only=true&page_size=100",
    );
    expect(apiClient.apiRequestLive).not.toHaveBeenCalledWith(
      "/patients/?page_size=100",
    );
    expect(apiClient.apiRequestLive).toHaveBeenCalledWith(
      "/telemedicine/consents/?page_size=100",
    );
  });

  it("verifies Reception consent record/withdraw, approval, cancellation and history buttons", async () => {
    let sessionsList = [{ ...consultation, status: "requested" }];
    let consentsList = [consent];
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path, options) => {
      if (path === "/patients/?page_size=100")
        return envelope([
          { id: "patient-1", uhid: "UHID-1", full_name: "Synthetic Patient" },
        ]) as never;
      if (path === "/appointments/doctors/?available_only=true&page_size=100")
        return envelope([doctor]) as never;
      if (path === "/telemedicine/consents/" && options?.method === "POST") {
        const created = { ...consent, id: "consent-new" };
        consentsList = [created, ...consentsList];
        return envelope(created) as never;
      }
      if (path.startsWith("/telemedicine/consents/") && path.endsWith("/withdraw/")) {
        throw new Error("Consent withdrawal denied");
      }
      if (path.startsWith("/telemedicine/consents/"))
        return envelope(consentsList) as never;
      if (path === "/telemedicine/sessions/?status=completed&page_size=100")
        return envelope([{ ...consultation, status: "completed" }]) as never;
      if (path.startsWith("/telemedicine/sessions/"))
        return envelope(sessionsList) as never;
      if (path === "/telemedicine/bookings/consultation-1/approve/") {
        sessionsList = [{ ...consultation, status: "confirmed" }];
        return envelope(sessionsList[0]) as never;
      }
      if (path === "/telemedicine/sessions/consultation-1/cancel/") {
        sessionsList = [{ ...consultation, status: "cancelled" }];
        return envelope(sessionsList[0]) as never;
      }
      if (path.startsWith("/telemedicine/history/"))
        return envelope([{ ...consultation, status: "completed" }]) as never;
      return envelope([]) as never;
    });

    render(
      <TelemedicineWorkspace
        roleCode="R-05"
        language="en"
        effectivePermissions={[
          ...permissions,
          permission("booking", "approve"),
          permission("booking", "update"),
        ]}
      />,
    );

    await screen.findByRole("option", { name: /Synthetic Patient/ });
    // Staff History without selected patient queries completed + cancelled sessions (avoids 400 on /history/)
    fireEvent.click(screen.getByRole("button", { name: "Telemedicine history" }));
    await waitFor(() => {
      expect(apiClient.apiRequestLive).toHaveBeenCalledWith(
        "/telemedicine/sessions/?status=completed&page_size=100",
      );
      expect(apiClient.apiRequestLive).toHaveBeenCalledWith(
        "/telemedicine/sessions/?status=cancelled&page_size=100",
      );
    });
    fireEvent.click(screen.getByRole("button", { name: "Availability & booking" }));
    fireEvent.change(screen.getByLabelText("Patient"), { target: { value: "patient-1" } });

    // Record consent button works and auto-selects newly created consent
    fireEvent.click(screen.getByRole("button", { name: "Record consent" }));
    expect(await screen.findByText("Consent recorded.")).toBeInTheDocument();

    // Failed withdraw keeps withdrawal input open instead of swallowing state
    fireEvent.click(screen.getAllByRole("button", { name: "Withdraw" })[0]);
    fireEvent.change(screen.getByLabelText("Withdrawal reason"), {
      target: { value: "Patient revoked" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm withdrawal" }));
    expect(await screen.findByText("Consent withdrawal denied")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel withdrawal" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel withdrawal" }));

    // Consultations: Approve requested session, verify Request secure session access hidden for non-rural, then Cancel
    fireEvent.click(screen.getByRole("button", { name: "Consultations" }));
    fireEvent.click(await screen.findByRole("button", { name: "Approve TEL-001" }));
    expect(await screen.findByText("Approval submitted for TEL-001.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /TEL-001/ }));
    expect(screen.queryByRole("button", { name: "Request secure session access" })).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Cancellation reason"), {
      target: { value: "Doctor rescheduled" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Cancel consultation" }));
    expect(await screen.findByText("Consultation cancelled.")).toBeInTheDocument();

    // History with selected patient calls longitudinal history endpoint
    fireEvent.click(screen.getByRole("button", { name: "Telemedicine history" }));
    await waitFor(() =>
      expect(apiClient.apiRequestLive).toHaveBeenCalledWith(
        "/telemedicine/history/?patient_id=patient-1&page_size=100",
      ),
    );
  });

  it("verifies Patient secure session access only for active sessions and Doctor clinical action buttons", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path === "/patient/doctors/?page_size=100") return envelope([doctor]) as never;
      if (path === `/telemedicine/sessions/${linkedConsultation.id}/`)
        return envelope(linkedConsultation) as never;
      if (path.endsWith("/join-token/"))
        return envelope({ participant_token: "ephemeral-token" }) as never;
      if (path.endsWith("/clinical-note/")) return envelope({ id: "note-1" }) as never;
      if (path.endsWith("/follow-up/"))
        return envelope({ follow_up_date: "2027-01-10", status: "scheduled" }) as never;
      if (path.endsWith("/complete/"))
        return envelope({ ...linkedConsultation, status: "completed" }) as never;
      if (path.startsWith("/telemedicine/sessions/"))
        return envelope([
          linkedConsultation,
          { ...consultation, id: "consultation-2", consultation_number: "TEL-002" },
        ]) as never;
      return envelope([]) as never;
    });
    vi.spyOn(apiClient, "apiRequest").mockResolvedValue(envelope(encounter) as never);

    // Patient (R-14) active session join button
    const patientRender = render(
      <TelemedicineWorkspace
        roleCode="R-14"
        language="en"
        effectivePermissions={[
          permission("availability", "view"),
          permission("consent", "view"),
          permission("booking", "create"),
          permission("session", "view"),
        ]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Consultations" }));
    // Confirmed consultation TEL-002 hides join button; active TEL-001 enables it
    fireEvent.click(await screen.findByRole("button", { name: /TEL-002/ }));
    expect(screen.queryByRole("button", { name: "Request secure session access" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /TEL-001/ }));
    fireEvent.click(screen.getByRole("button", { name: "Request secure session access" }));
    expect(await screen.findByText(/The provider returned a participant credential/)).toBeInTheDocument();
    patientRender.unmount();

    // Doctor (R-03) clinical note, follow-up guard and complete buttons
    render(
      <TelemedicineWorkspace
        roleCode="R-03"
        language="en"
        effectivePermissions={[
          permission("session", "view"),
          permission("session", "create"),
          permission("clinical_note", "create"),
          permission("prescription", "create"),
          permission("follow_up", "create"),
        ]}
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: /TEL-001/ }));

    fireEvent.change(screen.getByLabelText("Consultation note"), {
      target: { value: "Stable vitals on voice review." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save draft note" }));
    expect(await screen.findByText("Clinical note saved.")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Follow-up date"), {
      target: { value: "2027-01-10" },
    });
    // Under 3 chars instructions keeps both Save follow-up and Complete disabled
    fireEvent.change(screen.getByLabelText("Follow-up instructions"), {
      target: { value: "OK" },
    });
    expect(screen.getByRole("button", { name: "Save follow-up" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Follow-up instructions"), {
      target: { value: "Repeat BP review in 7 days" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save follow-up" }));
    expect(await screen.findByText("Persisted follow-up: 2027-01-10 · scheduled")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Clinical summary"), {
      target: { value: "Teleconsultation completed with advice." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Complete consultation" }));
    expect(await screen.findByText("Consultation completion submitted.")).toBeInTheDocument();
  });

  it("shows no registered patient found with Register patient in PAT action and renders queue filters", async () => {
    const onRegisterPatient = vi.fn();
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path === "/patients/?page_size=100") return envelope([]) as never;
      if (path.startsWith("/patients/?page_size=100&search=")) return envelope([]) as never;
      if (path === "/appointments/doctors/?available_only=true&page_size=100")
        return envelope([doctor]) as never;
      if (path.startsWith("/telemedicine/sessions/"))
        return envelope([
          { ...consultation, id: "c-req", consultation_number: "TEL-REQ", status: "requested" },
          { ...consultation, id: "c-conf", consultation_number: "TEL-WAIT", status: "confirmed" },
          { ...linkedConsultation, id: "c-prog", consultation_number: "TEL-LIVE", status: "in_progress" },
          { ...consultation, id: "c-done", consultation_number: "TEL-DONE", status: "completed" },
        ]) as never;
      return envelope([]) as never;
    });

    render(
      <TelemedicineWorkspace
        roleCode="R-05"
        language="en"
        effectivePermissions={[...permissions, permission("booking", "approve")]}
        onRegisterPatient={onRegisterPatient}
      />,
    );

    fireEvent.change(screen.getByLabelText("Search patient by UHID"), {
      target: { value: "UNKNOWN-99" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search patients" }));
    expect(
      await screen.findByText(/No registered patient found matching/i),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Register patient in PAT" }));
    expect(onRegisterPatient).toHaveBeenCalledWith("UNKNOWN-99");

    fireEvent.click(screen.getByRole("button", { name: "Consultations" }));
    expect(await screen.findByText("TEL-LIVE")).toBeInTheDocument();
    expect(screen.getByText("TEL-DONE")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ongoing" }));
    expect(screen.getByText("TEL-LIVE")).toBeInTheDocument();
    expect(screen.queryByText("TEL-DONE")).not.toBeInTheDocument();
  });

  it("shows completed and cancelled Patient and Reception patient-specific history while disabling actions on cancelled consultations", async () => {
    const cancelledConsultation = {
      ...consultation,
      id: "c-canc-1",
      consultation_number: "TEL-CANC-1",
      status: "cancelled",
    };
    const completedConsultation = {
      ...consultation,
      id: "c-done-1",
      consultation_number: "TEL-DONE-1",
      status: "completed",
      ended_at: "2026-12-29T12:00:00Z",
    };
    const activeConsultation = {
      ...consultation,
      id: "c-conf-1",
      consultation_number: "TEL-CONF-1",
      status: "confirmed",
    };

    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path === "/patient/doctors/?page_size=100") return envelope([doctor]) as never;
      if (path === "/telemedicine/history/?page_size=100")
        return envelope([completedConsultation, cancelledConsultation, activeConsultation]) as never;
      if (path === `/telemedicine/sessions/${cancelledConsultation.id}/`)
        return envelope(cancelledConsultation) as never;
      if (path.startsWith("/telemedicine/sessions/?"))
        return envelope([cancelledConsultation]) as never;
      return envelope([]) as never;
    });

    const { unmount } = render(
      <TelemedicineWorkspace
        roleCode="R-14"
        language="en"
        effectivePermissions={[permission("booking", "create"), permission("session", "view")]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Telemedicine history" }));
    expect(await screen.findByText("TEL-DONE-1")).toBeInTheDocument();
    expect(screen.getByText("TEL-CANC-1")).toBeInTheDocument();
    expect(screen.queryByText("TEL-CONF-1")).not.toBeInTheDocument();
    expect(apiClient.apiRequestLive).toHaveBeenCalledWith("/telemedicine/history/?page_size=100");
    unmount();

    // Reception patient-specific history preserves /telemedicine/history/?patient_id=... and terminal filtering
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path === "/patients/?page_size=100")
        return envelope([{ id: "patient-1", uhid: "UHID-1", full_name: "Synthetic Patient" }]) as never;
      if (path === "/appointments/doctors/?available_only=true&page_size=100")
        return envelope([doctor]) as never;
      if (path === "/telemedicine/history/?patient_id=patient-1&page_size=100")
        return envelope([completedConsultation, cancelledConsultation, activeConsultation]) as never;
      return envelope([]) as never;
    });
    const recRender = render(
      <TelemedicineWorkspace
        roleCode="R-05"
        language="en"
        effectivePermissions={[permission("booking", "view"), permission("booking", "create"), permission("session", "view")]}
      />,
    );
    await screen.findByRole("option", { name: /Synthetic Patient/ });
    fireEvent.change(screen.getByLabelText("Patient"), { target: { value: "patient-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Telemedicine history" }));
    expect(await screen.findByText("TEL-DONE-1")).toBeInTheDocument();
    expect(screen.getByText("TEL-CANC-1")).toBeInTheDocument();
    expect(screen.queryByText("TEL-CONF-1")).not.toBeInTheDocument();
    expect(apiClient.apiRequestLive).toHaveBeenCalledWith(
      "/telemedicine/history/?patient_id=patient-1&page_size=100",
    );
    recRender.unmount();

    // Doctor opening a cancelled consultation cannot start, edit clinical fields, or complete it
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path === `/telemedicine/sessions/${cancelledConsultation.id}/`)
        return envelope(cancelledConsultation) as never;
      if (path.startsWith("/telemedicine/sessions/?"))
        return envelope([cancelledConsultation]) as never;
      return envelope([]) as never;
    });
    render(
      <TelemedicineWorkspace
        roleCode="R-03"
        language="en"
        effectivePermissions={[
          permission("session", "view"),
          permission("session", "create"),
          permission("clinical_note", "create"),
          permission("prescription", "create"),
          permission("follow_up", "create"),
          permission("booking", "update"),
        ]}
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: /TEL-CANC-1/ }));
    expect(await screen.findByText("Status: cancelled")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start Telemedicine" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Consultation note")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Follow-up date")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel consultation" })).not.toBeInTheDocument();
    expect(screen.getByLabelText("Clinical summary")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Complete consultation" })).toBeDisabled();
  });
});
