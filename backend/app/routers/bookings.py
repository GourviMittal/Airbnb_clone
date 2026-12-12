"""Guest booking flow: reserve, mock payment confirm, list trips, view, cancel."""

import threading
from datetime import datetime

from fastapi import APIRouter, Body, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import joinedload

from .. import serializers
from ..database import immediate_write_session
from ..deps import DB, CurrentGuest
from ..models import Booking, Listing
from ..schemas import BookingCancel, BookingConfirm, BookingCreate, BookingOut, BookingStatus
from ..services import availability, notifications, pricing
from ..services.clock import today
from .listings import get_active_listing

router = APIRouter(prefix="/bookings", tags=["bookings"])

# Thread-level lock smooths intra-process contention, while SQLite BEGIN IMMEDIATE
# write transactions (plus busy_timeout) serialize across separate connections.
# Multi-worker deployments on Postgres would replace this with row locks / exclusion constraints.
_booking_lock = threading.Lock()

BOOKING_LOAD_OPTIONS = (
    joinedload(Booking.guest),
    joinedload(Booking.review),
    joinedload(Booking.listing).options(*serializers.CARD_LOAD_OPTIONS),
)


def load_bookings(db: DB, *conditions) -> list[Booking]:
    return list(
        db.scalars(
            select(Booking).where(*conditions).options(*BOOKING_LOAD_OPTIONS).order_by(Booking.check_in.desc())
        ).unique()
    )


def _is_sqlite_lock_error(exc: OperationalError) -> bool:
    msg = str(exc).lower()
    return "locked" in msg or "busy" in msg


@router.post("", response_model=BookingOut, status_code=status.HTTP_201_CREATED)
def create_booking(db: DB, user: CurrentGuest, body: BookingCreate):
    listing = get_active_listing(db, body.listing_id)
    if not listing.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This listing is currently inactive.")
    if listing.host_id == user.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You can't book your own listing.")
    error = availability.validate_stay_dates(body.check_in, body.check_out, today())
    if error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, error)
    if body.guests > listing.max_guests:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"This place allows up to {listing.max_guests} guests."
        )

    q = pricing.quote_stay(listing.price_per_night, listing.cleaning_fee, body.check_in, body.check_out)
    initial_status = "confirmed" if body.confirm_payment else "pending"
    now_dt = datetime.now()

    try:
        with _booking_lock, immediate_write_session(db.get_bind()) as tx_db:
            tx_listing = tx_db.get(Listing, listing.id)
            if tx_listing is None or tx_listing.deleted_at is not None or not tx_listing.is_active:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found")
            if not availability.is_available(tx_db, tx_listing.id, body.check_in, body.check_out):
                raise HTTPException(status.HTTP_409_CONFLICT, "Those dates are no longer available.")

            booking = Booking(
                listing_id=tx_listing.id,
                guest_id=user.id,
                check_in=body.check_in,
                check_out=body.check_out,
                guests=body.guests,
                status=initial_status,
                nightly_price=q.nightly_price,
                nights=q.nights,
                cleaning_fee=q.cleaning_fee,
                service_fee=q.service_fee,
                taxes=q.taxes,
                total_price=q.total,
                confirmed_at=now_dt if initial_status == "confirmed" else None,
            )
            tx_db.add(booking)
            tx_db.flush()
            if initial_status == "confirmed":
                notifications.notify_booking_confirmed(tx_db, booking, tx_listing, user)
            else:
                notifications.notify_booking_pending(tx_db, booking, tx_listing, user)
            booking_id = booking.id
    except OperationalError as exc:
        if _is_sqlite_lock_error(exc):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Booking conflict while locking dates; please try again.",
            ) from exc
        raise

    db.rollback()  # refresh read snapshot on WAL connection before reading newly committed row
    return serializers.bookings_out(db, load_bookings(db, Booking.id == booking_id))[0]


@router.post("/{booking_id}/confirm", response_model=BookingOut)
def confirm_booking(
    db: DB,
    user: CurrentGuest,
    booking_id: int,
    _body: BookingConfirm | None = Body(default=None),
):
    """Confirm mock payment and transition a pending booking to confirmed."""
    try:
        with _booking_lock, immediate_write_session(db.get_bind()) as tx_db:
            booking = tx_db.get(Booking, booking_id)
            if booking is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Booking not found")
            if booking.guest_id != user.id:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only confirm your own bookings.")

            lifecycle = serializers.effective_booking_status(booking)
            if lifecycle == "confirmed":
                raise HTTPException(status.HTTP_409_CONFLICT, "This booking is already confirmed.")
            if lifecycle != "pending":
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    f"Only pending bookings can be confirmed (current status: {lifecycle}).",
                )

            listing = tx_db.get(Listing, booking.listing_id)
            if listing is None or listing.deleted_at is not None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found")

            error = availability.validate_stay_dates(booking.check_in, booking.check_out, today())
            if error:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, error)
            if not availability.is_available(
                tx_db, listing.id, booking.check_in, booking.check_out, exclude_booking_id=booking.id
            ):
                raise HTTPException(status.HTTP_409_CONFLICT, "Those dates are no longer available.")

            booking.status = "confirmed"
            booking.confirmed_at = datetime.now()
            notifications.notify_booking_confirmed(tx_db, booking, listing, user)
    except OperationalError as exc:
        if _is_sqlite_lock_error(exc):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Booking conflict while confirming reservation; please try again.",
            ) from exc
        raise

    db.rollback()
    return serializers.bookings_out(db, load_bookings(db, Booking.id == booking_id))[0]


@router.get("/me", response_model=list[BookingOut])
def my_trips(
    db: DB,
    user: CurrentGuest,
    status_filter: BookingStatus | None = Query(default=None, alias="status"),
):
    items = serializers.bookings_out(db, load_bookings(db, Booking.guest_id == user.id))
    if status_filter is not None:
        return [item for item in items if item.status == status_filter]
    return items


@router.get("/cancellations", response_model=list[BookingOut])
def my_cancellations(db: DB, user: CurrentGuest):
    return serializers.bookings_out(
        db,
        load_bookings(db, Booking.guest_id == user.id, Booking.status == "cancelled"),
    )


@router.get("/{booking_id}", response_model=BookingOut)
def get_booking(db: DB, user: CurrentGuest, booking_id: int):
    bookings = load_bookings(db, Booking.id == booking_id)
    if not bookings:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Booking not found")
    booking = bookings[0]
    # Visible only to the guest who booked and the host of the listing.
    if user.id not in (booking.guest_id, booking.listing.host_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You don't have access to this booking.")
    return serializers.bookings_out(db, bookings)[0]


@router.post("/{booking_id}/cancel", response_model=BookingOut)
def cancel_booking(
    db: DB,
    user: CurrentGuest,
    booking_id: int,
    body: BookingCancel | None = Body(default=None),
):
    try:
        with _booking_lock, immediate_write_session(db.get_bind()) as tx_db:
            booking = tx_db.get(Booking, booking_id)
            if booking is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Booking not found")
            if booking.guest_id != user.id:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only cancel your own bookings.")

            lifecycle = serializers.effective_booking_status(booking)
            if lifecycle == "cancelled":
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "This booking is already cancelled.")
            if serializers.trip_status(booking) not in ("pending", "upcoming"):
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only upcoming trips can be cancelled.")

            booking.status = "cancelled"  # frees the dates while preserving booking history
            booking.cancelled_at = datetime.now()
            booking.cancellation_reason = body.reason if body else None
            listing = tx_db.get(Listing, booking.listing_id)
            if listing is not None:
                notifications.notify_booking_cancelled(tx_db, booking, listing, user)
    except OperationalError as exc:
        if _is_sqlite_lock_error(exc):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Booking conflict while cancelling reservation; please try again.",
            ) from exc
        raise

    db.rollback()
    return serializers.bookings_out(db, load_bookings(db, Booking.id == booking_id))[0]

