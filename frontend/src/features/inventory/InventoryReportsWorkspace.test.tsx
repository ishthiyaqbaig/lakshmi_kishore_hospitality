import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "@/lib/api/client";
import { InventoryReportsWorkspace } from "./InventoryReportsWorkspace";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const permissions = ["movement","batches","valuation","reconciliation","verification","adjustment","report","stock"].flatMap(resource_code =>
  ["view","export"].map(action => ({ module_code: "FR-INV", resource_code, action })));
function mockReports() {
  return vi.spyOn(client, "apiRequestLive").mockImplementation(async path => ({
    data: path.startsWith("/inventory/stores/") ? [{ id: "s1", store_code: "S1", name: "Main" }]
      : path.startsWith("/inventory/valuation/") ? { total_stock_value_inr: "120", reserved_stock_value_inr: "20", available_stock_value_inr: "100", by_store: [{ store_code: "S1", store_name: "Main", total_value_inr: "120", reserved_value_inr: "20", available_value_inr: "100" }], by_category: [{ category: "Supplies", total_value_inr: "120" }] }
      : path.startsWith("/inventory/reconciliation/") ? { total_batches: 1, matched_batches: 0, mismatched_batches: [{ batch_id: "B1", item_code: "GLV", store_code: "S1", batch_qoh: "2", ledger_qoh: "1" }], untracked_legacy_batches: [] }
      : [{ movement_number: "M1", movement_type: "opening_stock", quantity_delta: "3", total_value: "30", occurred_at: "2026-12-30" }],
    meta: { pagination: { total_pages: 2, count: 51 } }, links: null,
  } as never));
}

it("applies movement filters and pages through the API", async () => {
  const api = mockReports();
  render(<InventoryReportsWorkspace permissions={permissions} />);
  expect(await screen.findByText("M1")).toBeInTheDocument();
  fireEvent.change(await screen.findByRole("combobox", { name: "Store" }), { target: { value: "s1" } });
  fireEvent.change(screen.getByRole("textbox", { name: "Search" }), { target: { value: "M1" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith(expect.stringContaining("store_id=s1&page=1&page_size=50&search=M1"), expect.anything()));
  fireEvent.click(await screen.findByRole("button", { name: "Next" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith(expect.stringContaining("page=2"), expect.anything()));
});

it("renders valuation breakdowns and reconciliation with appropriate access", async () => {
  mockReports();
  render(<InventoryReportsWorkspace permissions={permissions} />);
  fireEvent.click(screen.getByRole("button", { name: "Stock valuation" }));
  expect((await screen.findAllByText("₹120.00")).length).toBeGreaterThan(0);
  fireEvent.click(screen.getByRole("button", { name: "By category" }));
  expect(screen.getByText("Supplies")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Balance reconciliation" }));
  expect(await screen.findByText("B1")).toBeInTheDocument();
  expect(screen.getByText("Untracked legacy batches")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Export Excel" })).toBeInTheDocument();
});

it("hides reports and exports without the required permissions", async () => {
  mockReports();
  render(<InventoryReportsWorkspace permissions={[{ module_code: "FR-INV", resource_code: "verification", action: "view" }]} />);
  expect(screen.getByRole("button", { name: "Verification history" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Stock movements" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Export Excel" })).not.toBeInTheDocument();
});
