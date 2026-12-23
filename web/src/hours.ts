import type { Venue } from './api'

/** Google's opening hours for one restaurant, live and never stored (their terms). */
export interface LiveHours {
  status: string | null // OPERATIONAL, CLOSED_TEMPORARILY, CLOSED_PERMANENTLY
  /** The usual week. */
  regular: Period[] | null
  /** The next seven days, holidays and one-off closures included. */
  current: Period[] | null
}
interface Point {
  day: number // 0 = Sunday
  hour: number
  minute: number
}
export interface Period {
  open: Point
  close: Point | null // null: never closes
}

const DAY = 1440
const WEEK = 7 * DAY
const DAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
const minuteOfWeek = (p: Point) => p.day * DAY + p.hour * 60 + p.minute

function label(p: Point): string {
  const h = p.hour % 12 || 12
  return `${h}${p.minute ? `:${String(p.minute).padStart(2, '0')}` : ''} ${p.hour < 12 ? 'AM' : 'PM'}`
}

/** Days from ``a`` to ``b``, both YYYY-MM-DD. */
const daysBetween = (a: string, b: string) => Math.round((Date.parse(b) - Date.parse(a)) / 86_400_000)

/** Is it open then? hours: that day's times, or null when it's closed all day. */
function openAt(periods: Period[], date: string, time: string): { at: boolean; hours: string | null } {
  const day = new Date(`${date}T12:00:00Z`).getUTCDay()
  const [h, m] = time.split(':').map(Number)
  const t = day * DAY + h * 60 + m
  const covers = (p: Period) => {
    if (!p.close) return true
    const a = minuteOfWeek(p.open)
    let b = minuteOfWeek(p.close)
    if (b <= a) b += WEEK // Saturday night into Sunday
    return (a <= t && t < b) || (a <= t + WEEK && t + WEEK < b)
  }
  const spans = periods
    .filter((p) => !p.close || p.open.day === day)
    .sort((x, y) => minuteOfWeek(x.open) - minuteOfWeek(y.open))
    .map((p) => (p.close ? `${label(p.open)}–${label(p.close)}` : 'all day'))
  return { at: periods.some(covers), hours: spans.length ? spans.join(', ') : null }
}

/**
 * The venue with its answer for ``date`` ``time`` checked against Google. Google's live hours win
 * over our record, which can be old, with two exceptions: a closed date the restaurant announced
 * itself stands, and when only our record says it's shut, we say the two disagree.
 * Without Google hours, our record is all there is and the venue comes back unchanged.
 */
export function withLiveHours(v: Venue, live: LiveHours | null | undefined, date: string, time: string, today: string): Venue {
  const f = v.for_date
  if (!f || !live) return v
  const answer = (a: Partial<NonNullable<Venue['for_date']>>): Venue => ({ ...v, for_date: { ...f, ...a } })
  if (live.status === 'CLOSED_PERMANENTLY' || live.status === 'CLOSED_TEMPORARILY') {
    const how = live.status === 'CLOSED_PERMANENTLY' ? 'Permanently' : 'Temporarily'
    return answer({ open_state: 'closed', open_at_time: false, hours: null, hours_note: `${how} closed, says Google` })
  }
  if (f.closed_that_date) return v
  const ahead = daysBetween(today, date)
  const exact = live.current !== null && ahead >= 0 && ahead < 7
  const periods = exact ? live.current : live.regular
  if (!periods) return v

  const { at, hours } = openAt(periods, date, time)
  const day = DAYS[new Date(`${date}T12:00:00Z`).getUTCDay()]
  if (f.holiday && !exact) {
    // The usual week says nothing about a holiday.
    if (f.open_state === 'closed') return v
    const usual = hours ? `usually ${day} ${hours}` : `usually closed ${day}s`
    return answer({ open_state: 'unknown', open_at_time: null, hours, hours_note: `${f.holiday}: may be closed · ${usual}` })
  }
  if (!hours && !at) {
    const note = f.holiday ? `Closed on ${f.holiday}` : exact ? `Closed this ${day}` : `Closed ${day}s`
    return answer({ open_state: 'closed', open_at_time: false, hours: null, hours_note: note })
  }
  if (at && f.open_at_time === false && !f.holiday)
    return answer({
      open_state: 'unknown',
      open_at_time: null,
      hours,
      hours_note: `Google says open, our record says not. Check first · ${day} ${hours ?? ''}`.trim(),
    })
  // Google may just be repeating the usual week on a holiday, so say to confirm.
  const lead = f.holiday ? `${f.holiday}: confirm first · Google lists ` : `${day} `
  return answer({ open_state: 'open', open_at_time: at, hours, hours_note: `${lead}${hours ?? 'late night'}` })
}
