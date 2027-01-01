import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "@/lib/api/client";
import { ApHandoffsWorkspace } from "./ApHandoffsWorkspace";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const permissions = [{ module_code: "FR-PRO", resource_code: "supplier_invoices", action: "view" }];
const contract = { currency: "INR", finance_app_installed: true, pending_count: 1, handoffs: [{
  handoff_id: "h1", handoff_number: "AP-001", supplier_code: "SUP-1", invoice_number: "INV-1",
  supplier_id: "s1", purchase_order_id: "p1", supplier_invoice_id: "i1",
  gross_invoice_amount: "100.00", return_credit_amount: "10.00", net_payable_amount: "90.00",
  status: "pending_finance_integration", created_at: "2026-12-01T12:00:00Z"
}] };
function mockApi() {
  return vi.spyOn(client, "apiRequestLive").mockResolvedValue({ data: contract, meta: {}, links: null } as never);
}
it("requires invoice viewing permission", () => {
  const api = mockApi(); render(<ApHandoffsWorkspace permissions={[]} />); expect(api).not.toHaveBeenCalled();
});
it("shows scoped handoff amounts and supports search and details", async () => {
  const api = mockApi(); render(<ApHandoffsWorkspace permissions={permissions} />);
  await screen.findByText("AP-001"); expect(api).toHaveBeenCalledWith("/procurement/ap-handoffs/", expect.any(Object));
  fireEvent.click(screen.getByRole("button", { name: "Details" }));
  expect(screen.getByLabelText("Handoff details")).toHaveTextContent("Net payable");
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "missing" } });
  expect(screen.getByText("No matching handoffs")).toBeInTheDocument();
});
