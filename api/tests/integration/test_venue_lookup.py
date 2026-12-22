"""Looking up one restaurant by name: the type-ahead's list, and its answer for a date."""

from __future__ import annotations

import httpx
import pytest

from app.infra.models import Venue
from app.ingest.geocode import CensusGeocoder, GeoPoint
from app.settings import settings
from tests.integration.helpers import register

pytestmark = pytest.mark.db


async def test_find_by_name_then_ask_about_a_date(
    app_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def geocode(self: CensusGeocoder, venue: Venue) -> GeoPoint:
        return GeoPoint(37.2872, -121.9500, "census")

    monkeypatch.setattr(CensusGeocoder, "geocode", geocode)
    monkeypatch.setattr(settings, "admin_emails", "admin@example.com")
    c = app_client
    admin = await register(c, "admin@example.com")
    body = {
        "name": "Hono",
        "resy_url": "https://resy.com/cities/campbell-ca/venues/hono",
        "address": "33 S Central Ave, Campbell, CA",
    }
    sub = (await c.post("/v1/submissions", json=body, headers=admin)).json()
    assert (await c.get("/v1/venue-names")).json() == []
    await c.post(f"/v1/submissions/{sub['id']}/approve", headers=admin)

    [hono] = (await c.get("/v1/venue-names")).json()
    assert (hono["name"], hono["city"]) == ("Hono", "Campbell")
    params = {"date": "2027-01-08", "time": "19:30", "seats": 4}
    v = (await c.get(f"/v1/venues/{hono['id']}", params=params)).json()
    assert v["for_date"]["book_url"].endswith("?date=2027-01-08&seats=4&time=1930")
    assert (await c.get(f"/v1/venues/{hono['id']}")).json()["for_date"] is None
