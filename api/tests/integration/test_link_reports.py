"""Anyone can flag a broken booking link; everyone is warned; an admin settles it."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.infra.models import Venue
from app.ingest.geocode import CensusGeocoder, GeoPoint
from app.settings import settings
from tests.integration.helpers import register

pytestmark = pytest.mark.db
Auth = dict[str, str]
PAGE = "https://resy.com/cities/campbell-ca/venues/"


@pytest.fixture(autouse=True)
def _setup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "admin_emails", "admin@example.com")

    async def geocode(self: CensusGeocoder, venue: Venue) -> GeoPoint:
        return GeoPoint(37.2872, -121.9500, "census")

    monkeypatch.setattr(CensusGeocoder, "geocode", geocode)


async def _list(c: httpx.AsyncClient, admin: Auth, name: str) -> str:
    body = {"name": name, "resy_url": PAGE + name.lower(), "address": "33 S Central, Campbell, CA"}
    sub = (await c.post("/v1/submissions", json=body, headers=admin)).json()
    r = await c.post(f"/v1/submissions/{sub['id']}/approve", headers=admin)
    assert r.status_code == 200, r.text
    return r.json()["venue_id"]


async def _venue(c: httpx.AsyncClient, vid: str) -> dict[str, Any]:
    return (await c.get(f"/v1/venues/{vid}", params={"date": "2027-01-08"})).json()


async def _report(c: httpx.AsyncClient, who: Auth, vid: str, reason: str = "not_loading") -> int:
    r = await c.post(f"/v1/venues/{vid}/link-report", json={"reason": reason}, headers=who)
    return r.status_code


async def _open(c: httpx.AsyncClient, admin: Auth) -> list[dict[str, Any]]:
    return (await c.get("/v1/link-reports", headers=admin)).json()


async def test_report_then_replace_the_link(app_client: httpx.AsyncClient) -> None:
    c = app_client
    admin = await register(c, "admin@example.com", name="Admin")
    her = await register(c, "claire@example.com", name="Claire")
    hono, other = await _list(c, admin, "Hono"), await _list(c, admin, "Other")
    assert await _report(c, {}, hono) == 401
    for _ in range(2):  # saying it twice is one report
        assert await _report(c, her, hono) == 201
    assert await _report(c, admin, hono, "wrong_restaurant") == 201
    assert await _report(c, her, hono, "ugly") == 422

    [rep] = await _open(c, admin)
    assert rep["url"] == PAGE + "hono"
    assert rep["reports"] == [
        "Claire: the page doesn't load",
        "Admin: it opens a different restaurant",
    ]
    flagged = {v["name"]: v["link_reported"] for v in (await c.get("/v1/venues")).json()["items"]}
    assert flagged == {"Hono": True, "Other": False}
    for asked, names in (("false", ["Other"]), ("true", ["Hono"])):  # search leaves out reported
        page = (await c.get("/v1/venues", params={"link_reported": asked})).json()
        assert [v["name"] for v in page["items"]] == names and page["total"] == 1

    url = f"/v1/link-reports/{rep['id']}/resolve"
    for link, code in (
        (PAGE + "hono", 422),  # the broken one again
        (PAGE + "other", 409),  # another restaurant's page
        ("http://resy.com/cities/campbell-ca/venues/hono-2", 422),
        ("https://www.opentable.com/r/hono", 422),
    ):
        r = await c.post(url, json={"action": "new_link", "resy_url": link}, headers=admin)
        assert r.status_code == code, link
    assert len(await _open(c, admin)) == 1
    good = {"action": "new_link", "resy_url": PAGE + "hono-2?date=2026-12-24"}
    assert (await c.post(url, json=good, headers=her)).status_code == 403
    assert (await c.post(url, json=good, headers=admin)).json() == {"status": "fixed"}
    v = await _venue(c, hono)
    assert v["for_date"]["book_url"].startswith(PAGE + "hono-2?date=2027-01-08")
    assert not v["link_reported"] and not (await _venue(c, other))["link_reported"]
    assert (await c.post(url, json=good, headers=admin)).status_code == 409


async def test_link_works_and_can_be_reported_again(app_client: httpx.AsyncClient) -> None:
    c = app_client
    admin = await register(c, "admin@example.com")
    vid = await _list(c, admin, "Hono")
    await _report(c, admin, vid)
    [rep] = await _open(c, admin)
    r = await c.post(
        f"/v1/link-reports/{rep['id']}/resolve", json={"action": "works"}, headers=admin
    )
    assert r.json() == {"status": "dismissed"}
    v = await _venue(c, vid)
    assert not v["link_reported"] and v["for_date"]["book_url"].startswith(PAGE + "hono")
    assert await _report(c, admin, vid) == 201
    assert len(await _open(c, admin)) == 1

    # Changing the link with a manual check settles the report too.
    claim = {
        "venue_id": vid,
        "field": "booking_url",
        "value": {"url": PAGE + "hono-3", "provider": "resy"},
        "source_url": PAGE + "hono-3",
    }
    assert (await c.post("/v1/claims", json=claim, headers=admin)).status_code == 201
    assert await _open(c, admin) == []


async def test_left_resy_goes_out_of_search(app_client: httpx.AsyncClient) -> None:
    c = app_client
    admin = await register(c, "admin@example.com")
    her = await register(c, "claire@example.com")
    vid = await _list(c, admin, "Hono")
    await _report(c, her, vid, "not_on_resy")
    assert (await c.get("/v1/link-reports", headers=her)).status_code == 403
    [rep] = await _open(c, admin)
    r = await c.post(
        f"/v1/link-reports/{rep['id']}/resolve", json={"action": "not_on_resy"}, headers=admin
    )
    assert r.json() == {"status": "fixed"}
    assert (await c.get("/v1/venues", params={"provider": "resy"})).json()["total"] == 0
    assert (await c.get("/v1/venue-names")).json() == []
    v = await _venue(c, vid)  # still on someone's list, perhaps: no button to a dead page
    assert v["for_date"]["book_url"] is None and not v["link_reported"]
