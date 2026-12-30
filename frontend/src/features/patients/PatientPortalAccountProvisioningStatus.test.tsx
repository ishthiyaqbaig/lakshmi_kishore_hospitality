import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PatientPortalAccountProvisioningStatus } from "./PatientPortalAccountProvisioningStatus";

const { getPatientPortalEnrollmentStatusApi, requestPatientPortalEnrollmentApi } = vi.hoisted(() => ({
  getPatientPortalEnrollmentStatusApi: vi.fn(),
  requestPatientPortalEnrollmentApi: vi.fn(),
}));
vi.mock("./api", () => ({
  createIdempotencyKey: () => "request-key",
  getPatientPortalEnrollmentStatusApi,
  requestPatientPortalEnrollmentApi,
}));

beforeEach(() => {
  getPatientPortalEnrollmentStatusApi.mockReset().mockResolvedValue({ state: null, requested_at: null });
  requestPatientPortalEnrollmentApi.mockReset();
});

describe("PatientPortalAccountProvisioningStatus", () => {
  it("shows no linked account and offers only an enrollment request for a verified Patient", async () => {
    render(<PatientPortalAccountProvisioningStatus portalAccountLinked={false} patientId="pat-1" identityStatus="verified" />);

    expect(screen.getByRole("status", { name: "Patient Portal account link status" })).toHaveTextContent(
      "No IAM account is linked to this Patient record.",
    );
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Request Patient Portal enrollment" })).toBeEnabled();
    });
    expect(
      screen.getByText(/Patient registration and hospital treatment continue without an account/i),
    ).toBeInTheDocument();
  });

  it("reports an existing canonical Patient link without exposing the IAM account identity", () => {
    render(<PatientPortalAccountProvisioningStatus portalAccountLinked patientId="pat-1" identityStatus="verified" />);

    expect(screen.getByRole("status", { name: "Patient Portal account link status" })).toHaveTextContent(
      "An IAM account is linked to this canonical Patient record.",
    );
    expect(screen.getByRole("button", { name: "Account already linked" })).toBeDisabled();
    expect(screen.queryByText(/user id|username|phone/i)).not.toBeInTheDocument();
  });

  it("does not infer account absence when an older API omits status", () => {
    render(<PatientPortalAccountProvisioningStatus portalAccountLinked={undefined} patientId="pat-1" identityStatus="verified" />);

    expect(screen.getByRole("status")).toHaveTextContent(
      "Account link status is unavailable from this API version.",
    );
    expect(
      screen.getByRole("button", { name: "Account status unavailable" }),
    ).toBeDisabled();
  });

  it("submits the existing policy-gated PAT enrollment request and does not claim account creation", async () => {
    requestPatientPortalEnrollmentApi.mockResolvedValue({ id: "request-1", state: "requested", requested_at: "2026-12-30T10:00:00Z" });
    render(<PatientPortalAccountProvisioningStatus portalAccountLinked={false} patientId="pat-1" identityStatus="verified" />);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Request Patient Portal enrollment" })).toBeEnabled();
    });
    fireEvent.click(screen.getByRole("button", { name: "Request Patient Portal enrollment" }));

    await waitFor(() => expect(requestPatientPortalEnrollmentApi).toHaveBeenCalledWith("pat-1", "request-key"));
    expect(await screen.findByText(/Enrollment request state: requested/)).toBeInTheDocument();
    expect(await screen.findByText("Request recorded. No IAM account has been created or linked.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Enrollment request requested" })).toBeDisabled();
  });

  it("restores the persisted request state when the Patient detail is reopened", async () => {
    getPatientPortalEnrollmentStatusApi.mockResolvedValue({ state: "requested", requested_at: "2026-12-30T10:00:00Z" });
    render(<PatientPortalAccountProvisioningStatus portalAccountLinked={false} patientId="pat-1" identityStatus="verified" />);
    expect(await screen.findByText(/Enrollment request state: requested/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Enrollment request requested" })).toBeDisabled();
    expect(requestPatientPortalEnrollmentApi).not.toHaveBeenCalled();
  });

  it("shows terminal states and permits a new request only after a denied or revoked request", async () => {
    getPatientPortalEnrollmentStatusApi.mockResolvedValue({ state: "denied", requested_at: "2026-12-29T10:00:00Z" });
    render(<PatientPortalAccountProvisioningStatus portalAccountLinked={false} patientId="pat-1" identityStatus="verified" />);
    expect(await screen.findByText(/Enrollment request state: denied/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Request Patient Portal enrollment" })).toBeEnabled();
  });

  it("fails closed when persisted request status cannot be loaded", async () => {
    getPatientPortalEnrollmentStatusApi.mockRejectedValue(new Error("status unavailable"));
    render(<PatientPortalAccountProvisioningStatus portalAccountLinked={false} patientId="pat-1" identityStatus="verified" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("request action stays disabled");
    expect(screen.getByRole("button", { name: "Request status unavailable" })).toBeDisabled();
  });

  it("shows the policy error from a rejected request without claiming provisioning", async () => {
    requestPatientPortalEnrollmentApi.mockRejectedValue({
      error: { message: "Patient enrollment policy is not available." },
    });
    render(<PatientPortalAccountProvisioningStatus portalAccountLinked={false} patientId="pat-1" identityStatus="verified" />);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Request Patient Portal enrollment" })).toBeEnabled();
    });
    fireEvent.click(screen.getByRole("button", { name: "Request Patient Portal enrollment" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Patient enrollment policy is not available.");
    await waitFor(() => expect(getPatientPortalEnrollmentStatusApi).toHaveBeenCalledTimes(2));
    expect(screen.queryByText(/account has been created/i)).not.toBeInTheDocument();
  });

  it("keeps enrollment request unavailable until clinical identity is verified", () => {
    render(<PatientPortalAccountProvisioningStatus portalAccountLinked={false} patientId="pat-1" identityStatus="unverified" />);
    expect(screen.getByRole("button", { name: "Verify Patient identity first" })).toBeDisabled();
  });

});
