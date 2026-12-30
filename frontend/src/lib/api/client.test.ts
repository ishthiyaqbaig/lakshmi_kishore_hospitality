import { afterEach, describe, expect, it, vi } from "vitest";
import { apiRequestLive } from "./client";

describe("apiRequestLive error normalization", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("normalizes non-JSON 404 HTML responses into an ApiErrorEnvelope", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response("<html><body>Not Found</body></html>", {
        status: 404,
        statusText: "Not Found",
        headers: { "Content-Type": "text/html" },
      }),
    );

    await expect(apiRequestLive("/auth/patient/enrollment/otp/request/")).rejects.toMatchObject({
      error: {
        code: "HTTP_404",
        message: "The requested service endpoint is unavailable on this server.",
      },
    });
  });

  it("preserves structured ApiErrorEnvelope payloads from JSON errors", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          error: {
            code: "PATIENT_ENROLLMENT_INVALID",
            message: "The enrollment code is invalid or expired.",
            details: null,
            request_id: null,
            retryable: false,
            field_errors: null,
          },
        }),
        { status: 400, headers: { "Content-Type": "application/json" } },
      ),
    );

    await expect(apiRequestLive("/auth/patient/enrollment/otp/verify/")).rejects.toMatchObject({
      error: {
        code: "PATIENT_ENROLLMENT_INVALID",
        message: "The enrollment code is invalid or expired.",
      },
    });
  });
});
