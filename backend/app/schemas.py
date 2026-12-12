"""Pydantic request/response models — the public API contract."""

import re
from datetime import date, datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

PropertyType = Literal["house", "apartment", "villa", "cabin", "cottage", "guesthouse"]
BookingStatus = Literal["pending", "confirmed", "cancelled", "completed"]
TripStatus = Literal["pending", "upcoming", "current", "completed", "cancelled"]

_UPLOAD_PATH_RE = re.compile(r"^/uploads/[A-Za-z0-9_-]+\.(jpg|jpeg|png|webp)$", re.IGNORECASE)
_MAX_URL_LENGTH = 500


def _reject_bool(value: Any) -> Any:
    if isinstance(value, bool):
        raise ValueError("Boolean values are not allowed for numeric fields")
    return value


StrictInt = Annotated[int, BeforeValidator(_reject_bool)]


def _clean_text(value: str, *, field_name: str, min_len: int, max_len: int, allow_newlines: bool = False) -> str:
    cleaned = value.strip()
    allowed_ctrl = ("\n", "\r", "\t") if allow_newlines else ()
    if any(ord(ch) < 32 and ch not in allowed_ctrl for ch in cleaned):
        raise ValueError(f"{field_name} contains invalid control characters")
    if len(cleaned) < min_len:
        raise ValueError(f"{field_name} must be at least {min_len} characters")
    if len(cleaned) > max_len:
        raise ValueError(f"{field_name} must be at most {max_len} characters")
    return cleaned


def _validate_photo_url(raw: str) -> str:
    url = raw.strip()
    if not url:
        raise ValueError("Photo URL cannot be empty")
    if len(url) > _MAX_URL_LENGTH:
        raise ValueError(f"Photo URL must be {_MAX_URL_LENGTH} characters or fewer")
    if any(ch.isspace() or ord(ch) < 32 for ch in url):
        raise ValueError(f"Invalid photo URL: {url}")
    if url.startswith("/uploads/"):
        if ".." in url or not _UPLOAD_PATH_RE.match(url):
            raise ValueError(f"Invalid upload photo path: {url}")
        return url
    parsed = urlparse(url)
    hostname = parsed.hostname or ""
    if parsed.scheme not in ("http", "https") or not parsed.netloc or not hostname:
        raise ValueError(f"Invalid photo URL: {url}")
    if "." not in hostname and hostname != "localhost":
        raise ValueError(f"Invalid photo URL host: {url}")
    return url


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- Users ----------

class UserOut(ORMModel):
    id: int
    name: str
    avatar_url: str | None
    location: str | None
    bio: str | None
    is_host: bool
    created_at: datetime


class HostOut(UserOut):
    is_superhost: bool
    rating: float | None
    review_count: int
    listing_count: int


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _clean_email(value: str) -> str:
    cleaned = value.strip().lower()
    if len(cleaned) > 255 or not _EMAIL_RE.match(cleaned):
        raise ValueError("Enter a valid email address")
    return cleaned


class HostLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        return _clean_email(value)


class HostSignupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=100)
    email: str
    location: str | None = Field(default=None, max_length=120)
    bio: str | None = Field(default=None, max_length=1000)

    @field_validator("name")
    @classmethod
    def _valid_name(cls, value: str) -> str:
        return _clean_text(value, field_name="Name", min_len=2, max_len=100)

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        return _clean_email(value)

    @field_validator("location")
    @classmethod
    def _valid_location(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return _clean_text(value, field_name="Location", min_len=2, max_len=120)

    @field_validator("bio")
    @classmethod
    def _valid_bio(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return _clean_text(value, field_name="Bio", min_len=2, max_len=1000, allow_newlines=True)


class HostUpgradeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location: str | None = Field(default=None, max_length=120)
    bio: str | None = Field(default=None, max_length=1000)

    @field_validator("location")
    @classmethod
    def _valid_location(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return _clean_text(value, field_name="Location", min_len=2, max_len=120)

    @field_validator("bio")
    @classmethod
    def _valid_bio(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return _clean_text(value, field_name="Bio", min_len=2, max_len=1000, allow_newlines=True)


# ---------- Lookups ----------

class CategoryOut(ORMModel):
    id: int
    slug: str
    name: str
    icon: str


class AmenityOut(ORMModel):
    id: int
    name: str
    icon: str
    group: str


# ---------- Listings ----------

class ListingCard(BaseModel):
    """Compact shape used by the explore grid, map pins, wishlists and dashboards."""

    id: int
    title: str
    city: str
    state: str
    property_type: str
    category_slug: str | None
    price_per_night: int
    photos: list[str]  # first few photo URLs, for the card carousel
    rating: float | None
    review_count: int
    is_guest_favourite: bool
    latitude: float
    longitude: float
    max_guests: int
    bedrooms: int
    beds: int
    host_name: str
    is_superhost: bool = False
    is_active: bool = True


class ListingPage(BaseModel):
    items: list[ListingCard]
    total: int
    page: int
    page_size: int
    has_more: bool


class PhotoOut(BaseModel):
    id: int
    listing_id: int
    url: str
    image_url: str
    storage_key: str | None = None
    position: int
    display_order: int
    is_cover: bool
    created_at: datetime | None = None


class PhotoCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_url: str
    is_cover: bool = False

    @field_validator("image_url")
    @classmethod
    def _valid_url(cls, value: str) -> str:
        return _validate_photo_url(value)


class PhotoReorder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    photo_ids: list[StrictInt] = Field(min_length=1, max_length=20)

    @field_validator("photo_ids")
    @classmethod
    def _valid_ids(cls, ids: list[int]) -> list[int]:
        if any(pid <= 0 for pid in ids) or len(set(ids)) != len(ids):
            raise ValueError("photo_ids must contain unique positive integers")
        return ids


class UploadOut(BaseModel):
    url: str
    storage_key: str
    content_type: str
    size_bytes: int
    sha256: str
    deduplicated: bool = False


class ListingDetail(BaseModel):
    id: int
    title: str
    description: str
    property_type: str
    category: CategoryOut | None
    city: str
    state: str
    country: str
    latitude: float
    longitude: float
    price_per_night: int
    cleaning_fee: int
    max_guests: int
    bedrooms: int
    beds: int
    bathrooms: int
    photos: list[PhotoOut]
    amenities: list[AmenityOut]
    host: HostOut
    rating: float | None
    review_count: int
    is_guest_favourite: bool
    rating_breakdown: dict[str, float]
    rating_distribution: dict[int, int]
    is_active: bool = True
    created_at: datetime


class ListingWrite(BaseModel):
    """Body for creating (POST) or fully replacing (PUT) a listing."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=5, max_length=120)
    description: str = Field(min_length=20, max_length=5000)
    property_type: PropertyType
    category_id: StrictInt | None = Field(default=None, gt=0)
    city: str = Field(min_length=2, max_length=80)
    state: str = Field(min_length=2, max_length=80)
    country: str = Field(default="India", min_length=2, max_length=80)
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    price_per_night: StrictInt = Field(gt=0, le=1_000_000)
    cleaning_fee: StrictInt = Field(default=0, ge=0, le=100_000)
    max_guests: StrictInt = Field(ge=1, le=16)
    bedrooms: StrictInt = Field(ge=0, le=50)
    beds: StrictInt = Field(ge=1, le=50)
    bathrooms: StrictInt = Field(ge=1, le=50)
    amenity_ids: list[StrictInt] = Field(default_factory=list, max_length=100)
    photo_urls: list[str] = Field(min_length=1, max_length=20)

    @field_validator("title")
    @classmethod
    def _valid_title(cls, value: str) -> str:
        return _clean_text(value, field_name="Title", min_len=5, max_len=120)

    @field_validator("description")
    @classmethod
    def _valid_description(cls, value: str) -> str:
        return _clean_text(value, field_name="Description", min_len=20, max_len=5000, allow_newlines=True)

    @field_validator("city", "state", "country")
    @classmethod
    def _valid_location_text(cls, value: str, info) -> str:
        label = (info.field_name or "Location").capitalize()
        return _clean_text(value, field_name=label, min_len=2, max_len=80)

    @field_validator("amenity_ids")
    @classmethod
    def _valid_amenity_ids(cls, ids: list[int]) -> list[int]:
        if any(aid <= 0 for aid in ids):
            raise ValueError("Amenity IDs must be positive integers")
        return list(dict.fromkeys(ids))

    @field_validator("photo_urls")
    @classmethod
    def _valid_photo_urls(cls, urls: list[str]) -> list[str]:
        cleaned = list(dict.fromkeys(_validate_photo_url(u) for u in urls if u.strip()))
        if not cleaned:
            raise ValueError("At least one photo is required")
        return cleaned


class UnavailableRange(BaseModel):
    check_in: date
    check_out: date  # exclusive


class Quote(BaseModel):
    available: bool
    nightly_price: int
    nights: int
    subtotal: int
    cleaning_fee: int
    service_fee: int
    taxes: int
    total: int


# ---------- Bookings ----------

class BookingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    listing_id: StrictInt = Field(gt=0)
    check_in: date
    check_out: date
    guests: StrictInt = Field(ge=1, le=16)
    confirm_payment: bool = True

    @model_validator(mode="after")
    def _dates_in_order(self) -> "BookingCreate":
        if self.check_out <= self.check_in:
            raise ValueError("Check-out must be after check-in")
        return self


class BookingConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payment_method: str = Field(default="mock_card", min_length=2, max_length=40)
    card_last4: str | None = Field(default=None, pattern=r"^\d{4}$")


class BookingCancel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)

    @field_validator("reason")
    @classmethod
    def _valid_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        return _clean_text(cleaned, field_name="Reason", min_len=1, max_len=500, allow_newlines=True)


class BookingOut(BaseModel):
    id: int
    listing: ListingCard
    guest: UserOut
    check_in: date
    check_out: date
    guests: int
    status: BookingStatus
    trip_status: TripStatus
    nightly_price: int
    nights: int
    cleaning_fee: int
    service_fee: int
    taxes: int
    total_price: int
    created_at: datetime
    confirmed_at: datetime | None = None
    cancelled_at: datetime | None = None
    cancellation_reason: str | None = None
    can_confirm: bool = False
    can_cancel: bool
    can_review: bool
    has_review: bool


class NotificationOut(ORMModel):
    id: int
    user_id: int
    title: str
    message: str
    type: str
    related_booking_id: int | None
    is_read: bool
    created_at: datetime


class UnreadCountOut(BaseModel):
    unread_count: int


# ---------- Reviews ----------

Stars = Field(ge=1, le=5)


class ReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    booking_id: StrictInt = Field(gt=0)
    rating: StrictInt = Stars
    cleanliness: StrictInt = Stars
    accuracy: StrictInt = Stars
    check_in: StrictInt = Stars
    communication: StrictInt = Stars
    location: StrictInt = Stars
    value: StrictInt = Stars
    comment: str = Field(min_length=10, max_length=2000)

    @field_validator("comment")
    @classmethod
    def _valid_comment(cls, value: str) -> str:
        return _clean_text(value, field_name="Comment", min_len=10, max_len=2000, allow_newlines=True)


class ReviewOut(ORMModel):
    id: int
    author: UserOut
    rating: int
    comment: str
    created_at: datetime


class ReviewPage(BaseModel):
    items: list[ReviewOut]
    total: int
    page: int
    page_size: int
    has_more: bool


# ---------- Host dashboard ----------

class HostListing(BaseModel):
    listing: ListingCard
    upcoming_bookings: int
    total_bookings: int
    earnings: int  # sum of confirmed booking totals
    is_active: bool = True


class ListingStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class HostDashboardOut(BaseModel):
    total_active_listings: int
    total_listings: int
    total_reservations: int
    upcoming_check_ins: int
    upcoming_check_outs: int
    current_stays: int
    completed_stays: int
    cancelled_reservations: int
    total_confirmed_revenue: int
    monthly_earnings: int
    occupancy_percentage: float


class HostBlockedRangeOut(ORMModel):
    id: int
    listing_id: int
    start_date: date
    end_date: date
    reason: str | None
    created_at: datetime


class HostBlockDateCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: date
    end_date: date
    reason: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _valid_dates(self) -> "HostBlockDateCreate":
        if self.end_date <= self.start_date:
            raise ValueError("End date must be after start date")
        return self

    @field_validator("reason")
    @classmethod
    def _clean_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        return _clean_text(cleaned, field_name="Reason", min_len=1, max_len=200)


class HostCalendarOut(BaseModel):
    listing: ListingCard
    reservations: list[BookingOut]
    blocked_dates: list[HostBlockedRangeOut]


class WishlistIds(BaseModel):
    listing_ids: list[int]
