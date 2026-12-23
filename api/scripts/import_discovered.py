"""Import Resy venues found by scripts.discover_booking_links into the claims store.

For every CSV row whose provider is Resy:
* match an existing venue (exact Resy id, else fuzzy name within the city) or create one, placed at
  its OpenStreetMap coordinates (ODbL; geocode_source="osm", so the pin is exact, not approximate);
* write two claims from the restaurant's own site, method ``regex`` with the matched link as
  evidence: reservation_provider = resy, and the canonical booking_url;
* reconcile the venue.

Other platforms in the CSV are left for review: a homepage link to Tock can be a gift-card or
events page (Benu's is), so only Resy, the platform this product is about, is imported.

uv run python -m scripts.import_discovered ../data/discovered/bay_area_booking_links.csv
"""

from __future__ import annotations

import asyncio
import csv
import json
import re
import sys
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import select

from app.domain.city_centroids import centroid_for, nearest_city
from app.domain.cuisine import groups_for, parse_tags, tags_from_overture
from app.domain.fields import FieldName, Method
from app.domain.regions import city_in_regions, get_regions
from app.domain.urls import canonicalize_booking_url
from app.infra.db import make_engine, make_sessionmaker
from app.infra.models import Venue, VenueExternalId
from app.ingest.claims import add_claim, upsert_source
from app.ingest.matching import Candidate, Decision, best_match, normalize_name
from app.ingest.reconcile_job import reconcile_venue
from app.settings import settings

TZ = "America/Los_Angeles"


# Resy's city part of the URL: Bay Area pages use "<city>-ca" or one of these short codes.
# Anything else (ny, chicago-il, miami-fl, lv…) means the restaurant's site links to another
# location's page, or a directory gave us the wrong website.
BAY_RESY_CODES = {"sf", "sfo", "oak", "sj", "sjc", "brkl", "lvm", "lsg", "snrm"}


def resy_city_ok(url: str) -> bool:
    m = re.search(r"resy\.com/cities/([a-z-]+)/", url)
    if m is None:
        return True  # widget pages on the venue's own site
    code = m.group(1)
    return code in BAY_RESY_CODES or code.endswith("-ca") or code.endswith("-ca-ca")


async def main(path: Path) -> None:
    rows = [r for r in csv.DictReader(path.open()) if r["provider"] == "resy"]
    engine = make_engine()
    sm = make_sessionmaker(engine)
    regions = get_regions(settings.region)
    stats = {"rows": len(rows), "created": 0, "matched": 0, "claims": 0, "skipped": 0}
    try:
        async with sm() as s, s.begin():
            venues = {v.id: v for v in (await s.execute(select(Venue))).scalars()}
            cands = [Candidate(v.id, v.name, v.city) for v in venues.values()]
            touched: set[uuid.UUID] = set()
            for r in rows:
                canon = canonicalize_booking_url(r["booking_url"], date.today())
                widget = "widgets.resy.com" in r["booking_url"] or r["booking_url"].startswith(
                    "resy-widget:"
                )
                if widget:
                    # Resy's booking widget embedded on the restaurant's own page, with no
                    # resy.com venue link. That page is where you book, so it's the booking URL.
                    wid = r["booking_url"].partition("venueId=")[2] or None
                    book_url, ext_id = r["evidence_page"], (f"widget:{wid}" if wid else None)
                elif canon is None or canon.provider_venue_id is None:
                    stats["skipped"] += 1
                    continue
                elif not resy_city_ok(canon.url):
                    stats["other_city"] = stats.get("other_city", 0) + 1
                    continue
                else:
                    book_url, ext_id = canon.url, canon.provider_venue_id
                lat = float(r["lat"]) if r.get("lat") else None
                lng = float(r["lng"]) if r.get("lng") else None
                if lat is not None and lng is not None:
                    # OSM's addr:city is often blank or misspelt ("Sanata Cruz"): use it only when
                    # it is a city we know, else the nearest known city centre.
                    raw_city = r["city"].strip()
                    city = raw_city if centroid_for(raw_city, TZ) else nearest_city(lat, lng)
                else:
                    city = r["city"].strip() or "Bay Area"
                if not city_in_regions(city, TZ, regions):
                    # Outside the area we'd drive to (settings.region): e.g. Oakland, Marin.
                    stats["outside_region"] = stats.get("outside_region", 0) + 1
                    continue
                geo_src = "overture" if (r.get("osm_id") or "").startswith("overture/") else "osm"
                method = Method(r.get("method") or "regex")
                evidence = (
                    r.get("evidence") or f"link on the restaurant's own site: {r['booking_url']}"
                )
                kind = "venue_site" if method is Method.REGEX else "editorial"
                ext = (
                    (
                        await s.execute(
                            select(VenueExternalId).where(
                                VenueExternalId.system == "resy",
                                VenueExternalId.external_id == ext_id,
                            )
                        )
                    ).scalar_one_or_none()
                    if ext_id
                    else None
                )
                venue: Venue | None = venues.get(ext.venue_id) if ext else None
                if venue is None:
                    m = best_match(r["name"], city, cands)
                    if m.decision is Decision.AUTO and m.candidate is not None:
                        venue = venues[m.candidate.ref]
                if venue is not None:
                    stats["matched"] += 1
                    if venue.geocode_source in ("osm", "overture") and venue.city != city:
                        venue.city = city  # re-derived with the current city table
                    if lat is not None and venue.geocode_source in (None, "city_centroid"):
                        venue.lat, venue.lng, venue.geocode_source = lat, lng, geo_src
                    venue.website = venue.website or r.get("website") or None
                    venue.address = venue.address or r.get("address") or None
                else:
                    venue = Venue(
                        id=uuid.uuid4(),
                        name=r["name"],
                        name_key=normalize_name(r["name"]),
                        city=city,
                        country="US",
                        time_zone=TZ,
                        website=r.get("website") or None,
                        address=r.get("address") or None,
                        lat=lat,
                        lng=lng,
                        geocode_source=geo_src if lat is not None else None,
                    )
                    s.add(venue)
                    await s.flush()
                    venues[venue.id] = venue
                    cands.append(Candidate(venue.id, venue.name, venue.city))
                    stats["created"] += 1
                if ext is None and ext_id:
                    s.add(
                        VenueExternalId(
                            system="resy",
                            external_id=ext_id,
                            venue_id=venue.id,
                            matched_by="exact",
                        )
                    )
                    await s.flush()
                source_id, _ = await upsert_source(
                    s,
                    kind=kind,
                    url=r["evidence_page"],
                    content_sha256=r["page_sha256"] or "redirect",
                    http_status=200,
                    robots_allowed=True if kind == "venue_site" else None,
                    license="CC-BY-4.0" if r["page_sha256"] == "pearl-hardest" else None,
                )
                observed = datetime.fromisoformat(r["checked_at"]).astimezone(UTC)
                meta = {"osm_id": r.get("osm_id") or None, "found_by": path.name}
                for field, value in (
                    (FieldName.RESERVATION_PROVIDER, {"provider": "resy"}),
                    (
                        FieldName.BOOKING_URL,
                        {
                            "url": book_url,
                            "provider": "resy",
                            "provider_venue_id": ext_id,
                        },
                    ),
                ):
                    cid = await add_claim(
                        s,
                        venue_id=venue.id,
                        field=field,
                        value=value,
                        source_id=source_id,
                        method=method,
                        observed_at=observed,
                        confidence=0.8 if method is Method.REGEX else 0.6,
                        evidence=evidence,
                        meta=meta,
                        actor="discover_booking_links",
                        source_ref=f"{path.name}:{r.get('osm_id') or r['name']}:{field}",
                    )
                    stats["claims"] += cid is not None
                pid = r.get("osm_id") or ""
                tags = (
                    tags_from_overture(r.get("cuisine") or "")
                    if pid.startswith("overture/")
                    else parse_tags(r.get("cuisine") or "")
                )
                if groups_for(tags) and pid:  # a tag like "restaurant" alone says nothing
                    if pid.startswith("overture/"):
                        # Overture Maps Places: CDLA-Permissive-2.0, ids are GERS ids.
                        kind_, url_, lic = (
                            "overture",
                            f"https://explore.overturemaps.org/?id={pid.removeprefix('overture/')}",
                            "CDLA-Permissive-2.0",
                        )
                    else:
                        kind_, url_, lic = "osm", f"https://www.openstreetmap.org/{pid}", "ODbL-1.0"
                    osm_src, _ = await upsert_source(
                        s, kind=kind_, url=url_, content_sha256=r["cuisine"], license=lic
                    )
                    cid = await add_claim(
                        s,
                        venue_id=venue.id,
                        field=FieldName.CUISINE,
                        value={"groups": groups_for(tags), "tags": tags},
                        source_id=osm_src,
                        method=Method.IMPORT,
                        observed_at=observed,
                        confidence=0.6,
                        evidence=(
                            f"Overture category={r['cuisine']}"
                            if kind_ == "overture"
                            else f"OpenStreetMap cuisine={r['cuisine']}"
                        ),
                        meta=meta,
                        actor="discover_booking_links",
                        source_ref=f"{path.name}:{r['osm_id']}:cuisine",
                    )
                    stats["claims"] += cid is not None
                touched.add(venue.id)
            for vid in touched:
                await reconcile_venue(s, vid)
        print(json.dumps(stats, indent=2))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
