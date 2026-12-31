import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, within, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "@/lib/api/client";
import { SuppliersWorkspace } from "./SuppliersWorkspace";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const supplier = { id: "s1", supplier_code: "SUP-01", name: "Example Supplies", contact_name: "Test Contact", email: "test@example.org", phone: "", is_active: true, payment_terms_days: 30 };
const permissions = ["view","create","update"].map(action => ({ module_code: "FR-PRO", resource_code: "suppliers", action }));
function mockApi() {
  return vi.spyOn(client, "apiRequestLive").mockImplementation(async (_path, options) => ({
    data: options?.method ? supplier : [supplier], meta: { pagination: { count: 1, total_pages: 1 } }, links: null,
  } as never));
}
it("filters the directory and edits a supplier using the existing endpoint", async () => {
  const api = mockApi();
  render(<SuppliersWorkspace permissions={permissions} />);
  expect(await screen.findByText("Example Supplies")).toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox", { name: "Search suppliers" }), { target: { value: "Example" } });
  fireEvent.change(screen.getByRole("combobox", { name: "Status" }), { target: { value: "false" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith(expect.stringContaining("search=Example&active_only=false"), expect.anything()));
  fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const editor = within(screen.getByRole("region", { name: "Edit supplier" }));
  expect(editor.getByRole("textbox", { name: "Supplier code" })).toBeDisabled();
  fireEvent.change(editor.getByRole("combobox", { name: "Status" }), { target: { value: "inactive" } });
  fireEvent.click(editor.getByRole("button", { name: "Save supplier" }));
  expect(api.mock.calls.some(([path, opts]) => path.includes("/s1/") && opts?.method === "PATCH")).toBe(false);
  fireEvent.click(editor.getByRole("checkbox", { name: "Confirm deactivation" }));
  fireEvent.click(editor.getByRole("button", { name: "Save supplier" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/suppliers/s1/", expect.objectContaining({
    method: "PATCH", body: expect.stringContaining('"is_active":false'),
  })));
});
it("creates suppliers only with permission", async () => {
  const api = mockApi();
  render(<SuppliersWorkspace permissions={permissions.filter(p => p.action === "view")} />);
  await screen.findByText("Example Supplies");
  expect(screen.queryByRole("button", { name: "New supplier" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
  cleanup();
  render(<SuppliersWorkspace permissions={permissions} />);
  fireEvent.click(screen.getByRole("button", { name: "New supplier" }));
  const editor = within(screen.getByRole("region", { name: "New supplier" }));
  fireEvent.change(editor.getByRole("textbox", { name: "Supplier code" }), { target: { value: "SUP-02" } });
  fireEvent.change(editor.getByRole("textbox", { name: "Supplier name" }), { target: { value: "New Supplies" } });
  fireEvent.click(editor.getByRole("button", { name: "Save supplier" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/suppliers/", expect.objectContaining({ method: "POST", body: expect.stringContaining("SUP-02") })));
});
it("does not fetch without viewing permission", () => {
  const api = mockApi();
  render(<SuppliersWorkspace permissions={[]} />);
  expect(screen.getByText("Supplier directory unavailable")).toBeInTheDocument();
  expect(api).not.toHaveBeenCalled();
});
