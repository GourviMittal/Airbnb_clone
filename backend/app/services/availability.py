"""Date-range availability rules.

Bookings are half-open ranges [check_in, check_out): a guest checking out on the 10th
frees the night of the 10th, so back-to-back stays (out 10th / in 10th) are allowed.
Two ranges overlap iff  existing.check_in < new.check_out  AND  existing.check_out > new.check_in.
"""

from datetime import date

from sqlalchemy import and_, exists, select, union
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from ..models import Booking, ListingBlockedDate

MAX_NIGHTS = 90
BLOCKING_STATUSES = ("pending", "confirmed")


def overlaps(check_in: date, check_out: date) -> ColumnElement[bool]:
    """SQL condition: a pending or confirmed booking overlaps the requested window."""
    return and_(
        Booking.status.in_(BLOCKING_STATUSES),
        Booking.check_in < check_out,
        Booking.check_out > check_in,
    )


def manual_block_overlaps(start_date: date, end_date: date) -> ColumnElement[bool]:
    return and_(
        ListingBlockedDate.start_date < end_date,
        ListingBlockedDate.end_date > start_date,
    )


def has_booking_overlap(
    db: Session, listing_id: int, check_in: date, check_out: date, exclude_booking_id: int | None = None
) -> bool:
    condition = and_(Booking.listing_id == listing_id, overlaps(check_in, check_out))
    if exclude_booking_id is not None:
        condition = and_(condition, Booking.id != exclude_booking_id)
    return bool(db.scalar(select(exists().where(condition))))


def has_manual_block_overlap(db: Session, listing_id: int, start_date: date, end_date: date) -> bool:
    condition = and_(ListingBlockedDate.listing_id == listing_id, manual_block_overlaps(start_date, end_date))
    return bool(db.scalar(select(exists().where(condition))))


def is_available(
    db: Session, listing_id: int, check_in: date, check_out: date, exclude_booking_id: int | None = None
) -> bool:
    if has_booking_overlap(db, listing_id, check_in, check_out, exclude_booking_id=exclude_booking_id):
        return False
    return not has_manual_block_overlap(db, listing_id, check_in, check_out)


def unavailable_listing_ids(check_in: date, check_out: date):
    """Subquery of listing ids that are booked or host-blocked at some point in the window."""
    booked = select(Booking.listing_id).where(overlaps(check_in, check_out))
    blocked = select(ListingBlockedDate.listing_id).where(manual_block_overlaps(check_in, check_out))
    return union(booked, blocked)


def booked_ranges(db: Session, listing_id: int, from_date: date) -> list[tuple[date, date]]:
    booking_rows = db.execute(
        select(Booking.check_in, Booking.check_out)
        .where(
            Booking.listing_id == listing_id,
            Booking.status.in_(BLOCKING_STATUSES),
            Booking.check_out > from_date,
        )
    ).all()
    manual_rows = db.execute(
        select(ListingBlockedDate.start_date, ListingBlockedDate.end_date)
        .where(
            ListingBlockedDate.listing_id == listing_id,
            ListingBlockedDate.end_date > from_date,
        )
    ).all()
    combined = [(r.check_in, r.check_out) for r in booking_rows] + [
        (r.start_date, r.end_date) for r in manual_rows
    ]
    combined.sort(key=lambda pair: (pair[0], pair[1]))
    return combined


def validate_stay_dates(check_in: date, check_out: date, today: date) -> str | None:
    """Return a human-readable error, or None if the window itself is valid."""
    if check_in < today:
        return "Check-in date can't be in the past."
    if check_out <= check_in:
        return "Check-out must be after check-in."
    if (check_out - check_in).days > MAX_NIGHTS:
        return f"Stays are limited to {MAX_NIGHTS} nights."
    return None
