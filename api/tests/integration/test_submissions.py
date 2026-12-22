"""Suggested restaurants stay out of the app until an admin approves them."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.infra.models import Venue
from app.ingest.geocode import CensusGeocoder, GeoPoint
from app.settings import settings
from tests.integration.helpers import register

pytestmark = pytest.mark.db

ADMIN = "admin@example.com"
HONO = {
    "name": "Hono",
    "resy_url": "https://resy.com/cities/campbell-ca/venues/hono?date=2026-12-24",
    "address": "33 S Central Ave, Campbell, CA",
}


@pytest.fixture(autouse=True)
def _setup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "admin_emails", f" {ADMIN.upper()} ,other@example.com")

    async def geocode(self: CensusGeocoder, venue: Venue) -> GeoPoint:
        return GeoPoint(37.2872, -121.9500, "census")

    monkeypatch.setattr(CensusGeocoder, "geocode", geocode)


async def _names(client: httpx.AsyncClient) -> list[str]:
    return [v["name"] for v in (await client.get("/v1/venues")).json()["items"]]


async def test_listed_only_after_an_admin_approves(app_client: httpx.AsyncClient) -> None:
    admin = await register(app_client, ADMIN)
    her = await register(app_client, "her@example.com", name="Her")
    r = await app_client.post("/v1/submissions", json=HONO, headers=her)
    assert r.status_code == 201, r.text
    sub = r.json()
    assert sub["status"] == "pending" and "date=" not in sub["resy_url"]
    assert await _names(app_client) == []

    queue = (await app_client.get("/v1/submissions/queue", headers=admin)).json()
    assert [(q["name"], q["submitted_by"]) for q in queue] == [("Hono", "Her")]
    r = await app_client.post(f"/v1/submissions/{sub['id']}/approve", headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["city"] == "Campbell" and r.json()["geocoded"]
    assert await _names(app_client) == ["Hono"]
    assert (await app_client.get("/v1/submissions/queue", headers=admin)).json() == []
    assert (await app_client.get("/v1/submissions", headers=her)).json()[0]["status"] == "approved"

    # Decided once; and a listed restaurant can't be suggested again.
    r = await app_client.post(f"/v1/submissions/{sub['id']}/reject", json={}, headers=admin)
    assert r.status_code == 409
    r = await app_client.post("/v1/submissions", json=HONO, headers=her)
    assert r.status_code == 409 and "already listed" in r.json()["detail"]


async def test_only_an_admin_can_review(app_client: httpx.AsyncClient) -> None:
    her = await register(app_client, "her@example.com")
    sub = (await app_client.post("/v1/submissions", json=HONO, headers=her)).json()
    for headers, code in ((her, 403), ({}, 401), ({"x-reviewer-key": "dev-reviewer-key"}, 401)):
        assert (await app_client.get("/v1/submissions/queue", headers=headers)).status_code == code
        for action in ("approve", "reject"):
            r = await app_client.post(
                f"/v1/submissions/{sub['id']}/{action}", json={}, headers=headers
            )
            assert r.status_code == code
    assert (await app_client.post("/v1/submissions", json=HONO)).status_code == 401
    # The old way in, which skipped review, is gone.
    r = await app_client.post(
        "/v1/venues", json=HONO | {"reviewer": "x"}, headers={"x-reviewer-key": "dev-reviewer-key"}
    )
    assert r.status_code == 405
    assert await _names(app_client) == []
    assert (await app_client.get("/v1/auth/me", headers=her)).json()["is_admin"] is False
    admin = await register(app_client, ADMIN)
    assert (await app_client.get("/v1/auth/me", headers=admin)).json()["is_admin"] is True


async def test_reject_tells_only_the_submitter_why(app_client: httpx.AsyncClient) -> None:
    admin = await register(app_client, ADMIN)
    her = await register(app_client, "her@example.com")
    sub = (await app_client.post("/v1/submissions", json=HONO, headers=her)).json()
    dup = await app_client.post("/v1/submissions", json=HONO, headers=admin)
    assert dup.status_code == 409 and "waiting" in dup.json()["detail"]
    r = await app_client.post(
        f"/v1/submissions/{sub['id']}/reject", json={"note": "Too far"}, headers=admin
    )
    assert r.status_code == 200
    mine = (await app_client.get("/v1/submissions", headers=her)).json()
    assert [(m["status"], m["note"]) for m in mine] == [("rejected", "Too far")]
    assert (await app_client.get("/v1/submissions", headers=admin)).json() == []
    assert await _names(app_client) == []
    # Rejected isn't forever: it can be suggested again.
    assert (await app_client.post("/v1/submissions", json=HONO, headers=her)).status_code == 201


async def test_double_approve_lists_it_once(app_client: httpx.AsyncClient) -> None:
    admin = await register(app_client, ADMIN)
    sub = (await app_client.post("/v1/submissions", json=HONO, headers=admin)).json()
    url = f"/v1/submissions/{sub['id']}/approve"
    rs = await asyncio.gather(*(app_client.post(url, headers=admin) for _ in range(2)))
    assert sorted(r.status_code for r in rs) == [200, 409]
    assert await _names(app_client) == ["Hono"]


async def test_needs_a_resy_venue_link(app_client: httpx.AsyncClient) -> None:
    her = await register(app_client, "her@example.com")
    for url in (
        "https://www.opentable.com/r/hono",
        "http://resy.com/cities/campbell-ca/venues/hono",
        "https://www.resy.com/cities/campbell-ca/venues/hono",
        "https://resy.com.example.com/cities/campbell-ca/venues/hono",
        "resy.com/cities/campbell-ca/venues/hono",
        "https://resy.com/about",  # right prefix, not a restaurant
    ):
        body = HONO | {"resy_url": url}
        r = await app_client.post("/v1/submissions", json=body, headers=her)
        assert r.status_code == 422, url
