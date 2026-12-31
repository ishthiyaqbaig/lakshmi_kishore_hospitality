import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "@/lib/api/client";
import { PurchaseOrdersWorkspace } from "./PurchaseOrdersWorkspace";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const permissions = [
  ...["view", "create", "update", "approve", "reject"].map(action => ({ module_code: "FR-PRO", resource_code: "purchase_orders", action })),
  ...["suppliers", "requisitions", "quotations"].map(resource_code => ({ module_code: "FR-PRO", resource_code, action: "view" })),
];
const order = { id: "po1", po_number: "PO-1", supplier_id: "s1", supplier_name: "Supplier One", requisition_id: null,
  quotation_id: null, status: "draft", receipt_status: "not_received", decision_notes: "", created_at: "2026-12-01T12:00:00Z",
  lines: [{ id: "l1", description: "Gloves", quantity: "2.000", unit_of_measure: "box", unit_price: "10.00" }] };
function mockApi() {
  return vi.spyOn(client, "apiRequestLive").mockImplementation(async (path, options) => ({
    data: options?.method ? order : path.includes("/suppliers/") ? [{ id: "s1", supplier_code: "S1", name: "Supplier One" }]
      : path.includes("/requisitions/") || path.includes("/quotations/") ? [] : [order],
    meta: { pagination: { count: 1, total_pages: 1 } }, links: null,
  } as never));
}
it("does not load orders without permission", () => {
  const api = mockApi(); render(<PurchaseOrdersWorkspace permissions={[]} />); expect(api).not.toHaveBeenCalled();
});
it("creates a draft with explicit line values and an idempotency key", async () => {
  const api = mockApi(); render(<PurchaseOrdersWorkspace permissions={permissions} />);
  await screen.findByText("PO-1"); fireEvent.click(screen.getByRole("button", { name: "Create draft order" }));
  const form = within(screen.getByRole("region", { name: "Create draft order" }));
  await form.findByRole("option", { name: /Supplier One/ });
  fireEvent.change(form.getByRole("combobox", { name: "Supplier" }), { target: { value: "s1" } });
  fireEvent.change(form.getByRole("textbox", { name: "Description" }), { target: { value: "Gloves" } });
  fireEvent.change(form.getByRole("spinbutton", { name: "Unit price (INR)" }), { target: { value: "10.00" } });
  fireEvent.click(form.getByRole("button", { name: "Save draft order" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/orders/", expect.objectContaining({
    method: "POST", headers: expect.objectContaining({ "Idempotency-Key": expect.any(String) }),
    body: expect.stringContaining('"description":"Gloves"'),
  })));
});
it("confirms submission from details and filters status", async () => {
  const api = mockApi(); render(<PurchaseOrdersWorkspace permissions={permissions} />);
  await screen.findByText("PO-1"); fireEvent.click(screen.getByRole("button", { name: "Details" }));
  fireEvent.click(screen.getByRole("button", { name: "Submit order" }));
  expect(api).not.toHaveBeenCalledWith("/procurement/orders/po1/submit/", expect.anything());
  fireEvent.click(screen.getByRole("button", { name: "Confirm submit" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/orders/po1/submit/", expect.objectContaining({ method: "POST" })));
  fireEvent.change(screen.getByRole("combobox", { name: "Status" }), { target: { value: "approved" } });
  await waitFor(() => expect(api).toHaveBeenCalledWith(expect.stringContaining("status=approved"), expect.anything()));
});
