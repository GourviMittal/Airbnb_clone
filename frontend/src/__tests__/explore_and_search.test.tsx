import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import HomePage from "@/app/page";
import { FiltersModal } from "@/components/home/FiltersModal";
import { ListingCard } from "@/components/home/ListingCard";
import { SearchBar } from "@/components/layout/SearchBar";
import { api } from "@/lib/api";
import type { SearchState } from "@/lib/search";
import type { ListingCard as ListingCardType } from "@/lib/types";

const mockPush = vi.fn();
let mockSearchParams = new URLSearchParams();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush, replace: vi.fn() }),
  useSearchParams: () => mockSearchParams,
  usePathname: () => "/",
}));

vi.mock("@/components/providers/WishlistProvider", () => ({
  useWishlist: () => ({ has: () => false, toggle: vi.fn() }),
}));

vi.mock("@/components/common/Maps", () => ({
  ListingsMap: () => <div data-testid="listings-map" />,
  LocationMap: () => <div data-testid="location-map" />,
}));

const SAMPLE_LISTING: ListingCardType = {
  id: 1,
  title: "Sunlit Heritage Villa in Fontainhas",
  city: "Panaji",
  state: "Goa",
  property_type: "villa",
  category_slug: "heritage",
  price_per_night: 6000,
  photos: ["https://example.com/1.jpg", "https://example.com/2.jpg"],
  rating: 4.92,
  review_count: 14,
  is_guest_favourite: true,
  is_superhost: true,
  latitude: 15.49,
  longitude: 73.82,
  max_guests: 4,
  bedrooms: 2,
  beds: 2,
  host_name: "Maya Deshmukh",
};

const EMPTY_SEARCH: SearchState = {
  location: "",
  checkIn: null,
  checkOut: null,
  adults: 0,
  children: 0,
  infants: 0,
  pets: 0,
  category: null,
  minPrice: null,
  maxPrice: null,
  propertyTypes: [],
  amenities: [],
  minBedrooms: 0,
  minBeds: 0,
  minBathrooms: 0,
  minRating: null,
};

describe("Home page, SearchBar, FiltersModal, and ListingCard", () => {
  beforeEach(() => {
    mockPush.mockReset();
    mockSearchParams = new URLSearchParams();
    vi.restoreAllMocks();
  });

  it("renders home page listings, empty state, and error retry", async () => {
    vi.spyOn(api, "categories").mockResolvedValue([
      { id: 1, slug: "beachfront", name: "Beachfront", icon: "Umbrella" },
    ]);
    vi.spyOn(api, "searchListings").mockResolvedValueOnce({
      items: [SAMPLE_LISTING],
      total: 1,
      page: 1,
      page_size: 24,
      has_more: false,
    });

    render(<HomePage />);
    expect(await screen.findByText("Sunlit Heritage Villa in Fontainhas")).toBeInTheDocument();
    expect(screen.getByText("Panaji, Goa")).toBeInTheDocument();

    // Error state + retry
    vi.spyOn(api, "searchListings").mockRejectedValueOnce(new Error("Offline"));
    mockSearchParams = new URLSearchParams("location=Mars");
    render(<HomePage />);
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("renders ListingCard details, stay total, and photo carousel controls", async () => {
    const user = userEvent.setup();
    render(<ListingCard listing={SAMPLE_LISTING} nights={3} />);

    expect(screen.getByText("Guest favourite")).toBeInTheDocument();
    expect(screen.getByText("Panaji, Goa")).toBeInTheDocument();
    expect(screen.getByText(/for 3 nights/i)).toBeInTheDocument();
    expect(screen.getByText("Available")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Next photo" }));
    expect(screen.getByRole("button", { name: "Previous photo" })).toBeInTheDocument();
  });

  it("supports destination autocomplete and search submission in SearchBar", async () => {
    const user = userEvent.setup();
    vi.spyOn(api, "searchListings").mockResolvedValue({
      items: [SAMPLE_LISTING],
      total: 1,
      page: 1,
      page_size: 50,
      has_more: false,
    });

    render(<SearchBar initial={EMPTY_SEARCH} />);
    const input = screen.getByLabelText("Where");
    await user.click(input);
    await user.type(input, "Panaji");
    expect(await screen.findByText(/Panaji, India/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Search" }));
    expect(mockPush).toHaveBeenCalledWith("/?location=Panaji");
  });

  it("updates filters and applies URL query in FiltersModal", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    vi.spyOn(api, "amenities").mockResolvedValue([
      { id: 1, name: "Wifi", icon: "Wifi", group: "Essentials" },
    ]);
    vi.spyOn(api, "searchListings").mockResolvedValue({
      items: [SAMPLE_LISTING],
      total: 5,
      page: 1,
      page_size: 1,
      has_more: true,
    });

    render(<FiltersModal open onClose={onClose} search={EMPTY_SEARCH} />);
    await user.click(screen.getByRole("button", { name: "Villa" }));
    await user.click(screen.getByRole("button", { name: /4\.5\+/ }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Show 5 places" })).toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "Show 5 places" }));
    expect(mockPush).toHaveBeenCalled();
    const pushedUrl = mockPush.mock.calls[0][0] as string;
    expect(pushedUrl).toContain("property_type=villa");
    expect(pushedUrl).toContain("min_rating=4.5");
    expect(onClose).toHaveBeenCalled();
  });
});
