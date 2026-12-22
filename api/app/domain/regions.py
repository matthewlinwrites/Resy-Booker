"""Geographic scopes the service can be limited to (settings.region).

settings.region is a comma-separated list of region keys ("california,new_york") or "all".
Membership comes from the venue's city via the hand-entered city table, which records each city's
state (Pearl's data has no addresses). A city not in that table is outside every region: better to
leave a venue out than to show it in the wrong place.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.domain.city_centroids import centroid_for, known_cities, subdivision_for

ALL = "all"

# (subdivision, lat, lng) -> member?
Member = Callable[[str, float, float], bool]


@dataclass(frozen=True)
class Region:
    key: str
    label: str
    # min_lng, min_lat, max_lng, max_lat: used to frame the map
    bbox: tuple[float, float, float, float]
    member: Member
    # When set, the region is exactly these cities (venue city labels), not a shape.
    only: frozenset[str] | None = None

    def cities(self) -> list[str]:
        """Cities (as written in the data) that belong to this region."""
        if self.only is not None:
            return [name for name, *_ in known_cities() if name in self.only]
        return [name for name, lat, lng, sub in known_cities() if self.member(sub, lat, lng)]


def _in_state(code: str) -> Member:
    return lambda sub, _lat, _lng: sub == code


def _bay(sub: str, lat: float, lng: float) -> bool:
    return sub == "US-CA" and 36.85 <= lat <= 38.9 and -123.65 <= lng <= -121.55


# What we'd actually drive to: SF down the Peninsula to San Jose, and San Jose up to Fremont.
# Excludes Oakland/Berkeley, Marin, Napa/Sonoma, the coast and Santa Cruz on purpose.
PENINSULA_SOUTH_BAY = frozenset(
    {
        "San Francisco",
        "Daly City",
        "Brisbane",
        "South San Francisco",
        "San Bruno",
        "Pacifica",
        "Millbrae",
        "Burlingame",
        "Hillsborough",
        "San Mateo",
        "Foster City",
        "Belmont",
        "San Carlos",
        "Redwood City",
        "Woodside",
        "Atherton",
        "Menlo Park",
        "Portola Valley",
        "East Palo Alto",
        "Palo Alto",
        "Los Altos",
        "Los Altos Hills",
        "Mountain View",
        "Sunnyvale",
        "Santa Clara",
        "Cupertino",
        "Campbell",
        "Saratoga",
        "Los Gatos",
        "San Jose",
        "Milpitas",
        "Fremont",
        "Newark",
    }
)

REGIONS: dict[str, Region] = {
    "california": Region(
        "california", "California", (-124.5, 32.5, -114.1, 42.0), _in_state("US-CA")
    ),
    "new_york": Region("new_york", "New York", (-79.8, 40.45, -71.8, 45.05), _in_state("US-NY")),
    "bay_area": Region("bay_area", "San Francisco Bay Area", (-123.65, 36.85, -121.55, 38.9), _bay),
    "sf_south_bay": Region(
        "sf_south_bay",
        "SF to San Jose",
        (-122.55, 37.2, -121.85, 37.82),
        lambda sub, _lat, _lng: sub == "US-CA",
        PENINSULA_SOUTH_BAY,
    ),
}


def get_regions(setting: str) -> list[Region] | None:
    """None means unrestricted. Unknown keys raise, so a typo in REGION fails loudly."""
    keys = [k.strip() for k in setting.split(",") if k.strip()]
    if not keys or ALL in keys:
        return None
    unknown = [k for k in keys if k not in REGIONS]
    if unknown:
        raise ValueError(f"unknown region(s) {unknown}; use any of {[*REGIONS]} or {ALL!r}")
    return [REGIONS[k] for k in keys]


def city_in_regions(city: str, time_zone: str | None, regions: list[Region] | None) -> bool:
    if regions is None:
        return True
    sub, point = subdivision_for(city, time_zone), centroid_for(city, time_zone)
    if sub is None or point is None:
        return False
    return any(city in r.only if r.only is not None else r.member(sub, *point) for r in regions)
