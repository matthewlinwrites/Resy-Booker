import { describe, expect, it } from 'vitest'
import type { Venue } from './api'
import { withLiveHours, type LiveHours, type Period } from './hours'

const TODAY = '2026-12-22' // a Tuesday
type ForDate = NonNullable<Venue['for_date']>
const venue = (f: Partial<ForDate> = {}): Venue =>
  ({
    name: 'Hono',
    for_date: { open_state: 'unknown', open_at_time: null, hours: null, hours_note: null, holiday: null, closed_that_date: false, ...f },
  }) as unknown as Venue
const p = (day: number, from: string, to: string, closeDay = day): Period => {
  const at = (d: number, t: string) => ({ day: d, hour: Number(t.split(':')[0]), minute: Number(t.split(':')[1]) })
  return { open: at(day, from), close: at(closeDay, to) }
}
const week = [1, 2, 3, 4, 5].flatMap((d) => [p(d, '11:30', '13:45'), p(d, '17:30', '21:00')])
const live = (x: Partial<LiveHours> = {}): LiveHours => ({ status: 'OPERATIONAL', regular: week, current: week, ...x })
const ask = (date: string, time: string, l: LiveHours | null = live(), f: Partial<ForDate> = {}) => {
  const a = withLiveHours(venue(f), l, date, time, TODAY).for_date!
  return [a.open_state, a.open_at_time, a.hours_note]
}

describe('withLiveHours', () => {
  it('checks the exact time, not just the day', () => {
    const wed = 'Wednesday 11:30 AM–1:45 PM, 5:30 PM–9 PM'
    expect(ask('2026-12-23', '19:00')).toEqual(['open', true, wed])
    expect(ask('2026-12-23', '09:30')).toEqual(['open', false, wed])
    expect(ask('2026-12-23', '15:00')).toEqual(['open', false, wed])
    expect(ask('2026-12-23', '21:00')).toEqual(['open', false, wed]) // closing time isn't open
    expect(ask('2027-01-09', '19:00')).toEqual(['closed', false, 'Closed Saturdays'])
  })

  it('knows a holiday this week, and says so when it can only guess', () => {
    const holiday = { holiday: 'Christmas Day' }
    const current = week.filter((x) => x.open.day !== 5)
    expect(ask('2026-12-25', '19:00', live({ current }), holiday)).toEqual(['closed', false, 'Closed on Christmas Day'])
    expect(ask('2026-12-25', '19:00', live(), holiday)).toEqual([
      'open', true, 'Christmas Day: confirm first · Google lists 11:30 AM–1:45 PM, 5:30 PM–9 PM'])
    const nye = ask('2026-12-31', '19:00', live(), { holiday: "New Year's Eve" }) // more than a week off
    expect(nye).toEqual(['unknown', null, "New Year's Eve: may be closed · usually Thursday 11:30 AM–1:45 PM, 5:30 PM–9 PM"])
  })

  it('handles late nights past midnight, Saturday into Sunday, and places that never close', () => {
    const bar = live({ regular: [p(6, '18:00', '02:00', 0)] })
    expect(ask('2027-01-09', '21:30', bar)[1]).toBe(true)
    expect(ask('2027-01-10', '01:00', bar).slice(0, 2)).toEqual(['open', true])
    expect(ask('2027-01-10', '10:00', bar)[0]).toBe('closed')
    const always = live({ regular: [{ open: { day: 0, hour: 0, minute: 0 }, close: null }] })
    expect(ask('2027-01-10', '09:30', always)).toEqual(['open', true, 'Sunday all day'])
  })

  it('never lists a place that has shut', () => {
    expect(ask('2026-12-23', '19:00', live({ status: 'CLOSED_PERMANENTLY' }))[0]).toBe('closed')
    expect(ask('2026-12-23', '19:00', live({ status: 'CLOSED_TEMPORARILY' }))[2]).toBe('Temporarily closed, says Google')
  })

  it("respects a closure the restaurant announced, and doesn't hide a disagreement", () => {
    const announced = { open_state: 'closed', open_at_time: false, closed_that_date: true, hours_note: 'Closed Dec 23' } as const
    expect(ask('2026-12-23', '19:00', live(), announced)).toEqual(['closed', false, 'Closed Dec 23'])
    const old = { open_state: 'closed', open_at_time: false, hours_note: 'Closed Wednesdays' } as const
    expect(ask('2026-12-23', '19:00', live(), old).slice(0, 2)).toEqual(['unknown', null])
  })

  it('keeps our own record when Google has nothing', () => {
    const ours = { open_state: 'open', open_at_time: true, hours_note: 'Wednesday 5 PM–9 PM' } as const
    expect(ask('2026-12-23', '19:00', null, ours)).toEqual(['open', true, 'Wednesday 5 PM–9 PM'])
    expect(ask('2026-12-23', '19:00', live({ regular: null, current: null }), ours)[1]).toBe(true)
  })
})
