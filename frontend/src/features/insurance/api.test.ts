import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest } from "@/lib/api/client";
import {
  createInsuranceEligibility,
  createInsurancePolicy,
  createInsurer,
  createTpa,
  getInsuranceClaimStatusReport,
} from "./api";

vi.mock("@/lib/api/client", () => ({ apiRequest: vi.fn() }));

const requestMock = vi.mocked(apiRequest);

describe("Insurance setup API idempotency headers", () => {
  beforeEach(() => {
    requestMock.mockReset();
    requestMock.mockResolvedValue({ data: {} } as never);
  });

  it.each([
    ["insurer", createInsurer, { insurer_code: "TEST", name: "Test" }],
    ["TPA", createTpa, { tpa_code: "TEST-TPA", name: "Test TPA" }],
    ["policy", createInsurancePolicy, { patient_id: "patient-test" }],
    ["eligibility", createInsuranceEligibility, { patient_id: "patient-test" }],
  ])(
    "sends the required key for %s creation",
    async (_label, create, payload) => {
      const key = "test-insurance-setup-key";
      await create(payload as never, key);

      expect(requestMock).toHaveBeenCalledWith(
        expect.any(String),
        expect.objectContaining({
          method: "POST",
          headers: { "Idempotency-Key": key },
        }),
      );
    },
  );
});

describe("Insurance claim report API", () => {
  beforeEach(() => {
    requestMock.mockReset();
    requestMock.mockResolvedValue({ data: { claim_count: 0 } } as never);
  });

  it("sends only selected report filters to the hospital-scoped endpoint", async () => {
    await getInsuranceClaimStatusReport({
      insurer_id: "insurer-1",
      created_from: "2026-12-01",
    });

    expect(requestMock).toHaveBeenCalledWith(
      "/insurance/reports/claims/?insurer_id=insurer-1&created_from=2026-12-01",
    );
  });
});
