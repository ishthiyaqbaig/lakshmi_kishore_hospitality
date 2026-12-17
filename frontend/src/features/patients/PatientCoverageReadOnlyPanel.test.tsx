import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PatientCoverageReadOnlyPanel } from "./PatientCoverageReadOnlyPanel";

function response(data: unknown) {
  return new Response(JSON.stringify({ data, meta: { pagination: { page: 1, page_size: 50, count: 1, total_pages: 1 } } }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

describe("PatientCoverageReadOnlyPanel", () => {
  afterEach(() => vi.restoreAllMocks());

  it("reads the patient-scoped INS/GOV endpoints and labels them as informational", async () => {
    const fetch = vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(response([{ id: "i1", eligibility_number: "EL-1", policy_number: "POL-1", verification_mode: "staff_documented", eligibility_status: "documented_unverified", is_coverage_approved: false, checked_at: "2026-12-01" }]))
      .mockResolvedValueOnce(response([{ id: "g1", beneficiary_record_number: "GB-1", scheme_code: "SCHEME-1", verification_status: "documented_unverified", is_eligibility_verified: false, valid_from: "2026-01-01", valid_to: "2026-12-31", checked_at: "2026-12-01" }]));
    render(<PatientCoverageReadOnlyPanel patientId="patient-1" />);
    fireEvent.click(screen.getByRole("button", { name: "Load records" }));
    expect(await screen.findByText("POL-1")).toBeInTheDocument();
    expect(screen.getByText("SCHEME-1")).toBeInTheDocument();
    expect(screen.getByText(/not an eligibility guarantee/i)).toBeInTheDocument();
    expect(String(fetch.mock.calls[0][0])).toContain("patient_id=patient-1");
    expect(String(fetch.mock.calls[0][0])).toContain("/insurance/eligibilities/");
    expect(String(fetch.mock.calls[1][0])).toContain("/government-schemes/beneficiaries/");
  });
});
