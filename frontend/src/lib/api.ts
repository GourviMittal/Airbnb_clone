import type {
  Amenity,
  Booking,
  Category,
  DateRange,
  HostBlockedRange,
  HostCalendar,
  HostDashboard,
  HostListing,
  ListingCard,
  ListingDetail,
  ListingWrite,
  Notification,
  Page,
  Quote,
  Review,
  ReviewCreate,
  UploadResult,
  User,
} from "./types";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

/** Mocked auth: the id of the account picked in the user menu (see SessionProvider). */
let currentUserId: number | null = null;
export function setApiUser(id: number | null) {
  currentUserId = id;
}

export function notifyNotificationsUpdated() {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event("notifications:refresh"));
  }
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

type Query = Record<string, string | number | boolean | (string | number)[] | null | undefined>;

function toQueryString(query?: Query): string {
  if (!query) return "";
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === null || value === undefined || value === "") continue;
    if (Array.isArray(value)) value.forEach((v) => params.append(key, String(v)));
    else params.set(key, String(value));
  }
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

async function request<T>(path: string, init: RequestInit & { query?: Query } = {}): Promise<T> {
  const { query, headers, ...rest } = init;
  const res = await fetch(`${API_URL}/api${path}${toQueryString(query)}`, {
    ...rest,
    headers: {
      ...(rest.body && !(rest.body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
      ...(currentUserId ? { "X-User-Id": String(currentUserId) } : {}),
      ...headers,
    },
  });
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      // FastAPI returns {detail: string} for HTTPExceptions and {detail: [{msg}]} for validation errors.
      if (typeof body.detail === "string") message = body.detail;
      else if (Array.isArray(body.detail) && body.detail[0]?.msg)
        message = String(body.detail[0].msg).replace(/^Value error, /, "");
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, message);
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

const json = (body: unknown) => JSON.stringify(body);

export interface SearchParams {
  location?: string;
  check_in?: string;
  check_out?: string;
  guests?: number;
  category?: string;
  min_price?: number;
  max_price?: number;
  property_type?: string[];
  amenity?: number[];
  min_bedrooms?: number;
  min_beds?: number;
  min_bathrooms?: number;
  min_rating?: number;
  page?: number;
  page_size?: number;
}

export const api = {
  users: () => request<User[]>("/users"),
  hostLogin: (email: string) => request<User>("/auth/host/login", { method: "POST", body: json({ email }) }),
  hostSignup: (body: { name: string; email: string; location?: string; bio?: string }) =>
    request<User>("/auth/host/signup", { method: "POST", body: json(body) }),
  becomeHost: (body?: { location?: string; bio?: string }) =>
    request<User>("/auth/host/become", { method: "POST", ...(body ? { body: json(body) } : {}) }),
  categories: () => request<Category[]>("/categories"),
  amenities: () => request<Amenity[]>("/amenities"),

  searchListings: (params: SearchParams) => request<Page<ListingCard>>("/listings", { query: { ...params } }),
  listing: (id: number) => request<ListingDetail>(`/listings/${id}`),
  unavailable: (id: number) => request<DateRange[]>(`/listings/${id}/unavailable`),
  quote: (id: number, checkIn: string, checkOut: string, guests: number) =>
    request<Quote>(`/listings/${id}/quote`, { query: { check_in: checkIn, check_out: checkOut, guests } }),
  reviews: (id: number, page = 1, pageSize = 6) =>
    request<Page<Review>>(`/listings/${id}/reviews`, { query: { page, page_size: pageSize } }),

  createListing: (body: ListingWrite) => request<ListingDetail>("/listings", { method: "POST", body: json(body) }),
  updateListing: (id: number, body: ListingWrite) =>
    request<ListingDetail>(`/listings/${id}`, { method: "PUT", body: json(body) }),
  deleteListing: (id: number) => request<void>(`/listings/${id}`, { method: "DELETE" }),
  uploadPhoto: (
    file: File,
    options?: { listingId?: number; onProgress?: (percent: number) => void },
  ): Promise<UploadResult> => {
    const form = new FormData();
    form.append("file", file);
    const qs = options?.listingId ? `?listing_id=${options.listingId}` : "";
    const url = `${API_URL}/api/uploads${qs}`;

    if (!options?.onProgress || typeof XMLHttpRequest === "undefined") {
      return request<UploadResult>(`/uploads${qs}`, { method: "POST", body: form });
    }

    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", url);
      if (currentUserId) xhr.setRequestHeader("X-User-Id", String(currentUserId));
      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable) options.onProgress?.(Math.min(100, Math.round((ev.loaded / ev.total) * 100)));
      };
      xhr.onload = () => {
        try {
          const body = JSON.parse(xhr.responseText || "{}");
          if (xhr.status >= 200 && xhr.status < 300) {
            options.onProgress?.(100);
            resolve(body as UploadResult);
            return;
          }
          const msg =
            typeof body.detail === "string"
              ? body.detail
              : Array.isArray(body.detail) && body.detail[0]?.msg
                ? String(body.detail[0].msg).replace(/^Value error, /, "")
                : `Upload failed (${xhr.status})`;
          reject(new ApiError(xhr.status, msg));
        } catch {
          reject(new ApiError(xhr.status, `Upload failed (${xhr.status})`));
        }
      };
      xhr.onerror = () => reject(new ApiError(0, "Network error while uploading image"));
      xhr.send(form);
    });
  },

  createBooking: (body: { listing_id: number; check_in: string; check_out: string; guests: number; confirm_payment?: boolean }) =>
    request<Booking>("/bookings", { method: "POST", body: json(body) }),
  confirmBooking: (id: number, body?: { payment_method?: string; card_last4?: string }) =>
    request<Booking>(`/bookings/${id}/confirm`, { method: "POST", ...(body ? { body: json(body) } : {}) }),
  myTrips: (status?: string) => request<Booking[]>("/bookings/me", { query: status ? { status } : undefined }),
  booking: (id: number) => request<Booking>(`/bookings/${id}`),
  cancelBooking: (id: number, reason?: string) =>
    request<Booking>(`/bookings/${id}/cancel`, {
      method: "POST",
      ...(reason?.trim() ? { body: json({ reason: reason.trim() }) } : {}),
    }),
  createReview: (body: ReviewCreate) => request<Review>("/reviews", { method: "POST", body: json(body) }),

  hostDashboard: () => request<HostDashboard>("/host/dashboard"),
  hostListings: () => request<HostListing[]>("/host/listings"),
  updateListingStatus: (id: number, isActive: boolean) =>
    request<HostListing>(`/host/listings/${id}/status`, { method: "PATCH", body: json({ is_active: isActive }) }),
  hostReservations: (params?: { status?: string; listingId?: number }) =>
    request<Booking[]>("/host/reservations", {
      query: { status: params?.status, listing_id: params?.listingId },
    }),
  hostCalendar: (listingId: number) => request<HostCalendar>(`/host/listings/${listingId}/calendar`),
  blockListingDates: (listingId: number, body: { start_date: string; end_date: string; reason?: string }) =>
    request<HostBlockedRange>(`/host/listings/${listingId}/blocked-dates`, { method: "POST", body: json(body) }),
  unblockListingDates: (listingId: number, blockId: number) =>
    request<void>(`/host/listings/${listingId}/blocked-dates/${blockId}`, { method: "DELETE" }),
  hostConfirmReservation: (id: number) => request<Booking>(`/host/reservations/${id}/confirm`, { method: "POST" }),
  hostCancelReservation: (id: number, reason?: string) =>
    request<Booking>(`/host/reservations/${id}/cancel`, {
      method: "POST",
      ...(reason?.trim() ? { body: json({ reason: reason.trim() }) } : {}),
    }),

  wishlist: () => request<ListingCard[]>("/wishlist"),
  wishlistIds: () => request<{ listing_ids: number[] }>("/wishlist/ids"),
  addToWishlist: (id: number) => request<void>(`/wishlist/${id}`, { method: "PUT" }),
  removeFromWishlist: (id: number) => request<void>(`/wishlist/${id}`, { method: "DELETE" }),

  notifications: (unreadOnly = false) =>
    request<Notification[]>("/notifications", { query: unreadOnly ? { unread_only: true } : undefined }),
  notificationUnreadCount: () => request<{ unread_count: number }>("/notifications/unread-count"),
  markNotificationRead: (id: number) => request<Notification>(`/notifications/${id}/read`, { method: "PATCH" }),
  markAllNotificationsRead: () => request<{ unread_count: number }>("/notifications/read-all", { method: "PATCH" }),
  deleteNotification: (id: number) => request<void>(`/notifications/${id}`, { method: "DELETE" }),
};
