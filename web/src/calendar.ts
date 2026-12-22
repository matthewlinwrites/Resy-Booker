import type { CalendarItem } from './api'

/** Dates and layout for the week view. Times are shown in the browser's own time zone. */

export const DAY_MS = 86_400_000

export function startOfDay(d: Date): Date {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate())
}

export function addDays(d: Date, n: number): Date {
  // Calendar arithmetic, not +24h: a DST day is 23 or 25 hours long.
  return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n)
}

/** Weeks start on Sunday, like Google Calendar's US default. */
export function startOfWeek(d: Date): Date {
  const day = startOfDay(d)
  return addDays(day, -day.getDay())
}

export function sameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()
}

/** RFC 3339 with the local offset ("2027-01-03T00:00:00-08:00"), which the API requires. */
export function localIso(d: Date): string {
  const pad = (n: number) => String(Math.abs(n)).padStart(2, '0')
  const off = -d.getTimezoneOffset()
  const sign = off >= 0 ? '+' : '-'
  return (
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` +
    `T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}` +
    `${sign}${pad(Math.trunc(off / 60))}:${pad(off % 60)}`
  )
}

/** A YYYY-MM-DD all-day date as local midnight (not UTC midnight, which is the day before here). */
export function localDate(ymd: string): Date {
  const [y, m, d] = ymd.split('-').map(Number)
  return new Date(y, m - 1, d)
}

export function weekTitle(start: Date): string {
  const end = addDays(start, 6)
  const month = (d: Date) => d.toLocaleDateString(undefined, { month: 'short' })
  if (start.getFullYear() !== end.getFullYear())
    return `${month(start)} ${start.getDate()}, ${start.getFullYear()} – ${month(end)} ${end.getDate()}, ${end.getFullYear()}`
  if (start.getMonth() !== end.getMonth())
    return `${month(start)} ${start.getDate()} – ${month(end)} ${end.getDate()}, ${end.getFullYear()}`
  return `${month(start)} ${start.getDate()} – ${end.getDate()}, ${end.getFullYear()}`
}

export interface Day {
  date: Date
  allDay: CalendarItem[]
  timed: CalendarItem[]
}

/** Seven days from ``start``; all-day events appear on every day they cover (end is exclusive). */
export function groupWeek(items: CalendarItem[], start: Date): Day[] {
  const days: Day[] = Array.from({ length: 7 }, (_, i) => ({ date: addDays(start, i), allDay: [], timed: [] }))
  for (const it of items) {
    if (it.all_day) {
      const s = localDate(it.start)
      const e = localDate(it.end)
      for (const d of days) if (d.date >= s && (d.date < e || sameDay(d.date, s))) d.allDay.push(it)
    } else {
      // A timed event shows on the day it starts; one that crosses midnight stops at the bottom.
      const s = new Date(it.start)
      const d = days.find((x) => sameDay(x.date, s))
      if (d) d.timed.push(it)
    }
  }
  for (const d of days) d.timed.sort((a, b) => Date.parse(a.start) - Date.parse(b.start))
  return days
}

export interface Placed {
  item: CalendarItem
  startMin: number
  endMin: number
  col: number
  cols: number
}

const minutes = (d: Date) => d.getHours() * 60 + d.getMinutes()

/** Overlapping events sit side by side in columns, as in Google's week view. */
export function layoutDay(timed: CalendarItem[]): Placed[] {
  const placed: Placed[] = timed
    .map((item) => {
      const s = new Date(item.start)
      const e = new Date(item.end)
      const startMin = minutes(s)
      const endMin = sameDay(s, e) ? minutes(e) : 24 * 60
      return { item, startMin, endMin: Math.max(endMin, startMin + 20), col: 0, cols: 1 }
    })
    .sort((a, b) => a.startMin - b.startMin || b.endMin - a.endMin)

  let cluster: Placed[] = []
  let clusterEnd = -1
  let colEnds: number[] = []
  const flush = () => {
    for (const p of cluster) p.cols = colEnds.length
    cluster = []
    colEnds = []
  }
  for (const p of placed) {
    if (p.startMin >= clusterEnd) flush()
    let col = colEnds.findIndex((end) => end <= p.startMin)
    if (col === -1) {
      col = colEnds.length
      colEnds.push(p.endMin)
    } else {
      colEnds[col] = p.endMin
    }
    p.col = col
    cluster.push(p)
    clusterEnd = Math.max(clusterEnd, p.endMin)
  }
  flush()
  return placed
}

export function timeRange(it: CalendarItem): string {
  if (it.all_day) return 'All day'
  const f = (s: string) => new Date(s).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
  return `${f(it.start)} – ${f(it.end)}`
}
