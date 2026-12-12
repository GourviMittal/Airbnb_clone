/* eslint-disable @next/next/no-img-element */
"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Avatar } from "@/components/common/Avatar";
import { Modal } from "@/components/common/Modal";
import { useSession } from "@/components/providers/SessionProvider";
import { useToast } from "@/components/providers/ToastProvider";
import { api, notifyNotificationsUpdated } from "@/lib/api";
import { formatPrice, formatRange, photoUrl, plural } from "@/lib/format";
import type { Booking, HostDashboard, HostListing } from "@/lib/types";

const TABS = [
  { key: "upcoming", label: "Upcoming", match: (b: Booking) => b.trip_status === "upcoming" },
  { key: "current", label: "Current stays", match: (b: Booking) => b.trip_status === "current" },
  { key: "pending", label: "Pending", match: (b: Booking) => b.trip_status === "pending" },
  { key: "completed", label: "Completed", match: (b: Booking) => b.trip_status === "completed" },
  { key: "cancelled", label: "Cancelled", match: (b: Booking) => b.trip_status === "cancelled" },
  { key: "all", label: "All", match: () => true },
] as const;

const STATUS_BADGE: Record<Booking["trip_status"], string> = {
  upcoming: "bg-ink text-bg",
  current: "bg-green-100 text-green-800 dark:bg-green-950 dark:text-green-200",
  pending: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-200",
  completed: "bg-surface-soft text-ink",
  cancelled: "bg-surface-soft text-muted",
};

/** Host dashboard ("Today"): live SQLite KPIs + reservation management across owned listings. */
export default function HostingTodayPage() {
  const { user } = useSession();
  const toast = useToast();
  const [dashboard, setDashboard] = useState<HostDashboard | null>(null);
  const [reservations, setReservations] = useState<Booking[] | null>(null);
  const [listings, setListings] = useState<HostListing[]>([]);
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("upcoming");
  const [listingFilter, setListingFilter] = useState<number | "all">("all");
  const [cancelling, setCancelling] = useState<Booking | null>(null);
  const [cancelReason, setCancelReason] = useState("");
  const [busyId, setBusyId] = useState<number | null>(null);

  const loadAll = useCallback(() => {
    if (!user || !user.is_host) return;
    Promise.all([api.hostDashboard(), api.hostReservations(), api.hostListings()])
      .then(([dash, resList, listRows]) => {
        setDashboard(dash);
        setReservations(resList);
        setListings(listRows);
      })
      .catch(() => {
        setReservations([]);
      });
  }, [user]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  if (user && !user.is_host) {
    return (
      <div className="mx-auto max-w-xl px-6 py-24 text-center">
        <h1 className="text-[32px] font-semibold">Become a host</h1>
        <p className="mt-3 text-muted">Log in as a host or sign up for a host account to access Host your house, create listings, and manage reservations.</p>
        <Link href="/become-a-host" className="btn-brand mt-8 inline-block rounded-lg px-6 py-3 font-semibold">Become a host</Link>
      </div>
    );
  }

  async function confirmPending(b: Booking) {
    setBusyId(b.id);
    try {
      await api.hostConfirmReservation(b.id);
      notifyNotificationsUpdated();
      toast("Reservation confirmed and guest notified.");
      loadAll();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't confirm reservation", { kind: "error" });
    } finally {
      setBusyId(null);
    }
  }

  async function submitCancel() {
    if (!cancelling) return;
    setBusyId(cancelling.id);
    try {
      await api.hostCancelReservation(cancelling.id, cancelReason || "Cancelled by host");
      notifyNotificationsUpdated();
      toast("Reservation cancelled and dates released.");
      setCancelling(null);
      setCancelReason("");
      loadAll();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't cancel reservation", { kind: "error" });
    } finally {
      setBusyId(null);
    }
  }

  const current = TABS.find((t) => t.key === tab)!;
  const scopedReservations = (reservations ?? []).filter(
    (b) => listingFilter === "all" || b.listing.id === listingFilter,
  );
  const visible = scopedReservations
    .filter(current.match)
    .sort((a, b) => (tab === "upcoming" ? a.check_in.localeCompare(b.check_in) : b.check_in.localeCompare(a.check_in)));

  return (
    <div className="mx-auto max-w-[1280px] px-6 py-10 xl:px-10">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3.5">
          {user && <Avatar user={user} size={48} />}
          <div>
            <h1 className="text-[32px] font-semibold">Welcome back, {user?.name.split(" ")[0]}</h1>
            <p className="mt-1 text-sm text-muted">Live performance and reservations across your properties</p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link href="/hosting/calendar" className="rounded-full border border-line px-4 py-2 text-sm font-semibold hover:border-ink">
            Availability calendar
          </Link>
          <Link href="/hosting/listings/new" className="btn-brand rounded-full px-5 py-2 text-sm font-semibold">
            + New listing
          </Link>
        </div>
      </div>

      {dashboard === null ? (
        <div className="my-8 grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-5">
          {Array.from({ length: 5 }, (_, i) => (
            <div key={i} className="skeleton h-24 rounded-xl" />
          ))}
        </div>
      ) : (
        <>
          <div className="my-8 grid grid-cols-2 gap-4 lg:grid-cols-4">
            {[
              { label: "Total confirmed revenue", value: formatPrice(dashboard.total_confirmed_revenue), hint: "All confirmed & completed stays" },
              { label: "Monthly earnings", value: formatPrice(dashboard.monthly_earnings), hint: "Current month check-ins" },
              { label: "Occupancy (next 30d)", value: `${dashboard.occupancy_percentage}%`, hint: `${dashboard.total_active_listings} active listings` },
              { label: "Active listings", value: `${dashboard.total_active_listings} / ${dashboard.total_listings}`, hint: "Live in search" },
            ].map((s) => (
              <div key={s.label} className="rounded-2xl border border-line bg-surface p-5">
                <div className="text-xs font-semibold uppercase tracking-wide text-muted">{s.label}</div>
                <div className="mt-2 text-2xl font-bold">{s.value}</div>
                <div className="mt-1 text-xs text-muted">{s.hint}</div>
              </div>
            ))}
          </div>

          <div className="mb-10 grid grid-cols-2 gap-3 sm:grid-cols-5">
            {[
              { label: "Total reservations", value: dashboard.total_reservations },
              { label: "Upcoming check-ins", value: dashboard.upcoming_check_ins },
              { label: "Upcoming check-outs", value: dashboard.upcoming_check_outs },
              { label: "Completed stays", value: dashboard.completed_stays },
              { label: "Cancelled", value: dashboard.cancelled_reservations },
            ].map((s) => (
              <div key={s.label} className="rounded-xl bg-surface-soft px-4 py-3.5">
                <div className="text-xs text-muted">{s.label}</div>
                <div className="mt-1 text-xl font-semibold">{s.value}</div>
              </div>
            ))}
          </div>
        </>
      )}

      <div className="mb-4 flex flex-wrap items-center justify-between gap-4">
        <h2 className="text-[22px] font-semibold">Reservations</h2>
        <div className="flex items-center gap-3">
          {listings.length > 1 && (
            <select
              aria-label="Filter reservations by property"
              value={listingFilter}
              onChange={(e) => setListingFilter(e.target.value === "all" ? "all" : Number(e.target.value))}
              className="rounded-full border border-line bg-surface px-4 py-2 text-sm outline-none focus:border-ink"
            >
              <option value="all">All properties ({listings.length})</option>
              {listings.map((item) => (
                <option key={item.listing.id} value={item.listing.id}>
                  {item.listing.title}
                </option>
              ))}
            </select>
          )}
          <Link href="/hosting/listings" className="text-sm font-semibold underline">Manage listings</Link>
        </div>
      </div>

      <div className="no-scrollbar mb-6 flex gap-2 overflow-x-auto">
        {TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            onClick={() => setTab(t.key)}
            className={`shrink-0 rounded-full border px-4 py-2 text-sm ${
              tab === t.key ? "border-ink font-semibold ring-1 ring-ink" : "border-line hover:border-ink"
            }`}
          >
            {t.label} ({scopedReservations.filter(t.match).length})
          </button>
        ))}
      </div>

      {reservations === null ? (
        <div className="skeleton h-48 rounded-xl" />
      ) : visible.length === 0 ? (
        <div className="rounded-xl bg-surface-soft p-10 text-center text-muted">
          You don&apos;t have any {current.label.toLowerCase()} reservations.
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {visible.map((b) => (
            <div key={b.id} className="flex flex-col justify-between rounded-2xl border border-line bg-surface p-5 transition hover:shadow-card">
              <div>
                <div className="mb-4 flex items-start justify-between gap-3">
                  <div>
                    <span className={`inline-block rounded-full px-2.5 py-0.5 text-[11px] font-semibold capitalize ${STATUS_BADGE[b.trip_status]}`}>
                      {b.trip_status}
                    </span>
                    <div className="mt-2 text-lg font-semibold">{b.guest.name}</div>
                    <div className="text-sm text-muted">{formatRange(b.check_in, b.check_out)}</div>
                    <div className="text-xs text-muted">
                      Check-in {b.check_in} · Check-out {b.check_out}
                    </div>
                  </div>
                  <Avatar user={b.guest} size={44} />
                </div>

                <div className="mb-4 flex items-center justify-between rounded-xl bg-surface-soft px-3 py-2 text-sm">
                  <span>{plural(b.guests, "guest")} · {plural(b.nights, "night")}</span>
                  <span className="font-semibold">{formatPrice(b.total_price)}</span>
                </div>
              </div>

              <div>
                <div className="flex items-center gap-3 border-t border-line-soft pt-3">
                  <img src={photoUrl(b.listing.photos[0], 200)} alt="" className="h-10 w-10 rounded-md object-cover" />
                  <span className="truncate text-sm font-medium">{b.listing.title}</span>
                </div>
                <div className="mt-3 flex flex-wrap gap-2">
                  <Link href={`/trips/${b.id}`} className="rounded-lg border border-line px-3 py-1.5 text-xs font-semibold hover:border-ink">
                    Details
                  </Link>
                  {b.can_confirm && (
                    <button
                      type="button"
                      disabled={busyId === b.id}
                      onClick={() => confirmPending(b)}
                      className="rounded-lg bg-ink px-3 py-1.5 text-xs font-semibold text-bg disabled:opacity-50"
                    >
                      {busyId === b.id ? "Confirming…" : "Confirm"}
                    </button>
                  )}
                  {b.can_cancel && (
                    <button
                      type="button"
                      disabled={busyId === b.id}
                      onClick={() => setCancelling(b)}
                      className="rounded-lg border border-line px-3 py-1.5 text-xs font-semibold text-brand hover:border-brand disabled:opacity-50"
                    >
                      Cancel
                    </button>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      <Modal
        open={cancelling !== null}
        onClose={() => {
          setCancelling(null);
          setCancelReason("");
        }}
        title="Cancel guest reservation?"
        fullScreenMobile={false}
        footer={
          <div className="flex justify-between">
            <button type="button" onClick={() => setCancelling(null)} className="rounded-lg px-4 py-3 font-semibold underline">
              Keep reservation
            </button>
            <button
              type="button"
              disabled={!cancelling || busyId === cancelling.id}
              onClick={submitCancel}
              className="rounded-lg bg-ink px-6 py-3 font-semibold text-bg disabled:opacity-50"
            >
              {busyId === cancelling?.id ? "Cancelling…" : "Confirm cancellation"}
            </button>
          </div>
        }
      >
        <div className="p-6">
          <p className="font-semibold">{cancelling?.guest.name} · {cancelling?.listing.title}</p>
          <p className="mt-1 text-sm text-muted">
            {cancelling ? formatRange(cancelling.check_in, cancelling.check_out) : ""} · Full refund of{" "}
            {cancelling ? formatPrice(cancelling.total_price) : ""} will be issued and the guest will be notified.
          </p>
          <label className="mt-4 block">
            <span className="mb-1.5 block text-sm font-semibold">Reason for guest (optional)</span>
            <textarea
              value={cancelReason}
              onChange={(e) => setCancelReason(e.target.value)}
              rows={2}
              maxLength={500}
              placeholder="Property maintenance required…"
              className="w-full rounded-lg border border-line bg-transparent p-3 text-sm outline-none focus:border-ink"
            />
          </label>
        </div>
      </Modal>
    </div>
  );
}
