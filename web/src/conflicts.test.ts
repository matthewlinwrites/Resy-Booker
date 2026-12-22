import { describe, expect, it } from 'vitest'
import type { Booking, CalendarItem } from './api'
import { findConflicts } from './conflicts'

const DAY = '2027-01-08'
const booking = (time: string, extra: Partial<Booking> = {}): Booking => ({
  id: `b${time}`,
  venue_id: null,
  name: 'Hono',
  city: 'Campbell',
  date: DAY,
  time,
  party: 2,
  resy_url: null,
  google_event_id: null,
  google_link: null,
  calendar_error: null,
  ...extra,
})
const event = (from: string, to: string, extra: Partial<CalendarItem> = {}): CalendarItem => ({
  id: 'e1',
  summary: 'Tennis',
  start: `${DAY}T${from}:00-08:00`,
  end: `${DAY}T${to}:00-08:00`,
  all_day: false,
  location: null,
  html_link: null,
  kind: null,
  busy: true,
  ...extra,
})
const titles = (time: string, b: Booking[], e: CalendarItem[] = [], ignore?: Booking) =>
  findConflicts(DAY, time, b, e, ignore).map((c) => c.title)

describe('findConflicts', () => {
  it('treats dinner as two hours, and back to back as fine', () => {
    const at7 = [booking('19:00')]
    expect(findConflicts(DAY, '20:30', at7, [])).toEqual([{ title: 'Dinner at Hono', when: '7:00 PM – 9:00 PM' }])
    expect(titles('17:30', at7)).toEqual(['Dinner at Hono'])
    expect(titles('17:00', at7)).toEqual([])
    expect(titles('21:00', at7)).toEqual([])
    expect(findConflicts('2027-01-09', '19:00', at7, [])).toEqual([])
  })

  it('checks calendar events, including ones that start mid-dinner', () => {
    expect(titles('19:00', [], [event('20:30', '22:00')])).toEqual(['Tennis'])
    expect(titles('19:00', [], [event('17:00', '19:00')])).toEqual([])
    expect(titles('19:00', [], [event('21:00', '22:00')])).toEqual([])
  })

  it('skips free events and opening reminders', () => {
    expect(titles('19:00', [], [event('19:00', '20:00', { busy: false })])).toEqual([])
    expect(titles('19:00', [], [event('19:00', '19:15', { kind: 'opening' })])).toEqual([])
  })

  it('counts a booking and its calendar event once', () => {
    const b = booking('19:00', { google_event_id: 'e1' })
    expect(titles('19:00', [b], [event('19:00', '21:00', { kind: 'dinner' })])).toEqual(['Dinner at Hono'])
  })

  it("doesn't clash with the booking being moved, or its event", () => {
    const b = booking('19:00', { google_event_id: 'e1' })
    expect(titles('19:30', [b], [event('19:00', '21:00')], b)).toEqual([])
  })

  it('warns on busy all-day events, end date exclusive', () => {
    const trip = event('', '', { all_day: true, start: '2027-01-07', end: DAY, summary: 'Tahoe' })
    expect(titles('19:00', [], [trip])).toEqual([])
    expect(findConflicts(DAY, '19:00', [], [{ ...trip, end: '2027-01-09' }])).toEqual([
      { title: 'Tahoe', when: 'all day' },
    ])
  })
})

describe('a dinner you just booked', () => {
  it("doesn't clash with itself or its own calendar event, but other plans still do", () => {
    const mine = booking('19:00', { id: 'just', google_event_id: 'g-just' })
    const copy = event('19:00', '21:00', { id: 'g-just', summary: 'Dinner at Hono (2)', kind: 'dinner' })
    const tennis = event('18:30', '20:00', { id: 'e2' })
    expect(titles('19:00', [mine], [copy, tennis], mine)).toEqual(['Tennis'])
    expect(titles('19:00', [mine], [copy], mine)).toEqual([])
  })
})
