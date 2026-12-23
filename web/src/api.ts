// Thin typed client for the FastAPI backend (proxied by Vite, see vite.config.ts).

export type Status =
  | "verified"
  | "single_source"
  | "conflict"
  | "stale"
  | "unverifiable";

export interface Resolved {
  value: Record<string, unknown>;
  status: Status;
  claim_id: number;
  resolved_at: string;
}

export interface Venue {
  id: string;
  name: string;
  city: string;
  country: string | null;
  time_zone: string | null;
  website: string | null;
  lat: number | null;
  lng: number | null;
  geocode_source: string | null;
  fields: Record<string, Resolved>;
  open_discrepancies: number;
  link_reported: boolean; // flagged as broken, not checked yet
  credit_checked_at: string | null; // when an admin last looked for the badge
  credit_waiting: boolean; // someone reported on it, not checked yet
  booking_window: BookingWindow | null;
  distance_miles: number | null;
  for_date: ForDate | null;
}

/** Enough of a restaurant to find it by name. */
export type PlaceName = Pick<Venue, 'id' | 'name' | 'city'>

/** Whether the chosen dining date can be booked yet, plus a pre-filled Resy link. */
export interface ForDate {
  date: string;
  opens_at: string | null;
  bookable_now: boolean | null;
  book_url: string | null;
  open_state: "open" | "closed" | "unknown";
  open_at_time: boolean | null;
  hours: string | null;
  hours_note: string | null;
  holiday: string | null; // restaurants often close or change hours that day
  closed_that_date: boolean; // announced by the restaurant for this very date
}

/** What can be booked right now, computed server-side in the venue's time zone. */
export interface BookingWindow {
  bookable_through: string; // YYYY-MM-DD, inclusive
  next_release_at: string | null; // ISO with offset
  next_release_through: string | null;
  time_known: boolean;
  rule_status: string;
}

export interface Claim {
  id: number;
  field: string;
  value: Record<string, unknown>;
  method: string;
  confidence: number;
  observed_at: string;
  actor: string;
  evidence: string | null;
  meta: Record<string, unknown>;
  superseded_by: number | null;
  source_kind: string;
  source_url: string;
  source_license: string | null;
}

export interface Discrepancy {
  id: number;
  venue_id: string;
  venue_name: string;
  city: string;
  field: string;
  kind: string;
  detail: string;
  claim_ids: number[];
  status: "open" | "fixed" | "acknowledged" | "dismissed";
  created_at: string;
}

/** Your two lists. A restaurant is on one or the other. */
export type ListName = "want" | "been";

export interface MyPlace {
  list: ListName;
  venue: Venue;
}

/** Answers waiting for one restaurant: did they see the Resy Credit badge? */
export interface CreditReport {
  venue_id: string;
  venue_name: string;
  city: string;
  url: string | null;
  current: string | null;
  answers: { by: string; eligible: boolean; at: string }[];
}

export type LinkProblem = "not_loading" | "wrong_restaurant" | "not_on_resy";

export interface LinkReport {
  id: number;
  venue_id: string;
  venue_name: string;
  city: string;
  website: string | null;
  url: string | null;
  reports: string[];
  created_at: string;
}

export type LinkDecision =
  | { action: "new_link"; resy_url: string }
  | { action: "works" }
  | { action: "not_on_resy" };

export interface Stats {
  venues: { total: number; geocoded: number };
  providers: Record<string, number>;
  resolved_status: Record<string, Record<string, number>>;
  discrepancies_open: Record<string, number>;
  credit_reports_open: number;
  discrepancies_resolved: number;
}

export interface Region {
  key: string;
  label: string;
  bbox: [number, number, number, number]; // minLng, minLat, maxLng, maxLat
}

export interface Scope {
  restricted: boolean;
  regions: Region[];
}

export interface VenueFilters {
  q?: string;
  region?: string;
  city?: string;
  provider?: string;
  status?: string;
  resy_credit?: string;
  has_discrepancies?: boolean;
  link_reported?: boolean;
  near?: string;
  at?: string;
  miles?: number;
  cuisine?: string;
  party?: number;
  walk_ins?: boolean;
  date?: string;
  seats?: number;
  time?: string;
}

export interface Filters {
  cities: string[];
  cuisines: { value: string; count: number }[];
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

// --- Session (as in ~/travel-bot): a bearer token in localStorage, sent with every request ---

const TOKEN_KEY = "tablefortwo.token";
export const getToken = () => localStorage.getItem(TOKEN_KEY);
export const setToken = (t: string) => localStorage.setItem(TOKEN_KEY, t);
export const clearToken = () => localStorage.removeItem(TOKEN_KEY);

const expiredListeners = new Set<() => void>();
/** Called when the server turns the session away (expired token): asked to sign in again. */
export function onSessionExpired(fn: () => void): () => void {
  expiredListeners.add(fn);
  return () => expiredListeners.delete(fn);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  const res = await fetch(path, {
    ...init,
    headers: {
      "content-type": "application/json",
      ...(token ? { authorization: `Bearer ${token}` } : {}),
      ...init?.headers,
    },
  });
  if (res.status === 401 && token && !path.startsWith("/v1/auth/login")) {
    clearToken();
    expiredListeners.forEach((fn) => fn());
    throw new ApiError(401, "Your session expired. Sign in again.");
  }
  if (!res.ok) {
    let message = res.statusText;
    try {
      const body = await res.json();
      message =
        typeof body.detail === "string"
          ? body.detail
          : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, message);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

function qs(
  params: Record<string, string | number | boolean | undefined>,
): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== "") sp.set(k, String(v));
  }
  return sp.toString();
}

export const api = {
  venues: (f: VenueFilters) =>
    request<{ items: Venue[]; total: number }>(
      `/v1/venues?${qs({ ...f, limit: 200 })}`,
    ),
  venue: (id: string, p: { date?: string; time?: string; seats?: number } = {}) =>
    request<Venue>(`/v1/venues/${id}?${qs(p)}`),
  venueNames: () => request<PlaceName[]>('/v1/venue-names'),
  claims: (id: string) => request<Claim[]>(`/v1/venues/${id}/claims`),
  discrepancies: (p: { kind?: string; venue_id?: string; status?: string }) =>
    request<{ items: Discrepancy[]; total: number }>(
      `/v1/verification/discrepancies?${qs({ ...p, limit: 500 })}`,
    ),
  stats: () => request<Stats>("/v1/stats"),
  regions: () => request<Scope>("/v1/regions"),
  filters: () => request<Filters>("/v1/filters"),
  /** Admins only. Credited to the account. */
  recordClaim: (body: {
    venue_id: string;
    field: string;
    value: Record<string, unknown>;
    source_url: string;
    note?: string;
  }) =>
    request<{ claim_id: number | null }>("/v1/claims", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  // Your own lists
  myPlaces: (p: { date: string; time: string; seats: number }) =>
    request<MyPlace[]>(`/v1/my-places?${qs(p)}`),
  putMyPlace: (venueId: string, list: ListName) =>
    request<void>(`/v1/my-places/${venueId}`, {
      method: "PUT",
      body: JSON.stringify({ list }),
    }),
  removeMyPlace: (venueId: string) =>
    request<void>(`/v1/my-places/${venueId}`, { method: "DELETE" }),
  // Resy Credit: anyone says what they saw, an admin checks before the mark changes
  reportCredit: (venueId: string, eligible: boolean) =>
    request<{ status: "waiting" | "recorded" }>(
      `/v1/venues/${venueId}/credit-report`,
      { method: "POST", body: JSON.stringify({ eligible }) },
    ),
  creditReports: () => request<CreditReport[]>("/v1/credit-reports"),
  /** null closes the reports and leaves the mark alone. */
  resolveCreditReport: (venueId: string, eligible: boolean | null) =>
    request<{ status: string }>(`/v1/credit-reports/${venueId}/resolve`, {
      method: "POST",
      body: JSON.stringify({ eligible }),
    }),
  // Broken booking links: anyone reports, an admin decides
  reportLink: (venueId: string, reason: LinkProblem) =>
    request<{ status: string }>(`/v1/venues/${venueId}/link-report`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  linkReports: () => request<LinkReport[]>("/v1/link-reports"),
  resolveLinkReport: (id: number, decision: LinkDecision) =>
    request<{ status: string }>(`/v1/link-reports/${id}/resolve`, {
      method: "POST",
      body: JSON.stringify(decision),
    }),
  // Suggested restaurants: anyone suggests, an admin decides
  suggestVenue: (body: { name: string; resy_url: string; address: string }) =>
    request<Submission>("/v1/submissions", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  mySubmissions: () => request<Submission[]>("/v1/submissions"),
  submissionQueue: () => request<Submission[]>("/v1/submissions/queue"),
  approveSubmission: (id: number) =>
    request<Submission & { city: string; geocoded: boolean }>(
      `/v1/submissions/${id}/approve`,
      { method: "POST" },
    ),
  rejectSubmission: (id: number, note: string) =>
    request<Submission>(`/v1/submissions/${id}/reject`, {
      method: "POST",
      body: JSON.stringify({ note }),
    }),
  /** Admin only. */
  resolve: (id: number, action: "dismiss" | "acknowledge") =>
    request<Discrepancy>(`/v1/verification/discrepancies/${id}/resolve`, {
      method: "POST",
      body: JSON.stringify({ action }),
    }),
  // Accounts
  register: (email: string, password: string, display_name: string) =>
    request<AuthResponse>("/v1/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password, display_name }),
    }),
  login: (email: string, password: string) =>
    request<AuthResponse>("/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  me: () => request<User>("/v1/auth/me"),
  // Bookings (yours only)
  bookings: () => request<Booking[]>("/v1/bookings"),
  saveBooking: (b: BookingIn) =>
    request<Booking>("/v1/bookings", {
      method: "POST",
      body: JSON.stringify(b),
    }),
  bookingToCalendar: (id: string) =>
    request<Booking>(`/v1/bookings/${id}/calendar`, { method: "POST" }),
  updateBooking: (
    id: string,
    b: { date: string; time: string; party: number },
  ) =>
    request<Booking>(`/v1/bookings/${id}`, {
      method: "PATCH",
      body: JSON.stringify(b),
    }),
  deleteBooking: (id: string) =>
    request<{ status: string; calendar_error: string | null }>(
      `/v1/bookings/${id}`,
      { method: "DELETE" },
    ),
  // Your Google Calendar
  googleStatus: () => request<GoogleStatus>("/v1/google/status"),
  googleAuthUrl: () => request<{ auth_url: string }>("/v1/google/auth-url"),
  googleDisconnect: () =>
    request<GoogleStatus>("/v1/google/disconnect", { method: "POST" }),
  addOpening: (body: OpeningIn) =>
    request<CalendarEventOut>("/v1/calendar/openings", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteCalendarEvent: (id: string) =>
    request<{ status: string }>(
      `/v1/calendar/events/${encodeURIComponent(id)}`,
      { method: "DELETE" },
    ),
  calendarEvents: (start: string, end: string) =>
    request<CalendarItem[]>(`/v1/calendar/events?${qs({ start, end })}`),
};

export interface GoogleStatus {
  configured: boolean;
  connected: boolean;
  email: string | null;
}

export interface OpeningIn {
  key: string;
  name: string;
  date: string;
  opens_at: string;
  resy_url: string | null;
}

export interface User {
  id: number;
  email: string;
  display_name: string;
  google_calendar_connected: boolean;
  is_admin: boolean;
}

/** A restaurant someone suggested; it's listed only once an admin approves it. */
export interface Submission {
  id: number;
  name: string;
  resy_url: string;
  address: string;
  website: string | null;
  status: "open" | "approved" | "rejected";
  note: string | null;
  submitted_by: string;
  created_at: string;
  venue_id: string | null;
}

export interface AuthResponse {
  token: string;
  user: User;
}

/** A table booked on Resy, saved to your account. */
export interface Booking {
  id: string;
  venue_id: string | null;
  name: string;
  city: string;
  date: string; // YYYY-MM-DD
  time: string; // HH:MM, 24h, Pacific
  party: number;
  resy_url: string | null;
  google_event_id: string | null;
  google_link: string | null;
  calendar_error?: string | null;
}

export interface BookingIn {
  id?: string;
  venue_id: string | null;
  name: string;
  city: string;
  date: string;
  time: string;
  party: number;
  resy_url: string | null;
}

export interface CalendarEventOut {
  id: string;
  html_link: string | null;
  created: boolean;
}

/** An event on the connected Google Calendar, as the API simplifies it. */
export interface CalendarItem {
  id: string;
  summary: string;
  start: string; // RFC 3339, or YYYY-MM-DD when all_day
  end: string; // exclusive
  all_day: boolean;
  location: string | null;
  html_link: string | null;
  kind: "dinner" | "opening" | string | null; // set when Resy Booker made it
  busy: boolean;
}
