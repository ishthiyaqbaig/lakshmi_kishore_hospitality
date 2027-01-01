import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "@/lib/api/client";
import { ProcurementReportsWorkspace } from "./ProcurementReportsWorkspace";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const permissions = ["reports", "purchase_orders"].map(resource_code => ({ module_code: "FR-PRO", resource_code, action: "view" }));
it("validates export dates and sends the inclusive range", async () => {
  vi.spyOn(client, "apiRequestLive").mockResolvedValue({ data: {
    currency: "INR", requisitions_count: 1, purchase_orders_count: 0, approved_po_commitment_inr: "0",
    supplier_invoices_count: 0, invoiced_amount_inr: "0", pending_inspection_lines: 0, inventory_posted_lines: 0,
    quantities: { received: "0", accepted: "0", quarantined: "0", rejected: "0", returned_to_supplier: "0" }
  }, meta: {}, links: null } as never);
  const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ error: { message: "Export unavailable" } }), { status: 403 }));
  render(<ProcurementReportsWorkspace permissions={permissions} />);
  await screen.findByText("Activity summary");
  fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-12-10" } });
  fireEvent.change(screen.getByLabelText("To date"), { target: { value: "2026-12-01" } });
  expect(screen.getByRole("alert")).toHaveTextContent("To date must be on or after From date");
  expect(screen.getByRole("button", { name: "Export Requisitions as PDF" })).toBeDisabled();
  fireEvent.change(screen.getByLabelText("To date"), { target: { value: "2026-12-20" } });
  fireEvent.click(screen.getByRole("button", { name: "Export Requisitions as PDF" }));
  await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining("file_type=pdf&date_from=2026-12-10&date_to=2026-12-20"),
    expect.objectContaining({ headers: { Accept: "application/json" } })
  ));
  expect(await screen.findByRole("alert")).toHaveTextContent("Export unavailable");
});
