import type { BookingWindow, Status } from './api'

export const STATUS_COLOR: Record<Status | 'none', string> = {
  // Tuned for the light map: saturated enough to read on pale tiles; badge text stays white.
  verified: '#1f9d55',
  single_source: '#3b6fe0',
  conflict: '#d93a2b',
  stale: '#d08a00',
  unverifiable: '#7d838d',
  none: '#a3a8b0',
}

export const STATUS_LABEL: Record<Status, string> = {
  verified: 'Verified',
  single_source: 'Single source',
  conflict: 'Conflict',
  stale: 'Stale',
  unverifiable: 'Low confidence',
}

/** How much to trust a computed booking window, in the diner's words. */
export const TRUST_NOTE: Record<Status, string> = {
  verified: 'Confirmed by a person or by two agreeing sources.',
  single_source: 'From one source, not yet confirmed. Check the booking site before you rely on it.',
  conflict: 'Sources disagree. Showing the most trusted one; see the source trail.',
  stale: 'Last confirmed too long ago. Check the booking site.',
  unverifiable: 'Low confidence. Check the booking site before you rely on it.',
}

/** Short tag for list rows; empty when confirmed. */
export const TRUST_TAG: Record<Status, string> = {
  verified: '',
  single_source: 'unconfirmed',
  conflict: 'sources disagree',
  stale: 'stale',
  unverifiable: 'low confidence',
}

export const FIELD_LABEL: Record<string, string> = {
  reservation_provider: 'Platform',
  booking_url: 'Booking link',
  release_rule: 'Release window',
  party_size: 'Party size',
  walk_ins: 'Walk-ins',
  resy_credit: 'Amex Resy credit',
  cuisine: 'Cuisine',
}

export const PROVIDER_LABEL: Record<string, string> = {
  resy: 'Resy',
  tock: 'Tock',
  opentable: 'OpenTable',
  sevenrooms: 'SevenRooms',
  website: 'Own website',
  phone: 'Phone',
  walk_in: 'Walk-in only',
  other: 'Other',
}

const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
const ORDINAL = ['', '1st', '2nd', '3rd', '4th', '5th']

function time(t: unknown): string {
  if (typeof t !== 'string') return ''
  const [h, m] = t.split(':').map(Number)
  const suffix = h >= 12 ? 'pm' : 'am'
  const h12 = h % 12 === 0 ? 12 : h % 12
  return ` at ${h12}${m ? `:${String(m).padStart(2, '0')}` : ''}${suffix}`
}

function months(n: unknown): string {
  return n === 1 ? 'next month' : `${n} months ahead`
}

/** Human sentence for any field value. */
export function describe(field: string, v: Record<string, unknown>): string {
  switch (field) {
    case 'release_rule':
      switch (v.type) {
        case 'rolling':
          return `Rolling ${v.days_ahead}-day window · a new date opens daily${time(v.time_local)}`
        case 'monthly':
          return `${ORDINAL[v.day_of_month as number] ?? `Day ${v.day_of_month}`} of each month for ${months(v.months_ahead)}${time(v.time_local)}`
        case 'nth_weekday':
          return `${ORDINAL[v.n as number]} ${WEEKDAYS[v.weekday as number]} of each month for ${months(v.months_ahead)}${time(v.time_local)}`
        default:
          return 'Unknown'
      }
    case 'reservation_provider':
      return PROVIDER_LABEL[v.provider as string] ?? String(v.provider)
    case 'booking_url':
      return String(v.url)
    case 'party_size':
      return `${v.min}–${v.max} guests`
    case 'walk_ins':
      return v.accepted ? 'Accepted' : 'Not accepted'
    case 'resy_credit':
      return v.status === 'eligible' ? 'Eligible' : v.status === 'not_eligible' ? 'Not eligible' : 'Unknown'
    case 'cuisine':
      return (v.groups as string[]).join(', ')
    default:
      return JSON.stringify(v)
  }
}

export function note(v: Record<string, unknown>): string | null {
  return typeof v.note === 'string' && v.note ? v.note : null
}

export function ago(iso: string): string {
  const days = Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000)
  if (days < 1) return 'today'
  if (days === 1) return 'yesterday'
  if (days < 60) return `${days} days ago`
  return new Date(iso).toLocaleDateString()
}

function shortDate(ymd: string): string {
  const [y, m, d] = ymd.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  })
}

/** "today 4:30 PM" / "tomorrow 10 AM" / "Jan 15, 10 AM", shown in the venue's time zone. */
function releaseWhen(iso: string, tz: string): string {
  const at = new Date(iso)
  const ymd = (d: Date) => d.toLocaleDateString('en-CA', { timeZone: tz })
  const today = ymd(new Date())
  const tomorrow = ymd(new Date(Date.now() + 86_400_000))
  const clock = at.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', timeZone: tz })
  const day = ymd(at)
  if (day === today) return `today ${clock}`
  if (day === tomorrow) return `tomorrow ${clock}`
  return `${shortDate(day)}, ${clock}`
}

/** The answer a diner wants: what can I book now, and when does the next batch open? */
export function windowSummary(w: BookingWindow, tz: string | null): { now: string; next: string | null } {
  const now = `Bookable now through ${shortDate(w.bookable_through)}`
  if (!w.next_release_at || !w.next_release_through || !tz)
    return { now, next: w.time_known ? null : 'Release time for new dates not known yet' }
  const through = w.next_release_through
  const opens = releaseWhen(w.next_release_at, tz)
  const span =
    through === addDays(w.bookable_through, 1)
      ? shortDate(through)
      : `through ${shortDate(through)}`
  return { now, next: `${span} opens ${opens}` }
}

function addDays(ymd: string, n: number): string {
  const [y, m, d] = ymd.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10)
}
