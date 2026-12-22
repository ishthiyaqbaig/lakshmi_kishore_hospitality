import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as queueApi from "./api";
import { PublicQueueDisplay } from "./PublicQueueDisplay";

describe("PublicQueueDisplay", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    Reflect.deleteProperty(window, "speechSynthesis");
  });

  it("loads the anonymous public contract and displays tokens without patient identity", async () => {
    const publicDisplaySpy = vi.spyOn(queueApi, "getPublicQueueDisplayApi").mockResolvedValue({
      data: {
        department_id: "dept-opd",
        department_code: "OPD-GEN",
        department_name: "General Medicine",
        queue_date: "2026-12-17",
        timezone: "Asia/Kolkata",
        departments: [{ id: "dept-opd", code: "OPD-GEN", name: "General Medicine" }],
        now_serving: [{
          display_token: "Q-001",
          status: "called",
          counter_label: "Room 1",
        }],
        waiting_next: [],
        summary: { waiting: 0, called: 1, recalled: 0, in_service: 0, skipped: 0, completed: 0, active_total: 1 },
        tokens: [],
      },
      meta: { request_id: "public-1", timestamp: "", pagination: null },
      links: null,
    });

    const speak = vi.fn();
    class MockUtterance {
      lang = "";
      constructor(readonly text: string) {}
    }
    vi.stubGlobal("SpeechSynthesisUtterance", MockUtterance);
    Object.defineProperty(window, "speechSynthesis", {
      configurable: true,
      value: { speak },
    });
    render(<PublicQueueDisplay language="en" />);

    expect(await screen.findByRole("heading", { name: "Patient Queue Display" })).toBeInTheDocument();
    expect(await screen.findByText("Q-001")).toBeInTheDocument();
    expect(screen.getByText("Room 1")).toBeInTheDocument();
    expect(screen.queryByText(/Kiran|NC-2026/i)).not.toBeInTheDocument();
    await waitFor(() => expect(publicDisplaySpy).toHaveBeenCalledWith({}));
    fireEvent.click(screen.getByRole("button", { name: "Enable voice announcements" }));
    publicDisplaySpy.mockResolvedValueOnce({
      data: {
        department_id: "dept-opd",
        department_code: "OPD-GEN",
        department_name: "General Medicine",
        queue_date: "2026-12-17",
        timezone: "Asia/Kolkata",
        departments: [{ id: "dept-opd", code: "OPD-GEN", name: "General Medicine" }],
        now_serving: [{
          display_token: "Q-002",
          status: "called",
          counter_label: "Room 2",
        }],
        waiting_next: [],
        summary: { waiting: 0, called: 1, recalled: 0, in_service: 0, skipped: 0, completed: 0, active_total: 1 },
        tokens: [],
      },
      meta: { request_id: "public-2", timestamp: "", pagination: null },
      links: null,
    });
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(speak).toHaveBeenCalledTimes(1));
    expect(speak.mock.calls[0][0]).toMatchObject({
      text: "Token Q-002, please proceed to Room 2",
      lang: "en-IN",
    });

    publicDisplaySpy.mockResolvedValueOnce({
      data: {
        department_id: "dept-opd",
        department_code: "OPD-GEN",
        department_name: "General Medicine",
        queue_date: "2026-12-17",
        timezone: "Asia/Kolkata",
        departments: [{ id: "dept-opd", code: "OPD-GEN", name: "General Medicine" }],
        now_serving: [{ display_token: "Q-002", status: "called", counter_label: "Room 2" }],
        waiting_next: [],
        summary: { waiting: 0, called: 1, recalled: 0, in_service: 0, skipped: 0, completed: 0, active_total: 1 },
        tokens: [],
      },
      meta: { request_id: "public-3", timestamp: "", pagination: null },
      links: null,
    });
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(publicDisplaySpy).toHaveBeenCalledTimes(3));
    expect(speak).toHaveBeenCalledTimes(1);
  });

  it("keeps the text display usable and explains when speech is unsupported", async () => {
    vi.stubGlobal("SpeechSynthesisUtterance", undefined);
    Reflect.deleteProperty(window, "speechSynthesis");
    vi.spyOn(queueApi, "getPublicQueueDisplayApi").mockResolvedValue({
      data: {
        department_id: "dept-opd",
        department_code: "OPD-GEN",
        department_name: "General Medicine",
        queue_date: "2026-12-17",
        timezone: "Asia/Kolkata",
        departments: [{ id: "dept-opd", code: "OPD-GEN", name: "General Medicine" }],
        now_serving: [],
        waiting_next: [],
        summary: { waiting: 0, called: 0, recalled: 0, in_service: 0, skipped: 0, completed: 0, active_total: 0 },
        tokens: [],
      },
      meta: { request_id: "public-no-speech", timestamp: "", pagination: null },
      links: null,
    });

    render(<PublicQueueDisplay language="en" />);

    expect(await screen.findByRole("heading", { name: "Patient Queue Display" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Voice announcements unavailable" })).toBeDisabled();
    expect(screen.getByText("This device does not support speech; token information remains available on screen.")).toBeInTheDocument();
    expect(screen.getByText("No token is being called")).toBeInTheDocument();
    expect(screen.getByText("No waiting tokens")).toBeInTheDocument();
  });

  it("shows a useful error when the anonymous display API is unavailable", async () => {
    vi.spyOn(queueApi, "getPublicQueueDisplayApi").mockRejectedValue({
      error: { message: "Public queue is temporarily unavailable." },
    });

    render(<PublicQueueDisplay language="en" />);

    expect(await screen.findByText("Public queue is temporarily unavailable.")).toBeInTheDocument();
  });

  it("uses the selected Telugu locale and call text for a newly called token", async () => {
    const publicDisplaySpy = vi.spyOn(queueApi, "getPublicQueueDisplayApi").mockResolvedValue({
      data: {
        department_id: "dept-opd",
        department_code: "OPD-GEN",
        department_name: "General Medicine",
        queue_date: "2026-12-17",
        timezone: "Asia/Kolkata",
        departments: [{ id: "dept-opd", code: "OPD-GEN", name: "General Medicine" }],
        now_serving: [],
        waiting_next: [],
        summary: { waiting: 0, called: 0, recalled: 0, in_service: 0, skipped: 0, completed: 0, active_total: 0 },
        tokens: [],
      },
      meta: { request_id: "public-te-1", timestamp: "", pagination: null },
      links: null,
    });
    const speak = vi.fn();
    class MockUtterance {
      lang = "";
      constructor(readonly text: string) {}
    }
    vi.stubGlobal("SpeechSynthesisUtterance", MockUtterance);
    Object.defineProperty(window, "speechSynthesis", {
      configurable: true,
      value: { speak, cancel: vi.fn() },
    });

    render(<PublicQueueDisplay language="te" />);
    expect(await screen.findByRole("heading", { name: "రోగుల క్యూలు" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "తెలుగు ప్రకటనలు ప్రారంభించండి" }));
    publicDisplaySpy.mockResolvedValueOnce({
      data: {
        department_id: "dept-opd",
        department_code: "OPD-GEN",
        department_name: "General Medicine",
        queue_date: "2026-12-17",
        timezone: "Asia/Kolkata",
        departments: [{ id: "dept-opd", code: "OPD-GEN", name: "General Medicine" }],
        now_serving: [{ display_token: "Q-003", status: "called", counter_label: "Room 3" }],
        waiting_next: [],
        summary: { waiting: 0, called: 1, recalled: 0, in_service: 0, skipped: 0, completed: 0, active_total: 1 },
        tokens: [],
      },
      meta: { request_id: "public-te-2", timestamp: "", pagination: null },
      links: null,
    });
    fireEvent.click(screen.getByRole("button", { name: "రిఫ్రెష్" }));

    await waitFor(() => expect(speak).toHaveBeenCalledTimes(1));
    expect(speak.mock.calls[0][0]).toMatchObject({
      text: "టోకెన్ Q-003, Room 3 వద్దకు రండి",
      lang: "te-IN",
    });
  });
});
