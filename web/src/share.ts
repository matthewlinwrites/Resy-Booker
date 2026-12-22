/**
 * Share a restaurant (and, for a booking, the date, time and party) as a link to this app.
 * Whoever opens it signs in with their own account and lands on that restaurant with the
 * search filled in. Nothing is stored: the link carries everything.
 */

export interface Shared {
  venue: string
  date?: string // YYYY-MM-DD
  time?: string // HH:MM
  party?: number
}

const DATE = /^\d{4}-\d{2}-\d{2}$/
const TIME = /^\d{2}:\d{2}$/
const ID = /^[0-9a-f-]{36}$/i

export function shareUrl(s: Shared, origin = window.location.origin): string {
  const sp = new URLSearchParams({ venue: s.venue })
  if (s.date) sp.set('date', s.date)
  if (s.time) sp.set('time', s.time)
  if (s.party) sp.set('party', String(s.party))
  return `${origin}/?${sp}`
}

/** What a shared link asks for, or null. Anything malformed is dropped, not trusted. */
export function readShared(search = window.location.search): Shared | null {
  const sp = new URLSearchParams(search)
  const venue = sp.get('venue')
  if (!venue || !ID.test(venue)) return null
  const date = sp.get('date') ?? ''
  const time = sp.get('time') ?? ''
  const party = Number(sp.get('party'))
  return {
    venue,
    date: DATE.test(date) ? date : undefined,
    time: TIME.test(time) ? time : undefined,
    party: Number.isInteger(party) && party >= 1 && party <= 20 ? party : undefined,
  }
}

/** Take the share params off the address bar once they've been used. */
export function clearShared(): void {
  const url = new URL(window.location.href)
  for (const k of ['venue', 'date', 'time', 'party']) url.searchParams.delete(k)
  window.history.replaceState(null, '', url)
}

/** The phone's share sheet when there is one, else the clipboard. */
export async function share(url: string, title: string): Promise<'shared' | 'copied'> {
  if (navigator.share) {
    try {
      await navigator.share({ title, url })
      return 'shared'
    } catch (e) {
      if (e instanceof DOMException && e.name === 'AbortError') throw e // they closed the sheet
    }
  }
  await navigator.clipboard.writeText(url)
  return 'copied'
}
