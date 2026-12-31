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
  it("validates expiry dates and renders hospital payer and expiry totals", async () => {
    const run = vi.spyOn(insuranceApi, "getInsuranceClaimStatusReport").mockResolvedValue({
      hospital_id: "test", total_claims: 1, claimed_amount: "11.00", approved_amount: "10.00",
      settled_amount: "9.00", receivable_amount: "1.00", by_status: [], by_tpa: [],
      by_insurer: [{id: "i", name: "Demo insurer", count: 1, claimed: "11.00",
        settled: "9.00", outstanding: "1.00", disallowed: "1.00"}],
      policy_expiries: [{valid_to: "2026-04-30", status: "active", count: 2}],
    });
    render(<InsuranceWorkspace activeTab="Overview" language="en" onNavigateTab={() => {}} />);
    const button = await screen.findByRole("button", {name: "Run hospital claims report"});
    fireEvent.change(screen.getByLabelText("From"), {target: {value: "2026-04-01"}});
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Through"), {target: {value: "2026-04-30"}});
    fireEvent.click(button);
    expect(await screen.findByText("Demo insurer")).toBeInTheDocument();
    expect(screen.getByText("2026-04-30 / active / 2")).toBeInTheDocument();
    expect(run).toHaveBeenCalledWith({expiry_from: "2026-04-01", expiry_to: "2026-04-30"});
  });

  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(insuranceApi, "listInsuranceClaims").mockResolvedValue([claim]);
    vi.spyOn(insuranceApi, "listInsurancePreAuthorizations").mockResolvedValue([preauth]);
    vi.spyOn(insuranceApi, "getInsuranceClaim").mockResolvedValue(claim);
  });

  it("shows the outstanding payer shortfall without changing the invoice", async () => {
    vi.spyOn(insuranceApi, "getInsuranceClaimReconciliation").mockResolvedValue({
      claim_number: claim.claim_number, invoice_number: claim.invoice_number, currency: "INR",
      invoice_status: "final", claim_status: "settled", invoice_net_amount: "9800.00",
      invoice_balance_due: "100.00", net_patient_payments: "0.00", patient_copay_amount: "0.00",
      copay_collected_amount: "0.00", copay_outstanding: "0.00", approved_amount: "9700.00",
      settled_amount: "9700.00", tds_deducted_amount: "0.00", disallowed_amount: "100.00",
      insurer_receivable_outstanding: "0.00", residual_unreconciled_balance: "100.00",
      reconciliation_status: "shortfall_or_pending_bil_adjustment",
    });
    render(<InsuranceWorkspace activeTab="Claims" language="en" onNavigateTab={() => {}} />);
    fireEvent.click(await screen.findByRole("button", {name: claim.claim_number}));
    fireEvent.click(await screen.findByRole("button", {name: "Reconcile with invoice"}));
    expect(await screen.findByText(/Review the shortfall/)).toBeInTheDocument();
    expect(insuranceApi.getInsuranceClaimReconciliation).toHaveBeenCalledWith(claim.id);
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
