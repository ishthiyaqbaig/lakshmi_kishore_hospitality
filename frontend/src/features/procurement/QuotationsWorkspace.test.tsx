import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "@/lib/api/client";
import { QuotationsWorkspace } from "./QuotationsWorkspace";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const permissions = [
  ...["view", "create"].map(action => ({ module_code: "FR-PRO", resource_code: "quotations", action })),
  ...["requisitions", "suppliers"].map(resource_code => ({ module_code: "FR-PRO", resource_code, action: "view" })),
];
const quote = { id: "q1", requisition_id: "r1", requisition_number: "PRQ-1", supplier_id: "s1",
  supplier_code: "S1", supplier_name: "Supplier One", quotation_reference: "QUOTE-1", quoted_at: "2026-12-01T12:00:00Z",
  valid_until: null, rfq_number: null, is_selected: false, notes: "", lines: [{ id: "l1", requisition_line_id: "a1", description: "Gloves", quantity: "2.000", unit_price: "10.00" }] };
function mockApi() {
  return vi.spyOn(client, "apiRequestLive").mockImplementation(async (path, options) => ({
    data: options?.method ? quote : path.includes("/quotations/compare/") ? { comparison_basis: "Prices only", quotations: [{ quotation_id: "q1", supplier_name: "Supplier One", quotation_reference: "QUOTE-1", quoted_total: "20.00", is_selected: false, lines: [] }] }
      : path.includes("/requisitions/") ? (path.includes("status=submitted") ? [{ id: "r1", requisition_number: "PRQ-1", status: "submitted", lines: [{ id: "a1", description: "Gloves", quantity: "2.000" }, { id: "a2", description: "Masks", quantity: "3.000" }] }] : [])
      : path.includes("/suppliers/") ? [{ id: "s1", supplier_code: "S1", name: "Supplier One" }]
      : path.includes("/rfqs/") ? [] : [quote],
    meta: { pagination: { count: 1, total_pages: 1 } }, links: null,
  } as never));
}
it("does not fetch without permission", () => {
  const api = mockApi(); render(<QuotationsWorkspace permissions={[]} />); expect(api).not.toHaveBeenCalled();
});
it("records multiple quoted lines with an idempotency key", async () => {
  const api = mockApi(); render(<QuotationsWorkspace permissions={permissions} />);
  await screen.findByText("QUOTE-1");
  fireEvent.click(screen.getByRole("button", { name: "Record quotation" }));
  const form = within(screen.getByRole("region", { name: "Record quotation" }));
  await form.findByRole("option", { name: /PRQ-1/ });
  fireEvent.change(form.getByRole("combobox", { name: "Requisition" }), { target: { value: "r1" } });
  fireEvent.change(form.getByRole("combobox", { name: "Supplier" }), { target: { value: "s1" } });
  fireEvent.change(form.getByRole("textbox", { name: "Quotation reference" }), { target: { value: "QUOTE-2" } });
  const prices = form.getAllByRole("spinbutton", { name: "Unit price (INR)" });
  fireEvent.change(prices[0], { target: { value: "10.00" } }); fireEvent.change(prices[1], { target: { value: "20.00" } });
  fireEvent.click(form.getByRole("button", { name: "Save quotation" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/quotations/", expect.objectContaining({
    method: "POST", headers: expect.objectContaining({ "Idempotency-Key": expect.any(String) }),
    body: expect.stringContaining('"requisition_line_id":"a2"'),
  })));
});
it("compares and confirms selection from details", async () => {
  const api = mockApi(); render(<QuotationsWorkspace permissions={permissions} />);
  await screen.findByText("QUOTE-1"); fireEvent.click(screen.getByRole("button", { name: "Details" }));
  fireEvent.click(screen.getByRole("button", { name: "Compare quotations" }));
  await screen.findByText("Quotation comparison");
  fireEvent.click(screen.getByRole("button", { name: "Select quotation" }));
  expect(api).not.toHaveBeenCalledWith("/procurement/quotations/q1/select/", expect.anything());
  fireEvent.click(screen.getByRole("button", { name: "Confirm selection" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/quotations/q1/select/", expect.objectContaining({ method: "POST" })));
});
it("filters selection and hides creation for viewers", async () => {
  const api = mockApi(); render(<QuotationsWorkspace permissions={permissions.filter(p => p.action !== "create")} />);
  await screen.findByText("QUOTE-1"); expect(screen.queryByRole("button", { name: "Record quotation" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByRole("combobox", { name: "Selection" }), { target: { value: "true" } });
  await waitFor(() => expect(api).toHaveBeenCalledWith(expect.stringContaining("selected=true"), expect.anything()));
});
