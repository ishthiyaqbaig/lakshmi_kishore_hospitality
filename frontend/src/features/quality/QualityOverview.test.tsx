import { beforeAll } from "vitest";
beforeAll(() => {
  if (!HTMLDialogElement.prototype.showModal) HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  if (!HTMLDialogElement.prototype.close) HTMLDialogElement.prototype.close = function () { this.open = false; };
});
import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequestLive } from "@/lib/api/client";
import { QualityOverview } from "./QualityOverview";

vi.mock("@/lib/api/client", () => ({ apiRequestLive: vi.fn() }));
const request = vi.mocked(apiRequestLive);
const report = (total = 0) => ({ incidents: { total }, grievances: { total: 0 }, infection_control: { total: 0 }, capas: { total: 0 }, available_departments: [{ id: "dept", name: "Emergency" }], priority_attention: {}, recent_activity: [] });
const envelope = (data: unknown) => ({ data, meta: { request_id: null, timestamp: "2026-12-28T00:00:00Z", pagination: null }, links: null }) as Awaited<ReturnType<typeof apiRequestLive>>;
function mount() { return render(<MemoryRouter initialEntries={["/portal/quality?q_period=custom&q_from=2026-12-01&q_to=2026-12-20"]}><QualityOverview /></MemoryRouter>); }
afterEach(cleanup);
beforeEach(() => { request.mockReset(); request.mockResolvedValue(envelope(report())); });

describe("Quality shared dashboard requests", () => {
  it("applies drafts only on Apply, refreshes applied scope and clears to defaults", async () => {
    mount();
    await screen.findByText("Priority attention");
    expect(request).toHaveBeenCalledTimes(1);
    fireEvent.change(screen.getByLabelText("Department"), { target: { value: "dept" } });
    fireEvent.change(screen.getByLabelText("Reporting period"), { target: { value: "7" } });
    expect(request).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
    expect(request.mock.calls[1][0]).toContain("department_id=dept");
    await screen.findByText("Priority attention");
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(request).toHaveBeenCalledTimes(3));
    expect(request.mock.calls[2][0]).toBe(request.mock.calls[1][0]);
    await screen.findByText("Priority attention");
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    await waitFor(() => expect(request).toHaveBeenCalledTimes(4));
    expect(request.mock.calls[3][0]).not.toContain("department_id");
    expect(screen.getByLabelText("Reporting period")).toHaveValue("30");
  });
  it("aborts obsolete requests and ignores late responses", async () => {
    let resolveOld!: (value: Awaited<ReturnType<typeof apiRequestLive>>) => void;
    request.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }));
    mount();
    fireEvent.change(screen.getByLabelText("Reporting period"), { target: { value: "7" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await screen.findByText("Priority attention");
    expect(request.mock.calls[0][1]?.signal?.aborted).toBe(true);
    await act(async () => resolveOld(envelope(report(999))));
    expect(screen.queryByText("999")).not.toBeInTheDocument();
  });
  it("opens current priorities without reporting dates and returns to the applied dashboard", async () => {
    mount();
    await screen.findByText("Priority attention");
    request.mockResolvedValueOnce(envelope({ forms: {}, departments: [], user_id: "u1", exports: [] })).mockResolvedValueOnce(envelope([]));
    fireEvent.click(screen.getByRole("button", { name: /Critical unresolved incidents/ }));
    await screen.findByText("No matching incidents");
    const url = String(request.mock.calls.find(([url]) => String(url).includes("/quality/incidents/?") && (String(url).includes("priority=") || String(url).includes("severity=")))?.[0]);
    expect(url).toContain("priority=critical_unresolved");
    expect(url).not.toContain("date_from");
    fireEvent.click(screen.getByRole("button", { name: /Quality overview/ }));
    expect(screen.getByLabelText("From")).toHaveValue("2026-12-01");
  });
});

it("opens an accessible severity value using the applied date scope", async () => {
  const data = report();
  request.mockResolvedValueOnce(envelope({ ...data, incidents: { total: 2, by_severity: [{ severity: "major", count: 2 }] } }));
  mount();
  await screen.findByText("Priority attention");
  request.mockResolvedValueOnce(envelope({ forms: {}, departments: [], user_id: "u1", exports: [] })).mockResolvedValueOnce(envelope([]));
  fireEvent.click(screen.getByRole("button", { name: "major 2" }));
  await screen.findByText("No matching incidents");
  const url = String(request.mock.calls.find(([url]) => String(url).includes("/quality/incidents/?") && (String(url).includes("priority=") || String(url).includes("severity=")))?.[0]);
  expect(url).toContain("severity=major");
  expect(url).toContain("date_from=2026-12-01");
  expect(url).toContain("date_to=2026-12-20");
});
