import { describe, expect, it } from 'vitest'
import { readShared, shareUrl } from './share'

const ID = '3f2a9c1e-5b7d-4e8a-9c21-7d4e5f6a8b90'

describe('share links', () => {
  it('round-trips a booking', () => {
    const url = shareUrl({ venue: ID, date: '2026-12-23', time: '19:00', party: 2 }, 'https://t4two.app')
    expect(url).toBe(`https://t4two.app/?venue=${ID}&date=2026-12-23&time=19%3A00&party=2`)
    expect(readShared(new URL(url).search)).toEqual({ venue: ID, date: '2026-12-23', time: '19:00', party: 2 })
  })

  it('shares just a restaurant', () => {
    const url = shareUrl({ venue: ID }, 'https://t4two.app')
    expect(readShared(new URL(url).search)).toEqual({ venue: ID })
  })

  it('ignores links without a venue, or with a malformed one', () => {
    expect(readShared('')).toBeNull()
    expect(readShared('?google=connected')).toBeNull()
    expect(readShared('?venue=../../admin')).toBeNull()
  })

  it('drops malformed details but keeps the restaurant', () => {
    expect(readShared(`?venue=${ID}&date=tomorrow&time=7pm&party=99`)).toEqual({ venue: ID })
  })
})
