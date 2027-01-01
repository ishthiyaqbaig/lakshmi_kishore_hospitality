import { beforeEach, describe, expect, it, vi } from "vitest";

const { apiRequestLive } = vi.hoisted(() => ({ apiRequestLive: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequestLive }));

import {
  getPatientPortalEnrollmentStatusApi,
  provisionPatientPortalAccountApi,
  requestPatientPortalEnrollmentApi,
} from "./api";

const meta = { request_id: null, timestamp: "2026-12-31T00:00:00Z", pagination: null };

describe("Patient Portal Reception enrollment API contracts", () => {
  beforeEach(() => apiRequestLive.mockReset());

  it("reads the canonical Patient request status without broadening patient scope", async () => {
    apiRequestLive.mockResolvedValue({ data: { enrollment_request_id: "request-1", state: "requested", requested_at: "2026-12-30T10:00:00Z" }, meta, links: null });
    await expect(getPatientPortalEnrollmentStatusApi("patient-1")).resolves.toEqual({
      enrollment_request_id: "request-1",
      state: "requested",
      requested_at: "2026-12-30T10:00:00Z",
    });
    expect(apiRequestLive).toHaveBeenCalledWith("/patients/enrollments/?patient_id=patient-1");
  });

  it("submits a Patient-scoped request with its idempotency key", async () => {
    apiRequestLive.mockResolvedValue({ data: { id: "request-1", patient_id: "patient-1", hospital_id: "hospital-1", state: "requested", created: true, requested_at: "2026-12-30T10:00:00Z" }, meta, links: null });
    await requestPatientPortalEnrollmentApi("patient-1", "request-key");
    expect(apiRequestLive).toHaveBeenCalledWith("/patients/enrollments/", {
      method: "POST",
      headers: { "Idempotency-Key": "request-key" },
      body: JSON.stringify({ patient_id: "patient-1" }),
    });
  });

  it("provisions only the selected enrollment request and returns the one-time credential", async () => {
    apiRequestLive.mockResolvedValue({ data: { enrollment_request_id: "request-1", patient_id: "patient-1", state: "activation_pending", username: "asha.rao2", activation_credential: "single-use", created: true }, meta, links: null });
    const result = await provisionPatientPortalAccountApi("request-1", "provision-key");
    expect(result.activation_credential).toBe("single-use");
    expect(apiRequestLive).toHaveBeenCalledWith("/patients/enrollments/request-1/provision/", {
      method: "POST",
      headers: { "Idempotency-Key": "provision-key" },
      body: JSON.stringify({}),
    });
  });
});
