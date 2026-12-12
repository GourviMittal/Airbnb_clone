from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app.main import app
from app.seed import seed_if_empty
from tests.conftest import GUEST, HOST, OTHER_HOST

HOST_LISTING_ID = 2  # owned by HOST (user 1)


def _make_image_bytes(fmt: str, color=(220, 60, 80), size=(24, 24)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, color=color).save(buf, format=fmt)
    return buf.getvalue()


@pytest.fixture()
def isolated_upload_dir(tmp_path, monkeypatch):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("UPLOAD_DIR", str(upload_dir))
    return upload_dir


@pytest.mark.parametrize(
    "fmt,expected_ext,expected_ct",
    [
        ("JPEG", ".jpg", "image/jpeg"),
        ("PNG", ".png", "image/png"),
        ("WEBP", ".webp", "image/webp"),
    ],
)
def test_valid_image_uploads_ignore_untrusted_filename_and_mime(client, isolated_upload_dir, fmt, expected_ext, expected_ct):
    raw = _make_image_bytes(fmt)
    res = client.post(
        "/api/uploads",
        headers=HOST,
        # Spoofed filename and generic MIME type; backend must inspect actual bytes.
        files={"file": ("../../evil.exe", raw, "application/octet-stream")},
    )
    assert res.status_code == 201
    body = res.json()
    assert body["url"].startswith("/uploads/")
    assert body["url"].endswith(expected_ext)
    assert body["storage_key"].endswith(expected_ext)
    assert ".." not in body["storage_key"]
    assert body["content_type"] == expected_ct
    assert body["size_bytes"] == len(raw)
    assert body["deduplicated"] is False
    assert (isolated_upload_dir / body["storage_key"]).is_file()

    served = client.get(body["url"])
    assert served.status_code == 200
    assert served.headers["content-type"] == expected_ct
    assert served.headers.get("x-content-type-options") == "nosniff"
    assert served.content == raw


def test_invalid_and_oversized_uploads_rejected(client, isolated_upload_dir, monkeypatch):
    # Empty file
    assert (
        client.post("/api/uploads", headers=HOST, files={"file": ("empty.png", b"", "image/png")}).status_code
        == 400
    )

    # Spoofed text/script payload
    assert (
        client.post(
            "/api/uploads",
            headers=HOST,
            files={"file": ("shell.png", b"<script>alert(1)</script>", "image/png")},
        ).status_code
        == 415
    )

    # Truncated/corrupt PNG header
    assert (
        client.post(
            "/api/uploads",
            headers=HOST,
            files={"file": ("broken.png", b"\x89PNG\r\n\x1a\ncorrupted", "image/png")},
        ).status_code
        == 415
    )

    # Unsupported image format (GIF)
    gif_bytes = _make_image_bytes("GIF")
    assert (
        client.post("/api/uploads", headers=HOST, files={"file": ("anim.gif", gif_bytes, "image/gif")}).status_code
        == 415
    )

    # Oversized image (> MAX_UPLOAD_BYTES)
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "1024")
    big_png = _make_image_bytes("PNG", size=(800, 800))
    assert len(big_png) > 1024
    assert (
        client.post("/api/uploads", headers=HOST, files={"file": ("huge.png", big_png, "image/png")}).status_code
        == 413
    )

    # Base64 data URLs must not be accepted for listing photo URLs.
    assert (
        client.post(
            f"/api/listings/{HOST_LISTING_ID}/photos",
            headers=HOST,
            json={"image_url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUg=="},
        ).status_code
        == 422
    )


def test_duplicate_uploads_deduplicated_and_duplicate_listing_photos_rejected(client, isolated_upload_dir):
    png = _make_image_bytes("PNG", color=(10, 120, 200))
    first = client.post("/api/uploads", headers=HOST, files={"file": ("a.png", png, "image/png")})
    second = client.post("/api/uploads", headers=HOST, files={"file": ("b.png", png, "image/png")})
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()["deduplicated"] is False
    assert second.json()["deduplicated"] is True
    assert first.json()["url"] == second.json()["url"]
    assert len(list(isolated_upload_dir.iterdir())) == 1

    # Attaching the exact same image twice to a listing returns 409 Conflict.
    add1 = client.post(
        f"/api/listings/{HOST_LISTING_ID}/photos",
        headers=HOST,
        json={"image_url": first.json()["url"]},
    )
    assert add1.status_code == 201
    add2 = client.post(
        f"/api/listings/{HOST_LISTING_ID}/photos",
        headers=HOST,
        json={"image_url": first.json()["url"]},
    )
    assert add2.status_code == 409


def test_missing_images_and_path_traversal_blocked(client, isolated_upload_dir):
    assert client.get("/uploads/doesnotexist1234.png").status_code == 404
    assert client.get("/uploads/%2e%2e/secrets.png").status_code == 400
    assert client.get("/uploads/nested/photo.png").status_code == 400
    assert client.get("/uploads/readme.txt").status_code == 400


def test_unauthorized_uploads_and_photo_mutations_blocked(client, isolated_upload_dir):
    png = _make_image_bytes("PNG")
    # Unauthenticated upload
    assert client.post("/api/uploads", files={"file": ("a.png", png, "image/png")}).status_code == 401

    # Guest uploading with listing_id or directly to a host listing
    assert (
        client.post(
            f"/api/uploads?listing_id={HOST_LISTING_ID}",
            headers=GUEST,
            files={"file": ("a.png", png, "image/png")},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/listings/{HOST_LISTING_ID}/photos/upload",
            headers=GUEST,
            files={"file": ("a.png", png, "image/png")},
        ).status_code
        == 403
    )

    # Another host cannot upload or mutate HOST's listing photos
    assert (
        client.post(
            f"/api/uploads?listing_id={HOST_LISTING_ID}",
            headers=OTHER_HOST,
            files={"file": ("a.png", png, "image/png")},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/listings/{HOST_LISTING_ID}/photos",
            headers=OTHER_HOST,
            json={"image_url": "https://example.com/x.jpg"},
        ).status_code
        == 403
    )
    existing_photos = client.get(f"/api/listings/{HOST_LISTING_ID}/photos").json()
    first_photo_id = existing_photos[0]["id"]
    assert client.patch(f"/api/listings/{HOST_LISTING_ID}/photos/{first_photo_id}/cover", headers=OTHER_HOST).status_code == 403
    assert client.delete(f"/api/listings/{HOST_LISTING_ID}/photos/{first_photo_id}", headers=OTHER_HOST).status_code == 403
    assert len(list(isolated_upload_dir.iterdir())) == 0


def test_listing_photo_crud_cover_reorder_delete_and_persistence(client, isolated_upload_dir):
    png1 = _make_image_bytes("PNG", color=(1, 2, 3))
    png2 = _make_image_bytes("WEBP", color=(4, 5, 6))

    # Upload directly to owned listing
    after_upload = client.post(
        f"/api/listings/{HOST_LISTING_ID}/photos/upload",
        headers=HOST,
        files={"file": ("new.png", png1, "image/png")},
    )
    assert after_upload.status_code == 201
    photos = after_upload.json()
    uploaded_photo = photos[-1]
    assert uploaded_photo["listing_id"] == HOST_LISTING_ID
    assert uploaded_photo["storage_key"] is not None
    assert uploaded_photo["is_cover"] is False
    assert uploaded_photo["display_order"] == len(photos) - 1

    # Add a second photo via URL and set the uploaded photo as cover
    after_url = client.post(
        f"/api/listings/{HOST_LISTING_ID}/photos",
        headers=HOST,
        json={"image_url": "https://example.com/extra-view.jpg"},
    )
    assert after_url.status_code == 201

    cover_res = client.patch(
        f"/api/listings/{HOST_LISTING_ID}/photos/{uploaded_photo['id']}/cover",
        headers=HOST,
    )
    assert cover_res.status_code == 200
    reordered = cover_res.json()
    assert reordered[0]["id"] == uploaded_photo["id"]
    assert reordered[0]["is_cover"] is True
    assert reordered[0]["display_order"] == 0
    assert all(p["is_cover"] is False for p in reordered[1:])

    # Reorder explicitly
    reversed_ids = [p["id"] for p in reversed(reordered)]
    reorder_res = client.patch(
        f"/api/listings/{HOST_LISTING_ID}/photos/reorder",
        headers=HOST,
        json={"photo_ids": reversed_ids},
    )
    assert reorder_res.status_code == 200
    assert [p["id"] for p in reorder_res.json()] == reversed_ids
    assert reorder_res.json()[0]["is_cover"] is True

    # Persistence across app restart
    assert seed_if_empty() is False
    with TestClient(app) as fresh_client:
        detail = fresh_client.get(f"/api/listings/{HOST_LISTING_ID}").json()
        assert [p["id"] for p in detail["photos"]] == reversed_ids
        assert detail["photos"][0]["is_cover"] is True
        assert fresh_client.get(uploaded_photo["url"]).status_code == 200

    # Delete uploaded photo -> storage file is cleaned up
    storage_file = isolated_upload_dir / uploaded_photo["storage_key"]
    assert storage_file.is_file()
    del_res = client.delete(f"/api/listings/{HOST_LISTING_ID}/photos/{uploaded_photo['id']}", headers=HOST)
    assert del_res.status_code == 200
    assert not storage_file.exists()

    # Cannot delete the last remaining photo on a listing
    current = del_res.json()
    for p in current[:-1]:
        assert client.delete(f"/api/listings/{HOST_LISTING_ID}/photos/{p['id']}", headers=HOST).status_code == 200
    last_id = client.get(f"/api/listings/{HOST_LISTING_ID}/photos").json()[0]["id"]
    assert client.delete(f"/api/listings/{HOST_LISTING_ID}/photos/{last_id}", headers=HOST).status_code == 400

    # Upload second image independently
    up2 = client.post("/api/uploads", headers=HOST, files={"file": ("second.webp", png2, "image/webp")})
    assert up2.status_code == 201


def test_s3_storage_adapter_configuration(client, monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.setenv("S3_BUCKET", "my-airbnb-media")
    monkeypatch.setenv("S3_REGION", "ap-south-1")
    monkeypatch.setenv("S3_ACCESS_KEY_ID", "AKIATEST")
    monkeypatch.setenv("S3_SECRET_ACCESS_KEY", "secret-test-key")
    monkeypatch.setenv("S3_PUBLIC_BASE_URL", "https://cdn.example.com")

    png = _make_image_bytes("PNG", color=(40, 80, 120))
    with (
        patch("app.services.storage.httpx.put") as mock_put,
        patch("app.services.storage.httpx.head") as mock_head,
    ):
        mock_put.return_value.status_code = 200
        mock_put.return_value.raise_for_status = lambda: None
        mock_head.return_value.status_code = 200

        res = client.post("/api/uploads", headers=HOST, files={"file": ("s3.png", png, "image/png")})
        assert res.status_code == 201
        body = res.json()
        assert body["url"].startswith("https://cdn.example.com/listings/")
        assert body["url"].endswith(".png")
        assert mock_put.called
