import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { CashDesk } from "./BillingOperations";

const request = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api/client", () => ({ apiRequest: request }));

it("keeps unacknowledged reversals separate from net receipts", async () => {
  request.mockResolvedValueOnce({ data: [{
    currency: "INR", receipts: "0.00", reversals: "500.00", reversals_unconfirmed: 1,
    journal_exceptions: [], exceptions: [],
  }] });
  render(<CashDesk />);
  fireEvent.change(screen.getByLabelText("Reconciliation date"), { target: { value: "2026-04-10" } });
  fireEvent.click(screen.getByText("Reconcile daily activity"));
  expect(await screen.findByText(/Reversed receipts 500.00 .*1 unacknowledged/)).toBeInTheDocument();
  expect(request).toHaveBeenCalledWith("/billing/daybook/?date=2026-04-10");
});

it("blocks review when an expected tender lacks a recorded count", async () => {
  request.mockResolvedValueOnce({ data: { current: null, pending: [{
    id: "historical", expected: { cheque: "20.00" }, actual: {}, variance: {},
  }] } });
  render(<CashDesk />);
  fireEvent.click(screen.getByText("Cash counter and variance reviews"));
  expect(await screen.findByText("Record variance review")).toBeDisabled();
  expect(screen.getByText(/cheque expected 20.00, actual count unavailable/)).toBeInTheDocument();
});
