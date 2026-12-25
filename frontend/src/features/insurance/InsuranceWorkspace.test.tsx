import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as insuranceApi from "./api";
import { InsuranceWorkspace } from "./InsuranceWorkspace";
import type { InsuranceClaim, InsurancePreAuthorization } from "./types";

const claim: InsuranceClaim = {
  id: "claim-1", claim_number: "INS-2026-001", patient: "patient-id", patient_uhid: "UHID-DEMO-001", policy: "policy-id", insurer: "insurer-id", insurer_code: "NORTHSTAR", tpa: null, admission: null, encounter: "encounter-id", invoice: "invoice-id", invoice_number: "INV-2026-009", preauth: "preauth-1", is_cashless: true, claimed_amount: "9800.00", approved_amount: "0.00", patient_copay_amount: "0.00", copay_collected_amount: "0.00", disallowed_amount: "0.00", settled_amount: "0.00", receivable_amount: "9800.00", status: "submitted", resubmission_count: 0, payer_claim_reference: "", rejection_reason: "", submitted_at: "2026-12-14T09:00:00Z", settled_at: null, version: 2, documents: [], history_events: [], settlement: null, created_at: "2026-12-13T09:00:00Z", updated_at: "2026-12-14T09:00:00Z",
};
const preauth: InsurancePreAuthorization = {
  id: "preauth-1", preauth_number: "PA-2026-001", patient: "patient-id", patient_uhid: "UHID-DEMO-001", policy: "policy-id", insurer: "insurer-id", insurer_code: "NORTHSTAR", tpa: null, admission: null, encounter: "encounter-id", eligibility_record: null, is_cashless_requested: true, requested_amount: "10000.00", approved_amount: "0.00", insurer_auth_reference: "", clinical_justification: "Synthetic preauthorization test record", status: "submitted", submitted_at: "2026-12-13T09:00:00Z", decided_at: null, decision_notes: "", version: 1, created_at: "2026-12-12T09:00:00Z", updated_at: "2026-12-13T09:00:00Z",
};

describe("InsuranceWorkspace", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(insuranceApi, "listInsuranceClaims").mockResolvedValue([claim]);
    vi.spyOn(insuranceApi, "listInsurancePreAuthorizations").mockResolvedValue([preauth]);
    vi.spyOn(insuranceApi, "getInsuranceClaim").mockResolvedValue(claim);
  });

  it("loads canonical claims and shows the invoice and preauthorization dependencies", async () => {
    render(<InsuranceWorkspace activeTab="Claims" language="en" onNavigateTab={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "INS-2026-001" }));
    expect(await screen.findByText("INV-2026-009")).toBeInTheDocument();
    expect(screen.getByText("PA-2026-001 · Submitted")).toBeInTheDocument();
    expect(screen.getAllByText("₹9,800.00").length).toBeGreaterThan(0);
    await waitFor(() => expect(insuranceApi.getInsuranceClaim).toHaveBeenCalledWith("claim-1"));
  });

  it("shows preauthorization status from the hospital API without payer simulation controls", async () => {
    render(<InsuranceWorkspace activeTab="Authorizations" language="en" onNavigateTab={() => {}} />);
    expect(await screen.findByText("PA-2026-001")).toBeInTheDocument();
    expect(screen.queryByText("Record payer response")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /record.*payer/i })).not.toBeInTheDocument();
    expect(insuranceApi.listInsurancePreAuthorizations).toHaveBeenCalledOnce();
  });
});
