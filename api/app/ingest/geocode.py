"""Geocoding with storage-friendly providers (never cached Google content).

* Census: US street addresses -> coordinates. US government data, public domain, free.
* Nominatim (OpenStreetMap): "name, city" lookups for venues without an address. ODbL data
  (attribution required). Usage policy: max 1 request/second, identifying User-Agent with
  contact info, no bulk/systematic geocoding. So it is opt-in, rate-limited, and refuses to run
  without settings.geocoder_contact.

* City centroid: offline fallback for venues with no address. Places the venue at a hand-entered
  city centre with a small deterministic offset so markers don't stack. Marked
  geocode_source="city_centroid" so the UI can label it approximate.

Not run by `make seed`; `make geocode` enqueues `geocode_venue` jobs (offline unless an address or
GEOCODER_CONTACT is present).
"""

from __future__ import annotations

import asyncio
import hashlib
import time
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.city_centroids import centroid_for
from app.infra.models import Venue
from app.settings import settings


@dataclass(frozen=True)
class GeoPoint:
    lat: float
    lng: float
    source: str


class Geocoder(Protocol):
    async def geocode(self, venue: Venue) -> GeoPoint | None: ...


class CensusGeocoder:
    URL = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def geocode(self, venue: Venue) -> GeoPoint | None:
        if not venue.address or (venue.country or "US") != "US":
            return None
        resp = await self.client.get(
            self.URL,
            params={"address": venue.address, "benchmark": "Public_AR_Current", "format": "json"},
        )
        resp.raise_for_status()
        matches = resp.json().get("result", {}).get("addressMatches", [])
        if not matches:
            return None
        coords = matches[0]["coordinates"]
        return GeoPoint(lat=float(coords["y"]), lng=float(coords["x"]), source="census")


class NominatimGeocoder:
    URL = "https://nominatim.openstreetmap.org/search"
    MIN_INTERVAL = 1.1  # seconds; policy is max 1 req/s
    _lock = asyncio.Lock()
    _last = 0.0

    def __init__(self, client: httpx.AsyncClient, contact: str | None = None) -> None:
        contact = contact or settings.geocoder_contact
        if not contact:
            raise RuntimeError("Nominatim requires an identifying User-Agent: set GEOCODER_CONTACT")
        self.client = client
        self.user_agent = f"resy-booker/0.1 ({contact})"

    async def geocode(self, venue: Venue) -> GeoPoint | None:
        async with NominatimGeocoder._lock:
            wait = self.MIN_INTERVAL - (time.monotonic() - NominatimGeocoder._last)
            if wait > 0:
                await asyncio.sleep(wait)
            resp = await self.client.get(
                self.URL,
                params={"q": f"{venue.name}, {venue.city}", "format": "jsonv2", "limit": 1},
                headers={"User-Agent": self.user_agent},
            )
            NominatimGeocoder._last = time.monotonic()
        resp.raise_for_status()
        results = resp.json()
        if not results:
            return None
        return GeoPoint(
            lat=float(results[0]["lat"]), lng=float(results[0]["lon"]), source="nominatim"
        )


class CityCentroidGeocoder:
    """No network. Offset is up to ~1.5 km, derived from the venue id (stable across runs)."""

    JITTER_DEG = 0.012

    async def geocode(self, venue: Venue) -> GeoPoint | None:
        point = centroid_for(venue.city, venue.time_zone)
        if point is None:
            return None
        digest = hashlib.sha256(str(venue.id).encode()).digest()
        dx = (digest[0] / 255 - 0.5) * 2 * self.JITTER_DEG
        dy = (digest[1] / 255 - 0.5) * 2 * self.JITTER_DEG
        return GeoPoint(lat=point[0] + dy, lng=point[1] + dx, source="city_centroid")


async def geocode_venue(
    session: AsyncSession, venue_id: uuid.UUID, geocoders: list[Geocoder]
) -> dict[str, Any]:
    venue = await session.get(Venue, venue_id)
    if venue is None:
        return {"skipped": "venue not found"}
    if venue.lat is not None and venue.lng is not None:
        return {"skipped": "already geocoded", "source": venue.geocode_source}
    for geocoder in geocoders:
        point = await geocoder.geocode(venue)
        if point is not None:
            venue.lat, venue.lng, venue.geocode_source = point.lat, point.lng, point.source
            return {"lat": point.lat, "lng": point.lng, "source": point.source}
    return {"result": "no match"}


async def geocode_venue_job(session: AsyncSession, payload: dict[str, Any]) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=15) as client:
        geocoders: list[Geocoder] = [CensusGeocoder(client)]
        if settings.geocoder_contact:
            geocoders.append(NominatimGeocoder(client))
        geocoders.append(CityCentroidGeocoder())
        return await geocode_venue(session, uuid.UUID(payload["venue_id"]), geocoders)
