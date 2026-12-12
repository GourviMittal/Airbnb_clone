from datetime import timedelta

import pytest

from app.services.clock import today
from tests.conftest import GUEST, HOST, OTHER_GUEST, OTHER_HOST

HOST_LISTING_ID = 2  # owned by HOST (user 1)
OTHER_HOST_LISTING_ID = 10  # owned by OTHER_HOST (user 2)

VALID_LISTING = {
    "title": "Cozy cottage in Coorg",
    "description": "Surrounded by coffee estates with a quiet veranda and fast wifi.",
    "property_type": "cottage",
    "category_id": 4,
    "city": "Coorg",
    "state": "Karnataka",
    "country": "India",
    "latitude": 12.42,
    "longitude": 75.73,
    "price_per_night": 5500,
    "cleaning_fee": 600,
    "max_guests": 4,
    "bedrooms": 2,
    "beds": 2,
    "bathrooms": 2,
    "amenity_ids": [1, 2],
    "photo_urls": ["https://example.com/photo1.jpg", "/uploads/abc123.webp"],
}


def _future_window(nights: int = 3, offset_days: int = 120):
    start = today() + timedelta(days=offset_days)
    return start, start + timedelta(days=nights)


def _create_booking(client, headers, listing_id=HOST_LISTING_ID, offset_days=120, nights=3, guests=2):
    check_in, check_out = _future_window(nights=nights, offset_days=offset_days)
    return client.post(
        "/api/bookings",
        headers=headers,
        json={
            "listing_id": listing_id,
            "check_in": check_in.isoformat(),
            "check_out": check_out.isoformat(),
            "guests": guests,
        },
    )


# ---------- 1. Authentication & Invalid User IDs ----------


@pytest.mark.parametrize(
    "method,path,kwargs",
    [
        ("GET", "/api/users/me", {}),
        ("GET", "/api/bookings/me", {}),
        ("GET", "/api/bookings/1", {}),
        ("POST", "/api/bookings/1/cancel", {}),
        ("GET", "/api/host/listings", {}),
        ("GET", "/api/host/reservations", {}),
        ("GET", "/api/wishlist", {}),
        ("GET", "/api/wishlist/ids", {}),
        ("PUT", "/api/wishlist/1", {}),
        ("DELETE", "/api/wishlist/1", {}),
        ("POST", "/api/listings", {"json": VALID_LISTING}),
        ("PUT", f"/api/listings/{HOST_LISTING_ID}", {"json": VALID_LISTING}),
        ("DELETE", f"/api/listings/{HOST_LISTING_ID}", {}),
    ],
)
def test_missing_auth_returns_401(client, method, path, kwargs):
    res = client.request(method, path, **kwargs)
    assert res.status_code == 401
    assert isinstance(res.json()["detail"], str)


@pytest.mark.parametrize("bad_id", ["999999", "0", "-5", "", "   ", "not-a-number"])
def test_invalid_user_ids_return_401(client, bad_id):
    headers = {"X-User-Id": bad_id}
    for path in ("/api/users/me", "/api/bookings/me", "/api/host/listings", "/api/wishlist"):
        res = client.get(path, headers=headers)
        assert res.status_code == 401
        assert isinstance(res.json()["detail"], str)


# ---------- 2. Role & Ownership Authorization ----------


def test_guest_cannot_access_host_endpoints(client):
    assert client.get("/api/host/listings", headers=GUEST).status_code == 403
    assert client.get("/api/host/reservations", headers=GUEST).status_code == 403
    assert client.put(f"/api/listings/{HOST_LISTING_ID}", headers=GUEST, json=VALID_LISTING).status_code == 403
    assert client.delete(f"/api/listings/{HOST_LISTING_ID}", headers=GUEST).status_code == 403


def test_host_cannot_modify_or_delete_another_hosts_listing(client):
    before = client.get(f"/api/listings/{HOST_LISTING_ID}").json()

    put_res = client.put(
        f"/api/listings/{HOST_LISTING_ID}",
        headers=OTHER_HOST,
        json={**VALID_LISTING, "title": "Hijacked listing title"},
    )
    assert put_res.status_code == 403

    del_res = client.delete(f"/api/listings/{HOST_LISTING_ID}", headers=OTHER_HOST)
    assert del_res.status_code == 403

    after = client.get(f"/api/listings/{HOST_LISTING_ID}").json()
    assert after["title"] == before["title"]


def test_host_missing_listing_returns_404(client):
    assert client.put("/api/listings/999999", headers=HOST, json=VALID_LISTING).status_code == 404
    assert client.delete("/api/listings/999999", headers=HOST).status_code == 404


def test_host_dashboard_only_exposes_owned_resources(client):
    host_listings = client.get("/api/host/listings", headers=HOST).json()
    other_listings = client.get("/api/host/listings", headers=OTHER_HOST).json()
    host_ids = {item["listing"]["id"] for item in host_listings}
    other_ids = {item["listing"]["id"] for item in other_listings}
    assert host_ids and other_ids
    assert host_ids.isdisjoint(other_ids)
    assert HOST_LISTING_ID in host_ids
    assert HOST_LISTING_ID not in other_ids

    reservations = client.get("/api/host/reservations", headers=HOST).json()
    assert all(r["listing"]["id"] in host_ids for r in reservations)


# ---------- 3. Booking Privacy & Cancellation ----------


def test_booking_privacy_and_cancel_authorization(client):
    created = _create_booking(client, GUEST, listing_id=HOST_LISTING_ID, offset_days=130)
    assert created.status_code == 201
    booking = created.json()
    booking_id = booking["id"]

    # Booking owner and listing host can view; unrelated guest or unrelated host cannot.
    assert client.get(f"/api/bookings/{booking_id}", headers=GUEST).status_code == 200
    assert client.get(f"/api/bookings/{booking_id}", headers=HOST).status_code == 200
    assert client.get(f"/api/bookings/{booking_id}", headers=OTHER_GUEST).status_code == 403
    assert client.get(f"/api/bookings/{booking_id}", headers=OTHER_HOST).status_code == 403
    assert client.get("/api/bookings/999999", headers=GUEST).status_code == 404

    # Another guest cannot cancel this booking.
    cancel_other = client.post(f"/api/bookings/{booking_id}/cancel", headers=OTHER_GUEST)
    assert cancel_other.status_code == 403
    assert client.get(f"/api/bookings/{booking_id}", headers=GUEST).json()["status"] == "confirmed"

    # Non-existent booking cancellation returns 404.
    assert client.post("/api/bookings/999999/cancel", headers=GUEST).status_code == 404

    # Guest cancels own booking: status becomes cancelled, history is preserved, double cancel fails.
    cancel_own = client.post(f"/api/bookings/{booking_id}/cancel", headers=GUEST)
    assert cancel_own.status_code == 200
    assert cancel_own.json()["status"] == "cancelled"
    assert cancel_own.json()["trip_status"] == "cancelled"

    my_trip_ids = {t["id"]: t["status"] for t in client.get("/api/bookings/me", headers=GUEST).json()}
    assert my_trip_ids[booking_id] == "cancelled"
    assert booking_id not in {t["id"] for t in client.get("/api/bookings/me", headers=OTHER_GUEST).json()}

    assert client.post(f"/api/bookings/{booking_id}/cancel", headers=GUEST).status_code == 400


def test_guest_cannot_cancel_completed_booking(client):
    trips = client.get("/api/bookings/me", headers=GUEST).json()
    completed = next(t for t in trips if t["trip_status"] == "completed")
    assert client.post(f"/api/bookings/{completed['id']}/cancel", headers=GUEST).status_code == 400


# ---------- 4. Input Validation ----------


@pytest.mark.parametrize("bad_price", [0, -100, 1_000_001, True])
def test_invalid_listing_prices(client, bad_price):
    res = client.post("/api/listings", headers=HOST, json={**VALID_LISTING, "price_per_night": bad_price})
    assert res.status_code == 422


@pytest.mark.parametrize("bad_cleaning", [-1, 100_001, True])
def test_invalid_cleaning_fee(client, bad_cleaning):
    res = client.post("/api/listings", headers=HOST, json={**VALID_LISTING, "cleaning_fee": bad_cleaning})
    assert res.status_code == 422


def test_invalid_search_price_range(client):
    res = client.get("/api/listings", params={"min_price": 10000, "max_price": 5000})
    assert res.status_code == 422


def test_invalid_date_ranges(client):
    start = today() + timedelta(days=110)

    # Check-out <= check-in
    assert _create_booking(client, GUEST, offset_days=110, nights=0).status_code == 422
    assert _create_booking(client, GUEST, offset_days=110, nights=-2).status_code == 422
    # Past check-in
    assert _create_booking(client, GUEST, offset_days=-3, nights=2).status_code == 422
    # Exceeds MAX_NIGHTS (90)
    assert _create_booking(client, GUEST, offset_days=110, nights=95).status_code == 422

    # Quote endpoint validation
    assert (
        client.get(
            f"/api/listings/{HOST_LISTING_ID}/quote",
            params={"check_in": start.isoformat(), "check_out": start.isoformat()},
        ).status_code
        == 422
    )
    # Search endpoint partial or inverted dates
    assert client.get("/api/listings", params={"check_in": start.isoformat()}).status_code == 422
    assert (
        client.get(
            "/api/listings",
            params={"check_in": start.isoformat(), "check_out": (start - timedelta(days=1)).isoformat()},
        ).status_code
        == 422
    )


@pytest.mark.parametrize("bad_guests", [0, -2, 17, True])
def test_invalid_booking_guest_counts(client, bad_guests):
    assert _create_booking(client, GUEST, offset_days=140, guests=bad_guests).status_code == 422


def test_booking_guests_exceeding_listing_capacity(client):
    listing = client.get(f"/api/listings/{HOST_LISTING_ID}").json()
    res = _create_booking(client, GUEST, offset_days=145, guests=listing["max_guests"] + 1)
    assert res.status_code == 422


@pytest.mark.parametrize("field", ["max_guests", "beds", "bathrooms"])
def test_invalid_listing_capacity_fields(client, field):
    assert client.post("/api/listings", headers=HOST, json={**VALID_LISTING, field: 0}).status_code == 422


@pytest.mark.parametrize("bad_rating", [0, -1, 6, True])
def test_invalid_review_ratings(client, bad_rating):
    trips = client.get("/api/bookings/me", headers=GUEST).json()
    reviewable = next(t for t in trips if t["can_review"])
    base = {
        "booking_id": reviewable["id"],
        "rating": 5,
        "cleanliness": 5,
        "accuracy": 5,
        "check_in": 5,
        "communication": 5,
        "location": 5,
        "value": 5,
        "comment": "Great stay with attentive host and clean rooms.",
    }
    for key in ("rating", "cleanliness", "accuracy", "check_in", "communication", "location", "value"):
        res = client.post("/api/reviews", headers=GUEST, json={**base, key: bad_rating})
        assert res.status_code == 422


def test_review_authorization_and_comment_validation(client):
    trips = client.get("/api/bookings/me", headers=GUEST).json()
    reviewable = next(t for t in trips if t["can_review"])
    cancelled = next(t for t in trips if t["trip_status"] == "cancelled")
    base = {
        "booking_id": reviewable["id"],
        "rating": 5,
        "cleanliness": 5,
        "accuracy": 5,
        "check_in": 5,
        "communication": 5,
        "location": 5,
        "value": 5,
        "comment": "Great stay with attentive host and clean rooms.",
    }

    assert client.post("/api/reviews", headers=OTHER_GUEST, json=base).status_code == 403
    assert client.post("/api/reviews", headers=GUEST, json={**base, "booking_id": cancelled["id"]}).status_code == 400
    assert client.post("/api/reviews", headers=GUEST, json={**base, "comment": "          "}).status_code == 422


@pytest.mark.parametrize(
    "patch",
    [
        {"title": "     "},
        {"description": "                    "},
        {"city": "  "},
        {"state": "  "},
        {"country": " "},
        {"latitude": 91.0},
        {"longitude": -181.0},
        {"category_id": 999999},
        {"amenity_ids": [999999]},
        {"amenity_ids": [-1]},
        {"photo_urls": []},
        {"photo_urls": ["javascript:alert(1)"]},
        {"photo_urls": ["http://"]},
        {"photo_urls": ["/uploads/../../etc/passwd"]},
        {"photo_urls": ["/uploads/payload.exe"]},
        {"photo_urls": ["https://example.com/bad url.jpg"]},
        {"host_id": 2},  # mass-assignment / unexpected payload key
    ],
)
def test_invalid_listing_payloads_rejected(client, patch):
    res = client.post("/api/listings", headers=HOST, json={**VALID_LISTING, **patch})
    assert res.status_code == 422


def test_upload_rejects_spoofed_image_contents(client):
    res = client.post(
        "/api/uploads",
        headers=HOST,
        files={"file": ("evil.png", b"not actually a png", "image/png")},
    )
    assert res.status_code == 415


# ---------- 5. Wishlist Authorization & Isolation ----------


def test_unauthorized_wishlist_access_and_user_isolation(client):
    # Unauthenticated requests fail with 401.
    assert client.get("/api/wishlist").status_code == 401
    assert client.get("/api/wishlist/ids").status_code == 401
    assert client.put("/api/wishlist/3").status_code == 401
    assert client.delete("/api/wishlist/3").status_code == 401

    # Invalid listing cannot be wishlisted.
    assert client.put("/api/wishlist/999999", headers=GUEST).status_code == 404

    # Wishlist items are isolated per user.
    assert client.put("/api/wishlist/3", headers=GUEST).status_code == 204
    assert client.get("/api/wishlist/ids", headers=OTHER_GUEST).json()["listing_ids"] == []
    assert client.delete("/api/wishlist/3", headers=OTHER_GUEST).status_code == 204
    assert client.get("/api/wishlist/ids", headers=GUEST).json()["listing_ids"] == [3]


# ---------- 6. Become a Host (Host Login, Signup & Upgrade) ----------


def test_host_auth_login_signup_and_become_host(client):
    # Existing host can log in by email
    res = client.post("/api/auth/host/login", json={"email": "Maya@Example.com"})
    assert res.status_code == 200
    assert res.json()["is_host"] is True
    assert res.json()["name"] == "Maya Deshmukh"

    # Guest email cannot log in directly as a host (403)
    guest_login = client.post("/api/auth/host/login", json={"email": "olivia@example.com"})
    assert guest_login.status_code == 403

    # Unknown email returns 404; invalid email format returns 422
    assert client.post("/api/auth/host/login", json={"email": "missing@example.com"}).status_code == 404
    assert client.post("/api/auth/host/login", json={"email": "not-an-email"}).status_code == 422

    # Sign up a brand-new host account
    signup = client.post(
        "/api/auth/host/signup",
        json={
            "name": "Elena Brooks",
            "email": "elena.brooks@example.com",
            "location": "Goa, India",
            "bio": "Boutique villa host",
        },
    )
    assert signup.status_code == 201
    created = signup.json()
    assert created["is_host"] is True
    assert created["name"] == "Elena Brooks"
    assert created["avatar_url"] is None

    # Duplicate email fails with 409
    assert (
        client.post(
            "/api/auth/host/signup",
            json={"name": "Elena Clone", "email": "elena.brooks@example.com"},
        ).status_code
        == 409
    )

    # Upgrade an existing guest account to host (unauthenticated -> 401)
    assert client.post("/api/auth/host/become").status_code == 401
    upgraded = client.post("/api/auth/host/become", headers=OTHER_GUEST)
    assert upgraded.status_code == 200
    assert upgraded.json()["is_host"] is True
    assert client.get("/api/host/listings", headers=OTHER_GUEST).status_code == 200
