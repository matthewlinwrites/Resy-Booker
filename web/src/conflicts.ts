import { useCallback, useEffect, useState } from 'react'
import { api, type Booking, type CalendarItem } from './api'
import { addDays, localDate, localIso } from './calendar'
import { pacific } from './bookings'
import { mealAt } from './time'

/** How long we assume a meal takes; matches the event the server puts on Google Calendar. */
export const MEAL_MINUTES = 120

/** Something you already have on that overlaps a dinner. */
export interface Conflict {
  title: string
  when: string // "6:30 PM – 8:30 PM" or "all day"
}

const clockAt = (ms: number) =>
  new Date(ms).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', timeZone: 'America/Los_Angeles' })

/**
 * What a dinner at ``date`` ``time`` would overlap. Back to back is fine. Skipped: events marked
 * free, "opens now" reminders, and ``ignore``, the booking being moved to a new time.
 */
export function findConflicts(
  date: string,
  time: string,
  bookings: Booking[],
  events: CalendarItem[],
  ignore?: Booking,
): Conflict[] {
  const start = pacific(date, time).getTime()
  const end = start + MEAL_MINUTES * 60_000
  const out: (Conflict & { from: number })[] = []
  const add = (title: string, from: number, to: number) => {
    if (from < end && to > start) out.push({ title, when: `${clockAt(from)} – ${clockAt(to)}`, from })
  }
  for (const b of bookings) {
    if (b.id === ignore?.id) continue
    const from = pacific(b.date, b.time).getTime()
    add(`${mealAt(b.time)} at ${b.name}`, from, from + MEAL_MINUTES * 60_000)
  }
  // A booking and its own calendar event are one plan, not two.
  const ours = new Set([...bookings, ...(ignore ? [ignore] : [])].map((b) => b.google_event_id))
  for (const e of events) {
    if (!e.busy || e.kind === 'opening' || ours.has(e.id)) continue
    if (!e.all_day) add(e.summary, Date.parse(e.start), Date.parse(e.end))
    else if (e.start <= date && (date < e.end || date === e.start))
      out.push({ title: e.summary, when: 'all day', from: 0 })
  }
  return out.sort((a, b) => a.from - b.from).map(({ title, when }) => ({ title, when }))
}

/** Everything on the connected Google Calendar that day. */
export const eventsOn = (date: string) =>
  api.calendarEvents(localIso(localDate(date)), localIso(addDays(localDate(date), 1)))

/** Clashes for the date and time on screen, plus a fresh check for the moment a booking is saved. */
/** `ignore`: a booking that shouldn't count against the search on screen (the one you just made from it). */
export function useConflicts(date: string, time: string, bookings: Booking[], connected: boolean, ignore?: Booking) {
  const [day, setDay] = useState<{ date: string; events: CalendarItem[] | null } | null>(null)
  useEffect(() => {
    if (!connected) return
    let stale = false
    eventsOn(date)
      .then((events) => !stale && setDay({ date, events }))
      .catch(() => !stale && setDay({ date, events: null }))
    return () => {
      stale = true
    }
  }, [date, connected])
  const loaded = connected && day?.date === date ? day : null

  /** Asks Google again, since plans change; if it can't be reached, checks your bookings alone. */
  const check = useCallback(
    async (t: string, ignore?: Booking) =>
      findConflicts(date, t, bookings, connected ? await eventsOn(date).catch(() => []) : [], ignore),
    [date, bookings, connected],
  )
  return {
    now: findConflicts(date, time, bookings, loaded?.events ?? [], ignore),
    calendarFailed: loaded !== null && loaded.events === null,
    check,
  }
}
