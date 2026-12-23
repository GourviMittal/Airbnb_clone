# Airbnb — Full-Stack Accommodation Marketplace

A full-stack vacation rental marketplace inspired by **Airbnb** (`Homes`), built with **Next.js (TypeScript)**, **FastAPI (SQLAlchemy + Pydantic)**, and **SQLite**.

Guests can search stays across India by destination, dates, guest capacity, price range, property type, amenities, and minimum rating; inspect galleries, interactive Leaflet maps, live availability calendars, and verified reviews; complete a two-step mock checkout; track upcoming/completed/cancelled stays in **My Trips**; curate **Wishlists**; and receive persistent **Notifications**. Guests can click **Become a host** to log in, sign up, or upgrade to a host account, unlocking **Host your house** with full property CRUD, drag-and-drop photo management, reservation actions, availability calendar blocking, and live revenue/occupancy analytics.

> All seeded users, listings, and payments are demonstration data. Authentication uses a centralized `X-User-Id` demo header designed so swapping to JWT or OAuth requires changing only the dependency layer.

---

## Contents

1. [Features](#features)
2. [Tech Stack](#tech-stack)
3. [Architecture Overview](#architecture-overview)
4. [Key Design Choices (Engineering & Interview Notes)](#key-design-choices-engineering--interview-notes)
5. [Database Schema](#database-schema)
6. [API Reference](#api-reference)
7. [Local Setup](#local-setup)
8. [Demo Accounts](#demo-accounts)
9. [Tests & Verification](#tests--verification)
10. [Storage & Deployment](#storage--deployment)
11. [Assumptions & Trade-offs](#assumptions--trade-offs)

---

## Features

- **Home & Multi-Criteria Search (`/`):**
  - Expanding navbar search pill (`Anywhere` · `Anytime` · `Add guests`) synced to URL query parameters (`src/lib/search.ts`).
  - Category icon strip, destination autocomplete, price histogram & range inputs, property type toggles, bedroom/bed/bathroom steppers, amenity filters, and minimum rating filter.
  - Interactive **Leaflet** map synchronized with visible results and price-pin popups (`Show map` toggle).
  - Server-side paginated listing grid (`page`, `page_size`) with infinite scroll fallback and card photo carousels.
- **Listing Detail (`/rooms/[id]`):**
  - 5-photo mosaic hero, full-screen photo tour lightbox, host profile with Superhost badge, amenity modal, embedded location map, rating breakdown across 6 Airbnb sub-categories, paginated reviews, and sticky booking calculator.
- **End-to-End Booking & Mock Checkout (`/book/[id]`, `/trips`, `/trips/[id]`):**
  - Exclusive checkout date enforcement with instant availability quotes (`/api/listings/{id}/quote`).
  - Two-step mock checkout: creates a `pending` booking and confirms it via mock card confirmation (`POST /api/bookings/{id}/confirm`), transitioning status to `confirmed` and immediately blocking dates.
  - **My Trips** grouped into upcoming/current stays, completed stays (with eligible post-stay review submission), and cancelled history.
- **Role-Based Host Access (`/become-a-host` & `/hosting/*`):**
  - Guests see **Become a host** in the navbar, user menu, and mobile profile page; `/become-a-host` provides **Log in as Host**, **Sign up as Host**, and **Upgrade current account to Host**.
  - All `/hosting/*` pages are guarded by `HostGate` (`frontend/src/app/hosting/layout.tsx`) so only host accounts see **Host your house** and hosting tools.
  - Hosts get a live KPI dashboard (`/hosting`), 9-step listing creation & editing wizard (`ListingWizard`), drag-and-drop multi-photo manager (`PhotoManager`), active/paused search visibility toggle (`/hosting/listings`), reservation confirm/cancel controls, and availability calendar date blocking (`/hosting/calendar`).
- **Persistent Notifications & Wishlists:**
  - SQLite-backed notification feed (`NotificationsBell`) triggered automatically for guest/host booking confirmations, cancellations, status updates, and submitted reviews.
  - Persistent per-user favourites (`/wishlists`) and deterministic initials-based circular avatars (`Avatar.tsx`) across every profile touchpoint.

---

## Tech Stack

| Layer | Technologies |
|---|---|
| **Frontend** | Next.js `16.3.8` (App Router), React `19.2.8`, TypeScript `5`, Tailwind CSS `v4`, `lucide-react`, `date-fns`, `leaflet` + `react-leaflet` (OpenStreetMap / CARTO tiles) |
| **Backend** | Python `3.12+`, FastAPI `0.142.2`, SQLAlchemy `2.1.3` ORM, Pydantic `v2` (`2.13.5`), Uvicorn `0.54.0`, Pillow `12.1.0`, `python-multipart` |
| **Database** | SQLite with `WAL` journal mode, enforced `PRAGMA foreign_keys=ON`, `CHECK` / `UNIQUE` constraints, and composite indexes |
| **Testing** | Backend: `pytest` + `httpx` / FastAPI `TestClient`; Frontend: Vitest + React Testing Library + `jsdom`, Playwright E2E, ESLint, `tsc --noEmit` |
| **Deployment** | Vercel (frontend) & Render (`render.yaml`, backend) |

---

## Architecture Overview

```mermaid
flowchart LR
  subgraph Client["Next.js Frontend (frontend/src)"]
    UI["Pages & Components\nHome · Rooms · Checkout · Trips · Become a Host · Hosting"]
    Ctx["Context Providers\nSessionProvider · WishlistProvider · ToastProvider · ThemeProvider"]
    Api["Typed API Client (src/lib/api.ts)\nSends X-User-Id header & normalizes errors"]
  end

  subgraph Backend["FastAPI Backend (backend/app)"]
    Auth["Central Auth & Role Guards (deps.py)\ncurrent_user · require_guest · require_host"]
    Routers["HTTP Routers (/api/*)\nlistings · bookings · host · reviews · wishlist · notifications · meta"]
    Services["Domain Services (services/)\navailability · pricing · ratings · notifications · storage · clock"]
    Ser["Shared Serializers (serializers.py)\nConsistent ORM → Pydantic payloads"]
    Orm["SQLAlchemy Models (models.py)"]
  end

  Db[("SQLite\nairbnb.db (WAL)")]
  Media["Media Adapter\nLocal Disk (/uploads) or S3"]

  UI --- Ctx
  UI --> Api
  Api -- "JSON / multipart + X-User-Id" --> Auth
  Auth --> Routers
  Routers --> Services
  Routers --> Ser
  Services --> Orm
  Ser --> Orm
  Orm --> Db
  Services --> Media
```

### Codebase Layout

- **`backend/app/`**
  - `main.py` — FastAPI app factory, CORS config, global `IntegrityError` (`409`) and `Exception` (`500`) JSON handlers, router registration, lifespan auto-seeding when DB is empty.
  - `database.py` — SQLite engine, `PRAGMA foreign_keys=ON` / `journal_mode=WAL` / `busy_timeout=5000`, `immediate_write_session()` write-lock context manager, non-destructive schema upgrades (`ensure_sqlite_schema`).
  - `deps.py` — Central authentication & role verification dependencies.
  - `models.py` / `schemas.py` / `serializers.py` — ORM tables, strict Pydantic input/output validators, and shared DTO serializers.
  - `services/` — Business rules extracted from HTTP routers (`availability.py`, `pricing.py`, `ratings.py`, `notifications.py`, `storage.py`, `clock.py`).
  - `routers/` — `listings.py`, `bookings.py`, `host.py`, `reviews.py`, `wishlist.py`, `notifications.py`, `meta.py`.
- **`frontend/src/`**
  - `app/` — Route pages (`/`, `/rooms/[id]`, `/book/[id]`, `/trips`, `/trips/[id]`, `/wishlists`, `/become-a-host`, `/hosting`, `/hosting/listings`, `/hosting/listings/new`, `/hosting/listings/[id]/edit`, `/hosting/calendar`, `/account`, `/messages`, `/help`).
  - `components/` — Modular domain folders (`home/`, `listing/`, `hosting/`, `trips/`, `layout/`, `common/`, `providers/`).
  - `lib/` — Typed fetch client (`api.ts`), domain interfaces (`types.ts`), URL query state codec (`search.ts`), formatting (`format.ts`), city presets (`cities.ts`).

---

## Key Design Choices (Engineering & Interview Notes)

### 1. Half-Open Date Intervals `[check_in, check_out)`
Bookings and host calendar blocks represent **occupied nights**, not inclusive calendar days, so `check_out` is exclusive (`CHECK (check_out > check_in)` in SQLite).
- Two ranges overlap **if and only if**:
  ```sql
  existing.check_in < requested.check_out AND existing.check_out > requested.check_in
  ```
- **Why it matters:** A guest checking out on **Dec 18** (`15 → 18`) vacates before the next guest checks in on **Dec 18** (`18 → 21`). Both queries (`has_booking_overlap`, `unavailable_listing_ids` for search filtering) live in one module (`app/services/availability.py`) backed by the composite index `ix_bookings_listing_dates(listing_id, check_in, check_out)`.
- Only `BLOCKING_STATUSES = ("pending", "confirmed")` reserve inventory; cancelled bookings (`status = 'cancelled'`) remain in the table for trip/audit history without blocking dates.

### 2. Concurrency Protection with SQLite `BEGIN IMMEDIATE`
Running an availability `SELECT` followed by an `INSERT` in default deferred transactions creates a classic check-then-act race: two simultaneous requests can both observe zero conflicts and double-book the same dates.
- `immediate_write_session()` (`app/database.py`) opens an explicit SQLite `BEGIN IMMEDIATE` transaction before reading availability in `POST /api/bookings`, `POST /api/bookings/{id}/confirm`, `POST /api/host/reservations/{id}/confirm`, and `POST /api/host/listings/{id}/blocked-dates`.
- `BEGIN IMMEDIATE` acquires SQLite's database-wide write lock upfront (with `PRAGMA busy_timeout=5000`), serializing competing writes across connections and threads so the second transaction sees the committed booking and returns `HTTP 409 Conflict`.
- **Scaling trade-off:** SQLite serializes writers file-wide on a single node; migrating to PostgreSQL in multi-worker production would replace `BEGIN IMMEDIATE` with `SELECT ... FOR UPDATE` or a native `daterange` GiST `EXCLUDE USING gist` constraint.

### 3. Server-Side Decimal Pricing & Booking Price Snapshots
Client-supplied totals are never accepted or stored.
- Both `GET /api/listings/{id}/quote` and `POST /api/bookings` call `quote_stay()` (`app/services/pricing.py`) using Python's `Decimal` (`ROUND_HALF_UP`) over integer INR amounts:
  - `subtotal = nightly_price * nights`
  - `service_fee = round(subtotal * 0.14)` (14% guest fee)
  - `taxes = round((subtotal + cleaning_fee) * 0.12)` (12% GST approximation)
  - `total = subtotal + cleaning_fee + service_fee + taxes`
- Every `Booking` row persists `nightly_price`, `nights`, `cleaning_fee`, `service_fee`, `taxes`, and `total_price` as an immutable snapshot at booking time. Host price updates or cancellations later never alter past receipts or historical dashboard earnings.

### 4. On-Read Grouped Rating Aggregations (Zero Drift, No N+1)
Listings do not store cached `avg_rating` or `review_count` columns that could go stale when reviews are added.
- `listing_ratings(db, listing_ids)` (`app/services/ratings.py`) executes a single `SELECT listing_id, AVG(rating), COUNT(id) ... GROUP BY listing_id WHERE listing_id IN (...)` query for all listings on a page.
- `host_stats(db, host_ids)` computes Superhost status (`>= 4.8` average across `>= 5` reviews) in one grouped join across each host's listings.
- Listing detail pages fetch 6 sub-rating averages (`category_breakdown`) and star counts (`rating_distribution`) with two aggregate SQL queries rather than loading all review rows into memory.

### 5. Centralized `X-User-Id` Demo Auth & Role Isolation
Authentication is simplified for demo switching without sacrificing backend authorization hygiene:
- Every protected route declares `CurrentUser`, `CurrentGuest`, or `CurrentHost` from `app/deps.py`, which parses `X-User-Id` in one place, verifies the user exists (`401` on missing/invalid/unknown IDs), and enforces `is_host` (`403` when a guest calls `/api/host/*` or listing edits).
- Resource handlers still enforce **object-level ownership** (`listing.host_id == host.id`, `booking.guest_id == user.id`, `notification.user_id == user.id`).
- Upgrading to JWT/session-cookie auth only requires replacing `_resolve_user` in `deps.py` and the auth client in `frontend/src/lib/api.ts`.

---

## Database Schema

Foreign keys are enforced on every connection (`PRAGMA foreign_keys=ON`). All tables and constraints are defined in `backend/app/models.py`:

```mermaid
erDiagram
  USERS ||--o{ LISTINGS : hosts
  USERS ||--o{ BOOKINGS : books
  USERS ||--o{ REVIEWS : authors
  USERS ||--o{ WISHLIST_ITEMS : saves
  USERS ||--o{ NOTIFICATIONS : receives
  USERS ||--o{ UPLOADED_ASSETS : owns
  CATEGORIES ||--o{ LISTINGS : groups
  LISTINGS ||--o{ LISTING_PHOTOS : gallery
  LISTINGS ||--o{ LISTING_BLOCKED_DATES : manual_blocks
  LISTINGS }o--o{ AMENITIES : "listing_amenities"
  LISTINGS ||--o{ BOOKINGS : reservations
  LISTINGS ||--o{ REVIEWS : feedback
  LISTINGS ||--o{ WISHLIST_ITEMS : wishlisted
  BOOKINGS ||--o| REVIEWS : "verified_review (0..1)"
  BOOKINGS ||--o{ NOTIFICATIONS : triggers

  USERS {
    int id PK
    string name
    string email UK
    string avatar_url "nullable (UI renders initials)"
    text bio
    string location
    bool is_host
    datetime created_at
  }

  CATEGORIES {
    int id PK
    string slug UK
    string name
    string icon
  }

  AMENITIES {
    int id PK
    string name UK
    string icon
    string group
  }

  LISTINGS {
    int id PK
    int host_id FK
    int category_id FK "nullable"
    string title
    text description
    string property_type
    string city
    string state
    string country
    float latitude
    float longitude
    int price_per_night "CHECK > 0"
    int cleaning_fee
    int max_guests "CHECK >= 1"
    int bedrooms
    int beds
    int bathrooms
    bool is_active
    datetime created_at
    datetime updated_at
    datetime deleted_at "soft delete"
  }

  LISTING_PHOTOS {
    int id PK
    int listing_id FK
    string url
    string storage_key "nullable"
    int position "display order"
    bool is_cover
    datetime created_at
  }

  LISTING_BLOCKED_DATES {
    int id PK
    int listing_id FK
    date start_date
    date end_date "CHECK > start_date"
    string reason "nullable"
    datetime created_at
  }

  UPLOADED_ASSETS {
    int id PK
    int user_id FK
    string storage_key
    string url
    string sha256 "UNIQUE(user_id, sha256)"
    string content_type
    int size_bytes
    datetime created_at
  }

  BOOKINGS {
    int id PK
    int listing_id FK
    int guest_id FK
    date check_in
    date check_out "CHECK > check_in"
    int guests "CHECK >= 1"
    string status "pending | confirmed | cancelled | completed"
    int nightly_price
    int nights
    int cleaning_fee
    int service_fee
    int taxes
    int total_price
    datetime created_at
    datetime confirmed_at
    datetime cancelled_at
    string cancellation_reason
  }

  NOTIFICATIONS {
    int id PK
    int user_id FK
    string title
    text message
    string type
    int related_booking_id FK "nullable"
    bool is_read
    datetime created_at
  }

  REVIEWS {
    int id PK
    int listing_id FK
    int author_id FK
    int booking_id FK "UNIQUE"
    int rating "CHECK 1..5"
    int cleanliness
    int accuracy
    int check_in
    int communication
    int location
    int value
    text comment
    datetime created_at
  }

  WISHLIST_ITEMS {
    int id PK
    int user_id FK
    int listing_id FK "UNIQUE(user_id, listing_id)"
    datetime created_at
  }
```

---

## API Reference

Base prefix: `/api` (OpenAPI / Swagger UI at `/docs`). Endpoints marked 🔒 require `X-User-Id`.

| Group | Method & Endpoint | Behavior |
|---|---|---|
| **Auth & Users** | `GET /users`, `GET /users/me` 🔒 | List demo users; return active authenticated user |
| | `POST /auth/host/login` | Log in as existing host by email (`403` for guest email, `404` if missing) |
| | `POST /auth/host/signup` | Create new host (`is_host=True`, `201 Created`, `409` on duplicate email) |
| | `POST /auth/host/become` 🔒 | Upgrade active guest account to `is_host=True` |
| **Listings & Search** | `GET /listings` | Search & paginate (`location`, `check_in`, `check_out`, `guests`, `category`, `min_price`, `max_price`, `property_type[]`, `amenity[]`, `min_bedrooms`, `min_beds`, `min_bathrooms`, `min_rating`, `page`, `page_size`) |
| | `GET /listings/{id}` | Full property detail, ordered photos, amenities, host stats, ratings breakdown |
| | `GET /listings/{id}/unavailable`, `GET /listings/{id}/quote` | Blocked date ranges (`[check_in, check_out)`) and server-side price quote |
| | `POST /listings` 🔒, `PUT /listings/{id}` 🔒, `DELETE /listings/{id}` 🔒 | Create listing, owner-only update, owner-only soft-delete (`409` if upcoming bookings) |
| **Listing Photos** | `GET/POST /listings/{id}/photos` 🔒, `POST .../photos/upload` 🔒, `PATCH .../photos/reorder` 🔒, `PATCH .../photos/{pid}/cover` 🔒, `DELETE .../photos/{pid}` 🔒 | Upload, attach external URL, reorder gallery, promote cover photo, remove photo |
| **Bookings** | `POST /bookings` 🔒, `POST /bookings/{id}/confirm` 🔒 | Create reservation (`pending` or `confirmed`) under `BEGIN IMMEDIATE`; confirm mock payment |
| | `GET /bookings/me` 🔒, `GET /bookings/cancellations` 🔒, `GET /bookings/{id}` 🔒 | Guest trips, cancellation history, single reservation (guest or property host only) |
| | `POST /bookings/{id}/cancel` 🔒 | Eligible guest cancellation releasing dates and notifying both guest and host |
| **Host Tools** | `GET /host/dashboard` 🔒 | Live SQLite revenue, monthly earnings, 30-day occupancy %, and stay metrics |
| | `GET /host/listings` 🔒, `PATCH /host/listings/{id}/status` 🔒 | Host listings with bookings/earnings summary and active/paused toggle |
| | `GET /host/reservations` 🔒, `POST /host/reservations/{id}/confirm` 🔒, `POST /host/reservations/{id}/cancel` 🔒 | Reservations across owned listings plus host confirm/cancel actions |
| | `GET /host/listings/{id}/calendar` 🔒, `POST/DELETE /host/listings/{id}/blocked-dates` 🔒 | Property calendar and manual host blocks (`409` if colliding with reservations) |
| **Reviews** | `GET /listings/{id}/reviews`, `POST /reviews` 🔒 | Paginated listing reviews; submit verified post-stay review (`403` for non-guest or self-review, `409` duplicate) |
| **Wishlists** | `GET /wishlist` 🔒, `GET /wishlist/ids` 🔒, `PUT/DELETE /wishlist/{listing_id}` 🔒 | Manage saved properties idempotently |
| **Notifications** | `GET /notifications` 🔒, `GET /notifications/unread-count` 🔒, `PATCH /notifications/{id}/read` 🔒, `PATCH /notifications/read-all` 🔒, `DELETE /notifications/{id}` 🔒 | Per-user notification feed, unread count, read toggles, and delete |
| **Uploads & Meta** | `POST /uploads` 🔒, `GET /uploads/{filename}` | Validated image upload (`JPEG`/`PNG`/`WEBP`) and safe local file serving |
| | `GET /categories`, `GET /amenities`, `GET /health` | Categories, amenities, and health check |

---

## Local Setup

### Prerequisites
- **Python 3.12+**
- **Node.js 20+** and `npm`

### 1. Backend (`http://127.0.0.1:8000`)

**Windows (PowerShell):**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python -m app.seed --reset   # optional: empty DBs also seed automatically on startup
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**macOS / Linux:**
```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m app.seed --reset
uvicorn app.main:app --reload --port 8000
```

> Interactive Swagger API docs: `http://127.0.0.1:8000/docs`.

### 2. Frontend (`http://localhost:3000`)

In a second terminal:
```bash
cd frontend
npm install
cp .env.example .env.local   # Windows PowerShell: Copy-Item .env.example .env.local
npm run dev
```

`.env.example` sets `NEXT_PUBLIC_API_URL=http://localhost:8000`.

---

## Demo Accounts

Switch accounts anytime using the top-right **User Menu → Switch account (demo)** (or `/account` on mobile), or log in / sign up on `/become-a-host`:

| Role | Account | Notes |
|---|---|---|
| **Guest (default)** | **Olivia Bennett** (`olivia@example.com`) | Seeded with upcoming trips, a completed stay ready to review, and a cancelled trip |
| **Host (Superhost)** | **Maya Deshmukh** (`maya@example.com`) | Hosts 8 Goa properties with active and historical reservations |
| **Other Users** | 5 additional hosts (`Kabir Kulkarni`, `Lakshmi Menon`, `Raghav Rathore`, `Nandini Rao`, `Siddharth Negi`) & 7 additional guests (`Ethan Carter`, `Sophia Miller`, `Noah Wilson`, `Zara Krishnan`, `Daniel Park`, `Amara Okafor`, `Tariq Hussain`) | Every user has a unique deterministic initials badge |

---

## Tests & Verification

### Backend (`pytest`)
Each test run spins up an isolated temporary SQLite file so `backend/data/airbnb.db` is never modified:

```bash
cd backend
pytest -q
```

Test suites (`backend/tests/`):
- `test_api.py` — End-to-end REST search, listing CRUD, bookings, reviews, wishlists.
- `test_security_validation.py` — Unauthenticated `401`, role & ownership `403`, payload validation `422`, upload spoofing `415`, wishlist isolation, and `/api/auth/host/*` tests.
- `test_booking_engine.py` — Boundary dates, overlap `409`, multi-thread concurrent booking lock check, server-side Decimal pricing & snapshots, cancellation restoration, persistence across engine restarts.
- `test_notifications.py` — Booking/review/cancellation events, per-user isolation, duplicate prevention, unread counts.
- `test_photo_management.py` — Magic-byte format checks, size limits, SHA-256 deduplication, path traversal blocking, cover/reorder persistence.
- `test_host_dashboard.py` — SQLite KPI calculations, active/paused toggles, reservation lifecycle actions, manual calendar blocking.
- `test_wishlist_reviews_search.py` — Filtered search + date exclusion, duplicate wishlist guard, post-stay review eligibility.
- `test_startup_and_details.py` — Lifespan auto-seeding and detail aggregations.

### Frontend (`Vitest`, `TypeScript`, `ESLint`, `Playwright`)

```bash
cd frontend
npx tsc --noEmit   # TypeScript compiler check
npm run lint       # ESLint
npm test           # Vitest + React Testing Library (3 suites)
npm run build      # Production build check
npm run test:e2e   # Playwright headless Chrome journeys (A, B, C, D on isolated ports 3001/8001)
```

---

## Storage & Deployment

### Media Upload Configuration (`backend/`)
Uploaded property photos are checked by content with Pillow (`JPEG`, `PNG`, `WEBP` only), stored with generated UUID keys, and deduplicated per user via SHA-256 in `uploaded_assets`. Base64 blobs are never stored in SQLite.
- `STORAGE_BACKEND`: `"local"` (default) or `"s3"` (recommended on ephemeral cloud filesystems).
- `UPLOAD_DIR`: Local directory for uploaded files when `STORAGE_BACKEND=local` (defaults to `backend/data/uploads`).
- `MAX_UPLOAD_BYTES`: Max image size in bytes (defaults to `5242880` / 5 MiB).
- When `STORAGE_BACKEND=s3`: `S3_BUCKET`, `S3_REGION` (`us-east-1`), `S3_ENDPOINT_URL` (optional), `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_PUBLIC_BASE_URL` (optional), `S3_KEY_PREFIX` (`listings`).

### Cloud Hosting
- **Backend (Render via [`render.yaml`](./render.yaml)):** `rootDir: backend`, `pip install -r requirements.txt`, `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, health check `/api/health`, `CORS_ORIGINS` locked to the deployed frontend origin.
- **Frontend (Vercel):** `rootDir: frontend`, set `NEXT_PUBLIC_API_URL` to the deployed FastAPI URL.

---

## Assumptions & Trade-offs

- **Auth simplification:** Mock `X-User-Id` authentication allows seamless guest/host evaluation without password management while keeping authorization checks realistic on the server.
- **SQLite vs. Postgres:** SQLite keeps local setup zero-dependency and deploys anywhere with automatic startup seeding; switching to managed PostgreSQL only requires updating `DATABASE_URL` and adapting `immediate_write_session()`.
- **Time zone & currency:** Property coordinates and stays are centered in India, so past-date validation uses IST (`Asia/Kolkata`) and currency uses whole INR integers.
- **Policy constraints:** Stays are capped at `90` nights, hosts cannot book or review their own properties, and `max_guests` counts adults + children (infants and pets follow Airbnb's rule).
- **UI placeholders:** Real payment processing (validated mock card form in browser), in-app messaging, help centre articles, identity verification, language/currency selectors, and Experiences/Services tabs are intentional placeholders.
