import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "@/lib/api/client";
import { GoodsReceiptsWorkspace } from "./GoodsReceiptsWorkspace";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const permissions = [
  ...["view", "create"].map(action => ({ module_code: "FR-PRO", resource_code: "goods_receipts", action })),
  { module_code: "FR-PRO", resource_code: "purchase_orders", action: "view" },
  { module_code: "FR-PRO", resource_code: "inspections", action: "create" },
];
const receipt = { id: "g1", grn_number: "GRN-1", purchase_order_id: "p1", po_number: "PO-1", supplier_name: "Supplier One",
  target_store_id: "s1", target_store_name: "Store One", delivery_reference: "", received_at: "2026-12-01T12:00:00Z",
  lines: [{ id: "gline", purchase_order_line_id: "pline", inventory_item_id: "i1", description: "Gloves",
    quantity_received: "2.000", accepted_quantity: "0.000", rejected_quantity: "0.000", quarantined_quantity: "0.000",
    inspection_status: "pending", inventory_posted: false }] };
function mockApi() {
  return vi.spyOn(client, "apiRequestLive").mockImplementation(async (path, options) => ({
    data: options?.method ? receipt : path.includes("/orders/") ? [{ id: "p1", po_number: "PO-1", supplier_name: "Supplier One",
      receipt_status: "not_received", target_store_id: "s1", lines: [{ id: "pline", description: "Gloves", quantity: "5.000", unit_of_measure: "box" }] }]
      : path.includes("goods-receipt-stores") ? [{ id: "s1", store_code: "S1", name: "Store One" }] : [receipt],
    meta: { pagination: { count: 1, total_pages: 1 } }, links: null,
  } as never));
}
it("does not fetch without permission", () => {
  const api = mockApi(); render(<GoodsReceiptsWorkspace permissions={[]} />); expect(api).not.toHaveBeenCalled();
});
it("records only outstanding quantities with an idempotency key", async () => {
  const api = mockApi(); render(<GoodsReceiptsWorkspace permissions={permissions} />);
  await screen.findByText("GRN-1"); fireEvent.click(screen.getByRole("button", { name: "Record receipt" }));
  const form = within(screen.getByRole("region", { name: "Record receipt" }));
  await form.findByRole("option", { name: /PO-1/ });
  fireEvent.change(form.getByRole("combobox", { name: "Purchase order" }), { target: { value: "p1" } });
  await form.findByText(/Remaining 3.000/);
  fireEvent.change(form.getByRole("spinbutton", { name: "Received quantity" }), { target: { value: "3" } });
  fireEvent.click(form.getByRole("button", { name: "Save receipt" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/goods-receipts/", expect.objectContaining({
    method: "POST", headers: expect.objectContaining({ "Idempotency-Key": expect.any(String) }),
    body: expect.stringContaining('"quantity_received":"3"'),
  })));
});
it("records inspection separately from inventory posting", async () => {
  const api = mockApi(); render(<GoodsReceiptsWorkspace permissions={permissions} />);
  await screen.findByText("GRN-1"); fireEvent.click(screen.getByRole("button", { name: "Details" }));
  fireEvent.click(screen.getByRole("button", { name: "Record inspection" }));
  fireEvent.change(screen.getByRole("combobox", { name: "Result" }), { target: { value: "partially_accepted" } });
  fireEvent.change(screen.getByRole("spinbutton", { name: "Accepted quantity" }), { target: { value: "1" } });
  fireEvent.change(screen.getByRole("spinbutton", { name: "Rejected quantity" }), { target: { value: "1" } });
  fireEvent.click(screen.getByRole("button", { name: "Confirm inspection" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/goods-receipts/g1/inspect/", expect.objectContaining({
    body: expect.stringContaining('"post_to_inventory":false'),
  })));
});
