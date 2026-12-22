import { useEffect, useState } from 'react'

/** A reservation the diner made on Resy and told us about. Lives in this browser only. */
export interface Booking {
  id: string
  venueId: string
  name: string
  city: string
  date: string // YYYY-MM-DD
  time: string // HH:MM, 24h
  party: number
  resyUrl: string | null
}

const KEY = 'tablefortwo.bookings'

function load(): Booking[] {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? '[]') as Booking[]
  } catch {
    return []
  }
}

export function useBookings(): [Booking[], (b: Omit<Booking, 'id'>) => void, (id: string) => void] {
  const [items, setItems] = useState<Booking[]>(load)
  useEffect(() => localStorage.setItem(KEY, JSON.stringify(items)), [items])
  const add = (b: Omit<Booking, 'id'>) =>
    setItems((xs) => [...xs, { ...b, id: crypto.randomUUID() }])
  const remove = (id: string) => setItems((xs) => xs.filter((x) => x.id !== id))
  return [items, add, remove]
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
    'PRODID:-//Table for Two//EN',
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
  const title = `Dinner at ${b.name} (${b.party})`
  download(
    `${b.name}.ics`,
    ics(b.id, pacific(b.date, b.time), 120, title, `${b.name}, ${b.city}. Booked on Resy.`, b.resyUrl ?? undefined),
  )
}

export function releaseReminder(name: string, opensAt: string, date: string, url: string | null) {
  const title = `Book ${name}: ${date} opens now`
  download(
    `${name} opens.ics`,
    ics(`${name}-${date}`, new Date(opensAt), 15, title, `Reservations for ${date} open now on Resy.`, url ?? undefined),
  )
}
