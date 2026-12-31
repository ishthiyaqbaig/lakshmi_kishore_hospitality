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
      if (url.includes("/procurement/goods-receipts/") && !init?.method) {
        return response([{ id: "grn-1", grn_number: "GRN-001", purchase_order_id: "po-1", po_number: "PO-001",
          supplier_name: "Supplier", target_store_id: "store-1", target_store_name: "Store", received_at: "2026-12-01T12:00:00Z",
          lines: [{ id: "gl-1", purchase_order_line_id: "pl-1", inventory_item_id: "item-1", description: "Gloves",
            quantity_received: "2", accepted_quantity: "2", rejected_quantity: "0", quarantined_quantity: "0",
            inspection_status: "passed", inventory_posted: false }] }]);
      }
      if (url.includes("/procurement/goods-receipts/") && url.includes("/post-inventory/")) {
        return response({ id: "grn-1", grn_number: "GRN-001", lines: [] });
      }
      if (url.includes("/procurement/supplier-invoices/inv-1/match/")) {
        return response({ comparison_result: "exact_match", line_total: "20.00", variances: [], lines: [] });
      }
      if (url.includes("/procurement/supplier-invoices/") && !init?.method && !url.includes("/handoff-ap/")) {
        return response([{ id: "inv-1", invoice_number: "INV-1", supplier_name: "Supplier", po_number: "PO-001", invoice_date: "2026-12-01", submitted_amount: "20.00", ap_handoff_status: "not_posted", lines: [] }]);
      }
      if (url.includes("/procurement/supplier-invoices/") && url.includes("/handoff-ap/")) {
        return response({ id: "ap-1", handoff_number: "AP-001", status: "pending_finance" });
      }
      return response([]);
    });

    render(<ProcurementWorkspace activeTab="Purchase orders" permissions={[
      { module_code: "FR-PRO", resource_code: "purchase_orders", action: "view" },
      { module_code: "FR-PRO", resource_code: "purchase_orders", action: "approve" },
      { module_code: "FR-PRO", resource_code: "goods_receipts", action: "view" },
      { module_code: "FR-PRO", resource_code: "goods_receipts", action: "create" },
      { module_code: "FR-PRO", resource_code: "supplier_invoices", action: "view" },
      { module_code: "FR-PRO", resource_code: "supplier_invoices", action: "create" },
      { module_code: "FR-PRO", resource_code: "supplier_invoices", action: "approve" },
    ]} />);
    expect(await screen.findByText("PO-001")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Details" }));
    fireEvent.click(screen.getByRole("button", { name: "Approve order" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm approve" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/procurement/orders/po-1/approve/"), expect.objectContaining({ method: "POST" })));

    fireEvent.click(screen.getByRole("button", { name: "Goods receipts" }));
    await screen.findByText("GRN-001");
    fireEvent.click(screen.getByRole("button", { name: "Details" }));
    fireEvent.click(screen.getByRole("button", { name: "Post to Inventory" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm posting" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/procurement/goods-receipts/grn-1/post-inventory/"), expect.objectContaining({ method: "POST" })));

    fireEvent.click(screen.getByRole("button", { name: "Invoices" }));
    await screen.findByText("INV-1");
    fireEvent.click(screen.getByRole("button", { name: "Review" }));
    fireEvent.click(await screen.findByRole("button", { name: "Handoff to Finance AP" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm handoff" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/procurement/supplier-invoices/inv-1/handoff-ap/"), expect.objectContaining({ method: "POST" })));
  });

  it("renders Reports tab with PDF and Excel export buttons", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(() => response({
      currency: "INR", requisitions_count: 5, purchase_orders_count: 2, approved_po_commitment_inr: "100.00",
      supplier_invoices_count: 1, invoiced_amount_inr: "50.00", pending_inspection_lines: 0, inventory_posted_lines: 1,
      quantities: { received: "2", accepted: "2", quarantined: "0", rejected: "0", returned_to_supplier: "0" }
    }));
    render(<ProcurementWorkspace activeTab="Reports" permissions={[
      { module_code: "FR-PRO", resource_code: "reports", action: "view" },
      { module_code: "FR-PRO", resource_code: "purchase_orders", action: "view" }
    ]} />);
    expect(await screen.findByText("Export reports")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /as PDF/ }).length).toBe(5);
    expect(screen.getAllByRole("button", { name: /as Excel/ }).length).toBe(5);
  });
});
