"""Image validation and pluggable storage adapters (local disk or S3-compatible object storage).

Storage configuration is controlled via environment variables:
- STORAGE_BACKEND: "local" (default) or "s3"
- UPLOAD_DIR: local upload directory (defaults to <backend>/data/uploads)
- MAX_UPLOAD_BYTES: maximum image size in bytes (defaults to 5 MiB)
- S3_BUCKET, S3_REGION, S3_ENDPOINT_URL, S3_ACCESS_KEY_ID, S3_SECRET_ACCESS_KEY,
  S3_PUBLIC_BASE_URL, S3_KEY_PREFIX (for S3 / Cloudflare R2 / MinIO in production)
"""

from dataclasses import dataclass
import datetime as dt
import hashlib
import hmac
from io import BytesIO
import os
from pathlib import Path
import re
from typing import Protocol
from urllib.parse import quote
import uuid

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

from ..database import DATA_DIR

DEFAULT_MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000  # guard against decompression bombs

FORMAT_SPECS: dict[str, tuple[str, str]] = {
    "JPEG": (".jpg", "image/jpeg"),
    "PNG": (".png", "image/png"),
    "WEBP": (".webp", "image/webp"),
}

SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+\.(jpg|jpeg|png|webp)$", re.IGNORECASE)


class ImageValidationError(ValueError):
    def __init__(self, message: str, status_code: int = 415) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class ValidatedImage:
    format: str
    extension: str
    content_type: str
    sha256: str
    size_bytes: int
    width: int
    height: int


@dataclass(frozen=True)
class StoredObject:
    key: str
    url: str


def max_upload_bytes() -> int:
    raw = os.getenv("MAX_UPLOAD_BYTES")
    if not raw:
        return DEFAULT_MAX_UPLOAD_BYTES
    try:
        value = int(raw)
        return value if value > 0 else DEFAULT_MAX_UPLOAD_BYTES
    except ValueError:
        return DEFAULT_MAX_UPLOAD_BYTES


def validate_image_bytes(content: bytes, *, max_bytes: int | None = None) -> ValidatedImage:
    """Validate actual image bytes using Pillow regardless of browser filename or MIME type."""
    limit = max_bytes if max_bytes is not None else max_upload_bytes()
    if not content:
        raise ImageValidationError("Uploaded image file is empty.", status_code=400)
    if len(content) > limit:
        mb = round(limit / (1024 * 1024), 1)
        raise ImageValidationError(f"Images must be {mb:g}MB or smaller.", status_code=413)

    previous_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(BytesIO(content)) as img:
            fmt = (img.format or "").upper()
            if fmt not in FORMAT_SPECS:
                raise ImageValidationError("Upload a valid JPG, PNG, or WEBP image.", status_code=415)
            img.verify()

        # Re-open after verify() to decode pixel dimensions cleanly.
        with Image.open(BytesIO(content)) as img2:
            ImageOps.exif_transpose(img2)
            width, height = img2.size
            img2.load()
    except Image.DecompressionBombError as exc:
        raise ImageValidationError("Image resolution exceeds safe limits.", status_code=413) from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        if isinstance(exc, ImageValidationError):
            raise
        raise ImageValidationError("Invalid or corrupted image file.", status_code=415) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous_limit

    if width < 1 or height < 1:
        raise ImageValidationError("Image dimensions must be positive.", status_code=415)

    ext, content_type = FORMAT_SPECS[fmt]
    digest = hashlib.sha256(content).hexdigest()
    return ValidatedImage(
        format=fmt,
        extension=ext,
        content_type=content_type,
        sha256=digest,
        size_bytes=len(content),
        width=width,
        height=height,
    )


def generate_unique_key(extension: str) -> str:
    return f"{uuid.uuid4().hex}{extension.lower()}"


def extract_local_key(url_or_key: str) -> str | None:
    candidate = url_or_key.strip()
    if candidate.startswith("/uploads/"):
        candidate = candidate[len("/uploads/") :]
    if ".." in candidate or "/" in candidate or "\\" in candidate:
        return None
    if not SAFE_KEY_RE.match(candidate):
        return None
    return candidate


class StorageAdapter(Protocol):
    backend_name: str

    def save(self, content: bytes, key: str, content_type: str) -> StoredObject: ...
    def delete(self, key: str) -> None: ...
    def exists(self, key: str) -> bool: ...


class LocalStorageAdapter:
    """Stores images in a configurable local directory and serves them under /uploads/."""

    backend_name = "local"

    def __init__(self, upload_dir: Path | None = None, public_base_url: str = "") -> None:
        env_dir = os.getenv("UPLOAD_DIR")
        resolved = upload_dir or (Path(env_dir) if env_dir else DATA_DIR / "uploads")
        self.upload_dir = resolved.resolve()
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.public_base_url = public_base_url.rstrip("/")

    def resolve_safe_path(self, key: str) -> Path:
        safe_key = extract_local_key(key)
        if safe_key is None:
            raise ImageValidationError("Invalid storage key.", status_code=400)
        target = (self.upload_dir / safe_key).resolve()
        if target.parent != self.upload_dir:
            raise ImageValidationError("Invalid storage path.", status_code=400)
        return target

    def save(self, content: bytes, key: str, content_type: str) -> StoredObject:
        target = self.resolve_safe_path(key)
        target.write_bytes(content)
        url = f"{self.public_base_url}/uploads/{target.name}" if self.public_base_url else f"/uploads/{target.name}"
        return StoredObject(key=target.name, url=url)

    def delete(self, key: str) -> None:
        safe_key = extract_local_key(key)
        if safe_key is None:
            return
        target = self.resolve_safe_path(safe_key)
        if target.is_file():
            target.unlink()

    def exists(self, key: str) -> bool:
        safe_key = extract_local_key(key)
        if safe_key is None:
            return False
        return self.resolve_safe_path(safe_key).is_file()


class S3StorageAdapter:
    """S3-compatible object storage adapter (AWS S3, Cloudflare R2, MinIO) via AWS SigV4."""

    backend_name = "s3"

    def __init__(self) -> None:
        self.bucket = os.getenv("S3_BUCKET", "").strip()
        self.region = os.getenv("S3_REGION", "us-east-1").strip() or "us-east-1"
        self.endpoint_url = os.getenv("S3_ENDPOINT_URL", "").strip().rstrip("/")
        self.access_key = os.getenv("S3_ACCESS_KEY_ID", "").strip()
        self.secret_key = os.getenv("S3_SECRET_ACCESS_KEY", "").strip()
        self.public_base_url = os.getenv("S3_PUBLIC_BASE_URL", "").strip().rstrip("/")
        self.key_prefix = os.getenv("S3_KEY_PREFIX", "listings").strip().strip("/")
        if not all((self.bucket, self.access_key, self.secret_key)):
            raise RuntimeError("S3 storage requires S3_BUCKET, S3_ACCESS_KEY_ID, and S3_SECRET_ACCESS_KEY.")

    def _object_key(self, key: str) -> str:
        safe_key = extract_local_key(key)
        if safe_key is None:
            raise ImageValidationError("Invalid storage key.", status_code=400)
        return f"{self.key_prefix}/{safe_key}" if self.key_prefix else safe_key

    def _object_url(self, object_key: str) -> tuple[str, str, str]:
        encoded_key = quote(object_key, safe="/")
        if self.endpoint_url:
            base = self.endpoint_url
            host = base.split("://", 1)[1].split("/", 1)[0]
            canonical_uri = f"/{self.bucket}/{encoded_key}"
            request_url = f"{base}/{self.bucket}/{encoded_key}"
        else:
            host = f"{self.bucket}.s3.{self.region}.amazonaws.com"
            canonical_uri = f"/{encoded_key}"
            request_url = f"https://{host}/{encoded_key}"
        return request_url, host, canonical_uri

    def _signed_headers(self, method: str, host: str, canonical_uri: str, payload: bytes, content_type: str = "") -> dict[str, str]:
        now = dt.datetime.now(dt.timezone.utc)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        payload_hash = hashlib.sha256(payload).hexdigest()

        headers = {"host": host, "x-amz-content-sha256": payload_hash, "x-amz-date": amz_date}
        if content_type:
            headers["content-type"] = content_type

        sorted_keys = sorted(headers)
        canonical_headers = "".join(f"{k}:{headers[k]}\n" for k in sorted_keys)
        signed_headers = ";".join(sorted_keys)
        canonical_request = f"{method}\n{canonical_uri}\n\n{canonical_headers}\n{signed_headers}\n{payload_hash}"

        scope = f"{date_stamp}/{self.region}/s3/aws4_request"
        string_to_sign = f"AWS4-HMAC-SHA256\n{amz_date}\n{scope}\n{hashlib.sha256(canonical_request.encode()).hexdigest()}"

        def sign(key_bytes: bytes, msg: str) -> bytes:
            return hmac.new(key_bytes, msg.encode("utf-8"), hashlib.sha256).digest()

        k_date = sign(f"AWS4{self.secret_key}".encode("utf-8"), date_stamp)
        k_region = sign(k_date, self.region)
        k_service = sign(k_region, "s3")
        k_signing = sign(k_service, "aws4_request")
        signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

        auth = (
            f"AWS4-HMAC-SHA256 Credential={self.access_key}/{scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        )
        out = {
            "x-amz-date": amz_date,
            "x-amz-content-sha256": payload_hash,
            "Authorization": auth,
        }
        if content_type:
            out["Content-Type"] = content_type
        return out

    def save(self, content: bytes, key: str, content_type: str) -> StoredObject:
        object_key = self._object_key(key)
        request_url, host, canonical_uri = self._object_url(object_key)
        headers = self._signed_headers("PUT", host, canonical_uri, content, content_type=content_type)
        response = httpx.put(request_url, content=content, headers=headers, timeout=15.0)
        response.raise_for_status()
        public_url = f"{self.public_base_url}/{quote(object_key, safe='/')}" if self.public_base_url else request_url
        return StoredObject(key=object_key, url=public_url)

    def delete(self, key: str) -> None:
        object_key = key if "/" in key else self._object_key(key)
        request_url, host, canonical_uri = self._object_url(object_key)
        headers = self._signed_headers("DELETE", host, canonical_uri, b"")
        response = httpx.delete(request_url, headers=headers, timeout=15.0)
        if response.status_code not in (200, 204, 404):
            response.raise_for_status()

    def exists(self, key: str) -> bool:
        object_key = key if "/" in key else self._object_key(key)
        request_url, host, canonical_uri = self._object_url(object_key)
        headers = self._signed_headers("HEAD", host, canonical_uri, b"")
        response = httpx.head(request_url, headers=headers, timeout=10.0)
        return response.status_code == 200


def get_storage_adapter() -> StorageAdapter:
    backend = os.getenv("STORAGE_BACKEND", "local").strip().lower()
    if backend == "s3":
        return S3StorageAdapter()
    return LocalStorageAdapter()
