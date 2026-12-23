import { useCallback, useEffect, useState } from 'react'
import { api, type Booking, type BookingIn } from './api'
import { mealAt } from './time'

export type { Booking }

/** Where bookings lived before accounts: this browser only. Moved to the account once, then cleared. */
const LEGACY_KEY = 'tablefortwo.bookings'

interface LegacyBooking {
  id: string
  venueId: string
  name: string
  city: string
  date: string
  time: string
  party: number
  resyUrl: string | null
}

async function moveLegacyBookings(): Promise<boolean> {
  let old: LegacyBooking[] = []
  try {
    old = JSON.parse(localStorage.getItem(LEGACY_KEY) ?? '[]') as LegacyBooking[]
  } catch {
    /* unreadable: nothing to move */
  }
  if (old.length === 0) return false
  // Sent with their old ids, so a second attempt (two tabs, a retry) can't duplicate them.
  for (const b of old) {
    await api.saveBooking({
      id: b.id,
      venue_id: b.venueId,
      name: b.name,
      city: b.city,
      date: b.date,
      time: b.time,
      party: b.party,
      resy_url: b.resyUrl,
    })
  }
  localStorage.removeItem(LEGACY_KEY)
  return true
}

export interface BookingStore {
  items: Booking[]
  /** Saves to your account; the server also puts it on your Google Calendar if connected. */
  add: (b: BookingIn) => Promise<Booking>
  addToCalendar: (id: string) => Promise<Booking>
  /** Changes your record of it, and its Google Calendar event. Not the reservation on Resy. */
  update: (id: string, b: { date: string; time: string; party: number }) => Promise<Booking>
  /** Removes it, and its Google Calendar event. Resolves to a calendar problem, if any. */
  remove: (id: string) => Promise<string | null>
  error: string | null
}

/** The signed-in person's bookings, kept on the server so they follow them to any device. */
export function useBookings(signedIn: boolean): BookingStore {
  const [items, setItems] = useState<Booking[]>([])
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    api
      .bookings()
      .then((xs) => {
        setItems(xs)
        setError(null)
      })
      .catch((e: Error) => setError(e.message))
  }, [])

  useEffect(() => {
    if (!signedIn) return
    moveLegacyBookings()
      .catch(() => false) // try again next visit; the old list is only cleared after it's sent
      .finally(load)
  }, [load, signedIn])

  const replace = (b: Booking) => setItems((xs) => [...xs.filter((x) => x.id !== b.id), b])

  const add = async (b: BookingIn) => {
    const saved = await api.saveBooking(b)
    replace(saved)
    return saved
  }
  const addToCalendar = async (id: string) => {
    const saved = await api.bookingToCalendar(id)
    replace(saved)
    return saved
  }
  const update = async (id: string, b: { date: string; time: string; party: number }) => {
    const saved = await api.updateBooking(id, b)
    replace(saved)
    return saved
  }
  const remove = async (id: string) => {
    const r = await api.deleteBooking(id)
    setItems((xs) => xs.filter((x) => x.id !== id))
    return r.calendar_error
  }
  return { items, add, addToCalendar, update, remove, error }
}

export function upcoming(items: Booking[], today: string): Booking[] {
  return items
    .filter((b) => b.date >= today)
    .sort((a, b) => (a.date + a.time).localeCompare(b.date + b.time))
}

// --- Calendar files (.ics), built locally and downloaded; nothing leaves the browser ---

const stamp = (d: Date) => d.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '')
const esc = (s: string) => s.replace(/([,;\\])/g, '\\$1')

function ics(uid: string, start: Date, minutes: number, title: string, body: string, url?: string) {
  const end = new Date(start.getTime() + minutes * 60_000)
  return [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//Resy Booker//EN',
    'BEGIN:VEVENT',
    `UID:${uid}@tablefortwo.local`,
    `DTSTAMP:${stamp(new Date())}`,
    `DTSTART:${stamp(start)}`,
    `DTEND:${stamp(end)}`,
    `SUMMARY:${esc(title)}`,
    `DESCRIPTION:${esc(body)}`,
    ...(url ? [`URL:${url}`] : []),
    'BEGIN:VALARM',
    'ACTION:DISPLAY',
    `DESCRIPTION:${esc(title)}`,
    'TRIGGER:-PT10M',
    'END:VALARM',
    'END:VEVENT',
    'END:VCALENDAR',
  ].join('\r\n')
}

function download(name: string, text: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([text], { type: 'text/calendar' }))
  a.download = name
  a.click()
  URL.revokeObjectURL(a.href)
}

/** Pacific wall-clock date + time to an instant (the app only covers the Bay Area). */
export function pacific(date: string, time: string): Date {
  const guess = new Date(`${date}T${time}:00Z`)
  const offset =
    new Date(guess.toLocaleString('en-US', { timeZone: 'UTC' })).getTime() -
    new Date(guess.toLocaleString('en-US', { timeZone: 'America/Los_Angeles' })).getTime()
  return new Date(guess.getTime() + offset)
}

export function bookingCalendar(b: Booking) {
  const title = `${mealAt(b.time)} at ${b.name} (${b.party})`
  download(
    `${b.name}.ics`,
    ics(b.id, pacific(b.date, b.time), 120, title, `${b.name}, ${b.city}. Booked on Resy.`, b.resy_url ?? undefined),
  )
}

export function releaseReminder(name: string, opensAt: string, date: string, url: string | null) {
  const title = `Book ${name}: ${date} opens now`
  download(
    `${name} opens.ics`,
    ics(`${name}-${date}`, new Date(opensAt), 15, title, `Reservations for ${date} open now on Resy.`, url ?? undefined),
  )
}
