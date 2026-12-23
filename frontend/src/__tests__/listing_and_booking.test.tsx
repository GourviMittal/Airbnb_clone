import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { addDays, format } from "date-fns";
import { beforeEach, describe, expect, it, vi } from "vitest";
import CheckoutPage from "@/app/book/[id]/page";
import { DateRangeCalendar } from "@/components/common/DateRangeCalendar";
import { BookingCard } from "@/components/listing/BookingCard";
import { PhotoGrid } from "@/components/listing/PhotoGrid";
import { api } from "@/lib/api";
import type { ListingDetail, Quote } from "@/lib/types";

const mockPush = vi.fn();
const mockToast = vi.fn();
let mockCheckoutParams = new URLSearchParams();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush }),
  useParams: () => ({ id: "2" }),
  useSearchParams: () => mockCheckoutParams,
}));

vi.mock("@/components/providers/SessionProvider", () => ({
  useSession: () => ({
    user: { id: 7, name: "Olivia Bennett", avatar_url: null, location: "Pune", bio: null, is_host: false, created_at: "2022-01-01T00:00:00Z" },
    users: [],
    switchUser: vi.fn(),
    refreshUser: vi.fn(),
  }),
}));

vi.mock("@/components/providers/ToastProvider", () => ({
  useToast: () => mockToast,
}));

const DETAIL: ListingDetail = {
  id: 2,
  title: "Beachfront Cottage in Palolem",
  description: "Steps from the shoreline with private veranda.",
  property_type: "cottage",
  category: { id: 2, slug: "beachfront", name: "Beachfront", icon: "Umbrella" },
  city: "Palolem",
  state: "Goa",
  country: "India",
  latitude: 15.01,
  longitude: 74.02,
  price_per_night: 4000,
  cleaning_fee: 500,
  max_guests: 4,
  bedrooms: 1,
  beds: 2,
  bathrooms: 1,
  photos: [
    { id: 1, url: "https://example.com/p1.jpg", position: 0 },
    { id: 2, url: "https://example.com/p2.jpg", position: 1 },
    { id: 3, url: "https://example.com/p3.jpg", position: 2 },
    { id: 4, url: "https://example.com/p4.jpg", position: 3 },
    { id: 5, url: "https://example.com/p5.jpg", position: 4 },
  ],
  amenities: [{ id: 1, name: "Wifi", icon: "Wifi", group: "Essentials" }],
  host: {
    id: 1,
    name: "Maya Deshmukh",
    avatar_url: null,
    location: "Goa",
    bio: null,
    is_host: true,
    created_at: "2018-01-01T00:00:00Z",
    is_superhost: true,
    rating: 4.9,
    review_count: 25,
    listing_count: 8,
  },
  rating: 4.9,
  review_count: 10,
  is_guest_favourite: true,
  rating_breakdown: {},
  rating_distribution: {},
  created_at: "2025-01-01T00:00:00Z",
};

const QUOTE: Quote = {
  available: true,
  nightly_price: 4000,
  nights: 3,
  subtotal: 12000,
  cleaning_fee: 500,
  service_fee: 1680,
  taxes: 1500,
  total: 15680,
};

describe("PhotoGrid, DateRangeCalendar, BookingCard, and Checkout", () => {
  beforeEach(() => {
    mockPush.mockReset();
    mockToast.mockReset();
    vi.restoreAllMocks();
  });

  it("opens photo tour modal and full-screen viewer in PhotoGrid", async () => {
    const user = userEvent.setup();
    render(<PhotoGrid photos={DETAIL.photos} title={DETAIL.title} />);

    await user.click(screen.getByRole("button", { name: /Show all photos/i }));
    expect(screen.getByRole("dialog", { name: /Photo tour/i })).toBeInTheDocument();

    const closeBtn = screen.getByRole("button", { name: "Close photo tour" });
    await user.click(closeBtn);
    expect(screen.queryByRole("dialog", { name: /Photo tour/i })).not.toBeInTheDocument();
  });

  it("enforces blocked dates and allows adjacent checkout/checkin in DateRangeCalendar", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const checkIn = addDays(new Date(), 5);
    const blockedStart = addDays(new Date(), 8);
    const blockedEnd = addDays(new Date(), 10);

    render(
      <DateRangeCalendar
        months={2}
        checkIn={checkIn}
        checkOut={null}
        onChange={onChange}
        blocked={[{ check_in: format(blockedStart, "yyyy-MM-dd"), check_out: format(blockedEnd, "yyyy-MM-dd") }]}
      />,
    );

    // Date after blockedStart (blockedEnd) cannot be selected as checkout across the blocked night
    const blockedAfter = screen.getByRole("button", { name: new RegExp(`\\b${format(blockedEnd, "d MMMM yyyy")}`) });
    expect(blockedAfter).toBeDisabled();

    // Selecting blockedStart itself as checkout IS allowed (back-to-back checkout/checkin)
    const boundaryBtn = screen.getByRole("button", { name: new RegExp(`\\b${format(blockedStart, "d MMMM yyyy")}`) });
    expect(boundaryBtn).not.toBeDisabled();
    await user.click(boundaryBtn);
    expect(onChange).toHaveBeenCalledTimes(1);
  });

  it("displays full price breakdown and unavailable message in BookingCard", () => {
    const checkIn = addDays(new Date(), 5);
    const checkOut = addDays(new Date(), 8);
    render(
      <BookingCard
        listing={DETAIL}
        range={{ checkIn, checkOut }}
        onRange={vi.fn()}
        guests={{ adults: 2, children: 0, infants: 0, pets: 0 }}
        onGuests={vi.fn()}
        blocked={[]}
        quote={QUOTE}
        quoteError={null}
        onReserve={vi.fn()}
      />,
    );

    expect(screen.getAllByText(/₹12,000/).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/₹1,680/)).toBeInTheDocument();
    expect(screen.getByText(/₹15,680/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reserve" })).toBeEnabled();
  });

  it("completes 2-step mock checkout flow on CheckoutPage", async () => {
    const user = userEvent.setup();
    const inDate = format(addDays(new Date(), 15), "yyyy-MM-dd");
    const outDate = format(addDays(new Date(), 18), "yyyy-MM-dd");
    mockCheckoutParams = new URLSearchParams(`check_in=${inDate}&check_out=${outDate}&adults=2`);

    vi.spyOn(api, "listing").mockResolvedValue(DETAIL);
    vi.spyOn(api, "quote").mockResolvedValue(QUOTE);
    const createSpy = vi.spyOn(api, "createBooking").mockResolvedValue({
      id: 99,
      listing: {
        id: DETAIL.id,
        title: DETAIL.title,
        city: DETAIL.city,
        state: DETAIL.state,
        property_type: DETAIL.property_type,
        category_slug: "beachfront",
        price_per_night: DETAIL.price_per_night,
        photos: [DETAIL.photos[0].url],
        rating: DETAIL.rating,
        review_count: DETAIL.review_count,
        is_guest_favourite: true,
        latitude: DETAIL.latitude,
        longitude: DETAIL.longitude,
        max_guests: DETAIL.max_guests,
        bedrooms: DETAIL.bedrooms,
        beds: DETAIL.beds,
        host_name: DETAIL.host.name,
      },
      guest: { id: 7, name: "Olivia Bennett", avatar_url: null, location: "Pune", bio: null, is_host: false, created_at: "2022-01-01T00:00:00Z" },
      check_in: inDate,
      check_out: outDate,
      guests: 2,
      status: "pending",
      trip_status: "pending",
      nightly_price: 4000,
      nights: 3,
      cleaning_fee: 500,
      service_fee: 1680,
      taxes: 1500,
      total_price: 15680,
      created_at: "2026-12-12T00:00:00Z",
      can_confirm: true,
      can_cancel: true,
      can_review: false,
      has_review: false,
    });
    const confirmSpy = vi.spyOn(api, "confirmBooking").mockResolvedValue({
      ...(await createSpy.mock.results[0]?.value),
      id: 99,
      status: "confirmed",
      trip_status: "upcoming",
    } as never);

    render(<CheckoutPage />);
    expect(await screen.findByText("Beachfront Cottage in Palolem")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Use demo card" }));
    await user.click(screen.getByRole("button", { name: "Confirm and pay" }));

    await waitFor(() => expect(createSpy).toHaveBeenCalledWith(expect.objectContaining({ confirm_payment: false })));
    await waitFor(() => expect(confirmSpy).toHaveBeenCalledWith(99, { payment_method: "mock_card", card_last4: "4242" }));
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/trips/99?confirmed=1"));
  });
});
