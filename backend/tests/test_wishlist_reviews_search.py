from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database import SessionLocal
from app.main import app
from app.models import Booking, WishlistItem
from app.services.clock import today
from tests.conftest import GUEST, HOST, OTHER_GUEST


def test_wishlist_persistence_deduplication_and_inactive_guard(client):
    assert client.put("/api/wishlist/3", headers=GUEST).status_code == 204
    assert client.put("/api/wishlist/3", headers=GUEST).status_code == 204
    assert client.put("/api/wishlist/5", headers=GUEST).status_code == 204

    with SessionLocal() as db:
        rows = db.scalars(
            select(WishlistItem).where(WishlistItem.user_id == 7, WishlistItem.listing_id == 3)
        ).all()
        assert len(rows) == 1

    # Persists across a fresh client / session
    with TestClient(app) as fresh:
        saved = fresh.get("/api/wishlist", headers=GUEST).json()
        assert {item["id"] for item in saved} == {3, 5}
        assert all("latitude" in item and "longitude" in item for item in saved)

    # Removing updates persisted wishlist
    assert client.delete("/api/wishlist/3", headers=GUEST).status_code == 204
    assert client.get("/api/wishlist/ids", headers=GUEST).json()["listing_ids"] == [5]

    # Pausing listing 5 hides it from wishlist & rejects new saves
    listing5 = client.get("/api/listings/5").json()
    owner_headers = {"X-User-Id": str(listing5["host"]["id"])}
    assert client.patch("/api/host/listings/5/status", headers=owner_headers, json={"is_active": False}).status_code == 200
    assert client.get("/api/wishlist", headers=GUEST).json() == []
    assert client.put("/api/wishlist/5", headers=GUEST).status_code == 404


def test_review_rules_aggregation_and_host_self_review_blocked(client):
    trips = client.get("/api/bookings/me", headers=GUEST).json()
    reviewable = next(t for t in trips if t["can_review"])
    listing_id = reviewable["listing"]["id"]
    before_detail = client.get(f"/api/listings/{listing_id}").json()

    # Submit valid review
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
            "comment": "Exceptional stay with spotless rooms and smooth check-in.",
        },
    )
    assert res.status_code == 201
    created = res.json()
    assert created["author"]["id"] == 7
    assert created["rating"] == 5

    # Duplicate review for same booking rejected with 409
    assert (
        client.post(
            "/api/reviews",
            headers=GUEST,
            json={
                "booking_id": reviewable["id"],
                "rating": 4,
                "cleanliness": 4,
                "accuracy": 4,
                "check_in": 4,
                "communication": 4,
                "location": 4,
                "value": 4,
                "comment": "Trying to review the same stay twice.",
            },
        ).status_code
        == 409
    )

    # Review persists and updates listing aggregation
    after_detail = client.get(f"/api/listings/{listing_id}").json()
    assert after_detail["review_count"] == before_detail["review_count"] + 1
    assert after_detail["rating"] is not None
    reviews_page = client.get(f"/api/listings/{listing_id}/reviews", params={"page_size": 20}).json()
    assert any(r["id"] == created["id"] and r["author"]["name"] == "Olivia Bennett" for r in reviews_page["items"])

    # Even if a host has a completed booking row on their own property, reviewing it must be blocked (403)
    with SessionLocal() as db:
        past_in = today() - timedelta(days=10)
        past_out = today() - timedelta(days=7)
        own_booking = Booking(
            listing_id=2,
            guest_id=1,  # HOST owns listing 2
            check_in=past_in,
            check_out=past_out,
            guests=1,
            status="confirmed",
            nightly_price=5000,
            nights=3,
            cleaning_fee=0,
            service_fee=2100,
            taxes=1800,
            total_price=18900,
        )
        db.add(own_booking)
        db.commit()
        own_booking_id = own_booking.id

    self_review = client.post(
        "/api/reviews",
        headers=HOST,
        json={
            "booking_id": own_booking_id,
            "rating": 5,
            "cleanliness": 5,
            "accuracy": 5,
            "check_in": 5,
            "communication": 5,
            "location": 5,
            "value": 5,
            "comment": "Host attempting to boost own property rating.",
        },
    )
    assert self_review.status_code == 403


def test_combined_search_filters_rating_pagination_and_coordinates(client):
    check_in = today() + timedelta(days=125)
    check_out = check_in + timedelta(days=3)

    # Book listing 2 in this window and confirm it disappears from date-filtered search
    book_res = client.post(
        "/api/bookings",
        headers=GUEST,
        json={
            "listing_id": 2,
            "check_in": check_in.isoformat(),
            "check_out": check_out.isoformat(),
            "guests": 2,
        },
    )
    assert book_res.status_code == 201

    res = client.get(
        "/api/listings",
        params=[
            ("location", "goa"),
            ("check_in", check_in.isoformat()),
            ("check_out", check_out.isoformat()),
            ("guests", 2),
            ("min_price", 3000),
            ("max_price", 25000),
            ("min_rating", 4.5),
            ("amenity", 1),
            ("amenity", 2),
            ("page", 1),
            ("page_size", 50),
        ],
    )
    assert res.status_code == 200
    data = res.json()
    assert data["total"] > 0
    ids = {item["id"] for item in data["items"]}
    assert 2 not in ids  # booked in this window
    for item in data["items"]:
        assert 3000 <= item["price_per_night"] <= 25000
        assert item["max_guests"] >= 2
        assert item["rating"] is not None and item["rating"] >= 4.5
        assert -90 <= item["latitude"] <= 90 and -180 <= item["longitude"] <= 180
        assert "is_superhost" in item

    # Server-side pagination check
    p1 = client.get("/api/listings", params={"page": 1, "page_size": 8, "min_rating": 4.0}).json()
    p2 = client.get("/api/listings", params={"page": 2, "page_size": 8, "min_rating": 4.0}).json()
    assert p1["page"] == 1 and p2["page"] == 2
    assert {l["id"] for l in p1["items"]}.isdisjoint({l["id"] for l in p2["items"]})
    assert any(l["is_superhost"] for l in p1["items"]) or any(l["is_superhost"] for l in p2["items"])

    # Invalid rating filter rejected with 422
    assert client.get("/api/listings", params={"min_rating": 5.5}).status_code == 422
