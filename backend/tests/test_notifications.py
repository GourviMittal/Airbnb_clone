from datetime import timedelta
import sqlite3
import tempfile

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select

from app.database import SessionLocal, ensure_sqlite_schema
from app.main import app
from app.models import Booking, Listing, Notification, User
from app.services.clock import today
from app.services.notifications import notify_booking_confirmed, notify_review_submitted
from tests.conftest import GUEST, HOST, OTHER_GUEST, OTHER_HOST

LISTING_ID = 2  # owned by HOST (user 1)


def _book(client, headers, offset_days: int, nights: int = 3, confirm_payment: bool = True):
    check_in = today() + timedelta(days=offset_days)
    check_out = check_in + timedelta(days=nights)
    return client.post(
        "/api/bookings",
        headers=headers,
        json={
            "listing_id": LISTING_ID,
            "check_in": check_in.isoformat(),
            "check_out": check_out.isoformat(),
            "guests": 2,
            "confirm_payment": confirm_payment,
        },
    )


def test_notifications_created_on_booking_confirmation_and_pending(client):
    # Pending booking notifies guest (booking_pending) and host (reservation_attention).
    pending = _book(client, GUEST, 110, confirm_payment=False).json()
    guest_notifs = client.get("/api/notifications", headers=GUEST).json()
    host_notifs = client.get("/api/notifications", headers=HOST).json()

    assert any(n["type"] == "booking_pending" and n["related_booking_id"] == pending["id"] for n in guest_notifs)
    assert any(n["type"] == "reservation_attention" and n["related_booking_id"] == pending["id"] for n in host_notifs)

    # Confirming payment notifies guest (booking_confirmed) and host (new_booking).
    assert client.post(f"/api/bookings/{pending['id']}/confirm", headers=GUEST).status_code == 200
    guest_notifs = client.get("/api/notifications", headers=GUEST).json()
    host_notifs = client.get("/api/notifications", headers=HOST).json()

    assert any(n["type"] == "booking_confirmed" and n["related_booking_id"] == pending["id"] for n in guest_notifs)
    assert any(n["type"] == "new_booking" and n["related_booking_id"] == pending["id"] for n in host_notifs)


def test_notifications_created_on_guest_and_host_cancellations(client):
    b1 = _book(client, GUEST, 125).json()
    assert client.post(f"/api/bookings/{b1['id']}/cancel", headers=GUEST, json={"reason": "Plan changed"}).status_code == 200

    guest_notifs = client.get("/api/notifications", headers=GUEST).json()
    host_notifs = client.get("/api/notifications", headers=HOST).json()
    assert any(n["type"] == "booking_cancelled" and n["related_booking_id"] == b1["id"] for n in guest_notifs)
    assert any(n["type"] == "guest_cancellation" and n["related_booking_id"] == b1["id"] for n in host_notifs)

    # Host cancels an eligible reservation -> guest receives host_cancelled notification.
    b2 = _book(client, GUEST, 140).json()
    assert client.post(f"/api/host/reservations/{b2['id']}/cancel", headers=HOST, json={"reason": "Maintenance"}).status_code == 200
    guest_notifs = client.get("/api/notifications", headers=GUEST).json()
    assert any(n["type"] == "host_cancelled" and n["related_booking_id"] == b2["id"] for n in guest_notifs)


def test_notification_created_on_review_submission(client):
    trips = client.get("/api/bookings/me", headers=GUEST).json()
    reviewable = next(t for t in trips if t["can_review"])
    listing = client.get(f"/api/listings/{reviewable['listing']['id']}").json()
    listing_host_headers = {"X-User-Id": str(listing["host"]["id"])}

    res = client.post(
        "/api/reviews",
        headers=GUEST,
        json={
            "booking_id": reviewable["id"],
            "rating": 5,
            "cleanliness": 5,
            "accuracy": 5,
            "check_in": 5,
            "communication": 5,
            "location": 5,
            "value": 5,
            "comment": "Wonderful stay and very responsive host!",
        },
    )
    assert res.status_code == 201

    host_notifs = client.get("/api/notifications", headers=listing_host_headers).json()
    assert any(
        n["type"] == "review_submitted" and n["related_booking_id"] == reviewable["id"]
        for n in host_notifs
    )


def test_guest_and_host_notification_isolation(client):
    booking = _book(client, GUEST, 155).json()
    guest_notifs = client.get("/api/notifications", headers=GUEST).json()
    host_notifs = client.get("/api/notifications", headers=HOST).json()

    guest_ids = {n["id"] for n in guest_notifs}
    host_ids = {n["id"] for n in host_notifs}
    assert guest_ids and host_ids
    assert guest_ids.isdisjoint(host_ids)
    assert all(n["user_id"] == 7 for n in guest_notifs)
    assert all(n["user_id"] == 1 for n in host_notifs)

    # Unrelated users see zero notifications for this booking.
    assert client.get("/api/notifications", headers=OTHER_GUEST).json() == []
    assert client.get("/api/notifications", headers=OTHER_HOST).json() == []

    # Guest cannot read/mark/delete host notifications, and host cannot read/mark/delete guest notifications.
    host_notif_id = host_notifs[0]["id"]
    guest_notif_id = guest_notifs[0]["id"]

    assert client.patch(f"/api/notifications/{host_notif_id}/read", headers=GUEST).status_code == 403
    assert client.delete(f"/api/notifications/{host_notif_id}", headers=GUEST).status_code == 403
    assert client.patch(f"/api/notifications/{guest_notif_id}/read", headers=HOST).status_code == 403
    assert client.delete(f"/api/notifications/{guest_notif_id}", headers=HOST).status_code == 403

    # Unauthenticated access is rejected.
    assert client.get("/api/notifications").status_code == 401
    assert client.get("/api/notifications/unread-count").status_code == 401
    assert client.patch("/api/notifications/read-all").status_code == 401
    assert booking["id"] is not None


def test_unread_count_read_persistence_and_delete(client):
    b1 = _book(client, GUEST, 165).json()
    b2 = _book(client, GUEST, 175).json()

    assert client.get("/api/notifications/unread-count", headers=GUEST).json() == {"unread_count": 2}
    assert client.get("/api/notifications/unread-count", headers=HOST).json() == {"unread_count": 2}

    notifs = client.get("/api/notifications", headers=GUEST).json()
    first_id = notifs[0]["id"]

    marked = client.patch(f"/api/notifications/{first_id}/read", headers=GUEST)
    assert marked.status_code == 200
    assert marked.json()["is_read"] is True
    assert client.get("/api/notifications/unread-count", headers=GUEST).json() == {"unread_count": 1}

    unread_only = client.get("/api/notifications", params={"unread_only": True}, headers=GUEST).json()
    assert len(unread_only) == 1 and unread_only[0]["id"] != first_id

    # Persistence across fresh client / app instance.
    with TestClient(app) as fresh:
        assert fresh.get("/api/notifications/unread-count", headers=GUEST).json() == {"unread_count": 1}
        assert fresh.patch("/api/notifications/read-all", headers=GUEST).json() == {"unread_count": 0}
        assert fresh.get("/api/notifications/unread-count", headers=GUEST).json() == {"unread_count": 0}
        assert fresh.delete(f"/api/notifications/{first_id}", headers=GUEST).status_code == 204
        remaining = fresh.get("/api/notifications", headers=GUEST).json()
        assert len(remaining) == 1 and remaining[0]["related_booking_id"] in (b1["id"], b2["id"])


def test_duplicate_notification_events_are_prevented(client):
    booking = _book(client, GUEST, 185).json()

    with SessionLocal() as db:
        b = db.get(Booking, booking["id"])
        l = db.get(Listing, LISTING_ID)
        g = db.get(User, 7)
        assert b is not None and l is not None and g is not None

        # Re-emitting the exact same confirmation and review events must not insert duplicates.
        notify_booking_confirmed(db, b, l, g)
        notify_booking_confirmed(db, b, l, g)
        notify_review_submitted(db, b, l, g, 5)
        notify_review_submitted(db, b, l, g, 5)
        db.commit()

        guest_confirm_rows = db.scalars(
            select(Notification).where(
                Notification.user_id == g.id,
                Notification.type == "booking_confirmed",
                Notification.related_booking_id == b.id,
            )
        ).all()
        host_review_rows = db.scalars(
            select(Notification).where(
                Notification.user_id == l.host_id,
                Notification.type == "review_submitted",
                Notification.related_booking_id == b.id,
            )
        ).all()
        assert len(guest_confirm_rows) == 1
        assert len(host_review_rows) == 1


def test_legacy_notifications_schema_migrates_without_losing_rows():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        db_path = tmp.name

    raw = sqlite3.connect(db_path)
    raw.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name VARCHAR(100), email VARCHAR(255) UNIQUE)")
    raw.execute("CREATE TABLE bookings (id INTEGER PRIMARY KEY, listing_id INTEGER, guest_id INTEGER, check_in DATE, check_out DATE, guests INTEGER, status VARCHAR(20), nightly_price INTEGER, nights INTEGER, cleaning_fee INTEGER, service_fee INTEGER, taxes INTEGER, total_price INTEGER, created_at DATETIME DEFAULT CURRENT_TIMESTAMP, confirmed_at DATETIME, cancelled_at DATETIME, cancellation_reason VARCHAR(500))")
    raw.execute(
        """
        CREATE TABLE notifications (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            booking_id INTEGER REFERENCES bookings(id) ON DELETE CASCADE,
            kind VARCHAR(40) NOT NULL,
            title VARCHAR(160) NOT NULL,
            message TEXT NOT NULL,
            is_read BOOLEAN NOT NULL DEFAULT 0,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
        )
        """
    )
    raw.execute("INSERT INTO users (id, name, email) VALUES (1, 'Guest', 'guest@example.com')")
    raw.execute(
        "INSERT INTO bookings (id, listing_id, guest_id, check_in, check_out, guests, status, nightly_price, nights, cleaning_fee, service_fee, taxes, total_price) "
        "VALUES (10, 1, 1, '2027-04-01', '2027-04-03', 2, 'confirmed', 2000, 2, 0, 560, 480, 5040)"
    )
    raw.execute(
        "INSERT INTO notifications (id, user_id, booking_id, kind, title, message, is_read) "
        "VALUES (7, 1, 10, 'booking_confirmed', 'Confirmed', 'Your booking is confirmed', 0)"
    )
    raw.commit()
    raw.close()

    mig_engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    ensure_sqlite_schema(mig_engine)

    verify = sqlite3.connect(db_path)
    row = verify.execute(
        "SELECT id, user_id, title, message, type, related_booking_id, is_read FROM notifications WHERE id = 7"
    ).fetchone()
    assert row == (7, 1, "Confirmed", "Your booking is confirmed", "booking_confirmed", 10, 0)
    verify.close()
    mig_engine.dispose()
