"""Deduplicated persistent notification helpers for guest and host events."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Booking, Listing, Notification, User


def _date_span(booking: Booking) -> str:
    return f"{booking.check_in.isoformat()} to {booking.check_out.isoformat()}"


def create_notification(
    db: Session,
    *,
    user_id: int,
    title: str,
    message: str,
    type: str,
    related_booking_id: int | None = None,
) -> Notification:
    """Create a notification once per (user_id, type, related_booking_id) to prevent duplicates."""
    if related_booking_id is not None:
        for pending in db.new:
            if (
                isinstance(pending, Notification)
                and pending.user_id == user_id
                and pending.type == type
                and pending.related_booking_id == related_booking_id
            ):
                return pending
        existing = db.scalar(
            select(Notification).where(
                Notification.user_id == user_id,
                Notification.type == type,
                Notification.related_booking_id == related_booking_id,
            )
        )
        if existing is not None:
            return existing

    notification = Notification(
        user_id=user_id,
        title=title,
        message=message,
        type=type,
        related_booking_id=related_booking_id,
    )
    db.add(notification)
    return notification


def notify_booking_pending(db: Session, booking: Booking, listing: Listing, guest: User) -> None:
    span = _date_span(booking)
    create_notification(
        db,
        user_id=guest.id,
        type="booking_pending",
        related_booking_id=booking.id,
        title="Booking pending payment",
        message=f"Your reservation at {listing.title} ({span}) is awaiting mock payment confirmation.",
    )
    create_notification(
        db,
        user_id=listing.host_id,
        type="reservation_attention",
        related_booking_id=booking.id,
        title="New reservation requiring attention",
        message=f"{guest.name} started checkout for {listing.title} ({span}) — awaiting confirmation.",
    )


def notify_booking_confirmed(db: Session, booking: Booking, listing: Listing, guest: User) -> None:
    span = _date_span(booking)
    create_notification(
        db,
        user_id=guest.id,
        type="booking_confirmed",
        related_booking_id=booking.id,
        title="Booking confirmed",
        message=f"Your stay at {listing.title} ({span}) is confirmed for ₹{booking.total_price:,}.",
    )
    create_notification(
        db,
        user_id=listing.host_id,
        type="new_booking",
        related_booking_id=booking.id,
        title="New guest booking",
        message=f"{guest.name} booked {listing.title} for {span} (₹{booking.total_price:,}).",
    )


def notify_booking_cancelled(
    db: Session,
    booking: Booking,
    listing: Listing,
    guest: User,
    *,
    by_host: bool = False,
) -> None:
    span = _date_span(booking)
    reason_suffix = f" Reason: {booking.cancellation_reason}" if booking.cancellation_reason else ""
    if by_host:
        create_notification(
            db,
            user_id=guest.id,
            type="host_cancelled",
            related_booking_id=booking.id,
            title="Reservation cancelled by host",
            message=(
                f"Your host cancelled the stay at {listing.title} ({span}). "
                f"Full refund of ₹{booking.total_price:,} issued.{reason_suffix}"
            ),
        )
        create_notification(
            db,
            user_id=listing.host_id,
            type="booking_cancelled",
            related_booking_id=booking.id,
            title="Reservation cancelled",
            message=f"You cancelled {guest.name}'s stay at {listing.title} ({span}). Dates are available again.{reason_suffix}",
        )
        return

    create_notification(
        db,
        user_id=guest.id,
        type="booking_cancelled",
        related_booking_id=booking.id,
        title="Booking cancelled",
        message=(
            f"Your booking at {listing.title} ({span}) was cancelled. "
            f"Refund of ₹{booking.total_price:,} issued.{reason_suffix}"
        ),
    )
    create_notification(
        db,
        user_id=listing.host_id,
        type="guest_cancellation",
        related_booking_id=booking.id,
        title="Guest cancellation",
        message=(
            f"{guest.name} cancelled their stay at {listing.title} ({span}). "
            f"Those dates are now available again.{reason_suffix}"
        ),
    )


def notify_booking_status_changed(db: Session, booking: Booking, listing: Listing, *, new_status: str) -> None:
    span = _date_span(booking)
    create_notification(
        db,
        user_id=booking.guest_id,
        type="booking_status_changed",
        related_booking_id=booking.id,
        title=f"Booking {new_status}",
        message=f"Your reservation at {listing.title} ({span}) is now {new_status}.",
    )


def notify_review_submitted(db: Session, booking: Booking, listing: Listing, guest: User, rating: int) -> None:
    create_notification(
        db,
        user_id=listing.host_id,
        type="review_submitted",
        related_booking_id=booking.id,
        title="New guest review",
        message=f"{guest.name} left a {rating}-star review for {listing.title}.",
    )
