import { describe, expect, it } from 'vitest'
import type { Venue } from './api'
import { compareVenues, openThen, rank } from './sort'

type Open = 'open' | 'closed' | 'unknown'

function venue(name: string, miles: number | null, open: Open = 'unknown', atTime: boolean | null = null): Venue {
  return {
    id: name,
    name,
    distance_miles: miles,
    for_date: { open_state: open, open_at_time: atTime },
  } as unknown as Venue
}

const names = (vs: Venue[]) => vs.map((v) => v.name)

describe('rank', () => {
  it('orders open-at-your-time, unknown, open-but-not-then, closed', () => {
    expect(rank(venue('a', 1, 'open', true))).toBe(0)
    expect(rank(venue('b', 1, 'unknown'))).toBe(1)
    expect(rank(venue('c', 1, 'open', false))).toBe(2)
    expect(rank(venue('d', 1, 'closed', false))).toBe(3)
  })

  it('treats a venue with no per-date answer as open', () => {
    expect(rank({ ...venue('e', 1), for_date: null } as Venue)).toBe(0)
  })
})

describe('openThen', () => {
  it('groups places for the map as the list does', () => {
    expect(openThen(venue('a', 1, 'open', true))).toBe('open')
    expect(openThen(venue('b', 1, 'unknown'))).toBe('unsure')
    expect(openThen(venue('c', 1, 'open', false))).toBe('closed')
    expect(openThen(venue('d', 1, 'closed', false))).toBe('closed')
  })
})

describe('compareVenues', () => {
  // The screenshot from 2026-12-22: Hono had hours, the rest didn't, and "Highest rated" left
  // Haru (4.2) on top of Wagyu Master (4.8).
  const stars: Record<string, number> = { Haru: 4.2, Benihana: 4.4, 'Sushi Roku': 4.7, Wagyu: 4.8, Hono: 4.3 }
  const list = [
    venue('Haru', 1.9),
    venue('Benihana', 5.6),
    venue('Sushi Roku', 6.3),
    venue('Wagyu', 8.3),
    venue('Hono', 10.3, 'open', true),
  ]
  const byStars = (v: Venue) => stars[v.name] ?? 0

  it('sorts by rating across known-open and unknown-hours places', () => {
    expect(names([...list].sort(compareVenues('rating', byStars)))).toEqual([
      'Wagyu',
      'Sushi Roku',
      'Benihana',
      'Hono',
      'Haru',
    ])
  })

  it('sorts by distance when asked', () => {
    expect(names([...list].reverse().sort(compareVenues('distance', byStars)))).toEqual([
      'Haru',
      'Benihana',
      'Sushi Roku',
      'Wagyu',
      'Hono',
    ])
  })

  it('puts places not open at your time after every place that may seat you', () => {
    const late = venue('Late Star', 0.5, 'open', false)
    const sorted = [late, ...list].sort(compareVenues('rating', () => 5))
    expect(sorted.at(-1)?.name).toBe('Late Star')
  })

  it('breaks rating ties by distance, and unrated or unlocated places go last', () => {
    const a = venue('Far', 9)
    const b = venue('Near', 2)
    const c = venue('No location', null)
    const d = venue('Unrated', 1)
    const tie = (v: Venue) => (v.name === 'Unrated' ? 0 : 4.5)
    expect(names([c, a, d, b].sort(compareVenues('rating', tie)))).toEqual(['Near', 'Far', 'No location', 'Unrated'])
  })
})
