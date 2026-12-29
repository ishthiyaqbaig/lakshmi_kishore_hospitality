import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { FinancePayableSupport } from "./FinancePayableSupport";

const request = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api/client", () => ({ apiRequest: request, apiUrl: (path: string) => path }));

const invoice = { id: "inv", invoice_date: "2026-12-10", invoice_number: "AP", status: "draft" };
const refresh = vi.fn();
const props = { invoice, refresh, documents: false, plans: false, upload: false, edit: false };
beforeEach(() => {
  request.mockReset();
  refresh.mockReset();
});

it("only exposes scanned downloads and requests only authorized data", async () => {
  request.mockResolvedValue({ data: ["safe", "quarantined", "rejected"].map((status) => ({
    status, id: status, file_size_bytes: 5, original_filename: status + ".pdf",
  })) });
  render(<FinancePayableSupport {...props} documents />);
  expect(await screen.findByRole("link")).toHaveAttribute("href", "/finance/payables/inv/documents/safe/download/");
  expect(screen.queryByText("Retry scan")).toBeNull();
  expect(screen.queryByText("Upload evidence")).toBeNull();
  expect(request.mock.calls.every(([path]) => path.endsWith("/documents/"))).toBe(true);
});

it("clears a schedule with its current revision and retains the reason on conflict", async () => {
  request.mockResolvedValue({ data: [{ version: 4, reason: "Old", planned_date: "2026-12-12" }] });
  render(<FinancePayableSupport {...props} plans edit />);
  const reason = await screen.findByLabelText("Schedule reason");
  fireEvent.change(reason, { target: { value: "Rescheduling" } });
  request.mockRejectedValueOnce(new Error("Plan changed"));
  fireEvent.click(screen.getByText("Save schedule"));
  expect(await screen.findByRole("alert")).toHaveTextContent("Plan changed");
  expect(reason).toHaveValue("Rescheduling");
  expect(request).toHaveBeenLastCalledWith("/finance/payables/inv/plans/", {
    method: "POST", body: JSON.stringify({version: 4, planned_date: null, reason: "Rescheduling"}),
  });
  expect(refresh).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("Save schedule"));
  await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
});

it("prevents evidence uploads and plan edits after settlement", async () => {
  request.mockResolvedValue({ data: [] });
  render(<FinancePayableSupport {...props} invoice={{ ...invoice, status: "paid" }} plans edit documents upload />);
  await screen.findByText(/Unscheduled/);
  expect(screen.queryByText("Save schedule")).toBeNull();
  expect(screen.queryByText("Upload evidence")).toBeNull();
});
