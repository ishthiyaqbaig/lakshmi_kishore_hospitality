import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SessionExpiryNotice } from "./SessionExpiryNotice";

afterEach(() => vi.useRealTimers());

describe("Session expiry notice", () => {
  it("warns only near the server deadline and expires without extending it", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-30T10:00:00Z"));
    const action = vi.fn(async () => {});
    render(<SessionExpiryNotice deadline="2026-12-30T10:02:00Z" onContinue={action} onSignOut={action} />);
    expect(screen.queryByRole("alert")).toBeNull();
    act(() => vi.advanceTimersByTime(65000));
    expect(screen.getByText("Session expiring soon")).toBeTruthy();
    act(() => vi.advanceTimersByTime(55000));
    expect(screen.getByText("Session expired")).toBeTruthy();
    expect(action).not.toHaveBeenCalled();
  });
  it("continues only on explicit action", async () => {
    const action = vi.fn(async () => {});
    render(<SessionExpiryNotice deadline={new Date(Date.now() + 30000).toISOString()} onContinue={action} onSignOut={action} />);
    fireEvent.click(screen.getByText("Continue session"));
    await waitFor(() => expect(action).toHaveBeenCalledOnce());
  });
});
