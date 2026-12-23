/** Every half hour from 9:30 AM to 9:30 PM. */
export const TIMES = Array.from({ length: 25 }, (_, i) => {
  const m = 9 * 60 + 30 + i * 30
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
})

/** What to call a booking at this time. Same cut-offs as meal_at in the API's google_calendar.py. */
export function mealAt(time: string): 'Breakfast' | 'Lunch' | 'Dinner' {
  return time < '11:00' ? 'Breakfast' : time < '16:00' ? 'Lunch' : 'Dinner'
}

export function isoDay(offset: number): string {
  return new Date(Date.now() + offset * 86_400_000).toLocaleDateString('en-CA') // YYYY-MM-DD, local
}

/**
 * Where a new search starts. Plans fall through at 6 PM on the day, so it stays tonight for as
 * long as a table is realistic: 7:00 PM if that is still ahead, else the next slot (8:00 PM at
 * 7:15). Only once tonight's last slot has passed (after 9 PM) does it move to tomorrow at 7:00.
 */
export function defaultSlot(now: { day: string; minutes: number } = nowPacific()): {
  date: string
  time: string
} {
  const left = TIMES.filter((t) => {
    const [h, m] = t.split(':').map(Number)
    return h * 60 + m >= now.minutes + LEAD_MINUTES
  })
  if (left.length === 0) return { date: nextDay(now.day), time: '19:00' }
  return { date: now.day, time: left.includes('19:00') ? '19:00' : left[0] }
}

export function clock(t: string): string {
  const [h, m] = t.split(':').map(Number)
  return `${h % 12 === 0 ? 12 : h % 12}:${String(m).padStart(2, '0')} ${h >= 12 ? 'PM' : 'AM'}`
}

/** "Sat, Dec 27" for a YYYY-MM-DD dining date. */
export function shortDate(d: string): string {
  return new Date(`${d}T12:00:00`).toLocaleDateString('en-US', {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
  })
}

/** A release instant in Pacific time: "Fri, Dec 26, 10:00 PM". */
export function when(iso: string): string {
  return new Date(iso).toLocaleString('en-US', {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZone: 'America/Los_Angeles',
  })
}

const LA = 'America/Los_Angeles'
const LEAD_MINUTES = 30 // no point searching a table that starts in five minutes

/** Today's date and minutes past midnight, in Pacific time (every venue here is Pacific). */
function nowPacific(): { day: string; minutes: number } {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: LA,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(new Date())
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? '0'
  return { day: `${get('year')}-${get('month')}-${get('day')}`, minutes: Number(get('hour')) * 60 + Number(get('minute')) }
}

function nextDay(d: string): string {
  return new Date(Date.parse(`${d}T12:00:00Z`) + 86_400_000).toISOString().slice(0, 10)
}

/** Dining times you can still pick on a date: all of them, except earlier today. */
export function timesFor(date: string): string[] {
  const now = nowPacific()
  if (date > now.day) return TIMES
  if (date < now.day) return []
  return TIMES.filter((t) => {
    const [h, m] = t.split(':').map(Number)
    return h * 60 + m >= now.minutes + LEAD_MINUTES
  })
}

/** The first date with a time left: today, or tomorrow once tonight's last slot has passed. */
export function firstDay(): string {
  const today = nowPacific().day
  return timesFor(today).length > 0 ? today : nextDay(today)
}

/**
 * Whether a date typed into a date box is finished: browsers report partial years as
 * "0002-12-22", "0020-12-22"… while someone types, and those must not count yet.
 */
export function completeDate(d: string, min: string): boolean {
  return /^\d{4}-\d{2}-\d{2}$/.test(d) && d.slice(0, 4) >= min.slice(0, 4)
}

/** Pull a date and time forward so they are never in the past. */
export function bookable(date: string, time: string): { date: string; time: string } {
  const min = firstDay()
  const d = date < min ? min : date
  const times = timesFor(d)
  return { date: d, time: times.includes(time) ? time : (times.find((t) => t > time) ?? times[0]) }
}
