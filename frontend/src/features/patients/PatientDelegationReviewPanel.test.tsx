import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PatientDelegationReviewPanel } from "./PatientDelegationReviewPanel";

function response(data: unknown, status = 200) {
  return new Response(JSON.stringify({ data, meta: { request_id: null, timestamp: "", pagination: { page: 1, page_size: 50, count: 1, total_pages: 1 } } }), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("PatientDelegationReviewPanel", () => {
  afterEach(() => vi.restoreAllMocks());

  it("loads scoped pending requests and approves through the authorized FR-POR endpoint", async () => {
    const request = {
      id: "delegation-1", patient: "patient-1", patient_uhid: "NC-1", patient_name: "Example Patient",
      guardian_user: "guardian-1", guardian_username: "guardian@example.test", guardian_record: null,
      relationship: "parent", verification_status: "pending", status: "pending_consent",
      scope_clinical: true, scope_appointments: true, scope_billing: false, valid_until: null,
      created_at: "2026-12-17T10:00:00Z",
    };
    const fetch = vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(response([request]))
      .mockResolvedValueOnce(response({ ...request, status: "active" }))
      .mockResolvedValueOnce(response([]));
    const onUpdated = vi.fn().mockResolvedValue(undefined);
    render(<PatientDelegationReviewPanel patientId="patient-1" guardians={[]} onUpdated={onUpdated} />);
    fireEvent.click(screen.getByRole("button", { name: /Load pending requests/i }));
    expect(await screen.findByText("guardian@example.test")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/Witness name/i), { target: { value: "Reception Desk" } });
    fireEvent.click(screen.getByRole("button", { name: /Verify and approve/i }));
    await waitFor(() => expect(onUpdated).toHaveBeenCalledOnce());
    expect(String(fetch.mock.calls[0][0])).toContain("patient_id=patient-1");
    expect(String(fetch.mock.calls[1][0])).toContain("/patients/delegations/delegation-1/verify/");
    expect(JSON.parse(String(fetch.mock.calls[1][1]?.body))).toMatchObject({ decision: "approve", witness_name: "Reception Desk" });
  });
});
