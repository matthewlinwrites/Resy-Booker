"""Approximate city-centre coordinates for the cities in Pearl's dataset.

Pearl's CSV has no street addresses, so venues can only be placed at city level without calling a
third-party geocoder. These points are hand-entered city centres (public facts, not copied from a
geocoding service). Each entry carries its state/province code and the time zone it implies: a
venue whose time zone disagrees is skipped, which keeps ambiguous names (Portland OR vs ME)
from landing in the wrong place.
Deliberately absent: Newport and Springfield (too ambiguous without more data).
"""

from __future__ import annotations

import math

from app.ingest.matching import normalize_city

# city -> (lat, lng, expected IANA time zone, ISO 3166-2 subdivision or country)
_CENTROIDS: dict[str, tuple[float, float, str, str]] = {
    "New York City": (40.7128, -74.0060, "America/New_York", "US-NY"),
    "Brooklyn": (40.6782, -73.9442, "America/New_York", "US-NY"),
    "Los Angeles": (34.0522, -118.2437, "America/Los_Angeles", "US-CA"),
    "Hollywood": (
        26.0112,
        -80.1495,
        "America/New_York",
        "US-FL",
    ),  # Hollywood, FL (time zone says so)
    "San Francisco": (37.7749, -122.4194, "America/Los_Angeles", "US-CA"),
    "Chicago": (41.8781, -87.6298, "America/Chicago", "US-IL"),
    "Washington DC": (38.9072, -77.0369, "America/New_York", "US-DC"),
    "McLean": (38.9339, -77.1773, "America/New_York", "US-VA"),
    "Baltimore": (39.2904, -76.6122, "America/New_York", "US-MD"),
    "Miami": (25.7617, -80.1918, "America/New_York", "US-FL"),
    "Miami Beach": (25.7907, -80.1300, "America/New_York", "US-FL"),
    "Orlando": (28.5383, -81.3792, "America/New_York", "US-FL"),
    "Santa Rosa Beach": (30.3960, -86.2288, "America/Chicago", "US-FL"),
    "Boston": (42.3601, -71.0589, "America/New_York", "US-MA"),
    "Nantucket": (41.2835, -70.0995, "America/New_York", "US-MA"),
    "Philadelphia": (39.9526, -75.1652, "America/New_York", "US-PA"),
    "Pittsburgh": (40.4406, -79.9959, "America/New_York", "US-PA"),
    "Atlanta": (33.7490, -84.3880, "America/New_York", "US-GA"),
    "Thomasville": (30.8366, -83.9788, "America/New_York", "US-GA"),
    "Birmingham": (33.5186, -86.8104, "America/Chicago", "US-AL"),
    "New Orleans": (29.9511, -90.0715, "America/Chicago", "US-LA"),
    "Charleston": (32.7765, -79.9311, "America/New_York", "US-SC"),
    "Highlands": (35.0526, -83.1968, "America/New_York", "US-NC"),
    "Knoxville": (35.9606, -83.9207, "America/New_York", "US-TN"),
    "Dallas": (32.7767, -96.7970, "America/Chicago", "US-TX"),
    "Detroit": (42.3314, -83.0458, "America/New_York", "US-MI"),
    "Traverse City": (44.7631, -85.6206, "America/New_York", "US-MI"),
    "Burlington": (44.4759, -73.2121, "America/New_York", "US-VT"),
    "South Londonderry": (43.1909, -72.8107, "America/New_York", "US-VT"),
    "Seattle": (47.6062, -122.3321, "America/Los_Angeles", "US-WA"),
    "Portland": (45.5152, -122.6784, "America/Los_Angeles", "US-OR"),
    "Napa": (38.2975, -122.2869, "America/Los_Angeles", "US-CA"),
    "Petaluma": (38.2324, -122.6367, "America/Los_Angeles", "US-CA"),
    # Rest of the Bay Area, so new data from these towns is placed and counted as in-region.
    "Oakland": (37.8044, -122.2712, "America/Los_Angeles", "US-CA"),
    "Berkeley": (37.8716, -122.2727, "America/Los_Angeles", "US-CA"),
    "San Jose": (37.3382, -121.8863, "America/Los_Angeles", "US-CA"),
    "Palo Alto": (37.4419, -122.1430, "America/Los_Angeles", "US-CA"),
    "Menlo Park": (37.4530, -122.1817, "America/Los_Angeles", "US-CA"),
    "Mountain View": (37.3861, -122.0839, "America/Los_Angeles", "US-CA"),
    "Los Gatos": (37.2358, -121.9624, "America/Los_Angeles", "US-CA"),
    "Saratoga": (37.2638, -122.0230, "America/Los_Angeles", "US-CA"),
    "Half Moon Bay": (37.4636, -122.4286, "America/Los_Angeles", "US-CA"),
    "Sausalito": (37.8591, -122.4853, "America/Los_Angeles", "US-CA"),
    "Mill Valley": (37.9060, -122.5450, "America/Los_Angeles", "US-CA"),
    "Larkspur": (37.9341, -122.5353, "America/Los_Angeles", "US-CA"),
    "Sonoma": (38.2919, -122.4580, "America/Los_Angeles", "US-CA"),
    "Santa Rosa": (38.4404, -122.7141, "America/Los_Angeles", "US-CA"),
    "Healdsburg": (38.6105, -122.8692, "America/Los_Angeles", "US-CA"),
    "Yountville": (38.4016, -122.3608, "America/Los_Angeles", "US-CA"),
    "St. Helena": (38.5052, -122.4703, "America/Los_Angeles", "US-CA"),
    "Calistoga": (38.5788, -122.5797, "America/Los_Angeles", "US-CA"),
    "Vancouver": (49.2827, -123.1207, "America/Vancouver", "CA-BC"),
    "Toronto": (43.6532, -79.3832, "America/Toronto", "CA-ON"),
    "Montréal": (45.5017, -73.5673, "America/Toronto", "CA-QC"),
    "Blackrock": (53.3015, -6.1778, "Europe/Dublin", "IE"),
    "Hong Kong": (22.2793, 114.1628, "Asia/Hong_Kong", "HK"),
    # More of California and New York State, so new data from them is placed and counted.
    "Santa Monica": (34.0195, -118.4912, "America/Los_Angeles", "US-CA"),
    "Beverly Hills": (34.0736, -118.4004, "America/Los_Angeles", "US-CA"),
    "West Hollywood": (34.0900, -118.3617, "America/Los_Angeles", "US-CA"),
    "Culver City": (34.0211, -118.3965, "America/Los_Angeles", "US-CA"),
    "Pasadena": (34.1478, -118.1445, "America/Los_Angeles", "US-CA"),
    "Malibu": (34.0259, -118.7798, "America/Los_Angeles", "US-CA"),
    "San Diego": (32.7157, -117.1611, "America/Los_Angeles", "US-CA"),
    "Santa Barbara": (34.4208, -119.6982, "America/Los_Angeles", "US-CA"),
    "Carmel-by-the-Sea": (36.5552, -121.9233, "America/Los_Angeles", "US-CA"),
    "Sacramento": (38.5816, -121.4944, "America/Los_Angeles", "US-CA"),
    "Palm Springs": (33.8303, -116.5453, "America/Los_Angeles", "US-CA"),
    "Queens": (40.7282, -73.7949, "America/New_York", "US-NY"),
    "Bronx": (40.8448, -73.8648, "America/New_York", "US-NY"),
    "Staten Island": (40.5795, -74.1502, "America/New_York", "US-NY"),
    "Pocantico Hills": (41.0890, -73.8326, "America/New_York", "US-NY"),
    "Hudson": (42.2529, -73.7910, "America/New_York", "US-NY"),
    "East Hampton": (40.9634, -72.1848, "America/New_York", "US-NY"),
    "Buffalo": (42.8864, -78.8784, "America/New_York", "US-NY"),
    # SF to San Jose, both sides of the bay (approximate city centres, hand-entered).
    "Daly City": (37.6879, -122.4702, "America/Los_Angeles", "US-CA"),
    "Brisbane": (37.6808, -122.3999, "America/Los_Angeles", "US-CA"),
    "South San Francisco": (37.6547, -122.4077, "America/Los_Angeles", "US-CA"),
    "Pacifica": (37.6138, -122.4869, "America/Los_Angeles", "US-CA"),
    "San Bruno": (37.6305, -122.4111, "America/Los_Angeles", "US-CA"),
    "Millbrae": (37.5985, -122.3872, "America/Los_Angeles", "US-CA"),
    "Burlingame": (37.5779, -122.3481, "America/Los_Angeles", "US-CA"),
    "Hillsborough": (37.5741, -122.3794, "America/Los_Angeles", "US-CA"),
    "San Mateo": (37.563, -122.3255, "America/Los_Angeles", "US-CA"),
    "Foster City": (37.5585, -122.2711, "America/Los_Angeles", "US-CA"),
    "Belmont": (37.5202, -122.2758, "America/Los_Angeles", "US-CA"),
    "San Carlos": (37.5072, -122.2605, "America/Los_Angeles", "US-CA"),
    "Redwood City": (37.4852, -122.2364, "America/Los_Angeles", "US-CA"),
    "Atherton": (37.4613, -122.1977, "America/Los_Angeles", "US-CA"),
    "Woodside": (37.4299, -122.2539, "America/Los_Angeles", "US-CA"),
    "Portola Valley": (37.3841, -122.2352, "America/Los_Angeles", "US-CA"),
    "East Palo Alto": (37.4688, -122.1411, "America/Los_Angeles", "US-CA"),
    "Los Altos": (37.3852, -122.1141, "America/Los_Angeles", "US-CA"),
    "Los Altos Hills": (37.3797, -122.1375, "America/Los_Angeles", "US-CA"),
    "Sunnyvale": (37.3688, -122.0363, "America/Los_Angeles", "US-CA"),
    "Santa Clara": (37.3541, -121.9552, "America/Los_Angeles", "US-CA"),
    "Cupertino": (37.323, -122.0322, "America/Los_Angeles", "US-CA"),
    "Campbell": (37.2872, -121.95, "America/Los_Angeles", "US-CA"),
    "Milpitas": (37.4323, -121.8996, "America/Los_Angeles", "US-CA"),
    "Morgan Hill": (37.1305, -121.6544, "America/Los_Angeles", "US-CA"),
    "Emeryville": (37.8313, -122.2852, "America/Los_Angeles", "US-CA"),
    "Albany": (37.8869, -122.2978, "America/Los_Angeles", "US-CA"),
    "El Cerrito": (37.9161, -122.3108, "America/Los_Angeles", "US-CA"),
    "Alameda": (37.7652, -122.2416, "America/Los_Angeles", "US-CA"),
    "San Leandro": (37.7249, -122.1561, "America/Los_Angeles", "US-CA"),
    "Castro Valley": (37.6941, -122.0864, "America/Los_Angeles", "US-CA"),
    "Hayward": (37.6688, -122.0808, "America/Los_Angeles", "US-CA"),
    "Union City": (37.5934, -122.0438, "America/Los_Angeles", "US-CA"),
    "Newark": (37.5297, -122.0402, "America/Los_Angeles", "US-CA"),
    "Fremont": (37.5485, -121.9886, "America/Los_Angeles", "US-CA"),
    "Walnut Creek": (37.9101, -122.0652, "America/Los_Angeles", "US-CA"),
    "Lafayette": (37.8858, -122.118, "America/Los_Angeles", "US-CA"),
    "Pleasanton": (37.6624, -121.8747, "America/Los_Angeles", "US-CA"),
    "Livermore": (37.6819, -121.768, "America/Los_Angeles", "US-CA"),
    "Dublin": (37.7022, -121.9358, "America/Los_Angeles", "US-CA"),
    "Santa Cruz": (36.9741, -122.0308, "America/Los_Angeles", "US-CA"),
}

# Time zones that are aliases of each other for this purpose.
_TZ_EQUIV = {
    "America/Montreal": "America/Toronto",
    "America/Detroit": "America/New_York",
}


def _build() -> dict[str, tuple[float, float, str, str]]:
    out: dict[str, tuple[float, float, str, str]] = {}
    for name, entry in _CENTROIDS.items():
        key = normalize_city(name)
        if key in out:  # e.g. "Manhattan" is an alias of "New York City" in the matcher
            raise ValueError(f"city table: {name!r} collides with another entry as {key!r}")
        out[key] = entry
    return out


CENTROIDS = _build()


def centroid_for(city: str, time_zone: str | None) -> tuple[float, float] | None:
    entry = CENTROIDS.get(normalize_city(city))
    if entry is None:
        return None
    lat, lng, expected_tz, _ = entry
    if time_zone and _TZ_EQUIV.get(time_zone, time_zone) != expected_tz:
        return None
    return lat, lng


def subdivision_for(city: str, time_zone: str | None) -> str | None:
    """State/province code (e.g. "US-CA") for a known city, with the same time-zone guard."""
    entry = CENTROIDS.get(normalize_city(city))
    if entry is None or centroid_for(city, time_zone) is None:
        return None
    return entry[3]


def known_cities() -> list[tuple[str, float, float, str]]:
    """(city as written in the data, lat, lng, subdivision) for every entry."""
    return [(name, lat, lng, sub) for name, (lat, lng, _, sub) in _CENTROIDS.items()]


def nearest_city(lat: float, lng: float, max_km: float = 12.0) -> str:
    """The known California city whose centre is nearest, or "Bay Area" if none is close."""
    best, best_km = "Bay Area", max_km
    for name, clat, clng, sub in known_cities():
        if sub != "US-CA":
            continue
        km = math.hypot((lat - clat) * 111, (lng - clng) * 88)
        if km < best_km:
            best, best_km = name, km
    return best
