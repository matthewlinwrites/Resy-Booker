import { describe, expect, it } from 'vitest'
import { TIMES, bookable, clock, completeDate, defaultSlot, mealAt } from './time'

describe('TIMES', () => {
  it('runs every half hour from 9:30 AM to 9:30 PM', () => {
    expect(TIMES).toHaveLength(25)
    expect(TIMES.slice(0, 3)).toEqual(['09:30', '10:00', '10:30'])
    expect([clock(TIMES[0]), clock(TIMES[24])]).toEqual(['9:30 AM', '9:30 PM'])
    expect([...TIMES].sort()).toEqual(TIMES) // zero-padded, so text order is time order
  })

  it('names the meal by the time', () => {
    expect(['09:30', '10:30', '11:00', '15:30', '16:00', '21:30'].map(mealAt)).toEqual(
      ['Breakfast', 'Breakfast', 'Lunch', 'Lunch', 'Dinner', 'Dinner'])
  })

  it('keeps an afternoon time on a future date', () => {
    expect(bookable('2099-01-08', '15:30')).toEqual({ date: '2099-01-08', time: '15:30' })
  })
})

describe('defaultSlot', () => {
  const at = (h: number, m = 0) => ({ day: '2026-12-22', minutes: h * 60 + m })
  it('is tonight at 7:00 while 7:00 is still ahead', () => {
    expect(defaultSlot(at(9))).toEqual({ date: '2026-12-22', time: '19:00' })
    expect(defaultSlot(at(18, 30))).toEqual({ date: '2026-12-22', time: '19:00' })
  })
  it('bumps the time, not the day, once 7:00 is too soon', () => {
    expect(defaultSlot(at(18, 45))).toEqual({ date: '2026-12-22', time: '19:30' })
    expect(defaultSlot(at(20))).toEqual({ date: '2026-12-22', time: '20:30' })
    expect(defaultSlot(at(21))).toEqual({ date: '2026-12-22', time: '21:30' })
  })
  it('moves to tomorrow at 7:00 only after the last slot, across a year end', () => {
    expect(defaultSlot(at(21, 15))).toEqual({ date: '2026-12-23', time: '19:00' })
    expect(defaultSlot({ day: '2026-12-31', minutes: 22 * 60 })).toEqual({ date: '2027-01-01', time: '19:00' })
  })
})

describe('completeDate', () => {
  it('waits while the year is still being typed', () => {
    for (const partial of ['0002-12-22', '0020-12-22', '0202-12-22', '', '2026-1']) {
      expect(completeDate(partial, '2026-12-22')).toBe(false)
    }
  })
  it('counts a full date from this year on, even an earlier day (bookable moves it up)', () => {
    expect(completeDate('2026-12-24', '2026-12-22')).toBe(true)
    expect(completeDate('2027-01-05', '2026-12-22')).toBe(true)
    expect(completeDate('2026-12-01', '2026-12-22')).toBe(true)
  })
})
