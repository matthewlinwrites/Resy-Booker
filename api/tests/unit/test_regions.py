import pytest

from app.domain.regions import REGIONS, city_in_regions, get_regions

CA_NY = get_regions("california,new_york")


def test_california_and_new_york_membership():
    for city in ("San Francisco", "Los Angeles", "Napa", "Petaluma", "New York City", "Brooklyn"):
        assert city_in_regions(city, None, CA_NY), city
    for city in ("Seattle", "Chicago", "Portland", "Miami", "Toronto"):
        assert not city_in_regions(city, None, CA_NY), city


def test_hollywood_florida_is_not_california():
    # The table's Hollywood is Hollywood, FL (from the venue's time zone).
    assert not city_in_regions("Hollywood", "America/New_York", CA_NY)


def test_bay_area_is_a_subset_of_california():
    bay = get_regions("bay_area")
    assert city_in_regions("Healdsburg", None, bay)
    assert not city_in_regions("Los Angeles", None, bay)
    assert set(REGIONS["bay_area"].cities()) < set(REGIONS["california"].cities())


def test_unknown_city_is_outside_every_region():
    assert not city_in_regions("Atlantis", None, CA_NY)


def test_all_means_unrestricted():
    assert get_regions("all") is None
    assert city_in_regions("Atlantis", None, None)


def test_unknown_region_fails_loudly():
    with pytest.raises(ValueError, match="unknown region"):
        get_regions("california,newyork")
