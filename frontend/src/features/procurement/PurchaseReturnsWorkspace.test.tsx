import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "@/lib/api/client";
import { PurchaseReturnsWorkspace } from "./PurchaseReturnsWorkspace";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const permissions = ["returns", "goods_receipts"].flatMap(resource_code => ["view", "create", "update"].map(action => ({ module_code: "FR-PRO", resource_code, action })));
const record = { id: "ret1", return_number: "RET-1", grn_number: "GRN-1", po_number: "PO-1", supplier_name: "Supplier One", status: "draft", reason: "Damaged", dispatch_reference: "", dispatched_at: null, created_at: "2026-12-01T12:00:00Z", lines: [] };
function mockApi() {
  return vi.spyOn(client, "apiRequestLive").mockImplementation(async (path, options) => ({
    data: options?.method ? { ...record, status: "dispatched" } : path.includes("return-options") ? [{ id: "l1", description: "Gloves", unit_of_measure: "box", sources: { rejected: "2.000" } }]
      : path.includes("goods-receipts") ? [{ id: "g1", grn_number: "GRN-1", po_number: "PO-1", supplier_name: "Supplier One", lines: [{ inspection_status: "rejected" }] }] : [record],
    meta: { pagination: { count: 1, total_pages: 1 } }, links: null,
  } as never));
}
it("does not load without return viewing permission", () => {
  const api = mockApi(); render(<PurchaseReturnsWorkspace permissions={[]} />); expect(api).not.toHaveBeenCalled();
});
it("creates a draft using a scoped receipt line and idempotency key", async () => {
  const api = mockApi(); render(<PurchaseReturnsWorkspace permissions={permissions} />);
  await screen.findByText("RET-1"); fireEvent.click(screen.getByRole("button", { name: "Create return" }));
  await screen.findByRole("option", { name: /GRN-1/ });
  fireEvent.change(screen.getByRole("combobox", { name: "Goods receipt" }), { target: { value: "g1" } });
  await screen.findByText("Gloves");
  fireEvent.change(screen.getByRole("combobox", { name: "Return source" }), { target: { value: "rejected" } });
  fireEvent.change(screen.getByRole("spinbutton", { name: "Return quantity" }), { target: { value: "1" } });
  fireEvent.change(screen.getByRole("textbox", { name: "Return reason" }), { target: { value: "Damaged" } });
  fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/returns/", expect.objectContaining({ method: "POST", headers: expect.objectContaining({ "Idempotency-Key": expect.any(String) }), body: expect.stringContaining('"quantity_returned":"1"') })));
});
it("requires confirmation before dispatch", async () => {
  const api = mockApi(); render(<PurchaseReturnsWorkspace permissions={permissions} />);
  await screen.findByText("RET-1"); fireEvent.click(screen.getByRole("button", { name: "Details" }));
  fireEvent.click(screen.getByRole("button", { name: "Dispatch return" }));
  expect(api.mock.calls.some(([p]) => String(p).includes("/dispatch/"))).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Confirm dispatch" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/returns/ret1/dispatch/", expect.objectContaining({ method: "POST" })));
});
