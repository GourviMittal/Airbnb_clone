"""Public listing endpoints (search, detail, availability, quote) and host CRUD."""

from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import func, or_, select

from .. import serializers
from ..deps import DB, CurrentHost, CurrentUser, OptionalUser
from ..models import Amenity, Booking, Category, Listing, ListingPhoto, Review, User, listing_amenities
from ..schemas import (
    ListingDetail,
    ListingPage,
    ListingWrite,
    PhotoCreate,
    PhotoOut,
    PhotoReorder,
    PropertyType,
    Quote,
    UnavailableRange,
)
from ..services import availability, pricing
from ..services.clock import today
from ..services.storage import extract_local_key, get_storage_adapter, max_upload_bytes
from .meta import process_image_upload

router = APIRouter(prefix="/listings", tags=["listings"])


def get_active_listing(db: DB, listing_id: int) -> Listing:
    listing = db.get(Listing, listing_id)
    if listing is None or listing.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found")
    return listing


@router.get("", response_model=ListingPage)
def search_listings(
    db: DB,
    location: str | None = None,
    check_in: date | None = None,
    check_out: date | None = None,
    guests: Annotated[int | None, Query(ge=1)] = None,
    category: str | None = None,
    min_price: Annotated[int | None, Query(ge=0)] = None,
    max_price: Annotated[int | None, Query(ge=0)] = None,
    property_type: Annotated[list[PropertyType] | None, Query()] = None,
    amenity: Annotated[list[int] | None, Query(description="Listing must have ALL of these amenity ids")] = None,
    min_bedrooms: Annotated[int | None, Query(ge=0)] = None,
    min_beds: Annotated[int | None, Query(ge=0)] = None,
    min_bathrooms: Annotated[int | None, Query(ge=0)] = None,
    min_rating: Annotated[float | None, Query(ge=1.0, le=5.0)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
):
    query = select(Listing).where(Listing.deleted_at.is_(None), Listing.is_active.is_(True))

    if location:
        term = f"%{location.strip()}%"
        query = query.where(or_(Listing.city.ilike(term), Listing.state.ilike(term), Listing.title.ilike(term)))
    if bool(check_in) != bool(check_out):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Both check_in and check_out are required when filtering by dates",
        )
    if check_in and check_out:
        if check_out <= check_in:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Check-out must be after check-in")
        query = query.where(Listing.id.not_in(availability.unavailable_listing_ids(check_in, check_out)))
    if min_price is not None and max_price is not None and min_price > max_price:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Minimum price cannot exceed maximum price")
    if guests:
        query = query.where(Listing.max_guests >= guests)
    if category:
        query = query.join(Category).where(Category.slug == category)
    if min_price is not None:
        query = query.where(Listing.price_per_night >= min_price)
    if max_price is not None:
        query = query.where(Listing.price_per_night <= max_price)
    if property_type:
        query = query.where(Listing.property_type.in_(property_type))
    if amenity:
        # Relational division: keep listings that have every requested amenity.
        having_all = (
            select(listing_amenities.c.listing_id)
            .where(listing_amenities.c.amenity_id.in_(amenity))
            .group_by(listing_amenities.c.listing_id)
            .having(func.count(func.distinct(listing_amenities.c.amenity_id)) == len(set(amenity)))
        )
        query = query.where(Listing.id.in_(having_all))
    if min_bedrooms:
        query = query.where(Listing.bedrooms >= min_bedrooms)
    if min_beds:
        query = query.where(Listing.beds >= min_beds)
    if min_bathrooms:
        query = query.where(Listing.bathrooms >= min_bathrooms)
    if min_rating is not None:
        rated = (
            select(Review.listing_id)
            .group_by(Review.listing_id)
            .having(func.avg(Review.rating) >= min_rating)
        )
        query = query.where(Listing.id.in_(rated))

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.options(*serializers.CARD_LOAD_OPTIONS)
        .order_by(Listing.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).unique().all()

    return ListingPage(
        items=serializers.listing_cards(db, list(rows)),
        total=total,
        page=page,
        page_size=page_size,
        has_more=page * page_size < total,
    )


@router.get("/{listing_id}", response_model=ListingDetail)
def get_listing(db: DB, listing_id: int, user: OptionalUser):
    listing = get_active_listing(db, listing_id)
    if not listing.is_active and (user is None or user.id != listing.host_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found")
    return serializers.listing_detail(db, listing)


@router.get("/{listing_id}/unavailable", response_model=list[UnavailableRange])
def get_unavailable_dates(db: DB, listing_id: int):
    listing = get_active_listing(db, listing_id)
    if not listing.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found")
    return [
        UnavailableRange(check_in=start, check_out=end)
        for start, end in availability.booked_ranges(db, listing_id, from_date=today())
    ]


@router.get("/{listing_id}/quote", response_model=Quote)
def get_quote(db: DB, listing_id: int, check_in: date, check_out: date, guests: Annotated[int, Query(ge=1)] = 1):
    listing = get_active_listing(db, listing_id)
    if not listing.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This listing is currently inactive.")
    error = availability.validate_stay_dates(check_in, check_out, today())
    if error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, error)
    if guests > listing.max_guests:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"This place allows up to {listing.max_guests} guests")
    q = pricing.quote_stay(listing.price_per_night, listing.cleaning_fee, check_in, check_out)
    return Quote(available=availability.is_available(db, listing_id, check_in, check_out), **q.__dict__)


# ---------- Host CRUD ----------

def _apply_listing_fields(db: DB, listing: Listing, body: ListingWrite) -> None:
    if body.category_id is not None and db.get(Category, body.category_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown category")
    amenities = db.scalars(select(Amenity).where(Amenity.id.in_(body.amenity_ids))).all() if body.amenity_ids else []
    if len(amenities) != len(set(body.amenity_ids)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown amenity")

    for field in (
        "title", "description", "property_type", "category_id", "city", "state", "country",
        "latitude", "longitude", "price_per_night", "cleaning_fee", "max_guests", "bedrooms", "beds", "bathrooms",
    ):
        setattr(listing, field, getattr(body, field))
    listing.amenities = list(amenities)
    # Replacing the collection deletes the old rows via delete-orphan.
    listing.photos = [
        ListingPhoto(
            url=url,
            storage_key=extract_local_key(url),
            position=i,
            is_cover=(i == 0),
        )
        for i, url in enumerate(body.photo_urls)
    ]


def _get_owned_listing(db: DB, listing_id: int, host: User) -> Listing:
    listing = get_active_listing(db, listing_id)
    if listing.host_id != host.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only manage your own listings")
    return listing


@router.post("", response_model=ListingDetail, status_code=status.HTTP_201_CREATED)
def create_listing(db: DB, user: CurrentUser, body: ListingWrite):
    listing = Listing(host_id=user.id)
    _apply_listing_fields(db, listing, body)
    user.is_host = True
    db.add(listing)
    db.commit()
    db.refresh(listing)
    return serializers.listing_detail(db, listing)


@router.put("/{listing_id}", response_model=ListingDetail)
def update_listing(db: DB, host: CurrentHost, listing_id: int, body: ListingWrite):
    listing = _get_owned_listing(db, listing_id, host)
    _apply_listing_fields(db, listing, body)
    db.commit()
    db.refresh(listing)
    return serializers.listing_detail(db, listing)


@router.delete("/{listing_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_listing(db: DB, host: CurrentHost, listing_id: int):
    listing = _get_owned_listing(db, listing_id, host)
    has_upcoming = db.scalar(
        select(func.count(Booking.id)).where(
            Booking.listing_id == listing.id,
            Booking.status.in_(availability.BLOCKING_STATUSES),
            Booking.check_out > today(),
        )
    )
    if has_upcoming:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "You can't delete a listing that has upcoming reservations.",
        )
    listing.deleted_at = datetime.now()
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- Listing Photo Management ----------

MAX_LISTING_PHOTOS = 20


def _reindex_photos(listing: Listing) -> list[PhotoOut]:
    ordered = sorted(listing.photos, key=lambda p: (p.position, p.id))
    for idx, photo in enumerate(ordered):
        photo.position = idx
        photo.is_cover = idx == 0
    return [serializers.photo_out(p) for p in ordered]


def _attach_photo(db: DB, listing: Listing, *, url: str, storage_key: str | None, is_cover: bool) -> list[PhotoOut]:
    if len(listing.photos) >= MAX_LISTING_PHOTOS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Maximum {MAX_LISTING_PHOTOS} photos allowed per listing.")
    if any(p.url == url for p in listing.photos):
        raise HTTPException(status.HTTP_409_CONFLICT, "This image is already attached to the listing.")

    ordered = sorted(listing.photos, key=lambda p: (p.position, p.id))
    if is_cover:
        for idx, existing in enumerate(ordered, start=1):
            existing.position = idx
            existing.is_cover = False
        new_photo = ListingPhoto(listing_id=listing.id, url=url, storage_key=storage_key, position=0, is_cover=True)
    else:
        pos = len(ordered)
        new_photo = ListingPhoto(
            listing_id=listing.id,
            url=url,
            storage_key=storage_key,
            position=pos,
            is_cover=(pos == 0),
        )
    listing.photos.append(new_photo)
    db.commit()
    db.refresh(listing)
    return _reindex_photos(listing)


@router.get("/{listing_id}/photos", response_model=list[PhotoOut])
def list_listing_photos(db: DB, listing_id: int):
    listing = get_active_listing(db, listing_id)
    return _reindex_photos(listing)


@router.post("/{listing_id}/photos", response_model=list[PhotoOut], status_code=status.HTTP_201_CREATED)
def add_listing_photo_url(db: DB, host: CurrentHost, listing_id: int, body: PhotoCreate):
    listing = _get_owned_listing(db, listing_id, host)
    return _attach_photo(
        db,
        listing,
        url=body.image_url,
        storage_key=extract_local_key(body.image_url),
        is_cover=body.is_cover,
    )


@router.post("/{listing_id}/photos/upload", response_model=list[PhotoOut], status_code=status.HTTP_201_CREATED)
async def upload_listing_photo(
    db: DB,
    host: CurrentHost,
    listing_id: int,
    file: UploadFile,
    is_cover: Annotated[bool, Form()] = False,
):
    listing = _get_owned_listing(db, listing_id, host)
    if len(listing.photos) >= MAX_LISTING_PHOTOS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Maximum {MAX_LISTING_PHOTOS} photos allowed per listing.")
    content = await file.read(max_upload_bytes() + 1)
    uploaded = process_image_upload(db, host, content)
    return _attach_photo(
        db,
        listing,
        url=uploaded.url,
        storage_key=uploaded.storage_key,
        is_cover=is_cover,
    )


@router.patch("/{listing_id}/photos/reorder", response_model=list[PhotoOut])
def reorder_listing_photos(db: DB, host: CurrentHost, listing_id: int, body: PhotoReorder):
    listing = _get_owned_listing(db, listing_id, host)
    by_id = {p.id: p for p in listing.photos}
    if set(body.photo_ids) != set(by_id.keys()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "photo_ids must match the listing's current photos")
    for idx, pid in enumerate(body.photo_ids):
        by_id[pid].position = idx
        by_id[pid].is_cover = idx == 0
    db.commit()
    db.refresh(listing)
    return _reindex_photos(listing)


@router.patch("/{listing_id}/photos/{photo_id}/cover", response_model=list[PhotoOut])
def set_cover_photo(db: DB, host: CurrentHost, listing_id: int, photo_id: int):
    listing = _get_owned_listing(db, listing_id, host)
    ordered = sorted(listing.photos, key=lambda p: (p.position, p.id))
    target = next((p for p in ordered if p.id == photo_id), None)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Photo not found")
    reordered = [target] + [p for p in ordered if p.id != photo_id]
    for idx, photo in enumerate(reordered):
        photo.position = idx
        photo.is_cover = idx == 0
    db.commit()
    db.refresh(listing)
    return _reindex_photos(listing)


@router.delete("/{listing_id}/photos/{photo_id}", response_model=list[PhotoOut])
def delete_listing_photo(db: DB, host: CurrentHost, listing_id: int, photo_id: int):
    listing = _get_owned_listing(db, listing_id, host)
    target = next((p for p in listing.photos if p.id == photo_id), None)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Photo not found")
    if len(listing.photos) <= 1:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "A listing must have at least one photo.")

    removed_key = target.storage_key
    listing.photos.remove(target)
    db.flush()
    remaining = _reindex_photos(listing)

    still_referenced = False
    if removed_key:
        still_referenced = (
            db.scalar(select(func.count(ListingPhoto.id)).where(ListingPhoto.storage_key == removed_key)) or 0
        ) > 0
    db.commit()

    if removed_key and not still_referenced:
        get_storage_adapter().delete(removed_key)

    return remaining
