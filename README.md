# Airbnb — Full-Stack Marketplace Clone

A full-stack accommodation marketplace modeled after Airbnb's **Homes** experience. Users can explore and filter stays by location, dates, guests, category, price, amenities, and rating; inspect photo galleries, interactive maps, availability calendars, and verified reviews; complete an end-to-end booking with mock checkout; manage trips and wishlists; receive persistent real-time notifications; and create, upload photos for, and manage properties as a host.

> All seeded listings, users, bookings, and reviews are sample data. Payments, messaging, and account switching use simplified demo workflows suitable for local evaluation and deployment.

---

## Table of Contents

1. [Core Features](#core-features)
2. [Tech Stack](#tech-stack)
3. [Architecture Overview](#architecture-overview)
4. [Database Schema](#database-schema)
5. [API Overview](#api-overview)
6. [Setup Instructions](#setup-instructions)
7. [Demo Accounts](#demo-accounts)
8. [Testing & Quality Checks](#testing--quality-checks)
9. [Storage & Deployment](#storage--deployment)
10. [Assumptions & Trade-offs](#assumptions--trade-offs)

---

## Core Features

- **Home & Search (`/`):** Responsive listing grid with multi-photo carousels, category bar, destination autocomplete, interactive date-range & guest selectors, multi-criteria filters modal (price histogram, property type, bedrooms/beds/bathrooms, amenities, minimum rating), interactive Leaflet map with live price markers, skeleton loading states, and server-side pagination / infinite scroll.
- **Listing Details (`/rooms/[id]`):** 5-photo hero mosaic, full-screen photo tour modal, host summary card with Superhost badge, amenities breakdown, interactive Leaflet location map, verified reviews with category sub-scores and rating distribution, live availability calendar, and sticky booking quote widget.
- **Booking & Checkout Flow (`/book/[id]`, `/trips`, `/trips/[id]`):**
  - Exclusive checkout dates (`check_in < existing.check_out AND check_out > existing.check_in`) allowing back-to-back check-out/check-in boundaries.
  - Decimal-safe server-side pricing with nightly subtotal, cleaning fee, 14% service fee, and 12% GST approximation saved as an immutable price snapshot on the booking.
  - Two-step mock checkout (pending reservation → mock card confirmation → confirmation page & My Trips).
  - Guest and host cancellation with automatic date release, refund summary, and preserved cancellation history.
- **Host Experience (`/hosting`, `/hosting/listings`, `/hosting/listings/new`, `/hosting/listings/[id]/edit`, `/hosting/calendar`):**
  - Live SQLite-backed KPIs (active listings, reservations, upcoming check-ins/outs, completed/cancelled counts, confirmed revenue, monthly earnings, 30-day occupancy).
  - 9-step "Host your home" listing wizard for creating and editing listings (`property_type`, `category`, `location` + map pin, capacity, amenities, photo upload/URL management, title, description, pricing).
  - Multi-photo manager with drag-and-drop image upload, upload progress bar, URL attach, reordering, and cover selection.
  - Active/paused listing visibility toggle, soft-delete protection against upcoming bookings, and host availability calendar with manual date-blocking (preventing blocks over confirmed stays).
- **Persistent Notifications:** SQLite-backed notification center in the navbar (`NotificationsBell`) with unread badge, mark-as-read, mark-all-read, delete, deep links to reservations, duplicate-event prevention, and immediate UI toast feedback.
- **Wishlists & Verified Reviews (`/wishlists`):** Persistent favourites with duplicate prevention; post-stay reviews restricted to completed bookings (one per booking, host self-reviews blocked).
- **Deterministic Initials Avatars & Responsive UI:** Clean circular initials avatars (`Avatar.tsx`) with deterministic pastel color assignment across every host and guest view, light/dark theme toggle, and mobile bottom navigation.

---

## Tech Stack

| Layer | Technologies |
|---|---|
| **Frontend** | Next.js 16.3.8 (App Router, React 19, TypeScript 5), Tailwind CSS v4, `date-fns`, `lucide-react`, Leaflet + `react-leaflet` (OpenStreetMap / CARTO tiles) |
| **Backend** | Python 3.12+, FastAPI (`0.142.2`), SQLAlchemy (`2.1.3`), Pydantic (`2.13.5`), Uvicorn (`0.54.0`), Pillow (`12.1.0`), `python-multipart` |
| **Database** | SQLite with WAL mode (`PRAGMA journal_mode=WAL`), enforced foreign keys (`PRAGMA foreign_keys=ON`), `CHECK` / `UNIQUE` constraints, and targeted composite indexes |
| **Testing** | Backend: `pytest` + `httpx` / FastAPI `TestClient`; Frontend: Vitest + React Testing Library + `jsdom`, ESLint, TypeScript `tsc`, Playwright E2E |
| **Deployment** | Frontend on Vercel, Backend on Render (`render.yaml`) |

---

## Architecture Overview

```mermaid
flowchart LR
  subgraph Client["Frontend (Next.js App Router)"]
    Pages["Pages & Components\nExplore · Room · Checkout · Trips · Hosting"]
    Providers["Context Providers\nSession · Wishlist · Toast · Theme"]
    ApiClient["Typed API Client (src/lib/api.ts)\nAttaches X-User-Id & maps API errors"]
  end

  subgraph Server["Backend (FastAPI)"]
    Deps["Central Auth & Role Deps\n(app/deps.py)"]
    Routers["Routers (/api/*)\nlistings · bookings · host\nreviews · wishlist · notifications · meta"]
    Services["Domain Services\navailability · pricing · ratings\nnotifications · storage · clock"]
    Serializers["ORM Serializers\n(app/serializers.py)"]
    Models["SQLAlchemy ORM Models\n(app/models.py)"]
  end

  DB[("SQLite\nairbnb.db (WAL)")]
  Uploads["Image Storage\nLocal Disk (/uploads) or S3"]

  Pages --- Providers
  Pages --> ApiClient
  ApiClient -- "HTTP/JSON + X-User-Id" --> Deps
  Deps --> Routers
  Routers --> Services
  Routers --> Serializers
  Services --> Models
  Serializers --> Models
  Models --> DB
  Services --> Uploads
```

### Repository Structure

```text
.
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI app factory, lifespan seeding, CORS, global error handlers
│   │   ├── database.py          # Engine, WAL/FK pragmas, BEGIN IMMEDIATE helper, safe SQLite migrations
│   │   ├── deps.py              # Central identity resolution (X-User-Id) & role guards (Guest / Host)
│   │   ├── models.py            # SQLAlchemy ORM schema & constraints
│   │   ├── schemas.py           # Strict Pydantic v2 request/response contracts & validators
│   │   ├── serializers.py       # Shared ORM → Pydantic converters
│   │   ├── seed.py              # Idempotent relative-date database seeder (--reset supported)
│   │   ├── seed_data.py         # Seeded categories, amenities, hosts, guests, and 44 listings
│   │   ├── routers/             # listings, bookings, host, notifications, reviews, wishlist, meta
│   │   └── services/            # availability, pricing, ratings, notifications, storage, clock
│   └── tests/                   # 8 pytest integration/security/concurrency test modules
├── frontend/
│   ├── e2e/                     # Playwright end-to-end journeys (Guest, Conflict, Host, Security)
│   └── src/
│       ├── app/                 # Next.js App Router pages (/, /rooms/[id], /book/[id], /trips, /hosting/*, /wishlists, /account, /messages, /help)
│       ├── components/          # home/, listing/, hosting/, trips/, layout/, common/, providers/
│       ├── lib/                 # api.ts, types.ts, search.ts, format.ts, cities.ts
│       └── __tests__/           # Vitest unit/component test suites
├── render.yaml                  # Render Blueprint for backend deployment
└── README.md
```

### Key Architectural Patterns

- **Centralized Identity & Ownership Guards:** Every authenticated endpoint resolves the user via `app/deps.py` (`CurrentUser`, `CurrentGuest`, `CurrentHost`). Resource handlers always verify ownership (`listing.host_id == host.id`, `booking.guest_id == user.id`, `notification.user_id == user.id`) before reading or mutating records.
- **URL-Driven Search State:** Filters, dates, guests, and category selections synchronize with query parameters (`src/lib/search.ts`), keeping results shareable and refresh-safe.
- **Transactional Concurrency Control:** Booking creation, confirmation, and host date blocking execute inside SQLite `BEGIN IMMEDIATE` write transactions (`immediate_write_session`), acquiring the write lock prior to overlap `SELECT` queries so simultaneous requests cannot double-book overlapping dates (`HTTP 409`).
- **Validated Media Pipeline:** Uploaded images are verified by content (magic bytes + Pillow `Image.verify()`), restricted to `JPEG` / `PNG` / `WEBP` within `MAX_UPLOAD_BYTES`, deduplicated per user by SHA-256 in `uploaded_assets`, and written with UUID keys through a pluggable `LocalStorageAdapter` or `S3StorageAdapter`.

---

## Database Schema

All application data persists in SQLite (`backend/data/airbnb.db` by default). Foreign keys are enforced on every connection (`PRAGMA foreign_keys=ON`).

```mermaid
erDiagram
  USERS ||--o{ LISTINGS : hosts
  USERS ||--o{ BOOKINGS : makes
  USERS ||--o{ REVIEWS : writes
  USERS ||--o{ WISHLIST_ITEMS : saves
  USERS ||--o{ NOTIFICATIONS : receives
  USERS ||--o{ UPLOADED_ASSETS : uploads
  CATEGORIES ||--o{ LISTINGS : categorizes
  LISTINGS ||--o{ LISTING_PHOTOS : has
  LISTINGS ||--o{ LISTING_BLOCKED_DATES : blocks
  LISTINGS }o--o{ AMENITIES : "listing_amenities"
  LISTINGS ||--o{ BOOKINGS : receives
  LISTINGS ||--o{ REVIEWS : receives
  LISTINGS ||--o{ WISHLIST_ITEMS : saved_in
  BOOKINGS ||--o| REVIEWS : reviewed_by
  BOOKINGS ||--o{ NOTIFICATIONS : triggers

  USERS {
    int id PK
    string name
    string email UK
    string avatar_url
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
    int category_id FK
    string title
    text description
    string property_type
    string city
    string state
    string country
    float latitude
    float longitude
    int price_per_night
    int cleaning_fee
    int max_guests
    int bedrooms
    int beds
    int bathrooms
    bool is_active
    datetime created_at
    datetime updated_at
    datetime deleted_at
  }

  LISTING_PHOTOS {
    int id PK
    int listing_id FK
    string url
    string storage_key
    int position
    bool is_cover
    datetime created_at
  }

  LISTING_BLOCKED_DATES {
    int id PK
    int listing_id FK
    date start_date
    date end_date
    string reason
    datetime created_at
  }

  UPLOADED_ASSETS {
    int id PK
    int user_id FK
    string storage_key
    string url
    string sha256
    string content_type
    int size_bytes
    datetime created_at
  }

  BOOKINGS {
    int id PK
    int listing_id FK
    int guest_id FK
    date check_in
    date check_out
    int guests
    string status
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
    int related_booking_id FK
    bool is_read
    datetime created_at
  }

  REVIEWS {
    int id PK
    int listing_id FK
    int author_id FK
    int booking_id FK UK
    int rating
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
    int listing_id FK
    datetime created_at
  }
```

### Schema Design Highlights

- **Single User Identity with Role Flag:** `users.is_host` denotes host capability without splitting guest and host accounts into separate tables; publishing a first listing promotes a user to host while preserving existing relationships.
- **Half-Open Reservation Ranges `[check_in, check_out)`:** Enforced via `CHECK (check_out > check_in)` and indexed on `(listing_id, check_in, check_out)` so adjacent stays (`Dec 15–18` and `Dec 18–21`) succeed cleanly.
- **Historical Financial Snapshots:** `bookings` stores `nightly_price`, `nights`, `cleaning_fee`, `service_fee`, `taxes`, and `total_price` as whole-rupee integers at booking time so later listing edits never alter receipts or past revenue.
- **Soft-Deleted Listings & Preserved Cancellations:** Listings set `deleted_at` (blocked with `HTTP 409` if upcoming stays exist) and cancelled bookings transition `status` to `'cancelled'` rather than deleting rows, preserving trip history and auditability.
- **Verified Single-Review & Duplicate Guards:** `reviews.booking_id` is `UNIQUE` (`rating BETWEEN 1 AND 5`), `wishlist_items` enforces `UNIQUE (user_id, listing_id)`, `uploaded_assets` enforces `UNIQUE (user_id, sha256)`, and `notifications` uses a partial unique index `(user_id, type, related_booking_id)` where `related_booking_id IS NOT NULL` to prevent duplicate alerts.

---

## API Overview

Base URL: `/api` (interactive OpenAPI / Swagger UI at `/docs`). Endpoints marked 🔒 require the `X-User-Id` header.

| Domain | Method & Path | Description |
|---|---|---|
| **Listings** | `GET /listings` | Search & filter by `location`, dates (`check_in`, `check_out`), `guests`, `category`, price range, `property_type[]`, `amenity[]`, bedrooms/beds/bathrooms, `min_rating`, paginated (`page`, `page_size`) |
| | `GET /listings/{id}` | Full listing details, photos, amenities, host Superhost profile, category breakdown & rating distribution |
| | `GET /listings/{id}/unavailable` | Upcoming blocked `[check_in, check_out)` ranges (confirmed bookings + host blocks) |
| | `GET /listings/{id}/quote` | Availability flag & decimal-safe price breakdown for a date range and guest count |
| | `POST /listings` 🔒 | Create listing (also marks user as host) |
| | `PUT /listings/{id}` 🔒 | Update listing details, amenities, and photos (owner only) |
| | `DELETE /listings/{id}` 🔒 | Soft-delete listing (`409` if upcoming reservations exist) |
| | `GET/POST /listings/{id}/photos` 🔒, `POST .../photos/upload` 🔒, `PATCH .../photos/reorder` 🔒, `PATCH .../photos/{photo_id}/cover` 🔒, `DELETE .../photos/{photo_id}` 🔒 | Full photo attachment, upload, reorder, cover selection, and deletion (owner only) |
| **Bookings** | `POST /bookings` 🔒 | Create booking (`pending` if `confirm_payment=false`, or immediate `confirmed`) under `BEGIN IMMEDIATE` transaction |
| | `POST /bookings/{id}/confirm` 🔒 | Confirm mock payment on pending booking |
| | `GET /bookings/me` 🔒, `GET /bookings/cancellations` 🔒, `GET /bookings/{id}` 🔒 | Guest trip list, cancellation history, and booking detail (guest or listing host only) |
| | `POST /bookings/{id}/cancel` 🔒 | Cancel eligible booking, restore date availability, and notify guest & host |
| **Host** | `GET /host/dashboard` 🔒 | Live SQLite revenue, monthly earnings, occupancy %, and reservation counters |
| | `GET /host/listings` 🔒, `PATCH /host/listings/{id}/status` 🔒 | Host property list with earnings & active/paused toggle |
| | `GET /host/reservations` 🔒, `POST /host/reservations/{id}/confirm` 🔒, `POST /host/reservations/{id}/cancel` 🔒 | Reservation management and host confirm/cancel actions |
| | `GET /host/listings/{id}/calendar` 🔒, `POST/DELETE /host/listings/{id}/blocked-dates` 🔒 | Availability calendar and manual date blocks (conflict-protected) |
| **Reviews** | `GET /listings/{id}/reviews`, `POST /reviews` 🔒 | Paginated listing reviews & completed-stay review submission |
| **Wishlists** | `GET /wishlist` 🔒, `GET /wishlist/ids` 🔒, `PUT/DELETE /wishlist/{listing_id}` 🔒 | Save, list, and remove favourite properties |
| **Notifications** | `GET /notifications` 🔒, `GET /notifications/unread-count` 🔒, `PATCH /notifications/{id}/read` 🔒, `PATCH /notifications/read-all` 🔒, `DELETE /notifications/{id}` 🔒 | Persistent per-user notification feed and read-state management |
| **Uploads & Meta** | `POST /uploads` 🔒, `GET /uploads/{filename}` | Validated image upload & safe local file serving |
| | `GET /users`, `GET /users/me` 🔒, `GET /categories`, `GET /amenities`, `GET /health` | Seeded account list, active user, categories, amenities, and health check |

---

## Setup Instructions

### Prerequisites

- **Python 3.12+**
- **Node.js 20+** and `npm`

### 1. Start the Backend (`http://127.0.0.1:8000`)

**Windows (PowerShell):**

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python -m app.seed --reset   # optional: auto-seeds when DB is empty
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**macOS / Linux:**

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m app.seed --reset   # optional: auto-seeds when DB is empty
uvicorn app.main:app --reload --port 8000
```

> Swagger API documentation is available at `http://127.0.0.1:8000/docs`.

### 2. Start the Frontend (`http://localhost:3000`)

In a second terminal:

```bash
cd frontend
npm install
cp .env.example .env.local   # sets NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```

On Windows PowerShell, use `Copy-Item .env.example .env.local` instead of `cp`.

---

## Demo Accounts

Switch accounts anytime using the top-right **User Menu → Switch account (demo)** (or `/account` on mobile):

| Role | Default / Featured Account | Notes |
|---|---|---|
| **Guest (default)** | **Olivia Bennett** (`olivia@example.com`) | Seeded with upcoming reservations, a completed stay eligible for review, and a cancelled trip |
| **Host (Superhost)** | **Maya Deshmukh** (`maya@example.com`) | Owns 8 properties in Goa with active & past reservations |
| **Additional Demo Users** | 5 more hosts (`Kabir Kulkarni`, `Lakshmi Menon`, `Raghav Rathore`, `Nandini Rao`, `Siddharth Negi`) & 7 more guests (`Ethan Carter`, `Sophia Miller`, `Noah Wilson`, `Zara Krishnan`, `Daniel Park`, `Amara Okafor`, `Tariq Hussain`) | Every user has a unique deterministic initials avatar |

---

## Testing & Quality Checks

### Backend Tests (`pytest`)

Uses isolated temporary SQLite databases (never modifies `backend/data/airbnb.db`):

```bash
cd backend
pytest -q
```

Covers security & role authorization, input validation, booking overlap & concurrency, pricing snapshots, notifications, photo upload validation, host dashboard analytics, wishlists, reviews, and search/filtering (`test_api.py`, `test_booking_engine.py`, `test_host_dashboard.py`, `test_notifications.py`, `test_photo_management.py`, `test_security_validation.py`, `test_startup_and_details.py`, `test_wishlist_reviews_search.py`).

### Frontend Checks & Unit Tests

```bash
cd frontend
npx tsc --noEmit   # TypeScript type check
npm run lint       # ESLint
npm test           # Vitest + React Testing Library suites
npm run build      # Production Next.js build
```

### End-to-End Tests (Playwright)

Stop any dev server on port 3000 first or let Playwright spawn isolated test servers (`8001` / `3001` with a temporary DB):

```bash
cd frontend
npm run test:e2e
```

Covers Guest search/booking (`Journey A`), booking conflict & cancellation date release (`Journey B`), Host listing CRUD + image upload (`Journey C`), and authorization security (`Journey D`).

---

## Storage & Deployment

### Image Storage Configuration (`backend/`)

- `STORAGE_BACKEND`: `"local"` (default) or `"s3"` (recommended on ephemeral hosts like Render free tier).
- `UPLOAD_DIR`: Local upload path when `STORAGE_BACKEND=local` (defaults to `backend/data/uploads`).
- `MAX_UPLOAD_BYTES`: Maximum file size in bytes (defaults to `5242880` = 5 MiB).
- When `STORAGE_BACKEND=s3` (AWS S3, Cloudflare R2, MinIO, etc.):
  - `S3_BUCKET` (required)
  - `S3_REGION` (default `us-east-1`)
  - `S3_ENDPOINT_URL` (optional custom S3-compatible endpoint)
  - `S3_ACCESS_KEY_ID` (required)
  - `S3_SECRET_ACCESS_KEY` (required)
  - `S3_PUBLIC_BASE_URL` (optional CDN/public base URL)
  - `S3_KEY_PREFIX` (default `listings`)

### Cloud Deployment

- **Backend (Render via [`render.yaml`](./render.yaml)):** Set `rootDir: backend`, build `pip install -r requirements.txt`, start `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, health check `/api/health`, and configure `CORS_ORIGINS` to your deployed frontend origin.
- **Frontend (Vercel):** Set root directory to `frontend` and configure `NEXT_PUBLIC_API_URL` to your deployed backend URL.

---

## Assumptions & Trade-offs

- **Simplified Demo Authentication:** Instead of passwords/JWT cookies, the frontend sends the active account ID in `X-User-Id`, and `deps.current_user` validates existence and role centrally in FastAPI. Replacing this with JWT/OAuth requires changing only `backend/app/deps.py` and `SessionProvider.tsx`.
- **Single-Node SQLite Concurrency:** SQLite `WAL` mode + `BEGIN IMMEDIATE` serializes write transactions safely for single-instance deployment on SQLite. Scaling horizontally across multiple API worker hosts would require migrating `DATABASE_URL` to PostgreSQL with row-level locks (`SELECT ... FOR UPDATE`) or exclusion constraints.
- **Ephemeral Hosting Disk:** Free-tier Render disks reset on redeploy, so the backend automatically re-seeds when empty (`seed_if_empty()`). Production deployments should configure `STORAGE_BACKEND=s3` and a persistent disk or PostgreSQL database.
- **Currency, Taxes & Time Zone:** Prices are stored in whole INR integers to avoid floating-point rounding drift. Guest service fee is `14%` of nightly subtotal and taxes are `12%` of `subtotal + cleaning_fee` (rounded half-up via `Decimal`). Past-date checks and trip lifecycle statuses evaluate "today" in **IST (`Asia/Kolkata`)**.
- **Booking Policy:** Maximum stay length is 90 nights; check-in cannot be in the past; hosts cannot book or review their own properties; adults + children count toward `max_guests` while infants and pets do not.
- **Media & Placeholders:** Property photographs come from Unsplash URLs or user uploads; host and guest avatars use deterministic initials badges (`Avatar.tsx`) with zero external face APIs. In-app messaging, help centre, identity verification, language/currency picker, and payment card charging are UI placeholders/mocks.
