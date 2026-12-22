"""Bookings are private to each account, and go on (and come off) that person's Google Calendar."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import httpx
import pytest

from tests.integration.helpers import FakeGoogle, connect_google, register

pytestmark = pytest.mark.db

ME, HER = "me@gmail.com", "her@gmail.com"
SOON = (date.today() + timedelta(days=3)).isoformat()
DINNER = {
    "name": "Penny Roma",
    "city": "San Francisco",
    "date": SOON,
    "time": "19:30",
    "party": 2,
    "resy_url": "https://resy.com/cities/san-francisco-ca/venues/penny-roma",
}


async def test_bookings_need_a_sign_in(app_client: httpx.AsyncClient) -> None:
    assert (await app_client.get("/v1/bookings")).status_code == 401
    assert (await app_client.post("/v1/bookings", json=DINNER)).status_code == 401


async def test_each_person_sees_only_their_own(app_client: httpx.AsyncClient) -> None:
    me = await register(app_client, "matthew@example.com")
    her = await register(app_client, "partner@example.com")
    mine = (await app_client.post("/v1/bookings", json=DINNER, headers=me)).json()
    await app_client.post("/v1/bookings", json=DINNER | {"name": "Nari"}, headers=her)

    assert [b["name"] for b in (await app_client.get("/v1/bookings", headers=me)).json()] == [
        "Penny Roma"
    ]
    assert [b["name"] for b in (await app_client.get("/v1/bookings", headers=her)).json()] == [
        "Nari"
    ]

    # Her account can't remove, calendar, or claim my booking's id: to her it doesn't exist.
    assert (await app_client.delete(f"/v1/bookings/{mine['id']}", headers=her)).status_code == 404
    r = await app_client.post(f"/v1/bookings/{mine['id']}/calendar", headers=her)
    assert r.status_code == 404
    r = await app_client.post("/v1/bookings", json=DINNER | {"id": mine["id"]}, headers=her)
    assert r.status_code == 409
    assert len((await app_client.get("/v1/bookings", headers=me)).json()) == 1


async def test_without_google_a_booking_is_just_saved(app_client: httpx.AsyncClient) -> None:
    me = await register(app_client, "a@example.com")
    b = (await app_client.post("/v1/bookings", json=DINNER, headers=me)).json()
    assert b["time"] == "19:30" and b["google_event_id"] is None and b["calendar_error"] is None
    r = await app_client.post(f"/v1/bookings/{b['id']}/calendar", headers=me)
    assert r.status_code == 409  # connect first


async def test_moving_browser_bookings_over_twice_keeps_one(app_client: httpx.AsyncClient) -> None:
    me = await register(app_client, "a@example.com")
    local_id = str(uuid.uuid4())
    first = await app_client.post("/v1/bookings", json=DINNER | {"id": local_id}, headers=me)
    again = await app_client.post("/v1/bookings", json=DINNER | {"id": local_id}, headers=me)
    assert first.json()["id"] == again.json()["id"] == local_id
    assert len((await app_client.get("/v1/bookings", headers=me)).json()) == 1


async def test_past_bookings_are_hidden_unless_asked(app_client: httpx.AsyncClient) -> None:
    me = await register(app_client, "a@example.com")
    past = (date.today() - timedelta(days=10)).isoformat()
    await app_client.post("/v1/bookings", json=DINNER | {"date": past}, headers=me)
    assert (await app_client.get("/v1/bookings", headers=me)).json() == []
    everything = (
        await app_client.get("/v1/bookings", params={"upcoming": False}, headers=me)
    ).json()
    assert len(everything) == 1


@pytest.mark.usefixtures("google_settings")
async def test_booking_goes_on_my_calendar_only_and_comes_off_when_removed(
    app_client: httpx.AsyncClient, fake: FakeGoogle
) -> None:
    me = await register(app_client, "matthew@example.com")
    her = await register(app_client, "partner@example.com")
    await connect_google(app_client, me, ME)
    await connect_google(app_client, her, HER)

    b = (await app_client.post("/v1/bookings", json=DINNER, headers=me)).json()
    assert b["google_event_id"] and b["google_link"].startswith("https://calendar.google.com/")
    event = fake.events_of(ME)[b["google_event_id"]]
    assert event["summary"] == "Dinner at Penny Roma (2)"
    assert event["start"]["dateTime"].startswith(f"{SOON}T19:30:00")
    assert event["extendedProperties"]["private"]["tablefortwo_id"] == b["id"]
    assert not fake.events_of(HER)

    r = await app_client.delete(f"/v1/bookings/{b['id']}", headers=me)
    assert r.json() == {"status": "deleted", "calendar_error": None}
    assert not fake.events_of(ME)


@pytest.mark.usefixtures("google_settings")
async def test_booking_saved_before_connecting_can_be_added_later(
    app_client: httpx.AsyncClient, fake: FakeGoogle
) -> None:
    me = await register(app_client, "a@example.com")
    b = (await app_client.post("/v1/bookings", json=DINNER, headers=me)).json()
    await connect_google(app_client, me, ME)
    added = (await app_client.post(f"/v1/bookings/{b['id']}/calendar", headers=me)).json()
    assert added["google_event_id"] in fake.events_of(ME)
    again = (await app_client.post(f"/v1/bookings/{b['id']}/calendar", headers=me)).json()
    assert again["google_event_id"] == added["google_event_id"] and len(fake.events_of(ME)) == 1


@pytest.mark.usefixtures("google_settings")
async def test_calendar_trouble_never_loses_the_booking(
    app_client: httpx.AsyncClient, fake: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    me = await register(app_client, "a@example.com")
    await connect_google(app_client, me, ME)
    fake.tokens.clear()  # Google now rejects the app's access token
    monkeypatch.setattr(fake, "refresh_fails", True)
    r = await app_client.post("/v1/bookings", json=DINNER, headers=me)
    assert r.status_code == 201
    assert r.json()["google_event_id"] is None and r.json()["calendar_error"]
    assert len((await app_client.get("/v1/bookings", headers=me)).json()) == 1


@pytest.mark.usefixtures("google_settings")
async def test_changing_a_booking_moves_its_calendar_event(
    app_client: httpx.AsyncClient, fake: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    me = await register(app_client, "a@example.com")
    her = await register(app_client, "b@example.com")
    await connect_google(app_client, me, ME)
    b = (await app_client.post("/v1/bookings", json=DINNER, headers=me)).json()
    url, eid = f"/v1/bookings/{b['id']}", b["google_event_id"]
    change = {"date": SOON, "time": "18:00", "party": 4}

    assert (await app_client.patch(url, json=change)).status_code == 401
    assert (await app_client.patch(url, json=change, headers=her)).status_code == 404
    bad = await app_client.patch(url, json=change | {"party": 0}, headers=me)
    assert bad.status_code == 422

    r = (await app_client.patch(url, json=change, headers=me)).json()
    assert (r["time"], r["party"], r["google_event_id"]) == ("18:00", 4, eid)
    assert r["calendar_error"] is None
    event = fake.events_of(ME)[eid]  # the same event, moved
    assert event["summary"] == "Dinner at Penny Roma (4)"
    assert event["start"]["dateTime"].startswith(f"{SOON}T18:00:00")
    assert event["end"]["dateTime"].startswith(f"{SOON}T20:00:00")
    assert len(fake.events_of(ME)) == 1

    # Deleted in Google Calendar itself: our record still changes, and it can be added again.
    fake.events_of(ME).clear()
    r = (await app_client.patch(url, json=change | {"party": 3}, headers=me)).json()
    assert r["party"] == 3 and r["google_event_id"] is None and r["calendar_error"]
    again = (await app_client.post(f"{url}/calendar", headers=me)).json()
    assert again["google_event_id"] in fake.events_of(ME)

    # Google refusing us never loses the change.
    fake.tokens.clear()
    monkeypatch.setattr(fake, "refresh_fails", True)
    r = (await app_client.patch(url, json=change | {"time": "20:00"}, headers=me)).json()
    assert r["time"] == "20:00" and "not on Google Calendar" in r["calendar_error"]
    assert (await app_client.get("/v1/bookings", headers=me)).json()[0]["time"] == "20:00"
