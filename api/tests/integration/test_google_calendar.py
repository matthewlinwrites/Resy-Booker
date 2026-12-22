"""Each account connects its own Google Calendar: connect, opening reminders, list, refresh,
delete, disconnect. And one person's calendar is never reachable from another's account.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infra import google_calendar as gc
from app.infra.models import GoogleToken
from app.settings import settings
from tests.integration.helpers import FakeGoogle, connect_google, register

pytestmark = pytest.mark.db

Maker = async_sessionmaker[AsyncSession]
ME, HER = "me@gmail.com", "her@gmail.com"
OPENING = {
    "key": "lyc:2027-01-22",
    "name": "Liholiho Yacht Club",
    "date": "2027-01-22",
    "opens_at": "2026-12-23T22:00:00-08:00",
}
WEEK = {"start": "2027-01-03T00:00:00-08:00", "end": "2027-01-10T00:00:00-08:00"}


async def test_not_configured_says_so(
    app_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "google_client_id", "")  # whatever api/.env says
    auth = await register(app_client, "a@example.com")
    status = (await app_client.get("/v1/google/status", headers=auth)).json()
    assert status == {"configured": False, "connected": False, "email": None}
    assert (await app_client.get("/v1/google/auth-url", headers=auth)).status_code == 503


@pytest.mark.usefixtures("google_settings")
async def test_everything_needs_a_sign_in(app_client: httpx.AsyncClient) -> None:
    for method, path in [
        ("GET", "/v1/google/status"),
        ("GET", "/v1/google/auth-url"),
        ("POST", "/v1/google/disconnect"),
        ("POST", "/v1/calendar/openings"),
        ("GET", "/v1/calendar/events"),
        ("DELETE", "/v1/calendar/events/abcdef"),
    ]:
        assert (await app_client.request(method, path)).status_code == 401, path


@pytest.mark.usefixtures("google_settings")
async def test_callback_rejects_a_forged_state(
    app_client: httpx.AsyncClient, fake: FakeGoogle
) -> None:
    r = await app_client.get("/v1/google/callback", params={"state": "1.x.1.y", "code": ME})
    assert r.status_code == 400 and not fake.requests


@pytest.mark.usefixtures("google_settings")
async def test_cancel_on_googles_screen_goes_back_without_connecting(
    app_client: httpx.AsyncClient,
) -> None:
    auth = await register(app_client, "a@example.com")
    url = (await app_client.get("/v1/google/auth-url", headers=auth)).json()["auth_url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    r = await app_client.get(
        "/v1/google/callback", params={"state": state, "error": "access_denied"}
    )
    assert r.headers["location"].endswith("/?google=cancelled")
    assert (await app_client.get("/v1/google/status", headers=auth)).json()["connected"] is False


@pytest.mark.usefixtures("google_settings")
async def test_each_account_connects_its_own_calendar(
    app_client: httpx.AsyncClient, sessionmaker: Maker
) -> None:
    me = await register(app_client, "matthew@example.com")
    her = await register(app_client, "partner@example.com")
    await connect_google(app_client, me, ME)
    assert (await app_client.get("/v1/google/status", headers=me)).json()["email"] == ME
    assert (await app_client.get("/v1/google/status", headers=her)).json()["connected"] is False

    await connect_google(app_client, her, HER)
    assert (await app_client.get("/v1/google/status", headers=her)).json()["email"] == HER
    assert (await app_client.get("/v1/google/status", headers=me)).json()[
        "email"
    ] == ME  # untouched

    async with sessionmaker() as s:
        rows = (await s.execute(select(GoogleToken))).scalars().all()
    assert len(rows) == 2
    for row in rows:
        assert "rt-" not in row.refresh_token and "at-" not in row.access_token  # encrypted
    assert {gc.decrypt(r.refresh_token) for r in rows} == {f"rt-{ME}", f"rt-{HER}"}


@pytest.mark.usefixtures("google_settings")
async def test_calendars_stay_private(app_client: httpx.AsyncClient, fake: FakeGoogle) -> None:
    me = await register(app_client, "matthew@example.com")
    her = await register(app_client, "partner@example.com")
    await connect_google(app_client, me, ME)
    await connect_google(app_client, her, HER)
    fake.extra[HER] = [
        {
            "id": "herdentist",
            "summary": "Dentist",
            "start": {"dateTime": "2027-01-05T09:00:00-08:00"},
            "end": {"dateTime": "2027-01-05T10:00:00-08:00"},
        }
    ]

    r = await app_client.post("/v1/calendar/openings", json=OPENING, headers=me)
    assert r.status_code == 200
    assert len(fake.events_of(ME)) == 1 and not fake.events_of(HER)

    mine = (await app_client.get("/v1/calendar/events", params=WEEK, headers=me)).json()
    hers = (await app_client.get("/v1/calendar/events", params=WEEK, headers=her)).json()
    assert {i["id"] for i in hers} == {"herdentist"}
    assert "herdentist" not in {i["id"] for i in mine}

    # She can't delete my event by guessing its id: it isn't on her calendar.
    eid = next(iter(fake.events_of(ME)))
    await app_client.delete(f"/v1/calendar/events/{eid}", headers=her)
    assert eid in fake.events_of(ME)


@pytest.mark.usefixtures("google_settings")
async def test_opening_reminder_is_added_once_and_needs_a_zoned_time(
    app_client: httpx.AsyncClient, fake: FakeGoogle
) -> None:
    me = await register(app_client, "a@example.com")
    await connect_google(app_client, me, ME)
    first = (await app_client.post("/v1/calendar/openings", json=OPENING, headers=me)).json()
    again = (await app_client.post("/v1/calendar/openings", json=OPENING, headers=me)).json()
    assert first["created"] is True and again == first | {"created": False}
    assert next(iter(fake.events_of(ME).values()))["start"]["dateTime"] == OPENING["opens_at"]
    naive = OPENING | {"key": "other", "opens_at": "2026-12-23T22:00:00"}
    assert (
        await app_client.post("/v1/calendar/openings", json=naive, headers=me)
    ).status_code == 422


@pytest.mark.usefixtures("google_settings")
async def test_lists_the_week(app_client: httpx.AsyncClient, fake: FakeGoogle) -> None:
    me = await register(app_client, "a@example.com")
    await connect_google(app_client, me, ME)
    fake.extra[ME] = [
        {
            "id": "declined",
            "summary": "Party",
            "start": {"dateTime": "2027-01-08T19:00:00-08:00"},
            "end": {"dateTime": "2027-01-08T21:00:00-08:00"},
            "attendees": [
                {"email": "host@example.com", "responseStatus": "accepted"},
                {"email": ME, "self": True, "responseStatus": "declined"},
            ],
        },
        {
            "id": "standup",
            "summary": "Standup",
            "start": {"dateTime": "2027-01-08T09:00:00-08:00"},
            "end": {"dateTime": "2027-01-08T09:15:00-08:00"},
        },
        {
            "id": "trip",
            "summary": "Tahoe",
            "start": {"date": "2027-01-09"},
            "end": {"date": "2027-01-11"},
        },
        {"id": "gone", "status": "cancelled"},
        {
            "id": "hold",
            "start": {"dateTime": "2027-01-08T12:00:00-08:00"},
            "end": {"dateTime": "2027-01-08T13:00:00-08:00"},
            "transparency": "transparent",
        },
    ]
    await app_client.post("/v1/calendar/openings", json=OPENING, headers=me)
    r = await app_client.get("/v1/calendar/events", params=WEEK, headers=me)
    assert r.status_code == 200, r.text
    items = {i["id"]: i for i in r.json()}
    assert set(items) - {"standup", "trip", "hold", "declined"} == {next(iter(fake.events_of(ME)))}
    assert "gone" not in items
    assert items["trip"]["all_day"] is True and items["trip"]["end"] == "2027-01-11"
    assert items["hold"]["summary"] == "(busy)" and items["hold"]["busy"] is False
    assert items["declined"]["busy"] is False and items["standup"]["busy"] is True
    assert items["standup"]["kind"] is None
    assert [i["kind"] for i in r.json() if i["kind"]] == ["opening"]


@pytest.mark.usefixtures("google_settings")
async def test_list_range_is_checked(app_client: httpx.AsyncClient) -> None:
    me = await register(app_client, "a@example.com")
    await connect_google(app_client, me, ME)
    for params in [
        {"start": "2027-01-03T00:00:00", "end": "2027-01-10T00:00:00"},  # no offset
        {"start": "2027-01-10T00:00:00Z", "end": "2027-01-03T00:00:00Z"},  # backwards
        {"start": "2027-01-01T00:00:00Z", "end": "2027-04-01T00:00:00Z"},  # 90 days
    ]:
        r = await app_client.get("/v1/calendar/events", params=params, headers=me)
        assert r.status_code == 422


@pytest.mark.usefixtures("google_settings")
async def test_expired_token_is_refreshed_then_lapsed_access_is_reported(
    app_client: httpx.AsyncClient, fake: FakeGoogle, sessionmaker: Maker
) -> None:
    me = await register(app_client, "a@example.com")
    await connect_google(app_client, me, ME)

    async def expire() -> None:
        async with sessionmaker() as s, s.begin():
            row = (await s.execute(select(GoogleToken))).scalar_one()
            row.token_expiry = datetime.now(UTC) - timedelta(minutes=1)

    await expire()
    r = await app_client.post("/v1/calendar/openings", json=OPENING, headers=me)
    assert r.status_code == 200
    assert fake.issued == 2  # code exchange, then one refresh
    async with sessionmaker() as s:
        row = (await s.execute(select(GoogleToken))).scalar_one()
    assert gc.decrypt(row.access_token) == "at-2" and row.token_expiry > datetime.now(UTC)

    await expire()
    fake.refresh_fails = True
    r = await app_client.post("/v1/calendar/openings", json=OPENING | {"key": "k2"}, headers=me)
    assert r.status_code == 409 and "reconnect" in r.json()["detail"]


@pytest.mark.usefixtures("google_settings")
async def test_delete_then_disconnect(app_client: httpx.AsyncClient, fake: FakeGoogle) -> None:
    me = await register(app_client, "a@example.com")
    her = await register(app_client, "b@example.com")
    await connect_google(app_client, me, ME)
    await connect_google(app_client, her, HER)
    eid = (await app_client.post("/v1/calendar/openings", json=OPENING, headers=me)).json()["id"]
    assert (await app_client.delete(f"/v1/calendar/events/{eid}", headers=me)).status_code == 200
    assert not fake.events_of(ME)
    # Already deleted in Google Calendar itself: still fine.
    assert (await app_client.delete(f"/v1/calendar/events/{eid}", headers=me)).status_code == 200
    assert (await app_client.delete("/v1/calendar/events/bad..id", headers=me)).status_code == 422

    r = await app_client.post("/v1/google/disconnect", headers=me)
    assert r.json()["connected"] is False
    assert any(str(q.url).startswith(gc.REVOKE_URL) for q in fake.requests)
    r = await app_client.post("/v1/calendar/openings", json=OPENING, headers=me)
    assert r.status_code == 409 and "isn't connected" in r.json()["detail"]
    # Her connection is unaffected.
    assert (await app_client.get("/v1/google/status", headers=her)).json()["connected"] is True
