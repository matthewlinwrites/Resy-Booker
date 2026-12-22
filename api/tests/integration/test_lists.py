"""Shared lists: who can see one, how people join, and whose pick is whose."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infra.models import SharedList, Venue
from tests.integration.helpers import register

pytestmark = pytest.mark.db
Maker = async_sessionmaker[AsyncSession]
Auth = dict[str, str]


async def _venue(sm: Maker, name: str) -> str:
    vid = uuid.uuid4()
    async with sm() as s, s.begin():
        s.add(Venue(id=vid, name=name, name_key=name.lower(), city="San Jose", country="US"))
    return str(vid)


async def _create(c: httpx.AsyncClient, auth: Auth, name: str = "Want to try") -> dict[str, Any]:
    r = await c.post("/v1/lists", json={"name": name}, headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


async def _token(c: httpx.AsyncClient, auth: Auth, list_id: str) -> str:
    r = await c.post(f"/v1/lists/{list_id}/invite", headers=auth)
    assert r.status_code == 200, r.text
    return r.json()["token"]


async def test_share_a_list_and_see_who_picked_what(
    app_client: httpx.AsyncClient, sessionmaker: Maker
) -> None:
    c = app_client
    me = await register(c, "me@example.com", name="Matthew")
    her = await register(c, "claire@example.com", name="Claire")
    hono, nari = await _venue(sessionmaker, "Hono"), await _venue(sessionmaker, "Nari")
    lst = await _create(c, me)
    url = f"/v1/lists/{lst['id']}"
    await c.put(f"{url}/picks/{hono}", headers=me)

    token = await _token(c, me, lst["id"])
    r = await c.get(f"/v1/lists/invites/{token}", headers=her)
    assert r.json() == {"list_name": "Want to try", "invited_by": "Matthew"}
    joined = (await c.post(f"/v1/lists/invites/{token}", headers=her)).json()
    assert [m["name"] for m in joined["members"]] == ["Matthew", "Claire"]

    # Picking twice is one pick; each person's is their own.
    for _ in range(2):
        assert (await c.put(f"{url}/picks/{hono}", headers=her)).status_code == 200
    await c.put(f"{url}/picks/{nari}", headers=her)
    mine = (await c.get("/v1/lists", headers=me)).json()[0]
    ids = {m["name"]: m["id"] for m in mine["members"]}
    assert {p["venue_id"]: p["user_ids"] for p in mine["picks"]} == {
        hono: [ids["Matthew"], ids["Claire"]],
        nari: [ids["Claire"]],
    }
    # I can't take her pick off, only mine; the place stays while she wants it.
    await c.delete(f"{url}/picks/{nari}", headers=me)
    left = (await c.delete(f"{url}/picks/{hono}", headers=me)).json()
    assert {p["venue_id"]: p["user_ids"] for p in left["picks"]} == {
        hono: [ids["Claire"]],
        nari: [ids["Claire"]],
    }

    day = (date.today() + timedelta(days=1)).isoformat()
    r = await c.get(f"{url}/venues", params={"date": day, "time": "19:00"}, headers=me)
    assert [(v["name"], v["for_date"]["date"]) for v in r.json()] == [("Hono", day), ("Nari", day)]

    # She leaves: her picks go with her, and she can't look any more.
    assert (await c.delete(f"{url}/members/{ids['Claire']}", headers=her)).status_code == 204
    assert (await c.get("/v1/lists", headers=me)).json()[0]["picks"] == []
    assert (await c.get("/v1/lists", headers=her)).json() == []


async def test_a_list_is_invisible_to_everyone_else(
    app_client: httpx.AsyncClient, sessionmaker: Maker
) -> None:
    c = app_client
    me, other = await register(c, "me@example.com"), await register(c, "other@example.com")
    v = await _venue(sessionmaker, "Hono")
    lst = await _create(c, me)
    url = f"/v1/lists/{lst['id']}"
    calls = [
        ("DELETE", url),
        ("POST", f"{url}/invite"),
        ("PUT", f"{url}/picks/{v}"),
        ("DELETE", f"{url}/picks/{v}"),
        ("DELETE", f"{url}/members/{lst['owner_id']}"),
        ("GET", f"{url}/venues?date=2026-12-30"),
    ]
    for method, path in calls:
        assert (await c.request(method, path, headers=other)).status_code == 404, path
        assert (await c.request(method, path)).status_code == 401, path
    assert (await c.get("/v1/lists", headers=other)).json() == []
    assert (await c.get("/v1/lists")).status_code == 401


async def test_an_invite_works_once_and_expires(
    app_client: httpx.AsyncClient, sessionmaker: Maker
) -> None:
    c = app_client
    me = await register(c, "me@example.com")
    a, b = await register(c, "a@example.com"), await register(c, "b@example.com")
    lst = await _create(c, me)
    token = await _token(c, me, lst["id"])
    # Trying your own link doesn't use it up.
    assert (await c.post(f"/v1/lists/invites/{token}", headers=me)).status_code == 200
    rs = await asyncio.gather(
        *(c.post(f"/v1/lists/invites/{token}", headers=who) for who in (a, b))
    )
    assert sorted(r.status_code for r in rs) == [200, 404]

    old = await _token(c, me, lst["id"])
    new = await _token(c, me, lst["id"])  # replaces the old link
    assert (await c.get(f"/v1/lists/invites/{old}", headers=b)).status_code == 404
    assert (await c.get(f"/v1/lists/invites/{new}", headers=b)).status_code == 200
    async with sessionmaker() as s, s.begin():
        past = datetime.now(UTC) - timedelta(minutes=1)
        await s.execute(update(SharedList).values(invite_expires_at=past))
    assert (await c.post(f"/v1/lists/invites/{new}", headers=b)).status_code == 404


async def test_only_the_owner_removes_people_or_deletes(app_client: httpx.AsyncClient) -> None:
    c = app_client
    me, her = await register(c, "me@example.com"), await register(c, "claire@example.com")
    lst = await _create(c, me, "  Tahoe trip ")
    assert lst["name"] == "Tahoe trip"
    url = f"/v1/lists/{lst['id']}"
    joined = await c.post(f"/v1/lists/invites/{await _token(c, me, lst['id'])}", headers=her)
    my_id, her_id = (m["id"] for m in joined.json()["members"])
    assert (await c.delete(url, headers=her)).status_code == 403
    assert (await c.delete(f"{url}/members/{my_id}", headers=her)).status_code == 403
    assert (await c.delete(f"{url}/members/{my_id}", headers=me)).status_code == 409
    assert (await c.delete(f"{url}/members/{her_id}", headers=me)).status_code == 204
    assert (await c.delete(url, headers=me)).status_code == 204
    assert (await c.get("/v1/lists", headers=me)).json() == []
    assert (await c.post("/v1/lists", json={"name": "  "}, headers=me)).status_code == 422
