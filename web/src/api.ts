// Thin typed client for the FastAPI backend (proxied by Vite, see vite.config.ts).

export type Status = 'verified' | 'single_source' | 'conflict' | 'stale' | 'unverifiable'

export interface Resolved {
  value: Record<string, unknown>
  status: Status
  claim_id: number
  resolved_at: string
}

export interface Venue {
  id: string
  name: string
  city: string
  country: string | null
  time_zone: string | null
  website: string | null
  lat: number | null
  lng: number | null
  geocode_source: string | null
  fields: Record<string, Resolved>
  open_discrepancies: number
  booking_window: BookingWindow | null
  distance_miles: number | null
  for_date: ForDate | null
}

/** Whether the chosen dining date can be booked yet, plus a pre-filled Resy link. */
export interface ForDate {
  date: string
  opens_at: string | null
  bookable_now: boolean | null
  book_url: string | null
  open_state: 'open' | 'closed' | 'unknown'
  open_at_time: boolean | null
  hours: string | null
  hours_note: string | null
}

/** What can be booked right now, computed server-side in the venue's time zone. */
export interface BookingWindow {
  bookable_through: string // YYYY-MM-DD, inclusive
  next_release_at: string | null // ISO with offset
  next_release_through: string | null
  time_known: boolean
  rule_status: string
}

export interface Claim {
  id: number
  field: string
  value: Record<string, unknown>
  method: string
  confidence: number
  observed_at: string
  actor: string
  evidence: string | null
  meta: Record<string, unknown>
  superseded_by: number | null
  source_kind: string
  source_url: string
  source_license: string | null
}

export interface Discrepancy {
  id: number
  venue_id: string
  venue_name: string
  city: string
  field: string
  kind: string
  detail: string
  claim_ids: number[]
  status: string
  created_at: string
}

export interface Stats {
  venues: { total: number; geocoded: number }
  providers: Record<string, number>
  resolved_status: Record<string, Record<string, number>>
  discrepancies_open: Record<string, number>
  discrepancies_resolved: number
}

export interface Region {
  key: string
  label: string
  bbox: [number, number, number, number] // minLng, minLat, maxLng, maxLat
}

export interface Scope {
  restricted: boolean
  regions: Region[]
}

export interface VenueFilters {
  q?: string
  region?: string
  city?: string
  provider?: string
  status?: string
  resy_credit?: string
  has_discrepancies?: boolean
  near?: string
  at?: string
  miles?: number
  cuisine?: string
  party?: number
  walk_ins?: boolean
  date?: string
  seats?: number
  time?: string
}

export interface Filters {
  cities: string[]
  cuisines: { value: string; count: number }[]
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// --- Session (as in ~/travel-bot): a bearer token in localStorage, sent with every request ---

const TOKEN_KEY = 'tablefortwo.token'
export const getToken = () => localStorage.getItem(TOKEN_KEY)
export const setToken = (t: string) => localStorage.setItem(TOKEN_KEY, t)
export const clearToken = () => localStorage.removeItem(TOKEN_KEY)

const expiredListeners = new Set<() => void>()
/** Called when the server turns the session away (expired token): back to the sign-in page. */
export function onSessionExpired(fn: () => void): () => void {
  expiredListeners.add(fn)
  return () => expiredListeners.delete(fn)
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken()
  const res = await fetch(path, {
    ...init,
    headers: {
      'content-type': 'application/json',
      ...(token ? { authorization: `Bearer ${token}` } : {}),
      ...init?.headers,
    },
  })
  if (res.status === 401 && token && !path.startsWith('/v1/auth/login')) {
    clearToken()
    expiredListeners.forEach((fn) => fn())
    throw new ApiError(401, 'Your session expired. Sign in again.')
  }
  if (!res.ok) {
    let message = res.statusText
    try {
      const body = await res.json()
      message = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, message)
  }
  return res.json() as Promise<T>
}

function qs(params: Record<string, string | number | boolean | undefined>): string {
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== '') sp.set(k, String(v))
  }
  return sp.toString()
}

export const api = {
  venues: (f: VenueFilters) =>
    request<{ items: Venue[]; total: number }>(`/v1/venues?${qs({ ...f, limit: 200 })}`),
  venue: (id: string) => request<Venue>(`/v1/venues/${id}`),
  claims: (id: string) => request<Claim[]>(`/v1/venues/${id}/claims`),
  discrepancies: (p: { kind?: string; venue_id?: string; status?: string }) =>
    request<{ items: Discrepancy[]; total: number }>(
      `/v1/verification/discrepancies?${qs({ ...p, limit: 500 })}`,
    ),
  stats: () => request<Stats>('/v1/stats'),
  regions: () => request<Scope>('/v1/regions'),
  filters: () => request<Filters>('/v1/filters'),
  recordClaim: (
    key: string,
    body: {
      venue_id: string
      field: string
      value: Record<string, unknown>
      source_url: string
      reviewer: string
      note?: string
    },
  ) =>
    request<{ claim_id: number | null }>('/v1/claims', {
      method: 'POST',
      headers: { 'x-reviewer-key': key },
      body: JSON.stringify(body),
    }),
  addVenue: (
    key: string,
    body: { name: string; resy_url: string; address: string; website?: string; reviewer: string },
  ) =>
    request<{ venue_id: string; created: boolean; city: string; geocoded: boolean }>('/v1/venues', {
      method: 'POST',
      headers: { 'x-reviewer-key': key },
      body: JSON.stringify(body),
    }),
  resolve: (key: string, id: number, action: 'dismiss' | 'acknowledge', reviewer: string) =>
    request<Discrepancy>(`/v1/verification/discrepancies/${id}/resolve`, {
      method: 'POST',
      headers: { 'x-reviewer-key': key },
      body: JSON.stringify({ action, reviewer }),
    }),
  // Accounts
  register: (email: string, password: string, display_name: string) =>
    request<AuthResponse>('/v1/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, password, display_name }),
    }),
  login: (email: string, password: string) =>
    request<AuthResponse>('/v1/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) }),
  me: () => request<User>('/v1/auth/me'),
  // Bookings (yours only)
  bookings: () => request<Booking[]>('/v1/bookings'),
  saveBooking: (b: BookingIn) => request<Booking>('/v1/bookings', { method: 'POST', body: JSON.stringify(b) }),
  bookingToCalendar: (id: string) => request<Booking>(`/v1/bookings/${id}/calendar`, { method: 'POST' }),
  deleteBooking: (id: string) =>
    request<{ status: string; calendar_error: string | null }>(`/v1/bookings/${id}`, { method: 'DELETE' }),
  // Your Google Calendar
  googleStatus: () => request<GoogleStatus>('/v1/google/status'),
  googleAuthUrl: () => request<{ auth_url: string }>('/v1/google/auth-url'),
  googleDisconnect: () => request<GoogleStatus>('/v1/google/disconnect', { method: 'POST' }),
  addOpening: (body: OpeningIn) =>
    request<CalendarEventOut>('/v1/calendar/openings', { method: 'POST', body: JSON.stringify(body) }),
  calendarEvents: (start: string, end: string) => request<CalendarItem[]>(`/v1/calendar/events?${qs({ start, end })}`),
}

export interface GoogleStatus {
  configured: boolean
  connected: boolean
  email: string | null
}

export interface OpeningIn {
  key: string
  name: string
  date: string
  opens_at: string
  resy_url: string | null
}

export interface User {
  id: number
  email: string
  display_name: string
  google_calendar_connected: boolean
}

export interface AuthResponse {
  token: string
  user: User
}

/** A table booked on Resy, saved to your account. */
export interface Booking {
  id: string
  venue_id: string | null
  name: string
  city: string
  date: string // YYYY-MM-DD
  time: string // HH:MM, 24h, Pacific
  party: number
  resy_url: string | null
  google_event_id: string | null
  google_link: string | null
  calendar_error?: string | null
}

export interface BookingIn {
  id?: string
  venue_id: string | null
  name: string
  city: string
  date: string
  time: string
  party: number
  resy_url: string | null
}

export interface CalendarEventOut {
  id: string
  html_link: string | null
  created: boolean
}

/** An event on the connected Google Calendar, as the API simplifies it. */
export interface CalendarItem {
  id: string
  summary: string
  start: string // RFC 3339, or YYYY-MM-DD when all_day
  end: string // exclusive
  all_day: boolean
  location: string | null
  html_link: string | null
  kind: 'dinner' | 'opening' | string | null // set when Table for Two made it
  busy: boolean
}
