import { afterEach, describe, expect, it, vi } from "vitest";

import * as client from "@/lib/api/client";
import {
  approveTelemedicineBooking,
  cancelTelemedicineSession,
  captureTelemedicineConsent,
  completeTelemedicineSession,
  createTelemedicineBooking,
  createTelemedicinePrescription,
  getTelemedicineAvailability,
  getTelemedicineHistory,
  listTelemedicineDoctors,
  recordTelemedicineClinicalNote,
  requestTelemedicineJoinToken,
  scheduleTelemedicineFollowUp,
  startTelemedicineSession,
  withdrawTelemedicineConsent,
} from "./api";

const envelope = <T>(data: T) => ({
  data,
  meta: {
    request_id: null,
    timestamp: "2026-12-20T00:00:00Z",
    pagination: null,
  },
  links: null,
});

describe("telemedicine API client", () => {
  afterEach(() => vi.restoreAllMocks());

  it("uses the canonical availability endpoint and query parameters", async () => {
    const request = vi
      .spyOn(client, "apiRequestLive")
      .mockResolvedValue(envelope({}) as never);
    await getTelemedicineAvailability({
      doctor_id: "doctor-1",
      date: "2026-12-21",
      department_id: "department-1",
    });
    expect(request).toHaveBeenCalledWith(
      "/telemedicine/availability/?doctor_id=doctor-1&date=2026-12-21&department_id=department-1",
    );
  });

  it("records explicit consent and preserves its idempotency key", async () => {
    const request = vi
      .spyOn(client, "apiRequestLive")
      .mockResolvedValue(envelope({}) as never);
    await captureTelemedicineConsent(
      {
        patient_id: "patient-1",
        consent_type: "telemedicine_assisted",
        witness_name: "Authorized witness",
      },
      "tel-consent-retry-key",
    );
    expect(request).toHaveBeenCalledWith("/telemedicine/consents/", {
      method: "POST",
      headers: { "Idempotency-Key": "tel-consent-retry-key" },
      body: JSON.stringify({
        patient_id: "patient-1",
        consent_type: "telemedicine_assisted",
        witness_name: "Authorized witness",
      }),
    });
  });

  it("submits the selected appointment slot and consent to the existing booking contract", async () => {
    const request = vi
      .spyOn(client, "apiRequestLive")
      .mockResolvedValue(envelope({}) as never);
    await createTelemedicineBooking(
      {
        patient_id: "patient-1",
        doctor_id: "doctor-1",
        department_id: "department-1",
        consent_record_id: "consent-1",
        start_at: "2026-12-21T04:30:00Z",
        end_at: "2026-12-21T05:00:00Z",
        modality: "video",
        chief_complaint: "Test",
      },
      "tel-booking-retry-key",
    );
    expect(request).toHaveBeenCalledWith("/telemedicine/bookings/", {
      method: "POST",
      headers: { "Idempotency-Key": "tel-booking-retry-key" },
      body: JSON.stringify({
        patient_id: "patient-1",
        doctor_id: "doctor-1",
        department_id: "department-1",
        consent_record_id: "consent-1",
        start_at: "2026-12-21T04:30:00Z",
        end_at: "2026-12-21T05:00:00Z",
        modality: "video",
        chief_complaint: "Test",
      }),
    });
  });

  it("requests session access through the protected join-token endpoint", async () => {
    const request = vi
      .spyOn(client, "apiRequestLive")
      .mockResolvedValue(envelope({}) as never);
    await requestTelemedicineJoinToken("consultation-1");
    expect(request).toHaveBeenCalledWith(
      "/telemedicine/sessions/consultation-1/join-token/",
      { method: "POST", body: "{}" },
    );
  });

  it("uses the approved booking, consent, cancellation, follow-up and history routes", async () => {
    const request = vi
      .spyOn(client, "apiRequestLive")
      .mockResolvedValue(envelope({}) as never);
    await approveTelemedicineBooking("consultation-1");
    await withdrawTelemedicineConsent(
      "consent-1",
      "Patient requested withdrawal",
    );
    await startTelemedicineSession("consultation-1");
    await cancelTelemedicineSession("consultation-1", "Patient unavailable");
    await scheduleTelemedicineFollowUp("consultation-1", {
      follow_up_date: "2026-12-28",
      instructions: "Review",
    });
    await getTelemedicineHistory({ patient_id: "patient-1" });
    expect(request).toHaveBeenNthCalledWith(
      1,
      "/telemedicine/bookings/consultation-1/approve/",
      { method: "POST", body: "{}" },
    );
    expect(request).toHaveBeenNthCalledWith(
      2,
      "/telemedicine/consents/consent-1/withdraw/",
      {
        method: "POST",
        body: JSON.stringify({
          withdrawal_reason: "Patient requested withdrawal",
        }),
      },
    );
    expect(request).toHaveBeenNthCalledWith(
      3,
      "/telemedicine/sessions/consultation-1/start/",
      { method: "POST", body: "{}" },
    );
    expect(request).toHaveBeenNthCalledWith(
      4,
      "/telemedicine/sessions/consultation-1/cancel/",
      {
        method: "POST",
        body: JSON.stringify({ reason: "Patient unavailable" }),
      },
    );
    expect(request).toHaveBeenNthCalledWith(
      5,
      "/telemedicine/sessions/consultation-1/follow-up/",
      {
        method: "POST",
        body: JSON.stringify({
          follow_up_date: "2026-12-28",
          instructions: "Review",
        }),
      },
    );
    expect(request).toHaveBeenNthCalledWith(
      6,
      "/telemedicine/history/?patient_id=patient-1&page_size=100",
    );
  });

  it("routes staff vs patient doctor discovery to their permitted endpoints", async () => {
    const request = vi
      .spyOn(client, "apiRequestLive")
      .mockResolvedValue(envelope([]) as never);
    await listTelemedicineDoctors();
    await listTelemedicineDoctors(true);
    expect(request).toHaveBeenNthCalledWith(
      1,
      "/appointments/doctors/?available_only=true&page_size=100",
    );
    expect(request).toHaveBeenNthCalledWith(
      2,
      "/patient/doctors/?page_size=100",
    );
  });

  it("sends clinical note, prescription and completion payloads through existing APIs", async () => {
    const request = vi
      .spyOn(client, "apiRequestLive")
      .mockResolvedValue(envelope({}) as never);
    await recordTelemedicineClinicalNote(
      "consultation-1",
      {
        note_type: "consultation",
        note_status: "draft",
        content: { assessment: "synthetic test" },
      },
      "tel-note-key",
    );
    await createTelemedicinePrescription(
      "consultation-1",
      {
        clinical_instructions: "Use as directed",
        items: [{ medicine_id: "medicine-1" }],
      },
      "tel-rx-key",
    );
    await completeTelemedicineSession(
      "consultation-1",
      { clinical_summary: "Complete", issue_billing_charge: true },
      "tel-complete-key",
    );
    expect(request).toHaveBeenNthCalledWith(
      1,
      "/telemedicine/sessions/consultation-1/clinical-note/",
      {
        method: "POST",
        headers: { "Idempotency-Key": "tel-note-key" },
        body: JSON.stringify({
          note_type: "consultation",
          note_status: "draft",
          content: { assessment: "synthetic test" },
        }),
      },
    );
    expect(request).toHaveBeenNthCalledWith(
      2,
      "/telemedicine/sessions/consultation-1/prescription/",
      {
        method: "POST",
        headers: { "Idempotency-Key": "tel-rx-key" },
        body: JSON.stringify({
          clinical_instructions: "Use as directed",
          items: [{ medicine_id: "medicine-1" }],
        }),
      },
    );
    expect(request).toHaveBeenNthCalledWith(
      3,
      "/telemedicine/sessions/consultation-1/complete/",
      {
        method: "POST",
        headers: { "Idempotency-Key": "tel-complete-key" },
        body: JSON.stringify({
          clinical_summary: "Complete",
          issue_billing_charge: true,
        }),
      },
    );
  });
});
