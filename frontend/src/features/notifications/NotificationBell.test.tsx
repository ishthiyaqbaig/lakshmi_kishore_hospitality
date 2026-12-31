import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as notifApi from "./api";
import { NotificationBell } from "./NotificationBell";
import type { NotificationItem } from "./types";

const unreadNotification: NotificationItem = {
  id: "notif-1",
  event_type: "bil.invoice_finalized",
  event_key: "bil-inv-final-1",
  module_code: "FR-BIL",
  resource_type: "invoice",
  resource_id: "inv-1",
  workspace_slug: "billing",
  department_id: null,
  title: "Invoice INV-2026-001003 finalized",
  message: "Finalized invoice is ready for collection and PDF download.",
  priority: "normal",
  action_path: "/portal/billing",
  deep_link_allowed: true,
  correlation_id: "corr-1",
  created_at: "2026-12-06T08:00:00Z",
  read_at: null,
  is_read: false,
};

const blockedDeepLinkNotification: NotificationItem = {
  id: "notif-2",
  event_type: "sys.processing_failure",
  event_key: "sys-outbox-dead-1",
  module_code: "FR-SYS",
  resource_type: "billing_charge_request",
  resource_id: "chg-1",
  workspace_slug: "administration",
  department_id: null,
  title: "Background charge dispatch halted",
  message: "Review Billing Reconciliation queue.",
  priority: "urgent",
  action_path: "/portal/administration",
  deep_link_allowed: false,
  correlation_id: "corr-2",
  created_at: "2026-12-06T08:05:00Z",
  read_at: "2026-12-06T08:06:00Z",
  is_read: true,
};

class MockWebSocket {
  static instances: MockWebSocket[] = [];
  url: string;
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  close = vi.fn();

  constructor(url: string) {
    this.url = url;
    MockWebSocket.instances.push(this);
  }
}

describe("NotificationBell (Shared V4 Notifications UI)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    MockWebSocket.instances = [];
    vi.stubGlobal("WebSocket", MockWebSocket as unknown as typeof WebSocket);
  });

  it("displays unread badge, opens popover, marks single notification read, enforces deep_link_allowed, and marks all read", async () => {
    const countSpy = vi
      .spyOn(notifApi, "getNotificationUnreadCountApi")
      .mockResolvedValue({
        data: { unread_count: 1, workspace_slug: "billing" },
        meta: { request_id: "1", timestamp: "", pagination: null },
        links: null,
      });

    vi.spyOn(notifApi, "listNotificationsApi").mockResolvedValue({
      items: [unreadNotification, blockedDeepLinkNotification],
      totalCount: 2,
      page: 1,
      totalPages: 1,
    });

    const markReadSpy = vi
      .spyOn(notifApi, "markNotificationReadApi")
      .mockResolvedValueOnce({
        data: { ...unreadNotification, is_read: true, read_at: "2026-12-06T08:10:00Z" },
        meta: { request_id: "2", timestamp: "", pagination: null },
        links: null,
      });

    const markAllSpy = vi
      .spyOn(notifApi, "markAllNotificationsReadApi")
      .mockResolvedValueOnce({
        data: {
          updated_count: 1,
          unread_count: 0,
          read_at: "2026-12-06T08:11:00Z",
          workspace_slug: "billing",
        },
        meta: { request_id: "3", timestamp: "", pagination: null },
        links: null,
      });

    const navigateSpy = vi.fn();
    render(
      <NotificationBell
        workspaceSlug="billing"
        onNavigatePath={navigateSpy}
        language="en"
      />,
    );

    expect(await screen.findByTestId("notification-unread-badge")).toHaveTextContent("1");
    expect(countSpy).toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /Notifications \(1 unread\)/i }));
    expect(await screen.findByText("Invoice INV-2026-001003 finalized")).toBeInTheDocument();
    expect(screen.getByText("Background charge dispatch halted")).toBeInTheDocument();

    // Only deep_link_allowed=true item shows an "Open" button
    const openButtons = screen.getAllByRole("button", { name: "Open" });
    expect(openButtons).toHaveLength(1);
    fireEvent.click(openButtons[0]);
    expect(navigateSpy).toHaveBeenCalledWith("/portal/billing");

    // Reopen popover and mark single notification read
    fireEvent.click(screen.getByRole("button", { name: /Notifications/i }));
    await screen.findByText("Invoice INV-2026-001003 finalized");
    fireEvent.click(screen.getByRole("button", { name: "Mark read" }));
    await waitFor(() => expect(markReadSpy).toHaveBeenCalledWith("notif-1"));
    expect(screen.queryByTestId("notification-unread-badge")).not.toBeInTheDocument();

    // Verify WebSocket invalidation refreshes unread count without PHI
    countSpy.mockResolvedValueOnce({
      data: { unread_count: 2, workspace_slug: "billing" },
      meta: { request_id: "4", timestamp: "", pagination: null },
      links: null,
    });
    expect(MockWebSocket.instances).toHaveLength(1);
    act(() => {
      MockWebSocket.instances[0].onmessage?.({
        data: JSON.stringify({
          event_type: "notification.created",
          resource_type: "notification",
          resource_id: "notif-3",
          status: "unread",
        }),
      });
    });
    expect(await screen.findByTestId("notification-unread-badge")).toHaveTextContent("2");

    // Mark all read resets unread count cleanly
    fireEvent.click(screen.getByRole("button", { name: /Mark all read/i }));
    await waitFor(() => expect(markAllSpy).toHaveBeenCalledTimes(1));
    expect(screen.queryByTestId("notification-unread-badge")).not.toBeInTheDocument();
  });

  it("handles empty state, error retry, unread filter, pagination, Telugu localization, and Escape close", async () => {
    vi.spyOn(notifApi, "getNotificationUnreadCountApi").mockResolvedValue({
      data: { unread_count: 0, workspace_slug: "doctor" },
      meta: { request_id: "1", timestamp: "", pagination: null },
      links: null,
    });

    const listSpy = vi
      .spyOn(notifApi, "listNotificationsApi")
      .mockRejectedValueOnce({
        error: {
          code: "INTERNAL_ERROR",
          message: "Temporary notification outage",
          details: null,
          request_id: null,
          retryable: true,
          field_errors: null,
        },
      })
      .mockResolvedValueOnce({
        items: [],
        totalCount: 0,
        page: 1,
        totalPages: 1,
      })
      .mockResolvedValueOnce({
        items: [unreadNotification],
        totalCount: 15,
        page: 1,
        totalPages: 2,
      })
      .mockResolvedValueOnce({
        items: [blockedDeepLinkNotification],
        totalCount: 15,
        page: 2,
        totalPages: 2,
      });

    const { rerender } = render(<NotificationBell workspaceSlug="doctor" language="en" />);
    fireEvent.click(screen.getByRole("button", { name: /Notifications/i }));
    expect(await screen.findByText("Temporary notification outage")).toBeInTheDocument();

    // Retry yields empty state
    fireEvent.click(screen.getByRole("button", { name: /Try again/i }));
    expect(await screen.findByText("No notifications")).toBeInTheDocument();

    // Toggle Unread filter -> paginated page 1 -> page 2
    fireEvent.click(screen.getByRole("button", { name: "Unread" }));
    expect(await screen.findByText("Invoice INV-2026-001003 finalized")).toBeInTheDocument();
    expect(screen.getByText("1 / 2")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Background charge dispatch halted")).toBeInTheDocument();
    expect(listSpy).toHaveBeenLastCalledWith({
      page: 2,
      page_size: 10,
      unread_only: true,
    });

    // Telugu labels + Escape key closes popover
    rerender(<NotificationBell workspaceSlug="doctor" language="te" />);
    expect(screen.getByText("వర్క్‌స్పేస్ నోటిఫికేషన్లు")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("formats timestamps in IST and clears stale items and errors on workspace change", async () => {
    vi.spyOn(notifApi, "getNotificationUnreadCountApi").mockResolvedValue({
      data: { unread_count: 1, workspace_slug: "billing" },
      meta: { request_id: "1", timestamp: "", pagination: null },
      links: null,
    });
    const listSpy = vi
      .spyOn(notifApi, "listNotificationsApi")
      .mockResolvedValueOnce({
        items: [unreadNotification],
        totalCount: 1,
        page: 1,
        totalPages: 1,
      })
      .mockImplementationOnce(() => new Promise(() => undefined));

    const { rerender } = render(<NotificationBell workspaceSlug="billing" language="en" />);
    fireEvent.click(screen.getByRole("button", { name: /Notifications/i }));

    expect(await screen.findByText("Invoice INV-2026-001003 finalized")).toBeInTheDocument();
    expect(screen.getByText(/IST$/)).toBeInTheDocument();

    // Switch workspace -> closes popover, clears stale items before next workspace fetch settles
    rerender(<NotificationBell workspaceSlug="doctor" language="en" />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Notifications/i }));
    await waitFor(() => expect(listSpy).toHaveBeenCalledTimes(2));
    expect(screen.queryByText("Invoice INV-2026-001003 finalized")).not.toBeInTheDocument();
  });

  it("shows dismissible popup toast for unread Emergency and Telemedicine alerts with quick navigation", async () => {
    const erAlert: NotificationItem = {
      ...unreadNotification,
      id: "notif-er-1",
      event_type: "er.registered",
      module_code: "FR-ER",
      workspace_slug: "emergency",
      title: "ER Arrival ER-2026-001005",
      message: "Emergency visit registered.",
      priority: "high",
      action_path: "/portal/emergency",
      deep_link_allowed: true,
    };
    const telAlert: NotificationItem = {
      ...unreadNotification,
      id: "notif-tel-1",
      event_type: "tel.session_ready",
      module_code: "FR-TEL",
      workspace_slug: "doctor",
      title: "Teleconsultation Confirmed TEL-2026-001001",
      message: "Teleconsultation awaits review.",
      priority: "normal",
      action_path: "/portal/doctor",
      deep_link_allowed: true,
    };
    vi.spyOn(notifApi, "getNotificationUnreadCountApi").mockResolvedValue({
      data: { unread_count: 2, workspace_slug: "doctor" },
      meta: { request_id: "1", timestamp: "", pagination: null },
      links: null,
    });
    vi.spyOn(notifApi, "listAlertPopupsApi").mockResolvedValue([erAlert, telAlert]);
    vi.spyOn(notifApi, "markNotificationReadApi").mockResolvedValue({
      data: { ...erAlert, is_read: true },
      meta: { request_id: "2", timestamp: "", pagination: null },
      links: null,
    });
    const navigateSpy = vi.fn();

    render(
      <NotificationBell
        workspaceSlug="doctor"
        onNavigatePath={navigateSpy}
        language="en"
      />,
    );

    const popups = await screen.findAllByTestId("live-alert-popup");
    expect(popups).toHaveLength(2);
    expect(screen.getByText("ER Arrival ER-2026-001005")).toBeInTheDocument();
    expect(screen.getByText("Teleconsultation Confirmed TEL-2026-001001")).toBeInTheDocument();

    // Clicking Open on TEL popup normalizes /portal/doctor -> /portal/doctor/modules/TEL
    const openButtons = screen.getAllByRole("button", { name: "Open" });
    fireEvent.click(openButtons[1]);
    expect(navigateSpy).toHaveBeenCalledWith("/portal/doctor/modules/TEL");
    expect(screen.queryByText("Teleconsultation Confirmed TEL-2026-001001")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(navigateSpy).toHaveBeenCalledWith("/portal/emergency");
  });
});
