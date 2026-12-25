import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as aptApi from "@/features/appointments/api";
import type { DoctorProfileItem } from "@/features/appointments/types";
import * as patientApi from "@/features/patients/api";
import * as queueApi from "./api";
import { QueueWorkspace } from "./QueueWorkspace";
import type { QueueTokenItem } from "./types";

const sampleDoctor: DoctorProfileItem = {
  id: "doc-1",
  user_id: "u-doc-1",
  display_name: "Dr. Arjun Sharma",
  registration_number: "MED-001",
  department_id: "dept-opd",
  department_code: "OPD-GEN",
  department_name: "General Medicine",
  specialization_id: null,
  specialization_name: null,
  consultation_duration_minutes: 15,
  consultation_room_label: "OPD Room 1",
  default_service_code: "CONS-OPD-GEN",
  is_available_for_booking: true,
  schedules: [],
};

const sampleToken: QueueTokenItem = {
  id: "tok-1",
  token_number: "Q-OPD-GEN-001",
  display_token: "Q-OPD-GEN-001",
  sequence_number: 1,
  queue_date: "2026-12-06",
  department_id: "dept-opd",
  department_code: "OPD-GEN",
  department_name: "General Medicine",
  doctor_id: "doc-1",
  doctor_name: "Dr. Arjun Sharma",
  patient_id: "pat-1",
  uhid: "NC-2026-001001",
  patient_name: "Kiran Rao",
  appointment_id: "apt-1",
  encounter_id: "enc-1",
  priority: 3,
  counter_label: "OPD Room 1",
  status: "waiting",
  skip_reason: "",
  called_at: null,
  started_at: null,
  completed_at: null,
  version: 1,
  created_at: "2026-12-06T03:00:00Z",
  updated_at: "2026-12-06T03:00:00Z",
};

describe("QueueWorkspace (FR-QUE)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(patientApi, "listPatientsApi").mockResolvedValue({
      data: [
        {
          id: "pat-1",
          uhid: "NC-2026-001001",
          patient_type: "regular",
          first_name: "Kiran",
          last_name: "Rao",
          full_name: "Kiran Rao",
          date_of_birth: null,
          approximate_age: 34,
          sex: "male",
          phone: null,
          email: null,
          village: null,
          district: null,
          identity_status: "unverified",
          registered_at: "2026-12-05T10:00:00Z",
        },
      ],
      meta: { request_id: "1", timestamp: "", pagination: { count: 1 } },
      links: null,
    });
    vi.spyOn(aptApi, "listAppointmentDoctorsApi").mockResolvedValue({
      items: [sampleDoctor],
      totalCount: 1,
    });
    vi.spyOn(queueApi, "listQueueTokensApi").mockResolvedValue({
      items: [sampleToken],
      totalCount: 1,
    });
    vi.spyOn(queueApi, "getQueueDisplayApi").mockResolvedValue({
      data: {
        department_id: "dept-opd",
        department_code: "OPD-GEN",
        department_name: "General Medicine",
        queue_date: "2026-12-06",
        timezone: "Asia/Kolkata",
        tokens: [
          {
            id: "tok-1",
            token_number: "Q-OPD-GEN-001",
            display_token: "Q-OPD-GEN-001",
            status: "waiting",
            priority: 3,
            counter_label: "OPD Room 1",
            updated_at: "2026-12-06T03:00:00Z",
          },
        ],
      },
      meta: { request_id: "2", timestamp: "", pagination: null },
      links: null,
    });
  });

  it("renders zero-PHI display board, handles call/skip/recall, walk-in issue, and Telugu", async () => {
    const callSpy = vi.spyOn(queueApi, "callQueueTokenApi").mockResolvedValue({
      data: { ...sampleToken, status: "called", version: 2 },
      meta: { request_id: "3", timestamp: "", pagination: null },
      links: null,
    });
    const skipSpy = vi.spyOn(queueApi, "skipQueueTokenApi").mockResolvedValue({
      data: { ...sampleToken, status: "skipped", version: 3 },
      meta: { request_id: "4", timestamp: "", pagination: null },
      links: null,
    });
    const issueSpy = vi.spyOn(queueApi, "createQueueTokenApi").mockResolvedValue({
      data: { ...sampleToken, id: "tok-2", display_token: "Q-OPD-GEN-002" },
      meta: { request_id: "5", timestamp: "", pagination: null },
      links: null,
    });

    const { rerender } = render(<QueueWorkspace language="en" />);
    expect(await screen.findByText("Queue & Token Management")).toBeInTheDocument();

    // Zero-PHI display board shows token & counter only (no patient name or UHID)
    const board = await screen.findByLabelText("Zero-PHI Queue Display Board");
    await waitFor(() => expect(within(board).getByText("Q-OPD-GEN-001")).toBeInTheDocument());
    expect(within(board).getByText("Q-OPD-GEN-001")).toBeInTheDocument();
    expect(within(board).getByText("OPD Room 1")).toBeInTheDocument();
    expect(within(board).queryByText(/Kiran Rao/i)).not.toBeInTheDocument();
    expect(within(board).queryByText(/NC-2026-001001/i)).not.toBeInTheDocument();

    const searchedPatient = {
      id: "pat-walk-in-search-result",
      uhid: "NC-2026-002002",
      patient_type: "regular" as const,
      first_name: "Searched",
      last_name: "Walkin",
      full_name: "Searched Walkin",
      date_of_birth: null,
      approximate_age: 29,
      sex: "female",
      phone: null,
      email: null,
      village: null,
      district: null,
      identity_status: "unverified" as const,
      registered_at: "2026-12-06T10:00:00Z",
    };
    const patientSearchSpy = vi.spyOn(patientApi, "listPatientsApi").mockResolvedValueOnce({
      data: [searchedPatient],
      meta: { request_id: "patient-search", timestamp: "", pagination: { count: 1 } },
      links: null,
    });
    fireEvent.change(screen.getByLabelText("Search patient (UHID / name / phone)"), {
      target: { value: "Searched Walkin" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Find" }));
    await waitFor(() => {
      expect(patientSearchSpy).toHaveBeenLastCalledWith({
        search: "Searched Walkin",
        page_size: 20,
      });
    });
    await waitFor(() => {
      expect(screen.getByRole("combobox", { name: /Patient/ })).toHaveValue(searchedPatient.id);
    });

    // Issue walk-in token
    fireEvent.click(screen.getByRole("button", { name: "Issue token" }));
    await waitFor(() => {
      expect(issueSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          patient_id: searchedPatient.id,
          department_id: "dept-opd",
          doctor_id: "doc-1",
        }),
        expect.stringMatching(/^token-/),
      );
    });

    // Call token
    fireEvent.change(screen.getByLabelText("Actions for token Q-OPD-GEN-001"), {
      target: { value: "call" },
    });
    await waitFor(() => {
      expect(callSpy).toHaveBeenCalledWith("tok-1", {
        counter_label: undefined,
        expected_version: 1,
      });
    });

    // Skip requires non-blank reason
    fireEvent.change(screen.getByLabelText("Actions for token Q-OPD-GEN-001"), {
      target: { value: "skip" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm skip" }));
    expect(await screen.findByText("Skip reason is required.")).toBeInTheDocument();
    expect(skipSpy).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText(/Skip reason/i), {
      target: { value: "Temporarily absent" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm skip" }));
    await waitFor(() => {
      expect(skipSpy).toHaveBeenCalledWith("tok-1", {
        reason: "Temporarily absent",
        expected_version: 1,
      });
    });

    // Recall appears on skipped token
    vi.spyOn(queueApi, "listQueueTokensApi").mockResolvedValueOnce({
      items: [{ ...sampleToken, status: "skipped", version: 3 }],
      totalCount: 1,
    });
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    const recallSelect = await screen.findByLabelText("Actions for token Q-OPD-GEN-001");
    const recallSpy = vi.spyOn(queueApi, "recallQueueTokenApi").mockResolvedValue({
      data: { ...sampleToken, status: "recalled", version: 4 },
      meta: { request_id: "6", timestamp: "", pagination: null },
      links: null,
    });
    fireEvent.change(recallSelect, { target: { value: "recall" } });
    await waitFor(() => {
      expect(recallSpy).toHaveBeenCalledTimes(1);
    });

    const prioritySpy = vi.spyOn(queueApi, "updateQueueTokenPriorityApi").mockResolvedValue({
      data: { ...sampleToken, priority: 2, version: 2 },
      meta: { request_id: "priority-1", timestamp: "", pagination: null },
      links: null,
    });
    fireEvent.change(screen.getByLabelText("Actions for token Q-OPD-GEN-001"), {
      target: { value: "priority" },
    });
    fireEvent.change(await screen.findByLabelText("New token priority"), {
      target: { value: "2" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save priority" }));
    await waitFor(() => {
      expect(prioritySpy).toHaveBeenCalledWith("tok-1", {
        priority: 2,
        expected_version: 1,
      });
    });

    rerender(<QueueWorkspace language="te" />);
    expect(screen.getByText(/క్యూ మరియు టోకెన్ నిర్వహణ/i)).toBeInTheDocument();
  });

  it("links unscheduled walk-in token via Reception ensure-encounter endpoint", async () => {
    const bareWalkIn: QueueTokenItem = {
      ...sampleToken,
      id: "tok-wi",
      display_token: "Q-OPD-GEN-009",
      appointment_id: null,
      encounter_id: null,
      doctor_id: null,
      doctor_name: null,
      version: 1,
    };
    vi.spyOn(queueApi, "listQueueTokensApi").mockResolvedValue({
      items: [bareWalkIn],
      totalCount: 1,
    });
    const linkSpy = vi
      .spyOn(queueApi, "ensureWalkInEncounterApi")
      .mockResolvedValue({
        data: {
          queue_token: {
            ...bareWalkIn,
            doctor_id: "doc-1",
            doctor_name: "Dr. Arjun Sharma",
            encounter_id: "enc-wi-1",
            version: 2,
          },
          encounter_id: "enc-wi-1",
          encounter_number: "ENC-2026-000209",
          encounter_created: true,
          doctor_id: "doc-1",
          department_id: "dept-opd",
          visit_type: "urgent",
        },
        meta: { request_id: "7", timestamp: "", pagination: null },
        links: null,
      });

    render(<QueueWorkspace language="en" />);
    expect(await screen.findByText("Queue & Token Management")).toBeInTheDocument();
    fireEvent.change(await screen.findByLabelText("Actions for token Q-OPD-GEN-009"), {
      target: { value: "link" },
    });

    fireEvent.change(await screen.findByLabelText(/Visit type/i), {
      target: { value: "urgent" },
    });
    fireEvent.change(await screen.findByLabelText(/Operational reason/i), {
      target: { value: "Acute fever walk-in" },
    });

    fireEvent.click(
      await screen.findByRole("button", { name: "Confirm link encounter" }),
    );

    await waitFor(() => {
      expect(linkSpy).toHaveBeenCalledWith(
        "tok-wi",
        {
          doctor_id: "doc-1",
          visit_type: "urgent",
          reason: "Acute fever walk-in",
          expected_version: 1,
        },
        expect.stringMatching(/^walkin-enc-/),
      );
    });
    expect(
      await screen.findByText(/Encounter ENC-2026-000209 linked to Q-OPD-GEN-009/i),
    ).toBeInTheDocument();
  });
});
