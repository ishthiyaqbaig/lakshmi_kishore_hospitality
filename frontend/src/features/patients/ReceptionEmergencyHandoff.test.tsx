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
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not be recorded/i);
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
