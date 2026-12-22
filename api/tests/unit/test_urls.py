from datetime import date, time

from app.domain.fields import Provider
from app.domain.urls import (
    canonicalize_booking_url,
    deep_link,
    is_editorial_url,
    is_platform_host,
    platform_for_url,
)

TODAY = date(2026, 12, 19)


def test_canonical_resy_url_is_unchanged_and_has_venue_id() -> None:
    c = canonicalize_booking_url("https://resy.com/cities/new-york-ny/venues/le-bernardin", TODAY)
    assert c is not None
    assert c.url == "https://resy.com/cities/new-york-ny/venues/le-bernardin"
    assert c.provider is Provider.RESY
    assert c.provider_venue_id == "new-york-ny/le-bernardin"
    assert c.issues == []


def test_past_date_param_is_flagged_and_stripped() -> None:
    # Real row from Pearl's dataset.
    c = canonicalize_booking_url(
        "https://resy.com/cities/montreal-qc/venues/sushi-nishinokaze?date=2025-05-26", TODAY
    )
    assert c is not None
    assert c.url == "https://resy.com/cities/montreal-qc/venues/sushi-nishinokaze"
    assert [i.code for i in c.issues] == ["stale_date_param"]


def test_future_date_param_is_stripped_but_not_flagged() -> None:
    c = canonicalize_booking_url(
        "https://resy.com/cities/new-york-ny/venues/jupiter?date=2027-01-11&seats=2", TODAY
    )
    assert c is not None
    assert c.url == "https://resy.com/cities/new-york-ny/venues/jupiter"
    assert c.issues == []


def test_legacy_resy_path_is_noncanonical() -> None:
    # Format seen on joinpearl.co venue pages (e.g. Daniel).
    c = canonicalize_booking_url("https://resy.com/cities/ny/daniel", TODAY)
    assert c is not None
    assert c.provider_venue_id == "ny/daniel"
    assert [i.code for i in c.issues] == ["noncanonical_path"]


def test_resy_query_ids_and_trailing_slash_are_normalized() -> None:
    a = canonicalize_booking_url(
        "https://resy.com/cities/philadelphia-pa/venues/dizengoff?venueId=74316", TODAY
    )
    b = canonicalize_booking_url(
        "https://www.resy.com/cities/napa-ca/venues/ciccio-napa-valley/", TODAY
    )
    assert a is not None and b is not None
    assert a.url == "https://resy.com/cities/philadelphia-pa/venues/dizengoff"
    assert b.url == "https://resy.com/cities/napa-ca/venues/ciccio-napa-valley"


def test_tock_url() -> None:
    c = canonicalize_booking_url("https://exploretock.com/sushi-sho-nyc/search?date=x", TODAY)
    assert c is not None
    assert c.url == "https://www.exploretock.com/sushi-sho-nyc"
    assert c.provider_venue_id == "sushi-sho-nyc"


def test_blog_and_venue_sites_are_not_booking_urls() -> None:
    blog = "https://blog.resy.com/2023/02/how-to-get-into-tatiana/"
    assert canonicalize_booking_url(blog, TODAY) is None
    assert platform_for_url(blog) is None
    assert is_editorial_url(blog)
    assert is_platform_host(blog)  # still never fetched
    site = "https://www.georgiaboyatl.com/the-experience"
    assert canonicalize_booking_url(site, TODAY) is None
    assert not is_platform_host(site)


def test_lookalike_hosts_are_not_platforms() -> None:
    assert platform_for_url("https://notresy.com/cities/x/venues/y") is None
    assert platform_for_url("https://resy.com.evil.example/cities/x/venues/y") is None


def test_deep_link_prefills_date_and_party() -> None:
    url = deep_link(
        "https://resy.com/cities/new-york-ny/venues/kono", Provider.RESY, date(2027, 1, 18), 4
    )
    assert url == "https://resy.com/cities/new-york-ny/venues/kono?date=2027-01-18&seats=4"


def test_deep_link_prefills_time_when_given() -> None:
    url = deep_link(
        "https://resy.com/cities/mountain-view-ca-ca/venues/sushi-adachi-mountain-view",
        Provider.RESY,
        date(2026, 12, 23),
        2,
        time(19, 0),
    )
    assert url.endswith("?date=2026-12-23&seats=2&time=1900")
