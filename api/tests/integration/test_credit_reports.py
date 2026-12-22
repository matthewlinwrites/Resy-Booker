"""People say whether they saw the Resy Credit badge; the mark changes once an admin checks."""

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
PAGE = "https://resy.com/cities/campbell-ca/venues/hono"


@pytest.fixture(autouse=True)
def _setup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "admin_emails", "admin@example.com")

    async def geocode(self: CensusGeocoder, venue: Venue) -> GeoPoint:
        return GeoPoint(37.2872, -121.9500, "census")

    monkeypatch.setattr(CensusGeocoder, "geocode", geocode)


async def _hono(c: httpx.AsyncClient, admin: Auth) -> str:
    body = {"name": "Hono", "resy_url": PAGE, "address": "33 S Central, Campbell, CA"}
    sub = (await c.post("/v1/submissions", json=body, headers=admin)).json()
    r = await c.post(f"/v1/submissions/{sub['id']}/approve", headers=admin)
    return r.json()["venue_id"]


async def _say(c: httpx.AsyncClient, who: Auth, vid: str, eligible: bool) -> httpx.Response:
    return await c.post(f"/v1/venues/{vid}/credit-report", json={"eligible": eligible}, headers=who)


async def _check(c: httpx.AsyncClient, who: Auth, vid: str, eligible: bool | None) -> int:
    r = await c.post(f"/v1/credit-reports/{vid}/resolve", json={"eligible": eligible}, headers=who)
    return r.status_code


async def _queue(c: httpx.AsyncClient, admin: Auth) -> list[dict[str, Any]]:
    return (await c.get("/v1/credit-reports", headers=admin)).json()


async def _mark(c: httpx.AsyncClient, vid: str) -> tuple[str | None, bool]:
    v = (await c.get(f"/v1/venues/{vid}")).json()
    credit = v["fields"].get("resy_credit")
    assert (v["credit_checked_at"] is not None) == (credit is not None)
    return (credit["value"]["status"] if credit else None), v["credit_waiting"]


async def test_answers_wait_until_an_admin_checks(app_client: httpx.AsyncClient) -> None:
    c = app_client
    admin = await register(c, "admin@example.com", name="Admin")
    claire = await register(c, "claire@example.com", name="Claire")
    sam = await register(c, "sam@example.com", name="Sam")
    vid = await _hono(c, admin)

    assert (await _say(c, {}, vid, True)).status_code == 401
    assert (await _say(c, claire, vid, False)).json() == {"status": "waiting"}
    assert (await _say(c, claire, vid, True)).status_code == 201  # changed her mind: still one
    assert (await _say(c, sam, vid, False)).status_code == 201
    assert await _mark(c, vid) == (None, True)
    eligible = {"resy_credit": "eligible"}
    assert (await c.get("/v1/venues", params=eligible)).json()["total"] == 0
    assert (await c.get("/v1/stats")).json()["credit_reports_open"] == 1  # one place to check

    assert (await c.get("/v1/credit-reports", headers=claire)).status_code == 403
    assert await _check(c, claire, vid, True) == 403
    [item] = await _queue(c, admin)
    assert (item["venue_name"], item["url"], item["current"]) == ("Hono", PAGE, None)
    assert {(a["by"], a["eligible"]) for a in item["answers"]} == {("Claire", True), ("Sam", False)}

    assert await _check(c, admin, vid, True) == 200
    assert await _mark(c, vid) == ("eligible", False)
    assert (await c.get("/v1/venues", params=eligible)).json()["total"] == 1
    assert await _queue(c, admin) == []
    assert await _check(c, admin, vid, True) == 409


async def test_dismiss_keeps_the_mark_and_an_admins_answer_counts(
    app_client: httpx.AsyncClient,
) -> None:
    c = app_client
    admin = await register(c, "admin@example.com")
    claire = await register(c, "claire@example.com")
    vid = await _hono(c, admin)
    assert (await _say(c, admin, vid, True)).json() == {"status": "recorded"}
    assert await _mark(c, vid) == ("eligible", False)

    await _say(c, claire, vid, False)
    assert await _mark(c, vid) == ("eligible", True)
    assert await _check(c, admin, vid, None) == 200
    assert await _mark(c, vid) == ("eligible", False)

    # She can report again later, and a manual check settles it too.
    await _say(c, claire, vid, False)
    claim = {
        "venue_id": vid,
        "field": "resy_credit",
        "value": {"status": "not_eligible"},
        "source_url": PAGE,
    }
    assert (await c.post("/v1/claims", json=claim, headers=claire)).status_code == 403
    assert (await c.post("/v1/claims", json=claim, headers=admin)).status_code == 201
    assert await _mark(c, vid) == ("not_eligible", False)
