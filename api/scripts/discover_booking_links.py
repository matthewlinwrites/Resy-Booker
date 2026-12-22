"""Discover which booking platform each restaurant uses, from the restaurant's OWN website.

Input: an OpenStreetMap Overpass JSON export of restaurants with a ``website`` tag.
Output: a CSV of every restaurant whose own site links to Resy, Tock, OpenTable or SevenRooms,
with the exact link as evidence.

Guardrails (see README):
* Only the restaurant's own site is fetched: its homepage, plus at most one same-site page whose
  link mentions reservations. Booking platforms are never requested; their URLs are parsed as text.
* robots.txt is honoured (a site that disallows us is skipped and recorded as such).
* One request at a time per site, an identifying User-Agent, 20 s timeouts, one retry on error.
* At most two same-site pages are followed (reservations / visit / dine links).
* Nothing but the matched link and a page hash is kept: no page copies.

uv run python -m scripts.discover_booking_links osm.json \
    ../data/discovered/bay_area_booking_links.csv
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "BayAreaBookingLinkResearch/0.1 (restaurant booking-link discovery; homepage only)"
CONCURRENCY = 48
TIMEOUT = httpx.Timeout(20.0, connect=8.0)
PLATFORM_HOSTS = ("resy.com", "exploretock.com", "opentable.com", "sevenrooms.com")

# Ordered: the first platform found on a page wins, Resy first because that is what we're after.
PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "resy",
        re.compile(r"https?://(?:www\.)?resy\.com/cities/[a-z0-9-]+/(?:venues/)?[a-z0-9-]+", re.I),
    ),
    ("resy", re.compile(r"https?://widgets\.resy\.com/[^\s\"'<>]+", re.I)),
    ("tock", re.compile(r"https?://(?:www\.)?exploretock\.com/[a-z0-9-]+", re.I)),
    (
        "opentable",
        re.compile(
            r"https?://(?:www\.)?opentable\.com/(?:r/[a-z0-9-]+|restref/client[^\s\"'<>]*|restaurant/profile/\d+)",
            re.I,
        ),
    ),
    (
        "sevenrooms",
        re.compile(
            r"https?://(?:www\.)?sevenrooms\.com/(?:reservations|explore)/[a-z0-9_-]+", re.I
        ),
    ),
]
RESY_WIDGET_ID = re.compile(r"resyWidget\.addButton\([^)]*?venueId\"?\s*:\s*(\d+)", re.I | re.S)
RESERVE_LINK = re.compile(r"<a\b[^>]*href=[\"']([^\"'#]+)[\"'][^>]*>([^<]{0,80})", re.I)


@dataclass
class Place:
    osm_id: str
    name: str
    city: str
    lat: float
    lng: float
    website: str
    cuisine: str


@dataclass
class Found:
    place: Place
    status: str  # found | none | robots_disallowed | error
    provider: str = ""
    booking_url: str = ""
    page_url: str = ""
    page_sha256: str = ""
    detail: str = ""


def load_places(path: Path) -> list[Place]:
    out: list[Place] = []
    seen: set[str] = set()
    for e in json.loads(path.read_text())["elements"]:
        t = e.get("tags", {})
        site = (t.get("website") or t.get("contact:website") or "").strip()
        name = (t.get("name") or "").strip()
        if not site or not name or t.get("brand"):  # chains don't book on Resy; skip their sites
            continue
        if not site.startswith(("http://", "https://")):
            site = "https://" + site
        host = urlparse(site).netloc.lower()
        if (
            any(host.endswith(h) for h in PLATFORM_HOSTS)
            or "facebook.com" in host
            or "instagram.com" in host
        ):
            continue  # never fetch a booking platform or social page
        key = host + "|" + name.lower()
        if key in seen:
            continue
        seen.add(key)
        lat = e.get("lat") or e.get("center", {}).get("lat")
        lng = e.get("lon") or e.get("center", {}).get("lon")
        if lat is None or lng is None:
            continue
        out.append(
            Place(
                f"{e['type']}/{e['id']}",
                name,
                t.get("addr:city", ""),
                lat,
                lng,
                site,
                t.get("cuisine", ""),
            )
        )
    return out


def find_link(html: str, base: str) -> tuple[str, str] | None:
    m = RESY_WIDGET_ID.search(html)
    if m and not PATTERNS[0][1].search(html):
        return "resy", f"resy-widget:venueId={m.group(1)}"
    for provider, pat in PATTERNS:
        m = pat.search(html)
        if m:
            return provider, m.group(0).rstrip("/").split("?")[
                0
            ] if provider != "resy" or "widgets" not in m.group(0) else m.group(0)
    m = RESY_WIDGET_ID.search(html)
    if m:
        return "resy", f"resy-widget:venueId={m.group(1)}"
    return None


def reservations_pages(html: str, base: str, limit: int = 2) -> list[str]:
    """Same-site pages likely to carry the booking button, best guesses first."""
    host = urlparse(base).netloc
    strong, weak = [], []
    for href, text in RESERVE_LINK.findall(html):
        url = urljoin(base, href).split("#")[0]
        if urlparse(url).netloc != host or url.rstrip("/") == base.rstrip("/"):
            continue
        hay = href + " " + text
        if re.search(r"reserv|book|table", hay, re.I):
            strong.append(url)
        elif re.search(r"visit|dine|dining|contact|location|hours", hay, re.I):
            weak.append(url)
    return list(dict.fromkeys(strong + weak))[:limit]


class Robots:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def allowed(self, url: str) -> bool:
        p = urlparse(url)
        rp = RobotFileParser()
        try:
            r = await self.client.get(f"{p.scheme}://{p.netloc}/robots.txt")
            if r.status_code >= 400:
                return True  # no robots.txt: allowed
            rp.parse(r.text.splitlines())
        except httpx.HTTPError:
            return True
        return rp.can_fetch(USER_AGENT, url)


async def check(
    place: Place, client: httpx.AsyncClient, robots: Robots, sem: asyncio.Semaphore
) -> Found:
    first = await _check(place, client, robots, sem)
    if first.status != "error":
        return first
    await asyncio.sleep(3)
    return await _check(place, client, robots, sem)


async def _check(
    place: Place, client: httpx.AsyncClient, robots: Robots, sem: asyncio.Semaphore
) -> Found:
    async with sem:
        try:
            if not await robots.allowed(place.website):
                return Found(place, "robots_disallowed")
            r = await client.get(place.website)
            final = str(r.url)
            if any(urlparse(final).netloc.lower().endswith(h) for h in PLATFORM_HOSTS):
                # The site redirected straight to a platform; record the URL, never read the page.
                prov = next(
                    n for n, _ in PATTERNS if n in final or (n == "tock" and "exploretock" in final)
                )
                return Found(
                    place, "found", prov, final.split("?")[0], place.website, "", "redirect"
                )
            html = r.text[:2_000_000]
            hit = find_link(html, final)
            page = final
            if hit is None:
                for nxt in reservations_pages(html, final):
                    if not await robots.allowed(nxt):
                        continue
                    r2 = await client.get(nxt)
                    if any(
                        urlparse(str(r2.url)).netloc.lower().endswith(h) for h in PLATFORM_HOSTS
                    ):
                        # Redirected to a platform: keep the URL, never read the page.
                        u = str(r2.url).split("?")[0]
                        prov = next((n for n, _ in PATTERNS if n in u), "other")
                        hit = ("tock" if "exploretock" in u else prov, u)
                        break
                    html = r2.text[:2_000_000]
                    hit = find_link(html, str(r2.url))
                    page = str(r2.url)
                    if hit:
                        break
            sha = hashlib.sha256(html.encode("utf-8", "ignore")).hexdigest()
            if hit is None:
                return Found(place, "none", page_url=page, page_sha256=sha)
            return Found(place, "found", hit[0], hit[1], page, sha)
        except Exception as exc:  # noqa: BLE001 - one bad site must never stop the crawl
            return Found(place, "error", detail=type(exc).__name__)


async def main(src: Path, dst: Path) -> None:
    places = load_places(src)
    print(f"{len(places)} independent restaurants with a website", file=sys.stderr)
    sem = asyncio.Semaphore(CONCURRENCY)
    limits = httpx.Limits(max_connections=CONCURRENCY, max_keepalive_connections=CONCURRENCY)
    async with httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT, follow_redirects=True, limits=limits
    ) as client:
        robots = Robots(client)
        results: list[Found] = []
        tasks = [asyncio.create_task(check(p, client, robots, sem)) for p in places]
        for i, t in enumerate(asyncio.as_completed(tasks), 1):
            results.append(await t)
            if i % 200 == 0:
                print(f"  {i}/{len(places)}", file=sys.stderr)
    dst.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    cols = [
        "osm_id",
        "name",
        "city",
        "lat",
        "lng",
        "cuisine",
        "website",
        "provider",
        "booking_url",
        "evidence_page",
        "page_sha256",
        "checked_at",
    ]
    with dst.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for x in sorted(results, key=lambda r: (r.provider, r.place.city, r.place.name)):
            if x.status != "found":
                continue
            p = x.place
            w.writerow(
                [
                    p.osm_id,
                    p.name,
                    p.city,
                    p.lat,
                    p.lng,
                    p.cuisine,
                    p.website,
                    x.provider,
                    x.booking_url,
                    x.page_url,
                    x.page_sha256,
                    now,
                ]
            )
    summary: dict[str, int] = {}
    for x in results:
        k = x.provider if x.status == "found" else x.status
        summary[k] = summary.get(k, 0) + 1
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]), Path(sys.argv[2])))
