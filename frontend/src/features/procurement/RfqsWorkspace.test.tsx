import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "@/lib/api/client";
import { RfqsWorkspace } from "./RfqsWorkspace";
afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const permissions = [
  ...["view", "create"].map(action => ({ module_code: "FR-PRO", resource_code: "quotations", action })),
  { module_code: "FR-PRO", resource_code: "requisitions", action: "view" },
  { module_code: "FR-PRO", resource_code: "suppliers", action: "view" },
];
const rfq = { id: "q1", rfq_number: "RFQ-1", requisition_id: "r1", requisition_number: "PRQ-1", title: "Test request",
  status: "issued", invited_supplier_ids: ["s1"], invited_suppliers: [{ id: "s1", supplier_code: "S1", name: "Supplier One" }],
  issued_at: null, response_deadline: null, closed_at: null, notes: "" };
function mockApi() {
  return vi.spyOn(client, "apiRequestLive").mockImplementation(async (path, options) => ({
    data: options?.method ? rfq : path.includes("/requisitions/") ? (path.includes("status=submitted") ? [{ id: "r1", requisition_number: "PRQ-1", status: "submitted" }] : [])
      : path.includes("/suppliers/") ? [{ id: "s1", supplier_code: "S1", name: "Supplier One", is_active: true }, { id: "s2", supplier_code: "S2", name: "Supplier Two", is_active: true }] : [rfq],
    meta: { pagination: { count: 1, total_pages: 1 } }, links: null,
  } as never));
}
it("does not request data without quotation viewing access", () => {
  const api = mockApi(); render(<RfqsWorkspace permissions={[]} />);
  expect(api).not.toHaveBeenCalled();
});
it("issues an RFQ with multiple invited suppliers using the canonical field", async () => {
  const api = mockApi(); render(<RfqsWorkspace permissions={permissions} />);
  await screen.findByText("RFQ-1");
  fireEvent.click(screen.getByRole("button", { name: "New RFQ" }));
  const form = within(screen.getByRole("region", { name: "New RFQ" }));
  await form.findByRole("option", { name: /PRQ-1/ });
  fireEvent.change(form.getByRole("combobox", { name: "Requisition" }), { target: { value: "r1" } });
  fireEvent.change(form.getByRole("textbox", { name: "RFQ title" }), { target: { value: "Test issue" } });
  fireEvent.click(await form.findByRole("checkbox", { name: /Supplier One/ }));
  fireEvent.click(form.getByRole("checkbox", { name: /Supplier Two/ }));
  fireEvent.click(form.getByRole("button", { name: "Issue RFQ" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/rfqs/", expect.objectContaining({
    method: "POST", headers: expect.objectContaining({ "Idempotency-Key": expect.any(String) }),
    body: expect.stringContaining('"invited_supplier_ids":["s1","s2"]'),
  })));
});
it("closes only a selected issued RFQ after confirmation", async () => {
  const api = mockApi(); render(<RfqsWorkspace permissions={permissions} />);
  await screen.findByText("RFQ-1");
  fireEvent.click(screen.getByRole("button", { name: "Details" }));
  expect(screen.getByText(/S1 · Supplier One/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Close RFQ" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm close" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/rfqs/q1/close/", expect.objectContaining({ method: "POST" })));
});
it("applies status filtering and hides creation from viewers", async () => {
  const api = mockApi(); render(<RfqsWorkspace permissions={permissions.filter(p => p.action === "view")} />);
  await screen.findByText("RFQ-1");
  expect(screen.queryByRole("button", { name: "New RFQ" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByRole("combobox", { name: "Status" }), { target: { value: "closed" } });
  await waitFor(() => expect(api).toHaveBeenCalledWith(expect.stringContaining("status=closed"), expect.anything()));
});
