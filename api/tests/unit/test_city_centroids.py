import uuid

from app.domain.city_centroids import centroid_for
from app.infra.models import Venue
from app.ingest.geocode import CityCentroidGeocoder


def test_known_city_with_matching_time_zone():
    assert centroid_for("New York City", "America/New_York") is not None
    assert centroid_for("Montréal", "America/Toronto") is not None


def test_time_zone_mismatch_is_skipped():
    # Portland in the table is Portland, OR; a venue on Eastern time is Portland, ME.
    assert centroid_for("Portland", "America/New_York") is None


def test_unknown_or_ambiguous_city():
    assert centroid_for("Springfield", "America/Chicago") is None
    assert centroid_for("Atlantis", None) is None


def test_missing_time_zone_still_places_known_city():
    assert centroid_for("Chicago", None) is not None


async def test_geocoder_offset_is_small_and_stable():
    venue = Venue(id=uuid.uuid4(), name="X", name_key="x", city="Chicago", time_zone=None)
    a = await CityCentroidGeocoder().geocode(venue)
    b = await CityCentroidGeocoder().geocode(venue)
    assert a == b and a is not None and a.source == "city_centroid"
    lat, lng = centroid_for("Chicago", None)  # type: ignore[misc]
    assert abs(a.lat - lat) <= 0.012 and abs(a.lng - lng) <= 0.012


def test_new_york_city_uses_its_own_point():
    # Regression: an alias ("Manhattan" -> "New York City") once overwrote this entry.
    assert centroid_for("New York City", "America/New_York") == (40.7128, -74.0060)
