import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ProcurementWorkspace } from "./ProcurementWorkspace";

function response(data: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify({ data, meta: { pagination: { count: Array.isArray(data) ? data.length : 0 } } }), {
    status,
    headers: { "Content-Type": "application/json" },
  }));
}

describe("ProcurementWorkspace", () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("exposes PO approval, GRN post-inventory, and AP handoff controls", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.includes("/procurement/orders/") && init?.method === "POST") {
        return response({ id: "po-1", po_number: "PO-001", supplier_id: "s1", status: "approved", receipt_status: "not_received", created_at: "2026-12-01T12:00:00Z", lines: [] });
      }
      if (url.includes("/procurement/orders/")) {
        return response([{ id: "po-1", po_number: "PO-001", supplier_id: "s1", status: "pending_approval", receipt_status: "not_received", created_at: "2026-12-01T12:00:00Z", lines: [] }]);
      }
      if (url.includes("/procurement/goods-receipts/") && url.includes("/post-inventory/")) {
        return response({ id: "grn-1", status: "posted" });
      }
      if (url.includes("/procurement/supplier-invoices/") && url.includes("/handoff-ap/")) {
        return response({ id: "ap-1", handoff_number: "AP-001", status: "pending_finance" });
      }
      return response([]);
    });

    render(<ProcurementWorkspace activeTab="Purchase orders" permissions={[
      { module_code: "FR-PRO", resource_code: "purchase_orders", action: "view" },
      { module_code: "FR-PRO", resource_code: "purchase_orders", action: "approve" },
    ]} />);
    expect(await screen.findByText("PO-001")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Details" }));
    fireEvent.click(screen.getByRole("button", { name: "Approve order" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm approve" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/procurement/orders/po-1/approve/"), expect.objectContaining({ method: "POST" })));

    fireEvent.click(screen.getByRole("button", { name: "Goods receipts" }));
    fireEvent.change(await screen.findByLabelText("Goods receipt ID"), { target: { value: "grn-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Post to Inventory" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/procurement/goods-receipts/grn-1/post-inventory/"), expect.objectContaining({ method: "POST" })));

    fireEvent.click(screen.getByRole("button", { name: "Invoices" }));
    fireEvent.change(await screen.findByLabelText("Supplier invoice ID"), { target: { value: "inv-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Handoff to Finance AP" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/procurement/supplier-invoices/inv-1/handoff-ap/"), expect.objectContaining({ method: "POST" })));
  });

  it("renders Reports tab with PDF and Excel export buttons", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(() => response({ total_orders: 5 }));
    render(<ProcurementWorkspace activeTab="Reports" />);
    expect(await screen.findByText("Export procurement reports")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "PDF" }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("button", { name: "Excel" }).length).toBeGreaterThan(0);
  });
});
