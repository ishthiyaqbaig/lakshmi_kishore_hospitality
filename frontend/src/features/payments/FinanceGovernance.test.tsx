import { render, screen, fireEvent } from "@testing-library/react";
import { it, expect, vi } from "vitest";
import { Decisions, TaxPanel } from "./FinanceGovernance";

const row = {
  id: "test",
  kind: "tax",
  name: "Test",
  lifecycle: "UNDER_REVIEW",
  history: [],
};
it("requires legal review before owner approval", () => {
  const send = vi.fn();
  render(
    <Decisions
      item={row}
      items={[row]}
      busy={false}
      allowed={() => true}
      send={send}
    />,
  );
  expect(screen.queryByText("Owner approval")).toBeNull();
  fireEvent.change(screen.getByLabelText("Decision reason"), {
    target: { value: "Synthetic" },
  });
  fireEvent.click(screen.getByText("Tax/legal approval"));
  expect(send).toHaveBeenCalledWith(
    "/finance/policy-proposals/test/decisions/",
    { action: "legal", reason: "Synthetic" },
  );
});
it("does not offer activation to readers", () => {
  render(
    <Decisions
      item={{ ...row, lifecycle: "APPROVED" }}
      items={[]}
      busy={false}
      allowed={() => false}
      send={vi.fn()}
    />,
  );
  expect(screen.queryByText("Activate policy")).toBeNull();
});
it("sends a revocation only when release permission is available", () => {
  const send = vi.fn();
  const props = { item: { ...row, lifecycle: "ACTIVE" }, items: [], busy: false, send };
  const { rerender } = render(<Decisions {...props} allowed={() => false} />);
  expect(screen.queryByRole("button", { name: /revoke/i })).toBeNull();
  rerender(<Decisions {...props} allowed={(resource, action) =>
    resource === "policy_activation" && action === "release"} />);
  fireEvent.change(screen.getByLabelText("Decision reason"), {
    target: { value: "Synthetic revocation" },
  });
  fireEvent.click(screen.getByRole("button", { name: /revoke/i }));
  expect(send).toHaveBeenCalledWith("/finance/policy-proposals/test/decisions/", {
    action: "revoke",
    reason: "Synthetic revocation",
  });
});
it("filters the register by date without offering a calculation to readers", () => {
  const filter = vi.fn();
  render(
    <TaxPanel
      value={undefined}
      allowed={() => false}
      busy={false}
      filter={filter}
      send={vi.fn()}
    />,
  );
  expect(screen.queryByLabelText("Source UUID")).toBeNull();
  fireEvent.change(screen.getByLabelText("From"), {
    target: { value: "2026-01-01" },
  });
  fireEvent.click(screen.getByText("Apply dates"));
  expect(filter).toHaveBeenCalledWith("?from=2026-01-01");
});
