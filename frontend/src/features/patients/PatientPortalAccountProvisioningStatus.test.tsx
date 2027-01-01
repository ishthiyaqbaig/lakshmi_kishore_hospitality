import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PatientPortalAccountProvisioningStatus } from "./PatientPortalAccountProvisioningStatus";

const {
  getPatientPortalEnrollmentStatusApi,
  requestPatientPortalEnrollmentApi,
  provisionPatientPortalAccountApi,
} = vi.hoisted(() => ({
  getPatientPortalEnrollmentStatusApi: vi.fn(),
  requestPatientPortalEnrollmentApi: vi.fn(),
  provisionPatientPortalAccountApi: vi.fn(),
}));
vi.mock("./api", () => ({
  createIdempotencyKey: () => "request-key",
  getPatientPortalEnrollmentStatusApi,
  requestPatientPortalEnrollmentApi,
  provisionPatientPortalAccountApi,
}));

beforeEach(() => {
  getPatientPortalEnrollmentStatusApi.mockReset().mockResolvedValue({
    enrollment_request_id: null,
    state: null,
    requested_at: null,
  });
  requestPatientPortalEnrollmentApi.mockReset();
  provisionPatientPortalAccountApi.mockReset();
});

const verifiedReception = {
  portalAccountLinked: false,
  patientId: "pat-1",
  identityStatus: "verified",
  canRequestPortalEnrollment: true,
  canProvisionAccount: true,
};

describe("PatientPortalAccountProvisioningStatus", () => {
  it("shows no linked account and offers an enrollment request for a verified Patient", async () => {
    render(<PatientPortalAccountProvisioningStatus {...verifiedReception} />);

    expect(screen.getByRole("status", { name: "Patient Portal account link status" })).toHaveTextContent(
      "No IAM account is linked to this Patient record.",
    );
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Request Patient Portal enrollment" })).toBeEnabled();
    });
    expect(screen.queryByRole("button", { name: "Provision Patient Portal account" })).not.toBeInTheDocument();
    expect(screen.getByText(/Patient registration and hospital treatment continue without an account/i)).toBeInTheDocument();
  });

  it("reports an existing canonical Patient link without exposing IAM identity details", () => {
    render(<PatientPortalAccountProvisioningStatus {...verifiedReception} portalAccountLinked />);
    expect(screen.getByRole("status", { name: "Patient Portal account link status" })).toHaveTextContent(
      "An IAM account is linked to this canonical Patient record.",
    );
    expect(screen.getByRole("button", { name: "Account already linked" })).toBeDisabled();
    expect(screen.getByRole("link", { name: "Open Patient Portal sign-in and account recovery" })).toHaveAttribute("href", "/login/patient");
    expect(screen.queryByText(/user id|username|phone/i)).not.toBeInTheDocument();
  });

  it("does not infer account absence when an older API omits status", () => {
    render(<PatientPortalAccountProvisioningStatus {...verifiedReception} portalAccountLinked={undefined} />);
    expect(screen.getByRole("status")).toHaveTextContent("Account link status is unavailable from this API version.");
    expect(screen.getByRole("button", { name: "Account status unavailable" })).toBeDisabled();
  });

  it("submits an enrollment request without claiming IAM account creation", async () => {
    requestPatientPortalEnrollmentApi.mockResolvedValue({ id: "request-1", state: "requested", requested_at: "2026-12-30T10:00:00Z" });
    render(<PatientPortalAccountProvisioningStatus {...verifiedReception} />);
    await waitFor(() => expect(screen.getByRole("button", { name: "Request Patient Portal enrollment" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Request Patient Portal enrollment" }));

    await waitFor(() => expect(requestPatientPortalEnrollmentApi).toHaveBeenCalledWith("pat-1", "request-key"));
    expect(await screen.findByText(/Enrollment request state: requested/)).toBeInTheDocument();
    expect(await screen.findByText("Request recorded. No IAM account has been created or linked.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Provision Patient Portal account" })).toBeEnabled();
  });

  it("provisions through the authorized request and reveals the activation credential once", async () => {
    getPatientPortalEnrollmentStatusApi.mockResolvedValue({
      enrollment_request_id: "request-1",
      state: "requested",
      requested_at: "2026-12-30T10:00:00Z",
    });
    provisionPatientPortalAccountApi.mockResolvedValue({
      enrollment_request_id: "request-1",
      patient_id: "pat-1",
      state: "activation_pending",
      username: "asha.rao2",
      activation_credential: "a-single-use-long-activation-credential",
      created: true,
    });
    render(<PatientPortalAccountProvisioningStatus {...verifiedReception} />);
    fireEvent.click(await screen.findByRole("button", { name: "Provision Patient Portal account" }));

    await waitFor(() => expect(provisionPatientPortalAccountApi).toHaveBeenCalledWith("request-1", "request-key"));
    expect(await screen.findByRole("region", { name: "One-time Patient Portal activation credential" })).toHaveTextContent("asha.rao2");
    expect(screen.getByText("a-single-use-long-activation-credential")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close credential" }));
    expect(screen.queryByText("a-single-use-long-activation-credential")).not.toBeInTheDocument();
  });

  it("keeps provisioning controls hidden without the exact IAM permission", async () => {
    getPatientPortalEnrollmentStatusApi.mockResolvedValue({
      enrollment_request_id: "request-1",
      state: "requested",
      requested_at: "2026-12-30T10:00:00Z",
    });
    render(<PatientPortalAccountProvisioningStatus {...verifiedReception} canProvisionAccount={false} />);
    await screen.findByText(/Enrollment request state: requested/);
    expect(screen.queryByRole("button", { name: /Provision Patient Portal account/ })).not.toBeInTheDocument();
    expect(provisionPatientPortalAccountApi).not.toHaveBeenCalled();
  });

  it("restores terminal state and permits another request only after denial or revocation", async () => {
    getPatientPortalEnrollmentStatusApi.mockResolvedValue({ enrollment_request_id: "request-1", state: "denied", requested_at: "2026-12-29T10:00:00Z" });
    render(<PatientPortalAccountProvisioningStatus {...verifiedReception} />);
    expect(await screen.findByText(/Enrollment request state: denied/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Request Patient Portal enrollment" })).toBeEnabled();
  });

  it("fails closed when persisted request status cannot be loaded", async () => {
    getPatientPortalEnrollmentStatusApi.mockRejectedValue(new Error("status unavailable"));
    render(<PatientPortalAccountProvisioningStatus {...verifiedReception} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("request action stays disabled");
    expect(screen.getByRole("button", { name: "Request status unavailable" })).toBeDisabled();
  });

  it("shows a policy rejection without claiming provisioning", async () => {
    requestPatientPortalEnrollmentApi.mockRejectedValue({ error: { message: "Patient enrollment policy is not available." } });
    render(<PatientPortalAccountProvisioningStatus {...verifiedReception} />);
    await waitFor(() => expect(screen.getByRole("button", { name: "Request Patient Portal enrollment" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Request Patient Portal enrollment" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Patient enrollment policy is not available.");
    await waitFor(() => expect(getPatientPortalEnrollmentStatusApi).toHaveBeenCalledTimes(2));
    expect(screen.queryByText(/account has been created/i)).not.toBeInTheDocument();
  });

  it("keeps enrollment unavailable until clinical identity is verified", () => {
    render(<PatientPortalAccountProvisioningStatus {...verifiedReception} identityStatus="unverified" />);
    expect(screen.getByRole("button", { name: "Verify Patient identity first" })).toBeDisabled();
  });
});
