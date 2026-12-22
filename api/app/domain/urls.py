"""Booking URL classification, canonicalization and hygiene checks.

Pure string handling only: this module never fetches anything. Booking-platform URLs are only
parsed, never requested (see the legal guardrails in BUILD_PLAN.md).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.domain.fields import Provider

# Hosts the service must never fetch from. Enforced again in the fetcher (Day 2).
PLATFORM_HOSTS: dict[str, Provider] = {
    "resy.com": Provider.RESY,
    "exploretock.com": Provider.TOCK,
    "opentable.com": Provider.OPENTABLE,
    "sevenrooms.com": Provider.SEVENROOMS,
}
# Same company, but editorial content rather than a booking page.
EDITORIAL_HOSTS: dict[str, Provider] = {"blog.resy.com": Provider.RESY}

_TRACKING_PARAMS = {"date", "seats", "party_size", "covers", "time"}


def _host(url: str) -> str:
    host = urlsplit(url).hostname or ""
    return host.removeprefix("www.")


def platform_for_url(url: str) -> Provider | None:
    """The booking platform a URL belongs to (booking pages only, not their blogs)."""
    host = _host(url)
    if host in EDITORIAL_HOSTS:
        return None
    for platform_host, provider in PLATFORM_HOSTS.items():
        if host == platform_host or host.endswith("." + platform_host):
            return provider
    return None


def is_editorial_url(url: str) -> bool:
    return _host(url) in EDITORIAL_HOSTS


def is_platform_host(url: str) -> bool:
    host = _host(url)
    return platform_for_url(url) is not None or host in EDITORIAL_HOSTS


@dataclass
class UrlIssue:
    code: str  # stale_date_param | noncanonical_path | not_a_venue_page
    detail: str


@dataclass
class CanonicalUrl:
    url: str
    provider: Provider
    provider_venue_id: str | None
    issues: list[UrlIssue] = field(default_factory=list)


def canonicalize_booking_url(url: str, today: date) -> CanonicalUrl | None:
    """Canonical booking-page URL for a platform link, or None if it isn't a platform link.

    Per-request parameters (date, seats, ...) are stripped: deep links are generated per user
    request from the canonical URL, so a stored link can never point at a past date.
    """
    provider = platform_for_url(url)
    if provider is None:
        return None
    parts = urlsplit(url.strip())
    query = parse_qsl(parts.query, keep_blank_values=True)
    issues: list[UrlIssue] = []

    for key, value in query:
        if key == "date":
            try:
                if date.fromisoformat(value) < today:
                    issues.append(
                        UrlIssue("stale_date_param", f"link is pinned to past date {value}")
                    )
            except ValueError:
                issues.append(UrlIssue("stale_date_param", f"unparseable date param {value!r}"))

    kept = [(k, v) for k, v in query if k not in _TRACKING_PARAMS and not k.startswith("utm_")]
    segments = [s for s in parts.path.split("/") if s]
    venue_id: str | None = None
    host = _host(url)

    if provider is Provider.RESY:
        host = "resy.com"
        kept = []  # venueId etc. are not needed for the canonical venue page
        if len(segments) == 4 and segments[0] == "cities" and segments[2] == "venues":
            venue_id = f"{segments[1]}/{segments[3]}"
        elif len(segments) == 3 and segments[0] == "cities":
            venue_id = f"{segments[1]}/{segments[2]}"
            issues.append(
                UrlIssue(
                    "noncanonical_path",
                    "legacy /cities/{city}/{slug} path; expected /cities/{city}/venues/{slug}",
                )
            )
        else:
            issues.append(UrlIssue("not_a_venue_page", f"unrecognized Resy path {parts.path!r}"))
    elif provider is Provider.TOCK:
        host = "www.exploretock.com"
        if segments:
            venue_id = segments[0]
            segments = segments[:1]
        else:
            issues.append(UrlIssue("not_a_venue_page", "Tock URL has no venue slug"))
    else:
        venue_id = "/".join(segments) or None

    path = "/" + "/".join(segments) if segments else "/"
    canonical = urlunsplit(("https", host, path, urlencode(kept), ""))
    return CanonicalUrl(canonical, provider, venue_id, issues)


def deep_link(
    canonical_url: str,
    provider: Provider,
    dining_date: date,
    party_size: int,
    dining_time: time | None = None,
) -> str:
    """Per-request deep link that pre-fills date, party size and (Resy reads ``time=HHMM``, seen
    on a venue page 2026-12-21) the dining time, where the platform supports it."""
    if provider is Provider.RESY:
        q: dict[str, str | int] = {"date": dining_date.isoformat(), "seats": party_size}
        if dining_time is not None:
            q["time"] = dining_time.strftime("%H%M")
        return f"{canonical_url}?{urlencode(q)}"
    return canonical_url
