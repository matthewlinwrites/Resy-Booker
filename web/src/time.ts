export const TIMES = [
  '11:30', '12:00', '12:30', '13:00', '13:30',
  '17:00', '17:30', '18:00', '18:30', '19:00', '19:30', '20:00', '20:30', '21:00', '21:30',
]

export function isoDay(offset: number): string {
  return new Date(Date.now() + offset * 86_400_000).toLocaleDateString('en-CA') // YYYY-MM-DD, local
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

/** Pull a date and time forward so they are never in the past. */
export function bookable(date: string, time: string): { date: string; time: string } {
  const min = firstDay()
  const d = date < min ? min : date
  const times = timesFor(d)
  return { date: d, time: times.includes(time) ? time : (times.find((t) => t > time) ?? times[0]) }
}
