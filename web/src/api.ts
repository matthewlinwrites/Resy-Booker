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

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { 'content-type': 'application/json', ...init?.headers },
  })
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
}
