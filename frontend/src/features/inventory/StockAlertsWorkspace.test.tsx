import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "@/lib/api/client";
import { StockAlertsWorkspace } from "./StockAlertsWorkspace";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const data = {
  as_of_date: "2026-12-30", expiry_window_days: 30,
  low_stock_items: [{ item_code: "GLV", item_name: "Gloves", store_code: "S1", available_quantity: "3", reorder_level: "5" }],
  maximum_level_breaches: [], expired_batches: [],
  near_expiry_batches: [{ batch_id: "b1", item_code: "GLV", item_name: "Gloves", store_code: "S1", batch_number: "B1", quantity_on_hand: "3", expiry_date: "2027-01-02" }],
  quarantined_batches: [{ batch_id: "b2", item_code: "MASK", store_code: "S1", batch_number: "B2", quantity_on_hand: "4" }],
};
function mockAlerts() {
  return vi.spyOn(client, "apiRequestLive").mockImplementation(async (path, options) => ({
    data: path.startsWith("/inventory/stores/") ? [{ id: "s1", store_code: "S1", name: "Store" }]
      : options?.method === "POST" ? {} : data,
    meta: { pagination: null }, links: null,
  } as never));
}
const update = { module_code: "FR-INV", resource_code: "stock", action: "update" };

it("filters real alert queries and switches categories", async () => {
  const api = mockAlerts();
  render(<StockAlertsWorkspace permissions={[]} />);
  expect(await screen.findByText("Gloves")).toBeInTheDocument();
  fireEvent.change(await screen.findByRole("combobox", { name: "Store" }), { target: { value: "s1" } });
  fireEvent.change(screen.getByRole("combobox", { name: "Expiry window" }), { target: { value: "7" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith(expect.stringContaining("expiry_window_days=7&store_id=s1"), expect.anything()));
  fireEvent.click(screen.getByRole("button", { name: /Expiring soon/ }));
  expect(await screen.findByText("B1")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Quarantine" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox", { name: "Search this alert group" }), { target: { value: "missing" } });
  expect(screen.getByText("No matching alerts")).toBeInTheDocument();
});

it("requires confirmation and a reason before disposing a quarantined batch", async () => {
  const api = mockAlerts();
  render(<StockAlertsWorkspace permissions={[update]} />);
  fireEvent.click(await screen.findByRole("button", { name: /Quarantined/ }));
  fireEvent.click(await screen.findByRole("button", { name: "Dispose" }));
  const form = within(screen.getByRole("region", { name: "Dispose batch" }));
  fireEvent.change(form.getByRole("textbox", { name: "Reason" }), { target: { value: "Damaged" } });
  fireEvent.click(form.getByRole("button", { name: "Dispose batch" }));
  expect(api.mock.calls.some(([path]) => path.includes("/dispose/"))).toBe(false);
  fireEvent.click(form.getByRole("checkbox"));
  fireEvent.click(form.getByRole("button", { name: "Dispose batch" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/inventory/batches/b2/dispose/", expect.objectContaining({
    method: "POST", body: JSON.stringify({ reason: "Damaged" }), headers: expect.objectContaining({ "Idempotency-Key": expect.any(String) }),
  })));
});
