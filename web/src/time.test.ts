import { describe, expect, it } from 'vitest'
import { TIMES, bookable, clock, completeDate, defaultDay, mealAt } from './time'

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

describe('defaultDay', () => {
  it('is today up to and including 5:00 PM', () => {
    expect(defaultDay(new Date(2026, 11, 22, 9, 0))).toBe('2026-12-22')
    expect(defaultDay(new Date(2026, 11, 22, 17, 0))).toBe('2026-12-22')
  })
  it('is tomorrow after 5:00 PM, across month and year ends', () => {
    expect(defaultDay(new Date(2026, 11, 22, 17, 1))).toBe('2026-12-23')
    expect(defaultDay(new Date(2026, 11, 31, 20, 0))).toBe('2027-01-01')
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
