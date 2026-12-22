import { useEffect, useRef, useState } from 'react'
import {
  GeoJSONSource,
  LngLatBounds,
  Map as MapLibreMap,
  NavigationControl,
  Popup,
  setWorkerUrl,
  type MapLayerMouseEvent,
} from 'maplibre-gl'
// MapLibre 6 runs tiles in a module worker it finds next to its own file; bundlers don't copy that
// file, so hand it Vite's URL for it (works in dev and in `npm run build`).
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import type { FeatureCollection } from 'geojson'
import type { Region, Venue } from './api'
import { STATUS_COLOR } from './format'

// OpenFreeMap: free vector tiles built from OpenStreetMap data, no API key. The style carries the
// required "© OpenMapTiles © OpenStreetMap contributors" attribution.
const STYLE_URL = 'https://tiles.openfreemap.org/styles/positron'

setWorkerUrl(workerUrl)

interface Props {
  venues: Venue[]
  region: Region | null
  selectedId: string | null
  onSelect: (id: string) => void
}

/** The selected pin: blue, which every common kind of color blindness still tells apart from the red buttons and gray pins. */
const SELECTED = '#1a5fd0'

function toGeoJSON(venues: Venue[], selectedId: string | null): FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: venues
      .filter((v) => v.lat != null && v.lng != null)
      .map((v) => ({
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [v.lng!, v.lat!] },
        properties: {
          id: v.id,
          name: v.name,
          city: v.city,
          approx: v.geocode_source === 'city_centroid',
          color: STATUS_COLOR[v.fields.release_rule?.status ?? 'none'],
          selected: v.id === selectedId,
        },
      })),
  }
}

function popupContent(name: string, city: string, approx: boolean): HTMLElement {
  // Built from DOM nodes, not HTML strings, so venue names can't inject markup.
  const el = document.createElement('div')
  const title = document.createElement('strong')
  title.textContent = name
  const sub = document.createElement('div')
  sub.textContent = approx ? `${city} · approx. location` : city
  el.append(title, sub)
  return el
}

export default function MapView({ venues, region, selectedId, onSelect }: Props) {
  const container = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MapLibreMap | null>(null)
  const onSelectRef = useRef(onSelect)
  const [ready, setReady] = useState(false)

  useEffect(() => {
    onSelectRef.current = onSelect
  }, [onSelect])

  // Create the map once.
  useEffect(() => {
    const map = new MapLibreMap({
      container: container.current!,
      style: STYLE_URL,
      center: [-98, 39],
      zoom: 2.6,
      attributionControl: { compact: true },
    })
    mapRef.current = map
    map.addControl(new NavigationControl({ showCompass: false }), 'top-left')
    const hover = new Popup({ closeButton: false, closeOnClick: false, offset: 10 })

    map.on('error', (e) => console.error('map error:', e.error?.message ?? e))

    map.on('style.load', () => {
      map.setProjection({ type: 'globe' })
      map.addSource('venues', { type: 'geojson', data: toGeoJSON([], null) })
      // Soft glow under each pin, then the pin itself.
      map.addLayer({
        id: 'venues-glow',
        type: 'circle',
        source: 'venues',
        layout: { 'circle-sort-key': ['case', ['get', 'selected'], 1, 0] },
        paint: {
          'circle-color': ['case', ['get', 'selected'], SELECTED, ['get', 'color']],
          'circle-radius': ['case', ['get', 'selected'], 28, 11],
          'circle-blur': ['case', ['get', 'selected'], 0.6, 1],
          'circle-opacity': ['case', ['get', 'selected'], 0.35, 0.45],
        },
      })
      map.addLayer({
        id: 'venues',
        type: 'circle',
        source: 'venues',
        // The selected place sits on top, in blue, with a white ring.
        layout: { 'circle-sort-key': ['case', ['get', 'selected'], 1, 0] },
        paint: {
          'circle-color': ['case', ['get', 'selected'], SELECTED, ['get', 'color']],
          'circle-radius': ['case', ['get', 'selected'], 11, 5],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': ['case', ['get', 'selected'], 3.5, 1],
        },
      })
      setReady(true)
    })

    map.on('click', 'venues', (e: MapLayerMouseEvent) => {
      const id = e.features?.[0]?.properties?.id
      if (id) onSelectRef.current(String(id))
    })
    map.on('mouseenter', 'venues', (e: MapLayerMouseEvent) => {
      map.getCanvas().style.cursor = 'pointer'
      const f = e.features?.[0]
      if (!f || f.geometry.type !== 'Point') return
      const p = f.properties ?? {}
      hover
        .setLngLat(f.geometry.coordinates as [number, number])
        .setDOMContent(popupContent(String(p.name), String(p.city), Boolean(p.approx)))
        .addTo(map)
    })
    map.on('mouseleave', 'venues', () => {
      map.getCanvas().style.cursor = ''
      hover.remove()
    })

    return () => {
      hover.remove()
      map.remove()
      mapRef.current = null
      setReady(false)
    }
  }, [])

  // Push pins whenever results or the selection change.
  useEffect(() => {
    const src = mapRef.current?.getSource<GeoJSONSource>('venues')
    if (ready && src) src.setData(toGeoJSON(venues, selectedId))
  }, [ready, venues, selectedId])

  // Frame the result set when it changes (or the region, when there are no results).
  const key = venues.map((v) => v.id).join(',')
  const bbox = region?.bbox
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    let pts = venues.filter((v) => v.lat != null && v.lng != null)
    if (!bbox) {
      // Unrestricted: a couple of overseas venues would zoom out to the whole world; frame
      // North America when that's where most results are.
      const na = pts.filter((v) => v.lng! < -50 && v.lng! > -170)
      if (na.length >= pts.length * 0.8) pts = na
    }
    if (pts.length === 0) {
      if (bbox) map.fitBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], { padding: 40 })
      return
    }
    if (pts.length === 1) {
      map.flyTo({ center: [pts[0].lng!, pts[0].lat!], zoom: 12 })
      return
    }
    const bounds = new LngLatBounds()
    for (const v of pts) bounds.extend([v.lng!, v.lat!])
    map.fitBounds(bounds, { padding: 60, maxZoom: 12, duration: 900 })
  }, [ready, key, bbox]) // `key` stands in for `venues`

  // Fly to a venue picked from the list.
  const selected = venues.find((v) => v.id === selectedId)
  const selLat = selected?.lat
  const selLng = selected?.lng
  useEffect(() => {
    const map = mapRef.current
    if (ready && map && selLat != null && selLng != null) {
      map.flyTo({ center: [selLng, selLat], zoom: Math.max(map.getZoom(), 12), duration: 700 })
    }
  }, [ready, selectedId, selLat, selLng])

  return <div ref={container} className="map" />
}
