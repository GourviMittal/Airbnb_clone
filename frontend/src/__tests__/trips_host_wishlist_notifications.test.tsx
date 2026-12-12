import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import BecomeAHostPage from "@/app/become-a-host/page";
import HostingTodayPage from "@/app/hosting/page";
import TripsPage from "@/app/trips/page";
import WishlistsPage from "@/app/wishlists/page";
import { Avatar, getAvatarTone, getInitials } from "@/components/common/Avatar";
import { HostGate } from "@/components/hosting/HostGate";
import { EMPTY_LISTING, ListingWizard } from "@/components/hosting/ListingWizard";
import { Header } from "@/components/layout/Header";
import { NotificationsBell } from "@/components/layout/NotificationsBell";
import { api } from "@/lib/api";
import type { Booking, HostDashboard, ListingCard, Notification, User } from "@/lib/types";

let activeUser: User = {
  id: 7,
  name: "Olivia Bennett",
  avatar_url: null,
  location: "Pune",
  bio: null,
  is_host: false,
  created_at: "2022-01-01T00:00:00Z",
};

const wishlistSet = new Set<number>([1]);
const mockToggle = vi.fn();

vi.mock("@/components/common/Maps", () => ({
  LocationMap: () => <div data-testid="location-map" />,
  ListingsMap: () => <div data-testid="listings-map" />,
}));

const mockPush = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush }),
  usePathname: () => "/trips",
  useSearchParams: () => new URLSearchParams(),
}));

const mockLoginAsUser = vi.fn((next: User) => {
  activeUser = next;
});

vi.mock("@/components/providers/SessionProvider", () => ({
  useSession: () => ({
    user: activeUser,
    users: [activeUser],
    switchUser: vi.fn(),
    loginAsUser: mockLoginAsUser,
    refreshUser: vi.fn(),
  }),
}));

vi.mock("@/components/providers/ToastProvider", () => ({
  useToast: () => vi.fn(),
}));

vi.mock("@/components/providers/WishlistProvider", () => ({
  useWishlist: () => ({ has: (id: number) => wishlistSet.has(id), toggle: mockToggle }),
}));

const CARD: ListingCard = {
  id: 1,
  title: "Sunlit Heritage Villa",
  city: "Panaji",
  state: "Goa",
  property_type: "villa",
  category_slug: "heritage",
  price_per_night: 6000,
  photos: ["https://example.com/1.jpg"],
  rating: 4.9,
  review_count: 12,
  is_guest_favourite: true,
  is_superhost: true,
  latitude: 15.49,
  longitude: 73.82,
  max_guests: 4,
  bedrooms: 2,
  beds: 2,
  host_name: "Maya Deshmukh",
};

const UPCOMING_TRIP: Booking = {
  id: 101,
  listing: CARD,
  guest: activeUser,
  check_in: "2027-02-10",
  check_out: "2027-02-13",
  guests: 2,
  status: "confirmed",
  trip_status: "upcoming",
  nightly_price: 6000,
  nights: 3,
  cleaning_fee: 500,
  service_fee: 2520,
  taxes: 2220,
  total_price: 23240,
  created_at: "2026-12-10T10:00:00Z",
  can_confirm: false,
  can_cancel: true,
  can_review: false,
  has_review: false,
};

describe("TripsPage, HostingTodayPage, WishlistsPage, and NotificationsBell", () => {
  beforeEach(() => {
    activeUser = { ...activeUser, id: 7, name: "Olivia Bennett", is_host: false };
    mockPush.mockReset();
    mockLoginAsUser.mockClear();
    wishlistSet.clear();
    wishlistSet.add(1);
    vi.restoreAllMocks();
  });

  it("renders My Trips with upcoming reservations and cancellation dialog", async () => {
    const user = userEvent.setup();
    vi.spyOn(api, "myTrips").mockResolvedValue([UPCOMING_TRIP]);

    render(<TripsPage />);
    expect(await screen.findByText("Upcoming reservations")).toBeInTheDocument();
    expect(screen.getByText("Panaji")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("dialog", { name: /Cancel reservation/i })).toBeInTheDocument();
  });

  it("renders Host dashboard metrics and reservations from API", async () => {
    activeUser = { ...activeUser, id: 1, name: "Maya Deshmukh", is_host: true };
    const dash: HostDashboard = {
      total_active_listings: 4,
      total_listings: 5,
      total_reservations: 12,
      upcoming_check_ins: 3,
      upcoming_check_outs: 4,
      current_stays: 1,
      completed_stays: 6,
      cancelled_reservations: 2,
      total_confirmed_revenue: 125000,
      monthly_earnings: 42000,
      occupancy_percentage: 36.5,
    };
    vi.spyOn(api, "hostDashboard").mockResolvedValue(dash);
    vi.spyOn(api, "hostReservations").mockResolvedValue([UPCOMING_TRIP]);
    vi.spyOn(api, "hostListings").mockResolvedValue([
      { listing: CARD, upcoming_bookings: 3, total_bookings: 10, earnings: 125000, is_active: true },
    ]);

    render(<HostingTodayPage />);
    expect(await screen.findByText("₹1,25,000")).toBeInTheDocument();
    expect(screen.getByText("36.5%")).toBeInTheDocument();
    expect(screen.getByText("4 / 5")).toBeInTheDocument();
    expect(screen.getByText("Sunlit Heritage Villa")).toBeInTheDocument();
  });

  it("renders Wishlists saved listings and empty screen", async () => {
    vi.spyOn(api, "wishlist").mockResolvedValueOnce([CARD]);
    const { unmount } = render(<WishlistsPage />);
    expect(await screen.findByText("1 saved stay")).toBeInTheDocument();
    expect(screen.getByText("Sunlit Heritage Villa")).toBeInTheDocument();
    unmount();

    wishlistSet.clear();
    vi.spyOn(api, "wishlist").mockResolvedValueOnce([]);
    render(<WishlistsPage />);
    expect(await screen.findByText("Create your first wishlist")).toBeInTheDocument();
  });

  it("renders NotificationsBell unread count, marks read, and deletes", async () => {
    const user = userEvent.setup();
    const notif: Notification = {
      id: 55,
      user_id: 7,
      title: "Booking confirmed",
      message: "Your stay at Sunlit Heritage Villa is confirmed.",
      type: "booking_confirmed",
      related_booking_id: 101,
      is_read: false,
      created_at: "2026-12-12T10:00:00Z",
    };

    vi.spyOn(api, "notificationUnreadCount").mockResolvedValue({ unread_count: 1 });
    vi.spyOn(api, "notifications").mockResolvedValue([notif]);
    const readSpy = vi.spyOn(api, "markNotificationRead").mockResolvedValue({ ...notif, is_read: true });
    const deleteSpy = vi.spyOn(api, "deleteNotification").mockResolvedValue(undefined);

    render(<NotificationsBell />);
    expect(await screen.findByTestId("unread-count")).toHaveTextContent("1");

    await user.click(screen.getByRole("button", { name: "Notifications" }));
    expect(await screen.findByText("Booking confirmed")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Mark as read" }));
    await waitFor(() => expect(readSpy).toHaveBeenCalledWith(55));

    await user.click(screen.getByRole("button", { name: "Delete notification" }));
    await waitFor(() => expect(deleteSpy).toHaveBeenCalledWith(55));
  });

  it("renders deterministic initials-only Avatar without photographs", () => {
    expect(getInitials("Olivia Bennett")).toBe("OB");
    expect(getInitials("Ethan Carter")).toBe("EC");
    expect(getInitials("Sophia Miller")).toBe("SM");
    expect(getInitials("Noah Wilson")).toBe("NW");

    const { container } = render(
      <div>
        <Avatar user={{ name: "Olivia Bennett", avatar_url: "https://example.com/ignored.jpg" }} size={44} />
        <Avatar name="Olivia Bennett" size={32} />
        <Avatar name="Ethan Carter" size={44} />
      </div>,
    );

    expect(container.querySelector("img")).toBeNull();
    expect(screen.getAllByText("OB")).toHaveLength(2);
    expect(screen.getByText("EC")).toBeInTheDocument();

    const avatars = screen.getAllByRole("img", { name: "Olivia Bennett" });
    expect(avatars[0].getAttribute("style")).toContain(avatars[1].style.backgroundColor);
    expect(getAvatarTone("Olivia Bennett")).toEqual(getAvatarTone("olivia bennett "));
    expect(getAvatarTone("Olivia Bennett").bg).not.toBe(getAvatarTone("Ethan Carter").bg);
  });

  it("allows a host to create a listing with location, amenities, photo URL, title, description, and price", { timeout: 15_000 }, async () => {
    const user = userEvent.setup();
    activeUser = { ...activeUser, id: 1, name: "Maya Deshmukh", is_host: true };
    vi.spyOn(api, "categories").mockResolvedValue([{ id: 1, slug: "beachfront", name: "Beachfront", icon: "Umbrella" }]);
    vi.spyOn(api, "amenities").mockResolvedValue([{ id: 10, name: "Wifi", icon: "Wifi", group: "Essentials" }]);
    const createSpy = vi.spyOn(api, "createListing").mockResolvedValue({
      id: 999,
      title: "Coastal Cliffside Villa",
      description: "Spacious whitewashed villa overlooking the sea with private garden.",
      property_type: "villa",
      category: { id: 1, slug: "beachfront", name: "Beachfront", icon: "Umbrella" },
      city: "Panaji",
      state: "Goa",
      country: "India",
      latitude: 15.49,
      longitude: 73.82,
      price_per_night: 8500,
      cleaning_fee: 500,
      max_guests: 4,
      bedrooms: 1,
      beds: 1,
      bathrooms: 1,
      photos: [{ id: 1, url: "https://images.unsplash.com/photo-1564013799919-ab600027ffc6", position: 0 }],
      amenities: [{ id: 10, name: "Wifi", icon: "Wifi", group: "Essentials" }],
      host: {
        id: 1,
        name: "Maya Deshmukh",
        avatar_url: null,
        location: "Goa, India",
        bio: null,
        is_host: true,
        created_at: "2016-01-10T00:00:00Z",
        is_superhost: true,
        rating: 4.9,
        review_count: 20,
        listing_count: 8,
      },
      rating: null,
      review_count: 0,
      is_guest_favourite: false,
      rating_breakdown: {},
      rating_distribution: {},
      created_at: "2026-12-12T00:00:00Z",
    });

    render(<ListingWizard initial={EMPTY_LISTING} />);

    // Type -> Category -> Location -> Basics -> Amenities
    await user.click(screen.getByRole("button", { name: "Villa" }));
    await user.click(screen.getByRole("button", { name: "Next" })); // category
    await user.click(await screen.findByRole("button", { name: "Beachfront" }));
    await user.click(screen.getByRole("button", { name: "Next" })); // location
    await user.clear(screen.getByLabelText("City"));
    await user.type(screen.getByLabelText("City"), "Panaji");
    await user.click(screen.getByRole("button", { name: "Next" })); // basics
    await user.click(screen.getByRole("button", { name: "Next" })); // amenities
    await user.click(await screen.findByRole("button", { name: "Wifi" }));
    await user.click(screen.getByRole("button", { name: "Next" })); // photos

    // Paste URL and click Next directly (auto-attaches pending photo URL)
    await user.type(screen.getByLabelText("Image URL"), "https://images.unsplash.com/photo-1564013799919-ab600027ffc6");
    await user.click(screen.getByRole("button", { name: "Next" })); // details

    const boxes = screen.getAllByRole("textbox");
    await user.type(boxes[0], "Coastal Cliffside Villa");
    await user.type(boxes[1], "Spacious whitewashed villa overlooking the sea with private garden.");
    await user.click(screen.getByRole("button", { name: "Next" })); // price

    const priceInput = screen.getByLabelText("Price per night");
    await user.clear(priceInput);
    await user.type(priceInput, "8500");
    await user.click(screen.getByRole("button", { name: "Next" })); // review

    await user.click(screen.getByRole("button", { name: "Publish" }));
    await waitFor(() =>
      expect(createSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          property_type: "villa",
          category_id: 1,
          city: "Panaji",
          amenity_ids: [10],
          photo_urls: ["https://images.unsplash.com/photo-1564013799919-ab600027ffc6"],
          title: "Coastal Cliffside Villa",
          price_per_night: 8500,
        }),
      ),
    );
  });

  it("shows Become a host to guests and Host your house + HostGate features only to hosts", async () => {
    const user = userEvent.setup();
    vi.spyOn(api, "notificationUnreadCount").mockResolvedValue({ unread_count: 0 });

    // Guest view: sees "Become a host", never "Host your house", and HostGate blocks hosting children
    const { rerender } = render(
      <div>
        <Header />
        <HostGate>
          <div>Secret host tools</div>
        </HostGate>
      </div>,
    );

    const guestLinks = screen.getAllByRole("link", { name: "Become a host" });
    expect(guestLinks.length).toBeGreaterThanOrEqual(1);
    expect(guestLinks[0]).toHaveAttribute("href", "/become-a-host");
    expect(screen.queryByRole("link", { name: "Host your house" })).not.toBeInTheDocument();
    expect(screen.queryByText("Secret host tools")).not.toBeInTheDocument();
    expect(screen.getByText("Become a host to access Host your house")).toBeInTheDocument();

    // Open UserMenu inside Header as guest
    await user.click(screen.getByRole("button", { name: "Main navigation menu" }));
    expect(screen.queryByRole("link", { name: "Manage listings" })).not.toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Become a host" }).length).toBeGreaterThanOrEqual(2);

    // Host view: sees "Host your house", never "Become a host", and HostGate unlocks host tools
    activeUser = { ...activeUser, id: 1, name: "Maya Deshmukh", is_host: true };
    rerender(
      <div>
        <Header />
        <HostGate>
          <div>Secret host tools</div>
        </HostGate>
      </div>,
    );

    const hostLinks = screen.getAllByRole("link", { name: "Host your house" });
    expect(hostLinks.length).toBeGreaterThanOrEqual(2);
    expect(hostLinks[0]).toHaveAttribute("href", "/hosting");
    expect(screen.queryByRole("link", { name: "Become a host" })).not.toBeInTheDocument();
    expect(screen.getByText("Secret host tools")).toBeInTheDocument();
  });

  it("allows guest to log in or sign up as host on BecomeAHostPage", { timeout: 15_000 }, async () => {
    const user = userEvent.setup();
    const hostUser: User = {
      id: 1,
      name: "Maya Deshmukh",
      avatar_url: null,
      location: "Goa, India",
      bio: null,
      is_host: true,
      created_at: "2016-01-10T00:00:00Z",
    };
    const loginSpy = vi.spyOn(api, "hostLogin").mockResolvedValue(hostUser);

    const { unmount } = render(<BecomeAHostPage />);
    await user.type(screen.getByLabelText("Host email"), "maya@example.com");
    await user.click(screen.getByRole("button", { name: "Log in as host" }));
    await waitFor(() => expect(loginSpy).toHaveBeenCalledWith("maya@example.com"));
    expect(mockLoginAsUser).toHaveBeenCalledWith(hostUser);
    expect(mockPush).toHaveBeenCalledWith("/hosting");
    unmount();

    // Signup flow
    activeUser = { ...activeUser, id: 7, name: "Olivia Bennett", is_host: false };
    const createdHost: User = { ...hostUser, id: 15, name: "Elena Brooks" };
    const signupSpy = vi.spyOn(api, "hostSignup").mockResolvedValue(createdHost);

    render(<BecomeAHostPage />);
    await user.click(screen.getByRole("button", { name: "Sign up as Host" }));
    await user.type(screen.getByLabelText("Full name"), "Elena Brooks");
    await user.type(screen.getByLabelText("Email address"), "elena@example.com");
    await user.click(screen.getByRole("button", { name: "Create host account" }));
    await waitFor(() =>
      expect(signupSpy).toHaveBeenCalledWith({
        name: "Elena Brooks",
        email: "elena@example.com",
      }),
    );
    expect(mockPush).toHaveBeenCalledWith("/hosting");
  });
});
