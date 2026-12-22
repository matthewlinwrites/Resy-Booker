import { describe, expect, it } from 'vitest'
import type { SharedList, Venue } from './api'
import { byAgreement, wanted, wantedLabel } from './lists'

const ME = 1
const list = (members: [number, string][], picks: Record<string, number[]>): SharedList => ({
  id: 'l',
  name: 'Want to try',
  owner_id: ME,
  members: members.map(([id, name]) => ({ id, name })),
  picks: Object.entries(picks).map(([venue_id, user_ids]) => ({ venue_id, user_ids })),
})
const two: [number, string][] = [[1, 'Matthew'], [2, 'Claire']]
const label = (l: SharedList, v: string) => wantedLabel(wanted(l, v, ME), l.members.length)

describe('who wants a place', () => {
  const l = list(two, { both: [1, 2], hers: [2], mine: [1] })
  it('says so from my side', () => {
    expect(label(l, 'both')).toBe('You both want this')
    expect(label(l, 'hers')).toBe('Claire wants this')
    expect(label(l, 'mine')).toBeNull()
    expect(label(l, 'nobody')).toBeNull()
    expect(wanted(l, 'mine', ME).mine).toBe(true)
  })
  it('is not agreement when the list has only me, or there is no list', () => {
    expect(wanted(list([[1, 'Matthew']], { a: [1] }), 'a', ME).everyone).toBe(false)
    expect(wanted(null, 'a', ME)).toEqual({ mine: false, others: [], everyone: false })
  })
  it('handles a bigger group', () => {
    const three = list([...two, [3, 'Sam']], { all: [1, 2, 3], some: [2, 3] })
    expect(label(three, 'all')).toBe('Everyone wants this')
    expect(label(three, 'some')).toBe('Claire and Sam want this')
  })
})

describe('byAgreement', () => {
  it('puts shared picks first, then nearest, and drops places no longer picked', () => {
    const v = (id: string, miles: number | null) => ({ id, name: id, distance_miles: miles }) as Venue
    const l = list(two, { far: [1, 2], near: [2], mid: [1], unknown: [1] })
    const got = byAgreement(l, [v('unknown', null), v('mid', 5), v('gone', 0), v('near', 1), v('far', 30)])
    expect(got.map((x) => x.id)).toEqual(['far', 'near', 'mid', 'unknown'])
  })
})
