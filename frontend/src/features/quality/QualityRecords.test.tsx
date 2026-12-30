import { beforeAll } from "vitest";
beforeAll(() => {
  if (!HTMLDialogElement.prototype.showModal) HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  if (!HTMLDialogElement.prototype.close) HTMLDialogElement.prototype.close = function () { this.open = false; };
});
import { MemoryRouter } from "react-router-dom";
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequestLive } from "@/lib/api/client";
import { QualityRecords } from "./QualityRecords";
vi.mock("@/lib/api/client", () => ({ apiRequestLive: vi.fn() }));
afterEach(() => { cleanup(); vi.resetAllMocks(); });
it("uses authorized exact lookup and displays canonical infection and CAPA fields", async () => {
  vi.mocked(apiRequestLive).mockResolvedValue({ data: [{ id: "record", surveillance_number: "INF-1", clinical_or_unit_notes: "Review procedure" }], meta: { request_id: null, timestamp: "2026-12-28T00:00:00Z", pagination: null }, links: null } as Awaited<ReturnType<typeof apiRequestLive>>);
  render(<MemoryRouter><QualityRecords resource="infections" recordId="record" query="date_from=2026-12-01" label="Reports" page={2} setPage={vi.fn()} back={vi.fn()} openRecord={vi.fn()} /></MemoryRouter>);
  await screen.findByText("INF-1");
  expect(screen.getByText("Review procedure")).toBeInTheDocument();
  expect(apiRequestLive).toHaveBeenCalledWith("/quality/infections/?record_id=record&page=1&page_size=20", expect.anything());
});
it("uses server totals and forwards page navigation", async () => {
  vi.mocked(apiRequestLive).mockResolvedValue({ data: [{ id: "record", incident_number: "INC-1" }], meta: { request_id: null, timestamp: "2026-12-28T00:00:00Z", pagination: { count: 41, total_pages: 3 } }, links: null } as Awaited<ReturnType<typeof apiRequestLive>>);
  const setPage = vi.fn();
  render(<MemoryRouter><QualityRecords resource="incidents" recordId={null} query="severity=major" label="Incidents" page={2} setPage={setPage} back={vi.fn()} openRecord={vi.fn()} /></MemoryRouter>);
  await screen.findByText(/41 matching reports/);
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  expect(setPage).toHaveBeenCalledWith(3);
  expect(apiRequestLive).toHaveBeenCalledWith("/quality/incidents/?severity=major&page=2&page_size=20", expect.anything());
});
