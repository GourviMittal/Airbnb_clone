"""Users (for the mocked account switcher), lookup tables, and secure photo uploads."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..deps import DB, CurrentUser
from ..models import Amenity, Category, Listing, UploadedAsset, User
from ..schemas import (
    AmenityOut,
    CategoryOut,
    HostLoginRequest,
    HostSignupRequest,
    HostUpgradeRequest,
    UploadOut,
    UserOut,
)
from ..services.storage import (
    ImageValidationError,
    LocalStorageAdapter,
    extract_local_key,
    generate_unique_key,
    get_storage_adapter,
    max_upload_bytes,
    validate_image_bytes,
)

router = APIRouter(tags=["meta"])
public_uploads_router = APIRouter(tags=["uploads"])

MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


def process_image_upload(db: Session, user: User, raw_bytes: bytes) -> UploadOut:
    """Validate image bytes, deduplicate per user by SHA-256, and store via configured adapter."""
    try:
        validated = validate_image_bytes(raw_bytes)
    except ImageValidationError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc

    storage = get_storage_adapter()
    existing = db.scalar(
        select(UploadedAsset).where(
            UploadedAsset.user_id == user.id,
            UploadedAsset.sha256 == validated.sha256,
        )
    )
    if existing is not None and storage.exists(existing.storage_key):
        return UploadOut(
            url=existing.url,
            storage_key=existing.storage_key,
            content_type=existing.content_type,
            size_bytes=existing.size_bytes,
            sha256=existing.sha256,
            deduplicated=True,
        )

    key = generate_unique_key(validated.extension)
    stored = storage.save(raw_bytes, key, validated.content_type)
    if existing is not None:
        existing.storage_key = stored.key
        existing.url = stored.url
        existing.content_type = validated.content_type
        existing.size_bytes = validated.size_bytes
    else:
        db.add(
            UploadedAsset(
                user_id=user.id,
                storage_key=stored.key,
                url=stored.url,
                sha256=validated.sha256,
                content_type=validated.content_type,
                size_bytes=validated.size_bytes,
            )
        )
    db.commit()
    return UploadOut(
        url=stored.url,
        storage_key=stored.key,
        content_type=validated.content_type,
        size_bytes=validated.size_bytes,
        sha256=validated.sha256,
        deduplicated=False,
    )


@router.get("/users", response_model=list[UserOut])
def list_users(db: DB):
    return db.scalars(select(User).order_by(User.is_host.desc(), User.id)).all()


@router.get("/users/me", response_model=UserOut)
def me(user: CurrentUser):
    return user


@router.post("/auth/host/login", response_model=UserOut)
def host_login(db: DB, body: HostLoginRequest):
    """Demo login as an existing host account by email."""
    user = db.scalar(select(User).where(func.lower(User.email) == body.email))
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No host account found for that email.")
    if not user.is_host:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This email belongs to a guest account. Sign up as a host or upgrade your account to become a host.",
        )
    return user


@router.post("/auth/host/signup", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def host_signup(db: DB, body: HostSignupRequest):
    """Create a new host account and return it for immediate demo login."""
    existing = db.scalar(select(User).where(func.lower(User.email) == body.email))
    if existing is not None:
        if existing.is_host:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "A host account with this email already exists. Log in instead.",
            )
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "An account with this email already exists as a guest. Upgrade your guest account or use another email.",
        )

    host = User(
        name=body.name,
        email=body.email,
        avatar_url=None,
        location=body.location,
        bio=body.bio,
        is_host=True,
    )
    db.add(host)
    db.commit()
    db.refresh(host)
    return host


@router.post("/auth/host/become", response_model=UserOut)
def become_host(db: DB, user: CurrentUser, body: HostUpgradeRequest | None = None):
    """Upgrade the currently signed-in guest account to a host account."""
    if body is not None:
        if body.location is not None:
            user.location = body.location
        if body.bio is not None:
            user.bio = body.bio
    user.is_host = True
    db.commit()
    db.refresh(user)
    return user


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(db: DB):
    return db.scalars(select(Category).order_by(Category.id)).all()


@router.get("/amenities", response_model=list[AmenityOut])
def list_amenities(db: DB):
    return db.scalars(select(Amenity).order_by(Amenity.group, Amenity.name)).all()


@router.post("/uploads", response_model=UploadOut, status_code=status.HTTP_201_CREATED)
async def upload_photo(
    db: DB,
    user: CurrentUser,
    file: UploadFile,
    listing_id: Annotated[int | None, Query(gt=0)] = None,
) -> UploadOut:
    # When associating with an existing listing, enforce host ownership before reading/storing bytes.
    if listing_id is not None:
        if not user.is_host:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Host account required")
        listing = db.get(Listing, listing_id)
        if listing is None or listing.deleted_at is not None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found")
        if listing.host_id != user.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only upload images to your own listings")

    limit = max_upload_bytes()
    content = await file.read(limit + 1)
    return process_image_upload(db, user, content)


@public_uploads_router.get("/uploads/{filename:path}")
def serve_uploaded_image(filename: str):
    """Serve local uploaded images safely, rejecting path traversal and unsafe filenames."""
    safe_key = extract_local_key(filename)
    if safe_key is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid image path.")
    storage = LocalStorageAdapter()
    path = storage.resolve_safe_path(safe_key)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Image not found")
    media_type = MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(
        path,
        media_type=media_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "public, max-age=31536000, immutable",
        },
    )
