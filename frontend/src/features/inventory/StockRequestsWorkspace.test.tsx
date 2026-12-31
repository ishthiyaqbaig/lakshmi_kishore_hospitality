import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { InventoryWorkspace } from "./InventoryWorkspace";

const request = {
  id: "request-1", request_number: "INVREQ-001", store_id: "store-1",
  requesting_department_id: "dept-1", inventory_item_id: "item-1",
  requested_quantity: "4.000", issued_quantity: "0.000", status: "submitted",
  justification: "Synthetic request", reviewed_by_id: null, reviewed_at: null,
  rejection_reason: "", created_at: "2026-12-30T00:00:00Z",
};

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("filters requests through the API and opens the authorized approval workflow", async () => {
  const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(input => {
    const url = String(input);
    const data = url.includes("/inventory/requests/") ? [request]
      : url.includes("/inventory/stores/") ? [{ id: "store-1", store_code: "S1", name: "Store" }]
      : url.includes("/inventory/items/") ? [{ id: "item-1", item_code: "I1", item_name: "Item" }]
      : url.includes("/admin/departments/") ? [{ id: "dept-1", name: "Department" }] : [];
    return Promise.resolve(new Response(JSON.stringify({ data, meta: { pagination: { total_pages: 1 } } }), {
      status: 200, headers: { "Content-Type": "application/json" },
    }));
  });
  render(<InventoryWorkspace permissions={[
    { module_code: "FR-INV", resource_code: "issue_request", action: "view" },
    { module_code: "FR-INV", resource_code: "issue_request", action: "approve" },
    { module_code: "FR-INV", resource_code: "stock", action: "update" },
  ]} />);
  fireEvent.click(screen.getByRole("button", { name: "Stock Requests" }));
  expect(await screen.findByText("INVREQ-001")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Status"), { target: { value: "submitted" } });
  await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("status=submitted"), expect.anything()));
  fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
  await waitFor(() => expect(screen.getByLabelText("Choose inventory action")).toHaveValue("8"));
  await waitFor(() => expect(screen.getByLabelText("Request", { exact: true })).toHaveValue("request-1"));
  expect(screen.queryByRole("button", { name: "Reject" })).not.toBeInTheDocument();
});
