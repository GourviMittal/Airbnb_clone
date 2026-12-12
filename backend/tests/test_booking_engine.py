from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
import sqlite3
import tempfile
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import OperationalError

from app.database import Base, SessionLocal, engine, ensure_sqlite_schema
from app.main import app
from app.models import Booking
from app.seed import seed, seed_if_empty
from app.services.clock import today
from app.services.pricing import quote_stay
from tests.conftest import GUEST, HOST, OTHER_GUEST

LISTING_ID = 2  # owned by HOST (user 1)


def _window(offset_days: int, nights: int):
    check_in = today() + timedelta(days=offset_days)
    return check_in, check_in + timedelta(days=nights)


def _post_booking(client, headers, check_in, check_out, guests=2, listing_id=LISTING_ID, **extra):
    return client.post(
        "/api/bookings",
        headers=headers,
        json={
            "listing_id": listing_id,
            "check_in": check_in.isoformat(),
            "check_out": check_out.isoformat(),
            "guests": guests,
            **extra,
        },
    )


def test_normal_booking_and_two_step_mock_checkout_lifecycle(client):
    check_in, check_out = _window(110, 3)
    quote = client.get(
        f"/api/listings/{LISTING_ID}/quote",
        params={"check_in": check_in.isoformat(), "check_out": check_out.isoformat(), "guests": 2},
    ).json()
    assert quote["available"] is True

    # Step 1: Create pending booking (mock checkout initiation)
    pending_res = _post_booking(client, GUEST, check_in, check_out, confirm_payment=False)
    assert pending_res.status_code == 201
    pending = pending_res.json()
    assert pending["status"] == "pending"
    assert pending["trip_status"] == "pending"
    assert pending["can_confirm"] is True
    assert pending["can_cancel"] is True
    assert pending["can_review"] is False
    assert pending["total_price"] == quote["total"]

    # Pending reservation temporarily holds the dates from overlapping bookings.
    overlap = _post_booking(client, OTHER_GUEST, check_in + timedelta(days=1), check_out + timedelta(days=1))
    assert overlap.status_code == 409

    # Another user cannot confirm the pending booking.
    assert client.post(f"/api/bookings/{pending['id']}/confirm", headers=OTHER_GUEST).status_code == 403

    # Step 2: Confirm mock payment -> transitions pending -> confirmed
    confirmed_res = client.post(
        f"/api/bookings/{pending['id']}/confirm",
        headers=GUEST,
        json={"payment_method": "mock_card", "card_last4": "4242"},
    )
    assert confirmed_res.status_code == 200
    confirmed = confirmed_res.json()
    assert confirmed["status"] == "confirmed"
    assert confirmed["trip_status"] == "upcoming"
    assert confirmed["confirmed_at"] is not None
    assert confirmed["can_confirm"] is False

    # Re-confirming an already confirmed booking returns 409.
    assert client.post(f"/api/bookings/{pending['id']}/confirm", headers=GUEST).status_code == 409

    # Persisted in My Trips.
    trips = client.get("/api/bookings/me", headers=GUEST).json()
    assert any(t["id"] == confirmed["id"] and t["status"] == "confirmed" for t in trips)


def test_overlap_and_adjacent_checkout_checkin_boundaries(client):
    # Reservation A: day +120 to +123 (analogous to 15th to 18th)
    a_in, a_out = _window(120, 3)
    assert _post_booking(client, GUEST, a_in, a_out).status_code == 201

    # Reservation B: day +122 to +125 (17th to 20th) -> must be rejected
    b_in = a_in + timedelta(days=2)
    b_out = b_in + timedelta(days=3)
    assert _post_booking(client, OTHER_GUEST, b_in, b_out).status_code == 409

    # Reservation C: day +123 to +126 (18th to 21st) -> adjacent checkout/check-in allowed
    c_in = a_out
    c_out = c_in + timedelta(days=3)
    res_c = _post_booking(client, OTHER_GUEST, c_in, c_out)
    assert res_c.status_code == 201


def test_cancellation_releases_dates_records_history_and_notifies_both_parties(client):
    check_in, check_out = _window(135, 3)
    booking = _post_booking(client, GUEST, check_in, check_out).json()

    # Ownership check before cancelling.
    assert client.post(f"/api/bookings/{booking['id']}/cancel", headers=OTHER_GUEST).status_code == 403
    assert client.post(f"/api/bookings/{booking['id']}/cancel", headers=HOST).status_code == 403

    cancel_res = client.post(
        f"/api/bookings/{booking['id']}/cancel",
        headers=GUEST,
        json={"reason": "Flight rescheduled"},
    )
    assert cancel_res.status_code == 200
    cancelled = cancel_res.json()
    assert cancelled["status"] == "cancelled"
    assert cancelled["trip_status"] == "cancelled"
    assert cancelled["cancelled_at"] is not None
    assert cancelled["cancellation_reason"] == "Flight rescheduled"
    assert cancelled["can_cancel"] is False

    # Cannot confirm a cancelled booking.
    assert client.post(f"/api/bookings/{booking['id']}/confirm", headers=GUEST).status_code == 400

    # Dates are restored for other guests.
    assert _post_booking(client, OTHER_GUEST, check_in, check_out).status_code == 201

    # Cancellation history is preserved.
    history = client.get("/api/bookings/cancellations", headers=GUEST).json()
    assert any(h["id"] == booking["id"] and h["cancellation_reason"] == "Flight rescheduled" for h in history)
    filtered = client.get("/api/bookings/me", params={"status": "cancelled"}, headers=GUEST).json()
    assert any(h["id"] == booking["id"] for h in filtered)

    # Both guest and host received cancellation notifications, isolated by user.
    guest_notifs = client.get("/api/notifications", headers=GUEST).json()
    host_notifs = client.get("/api/notifications", headers=HOST).json()
    assert any(n["type"] == "booking_cancelled" and n["related_booking_id"] == booking["id"] for n in guest_notifs)
    assert any(n["type"] == "guest_cancellation" and n["related_booking_id"] == booking["id"] for n in host_notifs)

    guest_notif_id = guest_notifs[0]["id"]
    assert client.patch(f"/api/notifications/{guest_notif_id}/read", headers=OTHER_GUEST).status_code == 403
    assert client.patch(f"/api/notifications/{guest_notif_id}/read", headers=GUEST).json()["is_read"] is True


def test_invalid_checkout_dates_and_guest_capacity(client):
    check_in, _ = _window(150, 2)
    assert _post_booking(client, GUEST, check_in, check_in).status_code == 422
    assert _post_booking(client, GUEST, check_in, check_in - timedelta(days=1)).status_code == 422
    assert _post_booking(client, GUEST, today() - timedelta(days=1), today() + timedelta(days=1)).status_code == 422

    listing = client.get(f"/api/listings/{LISTING_ID}").json()
    assert _post_booking(client, GUEST, check_in, check_in + timedelta(days=2), guests=listing["max_guests"] + 1).status_code == 422
    assert _post_booking(client, GUEST, check_in, check_in + timedelta(days=2), guests=0).status_code == 422


def test_decimal_pricing_tampering_rejected_and_snapshot_preserved(client):
    # Decimal-safe calculation matches expected exact rounding.
    q = quote_stay(nightly_price=1255, cleaning_fee=350, check_in=date(2027, 1, 10), check_out=date(2027, 1, 13))
    assert q.nights == 3
    assert q.subtotal == 3765
    # Decimal("3765") * Decimal("0.14") = 527.10 -> 527
    assert q.service_fee == 527
    # (3765 + 350) * 0.12 = 493.80 -> 494
    assert q.taxes == 494
    assert q.total == 3765 + 350 + 527 + 494

    check_in, check_out = _window(160, 3)
    # Tampered price fields from frontend must be rejected.
    tampered = _post_booking(client, GUEST, check_in, check_out, total_price=1)
    assert tampered.status_code == 422
    tampered_nightly = _post_booking(client, GUEST, check_in, check_out, nightly_price=1)
    assert tampered_nightly.status_code == 422

    # Valid booking stores server-side snapshot unaffected by future listing price updates.
    created = _post_booking(client, GUEST, check_in, check_out)
    assert created.status_code == 201
    booked = created.json()

    listing = client.get(f"/api/listings/{LISTING_ID}").json()
    update_payload = {
        "title": listing["title"],
        "description": listing["description"],
        "property_type": listing["property_type"],
        "category_id": listing["category"]["id"] if listing["category"] else None,
        "city": listing["city"],
        "state": listing["state"],
        "country": listing["country"],
        "latitude": listing["latitude"],
        "longitude": listing["longitude"],
        "price_per_night": listing["price_per_night"] + 5000,
        "cleaning_fee": listing["cleaning_fee"] + 1000,
        "max_guests": listing["max_guests"],
        "bedrooms": listing["bedrooms"],
        "beds": listing["beds"],
        "bathrooms": listing["bathrooms"],
        "amenity_ids": [a["id"] for a in listing["amenities"]],
        "photo_urls": [p["url"] for p in listing["photos"]],
    }
    assert client.put(f"/api/listings/{LISTING_ID}", headers=HOST, json=update_payload).status_code == 200

    reloaded = client.get(f"/api/bookings/{booked['id']}", headers=GUEST).json()
    assert reloaded["nightly_price"] == booked["nightly_price"]
    assert reloaded["total_price"] == booked["total_price"]


def test_simultaneous_booking_attempts_allow_only_one(client):
    check_in, check_out = _window(175, 3)

    def attempt(headers):
        return _post_booking(client, headers, check_in, check_out).status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(attempt, GUEST if i % 2 == 0 else OTHER_GUEST) for i in range(6)]
        statuses = [f.result() for f in futures]

    assert statuses.count(201) == 1
    assert statuses.count(409) == 5

    with SessionLocal() as db:
        count = len(
            db.scalars(
                select(Booking).where(
                    Booking.listing_id == LISTING_ID,
                    Booking.check_in == check_in,
                    Booking.check_out == check_out,
                    Booking.status == "confirmed",
                )
            ).all()
        )
        assert count == 1


def test_sqlite_lock_error_returns_409(client):
    check_in, check_out = _window(190, 2)
    with patch(
        "app.routers.bookings.immediate_write_session",
        side_effect=OperationalError("BEGIN IMMEDIATE", {}, Exception("database is locked")),
    ):
        res = _post_booking(client, GUEST, check_in, check_out)
    assert res.status_code == 409


def test_booking_persists_across_app_restart(client):
    check_in, check_out = _window(205, 4)
    created = _post_booking(client, GUEST, check_in, check_out).json()

    # Simulate restart: run schema/seed bootstrap again and open a fresh TestClient.
    assert seed_if_empty() is False
    with TestClient(app) as fresh_client:
        fetched = fresh_client.get(f"/api/bookings/{created['id']}", headers=GUEST)
        assert fetched.status_code == 200
        assert fetched.json()["total_price"] == created["total_price"]
        assert fetched.json()["status"] == "confirmed"


def test_non_destructive_migration_preserves_existing_bookings():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        db_path = tmp.name

    # Create a legacy bookings table matching Phase 1 schema and insert a row.
    raw = sqlite3.connect(db_path)
    raw.execute(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY, name VARCHAR(100), email VARCHAR(255) UNIQUE,
            avatar_url VARCHAR(500), bio TEXT, location VARCHAR(120),
            is_host BOOLEAN, created_at DATETIME
        )
        """
    )
    raw.execute(
        """
        CREATE TABLE listings (
            id INTEGER PRIMARY KEY, host_id INTEGER REFERENCES users(id), category_id INTEGER,
            title VARCHAR(120), description TEXT, property_type VARCHAR(30),
            city VARCHAR(80), state VARCHAR(80), country VARCHAR(80),
            latitude FLOAT, longitude FLOAT, price_per_night INTEGER, cleaning_fee INTEGER,
            max_guests INTEGER, bedrooms INTEGER, beds INTEGER, bathrooms INTEGER,
            created_at DATETIME, updated_at DATETIME, deleted_at DATETIME
        )
        """
    )
    raw.execute(
        """
        CREATE TABLE bookings (
            id INTEGER PRIMARY KEY,
            listing_id INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
            guest_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            check_in DATE NOT NULL, check_out DATE NOT NULL, guests INTEGER NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'confirmed',
            nightly_price INTEGER NOT NULL, nights INTEGER NOT NULL,
            cleaning_fee INTEGER NOT NULL, service_fee INTEGER NOT NULL,
            taxes INTEGER NOT NULL, total_price INTEGER NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
            CONSTRAINT ck_booking_dates_order CHECK (check_out > check_in),
            CONSTRAINT ck_booking_guests_positive CHECK (guests >= 1),
            CONSTRAINT ck_booking_status CHECK (status IN ('confirmed', 'cancelled'))
        )
        """
    )
    raw.execute("INSERT INTO users (id, name, email, is_host) VALUES (1, 'Host', 'h@example.com', 1)")
    raw.execute("INSERT INTO users (id, name, email, is_host) VALUES (2, 'Guest', 'g@example.com', 0)")
    raw.execute(
        "INSERT INTO listings (id, host_id, title, description, property_type, city, state, country, latitude, longitude, price_per_night, cleaning_fee, max_guests, bedrooms, beds, bathrooms) "
        "VALUES (1, 1, 'Legacy Villa', 'Description text here...', 'villa', 'Goa', 'Goa', 'India', 15.5, 73.8, 5000, 500, 4, 2, 2, 2)"
    )
    raw.execute(
        "INSERT INTO bookings (id, listing_id, guest_id, check_in, check_out, guests, status, nightly_price, nights, cleaning_fee, service_fee, taxes, total_price) "
        "VALUES (42, 1, 2, '2027-02-01', '2027-02-04', 2, 'confirmed', 5000, 3, 500, 2100, 1860, 19460)"
    )
    raw.commit()
    raw.close()

    mig_engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    ensure_sqlite_schema(mig_engine)

    check = sqlite3.connect(db_path)
    row = check.execute("SELECT id, status, total_price, confirmed_at FROM bookings WHERE id = 42").fetchone()
    assert row is not None and row[0] == 42 and row[1] == "confirmed" and row[2] == 19460
    # Verify pending status is now accepted by the migrated CHECK constraint.
    check.execute(
        "INSERT INTO bookings (id, listing_id, guest_id, check_in, check_out, guests, status, nightly_price, nights, cleaning_fee, service_fee, taxes, total_price) "
        "VALUES (43, 1, 2, '2027-03-01', '2027-03-03', 2, 'pending', 5000, 2, 500, 1400, 1260, 13160)"
    )
    check.commit()
    check.close()
    mig_engine.dispose()
