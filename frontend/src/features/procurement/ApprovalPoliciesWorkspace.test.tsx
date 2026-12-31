import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "@/lib/api/client";
import { ApprovalPoliciesWorkspace } from "./ApprovalPoliciesWorkspace";
afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const policy = { id: "p1", policy_code: "TEST-01", name: "Example policy", max_requisition_amount: null,
  max_po_amount: "100.00", require_maker_checker: true, is_approved: false, is_active: true,
  managed_by_administration: false, configured_by_id: "maker", approved_by_id: null, approved_at: null, notes: "" };
const permissions = ["view", "configure", "approve"].map(action => ({ module_code: "FR-PRO", resource_code: "approval_policies", action }));
function mockApi(row = policy) {
  return vi.spyOn(client, "apiRequestLive").mockImplementation(async (_path, options) => ({
    data: options?.method ? row : [row], meta: { pagination: { count: 1, total_pages: 1 } }, links: null,
  } as never));
}
it("does not load policies without view permission", () => {
  const api = mockApi();
  render(<ApprovalPoliciesWorkspace permissions={[]} />);
  expect(screen.getByText("Policy directory unavailable")).toBeInTheDocument();
  expect(api).not.toHaveBeenCalled();
});
it("creates a pending policy without inventing limits", async () => {
  const api = mockApi();
  render(<ApprovalPoliciesWorkspace permissions={permissions} currentUserId="maker" />);
  await screen.findByText("Example policy");
  fireEvent.click(screen.getByRole("button", { name: "New policy" }));
  const form = within(screen.getByRole("region", { name: "New policy" }));
  fireEvent.change(form.getByRole("textbox", { name: "Policy code" }), { target: { value: "TEST-02" } });
  fireEvent.change(form.getByRole("textbox", { name: "Policy name" }), { target: { value: "New policy" } });
  fireEvent.click(form.getByRole("button", { name: "Save policy" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/approval-policies/", expect.objectContaining({
    method: "POST", headers: expect.objectContaining({ "Idempotency-Key": expect.any(String) }),
    body: expect.stringContaining('"max_requisition_amount":null'),
  })));
});
it("prevents self approval and directs managed policies to Administration", async () => {
  mockApi();
  render(<ApprovalPoliciesWorkspace permissions={permissions} currentUserId="maker" />);
  fireEvent.click(await screen.findByRole("button", { name: "Details" }));
  expect(screen.queryByRole("button", { name: "Approve policy" })).not.toBeInTheDocument();
  cleanup(); vi.restoreAllMocks();
  mockApi({ ...policy, managed_by_administration: true });
  render(<ApprovalPoliciesWorkspace permissions={permissions} currentUserId="checker" />);
  fireEvent.click(await screen.findByRole("button", { name: "Details" }));
  expect(screen.getByText(/Manage this version in Administration/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Edit policy" })).not.toBeInTheDocument();
});
it("approves with a separate user and an idempotency key", async () => {
  const api = mockApi();
  render(<ApprovalPoliciesWorkspace permissions={permissions} currentUserId="checker" />);
  fireEvent.click(await screen.findByRole("button", { name: "Details" }));
  fireEvent.click(screen.getByRole("button", { name: "Approve policy" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
  await waitFor(() => expect(api).toHaveBeenCalledWith("/procurement/approval-policies/p1/approve/", expect.objectContaining({
    method: "POST", headers: expect.objectContaining({ "Idempotency-Key": expect.any(String) }),
  })));
});
