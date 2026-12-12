import tempfile

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app import database, seed
from app.main import app
from app.models import Listing, User


def test_backend_startup_lifespan_seeds_empty_isolated_db(monkeypatch):
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        db_url = f"sqlite:///{tmp.name}"

    isolated_engine = create_engine(db_url, connect_args={"check_same_thread": False})
    isolated_session = sessionmaker(bind=isolated_engine, autoflush=False, expire_on_commit=False)

    monkeypatch.setattr(database, "engine", isolated_engine)
    monkeypatch.setattr(database, "SessionLocal", isolated_session)
    monkeypatch.setattr(seed, "engine", isolated_engine)
    monkeypatch.setattr(seed, "SessionLocal", isolated_session)

    with TestClient(app) as startup_client:
        health = startup_client.get("/api/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}

        users = startup_client.get("/api/users").json()
        categories = startup_client.get("/api/categories").json()
        amenities = startup_client.get("/api/amenities").json()
        listings = startup_client.get("/api/listings").json()

        assert len(users) >= 10
        assert len(categories) >= 10
        assert len(amenities) >= 15
        assert listings["total"] > 20

    with isolated_session() as db:
        assert len(db.scalars(select(User)).all()) == len(users)
        assert len(db.scalars(select(Listing)).all()) == listings["total"]

    isolated_engine.dispose()


def test_listing_detail_structure_and_lookup_endpoints(client):
    detail = client.get("/api/listings/1")
    assert detail.status_code == 200
    body = detail.json()
    assert body["id"] == 1
    assert len(body["photos"]) >= 1
    assert body["photos"][0]["is_cover"] is True
    assert len(body["amenities"]) >= 1
    assert "is_superhost" in body["host"]
    assert "rating_breakdown" in body and "rating_distribution" in body
    assert client.get("/api/listings/999999").status_code == 404
