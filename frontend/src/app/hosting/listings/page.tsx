/* eslint-disable @next/next/no-img-element */
"use client";

import { Calendar, Eye, EyeOff, Pencil, Plus, Star, Trash2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Modal } from "@/components/common/Modal";
import { useSession } from "@/components/providers/SessionProvider";
import { useToast } from "@/components/providers/ToastProvider";
import { api } from "@/lib/api";
import { formatPrice, formatRating, photoUrl, propertyLabel } from "@/lib/format";
import type { HostListing } from "@/lib/types";

export default function HostListingsPage() {
  const { user } = useSession();
  const toast = useToast();
  const [rows, setRows] = useState<HostListing[] | null>(null);
  const [deleting, setDeleting] = useState<HostListing | null>(null);
  const [togglingId, setTogglingId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (user) api.hostListings().then(setRows).catch(() => setRows([]));
  }, [user]);

  async function toggleStatus(row: HostListing) {
    const nextActive = !(row.is_active ?? row.listing.is_active ?? true);
    setTogglingId(row.listing.id);
    try {
      const updated = await api.updateListingStatus(row.listing.id, nextActive);
      setRows((prev) => prev?.map((r) => (r.listing.id === row.listing.id ? updated : r)) ?? null);
      toast(nextActive ? "Listing is now active in search." : "Listing paused (hidden from search).");
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't update status", { kind: "error" });
    } finally {
      setTogglingId(null);
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await api.deleteListing(deleting.listing.id);
      setRows((r) => r?.filter((x) => x.listing.id !== deleting.listing.id) ?? null);
      toast("Listing deleted");
      setDeleting(null);
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't delete listing", { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-[1280px] px-6 py-10 xl:px-10">
      <div className="mb-8 flex items-center justify-between">
        <div>
          <h1 className="text-[32px] font-semibold">Your listings</h1>
          <p className="mt-1 text-sm text-muted">Manage pricing, photos, availability, and active status</p>
        </div>
        <Link href="/hosting/listings/new" aria-label="Create listing" className="btn-brand flex items-center gap-2 rounded-full px-5 py-3 text-sm font-semibold">
          <Plus className="h-4 w-4" /> <span className="hidden sm:inline">Create listing</span>
        </Link>
      </div>

      {rows === null ? (
        <div className="skeleton h-64 rounded-xl" />
      ) : rows.length === 0 ? (
        <div className="rounded-xl bg-surface-soft p-12 text-center">
          <p className="mb-6 text-muted">You don&apos;t have any listings yet.</p>
          <Link href="/hosting/listings/new" className="btn-brand rounded-lg px-6 py-3 font-semibold">Create your first listing</Link>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[860px] text-left text-sm">
            <thead className="border-b border-line text-xs uppercase text-muted">
              <tr>
                <th className="py-3 font-semibold">Listing</th>
                <th className="py-3 font-semibold">Status</th>
                <th className="py-3 font-semibold">Location</th>
                <th className="py-3 font-semibold">Price</th>
                <th className="py-3 font-semibold">Rating</th>
                <th className="py-3 font-semibold">Upcoming</th>
                <th className="py-3 font-semibold">Earnings</th>
                <th className="py-3 text-right font-semibold">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-soft">
              {rows.map((row) => {
                const { listing: l, upcoming_bookings, earnings } = row;
                const active = row.is_active ?? l.is_active ?? true;
                return (
                  <tr key={l.id} className="hover:bg-surface-soft">
                    <td className="py-3 pr-4">
                      <Link href={`/rooms/${l.id}`} className="flex items-center gap-4">
                        <img src={photoUrl(l.photos[0], 200)} alt="" className={`h-14 w-20 rounded-lg object-cover ${active ? "" : "opacity-60 grayscale"}`} />
                        <span>
                          <span className="block max-w-[240px] truncate font-semibold">{l.title}</span>
                          <span className="text-muted">{propertyLabel(l.property_type)}</span>
                        </span>
                      </Link>
                    </td>
                    <td className="py-3 pr-4">
                      <button
                        type="button"
                        disabled={togglingId === l.id}
                        onClick={() => toggleStatus(row)}
                        className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold transition ${
                          active
                            ? "bg-green-100 text-green-800 hover:bg-green-200 dark:bg-green-950 dark:text-green-200"
                            : "bg-surface-soft text-muted hover:bg-line-soft"
                        }`}
                      >
                        {active ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
                        {togglingId === l.id ? "Updating…" : active ? "Active" : "Paused"}
                      </button>
                    </td>
                    <td className="py-3 pr-4">{l.city}, {l.state}</td>
                    <td className="py-3 pr-4">{formatPrice(l.price_per_night)}</td>
                    <td className="py-3 pr-4"><span className="flex items-center gap-1"><Star className="h-3 w-3 fill-current" />{formatRating(l.rating)} ({l.review_count})</span></td>
                    <td className="py-3 pr-4">{upcoming_bookings}</td>
                    <td className="py-3 pr-4">{formatPrice(earnings)}</td>
                    <td className="py-3">
                      <div className="flex justify-end gap-1">
                        <Link href={`/hosting/calendar?listing=${l.id}`} aria-label="Manage calendar" title="Availability calendar" className="rounded-full p-2 hover:bg-line-soft"><Calendar className="h-4 w-4" /></Link>
                        <Link href={`/hosting/listings/${l.id}/edit`} aria-label="Edit listing" title="Edit listing" className="rounded-full p-2 hover:bg-line-soft"><Pencil className="h-4 w-4" /></Link>
                        <button type="button" aria-label="Delete listing" title="Delete listing" onClick={() => setDeleting(row)} className="rounded-full p-2 hover:bg-line-soft"><Trash2 className="h-4 w-4" /></button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <Modal
        open={deleting !== null}
        onClose={() => setDeleting(null)}
        title="Delete listing?"
        fullScreenMobile={false}
        footer={
          <div className="flex justify-between">
            <button type="button" onClick={() => setDeleting(null)} className="rounded-lg px-4 py-3 font-semibold underline">Cancel</button>
            <button type="button" onClick={confirmDelete} disabled={busy} className="rounded-lg bg-ink px-6 py-3 font-semibold text-bg disabled:opacity-50">{busy ? "Deleting…" : "Delete"}</button>
          </div>
        }
      >
        <div className="p-6">
          <p className="font-semibold">{deleting?.listing.title}</p>
          <p className="mt-2 text-muted">Guests won&apos;t be able to find or book it anymore. Past trips stay in guests&apos; history. Listings with upcoming reservations can&apos;t be deleted.</p>
        </div>
      </Modal>
    </div>
  );
}
