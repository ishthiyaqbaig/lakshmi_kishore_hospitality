import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "@/lib/api/client";
import { RequisitionsWorkspace } from "./RequisitionsWorkspace";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const permissions = ["view", "create", "update", "approve", "reject"].map(action => ({ module_code: "FR-PRO", resource_code: "requisitions", action }));
const row = { id: "r1", requisition_number: "PRQ-1", department_id: "d1", requested_by_id: "maker",
  needed_by: null, justification: "Synthetic request", status: "submitted", lines: [{ id: "l1", description: "Gauze", quantity: "2.000", unit_of_measure: "box" }] };
function mockApi() {
  return vi.spyOn(client, "apiRequestLive").mockImplementation(async (path, options) => ({
    data: options?.method ? row : path.includes("requisition-departments") ? [{ id: "d1", code: "D1", name: "Stores" }] : [row],
    meta: { pagination: { count: 1, total_pages: 1 } }, links: null,
  } as never));
}
it("does not query without viewing permission", () => {
  const api = mockApi(); render(<RequisitionsWorkspace permissions={[]} />);
  expect(api).not.toHaveBeenCalled();
});
it("filters the register and limits approval to a different requester", async () => {
  const api = mockApi(); render(<RequisitionsWorkspace permissions={permissions} currentUserId="maker" />);
  await screen.findByText("PRQ-1");
  fireEvent.change(screen.getByRole("combobox", { name: "Status" }), { target: { value: "submitted" } });
  await waitFor(() => expect(api).toHaveBeenCalledWith(expect.stringContaining("status=submitted"), expect.anything()));
  fireEvent.click(await screen.findByRole("button", { name: "Details" }));
  expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  expect(screen.getByText("Gauze")).toBeInTheDocument();
});
it("creates a multi-line draft with a stable idempotency key", async () => {
  const api = mockApi(); render(<RequisitionsWorkspace permissions={permissions} currentUserId="checker" />);
  await screen.findByText("PRQ-1");
  await within(screen.getByRole("combobox", { name: "Department" })).findByRole("option", { name: "D1 · Stores" });
  fireEvent.click(screen.getByRole("button", { name: "New requisition" }));
  const form = within(screen.getByRole("region", { name: "New requisition" }));
  fireEvent.click(form.getByRole("button", { name: "Add item" }));
  const descriptions = form.getAllByRole("textbox", { name: "Description" });
  const units = form.getAllByRole("textbox", { name: "Unit of measure" });
  const quantities = form.getAllByRole("spinbutton", { name: "Quantity" });
  descriptions.forEach((el, i) => fireEvent.change(el, { target: { value: "Item " + i } }));
  units.forEach(el => fireEvent.change(el, { target: { value: "box" } }));
  quantities.forEach(el => fireEvent.change(el, { target: { value: "2" } }));
  fireEvent.click(form.getByRole("button", { name: "Save draft" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/requisitions/", expect.objectContaining({
    method: "POST", headers: expect.objectContaining({ "Idempotency-Key": expect.any(String) }),
    body: expect.stringContaining('"description":"Item 1"'),
  })));
});
it("sends the correct rejection reason for the selected record", async () => {
  const api = mockApi(); render(<RequisitionsWorkspace permissions={permissions} currentUserId="checker" />);
  fireEvent.click(await screen.findByRole("button", { name: "Details" }));
  fireEvent.click(screen.getByRole("button", { name: "Reject" }));
  fireEvent.change(screen.getByRole("textbox", { name: "Reason" }), { target: { value: "Clarify quantity" } });
  fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/requisitions/r1/reject/", expect.objectContaining({
    method: "POST", body: JSON.stringify({ reason: "Clarify quantity" }),
  })));
});
