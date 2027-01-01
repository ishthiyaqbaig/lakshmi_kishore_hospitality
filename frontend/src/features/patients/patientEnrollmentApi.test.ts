import { beforeEach, describe, expect, it, vi } from "vitest";

const apiRequestLive = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api/client", () => ({
  apiRequest: vi.fn(),
  apiRequestLive,
}));

import { getPatientPortalEnrollmentStatusApi, requestPatientPortalEnrollmentApi } from "./api";

describe("Reception Patient Portal enrollment request API", () => {
  beforeEach(() => apiRequestLive.mockReset());

  it("uses the existing policy-gated PAT request route and idempotency contract", async () => {
    const request = {
      id: "request-1",
      patient_id: "patient-1",
      hospital_id: "hospital-1",
      state: "requested" as const,
      created: true,
      requested_at: "2026-12-30T10:00:00Z",
    };
    apiRequestLive.mockResolvedValue({ data: request });

    await expect(requestPatientPortalEnrollmentApi("patient-1", "enrollment-key")).resolves.toEqual(request);
    expect(apiRequestLive).toHaveBeenCalledWith("/patients/enrollments/", {
      method: "POST",
      headers: { "Idempotency-Key": "enrollment-key" },
      body: JSON.stringify({ patient_id: "patient-1" }),
    });
  });

  it("retrieves only the persisted status for the selected canonical Patient", async () => {
    const status = { state: "requested" as const, requested_at: "2026-12-30T10:00:00Z" };
    apiRequestLive.mockResolvedValue({ data: status });

    await expect(getPatientPortalEnrollmentStatusApi("00000000-0000-0000-0000-000000000001")).resolves.toEqual(status);
    expect(apiRequestLive).toHaveBeenCalledWith(
      "/patients/enrollments/?patient_id=00000000-0000-0000-0000-000000000001",
    );
  });
});
