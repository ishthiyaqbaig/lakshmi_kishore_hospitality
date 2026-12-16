import { useCallback, useEffect, useRef, useState } from "react";
import { Bell, CheckCheck, ExternalLink, RefreshCw, X } from "lucide-react";

import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import type { ApiErrorEnvelope } from "@/lib/api/client";
import { buildWebSocketUrl } from "@/lib/realtime/socket";

import {
  getNotificationUnreadCountApi,
  listNotificationsApi,
  markAllNotificationsReadApi,
  markNotificationReadApi,
} from "./api";
import type { NotificationItem, NotificationPriority } from "./types";
import type { DashboardLanguage } from "@/lib/i18n/translations";

const LABELS = {
  en: {
    bellLabel: "Notifications",
    heading: "Workspace Notifications",
    allTab: "All",
    unreadTab: "Unread",
    markAllRead: "Mark all read",
    markRead: "Mark read",
    readBadge: "Read",
    unreadBadge: "Unread",
    openAction: "Open",
    loading: "Loading notifications...",
    emptyTitle: "No notifications",
    emptyDescription: "You are up to date for this workspace.",
    refresh: "Refresh notifications",
    close: "Close notifications",
    prevPage: "Previous",
    nextPage: "Next",
  },
  te: {
    bellLabel: "నోటిఫికేషన్లు",
    heading: "వర్క్‌స్పేస్ నోటిఫికేషన్లు",
    allTab: "అన్నీ",
    unreadTab: "చదవనివి",
    markAllRead: "అన్నీ చదివినట్లు గుర్తుపెట్టు",
    markRead: "చదివాను",
    readBadge: "చదివింది",
    unreadBadge: "చదవనిది",
    openAction: "తెరవండి",
    loading: "నోటిఫికేషన్లు లోడ్ అవుతున్నాయి...",
    emptyTitle: "నోటిఫికేషన్లు లేవు",
    emptyDescription: "ఈ వర్క్‌స్పేస్ కోసం కొత్త నోటిఫికేషన్లు లేవు.",
    refresh: "రిఫ్రెష్",
    close: "మూసివేయండి",
    prevPage: "మునుపటి",
    nextPage: "తర్వాత",
  },
  hi: {
    bellLabel: "सूचनाएँ", heading: "कार्यस्थान सूचनाएँ", allTab: "सभी", unreadTab: "अपठित", markAllRead: "सभी को पढ़ा हुआ चिह्नित करें", markRead: "पढ़ा हुआ चिह्नित करें", readBadge: "पढ़ा हुआ", unreadBadge: "अपठित", openAction: "खोलें", loading: "सूचनाएँ लोड हो रही हैं...", emptyTitle: "कोई सूचना नहीं", emptyDescription: "इस कार्यस्थान के लिए आप अद्यतित हैं।", refresh: "सूचनाएँ रीफ़्रेश करें", close: "सूचनाएँ बंद करें", prevPage: "पिछला", nextPage: "अगला",
  },
  ur: {
    bellLabel: "اطلاعات", heading: "ورک اسپیس اطلاعات", allTab: "تمام", unreadTab: "غیر پڑھی", markAllRead: "سب کو پڑھا ہوا نشان زد کریں", markRead: "پڑھا ہوا نشان زد کریں", readBadge: "پڑھا ہوا", unreadBadge: "غیر پڑھی", openAction: "کھولیں", loading: "اطلاعات لوڈ ہو رہی ہیں...", emptyTitle: "کوئی اطلاع نہیں", emptyDescription: "آپ اس ورک اسپیس کے لیے تازہ ترین ہیں۔", refresh: "اطلاعات تازہ کریں", close: "اطلاعات بند کریں", prevPage: "پچھلا", nextPage: "اگلا",
  },
};

function priorityTone(priority: NotificationPriority): "error" | "warn" | "neutral" {
  if (priority === "urgent") return "error";
  if (priority === "high") return "warn";
  return "neutral";
}

function extractErrorMessage(err: unknown): string {
  if (err && typeof err === "object" && "error" in err) {
    const apiErr = err as ApiErrorEnvelope;
    return apiErr.error?.message || "Unable to load notifications.";
  }
  return "Unable to reach notifications service.";
}

function isSafeInternalPath(path: string): boolean {
  return Boolean(path && path.startsWith("/") && !path.startsWith("//"));
}

function resolveNotificationPath(item: NotificationItem): string {
  if (
    item.resource_type === "appointment" &&
    item.workspace_slug === "doctor" &&
    item.resource_id
  ) {
    return `/portal/doctor/appointments/${encodeURIComponent(item.resource_id)}`;
  }
  return item.action_path;
}

function formatNotificationTime(iso: string): string {
  return (
    new Date(iso).toLocaleString("en-IN", {
      timeZone: "Asia/Kolkata",
      dateStyle: "medium",
      timeStyle: "short",
    }) + " IST"
  );
}

export function NotificationBell({
  workspaceSlug,
  departmentId = null,
  onNavigatePath,
  language = "en",
}: {
  workspaceSlug: string;
  departmentId?: string | null;
  onNavigatePath?: (path: string) => void;
  language?: DashboardLanguage;
}) {
  const t = LABELS[language];
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [open, setOpen] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [markingAll, setMarkingAll] = useState(false);

  const openRef = useRef(open);
  openRef.current = open;

  const fetchUnreadCount = useCallback(async () => {
    try {
      const res = await getNotificationUnreadCountApi();
      const count = res.data?.unread_count;
      setUnreadCount(typeof count === "number" && count >= 0 ? count : 0);
    } catch {
      // Initial bell count degrades silently when backend route or auth session is unavailable
    }
  }, []);

  const fetchList = useCallback(
    async (targetPage = page, targetUnreadOnly = unreadOnly) => {
      setLoading(true);
      setError(null);
      try {
        const res = await listNotificationsApi({
          page: targetPage,
          page_size: 10,
          unread_only: targetUnreadOnly ? true : undefined,
        });
        setItems(res.items);
        setPage(res.page);
        setTotalPages(Math.max(1, res.totalPages));
      } catch (err) {
        setError(extractErrorMessage(err));
      } finally {
        setLoading(false);
      }
    },
    [page, unreadOnly],
  );

  useEffect(() => {
    setOpen(false);
    setPage(1);
    setItems([]);
    setError(null);
    void fetchUnreadCount();
  }, [workspaceSlug, fetchUnreadCount]);

  useEffect(() => {
    if (!open) return;
    void fetchList(page, unreadOnly);
  }, [open, page, unreadOnly, fetchList]);

  useEffect(() => {
    if (!open) return;
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    const handleOutsideClick = (e: MouseEvent) => {
      if (
        containerRef.current &&
        e.target instanceof Node &&
        !containerRef.current.contains(e.target)
      ) {
        setOpen(false);
      }
    };
    window.addEventListener("keydown", handleKey);
    window.addEventListener("mousedown", handleOutsideClick);
    return () => {
      window.removeEventListener("keydown", handleKey);
      window.removeEventListener("mousedown", handleOutsideClick);
    };
  }, [open]);

  useEffect(() => {
    if (typeof WebSocket === "undefined" || !workspaceSlug) return;
    const deptQuery = departmentId
      ? `?department_id=${encodeURIComponent(departmentId)}`
      : "";
    let socket: WebSocket | null = null;
    try {
      socket = new WebSocket(
        buildWebSocketUrl(`/workspace/${encodeURIComponent(workspaceSlug)}/${deptQuery}`),
      );
      socket.onopen = () => {
        void fetchUnreadCount();
        if (openRef.current) void fetchList();
      };
      socket.onmessage = (event) => {
        try {
          const parsed = JSON.parse(String(event.data || "{}")) as {
            event_type?: string;
          };
          if (parsed.event_type === "notification.created") {
            void fetchUnreadCount();
            if (openRef.current) void fetchList();
          }
        } catch {
          // Ignore malformed WS payloads cleanly
        }
      };
    } catch {
      // Ignore WS connection failures silently; REST polling/manual refresh remains authoritative
    }
    return () => {
      socket?.close();
    };
  }, [workspaceSlug, departmentId, fetchUnreadCount, fetchList]);

  async function handleMarkRead(item: NotificationItem) {
    if (item.is_read) return;
    setBusyId(item.id);
    setError(null);
    try {
      const res = await markNotificationReadApi(item.id);
      const updated = res.data;
      setItems((prev) =>
        unreadOnly
          ? prev.filter((row) => row.id !== item.id)
          : prev.map((row) => (row.id === item.id ? updated : row)),
      );
      setUnreadCount((c) => Math.max(0, c - 1));
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  async function handleMarkAllRead() {
    setMarkingAll(true);
    setError(null);
    try {
      const res = await markAllNotificationsReadApi();
      setUnreadCount(res.data.unread_count);
      await fetchList(1, unreadOnly);
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setMarkingAll(false);
    }
  }

  const badgeText = unreadCount > 99 ? "99+" : String(unreadCount);

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        aria-label={`${t.bellLabel} (${unreadCount} unread)`}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((v) => !v)}
        className="relative inline-flex items-center gap-1.5 rounded-full border border-line bg-surface px-3 py-1.5 text-xs font-semibold text-ink hover:bg-canvas focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
      >
        <Bell className="h-4 w-4 text-primary" aria-hidden="true" />
        <span>{t.bellLabel}</span>
        {unreadCount > 0 ? (
          <span
            data-testid="notification-unread-badge"
            className="inline-flex min-w-5 items-center justify-center rounded-full bg-danger px-1.5 py-0.5 text-[11px] font-bold leading-none text-white tabular-nums"
          >
            {badgeText}
          </span>
        ) : null}
      </button>

      {open ? (
        <div
          role="dialog"
          aria-label={t.heading}
          className="absolute right-0 z-[100] mt-2 w-[360px] max-w-[92vw] rounded-xl border border-line bg-surface p-4 shadow-2xl ring-1 ring-black/5"
          style={{ backgroundColor: "var(--nc-card)" }}
        >
          <div className="flex items-center justify-between gap-2 border-b border-line pb-2">
            <h2 className="text-sm font-bold text-ink">{t.heading}</h2>
            <div className="flex items-center gap-1">
              <button
                type="button"
                aria-label={t.refresh}
                onClick={() => {
                  void fetchUnreadCount();
                  void fetchList(page, unreadOnly);
                }}
                className="rounded-md p-1 text-muted hover:bg-canvas hover:text-ink"
              >
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
              <button
                type="button"
                aria-label={t.close}
                onClick={() => setOpen(false)}
                className="rounded-md p-1 text-muted hover:bg-canvas hover:text-ink"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          </div>

          <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
            <div className="inline-flex rounded-lg border border-line bg-canvas p-0.5 text-xs">
              <button
                type="button"
                onClick={() => {
                  setUnreadOnly(false);
                  setPage(1);
                }}
                className={`rounded-md px-2.5 py-1 font-medium ${
                  !unreadOnly ? "bg-surface text-ink shadow-sm" : "text-muted"
                }`}
              >
                {t.allTab}
              </button>
              <button
                type="button"
                onClick={() => {
                  setUnreadOnly(true);
                  setPage(1);
                }}
                className={`rounded-md px-2.5 py-1 font-medium ${
                  unreadOnly ? "bg-surface text-ink shadow-sm" : "text-muted"
                }`}
              >
                {t.unreadTab}
              </button>
            </div>

            <Button
              type="button"
              variant="secondary"
              disabled={markingAll || unreadCount === 0}
              onClick={() => void handleMarkAllRead()}
              className="px-2.5 py-1 text-xs"
            >
              <CheckCheck className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
              {t.markAllRead}
            </Button>
          </div>

          <div className="mt-3 max-h-80 space-y-2 overflow-y-auto">
            {loading ? (
              <LoadingState message={t.loading} />
            ) : error ? (
              <ErrorState
                message={error}
                onRetry={() => void fetchList(page, unreadOnly)}
              />
            ) : items.length === 0 ? (
              <EmptyState title={t.emptyTitle} description={t.emptyDescription} />
            ) : (
              <ul className="space-y-2">
                {items.map((item) => {
                  const canOpen =
                    item.deep_link_allowed &&
                    isSafeInternalPath(item.action_path) &&
                    typeof onNavigatePath === "function";
                  return (
                    <li
                      key={item.id}
                      className={`rounded-lg border px-3 py-2 text-xs ${
                        item.is_read
                          ? "border-line bg-canvas/70 opacity-85"
                          : "border-primary/40 bg-canvas"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <span className="font-semibold text-ink">{item.title}</span>
                        <div className="flex items-center gap-1">
                          <StatusBadge
                            label={item.priority}
                            tone={priorityTone(item.priority)}
                          />
                          <StatusBadge
                            label={item.is_read ? t.readBadge : t.unreadBadge}
                            tone={item.is_read ? "neutral" : "warn"}
                          />
                        </div>
                      </div>
                      <p className="mt-1 text-muted">{item.message}</p>
                      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted">
                        <span>{formatNotificationTime(item.created_at)}</span>
                        <div className="flex items-center gap-2">
                          {canOpen ? (
                            <button
                              type="button"
                              onClick={() => {
                                setOpen(false);
                                onNavigatePath(resolveNotificationPath(item));
                              }}
                              className="inline-flex items-center gap-1 font-semibold text-primary hover:underline"
                            >
                              {t.openAction}
                              <ExternalLink className="h-3 w-3" aria-hidden="true" />
                            </button>
                          ) : null}
                          {!item.is_read ? (
                            <button
                              type="button"
                              disabled={busyId === item.id}
                              onClick={() => void handleMarkRead(item)}
                              className="font-semibold text-ink hover:underline"
                            >
                              {t.markRead}
                            </button>
                          ) : null}
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          {totalPages > 1 ? (
            <div className="mt-2 flex items-center justify-between border-t border-line pt-2 text-xs">
              <Button
                type="button"
                variant="secondary"
                disabled={page <= 1 || loading}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="px-2 py-1 text-xs"
              >
                {t.prevPage}
              </Button>
              <span className="text-muted">
                {page} / {totalPages}
              </span>
              <Button
                type="button"
                variant="secondary"
                disabled={page >= totalPages || loading}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="px-2 py-1 text-xs"
              >
                {t.nextPage}
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
