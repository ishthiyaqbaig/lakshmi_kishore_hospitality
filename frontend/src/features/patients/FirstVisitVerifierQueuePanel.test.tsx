import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as appointmentApi from "@/features/appointments/api";
import type { FirstVisitVerificationQueueItem } from "@/features/appointments/types";
import { FirstVisitVerifierQueuePanel } from "./FirstVisitVerifierQueuePanel";

const queueItem: FirstVisitVerificationQueueItem = {
  id: "verification-1",
  appointment_id: "appointment-1",
  appointment_number: "APT-SYN-001",
  candidate_patient_id: "patient-1",
  candidate_patient_name: "Synthetic Patient",
  candidate_patient_uhid: "UHID-SYN-001",
  candidate_identity_status: "unverified",
  hospital_id: "hospital-1",
  state: "requested",
  requested_by_id: "reception-1",
  requested_at: "2026-12-28T09:00:00Z",
  reviewed_by_id: null,
  reviewed_at: null,
  decision_code: "",
  policy_version: "",
  portal_account_owner_confirmed_at: "2026-12-28T09:15:00Z",
  link_available: false,
  link_blocker: "FINAL_LINK_POLICY_REQUIRED",
  linked_by_id: null,
  linked_at: null,
  portal_user_id: "portal-account-1",
  evidence_references: [],
};

describe("FirstVisitVerifierQueuePanel", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("records only an approved decision code and opaque evidence references", async () => {
    vi.spyOn(appointmentApi, "listFirstVisitVerificationQueueApi").mockResolvedValue({
      data: [queueItem],
      meta: { request_id: "1", timestamp: "", pagination: null },
      links: null,
    });
    const review = vi.spyOn(appointmentApi, "reviewFirstVisitVerificationApi").mockResolvedValue({
      data: { ...queueItem, state: "rejected", decision_code: "EVIDENCE_INSUFFICIENT", policy_version: "policy-1" },
      meta: { request_id: "2", timestamp: "", pagination: null },
      links: null,
    });
    render(<FirstVisitVerifierQueuePanel canDecide />);
    await screen.findByText(/APT-SYN-001/);
    fireEvent.change(screen.getByLabelText("Decision code"), { target: { value: "EVIDENCE_INSUFFICIENT" } });
    fireEvent.change(screen.getByLabelText(/Opaque evidence references/), { target: { value: "ref:synthetic-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Record EVIDENCE_INSUFFICIENT decision" }));
    await waitFor(() => {
      expect(review).toHaveBeenCalledWith(
        "verification-1",
        {
          outcome: "rejected",
          decision_code: "EVIDENCE_INSUFFICIENT",
          evidence_references: ["ref:synthetic-1"],
        },
        expect.stringMatching(/^first-visit-review-/),
      );
    });
  });

  it("requires Patient account confirmation before an approved identity decision", async () => {
    vi.spyOn(appointmentApi, "listFirstVisitVerificationQueueApi").mockResolvedValue({
      data: [{ ...queueItem, portal_account_owner_confirmed_at: null }],
      meta: { request_id: "3", timestamp: "", pagination: null },
      links: null,
    });
    const review = vi.spyOn(appointmentApi, "reviewFirstVisitVerificationApi");
    render(<FirstVisitVerifierQueuePanel canDecide />);
    await screen.findByText(/APT-SYN-001/);
    expect(screen.getByRole("button", { name: "Record APPROVED decision" })).toBeDisabled();
    expect(review).not.toHaveBeenCalled();
  });

  it("does not enable review controls without the explicit decision permission", async () => {
    vi.spyOn(appointmentApi, "listFirstVisitVerificationQueueApi").mockResolvedValue({
      data: [queueItem],
      meta: { request_id: "7", timestamp: "", pagination: null },
      links: null,
    });
    render(<FirstVisitVerifierQueuePanel />);
    expect(await screen.findByRole("button", { name: "Record APPROVED decision" })).toBeDisabled();
  });

  it("shows final linkage only when the backend reports the gate is eligible", async () => {
    vi.spyOn(appointmentApi, "listFirstVisitVerificationQueueApi").mockResolvedValue({
      data: [{
        ...queueItem,
        state: "verified",
        decision_code: "APPROVED",
        policy_version: "hospital-policy-1",
        link_available: true,
        link_blocker: "",
      }],
      meta: { request_id: "4", timestamp: "", pagination: null },
      links: null,
    });
    render(<FirstVisitVerifierQueuePanel canDecide />);
    expect(await screen.findByRole("button", { name: "Finalize approved Patient linkage" })).toBeEnabled();
  });

  it("keeps final linkage hidden and explains the backend blocker", async () => {
    vi.spyOn(appointmentApi, "listFirstVisitVerificationQueueApi").mockResolvedValue({
      data: [{
        ...queueItem,
        state: "verified",
        decision_code: "APPROVED",
        policy_version: "hospital-policy-1",
        link_available: false,
        link_blocker: "FINAL_LINKAGE_DISABLED",
      }],
      meta: { request_id: "5", timestamp: "", pagination: null },
      links: null,
    });
    render(<FirstVisitVerifierQueuePanel canDecide />);
    expect(await screen.findByRole("status")).toHaveTextContent(/remains disabled until the required synthetic acceptance/);
    expect(screen.queryByRole("button", { name: "Finalize approved Patient linkage" })).not.toBeInTheDocument();
  });

  it("keeps opaque evidence references isolated to their verification request", async () => {
    vi.spyOn(appointmentApi, "listFirstVisitVerificationQueueApi").mockResolvedValue({
      data: [queueItem, { ...queueItem, id: "verification-2", appointment_number: "APT-SYN-002" }],
      meta: { request_id: "6", timestamp: "", pagination: null },
      links: null,
    });
    render(<FirstVisitVerifierQueuePanel canDecide />);
    await screen.findByText(/APT-SYN-001/);
    const references = screen.getAllByLabelText(/Opaque evidence references/);
    fireEvent.change(references[0], { target: { value: "ref:synthetic-1" } });
    expect(screen.getAllByLabelText(/Opaque evidence references/)[1]).toHaveValue("");
  });
});
