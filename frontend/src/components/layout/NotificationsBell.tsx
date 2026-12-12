"use client";

import { formatDistanceToNow, parseISO } from "date-fns";
import { Bell, Check, Trash2 } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { useSession } from "@/components/providers/SessionProvider";
import { api } from "@/lib/api";
import type { Notification, User } from "@/lib/types";

const TYPE_META: Record<string, { label: string; style: string }> = {
  booking_confirmed: { label: "Confirmed", style: "bg-green-100 text-green-800 dark:bg-green-950 dark:text-green-200" },
  new_booking: { label: "New booking", style: "bg-green-100 text-green-800 dark:bg-green-950 dark:text-green-200" },
  booking_pending: { label: "Pending", style: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-200" },
  reservation_attention: { label: "Action needed", style: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-200" },
  booking_cancelled: { label: "Cancelled", style: "bg-surface-soft text-muted" },
  guest_cancellation: { label: "Guest cancelled", style: "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-200" },
  host_cancelled: { label: "Host cancelled", style: "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-200" },
  booking_status_changed: { label: "Status update", style: "bg-surface-soft text-ink" },
  review_submitted: { label: "Review", style: "bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-200" },
};

function formatTime(iso: string): string {
  try {
    return formatDistanceToNow(parseISO(iso), { addSuffix: true });
  } catch {
    return "";
  }
}

export function NotificationsBell({ userOverride }: { userOverride?: User | null } = {}) {
  const { user: sessionUser } = useSession();
  const user = userOverride !== undefined ? userOverride : sessionUser;
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<Notification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  const loadCount = useCallback(() => {
    if (!user) return;
    api
      .notificationUnreadCount()
      .then((res) => setUnreadCount(res.unread_count))
      .catch(() => {});
  }, [user]);

  const loadList = useCallback(() => {
    if (!user) return;
    setLoading(true);
    api
      .notifications()
      .then((list) => {
        setItems(list);
        setUnreadCount(list.filter((n) => !n.is_read).length);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [user]);

  useEffect(() => {
    loadCount();
    const onRefresh = () => {
      loadCount();
      if (open) loadList();
    };
    window.addEventListener("notifications:refresh", onRefresh);
    return () => window.removeEventListener("notifications:refresh", onRefresh);
  }, [loadCount, loadList, open]);

  useEffect(() => {
    const onClick = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  async function markRead(n: Notification) {
    if (n.is_read) return;
    setItems((prev) => prev.map((x) => (x.id === n.id ? { ...x, is_read: true } : x)));
    setUnreadCount((c) => Math.max(0, c - 1));
    api.markNotificationRead(n.id).catch(() => loadList());
  }

  async function markAll() {
    setItems((prev) => prev.map((x) => ({ ...x, is_read: true })));
    setUnreadCount(0);
    api.markAllNotificationsRead().catch(() => loadList());
  }

  async function remove(n: Notification) {
    setItems((prev) => prev.filter((x) => x.id !== n.id));
    if (!n.is_read) setUnreadCount((c) => Math.max(0, c - 1));
    api.deleteNotification(n.id).catch(() => loadList());
  }

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        disabled={!user}
        aria-label="Notifications"
        aria-expanded={open}
        onClick={() => {
          if (!user) return;
          const next = !open;
          setOpen(next);
          if (next) loadList();
        }}
        className="relative rounded-full p-3 hover:bg-surface-soft disabled:opacity-50"
      >
        <Bell className="h-4 w-4" />
        {user && unreadCount > 0 && (
          <span
            data-testid="unread-count"
            className="bg-brand absolute right-1.5 top-1.5 flex h-4 min-w-4 items-center justify-center rounded-full px-1 text-[10px] font-bold text-white"
          >
            {unreadCount > 99 ? "99+" : unreadCount}
          </span>
        )}
      </button>

      {user && open && (
        <div className="absolute right-0 top-[calc(100%+8px)] z-50 w-[min(360px,calc(100vw-24px))] overflow-hidden rounded-2xl bg-surface shadow-card ring-1 ring-line-soft">
          <div className="flex items-center justify-between border-b border-line-soft px-4 py-3">
            <div className="flex items-center gap-2">
              <span className="text-sm font-semibold">Notifications</span>
              {unreadCount > 0 && (
                <span className="rounded-full bg-surface-soft px-2 py-0.5 text-[11px] font-semibold text-muted">
                  {unreadCount} unread
                </span>
              )}
            </div>
            {unreadCount > 0 && (
              <button type="button" onClick={markAll} className="text-xs font-semibold underline hover:opacity-80">
                Mark all as read
              </button>
            )}
          </div>

          <div className="max-h-96 divide-y divide-line-soft overflow-y-auto">
            {loading && items.length === 0 ? (
              <div className="space-y-3 p-4">
                <div className="skeleton h-14 rounded-lg" />
                <div className="skeleton h-14 rounded-lg" />
              </div>
            ) : items.length === 0 ? (
              <div className="px-6 py-10 text-center">
                <Bell className="mx-auto mb-2 h-7 w-7 text-muted" strokeWidth={1.5} />
                <p className="text-sm font-semibold">You&apos;re all caught up</p>
                <p className="mt-1 text-xs text-muted">Booking updates, cancellations, and reviews will appear here.</p>
              </div>
            ) : (
              items.map((n) => {
                const meta = TYPE_META[n.type] ?? { label: n.type.replaceAll("_", " "), style: "bg-surface-soft text-muted" };
                const href = n.related_booking_id ? `/trips/${n.related_booking_id}` : "/trips";
                return (
                  <div
                    key={n.id}
                    className={`px-4 py-3 transition hover:bg-surface-soft ${n.is_read ? "opacity-75" : "bg-surface-soft/50"}`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <Link
                        href={href}
                        onClick={() => {
                          markRead(n);
                          setOpen(false);
                        }}
                        className="min-w-0 flex-1"
                      >
                        <div className="mb-1 flex flex-wrap items-center gap-1.5">
                          <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${meta.style}`}>
                            {meta.label}
                          </span>
                          <span className="text-[11px] text-muted">{formatTime(n.created_at)}</span>
                          {!n.is_read && <span className="bg-brand h-2 w-2 rounded-full" title="Unread" />}
                        </div>
                        <div className="text-sm font-semibold">{n.title}</div>
                        <p className="mt-0.5 text-xs leading-relaxed text-muted">{n.message}</p>
                      </Link>
                      <div className="flex shrink-0 flex-col gap-1">
                        {!n.is_read && (
                          <button
                            type="button"
                            aria-label="Mark as read"
                            title="Mark as read"
                            onClick={() => markRead(n)}
                            className="rounded-full p-1 text-muted hover:bg-line-soft hover:text-ink"
                          >
                            <Check className="h-3.5 w-3.5" />
                          </button>
                        )}
                        <button
                          type="button"
                          aria-label="Delete notification"
                          title="Delete"
                          onClick={() => remove(n)}
                          className="rounded-full p-1 text-muted hover:bg-line-soft hover:text-ink"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
