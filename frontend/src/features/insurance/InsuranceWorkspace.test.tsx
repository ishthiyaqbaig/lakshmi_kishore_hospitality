import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as insuranceApi from "./api";
import * as billingApi from "@/features/billing/api";
import { InsuranceWorkspace } from "./InsuranceWorkspace";
import type { InsuranceClaim, InsurancePreAuthorization } from "./types";
import type {
  InsuranceEligibility,
  InsurerMaster,
  PatientInsurancePolicy,
} from "./types";

const claim: InsuranceClaim = {
  id: "claim-1",
  claim_number: "INS-2026-001",
  patient: "patient-id",
  patient_uhid: "UHID-DEMO-001",
  policy: "policy-id",
  insurer: "insurer-id",
  insurer_code: "NORTHSTAR",
  tpa: null,
  admission: null,
  encounter: "encounter-id",
  invoice: "invoice-id",
  invoice_number: "INV-2026-009",
  preauth: "preauth-1",
  is_cashless: true,
  claimed_amount: "9800.00",
  approved_amount: "0.00",
  patient_copay_amount: "0.00",
  copay_collected_amount: "0.00",
  disallowed_amount: "0.00",
  settled_amount: "0.00",
  receivable_amount: "9800.00",
  status: "submitted",
  resubmission_count: 0,
  payer_claim_reference: "",
  rejection_reason: "",
  submitted_at: "2026-12-14T09:00:00Z",
  settled_at: null,
  version: 2,
  documents: [],
  history_events: [],
  settlement: null,
  created_at: "2026-12-13T09:00:00Z",
  updated_at: "2026-12-14T09:00:00Z",
};
const preauth: InsurancePreAuthorization = {
  id: "preauth-1",
  preauth_number: "PA-2026-001",
  patient: "patient-id",
  patient_uhid: "UHID-DEMO-001",
  policy: "policy-id",
  insurer: "insurer-id",
  insurer_code: "NORTHSTAR",
  tpa: null,
  admission: null,
  encounter: "encounter-id",
  eligibility_record: null,
  is_cashless_requested: true,
  requested_amount: "10000.00",
  approved_amount: "0.00",
  insurer_auth_reference: "",
  clinical_justification: "Synthetic preauthorization test record",
  status: "submitted",
  submitted_at: "2026-12-13T09:00:00Z",
  decided_at: null,
  decision_notes: "",
  version: 1,
  created_at: "2026-12-12T09:00:00Z",
  updated_at: "2026-12-13T09:00:00Z",
};

describe("InsuranceWorkspace", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(insuranceApi, "listInsuranceClaims").mockResolvedValue([claim]);
    vi.spyOn(insuranceApi, "listInsurancePreAuthorizations").mockResolvedValue([
      preauth,
    ]);
    vi.spyOn(insuranceApi, "getInsuranceClaim").mockResolvedValue(claim);
  });

  it("loads canonical claims and shows the invoice and preauthorization dependencies", async () => {
    render(
      <InsuranceWorkspace
        activeTab="Claims"
        language="en"
        onNavigateTab={() => {}}
      />,
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "INS-2026-001" }),
    );
    expect(await screen.findByText("INV-2026-009")).toBeInTheDocument();
    expect(screen.getByText("PA-2026-001 · Submitted")).toBeInTheDocument();
    expect(screen.getAllByText("₹9,800.00").length).toBeGreaterThan(0);
    await waitFor(() =>
      expect(insuranceApi.getInsuranceClaim).toHaveBeenCalledWith("claim-1"),
    );
  });

  it("shows preauthorization status from the hospital API without payer simulation controls", async () => {
    render(
      <InsuranceWorkspace
        activeTab="Authorizations"
        language="en"
        onNavigateTab={() => {}}
      />,
    );
    expect(await screen.findByText("PA-2026-001")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Record verified payer decision" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /No insurer is contacted and no payer response is invented/,
      ),
    ).toBeInTheDocument();
    expect(insuranceApi.listInsurancePreAuthorizations).toHaveBeenCalledOnce();
  });

  it("creates insurer masters through the hospital API and keeps external adapter fail-closed", async () => {
    vi.spyOn(insuranceApi, "listInsurers").mockResolvedValue([]);
    const create = vi.spyOn(insuranceApi, "createInsurer").mockResolvedValue({
      id: "insurer-1",
      insurer_code: "NORTHSTAR",
      name: "Northstar Health",
      insurer_type: "private_insurer",
      payer_category: "INSURANCE",
      irdai_registration_no: "",
      supports_cashless: true,
      contact_email: "",
      helpline_number: "",
      is_active: true,
    } satisfies InsurerMaster);
    render(
      <InsuranceWorkspace
        activeTab="Insurers"
        language="en"
        onNavigateTab={() => {}}
      />,
    );
    fireEvent.change(await screen.findByLabelText("Insurer code"), {
      target: { value: "northstar" },
    });
    fireEvent.change(screen.getByLabelText("Insurer name"), {
      target: { value: "Northstar Health" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save record" }));
    await waitFor(() =>
      expect(create).toHaveBeenCalledWith(
        expect.objectContaining({
          insurer_code: "northstar",
          name: "Northstar Health",
          external_adapter_key: "fail_closed",
          is_active: true,
        }),
        expect.any(String),
      ),
    );
  });

  it("shows eligibility as unapproved and records only documented evidence", async () => {
    const policy: PatientInsurancePolicy = {
      id: "policy-1",
      policy_record_number: "POL-1",
      patient: "patient-id",
      patient_uhid: "UHID-DEMO-001",
      insurer: "insurer-id",
      insurer_code: "NORTHSTAR",
      tpa: null,
      tpa_code: null,
      policy_number: "POLICY-1",
      member_id: "MEMBER-1",
      group_policy_name: "",
      plan_name: "",
      holder_relationship: "self",
      sum_insured: "100000.00",
      copay_percentage: "0.00",
      valid_from: "2026-01-01",
      valid_to: "2026-12-31",
      cashless_eligible: true,
      status: "active",
    };
    const eligibility: InsuranceEligibility = {
      id: "eligibility-1",
      eligibility_number: "ELG-1",
      patient: "patient-id",
      patient_uhid: "UHID-DEMO-001",
      policy: "policy-1",
      policy_number: "POLICY-1",
      verification_mode: "staff_documented",
      eligibility_status: "documented_unverified",
      is_coverage_approved: false,
      external_reference: "CARD-1",
      remarks: "Card sighted",
      checked_at: "2026-12-18T10:00:00Z",
    };
    vi.spyOn(insuranceApi, "listInsuranceEligibility").mockResolvedValue([
      eligibility,
    ]);
    vi.spyOn(insuranceApi, "listInsurancePolicies").mockResolvedValue([policy]);
    const create = vi
      .spyOn(insuranceApi, "createInsuranceEligibility")
      .mockResolvedValue(eligibility);
    render(
      <InsuranceWorkspace
        activeTab="Eligibility"
        language="en"
        onNavigateTab={() => {}}
      />,
    );
    expect(
      await screen.findByText(/Coverage not approved/),
    ).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Patient policy"), {
      target: { value: "policy-1" },
    });
    fireEvent.change(
      screen.getByLabelText("Reference from source document (optional)"),
      { target: { value: "CARD-1" } },
    );
    fireEvent.change(screen.getByLabelText("Remarks"), {
      target: { value: "Card sighted" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save record" }));
    await waitFor(() =>
      expect(create).toHaveBeenCalledWith(
        expect.objectContaining({
          policy_id: "policy-1",
          verification_mode: "staff_documented",
          eligibility_status: "documented_unverified",
        }),
        expect.any(String),
      ),
    );
  });

  it("records only explicit preauthorization payer values instead of assuming the requested amount", async () => {
    const action = vi
      .spyOn(insuranceApi, "runInsuranceAction")
      .mockResolvedValue({});
    vi.spyOn(window, "prompt")
      .mockReturnValueOnce("partially_approved")
      .mockReturnValueOnce("4200.00")
      .mockReturnValueOnce("AUTH-VERIFIED-42")
      .mockReturnValueOnce("Payer response reference received by staff");
    render(
      <InsuranceWorkspace
        activeTab="Authorizations"
        language="en"
        onNavigateTab={() => {}}
      />,
    );
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Record verified payer decision",
      }),
    );
    await waitFor(() =>
      expect(action).toHaveBeenCalledWith(
        "/insurance/preauths/preauth-1/decide/",
        expect.objectContaining({
          decision: "partially_approved",
          approved_amount: "4200.00",
          insurer_auth_reference: "AUTH-VERIFIED-42",
        }),
      ),
    );
  });

  it("creates a preauthorization draft with the selected patient policy and idempotency key", async () => {
    const policy: PatientInsurancePolicy = {
      id: "policy-1",
      policy_record_number: "POL-1",
      patient: "patient-id",
      patient_uhid: "UHID-DEMO-001",
      insurer: "insurer-id",
      insurer_code: "NORTHSTAR",
      tpa: null,
      tpa_code: null,
      policy_number: "POLICY-1",
      member_id: "MEMBER-1",
      group_policy_name: "",
      plan_name: "",
      holder_relationship: "self",
      sum_insured: "100000.00",
      copay_percentage: "0.00",
      valid_from: "2026-01-01",
      valid_to: "2026-12-31",
      cashless_eligible: true,
      status: "active",
    };
    vi.spyOn(insuranceApi, "listInsurancePolicies").mockResolvedValue([policy]);
    const create = vi
      .spyOn(insuranceApi, "createInsurancePreAuthorization")
      .mockResolvedValue(preauth);
    render(
      <InsuranceWorkspace
        activeTab="Authorizations"
        language="en"
        onNavigateTab={() => {}}
      />,
    );
    fireEvent.change(await screen.findByLabelText("Patient policy"), {
      target: { value: "policy-1" },
    });
    fireEvent.change(
      screen.getByLabelText("Requested amount from treatment estimate (INR)"),
      { target: { value: "7200.00" } },
    );
    fireEvent.change(
      screen.getByLabelText("Clinical justification (required)"),
      { target: { value: "Synthetic documented treatment estimate" } },
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Create pre-authorization draft" }),
    );
    await waitFor(() =>
      expect(create).toHaveBeenCalledWith(
        expect.objectContaining({
          patient_id: "patient-id",
          policy_id: "policy-1",
          requested_amount: "7200.00",
        }),
        expect.any(String),
      ),
    );
  });

  it("loads persisted invoice and insurer receivable reconciliation for a selected claim", async () => {
    const reconciliation = {
      claim_number: claim.claim_number,
      claim_status: "settled",
      invoice_number: claim.invoice_number,
      invoice_status: "part_paid",
      currency: "INR",
      invoice_net_amount: "9800.00",
      invoice_balance_due: "1200.00",
      net_patient_payments: "1000.00",
      patient_copay_amount: "0.00",
      copay_collected_amount: "0.00",
      copay_outstanding: "0.00",
      approved_amount: "8600.00",
      settled_amount: "8600.00",
      tds_deducted_amount: "0.00",
      disallowed_amount: "1200.00",
      insurer_receivable_outstanding: "0.00",
      residual_unreconciled_balance: "1200.00",
      reconciliation_status: "shortfall_or_pending_bil_adjustment",
    };
    const getReconciliation = vi
      .spyOn(insuranceApi, "getInsuranceClaimReconciliation")
      .mockResolvedValue(reconciliation);
    render(
      <InsuranceWorkspace
        activeTab="Claims"
        language="en"
        onNavigateTab={() => {}}
      />,
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "INS-2026-001" }),
    );
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Load invoice reconciliation",
      }),
    );
    expect(
      await screen.findByText(/shortfall_or_pending_bil_adjustment/),
    ).toBeInTheDocument();
    expect(screen.getAllByText("₹1,200.00")).toHaveLength(2);
    expect(getReconciliation).toHaveBeenCalledWith("claim-1");
  });

  it("creates a claim from the selected policy and canonical finalized Billing invoice", async () => {
    const policy: PatientInsurancePolicy = {
      id: "policy-1",
      policy_record_number: "POL-1",
      patient: "patient-id",
      patient_uhid: "UHID-DEMO-001",
      insurer: "insurer-id",
      insurer_code: "NORTHSTAR",
      tpa: null,
      tpa_code: null,
      policy_number: "POLICY-1",
      member_id: "MEMBER-1",
      group_policy_name: "",
      plan_name: "",
      holder_relationship: "self",
      sum_insured: "100000.00",
      copay_percentage: "0.00",
      valid_from: "2026-01-01",
      valid_to: "2026-12-31",
      cashless_eligible: true,
      status: "active",
    };
    vi.spyOn(insuranceApi, "listInsurancePolicies").mockResolvedValue([policy]);
    vi.spyOn(billingApi, "listBillingInvoices").mockResolvedValue([
      {
        id: "invoice-1",
        invoice_number: "INV-1",
        patient_id: "patient-id",
        encounter_id: null,
        admission_id: null,
        invoice_type: "OPD",
        gross_amount: "7200.00",
        discount_amount: "0.00",
        tax_amount: "0.00",
        net_amount: "7200.00",
        balance_due: "7200.00",
        currency: "INR",
        status: "final",
        finalized_at: "2026-12-18T10:00:00Z",
        created_at: "2026-12-18T10:00:00Z",
      },
    ]);
    const create = vi
      .spyOn(insuranceApi, "createInsuranceClaim")
      .mockResolvedValue(claim);
    render(
      <InsuranceWorkspace
        activeTab="Claims"
        language="en"
        onNavigateTab={() => {}}
      />,
    );
    fireEvent.change(await screen.findByLabelText("Patient insurance policy"), {
      target: { value: "policy-1" },
    });
    fireEvent.change(
      await screen.findByLabelText("Finalized Billing invoice"),
      { target: { value: "invoice-1" } },
    );
    fireEvent.change(
      screen.getByLabelText("Claim amount from payer documents (INR)"),
      { target: { value: "6500.00" } },
    );
    fireEvent.click(screen.getByRole("button", { name: "Create claim draft" }));
    await waitFor(() =>
      expect(create).toHaveBeenCalledWith(
        expect.objectContaining({
          patient_id: "patient-id",
          policy_id: "policy-1",
          invoice_id: "invoice-1",
          claimed_amount: "6500.00",
        }),
        expect.any(String),
      ),
    );
  });

  it("shows insurer receivables from the persisted insurance report endpoint", async () => {
    vi.spyOn(insuranceApi, "listInsuranceReceivables").mockResolvedValue([
      {
        insurer_id: "insurer-id",
        insurer_code: "NORTHSTAR",
        insurer_name: "Northstar Health",
        total_claims: 3,
        total_claimed_amount: "25000.00",
        total_approved_amount: "21000.00",
        total_settled_amount: "13000.00",
        total_receivable_outstanding: "8000.00",
        total_disallowed_amount: "4000.00",
      },
    ]);
    render(
      <InsuranceWorkspace
        activeTab="Receivables"
        language="en"
        onNavigateTab={() => {}}
      />,
    );
    expect(await screen.findByText("NORTHSTAR")).toBeInTheDocument();
    expect(screen.getByText("Outstanding ₹8000.00")).toBeInTheDocument();
  });
});
