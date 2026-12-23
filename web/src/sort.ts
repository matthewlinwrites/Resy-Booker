import type { Venue } from './api'

/**
 * 0 open at your time · 1 hours unknown or unconfirmed (or a holiday) · 2 open that day but not at your time ·
 * 3 closed that day. Only 0 is listed as open; 1 is listed apart; 2 and 3 fold away.
 */
export const rank = (v: Venue): 0 | 1 | 2 | 3 =>
  v.for_date?.open_state === 'closed' ? 3 : v.for_date?.open_at_time === false ? 2 : v.for_date && v.for_date.open_at_time !== true ? 1 : 0

/** What the map says about a place at the chosen time. Same groups as the list beside it. */
export type OpenThen = 'open' | 'unsure' | 'closed'
export const openThen = (v: Venue): OpenThen => (['open', 'unsure', 'closed', 'closed'] as const)[rank(v)]

export type SortBy = 'distance' | 'rating'

/**
 * Comparator for result lists. Places that may seat you (open at your time, or hours unknown) come
 * before places open that day but not at your time; within each, highest rated or nearest as
 * chosen, nearest breaking ties. Known-open and unknown-hours share a tier on purpose: most
 * venues have no hours yet, and splitting them made "Highest rated" look unsorted.
 */
export function compareVenues(sortBy: SortBy, stars: (v: Venue) => number) {
  const miles = (v: Venue) => v.distance_miles ?? Infinity
  return (a: Venue, b: Venue): number =>
    Number(rank(a) >= 2) - Number(rank(b) >= 2) ||
    (sortBy === 'rating' ? stars(b) - stars(a) : 0) ||
    miles(a) - miles(b)
}
