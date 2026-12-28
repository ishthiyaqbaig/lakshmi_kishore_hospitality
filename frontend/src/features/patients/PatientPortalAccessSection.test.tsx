import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "./patientPortalApi";
import { PatientPortalAccessSection } from "./PatientPortalAccessSection";

const active: api.PatientPortalDelegation = {
  id: "del-active",
  patient: "patient-dependent",
  patient_uhid: "NC-DEPENDENT-1",
  patient_name: "Dependent One",
  guardian_user: "guardian-user",
  guardian_username: "guardian",
  guardian_record: "guardian-record",
  consent_record: "consent-1",
  consent_status: "granted",
  relationship: "parent",
  verification_status: "verified",
  status: "active",
  scope_clinical: true,
  scope_appointments: false,
  scope_billing: false,
  valid_from: "2026-12-19T00:00:00Z",
  valid_until: "2027-12-19T00:00:00Z",
  verified_at: "2026-12-19T00:00:00Z",
  revoked_at: null,
  revocation_reason: "",
  created_at: "2026-12-19T00:00:00Z",
};

const pending: api.PatientPortalDelegation = {
  ...active,
  id: "del-pending",
  patient: "patient-self",
  patient_uhid: "NC-SELF-1",
  patient_name: "Self Patient",
  consent_record: null,
  consent_status: null,
  verification_status: "pending",
  status: "pending_consent",
  valid_until: null,
  verified_at: null,
  scope_clinical: false,
  scope_appointments: true,
};

function renderAccess(onSelectContext = vi.fn()) {
  return {
    ...render(
      <PatientPortalAccessSection
        language="en"
        selectedPatientId={null}
        onSelectContext={onSelectContext}
      />,
    ),
    onSelectContext,
  };
}

describe("PatientPortalAccessSection", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, "listPatientPortalDependents").mockResolvedValue([
      active,
      pending,
      {
        ...active,
        id: "del-expired",
        patient: "patient-expired",
        valid_until: "2020-01-01T00:00:00Z",
      },
    ]);
    vi.spyOn(api, "listPatientPortalDelegations").mockResolvedValue({
      as_guardian: [active],
      as_grantor: [pending],
    });
  });

  it("shows self context, only active verified dependents, scopes, expiry, and subject consent actions", async () => {
    renderAccess();
    expect(
      await screen.findByRole("button", {
        name: /View dependent: Dependent One/,
      }),
    ).toBeTruthy();
    expect(screen.queryByText(/patient-expired/)).toBeNull();
    expect(screen.getAllByText(/Clinical records/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Appointments/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Pending consent/)).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "Approve consent" }),
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: "Reject request" })).toBeTruthy();
  });

  it("switches only to the backend-listed dependent and passes the approved scopes and expiry", async () => {
    const { onSelectContext } = renderAccess();
    fireEvent.click(
      await screen.findByRole("button", {
        name: /View dependent: Dependent One/,
      }),
    );
    expect(onSelectContext).toHaveBeenCalledWith({
      patientId: "patient-dependent",
      validUntil: "2027-12-19T00:00:00Z",
      patientName: "Dependent One",
      patientUhid: "NC-DEPENDENT-1",
      scopeClinical: true,
      scopeAppointments: false,
      scopeBilling: false,
    });
  });

  it("allows subject-patient approval and refreshes the existing delegation contract", async () => {
    const verify = vi
      .spyOn(api, "verifyPatientPortalDelegation")
      .mockResolvedValue({
        ...pending,
        status: "active",
        verification_status: "verified",
      });
    renderAccess();
    fireEvent.click(
      await screen.findByRole("button", { name: "Approve consent" }),
    );
    await waitFor(() =>
      expect(verify).toHaveBeenCalledWith(
        "del-pending",
        "approve",
        expect.stringMatching(/^por-delegation-/),
      ),
    );
    expect(api.listPatientPortalDelegations).toHaveBeenCalledTimes(2);
  });

  it("submits an idempotent pending request with selected approved scopes", async () => {
    vi.mocked(api.listPatientPortalDependents).mockResolvedValue([]);
    vi.mocked(api.listPatientPortalDelegations).mockResolvedValue({
      as_guardian: [],
      as_grantor: [],
    });
    const request = vi
      .spyOn(api, "requestPatientPortalDelegation")
      .mockRejectedValueOnce(new Error("temporary network error"))
      .mockResolvedValueOnce({ ...pending, status: "pending_consent" });
    renderAccess();
    const idInput = await screen.findByLabelText("Patient record ID");
    fireEvent.change(idInput, {
      target: { value: "8c8d50f7-5fa3-4340-84ca-819fe9e4b0f1" },
    });
    fireEvent.click(screen.getByLabelText("Appointments"));
    fireEvent.click(
      screen.getByRole("button", { name: "Submit access request" }),
    );
    await screen.findByRole("alert");
    fireEvent.click(
      screen.getByRole("button", { name: "Submit access request" }),
    );
    await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
    expect(request.mock.calls[0][0]).toEqual({
      patient_id: "8c8d50f7-5fa3-4340-84ca-819fe9e4b0f1",
      relationship: "parent",
      scope_clinical: true,
      scope_appointments: true,
      scope_billing: false,
    });
    expect(request.mock.calls[1][1]).toBe(request.mock.calls[0][1]);
    expect(await screen.findByRole("status")).toHaveTextContent(
      /No record access is granted until verification/,
    );
    expect(screen.queryByRole("button", { name: /View dependent/ })).toBeNull();
  });

  it("requires a reason for revocation and clears selected dependent context after revocation", async () => {
    const revoke = vi
      .spyOn(api, "revokePatientPortalDelegation")
      .mockResolvedValue({
        ...active,
        status: "revoked",
        consent_status: "withdrawn",
      });
    const onSelectContext = vi.fn();
    render(
      <PatientPortalAccessSection
        language="en"
        selectedPatientId={active.patient}
        onSelectContext={onSelectContext}
      />,
    );
    fireEvent.click(
      (await screen.findAllByRole("button", { name: "Revoke access" }))[0],
    );
    const input = screen.getByLabelText("Reason for revoking access");
    const submit = screen.getByRole("button", { name: "Confirm revocation" });
    expect(submit).toHaveProperty("disabled", true);
    fireEvent.change(input, {
      target: { value: "Consent withdrawn by patient" },
    });
    fireEvent.click(submit);
    await waitFor(() =>
      expect(revoke).toHaveBeenCalledWith(
        "del-active",
        "Consent withdrawn by patient",
        expect.stringMatching(/^por-delegation-/),
      ),
    );
    expect(onSelectContext).toHaveBeenCalledWith({
      patientId: null,
      scopeClinical: true,
      scopeAppointments: true,
      scopeBilling: true,
    });
  });

  it("shows API errors without creating a local dependent", async () => {
    vi.spyOn(api, "listPatientPortalDependents").mockRejectedValue(
      new Error("denied"),
    );
    renderAccess();
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /View dependent/ })).toBeNull();
  });
});
