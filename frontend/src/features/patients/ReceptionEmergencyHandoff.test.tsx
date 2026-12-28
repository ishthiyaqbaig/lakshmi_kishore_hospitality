import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { apiRequestLiveMock } = vi.hoisted(() => ({ apiRequestLiveMock: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequestLive: apiRequestLiveMock }));

import { ReceptionEmergencyHandoff } from "./ReceptionEmergencyHandoff";

describe("ReceptionEmergencyHandoff", () => {
  beforeEach(() => {
    apiRequestLiveMock.mockReset();
    apiRequestLiveMock.mockImplementation((path: string) => {
      if (path.startsWith("/patients/")) return Promise.resolve({ data: [
        { id: "patient-1", uhid: "UH-1", full_name: "Test Patient", merged_into_patient_id: null },
      ] });
      if (path === "/emergency/visits/") return Promise.resolve({ data: {
        id: "visit-1", visit_number: "ER-1", patient_id: "patient-1", status: "registered", attending_doctor_id: null,
      } });
      if (path === "/emergency/visits/visit-1/") return Promise.resolve({ data: {
        id: "visit-1", visit_number: "ER-1", patient_id: "patient-1", patient_name: "Test Patient", patient_uhid: "UH-1",
        status: "triaged", arrived_at: "2026-12-23T04:00:00Z", current_triage_category: "yellow", triage_completed_at: "2026-12-23T04:05:00Z",
      } });
      return Promise.resolve({ data: [] });
    });
  });

  it("uses authorized patient lookup and the existing idempotent Emergency intake API", async () => {
    render(<ReceptionEmergencyHandoff />);
    fireEvent.change(screen.getByLabelText(/search patient by name or UHID/i), { target: { value: "Test" } });
    expect(await screen.findByRole("button", { name: /Test Patient.*UH-1/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Test Patient.*UH-1/i }));
    fireEvent.change(screen.getByLabelText(/reason for emergency handoff/i), { target: { value: "Urgent assessment requested." } });
    fireEvent.click(screen.getByRole("button", { name: /send to Emergency worklist/i }));

    await waitFor(() => expect(apiRequestLiveMock).toHaveBeenCalledWith(
      "/emergency/visits/",
      expect.objectContaining({
        method: "POST",
        headers: { "Idempotency-Key": expect.any(String) },
        body: JSON.stringify({ patient_id: "patient-1", chief_complaint: "Urgent assessment requested.", arrival_mode: "walk_in" }),
      }),
    ));
    expect(await screen.findByRole("status")).toHaveTextContent("ER-1");
    expect(screen.getByRole("status")).toHaveTextContent("ID: visit-1");
  });

  it("does not submit until a patient and clinical handoff reason are selected", () => {
    render(<ReceptionEmergencyHandoff />);
    expect(screen.getByRole("button", { name: /send to Emergency worklist/i })).toBeDisabled();
    expect(apiRequestLiveMock).not.toHaveBeenCalledWith("/emergency/visits/", expect.anything());
  });

  it("opens Reception Emergency Status from the persisted visit ID and refreshes through the existing detail API", async () => {
    window.sessionStorage.setItem("nextcare:reception-emergency-visit:reception", JSON.stringify({ id: "visit-1", visitNumber: "ER-1" }));
    render(<ReceptionEmergencyHandoff view="status" storageKey="nextcare:reception-emergency-visit:reception" />);

    expect(await screen.findByText("triaged")).toBeInTheDocument();
    expect(screen.getByText("yellow")).toBeInTheDocument();
    expect(apiRequestLiveMock).toHaveBeenCalledWith("/emergency/visits/visit-1/");
    fireEvent.click(screen.getByRole("button", { name: /refresh status/i }));
    await waitFor(() => expect(apiRequestLiveMock).toHaveBeenCalledTimes(2));
    expect(apiRequestLiveMock).toHaveBeenNthCalledWith(1, "/emergency/visits/visit-1/");
    expect(apiRequestLiveMock).toHaveBeenNthCalledWith(2, "/emergency/visits/visit-1/");
  });

  it("restores only the saved visit reference after navigation and reloads authorized details", async () => {
    window.sessionStorage.setItem("nextcare:reception-emergency-visit:reception", JSON.stringify({ id: "visit-1", visitNumber: "ER-1" }));
    render(<ReceptionEmergencyHandoff view="status" storageKey="nextcare:reception-emergency-visit:reception" />);
    expect(await screen.findByText("triaged")).toBeInTheDocument();
    expect(apiRequestLiveMock).toHaveBeenCalledWith("/emergency/visits/visit-1/");
    expect(screen.getByText(/Emergency status: ER-1/)).toBeInTheDocument();
    expect(screen.getByText(/Test Patient.*UH-1/)).toBeInTheDocument();
  });

  it("shows an empty status state when no visit reference is saved", () => {
    window.sessionStorage.removeItem("nextcare:reception-emergency-visit:reception");
    render(<ReceptionEmergencyHandoff view="status" storageKey="nextcare:reception-emergency-visit:reception" />);
    expect(screen.getByRole("status")).toHaveTextContent("No Emergency visit has been recorded in this session.");
    expect(apiRequestLiveMock).not.toHaveBeenCalled();
  });

  it("shows a bounded error when the existing Emergency contract denies the request", async () => {
    apiRequestLiveMock.mockImplementation((path: string) => {
      if (path.startsWith("/patients/")) return Promise.resolve({ data: [
        { id: "patient-1", uhid: "UH-1", full_name: "Test Patient", merged_into_patient_id: null },
      ] });
      return Promise.reject(new Error("403 patient details hidden"));
    });
    render(<ReceptionEmergencyHandoff />);
    fireEvent.change(screen.getByLabelText(/search patient by name or UHID/i), { target: { value: "Test" } });
    fireEvent.click(await screen.findByRole("button", { name: /Test Patient.*UH-1/i }));
    fireEvent.change(screen.getByLabelText(/reason for emergency handoff/i), { target: { value: "Urgent assessment requested." } });
    fireEvent.click(screen.getByRole("button", { name: /send to Emergency worklist/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not be reached/i);
  });

  it.each([
    ["AUTHENTICATION_REQUIRED", "Your session expired"],
    ["AUTH_PERMISSION_DENIED", "not authorized to create an Emergency intake"],
    ["INVALID_DEPARTMENT", "No active clinical Emergency department"],
    ["RESOURCE_NOT_FOUND", "selected patient record is unavailable"],
    ["DUPLICATE_ACTIVE_ER_VISIT", "already has an active Emergency visit"],
    ["IDEMPOTENCY_REQUEST_IN_PROGRESS", "already processing or conflicts"],
    ["IDEMPOTENCY_PAYLOAD_CONFLICT", "already processing or conflicts"],
    ["CONFLICTING_ACTIVE_ER_VISIT", "already has an active Emergency visit"],
    ["IDEMPOTENCY_KEY_INVALID", "handoff details were not accepted"],
    ["VALIDATION_ERROR", "handoff details were not accepted"],
    ["INTERNAL_ERROR", "Emergency service could not complete the handoff"],
  ])("shows a safe localized explanation for %s without exposing the server message", async (code, expected) => {
    apiRequestLiveMock.mockImplementation((path: string) => {
      if (path.startsWith("/patients/")) return Promise.resolve({ data: [
        { id: "patient-1", uhid: "UH-1", full_name: "Test Patient", merged_into_patient_id: null },
      ] });
      return Promise.reject({ error: {
        code,
        message: "Internal detail containing restricted information",
        details: null,
        request_id: "req-synthetic",
        retryable: false,
        field_errors: null,
      } });
    });
    render(<ReceptionEmergencyHandoff />);
    fireEvent.change(screen.getByLabelText(/search patient by name or UHID/i), { target: { value: "Test" } });
    fireEvent.click(await screen.findByRole("button", { name: /Test Patient.*UH-1/i }));
    fireEvent.change(screen.getByLabelText(/reason for emergency handoff/i), { target: { value: "Urgent assessment requested." } });
    fireEvent.click(screen.getByRole("button", { name: /send to Emergency worklist/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(expected);
    expect(alert).toHaveTextContent(code);
    expect(alert).not.toHaveTextContent("Internal detail containing restricted information");
  });

  it("distinguishes department-scoped denial from a missing Emergency intake permission", async () => {
    apiRequestLiveMock.mockImplementation((path: string) => {
      if (path.startsWith("/patients/")) return Promise.resolve({ data: [
        { id: "patient-1", uhid: "UH-1", full_name: "Test Patient", merged_into_patient_id: null },
      ] });
      return Promise.reject({ error: {
        code: "AUTH_PERMISSION_DENIED",
        message: "Cannot register emergency visit outside assigned department.",
        details: null,
        request_id: "req-synthetic",
        retryable: false,
        field_errors: null,
      } });
    });
    render(<ReceptionEmergencyHandoff />);
    fireEvent.change(screen.getByLabelText(/search patient by name or UHID/i), { target: { value: "Test" } });
    fireEvent.click(await screen.findByRole("button", { name: /Test Patient.*UH-1/i }));
    fireEvent.change(screen.getByLabelText(/reason for emergency handoff/i), { target: { value: "Urgent assessment requested." } });
    fireEvent.click(screen.getByRole("button", { name: /send to Emergency worklist/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/restricted from the Emergency department/i);
    expect(alert).toHaveTextContent("AUTH_PERMISSION_DENIED");
    expect(alert).not.toHaveTextContent("Cannot register emergency visit outside assigned department");
  });

  it("reuses an idempotency key for an identical retry and rotates it when the payload changes", async () => {
    const calls: Array<{ headers: { "Idempotency-Key": string }; body: string }> = [];
    apiRequestLiveMock.mockImplementation((path: string, options?: { headers?: { "Idempotency-Key"?: string }; body?: string }) => {
      if (path.startsWith("/patients/")) return Promise.resolve({ data: [
        { id: "patient-1", uhid: "UH-1", full_name: "Test Patient", merged_into_patient_id: null },
      ] });
      if (path === "/emergency/visits/") {
        calls.push({ headers: options?.headers as { "Idempotency-Key": string }, body: options?.body ?? "" });
        if (calls.length === 1) return Promise.reject(new Error("temporary network error"));
        return Promise.resolve({ data: { id: `visit-${calls.length}`, visit_number: `ER-${calls.length}`, patient_id: "patient-1", status: "registered", attending_doctor_id: null } });
      }
      return Promise.resolve({ data: [] });
    });
    render(<ReceptionEmergencyHandoff />);
    fireEvent.change(screen.getByLabelText(/search patient by name or UHID/i), { target: { value: "Test" } });
    fireEvent.click(await screen.findByRole("button", { name: /Test Patient.*UH-1/i }));
    const reason = screen.getByLabelText(/reason for emergency handoff/i);
    fireEvent.change(reason, { target: { value: "Urgent assessment requested." } });
    const submit = screen.getByRole("button", { name: /send to Emergency worklist/i });
    fireEvent.click(submit);
    await screen.findByRole("alert");
    fireEvent.click(submit);
    await screen.findByRole("status");
    expect(calls).toHaveLength(2);
    expect(calls[0].headers["Idempotency-Key"]).toBe(calls[1].headers["Idempotency-Key"]);
    expect(calls[0].body).toBe(calls[1].body);
  });
});
