import type { Venue } from './api'

/** What the person asked for, as far as a fallback can break it. */
export interface Asked {
  cuisine?: string
  miles?: number; // 0 or missing: in the city itself
  where: string
  walkIns?: boolean
}

/**
 * How a fallback differs from the search, in words for its card. A fallback is never silent: if it
 * is a different cuisine, farther than asked or not known to take walk-ins, its card says so.
 * Resy Credit and the rating are never relaxed, so they never appear here.
 */
export function relaxed(v: Venue, asked: Asked): string[] {
  const out: string[] = []
  const groups = (v.fields.cuisine?.value.groups as string[] | undefined) ?? []
  if (asked.cuisine && !groups.includes(asked.cuisine)) {
    out.push(
      groups.length
        ? `${groups[0]}, not ${asked.cuisine}`
        : `Not marked ${asked.cuisine}`,
    )
  }
  const d = v.distance_miles
  if (!asked.miles) {
    if (v.city !== asked.where)
      out.push(`In ${v.city}${d !== null ? `, ${d} mi away` : ''}`)
  } else if (d !== null && d > asked.miles) {
    out.push(`${d} mi away, past your ${asked.miles} mi`)
  }
  if (asked.walkIns && v.fields.walk_ins?.value.accepted !== true)
    out.push('Walk-ins not confirmed')
  return out
}
