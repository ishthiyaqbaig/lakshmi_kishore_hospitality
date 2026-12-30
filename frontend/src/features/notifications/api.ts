import { apiRequest, type ApiSuccessEnvelope } from "@/lib/api/client";

import type {
  NotificationItem,
  NotificationMarkAllReadData,
  NotificationPriority,
  NotificationUnreadCountData,
} from "./types";

export interface ListNotificationsParams {
  unread_only?: boolean;
  event_type?: string;
  priority?: NotificationPriority;
  page?: number;
  page_size?: number;
}

export async function listNotificationsApi(
  params: ListNotificationsParams = {},
): Promise<{
  items: NotificationItem[];
  totalCount: number;
  page: number;
  totalPages: number;
}> {
  const qs = new URLSearchParams();
  if (typeof params.unread_only === "boolean") {
    qs.set("unread_only", params.unread_only ? "true" : "false");
  }
  if (params.event_type) qs.set("event_type", params.event_type);
  if (params.priority) qs.set("priority", params.priority);
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  const query = qs.toString();

  const res = await apiRequest<NotificationItem[]>(
    `/notifications/${query ? `?${query}` : ""}`,
  );
  const items = Array.isArray(res.data) ? res.data : [];
  const pag = res.meta?.pagination;
  return {
    items,
    totalCount: typeof pag?.count === "number" ? pag.count : items.length,
    page: typeof pag?.page === "number" ? pag.page : 1,
    totalPages: typeof pag?.total_pages === "number" ? pag.total_pages : 1,
  };
}

export async function getNotificationUnreadCountApi(): Promise<
  ApiSuccessEnvelope<NotificationUnreadCountData>
> {
  return apiRequest<NotificationUnreadCountData>("/notifications/unread-count/");
}

export async function listAlertPopupsApi(): Promise<NotificationItem[]> {
  const res = await apiRequest<NotificationItem[]>(
    "/notifications/?unread_only=true&page=1&page_size=5",
  );
  return Array.isArray(res.data) ? res.data : [];
}

export async function markNotificationReadApi(
  notificationId: string,
): Promise<ApiSuccessEnvelope<NotificationItem>> {
  return apiRequest<NotificationItem>(
    `/notifications/${encodeURIComponent(notificationId)}/read/`,
    {
      method: "POST",
      body: JSON.stringify({}),
    },
  );
}

export async function markAllNotificationsReadApi(
  eventType?: string,
): Promise<ApiSuccessEnvelope<NotificationMarkAllReadData>> {
  return apiRequest<NotificationMarkAllReadData>("/notifications/read-all/", {
    method: "POST",
    body: JSON.stringify(eventType ? { event_type: eventType } : {}),
  });
}
