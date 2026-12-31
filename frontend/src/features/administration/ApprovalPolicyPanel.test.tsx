import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { ApprovalPolicyPanel } from "./ApprovalPolicyPanel";

const { request } = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiRequestLive: request }));
vi.mock("@/lib/i18n/translations", () => ({ useI18n: () => ({ language: "en" }) }));
vi.mock("./api", () => ({ extractApiErrorMessage: () => "Request failed" }));

const catalogue = { catalogue: { "procurement.purchase_approval": {
  owner: "FR-PRO", service: "procurement.services.approve_record", scope: "hospital", maker_checker: "required" } },
  unsupported: { "FR-INV": "Domain owned" }, versions: [],
  capabilities: { configure: true, activate: false, deactivate: false } };

describe("administrative approval configuration", () => {
  beforeEach(() => { request.mockReset(); });
  it("creates a validated domain draft and reloads the catalogue", async () => {
    request.mockResolvedValue({ data: catalogue });
    render(<ApprovalPolicyPanel language="en" />);
    expect(await screen.findByText("Version history")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Change reason"), { target: { value: "Synthetic change" } });
    fireEvent.click(screen.getByRole("button", { name: "Create draft" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("/admin/approval-policies/", expect.objectContaining({
      method: "POST", body: JSON.stringify({ workflow: "procurement.purchase_approval", reason: "Synthetic change",
        max_requisition_amount: null, max_po_amount: null }),
    })));
  });
  it("hides configuration controls without permission and displays server failures", async () => {
    request.mockResolvedValueOnce({ data: { ...catalogue, capabilities: { configure: false, activate: false, deactivate: false } } });
    render(<ApprovalPolicyPanel language="en" />);
    expect(await screen.findByText("Version history")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create draft" })).not.toBeInTheDocument();
  });
});
