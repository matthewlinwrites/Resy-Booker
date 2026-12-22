import { describe, expect, it } from 'vitest'
import { matchPlaces } from './places'

const p = (name: string, city = 'San Francisco') => ({ id: `${name}/${city}`, name, city })
const all = [
  p('Protégé', 'Palo Alto'),
  p('Hono - Izakaya & Sushi', 'Campbell'),
  p('Doma Sushi'),
  p('Sushi Roku', 'Palo Alto'),
  p("Angie's Pizza"),
  p('Nari'),
  p('Binari'),
  p('Nari Bar'),
]
const find = (q: string) => matchPlaces(all, q).map((x) => x.name)

describe('matchPlaces', () => {
  it('ignores accents, case and punctuation', () => {
    expect(find('protege')).toEqual(['Protégé'])
    expect(find('ANGIES')).toEqual(["Angie's Pizza"])
    expect(find('izakaya and sushi')).toEqual(['Hono - Izakaya & Sushi'])
  })
  it('puts the exact name first, then starts-with, then inside', () => {
    expect(find('nari')).toEqual(['Nari', 'Nari Bar', 'Binari'])
    expect(find('sushi')).toEqual(['Sushi Roku', 'Doma Sushi', 'Hono - Izakaya & Sushi'])
  })
  it('takes the city too', () => {
    expect(find('sushi palo alto')).toEqual(['Sushi Roku'])
    expect(find('campbell')).toEqual(['Hono - Izakaya & Sushi'])
  })
  it('offers nothing for an empty box or no match, and caps the list', () => {
    expect(find('  - ')).toEqual([])
    expect(find('xyzzy')).toEqual([])
    expect(matchPlaces(all, 'i', 2)).toHaveLength(2)
  })
})
