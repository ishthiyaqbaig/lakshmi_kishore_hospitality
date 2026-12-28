import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { InventoryWorkspace } from "./InventoryWorkspace";

function response(data: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify({ data, meta: { pagination: { count: Array.isArray(data) ? data.length : 0 } } }), {
    status,
    headers: { "Content-Type": "application/json" },
  }));
}

describe("InventoryWorkspace", () => {
  afterEach(() => vi.restoreAllMocks());

  it("creates a store through the inventory API and refreshes its register", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.includes("/inventory/stores/") && init?.method === "POST") {
        return response({ id: "store-1", store_code: "MAIN", name: "Main Store", store_type: "general", is_active: true });
      }
      if (url.includes("/inventory/stores/")) {
        return response([{ id: "store-1", store_code: "MAIN", name: "Main Store", store_type: "general", is_active: true }]);
      }
      return response([]);
    });

    render(<InventoryWorkspace activeTab="Stores" />);
    await screen.findByText("Store code");
    fireEvent.change(screen.getByLabelText("Store code"), { target: { value: "MAIN" } });
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Main Store" } });
    fireEvent.click(screen.getByRole("button", { name: "Create store" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Store created.");
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/inventory/stores/"), expect.objectContaining({ method: "POST" }));
    expect(await screen.findByText("MAIN")).toBeInTheDocument();
  });

  it("creates a configured item and exposes batch and expiry tracking flags", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.includes("/inventory/items/") && init?.method === "POST") {
        return response({ id: "item-1", item_code: "GAUZE-1", item_name: "Gauze", category: "Dressing", unit_of_measure: "pack", reorder_level: "1.000", is_batch_tracked: true, is_expiry_tracked: true, is_active: true });
      }
      if (url.includes("/inventory/items/")) {
        return response([{ id: "item-1", item_code: "GAUZE-1", item_name: "Gauze", category: "Dressing", unit_of_measure: "pack", reorder_level: "1.000", is_batch_tracked: true, is_expiry_tracked: true, is_active: true }]);
      }
      return response([]);
    });

    render(<InventoryWorkspace activeTab="Items" />);
    await screen.findByText("Item code");
    fireEvent.change(screen.getByLabelText("Item code"), { target: { value: "GAUZE-1" } });
    fireEvent.change(screen.getByLabelText("Item name"), { target: { value: "Gauze" } });
    fireEvent.change(screen.getByLabelText("Category"), { target: { value: "Dressing" } });
    fireEvent.change(screen.getByLabelText("Unit of measure"), { target: { value: "pack" } });
    fireEvent.change(screen.getByLabelText("Reorder level"), { target: { value: "1.000" } });
    fireEvent.click(screen.getByLabelText("Batch tracked"));
    fireEvent.click(screen.getByLabelText("Expiry tracked"));
    fireEvent.click(screen.getByRole("button", { name: "Create item" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Item created.");
    const postCall = fetchMock.mock.calls.find((call) => call[1]?.method === "POST");
    expect(postCall).toBeDefined();
    expect(JSON.parse(String(postCall?.[1]?.body))).toMatchObject({
      item_code: "GAUZE-1",
      is_batch_tracked: true,
      is_expiry_tracked: true,
    });
  });

  it("lists recorded batches read-only", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      if (String(input).includes("/inventory/batches/")) {
        return response([{ id: "batch-1", item_code: "GLOVE-01", item_name: "Gloves", store_code: "MAIN", store_name: "Main Store", batch_number: "LOT-1", expiry_date: "2027-02-01", quantity_on_hand: "5.000", status: "available" }]);
      }
      return response([]);
    });

    render(<InventoryWorkspace activeTab="Batches" />);
    expect(await screen.findByText("LOT-1")).toBeInTheDocument();
    expect(screen.getByText("Stock batches")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /create batch/i })).not.toBeInTheDocument();
  });
});
