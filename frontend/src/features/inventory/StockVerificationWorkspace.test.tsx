import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "@/lib/api/client";
import * as operations from "./api";
import { StockVerificationWorkspace } from "./StockVerificationWorkspace";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const p = (action: string) => ({ module_code: "FR-INV", resource_code: "verification", action });
const sheet = { id: "v1", verification_number: "VER-001", store_id: "s1", status: "submitted",
  verification_type: "ad_hoc", counted_by_id: "counter", created_at: "2026-12-30", scheduled_for: null,
  lines: [{ stock_batch_id: "b1", system_quantity: "20", expected_quantity: "20", counted_quantity: "18", variance_quantity: "-2", recount_quantity: null }] };
function mockLists() {
  vi.spyOn(client, "apiRequestLive").mockImplementation(async path => ({
    data: path.startsWith("/inventory/verifications/") ? [sheet]
      : path.startsWith("/inventory/stores/") ? [{ id: "s1", store_code: "S1", name: "Store" }]
      : path.startsWith("/inventory/batches/") ? [{ id: "b1", batch_number: "B1", item_name: "Gloves", quantity_on_hand: "20" }] : [],
    meta: { pagination: null }, links: null,
  } as never));
}

it("shows count details and requires an independent reviewer", async () => {
  mockLists();
  render(<StockVerificationWorkspace permissions={[p("view"), p("approve")]} currentUserId="counter" />);
  expect(await screen.findByText("VER-001")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Review" })).not.toBeInTheDocument();
  expect(screen.getByText("Independent review required")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Details" }));
  expect(screen.getByText("-2")).toBeInTheDocument();
  cleanup();
  render(<StockVerificationWorkspace permissions={[p("view"), p("approve")]} currentUserId="reviewer" />);
  fireEvent.click(await screen.findByRole("button", { name: "Review" }));
  expect(screen.getByRole("button", { name: "Approve verification" })).toBeInTheDocument();
});

it("creates scheduled sheets without submitting them immediately", async () => {
  mockLists();
  const create = vi.spyOn(operations, "createVerification").mockResolvedValue({} as never);
  render(<StockVerificationWorkspace permissions={[p("view"), p("create")]} currentUserId="counter" />);
  fireEvent.click(screen.getByRole("button", { name: "New verification" }));
  const form = within(screen.getByRole("region", { name: "New verification" }));
  await waitFor(() => expect(form.getByRole("option", { name: /S1 - Store/ })).toBeInTheDocument());
  fireEvent.change(form.getByRole("combobox", { name: "Store" }), { target: { value: "s1" } });
  fireEvent.change(form.getByRole("combobox", { name: "Verification type" }), { target: { value: "scheduled" } });
  fireEvent.change(form.getByLabelText("Scheduled time"), { target: { value: "2027-01-02T10:00" } });
  await waitFor(() => expect(form.getByRole("option", { name: /B1 - Gloves/ })).toBeInTheDocument());
  fireEvent.change(form.getByRole("combobox", { name: "Batch" }), { target: { value: "b1" } });
  fireEvent.change(form.getByRole("spinbutton", { name: "Counted quantity" }), { target: { value: "18" } });
  fireEvent.click(form.getByRole("button", { name: "New verification" }));
  await waitFor(() => expect(create).toHaveBeenCalledWith(expect.objectContaining({
    store_id: "s1", verification_type: "scheduled", submit_immediately: false,
    lines: [expect.objectContaining({ stock_batch_id: "b1", counted_quantity: "18" })],
  }), expect.any(String)));
});
