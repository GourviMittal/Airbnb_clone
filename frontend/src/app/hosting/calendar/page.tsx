"use client";

import { CalendarOff, Lock, Trash2 } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { Avatar } from "@/components/common/Avatar";
import { DateRangeCalendar, type SelectedRange } from "@/components/common/DateRangeCalendar";
import { useSession } from "@/components/providers/SessionProvider";
import { useToast } from "@/components/providers/ToastProvider";
import { api } from "@/lib/api";
import { formatPrice, formatRange, plural, toISODate } from "@/lib/format";
import type { HostCalendar, HostListing } from "@/lib/types";

export default function HostCalendarPage() {
  return (
    <Suspense>
      <HostCalendarView />
    </Suspense>
  );
}

function HostCalendarView() {
  const { user } = useSession();
  const toast = useToast();
  const params = useSearchParams();
  const initialListingId = Number(params.get("listing")) || null;

  const [listings, setListings] = useState<HostListing[] | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(initialListingId);
  const [calendar, setCalendar] = useState<HostCalendar | null>(null);
  const [range, setRange] = useState<SelectedRange>({ checkIn: null, checkOut: null });
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!user || !user.is_host) return;
    api
      .hostListings()
      .then((list) => {
        setListings(list);
        if (!selectedId && list.length > 0) setSelectedId(list[0].listing.id);
      })
      .catch(() => setListings([]));
  }, [user, selectedId]);

  const loadCalendar = useCallback((listingId: number) => {
    api
      .hostCalendar(listingId)
      .then(setCalendar)
      .catch((e) => toast(e instanceof Error ? e.message : "Couldn't load calendar", { kind: "error" }));
  }, [toast]);

  useEffect(() => {
    if (selectedId) loadCalendar(selectedId);
  }, [selectedId, loadCalendar]);

  const loading = listings === null || (selectedId !== null && calendar?.listing.id !== selectedId);

  const combinedBlocked = useMemo(() => {
    if (!calendar) return [];
    const activeReservations = calendar.reservations
      .filter((r) => r.status === "confirmed" || r.status === "pending")
      .map((r) => ({ check_in: r.check_in, check_out: r.check_out }));
    const manual = calendar.blocked_dates.map((b) => ({ check_in: b.start_date, check_out: b.end_date }));
    return [...activeReservations, ...manual];
  }, [calendar]);

  async function blockDates() {
    if (!selectedId || !range.checkIn || !range.checkOut) return;
    setSaving(true);
    try {
      await api.blockListingDates(selectedId, {
        start_date: toISODate(range.checkIn),
        end_date: toISODate(range.checkOut),
        reason: reason.trim() || undefined,
      });
      toast("Dates blocked on your availability calendar.");
      setRange({ checkIn: null, checkOut: null });
      setReason("");
      loadCalendar(selectedId);
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't block dates", { kind: "error" });
    } finally {
      setSaving(false);
    }
  }

  async function unblock(blockId: number) {
    if (!selectedId) return;
    try {
      await api.unblockListingDates(selectedId, blockId);
      toast("Dates are available for booking again.");
      loadCalendar(selectedId);
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't unblock dates", { kind: "error" });
    }
  }

  if (user && !user.is_host) {
    return (
      <div className="mx-auto max-w-xl px-6 py-24 text-center">
        <h1 className="text-[32px] font-semibold">Host availability calendar</h1>
        <p className="mt-3 text-muted">Publish a listing first to manage its availability calendar.</p>
        <Link href="/hosting/listings/new" className="btn-brand mt-8 inline-block rounded-lg px-6 py-3 font-semibold">Create listing</Link>
      </div>
    );
  }

  const activeReservations = (calendar?.reservations ?? []).filter((r) => r.status === "confirmed" || r.status === "pending");

  return (
    <div className="mx-auto max-w-[1280px] px-6 py-10 xl:px-10">
      <div className="mb-8 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-[32px] font-semibold">Availability calendar</h1>
          <p className="mt-1 text-sm text-muted">View guest bookings and block open dates. Confirmed guest dates are protected automatically.</p>
        </div>
        {listings && listings.length > 0 && (
          <select
            aria-label="Select property"
            value={selectedId ?? ""}
            onChange={(e) => {
              setSelectedId(Number(e.target.value));
              setRange({ checkIn: null, checkOut: null });
            }}
            className="rounded-full border border-line bg-surface px-5 py-2.5 text-sm font-semibold outline-none focus:border-ink"
          >
            {listings.map((item) => (
              <option key={item.listing.id} value={item.listing.id}>
                {item.listing.title} ({item.listing.city})
              </option>
            ))}
          </select>
        )}
      </div>

      {loading ? (
        <div className="skeleton h-96 rounded-2xl" />
      ) : !calendar ? (
        <div className="rounded-2xl bg-surface-soft p-12 text-center text-muted">No listings available to display.</div>
      ) : (
        <div className="grid gap-10 lg:grid-cols-[1fr_380px]">
          <div className="rounded-2xl border border-line bg-surface p-6">
            <h2 className="mb-1 text-lg font-semibold">{calendar.listing.title}</h2>
            <p className="mb-6 text-sm text-muted">
              Select available dates to block them for personal use or maintenance.
            </p>
            <DateRangeCalendar
              checkIn={range.checkIn}
              checkOut={range.checkOut}
              onChange={setRange}
              blocked={combinedBlocked}
            />
            <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-line-soft pt-4">
              <div className="text-sm text-muted">
                {range.checkIn && range.checkOut
                  ? `Selected: ${formatRange(range.checkIn, range.checkOut)}`
                  : "Pick start and end dates on the calendar"}
              </div>
              {range.checkIn && (
                <button type="button" onClick={() => setRange({ checkIn: null, checkOut: null })} className="text-sm font-semibold underline">
                  Clear selection
                </button>
              )}
            </div>
          </div>

          <aside className="space-y-6">
            <section className="rounded-2xl border border-line bg-surface p-6">
              <h3 className="flex items-center gap-2 text-lg font-semibold">
                <CalendarOff className="h-5 w-5" /> Block open dates
              </h3>
              <p className="mt-1 text-xs text-muted">
                Dates belonging to confirmed or pending guest reservations cannot be blocked or modified.
              </p>
              <label className="mt-4 block">
                <span className="mb-1 block text-xs font-semibold">Note (optional)</span>
                <input
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  maxLength={200}
                  placeholder="Maintenance / personal stay"
                  className="w-full rounded-lg border border-line bg-transparent px-3 py-2 text-sm outline-none focus:border-ink"
                />
              </label>
              <button
                type="button"
                disabled={!range.checkIn || !range.checkOut || saving}
                onClick={blockDates}
                className="btn-brand mt-4 w-full rounded-lg py-3 text-sm font-semibold disabled:opacity-40"
              >
                {saving ? "Blocking…" : "Block selected dates"}
              </button>

              {calendar.blocked_dates.length > 0 && (
                <div className="mt-6 border-t border-line-soft pt-4">
                  <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Host blocked ranges</h4>
                  <div className="space-y-2">
                    {calendar.blocked_dates.map((b) => (
                      <div key={b.id} className="flex items-center justify-between rounded-lg bg-surface-soft px-3 py-2 text-sm">
                        <div className="min-w-0">
                          <div className="font-semibold">{formatRange(b.start_date, b.end_date)}</div>
                          {b.reason && <div className="truncate text-xs text-muted">{b.reason}</div>}
                        </div>
                        <button
                          type="button"
                          aria-label="Unblock dates"
                          onClick={() => unblock(b.id)}
                          className="rounded-full p-1.5 text-muted hover:bg-line-soft hover:text-ink"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </section>

            <section className="rounded-2xl border border-line bg-surface p-6">
              <h3 className="mb-3 flex items-center gap-2 text-lg font-semibold">
                <Lock className="h-4 w-4" /> Guest reservations ({activeReservations.length})
              </h3>
              {activeReservations.length === 0 ? (
                <p className="text-sm text-muted">No active guest reservations for this property.</p>
              ) : (
                <div className="space-y-3">
                  {activeReservations.map((r) => (
                    <Link
                      key={r.id}
                      href={`/trips/${r.id}`}
                      className="flex items-center gap-3 rounded-xl border border-line-soft p-3 transition hover:bg-surface-soft"
                    >
                      <Avatar user={r.guest} size={36} />
                      <div className="min-w-0 flex-1 text-sm">
                        <div className="truncate font-semibold">{r.guest.name}</div>
                        <div className="text-xs text-muted">
                          {formatRange(r.check_in, r.check_out)} · {plural(r.guests, "guest")}
                        </div>
                      </div>
                      <div className="text-right text-xs">
                        <div className="font-semibold">{formatPrice(r.total_price)}</div>
                        <div className="capitalize text-muted">{r.status}</div>
                      </div>
                    </Link>
                  ))}
                </div>
              )}
            </section>
          </aside>
        </div>
      )}
    </div>
  );
}
