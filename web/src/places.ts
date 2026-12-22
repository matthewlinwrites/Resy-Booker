import type { PlaceName } from './api'

/** "Protégé" and "protege", "Angie's" and "angies" are the same thing to someone typing. */
export const plain = (s: string) =>
  s
    .normalize('NFD')
    .replace(/\p{M}/gu, '')
    .toLowerCase()
    .replace(/['’.]/g, '')
    .replace(/&/g, ' and ')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()

/**
 * Restaurants matching what's typed so far, best first: the whole name, then names that start with
 * it, then a later word that does, then anywhere. The city can be typed too ("sushi palo alto").
 */
export function matchPlaces(places: PlaceName[], typed: string, max = 7): PlaceName[] {
  const q = plain(typed)
  if (!q) return []
  const score = (p: PlaceName) => {
    const name = plain(p.name)
    if (name === q) return 0
    if (name.startsWith(q)) return 1
    if (` ${name}`.includes(` ${q}`)) return 2
    if (name.includes(q)) return 3
    const words = ` ${name} ${plain(p.city)}`
    return q.split(' ').every((w) => words.includes(` ${w}`)) ? 4 : null
  }
  return places
    .map((p) => ({ p, s: score(p) }))
    .filter((x): x is { p: PlaceName; s: 0 | 1 | 2 | 3 | 4 } => x.s !== null)
    .sort((a, b) => a.s - b.s || a.p.name.localeCompare(b.p.name))
    .slice(0, max)
    .map((x) => x.p)
}
