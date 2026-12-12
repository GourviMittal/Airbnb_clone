import { expect, test, type Page } from "@playwright/test";

const API_URL = "http://127.0.0.1:8001";

// Valid 4x4 PNG bytes for real upload testing in Journey C.
const TINY_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAE0lEQVR4nGP8bxHDAANMcBZeDgBQXQGb4UU33QAAAABJRU5ErkJggg==",
  "base64",
);

async function switchAccount(page: Page, userName: string) {
  const menuBtn = page.getByRole("button", { name: "Main navigation menu" });
  await expect(menuBtn).toBeVisible();
  // Wait until SessionProvider finishes loading users (avatar replaces skeleton span)
  await expect(menuBtn.locator(".skeleton")).toHaveCount(0);
  await menuBtn.click();
  await expect(page.getByText(/Signed in as/i)).toBeVisible();
  const targetBtn = page.getByRole("button", { name: new RegExp(userName, "i") });
  await targetBtn.scrollIntoViewIfNeeded();
  await targetBtn.click();
}

async function pickFutureRange(page: Page, monthsAhead: number, startDay: number, endDay: number) {
  const nextBtn = page.getByRole("button", { name: "Next month" }).first();
  for (let i = 0; i < monthsAhead; i++) {
    await nextBtn.click();
  }
  const dayBtns = page.locator('button[aria-label*="202"]').filter({ hasText: new RegExp(`^${startDay}$`) });
  await dayBtns.first().click();
  const endBtns = page.locator('button[aria-label*="202"]').filter({ hasText: new RegExp(`^${endDay}$`) });
  await endBtns.first().click();
}

test("Journey A: Guest search, filter, availability calendar, checkout, and My Trips", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator('a[href^="/rooms/"]').first()).toBeVisible();

  // Search for Goa
  const whereInput = page.getByLabel("Where");
  await whereInput.click();
  await whereInput.fill("Goa");
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page).toHaveURL(/location=Goa/);

  // Apply Villa filter
  await page.getByRole("button", { name: /Filters/i }).click();
  await page.getByRole("button", { name: "Villa" }).click();
  const applyBtn = page.getByRole("button", { name: /Show .*place/i });
  await expect(applyBtn).toBeEnabled();
  await applyBtn.click();
  await expect(page).toHaveURL(/property_type=villa/);

  // Open first filtered listing
  await page.locator('a[href^="/rooms/"]').first().click();
  await expect(page).toHaveURL(/\/rooms\/\d+/);
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();

  // Select available dates 3 months ahead (days 10 to 13)
  await pickFutureRange(page, 3, 10, 13);
  await expect(page.getByText(/for 3 nights/i).first()).toBeVisible();
  await page.getByRole("button", { name: "Reserve" }).first().click();

  // Mock checkout flow
  await expect(page).toHaveURL(/\/book\/\d+/);
  await page.getByRole("button", { name: "Use demo card" }).click();
  await page.getByRole("button", { name: "Confirm and pay" }).click();

  // Confirmation page
  await expect(page).toHaveURL(/\/trips\/\d+\?confirmed=1/);
  await expect(page.getByRole("heading", { name: "Your reservation is confirmed" })).toBeVisible();

  // Verify persisted reservation in My Trips
  await page.goto("/trips");
  await expect(page.getByText("Upcoming reservations")).toBeVisible();
  await expect(page.getByText(/10–13/)).toBeVisible();
});

test("Journey B: Booking conflict rejection and date release after cancellation", async ({ page }) => {
  // Guest 1 (Olivia) books listing 3 for days 5..8, 4 months ahead
  await page.goto("/rooms/3");
  await pickFutureRange(page, 4, 5, 8);
  await page.getByRole("button", { name: "Reserve" }).first().click();
  await page.getByRole("button", { name: "Use demo card" }).click();
  await page.getByRole("button", { name: "Confirm and pay" }).click();
  await expect(page).toHaveURL(/\/trips\/\d+\?confirmed=1/);
  const tripUrl = page.url();

  // Extract booked check_in / check_out from the created trip via API
  const bookingId = Number(tripUrl.match(/\/trips\/(\d+)/)![1]);
  const bookingRes = await page.request.get(`${API_URL}/api/bookings/${bookingId}`, {
    headers: { "X-User-Id": "7" },
  });
  const booking = await bookingRes.json();

  // Guest 2 (Ethan, user 8) tries booking overlapping dates on listing 3 -> rejected with 409
  const overlapRes = await page.request.post(`${API_URL}/api/bookings`, {
    headers: { "X-User-Id": "8" },
    data: {
      listing_id: 3,
      check_in: booking.check_in,
      check_out: booking.check_out,
      guests: 2,
    },
  });
  expect(overlapRes.status()).toBe(409);

  // Also verify Guest 2 sees "Dates unavailable" on checkout URL for those dates
  await switchAccount(page, "Ethan Carter");
  await page.goto(`/book/3?check_in=${booking.check_in}&check_out=${booking.check_out}&adults=2`);
  await expect(page.getByRole("button", { name: "Dates unavailable" })).toBeDisabled();

  // Guest 1 (Olivia) cancels the first booking in My Trips UI (navigate off checkout header first)
  await page.goto(`/trips/${bookingId}`);
  await switchAccount(page, "Olivia Bennett");
  await page.goto(`/trips/${bookingId}`);
  await page.getByRole("button", { name: "Cancel reservation" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Cancel reservation" }).click();
  await expect(page.getByText("Cancelled").first()).toBeVisible();

  // Guest 2 can now book those exact dates via checkout UI
  await switchAccount(page, "Ethan Carter");
  await page.goto(`/book/3?check_in=${booking.check_in}&check_out=${booking.check_out}&adults=2`);
  await expect(page.getByRole("button", { name: "Confirm and pay" })).toBeEnabled();
  await page.getByRole("button", { name: "Use demo card" }).click();
  await page.getByRole("button", { name: "Confirm and pay" }).click();
  await expect(page).toHaveURL(/\/trips\/\d+\?confirmed=1/);
});

test("Journey C: Host creates listing with photo upload, edits, views dashboard, and deletes", async ({ page }) => {
  await page.goto("/");
  await switchAccount(page, "Maya Deshmukh");

  // Create new listing via wizard
  await page.goto("/hosting/listings/new");
  await page.getByRole("button", { name: "Villa" }).click();
  await page.getByRole("button", { name: "Next", exact: true }).click(); // -> category
  await page.getByRole("button", { name: "Next", exact: true }).click(); // -> location
  await page.getByRole("button", { name: "Next", exact: true }).click(); // -> basics
  await page.getByRole("button", { name: "Next", exact: true }).click(); // -> amenities
  await page.getByRole("button", { name: "Next", exact: true }).click(); // -> photos

  // Upload real PNG photo
  await page.locator('input[type="file"]').setInputFiles({
    name: "villa-cover.png",
    mimeType: "image/png",
    buffer: TINY_PNG,
  });
  await expect(page.getByText("Cover photo", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Next", exact: true }).click(); // -> details

  const textareas = page.locator("textarea");
  await textareas.nth(0).fill("E2E Sunset Villa in Assagao");
  await textareas.nth(1).fill("Spacious sunlit villa in Assagao with private garden and fast wifi.");
  await page.getByRole("button", { name: "Next", exact: true }).click(); // -> price
  await page.getByRole("button", { name: "Next", exact: true }).click(); // -> review

  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page).toHaveURL(/\/rooms\/\d+/);
  await expect(page.getByRole("heading", { name: "E2E Sunset Villa in Assagao" }).first()).toBeVisible();

  // Edit listing from Host Listings table
  await page.goto("/hosting/listings");
  const row = page.locator("tr", { hasText: "E2E Sunset Villa in Assagao" });
  await expect(row).toBeVisible();
  await row.getByRole("link", { name: "Edit listing" }).click();
  await expect(page).toHaveURL(/\/hosting\/listings\/\d+\/edit/);
  await page.getByRole("button", { name: "Save & exit" }).click();
  await expect(page).toHaveURL("/hosting/listings");

  // View Host Dashboard stats & reservations
  await page.goto("/hosting");
  await expect(page.getByText("Total confirmed revenue")).toBeVisible();
  await expect(page.getByText("Occupancy (next 30d)")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Reservations" })).toBeVisible();

  // Delete the newly created listing
  await page.goto("/hosting/listings");
  const targetRow = page.locator("tr", { hasText: "E2E Sunset Villa in Assagao" });
  await targetRow.getByRole("button", { name: "Delete listing" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
  await expect(page.locator("tr", { hasText: "E2E Sunset Villa in Assagao" })).toHaveCount(0);
});

test("Journey D: Security enforcement rejects unauthorized booking, listing, and cancellation access", async ({ page }) => {
  // Fetch Olivia's trips (user 7) to locate one of her bookings
  const tripsRes = await page.request.get(`${API_URL}/api/bookings/me`, {
    headers: { "X-User-Id": "7" },
  });
  expect(tripsRes.status()).toBe(200);
  const trips = await tripsRes.json();
  const upcoming = trips.find((t: { trip_status: string }) => t.trip_status === "upcoming");
  expect(upcoming).toBeTruthy();

  // 1. Another user (user 8) attempts to view Olivia's booking -> 403
  const viewOther = await page.request.get(`${API_URL}/api/bookings/${upcoming.id}`, {
    headers: { "X-User-Id": "8" },
  });
  expect(viewOther.status()).toBe(403);

  // 2. Another host (user 2) attempts to edit Maya's listing (id 2) -> 403
  const listing2 = await (await page.request.get(`${API_URL}/api/listings/2`)).json();
  const editOther = await page.request.put(`${API_URL}/api/listings/2`, {
    headers: { "X-User-Id": "2" },
    data: {
      title: "Unauthorized Edit Attempt",
      description: listing2.description,
      property_type: listing2.property_type,
      category_id: listing2.category?.id ?? null,
      city: listing2.city,
      state: listing2.state,
      country: listing2.country,
      latitude: listing2.latitude,
      longitude: listing2.longitude,
      price_per_night: listing2.price_per_night,
      cleaning_fee: listing2.cleaning_fee,
      max_guests: listing2.max_guests,
      bedrooms: listing2.bedrooms,
      beds: listing2.beds,
      bathrooms: listing2.bathrooms,
      amenity_ids: listing2.amenities.map((a: { id: number }) => a.id),
      photo_urls: listing2.photos.map((p: { url: string }) => p.url),
    },
  });
  expect(editOther.status()).toBe(403);

  // 3. Another user (user 8) attempts unauthorized cancellation of Olivia's booking -> 403
  const cancelOther = await page.request.post(`${API_URL}/api/bookings/${upcoming.id}/cancel`, {
    headers: { "X-User-Id": "8" },
  });
  expect(cancelOther.status()).toBe(403);

  // 4. Guest attempts host dashboard access -> 403; unauthenticated -> 401
  expect((await page.request.get(`${API_URL}/api/host/dashboard`, { headers: { "X-User-Id": "7" } })).status()).toBe(403);
  expect((await page.request.get(`${API_URL}/api/bookings/me`)).status()).toBe(401);
});
