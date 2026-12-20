import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { apiRequest } = vi.hoisted(() => ({ apiRequest: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequest }));
vi.mock("@/services/mock/provider", () => ({ isMockMode: false }));

import {
  downloadPatientCertificatePdf,
  downloadPatientDischargeSummaryPdf,
  getPatientPortalClinicalRecords,
  getPatientPortalConsultations,
  listPatientPortalDischargeSummaries,
  listPatientPortalFeedback,
  listPatientPortalFollowUpReminders,
  submitPatientPortalFeedback,
} from "./patientPortalApi";

describe("patient portal clinical API contracts", () => {
  beforeEach(() => {
    apiRequest.mockReset();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("reads clinical records and consultations from their registered endpoints", async () => {
    const clinical = {
      patient_id: "p-1",
      completed_encounters: [],
      allergies: [],
    };
    const consults = {
      patient_id: "p-1",
      opd_consultations: [],
      ipd_admissions: [],
    };
    apiRequest
      .mockResolvedValueOnce({ data: clinical })
      .mockResolvedValueOnce({ data: consults });
    await expect(getPatientPortalClinicalRecords()).resolves.toEqual(clinical);
    await expect(getPatientPortalConsultations()).resolves.toEqual(consults);
    expect(apiRequest).toHaveBeenNthCalledWith(1, "/patient/clinical-records/");
    expect(apiRequest).toHaveBeenNthCalledWith(2, "/patient/consultations/");
  });

  it("uses the backend pagination envelope for discharge summaries and feedback", async () => {
    apiRequest.mockResolvedValue({
      data: [],
      meta: { pagination: { count: 27 } },
    });
    await expect(listPatientPortalDischargeSummaries(2)).resolves.toEqual({
      items: [],
      totalCount: 27,
    });
    expect(apiRequest).toHaveBeenNthCalledWith(
      1,
      "/patient/discharge-summaries/?page=2&page_size=25",
    );
    await listPatientPortalFeedback(1);
    expect(apiRequest).toHaveBeenNthCalledWith(
      2,
      "/patient/feedback/?page=1&page_size=25",
    );
  });

  it("posts only supported feedback fields with the required idempotency header", async () => {
    const feedback = {
      id: "feedback-1",
      rating: 5,
      category: "general",
      comments: "Thanks",
    };
    apiRequest.mockResolvedValue({ data: feedback });
    await expect(
      submitPatientPortalFeedback(
        { rating: 5, category: "general", comments: "Thanks" },
        "por-feedback-test-key",
      ),
    ).resolves.toEqual(feedback);
    expect(apiRequest).toHaveBeenCalledWith("/patient/feedback/", {
      method: "POST",
      headers: { "Idempotency-Key": "por-feedback-test-key" },
      body: JSON.stringify({
        rating: 5,
        category: "general",
        comments: "Thanks",
      }),
    });
  });

  it("loads reminders from the real API instead of local mock data", async () => {
    const reminders = [
      {
        source: "opd_follow_up",
        reference_id: "followup-1",
        reference_number: "ENC-1",
        due_date: "2026-12-26",
        department_name: null,
        doctor_name: null,
        status: "scheduled",
        instructions: "Return for review.",
        overdue: false,
      },
    ];
    apiRequest.mockResolvedValue({ data: reminders });
    await expect(listPatientPortalFollowUpReminders()).resolves.toEqual(
      reminders,
    );
    expect(apiRequest).toHaveBeenCalledWith("/patient/follow-up-reminders/");
  });

  it("retrieves discharge PDFs through a credentialed private API request", async () => {
    const fetch = vi
      .fn()
      .mockResolvedValue({
        ok: true,
        blob: async () => new Blob(["private pdf"]),
      });
    vi.stubGlobal("fetch", fetch);
    await downloadPatientDischargeSummaryPdf("summary/1", false);
    expect(fetch).toHaveBeenCalledWith(
      "/api/v1/patient/discharge-summaries/summary%2F1/pdf/",
      {
        method: "GET",
        headers: { Accept: "application/pdf" },
        credentials: "include",
      },
    );
  });

  it("retrieves patient certificates through the credentialed certificate endpoint", async () => {
    const fetch = vi
      .fn()
      .mockResolvedValue({
        ok: true,
        blob: async () => new Blob(["certificate pdf"]),
      });
    vi.stubGlobal("fetch", fetch);
    await downloadPatientCertificatePdf("certificate-1", true);
    expect(fetch).toHaveBeenCalledWith(
      "/api/v1/patient/certificates/certificate-1/pdf/?download=1",
      {
        method: "GET",
        headers: { Accept: "application/pdf" },
        credentials: "include",
      },
    );
  });
});
