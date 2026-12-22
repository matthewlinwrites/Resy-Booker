import { describe, expect, it } from 'vitest'
import type { CalendarItem } from './api'
import { addDays, groupWeek, layoutDay, localDate, localIso, startOfWeek, weekTitle } from './calendar'

// npm test runs with TZ=America/Los_Angeles, so these read as Pacific wall-clock times.
const ev = (id: string, start: string, end: string, extra: Partial<CalendarItem> = {}): CalendarItem => ({
  id,
  summary: id,
  start,
  end,
  all_day: false,
  location: null,
  html_link: null,
  kind: null,
  busy: true,
  ...extra,
})

describe('dates', () => {
  it('weeks start on Sunday', () => {
    const s = startOfWeek(new Date(2026, 11, 23, 19, 30)) // Wed Dec 23
    expect(s).toEqual(new Date(2026, 11, 20))
    expect(weekTitle(s)).toBe('Dec 20 – 26, 2026')
    expect(weekTitle(new Date(2026, 11, 27))).toBe('Dec 27, 2026 – Jan 2, 2027')
  })

  it('adds calendar days across the spring DST change', () => {
    const sat = new Date(2027, 2, 13) // DST starts Sun Mar 14 2027
    expect(addDays(sat, 1)).toEqual(new Date(2027, 2, 14))
    expect(addDays(sat, 2).getHours()).toBe(0) // still midnight, not 1 AM
  })

  it('formats local time with its offset, as the API requires', () => {
    expect(localIso(new Date(2027, 0, 3))).toBe('2027-01-03T00:00:00-08:00')
    expect(localIso(new Date(2027, 6, 4, 18, 5))).toBe('2027-07-04T18:05:00-07:00')
  })

  it('reads an all-day date as local midnight', () => {
    expect(localDate('2027-01-09')).toEqual(new Date(2027, 0, 9))
  })
})

describe('groupWeek', () => {
  const week = new Date(2027, 0, 3) // Sun Jan 3

  it('puts all-day events on each day they cover, end exclusive', () => {
    const trip = ev('Tahoe', '2027-01-08', '2027-01-10', { all_day: true })
    const days = groupWeek([trip], week)
    expect(days.map((d) => d.allDay.length)).toEqual([0, 0, 0, 0, 0, 1, 1])
  })

  it('sorts timed events within a day and drops ones outside the week', () => {
    const days = groupWeek(
      [
        ev('dinner', '2027-01-08T19:30:00-08:00', '2027-01-08T21:30:00-08:00'),
        ev('lunch', '2027-01-08T12:00:00-08:00', '2027-01-08T13:00:00-08:00'),
        ev('next week', '2027-01-11T12:00:00-08:00', '2027-01-11T13:00:00-08:00'),
      ],
      week,
    )
    expect(days[5].timed.map((x) => x.id)).toEqual(['lunch', 'dinner'])
    expect(days.flatMap((d) => d.timed)).toHaveLength(2)
  })

  it('places a UTC timestamp on its Pacific day', () => {
    // 03:00Z on Jan 9 is 7 PM on Fri Jan 8 in San Francisco.
    const days = groupWeek([ev('late', '2027-01-09T03:00:00Z', '2027-01-09T05:00:00Z')], week)
    expect(days[5].timed).toHaveLength(1)
  })
})

describe('layoutDay', () => {
  it('puts overlapping events side by side and leaves others full width', () => {
    const placed = layoutDay([
      ev('a', '2027-01-08T18:00:00-08:00', '2027-01-08T20:00:00-08:00'),
      ev('b', '2027-01-08T19:00:00-08:00', '2027-01-08T21:00:00-08:00'),
      ev('c', '2027-01-08T22:00:00-08:00', '2027-01-08T23:00:00-08:00'),
    ])
    const by = Object.fromEntries(placed.map((p) => [p.item.id, p]))
    expect([by.a.col, by.a.cols, by.b.col, by.b.cols]).toEqual([0, 2, 1, 2])
    expect([by.c.col, by.c.cols]).toEqual([0, 1])
  })

  it('stops an event that crosses midnight at the bottom of the day, and gives short ones room', () => {
    const [late] = layoutDay([ev('late', '2027-01-08T23:00:00-08:00', '2027-01-09T01:00:00-08:00')])
    expect([late.startMin, late.endMin]).toEqual([23 * 60, 24 * 60])
    const [blip] = layoutDay([ev('blip', '2027-01-08T09:00:00-08:00', '2027-01-08T09:05:00-08:00')])
    expect(blip.endMin - blip.startMin).toBe(20)
  })
})
