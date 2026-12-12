"""SQLAlchemy engine/session setup and non-destructive SQLite schema helpers."""

import os
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'airbnb.db'}")

engine = create_engine(
    DATABASE_URL,
    # FastAPI may serve a request on a different thread than the one that opened the connection.
    connect_args={"check_same_thread": False, "timeout": 15.0},
)


@event.listens_for(engine, "connect")
def _configure_sqlite_connection(dbapi_connection, _record) -> None:
    # SQLite ignores FOREIGN KEY constraints unless set per connection.
    # WAL + busy_timeout allow concurrent readers and serialized write transactions across connections.
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def immediate_write_session(bind) -> Iterator[Session]:
    """Open a dedicated SQLite BEGIN IMMEDIATE write transaction.

    Acquires SQLite's RESERVED write lock before running availability SELECTs so
    two concurrent connections cannot both pass the availability check and double-book.
    Note: SQLite serializes all writers file-wide; multi-host/multi-worker deployments
    on Postgres would replace this with row locks or an exclusion constraint.
    """
    with bind.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        tx_db = Session(bind=conn, autoflush=False, expire_on_commit=False)
        try:
            yield tx_db
            tx_db.flush()
            conn.exec_driver_sql("COMMIT")
        except Exception:
            if conn.connection.in_transaction:
                conn.exec_driver_sql("ROLLBACK")
            raise
        finally:
            tx_db.close()


def ensure_sqlite_schema(bind=engine) -> None:
    """Create missing tables and safely migrate all legacy tables without data loss."""
    Base.metadata.create_all(bind)
    _ensure_bookings_schema(bind)
    _ensure_notifications_schema(bind)
    _ensure_listing_photos_schema(bind)
    _ensure_listings_schema(bind)


def _ensure_bookings_schema(bind=engine) -> None:
    with bind.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        table_sql = conn.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='bookings'"
        ).scalar()
        if not table_sql:
            return
        cols = {
            row[1]
            for row in conn.exec_driver_sql("PRAGMA table_info(bookings)").fetchall()
        }
        needs_migration = (
            "'pending'" not in table_sql
            or "'completed'" not in table_sql
            or "confirmed_at" not in cols
            or "cancelled_at" not in cols
            or "cancellation_reason" not in cols
        )
        if not needs_migration:
            return

        # Standard SQLite non-destructive table rebuild: preserves all existing rows and IDs.
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            conn.exec_driver_sql(
                """
                CREATE TABLE bookings_new (
                    id INTEGER NOT NULL PRIMARY KEY,
                    listing_id INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
                    guest_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    check_in DATE NOT NULL,
                    check_out DATE NOT NULL,
                    guests INTEGER NOT NULL,
                    status VARCHAR(20) NOT NULL DEFAULT 'confirmed',
                    nightly_price INTEGER NOT NULL,
                    nights INTEGER NOT NULL,
                    cleaning_fee INTEGER NOT NULL,
                    service_fee INTEGER NOT NULL,
                    taxes INTEGER NOT NULL,
                    total_price INTEGER NOT NULL,
                    created_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL,
                    confirmed_at DATETIME,
                    cancelled_at DATETIME,
                    cancellation_reason VARCHAR(500),
                    CONSTRAINT ck_booking_dates_order CHECK (check_out > check_in),
                    CONSTRAINT ck_booking_guests_positive CHECK (guests >= 1),
                    CONSTRAINT ck_booking_status CHECK (status IN ('pending', 'confirmed', 'cancelled', 'completed'))
                )
                """
            )
            confirmed_expr = "confirmed_at" if "confirmed_at" in cols else "CASE WHEN status IN ('confirmed', 'completed') THEN created_at ELSE NULL END"
            cancelled_expr = "cancelled_at" if "cancelled_at" in cols else "NULL"
            reason_expr = "cancellation_reason" if "cancellation_reason" in cols else "NULL"
            conn.exec_driver_sql(
                f"""
                INSERT INTO bookings_new (
                    id, listing_id, guest_id, check_in, check_out, guests, status,
                    nightly_price, nights, cleaning_fee, service_fee, taxes, total_price,
                    created_at, confirmed_at, cancelled_at, cancellation_reason
                )
                SELECT
                    id, listing_id, guest_id, check_in, check_out, guests, status,
                    nightly_price, nights, cleaning_fee, service_fee, taxes, total_price,
                    created_at, {confirmed_expr}, {cancelled_expr}, {reason_expr}
                FROM bookings
                """
            )
            conn.exec_driver_sql("DROP TABLE bookings")
            conn.exec_driver_sql("ALTER TABLE bookings_new RENAME TO bookings")
            conn.exec_driver_sql("CREATE INDEX ix_bookings_guest_id ON bookings (guest_id)")
            conn.exec_driver_sql(
                "CREATE INDEX ix_bookings_listing_dates ON bookings (listing_id, check_in, check_out)"
            )
            conn.exec_driver_sql("COMMIT")
        except Exception:
            if conn.connection.in_transaction:
                conn.exec_driver_sql("ROLLBACK")
            raise
        finally:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")


def _ensure_listings_schema(bind=engine) -> None:
    """Safely add is_active to listings table while preserving existing records."""
    with bind.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        cols = {
            row[1]
            for row in conn.exec_driver_sql("PRAGMA table_info(listings)").fetchall()
        }
        if not cols or "is_active" in cols:
            return
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            conn.exec_driver_sql("ALTER TABLE listings ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT 1")
            conn.exec_driver_sql("COMMIT")
        except Exception:
            if conn.connection.in_transaction:
                conn.exec_driver_sql("ROLLBACK")
            raise


def _ensure_listing_photos_schema(bind=engine) -> None:
    """Add Phase 4 listing_photos metadata columns safely while preserving existing rows."""
    with bind.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        cols = {
            row[1]
            for row in conn.exec_driver_sql("PRAGMA table_info(listing_photos)").fetchall()
        }
        if not cols:
            return
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            if "storage_key" not in cols:
                conn.exec_driver_sql("ALTER TABLE listing_photos ADD COLUMN storage_key VARCHAR(255)")
                conn.exec_driver_sql(
                    "UPDATE listing_photos SET storage_key = substr(url, 10) WHERE url LIKE '/uploads/%'"
                )
            if "is_cover" not in cols:
                conn.exec_driver_sql("ALTER TABLE listing_photos ADD COLUMN is_cover BOOLEAN NOT NULL DEFAULT 0")
                conn.exec_driver_sql("UPDATE listing_photos SET is_cover = CASE WHEN position = 0 THEN 1 ELSE 0 END")
            if "created_at" not in cols:
                conn.exec_driver_sql("ALTER TABLE listing_photos ADD COLUMN created_at DATETIME")
                conn.exec_driver_sql(
                    "UPDATE listing_photos SET created_at = CURRENT_TIMESTAMP WHERE created_at IS NULL"
                )
            conn.exec_driver_sql("COMMIT")
        except Exception:
            if conn.connection.in_transaction:
                conn.exec_driver_sql("ROLLBACK")
            raise


def _ensure_notifications_schema(bind=engine) -> None:
    """Migrate legacy notifications columns (kind/booking_id) to type/related_booking_id safely."""
    with bind.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        cols = {
            row[1]
            for row in conn.exec_driver_sql("PRAGMA table_info(notifications)").fetchall()
        }
        if not cols:
            return
        has_legacy = "kind" in cols or "booking_id" in cols
        missing_target = "type" not in cols or "related_booking_id" not in cols
        uq_exists = conn.exec_driver_sql(
            "SELECT 1 FROM sqlite_master WHERE type='index' AND name='uq_notifications_user_type_booking'"
        ).scalar()
        if not has_legacy and not missing_target and uq_exists:
            return

        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            if has_legacy or missing_target:
                conn.exec_driver_sql(
                    """
                    CREATE TABLE notifications_new (
                        id INTEGER NOT NULL PRIMARY KEY,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        title VARCHAR(160) NOT NULL,
                        message TEXT NOT NULL,
                        type VARCHAR(40) NOT NULL,
                        related_booking_id INTEGER REFERENCES bookings(id) ON DELETE CASCADE,
                        is_read BOOLEAN NOT NULL DEFAULT 0,
                        created_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL
                    )
                    """
                )
                type_col = "type" if "type" in cols else "kind"
                booking_col = "related_booking_id" if "related_booking_id" in cols else "booking_id"
                conn.exec_driver_sql(
                    f"""
                    INSERT INTO notifications_new (
                        id, user_id, title, message, type, related_booking_id, is_read, created_at
                    )
                    SELECT
                        id, user_id, title, message, {type_col}, {booking_col}, is_read, created_at
                    FROM notifications
                    """
                )
                conn.exec_driver_sql("DROP TABLE notifications")
                conn.exec_driver_sql("ALTER TABLE notifications_new RENAME TO notifications")
                conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_notifications_user_id ON notifications (user_id)")
                conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_notifications_type ON notifications (type)")
                conn.exec_driver_sql(
                    "CREATE INDEX IF NOT EXISTS ix_notifications_related_booking_id ON notifications (related_booking_id)"
                )
                conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_notifications_is_read ON notifications (is_read)")
                conn.exec_driver_sql(
                    "CREATE INDEX IF NOT EXISTS ix_notifications_user_read ON notifications (user_id, is_read)"
                )
            conn.exec_driver_sql(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS uq_notifications_user_type_booking
                ON notifications (user_id, type, related_booking_id)
                WHERE related_booking_id IS NOT NULL
                """
            )
            conn.exec_driver_sql("COMMIT")
        except Exception:
            if conn.connection.in_transaction:
                conn.exec_driver_sql("ROLLBACK")
            raise
        finally:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
