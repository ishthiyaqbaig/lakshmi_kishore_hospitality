import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { InventoryEventReview } from "./InventoryEventReview";

const request = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api/client", () => ({ apiRequest: request }));

it("distinguishes outbox delivery from posting and clears stale data on refresh errors", async () => {
  request.mockResolvedValueOnce({ data: { has_more: false, rows: [{
    event_id: "synthetic-event", movement_id: "synthetic-movement",
    component: "stock_consumed", delivery: "published", attempts: 1,
    review: "INCOMPLETE_SOURCE", last_error: "",
  }] } }).mockRejectedValueOnce(new Error("offline"));
  render(<InventoryEventReview />);
  expect(await screen.findByText(/incomplete source/i)).toBeInTheDocument();
  expect(screen.getByText(/published/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Refresh events" }));
  expect(await screen.findByRole("alert")).toBeInTheDocument();
  expect(screen.queryByText(/synthetic-event/)).not.toBeInTheDocument();
});
