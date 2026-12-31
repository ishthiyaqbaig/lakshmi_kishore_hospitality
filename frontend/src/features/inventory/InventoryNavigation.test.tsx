import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { InventoryWorkspace } from "./InventoryWorkspace";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("opens the stock register independently of the overview", async () => {
  const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(input => Promise.resolve(new Response(JSON.stringify({
    data: String(input).includes("/inventory/batches/") ? [{
      id: "batch-1", item_code: "ITEM-1", item_name: "Demo gloves", store_code: "S1", store_name: "Main store",
      batch_number: "B1", quantity_on_hand: "5", reserved_quantity: "1", available_quantity: "4",
      expiry_date: null, status: "active",
    }] : [],
    meta: { pagination: null },
  }), { headers: { "Content-Type": "application/json" } })));
  const navigate = vi.fn();
  render(<InventoryWorkspace activeTab="Stock" onNavigateSection={navigate} />);
  expect(await screen.findByRole("heading", { name: "Stock register" })).toBeInTheDocument();
  expect(await screen.findByText("Demo gloves")).toBeInTheDocument();
  expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/inventory/batches/"), expect.anything());
  expect(screen.queryByText("Inventory at a glance")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Overview" }));
  expect(navigate).toHaveBeenCalledWith("Overview");
});
