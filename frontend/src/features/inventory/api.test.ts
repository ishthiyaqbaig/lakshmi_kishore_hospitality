import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/api/client", () => ({ apiRequestLive: vi.fn(() => Promise.resolve({ data: {} })) }));

import { apiRequestLive } from "@/lib/api/client";
import { approveIssueRequest, cancelIssueRequest, rejectIssueRequest, activateVerification, requestVerificationRecount, reviewVerification } from "./api";

describe("inventory request decisions", () => {
  it("posts approval with an idempotency key", async () => {
    await approveIssueRequest("request-1", { note: "reviewed" }, "key-1");
    expect(apiRequestLive).toHaveBeenCalledWith("/inventory/requests/request-1/approve/", expect.objectContaining({ method: "POST", headers: { "Idempotency-Key": "key-1" } }));
  });
  it("posts rejection reason with an idempotency key", async () => {
    await rejectIssueRequest("request-1", "not required", "key-2");
    expect(apiRequestLive).toHaveBeenCalledWith("/inventory/requests/request-1/reject/", expect.objectContaining({ method: "POST", headers: { "Idempotency-Key": "key-2" } }));
  });
  it("posts cancellation reason with an idempotency key", async () => {
    await cancelIssueRequest("request-1", "no longer needed", "key-2b");
    expect(apiRequestLive).toHaveBeenCalledWith("/inventory/requests/request-1/cancel/", expect.objectContaining({ method: "POST", headers: { "Idempotency-Key": "key-2b" } }));
  });
  it("uses canonical lifecycle endpoints with an idempotency key", async () => {
    await activateVerification("verification-1", "key-3");
    await requestVerificationRecount("verification-1", "recount stock", "key-4");
    await reviewVerification("verification-1", { approve: true }, "key-5");
    expect(apiRequestLive).toHaveBeenCalledWith("/inventory/verifications/verification-1/activate/", expect.objectContaining({ headers: { "Idempotency-Key": "key-3" } }));
    expect(apiRequestLive).toHaveBeenCalledWith("/inventory/verifications/verification-1/request-recount/", expect.objectContaining({ headers: { "Idempotency-Key": "key-4" } }));
    expect(apiRequestLive).toHaveBeenCalledWith("/inventory/verifications/verification-1/review/", expect.objectContaining({ headers: { "Idempotency-Key": "key-5" } }));
  });
});
