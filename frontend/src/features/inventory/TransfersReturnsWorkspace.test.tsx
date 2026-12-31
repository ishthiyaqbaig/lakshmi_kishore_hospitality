import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as api from "@/lib/api/client";
import { TransfersReturnsWorkspace } from "./TransfersReturnsWorkspace";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const permission = (action: string) => ({ module_code: "FR-INV", resource_code: "stock", action });
const transfer = { id: "transfer-1", transfer_number: "TR-001", status: "dispatched", quantity: "5.000",
  outstanding_quantity: "5.000", source_store_id: "s1", destination_store_id: "s2", inventory_item_id: "i1" };

it("opens separate record views and hides unauthorized actions", async () => {
  const request = vi.spyOn(api, "apiRequestLive").mockImplementation(async path => ({
    data: path.startsWith("/inventory/transfers/?") ? [transfer] : [], meta: { pagination: null }, links: null,
  } as never));
  render(<TransfersReturnsWorkspace permissions={[permission("view")]} />);
  expect(await screen.findByText("TR-001")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Receive" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Dispatch transfer" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Returns" }));
  expect(await screen.findByText("No returns recorded")).toBeInTheDocument();
  expect(request).toHaveBeenCalledWith(expect.stringContaining("/inventory/returns/?"), expect.anything());
  fireEvent.click(screen.getByRole("button", { name: "Discrepancies" }));
  expect(await screen.findByText("No discrepancies recorded")).toBeInTheDocument();
});

it("receives a dispatched transfer with quantities and an idempotency key", async () => {
  const request = vi.spyOn(api, "apiRequestLive").mockImplementation(async path => ({
    data: path.startsWith("/inventory/transfers/?") ? [transfer] : [], meta: { pagination: null }, links: null,
  } as never));
  render(<TransfersReturnsWorkspace permissions={[permission("update")]} />);
  fireEvent.click(await screen.findByRole("button", { name: "Receive" }));
  fireEvent.change(screen.getByLabelText("Accepted quantity"), { target: { value: "4" } });
  fireEvent.change(screen.getByLabelText("Damaged quantity"), { target: { value: "1" } });
  fireEvent.click(screen.getByRole("button", { name: "Receive transfer" }));
  await waitFor(() => expect(request).toHaveBeenCalledWith("/inventory/transfers/transfer-1/receive/", expect.objectContaining({
    method: "POST", headers: expect.objectContaining({ "Idempotency-Key": expect.any(String) }),
    body: JSON.stringify({ accepted_quantity: "4", damaged_quantity: "1", missing_quantity: "0", notes: "" }),
  })));
  expect(await screen.findByRole("status")).toHaveTextContent("Operation completed");
});
