import { describe, expect, it } from 'vitest'
import type { Venue } from './api'
import { relaxed } from './relaxed'

const venue = (
  over: Partial<Venue> & { cuisine?: string[]; walkIns?: boolean },
): Venue =>
  ({
    id: 'x',
    name: 'Adachi',
    city: 'Mountain View',
    distance_miles: 7,
    fields: {
      ...(over.cuisine ? { cuisine: { value: { groups: over.cuisine } } } : {}),
      ...(over.walkIns !== undefined
        ? { walk_ins: { value: { accepted: over.walkIns } } }
        : {}),
    },
    ...over,
  }) as unknown as Venue

describe('relaxed', () => {
  it('names a swapped cuisine and a different city', () => {
    expect(
      relaxed(venue({ cuisine: ['Japanese'] }), {
        cuisine: 'Scandinavian',
        miles: 0,
        where: 'Cupertino',
      }),
    ).toEqual(['Japanese, not Scandinavian', 'In Mountain View, 7 mi away'])
  })
  it('names a distance past the one asked for', () => {
    expect(
      relaxed(venue({ cuisine: ['Japanese'] }), {
        cuisine: 'Japanese',
        miles: 5,
        where: 'Cupertino',
      }),
    ).toEqual(['7 mi away, past your 5 mi'])
  })
  it('flags walk-ins only when asked for and not confirmed', () => {
    const asked = { miles: 10, where: 'Cupertino', walkIns: true }
    expect(relaxed(venue({ walkIns: false }), asked)).toEqual([
      'Walk-ins not confirmed',
    ])
    expect(relaxed(venue({ walkIns: true }), asked)).toEqual([])
  })
  it('says nothing when the fallback matches the search', () => {
    expect(
      relaxed(venue({ cuisine: ['Japanese'] }), {
        cuisine: 'Japanese',
        miles: 10,
        where: 'Cupertino',
      }),
    ).toEqual([])
  })
})
