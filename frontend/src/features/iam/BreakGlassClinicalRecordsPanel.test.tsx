import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BreakGlassClinicalRecordsPanel } from "./BreakGlassClinicalRecordsPanel";

const { requestMock } = vi.hoisted(() => ({ requestMock: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequestLive: requestMock }));

const patientId = "patient-synthetic-1";
const encounterId = "encounter-synthetic-1";
const expiry = "2099-01-01T00:30:00Z";

function renderPanel(categories: string[], overrides: { encounterId?: string | null; language?: "en" | "te" | "hi" | "ur" } = {}) {
  return render(<BreakGlassClinicalRecordsPanel patientId={patientId} encounterId={overrides.encounterId === undefined ? encounterId : overrides.encounterId} categories={categories} expiresAt={expiry} language={overrides.language ?? "en"} />);
}

describe("BreakGlassClinicalRecordsPanel", () => {
  beforeEach(() => {
    requestMock.mockReset();
    requestMock.mockResolvedValue({ data: [] });
  });

  it("requests only allergies when only the allergies category is allowed", async () => {
    requestMock.mockResolvedValueOnce({ data: [{ id: "allergy-1", substance: "Synthetic pollen", reaction: "rash", severity: "mild", status: "active", onset_date: null }] });
    renderPanel(["allergies"]);
    expect(await screen.findByText(/Synthetic pollen/)).toBeInTheDocument();
    expect(requestMock).toHaveBeenCalledTimes(1);
    expect(requestMock).toHaveBeenCalledWith(`/emr/patients/${patientId}/allergies/?page_size=50`);
    expect(screen.queryByRole("button", { name: /save|edit|amend|delete|finalize/i })).not.toBeInTheDocument();
  });

  it("requests encounter diagnoses and notes only when their server-mapped categories are in the snapshot", async () => {
    requestMock.mockImplementation((path: string) => Promise.resolve({ data: path.includes("diagnoses") ? [{ id: "diagnosis-1", diagnosis_text: "Synthetic diagnosis", diagnosis_type: "final", status: "active", is_primary: true, recorded_at: "2098-12-31T12:00:00Z", recorded_by_name: "Synthetic Doctor" }] : [{ id: "note-1", note_type: "consultation", note_status: "final", current_version: 2, latest_content: { assessment: "Synthetic assessment" }, created_by_name: "Synthetic Doctor", finalized_at: "2098-12-31T12:00:00Z" }] }));
    renderPanel(["encounters", "diagnoses"]);
    expect(await screen.findByText("Synthetic diagnosis")).toBeInTheDocument();
    expect(await screen.findByText(/Synthetic assessment/)).toBeInTheDocument();
    expect(requestMock).toHaveBeenCalledWith(`/emr/encounters/${encounterId}/diagnoses/?page_size=50`);
    expect(requestMock).toHaveBeenCalledWith(`/emr/encounters/${encounterId}/notes/?page_size=50`);
    expect(requestMock).toHaveBeenCalledTimes(2);
  });

  it("does not request unsupported categories or encounter data without an encounter id", async () => {
    renderPanel(["demographics", "medications", "observations", "results", "documents", "encounters"], { encounterId: null });
    expect(await screen.findByText(/no scoped read endpoint is available/i)).toBeInTheDocument();
    expect(screen.getByText(/no linked clinical encounter/i)).toBeInTheDocument();
    expect(requestMock).not.toHaveBeenCalled();
  });

  it("does not expose the discharge PDF until its issued/released policy is enforced by the endpoint", async () => {
    renderPanel(["encounters", "documents"]);
    expect(screen.queryByRole("link", { name: /authorized discharge summary/i })).not.toBeInTheDocument();
    expect(requestMock).toHaveBeenCalledWith(`/emr/encounters/${encounterId}/notes/?page_size=50`);
    expect(requestMock).toHaveBeenCalledTimes(1);
  });

  it("reports server denial and renders all supported language variants", async () => {
    requestMock.mockRejectedValue(new Error("403"));
    const { rerender, container } = renderPanel(["allergies"]);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    const title = () => container.querySelector("[aria-label]")?.getAttribute("aria-label") ?? "";
    const english = title();
    rerender(<BreakGlassClinicalRecordsPanel patientId={patientId} encounterId={encounterId} categories={["demographics"]} expiresAt={expiry} language="te" />);
    await waitFor(() => expect(title()).not.toBe(english));
    const telugu = title();
    expect(telugu.includes("\u0c05")).toBe(true);
    rerender(<BreakGlassClinicalRecordsPanel patientId={patientId} encounterId={encounterId} categories={["demographics"]} expiresAt={expiry} language="hi" />);
    await waitFor(() => expect(title()).not.toBe(telugu));
    const hindi = title();
    expect(hindi.includes("\u0906")).toBe(true);
    rerender(<BreakGlassClinicalRecordsPanel patientId={patientId} encounterId={encounterId} categories={["demographics"]} expiresAt={expiry} language="ur" />);
    await waitFor(() => expect(title()).not.toBe(hindi));
    expect(title().includes("\u06c1")).toBe(true);
    expect(requestMock).toHaveBeenCalledTimes(1);
  });
});
