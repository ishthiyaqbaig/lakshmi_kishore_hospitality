import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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

  it("renders overview KPIs, priority attention, and applies period filters on Apply", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      if (String(input).includes("/inventory/overview/")) {
        return response({
          as_of: "2026-12-29T00:00:00Z",
          currency: "INR", period_from: "2026-11-30", period_to: "2026-12-29", store_valuation: [],
          kpis: { stock_valuation_inr: "12500.00", active_items: 8, low_stock_items: 2, out_of_stock_items: 1, expiring_batches: 3, expired_batches: 1 },
          stock_movement_trend: [{ date: "2026-12-29", movement_count: 4 }],
          category_valuation: [{ category: "Consumables", value_inr: "12500.00" }],
          stock_health: { healthy: 5, low_stock: 2, out_of_stock: 1 },
          expiry_distribution: { expired: 1, "0_30_days": 3 },
          action_queue: { pending_stock_requests: 2, pending_verifications: 1, transfers_awaiting_receipt: 0, adjustments_awaiting_approval: 0, quarantined_batches: 0 },
        });
      }
      return response([]);
    });

    render(<InventoryWorkspace activeTab="Overview" />);
    expect((await screen.findAllByText("INR 12500.00")).length).toBeGreaterThan(0);
    expect(screen.getByText("Priority attention")).toBeInTheDocument();
    expect(screen.getByText("Recent stock activity")).toBeInTheDocument();
    expect(screen.getByText("Pending stock verification")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Period"), { target: { value: "90d" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("period=90d"), expect.anything()));
  });

  it("shows an authorization error without synthesizing metrics", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      if (String(input).includes("/inventory/overview/")) {
        return Promise.resolve(new Response(JSON.stringify({ error: { code: "FORBIDDEN", message: "Access denied" } }), { status: 403, headers: { "Content-Type": "application/json" } }));
      }
      return response([]);
    });
    render(<InventoryWorkspace />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Access denied");
    expect(screen.queryByText("Priority attention")).not.toBeInTheDocument();
  });

  it("preserves scope in detail and recent requests and displays genuine zero counts", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.includes("detail=")) return response({ count: 0, results: [] });
      if (url.includes("/inventory/overview/")) return response({
        as_of: "2026-12-29T00:00:00Z", period_from: "2026-12-23", period_to: "2026-12-29",
        currency: "INR", store_valuation: [], category_valuation: [],
        kpis: { stock_valuation_inr: null, active_items: 0, low_stock_items: 0, out_of_stock_items: 0, expiring_batches: 0, expired_batches: 0 },
        stock_movement_trend: [{ date: "2026-12-29", movement_count: 0 }],
        stock_health: { healthy: 0, low_stock: 0 }, expiry_distribution: { expired: 0 },
        action_queue: { pending_stock_requests: null, pending_verifications: 0 },
      });
      return response([]);
    });
    render(<InventoryWorkspace />);
    expect(await screen.findAllByText("Unavailable")).not.toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: /Low-stock items.*View reorder alerts/ }));
    expect(await screen.findByText("0 matching records")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("detail=health%3Alow_stock"), expect.anything());
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("date_from=2026-12-23"), expect.anything());
  });

  it("creates a store through the Stock Requests operation panel", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.includes("/inventory/stores/") && init?.method === "POST") {
        return response({ id: "store-1", store_code: "MAIN", name: "Main Store", store_type: "general", is_active: true }, 201);
      }
      return response([]);
    });

    render(<InventoryWorkspace activeTab="Stock" section="Stock Requests" />);
    fireEvent.change(screen.getByLabelText("Choose inventory action"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Store code"), { target: { value: "MAIN" } });
    fireEvent.change(screen.getByLabelText("Store name"), { target: { value: "Main Store" } });
    fireEvent.change(screen.getByLabelText("Store type"), { target: { value: "general" } });
    fireEvent.click(screen.getByRole("button", { name: "Save store" }));

    expect(await screen.findByText("Submitted. Live records refreshed.")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/inventory/stores/"), expect.objectContaining({ method: "POST" }));
  });

  it("renders Reports tab with movement filters and PDF/Excel export controls", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      if (String(input).includes("/inventory/movements/")) {
        return response([{ id: "mov-1", movement_number: "INVMOV-001", movement_type: "receipt", quantity_delta: "10.000", occurred_at: "2026-12-29T00:00:00Z" }]);
      }
      return response([]);
    });

    render(<InventoryWorkspace activeTab="Stock" permissions={["movement", "batches", "valuation", "report", "stock"].flatMap(resource_code => ["view", "export"].map(action => ({ module_code: "FR-INV", resource_code, action })))} />);
    fireEvent.click(screen.getByRole("button", { name: "Reports" }));
    expect(await screen.findByText("Export PDF")).toBeInTheDocument();
    expect(screen.getByText("Export Excel")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Movement or ref #")).toBeInTheDocument();
  });
});
