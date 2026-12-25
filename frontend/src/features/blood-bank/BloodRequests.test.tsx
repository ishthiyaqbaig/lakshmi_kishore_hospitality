import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { apiRequest } from "@/lib/api/client";
import { BloodRequests } from "./BloodRequests";

vi.mock("@/lib/api/client", () => ({ apiRequest: vi.fn() }));

it("loads the staff queue with review-only controls", async () => {
  vi.mocked(apiRequest).mockResolvedValue({
    data: [],
    meta: { request_id: null, timestamp: "", pagination: null },
    links: null,
  });
  render(<BloodRequests language="en" />);
  expect(await screen.findByText("No requests to display.")).toBeInTheDocument();
  expect(apiRequest).toHaveBeenCalledWith("/blood-bank/requests/?page=1", expect.anything());
  expect(screen.queryByRole("button", { name: /issue|submit request/i })).toBeNull();
});
