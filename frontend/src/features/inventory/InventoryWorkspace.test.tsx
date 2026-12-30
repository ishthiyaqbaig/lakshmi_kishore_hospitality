import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { InventoryWorkspace } from "./InventoryWorkspace";

function response(data: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify({ data, meta: { pagination: { count: Array.isArray(data) ? data.length : 0 } } }), {
    status,
    headers: { "Content-Type": "application/json" },
  }));
}

describe("InventoryWorkspace", () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("renders overview KPIs and action queue from live overview endpoint", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      if (String(input).includes("/inventory/overview/")) {
        return response({
          as_of: "2026-12-29T00:00:00Z",
          currency: "INR",
          kpis: { stock_valuation_inr: "12500.00", active_items: 8, low_stock_items: 2, out_of_stock_items: 1, expiring_batches: 3, expired_batches: 1 },
          stock_movement_trend: [{ date: "2026-12-29", movement_count: 4 }],
          category_valuation: [{ category: "Consumables", value_inr: "12500.00" }],
          stock_health: { healthy: 5, low_stock: 2, out_of_stock: 1 },
          expiry_distribution: { expired: 1, "0_30_days": 3 },
          action_queue: { pending_stock_requests: 2, pending_verifications: 1 },
        });
      }
      return response([]);
    });

    render(<InventoryWorkspace activeTab="Overview" />);
    expect(await screen.findByText("₹12500.00")).toBeInTheDocument();
    expect(screen.getByText("Out-of-stock items")).toBeInTheDocument();
    expect(screen.getByText("Expired batches")).toBeInTheDocument();
    expect(screen.getByText("pending verifications")).toBeInTheDocument();
  });

  it("creates a store through the Stock Requests operation panel", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.includes("/inventory/stores/") && init?.method === "POST") {
        return response({ id: "store-1", store_code: "MAIN", name: "Main Store", store_type: "general", is_active: true }, 201);
      }
      return response([]);
    });

    render(<InventoryWorkspace activeTab="Stock" />);
    fireEvent.change(screen.getByLabelText("Choose inventory action"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Store code"), { target: { value: "MAIN" } });
    fireEvent.change(screen.getByLabelText("Store name"), { target: { value: "Main Store" } });
    fireEvent.change(screen.getByLabelText("Store type"), { target: { value: "general" } });
    fireEvent.click(screen.getByRole("button", { name: "Save store" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Submitted. Live records refreshed.");
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/inventory/stores/"), expect.objectContaining({ method: "POST" }));
  });

  it("renders Reports tab with movement filters and PDF/Excel export controls", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      if (String(input).includes("/inventory/movements/")) {
        return response([{ id: "mov-1", movement_number: "INVMOV-001", movement_type: "receipt", quantity_delta: "10.000" }]);
      }
      return response([]);
    });

    render(<InventoryWorkspace activeTab="Stock" />);
    fireEvent.click(screen.getByRole("button", { name: "Reports" }));
    expect(await screen.findByText("Export PDF")).toBeInTheDocument();
    expect(screen.getByText("Export Excel")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Movement or ref #")).toBeInTheDocument();
  });
});
