"""Host dashboard: metrics, owned listings, reservations, status toggles, and availability calendar."""

from datetime import datetime, timedelta

from fastapi import APIRouter, Body, HTTPException, Query, Response, status
from sqlalchemy import case, func, select
from sqlalchemy.exc import OperationalError

from .. import serializers
from ..database import immediate_write_session
from ..deps import DB, CurrentHost
from ..models import Booking, Listing, ListingBlockedDate, User
from ..schemas import (
    BookingCancel,
    BookingOut,
    HostBlockDateCreate,
    HostBlockedRangeOut,
    HostCalendarOut,
    HostDashboardOut,
    HostListing,
    ListingStatusUpdate,
    TripStatus,
)
from ..services import availability, notifications
from ..services.clock import today
from .bookings import _booking_lock, _is_sqlite_lock_error, load_bookings

router = APIRouter(prefix="/host", tags=["host"])


def _owned_listing_or_404(db: DB, listing_id: int, host_id: int) -> Listing:
    listing = db.get(Listing, listing_id)
    if listing is None or listing.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found")
    if listing.host_id != host_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only manage your own listings")
    return listing


@router.get("/dashboard", response_model=HostDashboardOut)
def host_dashboard(db: DB, host: CurrentHost):
    """Real-time host KPIs calculated directly from SQLite listings and bookings."""
    now = today()
    listings = list(
        db.scalars(
            select(Listing).where(Listing.host_id == host.id, Listing.deleted_at.is_(None))
        ).all()
    )
    active_ids = {l.id for l in listings if l.is_active}
    owned_ids = [l.id for l in listings]

    if not owned_ids:
        return HostDashboardOut(
            total_active_listings=0,
            total_listings=0,
            total_reservations=0,
            upcoming_check_ins=0,
            upcoming_check_outs=0,
            current_stays=0,
            completed_stays=0,
            cancelled_reservations=0,
            total_confirmed_revenue=0,
            monthly_earnings=0,
            occupancy_percentage=0.0,
        )

    bookings = list(db.scalars(select(Booking).where(Booking.listing_id.in_(owned_ids))).all())
    window_start = now
    window_end = now + timedelta(days=30)

    upcoming_check_ins = 0
    upcoming_check_outs = 0
    current_stays = 0
    completed_stays = 0
    cancelled_reservations = 0
    total_confirmed_revenue = 0
    monthly_earnings = 0
    occupied_nights = 0

    for b in bookings:
        lifecycle = serializers.effective_booking_status(b)
        if lifecycle == "cancelled":
            cancelled_reservations += 1
            continue
        if lifecycle in ("confirmed", "completed"):
            total_confirmed_revenue += b.total_price
            if b.check_in.year == now.year and b.check_in.month == now.month:
                monthly_earnings += b.total_price
            if b.listing_id in active_ids and b.check_out > window_start and b.check_in < window_end:
                overlap_start = max(b.check_in, window_start)
                overlap_end = min(b.check_out, window_end)
                occupied_nights += max(0, (overlap_end - overlap_start).days)

        if lifecycle == "completed":
            completed_stays += 1
        elif lifecycle == "confirmed":
            if b.check_in >= now:
                upcoming_check_ins += 1
            if b.check_out > now:
                upcoming_check_outs += 1
            if b.check_in <= now < b.check_out:
                current_stays += 1

    total_capacity_nights = len(active_ids) * 30
    occupancy = round(min(100.0, (occupied_nights / total_capacity_nights) * 100.0), 1) if total_capacity_nights > 0 else 0.0

    return HostDashboardOut(
        total_active_listings=len(active_ids),
        total_listings=len(listings),
        total_reservations=len(bookings),
        upcoming_check_ins=upcoming_check_ins,
        upcoming_check_outs=upcoming_check_outs,
        current_stays=current_stays,
        completed_stays=completed_stays,
        cancelled_reservations=cancelled_reservations,
        total_confirmed_revenue=total_confirmed_revenue,
        monthly_earnings=monthly_earnings,
        occupancy_percentage=occupancy,
    )


@router.get("/listings", response_model=list[HostListing])
def my_listings(db: DB, host: CurrentHost):
    listings = list(
        db.scalars(
            select(Listing)
            .where(Listing.host_id == host.id, Listing.deleted_at.is_(None))
            .options(*serializers.CARD_LOAD_OPTIONS)
            .order_by(Listing.created_at.desc(), Listing.id.desc())
        ).unique()
    )
    if not listings:
        return []
    confirmed = Booking.status.in_(("confirmed", "completed"))
    active_upcoming = Booking.status.in_(("confirmed",)) & (Booking.check_out > today())
    stats = {
        row.listing_id: row
        for row in db.execute(
            select(
                Booking.listing_id,
                func.sum(case((active_upcoming, 1), else_=0)).label("upcoming"),
                func.sum(case((confirmed, 1), else_=0)).label("total"),
                func.sum(case((confirmed, Booking.total_price), else_=0)).label("earnings"),
            )
            .where(Booking.listing_id.in_([l.id for l in listings]))
            .group_by(Booking.listing_id)
        )
    }
    return [
        HostListing(
            listing=card,
            upcoming_bookings=stats[card.id].upcoming if card.id in stats else 0,
            total_bookings=stats[card.id].total if card.id in stats else 0,
            earnings=stats[card.id].earnings if card.id in stats else 0,
            is_active=card.is_active,
        )
        for card in serializers.listing_cards(db, listings)
    ]


@router.patch("/listings/{listing_id}/status", response_model=HostListing)
def update_listing_status(db: DB, host: CurrentHost, listing_id: int, body: ListingStatusUpdate):
    listing = _owned_listing_or_404(db, listing_id, host.id)
    listing.is_active = body.is_active
    db.commit()
    db.refresh(listing)
    all_rows = my_listings(db, host)
    return next(row for row in all_rows if row.listing.id == listing_id)


@router.get("/reservations", response_model=list[BookingOut])
def my_reservations(
    db: DB,
    host: CurrentHost,
    status_filter: TripStatus | None = Query(default=None, alias="status"),
    listing_id: int | None = Query(default=None, gt=0),
):
    if listing_id is not None:
        _owned_listing_or_404(db, listing_id, host.id)
        conditions = [Booking.listing_id == listing_id]
    else:
        owned = select(Listing.id).where(Listing.host_id == host.id)
        conditions = [Booking.listing_id.in_(owned)]
    items = serializers.bookings_out(db, load_bookings(db, *conditions))
    if status_filter is not None:
        return [b for b in items if b.trip_status == status_filter]
    return items


@router.get("/listings/{listing_id}/calendar", response_model=HostCalendarOut)
def get_listing_calendar(db: DB, host: CurrentHost, listing_id: int):
    listing = _owned_listing_or_404(db, listing_id, host.id)
    card = serializers.listing_cards(db, [listing])[0]
    reservations = serializers.bookings_out(db, load_bookings(db, Booking.listing_id == listing_id))
    blocked = list(
        db.scalars(
            select(ListingBlockedDate)
            .where(ListingBlockedDate.listing_id == listing_id)
            .order_by(ListingBlockedDate.start_date)
        ).all()
    )
    return HostCalendarOut(listing=card, reservations=reservations, blocked_dates=blocked)


@router.post(
    "/listings/{listing_id}/blocked-dates",
    response_model=HostBlockedRangeOut,
    status_code=status.HTTP_201_CREATED,
)
def block_listing_dates(db: DB, host: CurrentHost, listing_id: int, body: HostBlockDateCreate):
    _owned_listing_or_404(db, listing_id, host.id)
    if body.start_date < today():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Start date cannot be in the past.")

    try:
        with _booking_lock, immediate_write_session(db.get_bind()) as tx_db:
            tx_listing = tx_db.get(Listing, listing_id)
            if tx_listing is None or tx_listing.deleted_at is not None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found")
            if tx_listing.host_id != host.id:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only manage your own listings")
            if availability.has_booking_overlap(tx_db, listing_id, body.start_date, body.end_date):
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    "Cannot block dates that overlap a confirmed or pending guest reservation.",
                )
            if availability.has_manual_block_overlap(tx_db, listing_id, body.start_date, body.end_date):
                raise HTTPException(status.HTTP_409_CONFLICT, "These dates are already blocked.")

            block = ListingBlockedDate(
                listing_id=listing_id,
                start_date=body.start_date,
                end_date=body.end_date,
                reason=body.reason,
            )
            tx_db.add(block)
            tx_db.flush()
            block_id = block.id
    except OperationalError as exc:
        if _is_sqlite_lock_error(exc):
            raise HTTPException(status.HTTP_409_CONFLICT, "Calendar lock conflict; please retry.") from exc
        raise

    db.rollback()
    return db.get(ListingBlockedDate, block_id)


@router.delete("/listings/{listing_id}/blocked-dates/{block_id}", status_code=status.HTTP_204_NO_CONTENT)
def unblock_listing_dates(db: DB, host: CurrentHost, listing_id: int, block_id: int):
    _owned_listing_or_404(db, listing_id, host.id)
    block = db.get(ListingBlockedDate, block_id)
    if block is None or block.listing_id != listing_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Blocked date range not found")
    db.delete(block)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _get_host_booking(tx_db, booking_id: int, host_id: int) -> tuple[Booking, Listing]:
    booking = tx_db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Booking not found")
    listing = tx_db.get(Listing, booking.listing_id)
    if listing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found")
    if listing.host_id != host_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only manage reservations for your own listings.")
    return booking, listing


@router.post("/reservations/{booking_id}/confirm", response_model=BookingOut)
def host_confirm_reservation(db: DB, host: CurrentHost, booking_id: int):
    """Allow a host to confirm an eligible pending reservation and notify the guest."""
    try:
        with _booking_lock, immediate_write_session(db.get_bind()) as tx_db:
            booking, listing = _get_host_booking(tx_db, booking_id, host.id)
            lifecycle = serializers.effective_booking_status(booking)
            if lifecycle == "confirmed":
                raise HTTPException(status.HTTP_409_CONFLICT, "This reservation is already confirmed.")
            if lifecycle != "pending":
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    f"Only pending reservations can be confirmed (current status: {lifecycle}).",
                )
            if not availability.is_available(
                tx_db, listing.id, booking.check_in, booking.check_out, exclude_booking_id=booking.id
            ):
                raise HTTPException(status.HTTP_409_CONFLICT, "Those dates are no longer available.")

            booking.status = "confirmed"
            booking.confirmed_at = datetime.now()
            guest = tx_db.get(User, booking.guest_id)
            if guest is not None:
                notifications.notify_booking_confirmed(tx_db, booking, listing, guest)
                notifications.notify_booking_status_changed(tx_db, booking, listing, new_status="confirmed")
    except OperationalError as exc:
        if _is_sqlite_lock_error(exc):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Booking conflict while updating reservation; please try again.",
            ) from exc
        raise

    db.rollback()
    return serializers.bookings_out(db, load_bookings(db, Booking.id == booking_id))[0]


@router.post("/reservations/{booking_id}/cancel", response_model=BookingOut)
def host_cancel_reservation(
    db: DB,
    host: CurrentHost,
    booking_id: int,
    body: BookingCancel | None = Body(default=None),
):
    """Allow a host to cancel an eligible pending/upcoming reservation and notify the guest."""
    try:
        with _booking_lock, immediate_write_session(db.get_bind()) as tx_db:
            booking, listing = _get_host_booking(tx_db, booking_id, host.id)
            lifecycle = serializers.effective_booking_status(booking)
            if lifecycle == "cancelled":
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "This reservation is already cancelled.")
            if serializers.trip_status(booking) not in ("pending", "upcoming"):
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only pending or upcoming reservations can be cancelled.")

            booking.status = "cancelled"
            booking.cancelled_at = datetime.now()
            booking.cancellation_reason = body.reason if body else None
            guest = tx_db.get(User, booking.guest_id)
            if guest is not None:
                notifications.notify_booking_cancelled(tx_db, booking, listing, guest, by_host=True)
    except OperationalError as exc:
        if _is_sqlite_lock_error(exc):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Booking conflict while cancelling reservation; please try again.",
            ) from exc
        raise

    db.rollback()
    return serializers.bookings_out(db, load_bookings(db, Booking.id == booking_id))[0]
