from datetime import date, timedelta
import sqlite3
import tempfile

from sqlalchemy import create_engine

from app.database import ensure_sqlite_schema
from app.services.clock import today
from tests.conftest import GUEST, HOST, OTHER_GUEST, OTHER_HOST

HOST_LISTING_ID = 2  # owned by HOST (user 1)

NEW_LISTING = {
    "title": "Modern Loft in Indiranagar",
    "description": "Sunlit two-bedroom loft with workspace, fast wifi, and private balcony.",
    "property_type": "apartment",
    "category_id": 9,
    "city": "Bengaluru",
    "state": "Karnataka",
    "country": "India",
    "latitude": 12.97,
    "longitude": 77.64,
    "price_per_night": 5000,
    "cleaning_fee": 500,
    "max_guests": 4,
    "bedrooms": 2,
    "beds": 2,
    "bathrooms": 2,
    "amenity_ids": [1, 2],
    "photo_urls": ["https://example.com/loft1.jpg", "https://example.com/loft2.jpg"],
}


def _book(client, headers, listing_id, check_in, check_out, guests=2, confirm_payment=True):
    return client.post(
        "/api/bookings",
        headers=headers,
        json={
            "listing_id": listing_id,
            "check_in": check_in.isoformat(),
            "check_out": check_out.isoformat(),
            "guests": guests,
            "confirm_payment": confirm_payment,
        },
    )


def test_host_property_crud_and_active_inactive_toggle(client):
    # Create listing as OTHER_GUEST (promotes to host)
    created = client.post("/api/listings", headers=OTHER_GUEST, json=NEW_LISTING)
    assert created.status_code == 201
    lid = created.json()["id"]
    assert created.json()["is_active"] is True

    # Edit price, amenities, capacity, location, description
    updated = client.put(
        f"/api/listings/{lid}",
        headers=OTHER_GUEST,
        json={
            **NEW_LISTING,
            "price_per_night": 6500,
            "max_guests": 5,
            "city": "Mysuru",
            "description": "Updated sunlit loft with quiet garden views and dedicated workspace.",
            "amenity_ids": [1, 2, 3],
        },
    )
    assert updated.status_code == 200
    assert updated.json()["price_per_night"] == 6500
    assert updated.json()["city"] == "Mysuru"
    assert updated.json()["max_guests"] == 5

    # Pause listing (mark inactive) -> hidden from public search & guest detail/booking, visible to owner
    paused = client.patch(f"/api/host/listings/{lid}/status", headers=OTHER_GUEST, json={"is_active": False})
    assert paused.status_code == 200
    assert paused.json()["is_active"] is False

    search_ids = {l["id"] for l in client.get("/api/listings", params={"location": "Mysuru", "page_size": 50}).json()["items"]}
    assert lid not in search_ids
    assert client.get(f"/api/listings/{lid}").status_code == 404
    assert client.get(f"/api/listings/{lid}", headers=GUEST).status_code == 404
    assert client.get(f"/api/listings/{lid}", headers=OTHER_GUEST).status_code == 200

    check_in = today() + timedelta(days=20)
    assert _book(client, GUEST, lid, check_in, check_in + timedelta(days=2)).status_code == 400

    # Reactivate listing -> visible & bookable again
    reactivated = client.patch(f"/api/host/listings/{lid}/status", headers=OTHER_GUEST, json={"is_active": True})
    assert reactivated.status_code == 200
    assert reactivated.json()["is_active"] is True
    search_ids_after = {l["id"] for l in client.get("/api/listings", params={"location": "Mysuru", "page_size": 50}).json()["items"]}
    assert lid in search_ids_after


def test_host_ownership_restrictions_across_all_endpoints(client):
    start = today() + timedelta(days=120)
    end = start + timedelta(days=3)
    booking = _book(client, GUEST, HOST_LISTING_ID, start, end).json()

    # Guest (is_host=False) cannot access any host endpoint
    assert client.get("/api/host/dashboard", headers=GUEST).status_code == 403
    assert client.get("/api/host/listings", headers=GUEST).status_code == 403
    assert client.patch(f"/api/host/listings/{HOST_LISTING_ID}/status", headers=GUEST, json={"is_active": False}).status_code == 403
    assert client.get("/api/host/reservations", headers=GUEST).status_code == 403
    assert client.get(f"/api/host/listings/{HOST_LISTING_ID}/calendar", headers=GUEST).status_code == 403
    assert (
        client.post(
            f"/api/host/listings/{HOST_LISTING_ID}/blocked-dates",
            headers=GUEST,
            json={"start_date": (start + timedelta(days=10)).isoformat(), "end_date": (start + timedelta(days=12)).isoformat()},
        ).status_code
        == 403
    )

    # Another host cannot manage HOST's listing, calendar, or reservations
    assert client.patch(f"/api/host/listings/{HOST_LISTING_ID}/status", headers=OTHER_HOST, json={"is_active": False}).status_code == 403
    assert client.get("/api/host/reservations", params={"listing_id": HOST_LISTING_ID}, headers=OTHER_HOST).status_code == 403
    assert client.get(f"/api/host/listings/{HOST_LISTING_ID}/calendar", headers=OTHER_HOST).status_code == 403
    assert (
        client.post(
            f"/api/host/listings/{HOST_LISTING_ID}/blocked-dates",
            headers=OTHER_HOST,
            json={"start_date": (start + timedelta(days=10)).isoformat(), "end_date": (start + timedelta(days=12)).isoformat()},
        ).status_code
        == 403
    )
    assert client.post(f"/api/host/reservations/{booking['id']}/cancel", headers=OTHER_HOST).status_code == 403


def test_host_dashboard_calculations_from_sqlite(client):
    # Onboard OTHER_GUEST with 2 listings (1 active, 1 paused) so metrics are deterministic.
    l1 = client.post("/api/listings", headers=OTHER_GUEST, json=NEW_LISTING).json()["id"]
    l2 = client.post("/api/listings", headers=OTHER_GUEST, json={**NEW_LISTING, "title": "Second Loft"}).json()["id"]
    assert client.patch(f"/api/host/listings/{l2}/status", headers=OTHER_GUEST, json={"is_active": False}).status_code == 200

    now = today()
    # Booking 1: starts in 2 days for 6 nights (inside next 30d window; check if same month as now)
    b1_in = now + timedelta(days=2)
    b1_out = b1_in + timedelta(days=6)
    b1 = _book(client, GUEST, l1, b1_in, b1_out).json()

    # Booking 2: starts in 40 days for 3 nights (outside 30d occupancy window, still upcoming)
    b2_in = now + timedelta(days=40)
    b2_out = b2_in + timedelta(days=3)
    b2 = _book(client, GUEST, l1, b2_in, b2_out).json()

    # Booking 3: booked and then cancelled (must count as cancelled and NOT in revenue/occupancy)
    b3_in = now + timedelta(days=12)
    b3_out = b3_in + timedelta(days=3)
    b3 = _book(client, GUEST, l1, b3_in, b3_out).json()
    assert client.post(f"/api/bookings/{b3['id']}/cancel", headers=GUEST).status_code == 200

    dash = client.get("/api/host/dashboard", headers=OTHER_GUEST).json()
    assert dash["total_active_listings"] == 1
    assert dash["total_listings"] == 2
    assert dash["total_reservations"] == 3
    assert dash["upcoming_check_ins"] == 2
    assert dash["upcoming_check_outs"] == 2
    assert dash["completed_stays"] == 0
    assert dash["cancelled_reservations"] == 1
    assert dash["total_confirmed_revenue"] == b1["total_price"] + b2["total_price"]

    expected_monthly = (b1["total_price"] if b1_in.year == now.year and b1_in.month == now.month else 0) + (
        b2["total_price"] if b2_in.year == now.year and b2_in.month == now.month else 0
    )
    assert dash["monthly_earnings"] == expected_monthly

    # 6 nights booked out of 1 active listing * 30 days = 20.0%
    assert dash["occupancy_percentage"] == 20.0

    # Reservation filter endpoints match
    assert len(client.get("/api/host/reservations", params={"status": "upcoming"}, headers=OTHER_GUEST).json()) == 2
    assert len(client.get("/api/host/reservations", params={"status": "cancelled"}, headers=OTHER_GUEST).json()) == 1
    assert len(client.get("/api/host/reservations", params={"listing_id": l1}, headers=OTHER_GUEST).json()) == 3
    assert len(client.get("/api/host/reservations", params={"listing_id": l2}, headers=OTHER_GUEST).json()) == 0


def test_host_calendar_block_unblock_and_confirmed_reservation_protection(client):
    l1 = client.post("/api/listings", headers=OTHER_GUEST, json=NEW_LISTING).json()["id"]
    now = today()

    # Guest books day +10..+14
    res_in = now + timedelta(days=10)
    res_out = res_in + timedelta(days=4)
    booking = _book(client, GUEST, l1, res_in, res_out).json()

    # Host tries to block overlapping dates (+12..+16) -> 409 Conflict!
    overlap_block = client.post(
        f"/api/host/listings/{l1}/blocked-dates",
        headers=OTHER_GUEST,
        json={"start_date": (res_in + timedelta(days=2)).isoformat(), "end_date": (res_out + timedelta(days=2)).isoformat()},
    )
    assert overlap_block.status_code == 409

    # Host blocks open dates (+20..+23) -> 201 Created
    b_start = now + timedelta(days=20)
    b_end = b_start + timedelta(days=3)
    blocked = client.post(
        f"/api/host/listings/{l1}/blocked-dates",
        headers=OTHER_GUEST,
        json={"start_date": b_start.isoformat(), "end_date": b_end.isoformat(), "reason": "Painting"},
    )
    assert blocked.status_code == 201
    block_id = blocked.json()["id"]

    # Calendar includes both guest reservation and manual block
    cal = client.get(f"/api/host/listings/{l1}/calendar", headers=OTHER_GUEST).json()
    assert any(r["id"] == booking["id"] for r in cal["reservations"])
    assert any(b["id"] == block_id and b["reason"] == "Painting" for b in cal["blocked_dates"])

    # Guest quote & booking for host-blocked dates are rejected
    q = client.get(
        f"/api/listings/{l1}/quote",
        params={"check_in": b_start.isoformat(), "check_out": b_end.isoformat()},
    ).json()
    assert q["available"] is False
    assert _book(client, GUEST, l1, b_start, b_end).status_code == 409

    # Search with those dates excludes the blocked listing
    search_ids = {
        l["id"]
        for l in client.get(
            "/api/listings",
            params={"check_in": b_start.isoformat(), "check_out": b_end.isoformat(), "page_size": 50},
        ).json()["items"]
    }
    assert l1 not in search_ids

    # Unblocking restores availability for guests
    assert client.delete(f"/api/host/listings/{l1}/blocked-dates/{block_id}", headers=OTHER_GUEST).status_code == 204
    assert _book(client, GUEST, l1, b_start, b_end).status_code == 201


def test_legacy_listings_schema_migrates_is_active_safely():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        db_path = tmp.name

    raw = sqlite3.connect(db_path)
    raw.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name VARCHAR(100), email VARCHAR(255) UNIQUE)")
    raw.execute(
        """
        CREATE TABLE listings (
            id INTEGER PRIMARY KEY,
            host_id INTEGER NOT NULL REFERENCES users(id),
            category_id INTEGER,
            title VARCHAR(120) NOT NULL,
            description TEXT NOT NULL,
            property_type VARCHAR(30) NOT NULL,
            city VARCHAR(80) NOT NULL,
            state VARCHAR(80) NOT NULL,
            country VARCHAR(80) NOT NULL DEFAULT 'India',
            latitude FLOAT NOT NULL,
            longitude FLOAT NOT NULL,
            price_per_night INTEGER NOT NULL,
            cleaning_fee INTEGER NOT NULL DEFAULT 0,
            max_guests INTEGER NOT NULL,
            bedrooms INTEGER NOT NULL DEFAULT 1,
            beds INTEGER NOT NULL DEFAULT 1,
            bathrooms INTEGER NOT NULL DEFAULT 1,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
            deleted_at DATETIME
        )
        """
    )
    raw.execute("INSERT INTO users (id, name, email) VALUES (1, 'Host', 'host@example.com')")
    raw.execute(
        "INSERT INTO listings (id, host_id, title, description, property_type, city, state, latitude, longitude, price_per_night, max_guests) "
        "VALUES (5, 1, 'Old Listing', 'Description text...', 'villa', 'Goa', 'Goa', 15.5, 73.8, 4000, 4)"
    )
    raw.commit()
    raw.close()

    mig_engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    ensure_sqlite_schema(mig_engine)

    check = sqlite3.connect(db_path)
    row = check.execute("SELECT id, title, is_active FROM listings WHERE id = 5").fetchone()
    assert row == (5, "Old Listing", 1)
    check.close()
    mig_engine.dispose()
