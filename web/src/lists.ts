import { useCallback, useEffect, useState } from 'react'
import { api, type SharedList, type Venue } from './api'

const ACTIVE = 'tablefortwo.activeList'
const DEFAULT_NAME = 'Want to try'
const REFRESH_MS = 30_000

/** Who wants a place, from one member's point of view. */
export interface Wanted {
  mine: boolean
  others: string[] // names
  everyone: boolean // more than one member, and all of them picked it
}

export function wanted(list: SharedList | null, venueId: string, me: number): Wanted {
  const ids = list?.picks.find((p) => p.venue_id === venueId)?.user_ids ?? []
  const members = list?.members ?? []
  return {
    mine: ids.includes(me),
    others: members.filter((m) => m.id !== me && ids.includes(m.id)).map((m) => m.name),
    everyone: members.length > 1 && members.every((m) => ids.includes(m.id)),
  }
}

export function wantedLabel(w: Wanted, members: number): string | null {
  if (w.everyone) return members === 2 ? 'You both want this' : 'Everyone wants this'
  if (w.others.length === 0) return null
  return `${w.others.join(' and ')} ${w.others.length === 1 ? 'wants' : 'want'} this`
}

/** The places most people picked first, then nearest. */
export function byAgreement(list: SharedList, venues: Venue[]): Venue[] {
  const votes = new Map(list.picks.map((p) => [p.venue_id, p.user_ids.length]))
  return venues
    .filter((v) => votes.has(v.id)) // just unpicked: gone before the refetch
    .sort(
      (a, b) =>
        votes.get(b.id)! - votes.get(a.id)! ||
        (a.distance_miles ?? Infinity) - (b.distance_miles ?? Infinity) ||
        a.name.localeCompare(b.name),
    )
}

/** The invite token this page was opened with (?join=…), if any. */
export const joinToken = () => new URLSearchParams(window.location.search).get('join')
export const inviteLink = (token: string) => `${window.location.origin}/?join=${encodeURIComponent(token)}`
export function clearJoinToken() {
  const url = new URL(window.location.href)
  url.searchParams.delete('join')
  window.history.replaceState(null, '', url)
}

/** Your lists, kept fresh so the other person's picks show up without a reload. */
export function useLists(watching: boolean) {
  const [lists, setLists] = useState<SharedList[]>([])
  const [activeId, setActiveId] = useState(() => localStorage.getItem(ACTIVE))
  const [error, setError] = useState<string | null>(null)
  const active = lists.find((l) => l.id === activeId) ?? lists[0] ?? null

  const load = useCallback(
    () =>
      api.lists().then(
        (xs) => {
          setLists(xs)
          setError(null)
        },
        (e: Error) => setError(`Couldn't load your lists: ${e.message}`),
      ),
    [],
  )
  useEffect(() => {
    load()
    window.addEventListener('focus', load)
    const timer = watching ? setInterval(load, REFRESH_MS) : undefined
    return () => {
      window.removeEventListener('focus', load)
      clearInterval(timer)
    }
  }, [load, watching])

  const select = (id: string) => {
    localStorage.setItem(ACTIVE, id)
    setActiveId(id)
  }
  const put = (l: SharedList) => setLists((xs) => (xs.some((x) => x.id === l.id) ? xs.map((x) => (x.id === l.id ? l : x)) : [...xs, l]))

  const create = async (name: string) => {
    const l = await api.createList(name)
    put(l)
    select(l.id)
    return l
  }
  /** Add or take back your pick on the active list; the first heart ever makes the list. */
  const toggle = async (venueId: string, want: boolean) => {
    const l = active ?? (await create(DEFAULT_NAME))
    put(await (want ? api.pick(l.id, venueId) : api.unpick(l.id, venueId)))
  }
  const join = async (token: string) => {
    const l = await api.acceptInvite(token)
    put(l)
    select(l.id)
  }
  return { lists, active, error, load, select, create, toggle, join }
}

export type Lists = ReturnType<typeof useLists>
