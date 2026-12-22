import { useEffect, useState } from 'react'
import type { Venue } from './api'

/**
 * Google star ratings, fetched live in the browser with the Maps JavaScript API (Places, New).
 *
 * Google's terms let us keep only the place ID. So the venue → place ID match is remembered in
 * localStorage, and the rating itself lives in memory for this page load only.
 *
 * Matching is strict on purpose: a wrong rating is worse than none. A Google result counts only
 * if it sits within MAX_METERS of our pin and its name shares a real word with ours.
 */

const KEY = import.meta.env.VITE_GOOGLE_MAPS_KEY as string | undefined
const IDS = 'tablefortwo.placeIds'
const MAX_METERS = 250
const NO_MATCH = '-'

export interface Rating {
  stars: number
  count: number
  url: string | null
}

interface LatLng {
  lat(): number
  lng(): number
}
interface PlaceResult {
  id: string
  displayName?: string | null
  location?: LatLng | null
  rating?: number | null
  userRatingCount?: number | null
  googleMapsURI?: string | null
  fetchFields(req: { fields: string[] }): Promise<unknown>
}
interface PlacesLib {
  Place: {
    new (opts: { id: string }): PlaceResult
    searchByText(req: {
      textQuery: string
      fields: string[]
      locationBias?: { center: { lat: number; lng: number }; radius: number }
      maxResultCount?: number
    }): Promise<{ places: PlaceResult[] }>
  }
}
declare global {
  interface Window {
    google?: { maps?: { importLibrary(name: string): Promise<unknown> } }
    __tftMapsReady?: () => void
  }
}

export const ratingsEnabled = Boolean(KEY)

let lib: Promise<PlacesLib> | null = null
function places(): Promise<PlacesLib> {
  if (!lib) {
    lib = new Promise<void>((resolve, reject) => {
      if (window.google?.maps?.importLibrary) return resolve()
      window.__tftMapsReady = () => resolve()
      const s = document.createElement('script')
      s.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(KEY!)}&v=weekly&loading=async&callback=__tftMapsReady`
      s.async = true
      s.onerror = () => reject(new Error('Google Maps script failed to load'))
      document.head.appendChild(s)
    }).then(() => window.google!.maps!.importLibrary('places') as Promise<PlacesLib>)
  }
  return lib
}

function meters(aLat: number, aLng: number, bLat: number, bLng: number): number {
  const r = (d: number) => (d * Math.PI) / 180
  const x = Math.sin(r(bLat - aLat) / 2) ** 2 + Math.cos(r(aLat)) * Math.cos(r(bLat)) * Math.sin(r(bLng - aLng) / 2) ** 2
  return 2 * 6371000 * Math.asin(Math.sqrt(x))
}

const STOP = new Set(['the', 'and', 'restaurant', 'bar', 'grill', 'kitchen', 'cafe', 'sushi', 'pizza', 'house', 'ca'])
function words(s: string): Set<string> {
  const plain = s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
  return new Set(plain.split(/[^a-z0-9]+/).filter((w) => w.length > 1 && !STOP.has(w)))
}
function sameName(a: string, b: string): boolean {
  const wa = words(a)
  for (const w of words(b)) if (wa.has(w)) return true
  return false
}

function loadIds(): Record<string, string> {
  try {
    return JSON.parse(localStorage.getItem(IDS) ?? '{}') as Record<string, string>
  } catch {
    return {}
  }
}
function saveId(venueId: string, placeId: string) {
  const ids = loadIds()
  ids[venueId] = placeId
  localStorage.setItem(IDS, JSON.stringify(ids))
}

const FIELDS = ['id', 'displayName', 'location', 'rating', 'userRatingCount', 'googleMapsURI']
const memory = new Map<string, Rating | null>()

function toRating(p: PlaceResult): Rating | null {
  if (p.rating == null || !p.userRatingCount) return null
  return { stars: p.rating, count: p.userRatingCount, url: p.googleMapsURI ?? null }
}

async function lookup(v: Venue): Promise<Rating | null> {
  const { Place } = await places()
  const known = loadIds()[v.id]
  if (known === NO_MATCH) return null
  if (known) {
    const p = new Place({ id: known })
    await p.fetchFields({ fields: ['rating', 'userRatingCount', 'googleMapsURI'] })
    return toRating(p)
  }
  if (v.lat == null || v.lng == null) return null // can't check a match without a pin
  const { places: found } = await Place.searchByText({
    textQuery: `${v.name}, ${v.city}, CA`,
    fields: FIELDS,
    locationBias: { center: { lat: v.lat, lng: v.lng }, radius: 500 },
    maxResultCount: 3,
  })
  const hit = found.find(
    (p) =>
      p.location &&
      meters(v.lat!, v.lng!, p.location.lat(), p.location.lng()) <= MAX_METERS &&
      sameName(v.name, p.displayName ?? ''),
  )
  saveId(v.id, hit ? hit.id : NO_MATCH)
  return hit ? toRating(hit) : null
}

/** Ratings for the venues on screen: undefined = still loading, null = no confident match. */
export function useRatings(venues: Venue[]): Record<string, Rating | null | undefined> {
  const [, bump] = useState(0)
  const ids = venues.map((v) => v.id).join(',')

  useEffect(() => {
    if (!KEY) return
    let alive = true
    const todo = venues.filter((v) => !memory.has(v.id))
    let i = 0
    const worker = async () => {
      while (alive && i < todo.length) {
        const v = todo[i++]
        try {
          memory.set(v.id, await lookup(v))
        } catch (e) {
          console.warn('rating lookup failed', v.name, e)
          memory.set(v.id, null)
        }
        if (alive) bump((n) => n + 1)
      }
    }
    void Promise.all([worker(), worker(), worker(), worker()])
    return () => {
      alive = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ids])

  return Object.fromEntries(venues.map((v) => [v.id, memory.get(v.id)]))
}
