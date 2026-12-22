"""Want to try / Been: private to each person, and a restaurant is on one list at a time."""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infra.models import Venue
from tests.integration.helpers import register

pytestmark = pytest.mark.db
Auth = dict[str, str]


async def _lists(c: httpx.AsyncClient, who: Auth) -> list[tuple[str, str]]:
    r = await c.get("/v1/my-places", params={"date": "2027-01-08", "time": "19:00"}, headers=who)
    assert r.status_code == 200, r.text
    assert all(p["venue"]["for_date"]["date"] == "2027-01-08" for p in r.json())
    return [(p["list"], p["venue"]["name"]) for p in r.json()]


async def test_two_private_lists(
    app_client: httpx.AsyncClient, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    c = app_client
    ids = {}
    async with sessionmaker() as s, s.begin():
        for name in ("Adachi", "Hono"):
            v = Venue(name=name, name_key=name.lower(), city="Campbell")
            s.add(v)
            await s.flush()
            ids[name] = v.id
    me = await register(c, "me@example.com")
    claire = await register(c, "claire@example.com")

    async def put(who: Auth, vid: uuid.UUID, name: str) -> int:
        r = await c.put(f"/v1/my-places/{vid}", json={"list": name}, headers=who)
        return r.status_code

    assert await put({}, ids["Hono"], "want") == 401
    assert (await c.get("/v1/my-places")).status_code == 401
    assert await _lists(c, me) == []
    assert await put(me, ids["Adachi"], "want") == 204
    assert await put(me, ids["Hono"], "want") == 204
    assert await _lists(c, me) == [("want", "Hono"), ("want", "Adachi")]

    assert await put(me, ids["Adachi"], "been") == 204  # went there: moves, isn't copied
    assert await _lists(c, me) == [("been", "Adachi"), ("want", "Hono")]
    assert await put(me, ids["Hono"], "favourites") == 422
    assert await put(me, uuid.uuid4(), "want") == 404

    # Someone else's lists are their own.
    assert await _lists(c, claire) == []
    assert await put(claire, ids["Adachi"], "want") == 204
    url = f"/v1/my-places/{ids['Adachi']}"
    for _ in range(2):  # removing twice is fine
        assert (await c.delete(url, headers=claire)).status_code == 204
    assert await _lists(c, claire) == []
    assert await _lists(c, me) == [("been", "Adachi"), ("want", "Hono")]
