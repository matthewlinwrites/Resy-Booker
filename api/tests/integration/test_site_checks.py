"""Facts read off restaurants' own sites -> claims -> resolved fields -> what the diner sees.

Covers scripts.record_site_checks.record and the per-date answer in GET /v1/venues: the dated
Resy link (date, party size, time) and whether the place is open at the diner's time.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.fields import FieldName, Method
from app.infra.models import Claim, ResolvedField, Venue
from app.ingest.claims import add_claim, upsert_source
from app.ingest.matching import normalize_name
from app.ingest.reconcile_job import reconcile_venue
from app.main import create_app
from scripts.record_site_checks import record

pytestmark = pytest.mark.db

Maker = async_sessionmaker[AsyncSession]
TZ = "America/Los_Angeles"
DANKO_URL = "https://resy.com/cities/san-francisco-ca/venues/gary-danko-test"


def _doc(*venues: dict[str, Any]) -> dict[str, Any]:
    return {"checked_on": "2026-12-22", "method": "llm", "how": "test", "venues": list(venues)}


HOURS = {
    "name": "Gary Danko",
    "url": "http://www.garydanko.com/",
    "facts": [
        {
            "field": "opening_hours",
            "value": {"osm": "Th-Mo 17:00-22:00; Tu-We off"},
            "evidence": "Table reservations are available between 5:00 p.m. and 10:00 p.m, "
            "Thursday - Monday. We are closed Tuesdays and Wednesdays.",
        },
        {
            "field": "release_rule",
            "value": {"type": "rolling", "days_ahead": 30, "time_local": None},
            "evidence": "Reservations are released 30 calendar days in advance",
        },
    ],
}


async def _venue(s: AsyncSession, name: str, city: str = "San Francisco") -> uuid.UUID:
    v = Venue(
        id=uuid.uuid4(),
        name=name,
        name_key=normalize_name(name),
        city=city,
        country="US",
        time_zone=TZ,
        lat=37.8,
        lng=-122.42,
        geocode_source="osm",
    )
    s.add(v)
    await s.flush()
    return v.id


async def _resolved(maker: Maker, vid: uuid.UUID) -> dict[str, ResolvedField]:
    async with maker() as s:
        rows = (
            await s.execute(select(ResolvedField).where(ResolvedField.venue_id == vid))
        ).scalars()
        return {r.field: r for r in rows}


async def test_facts_become_resolved_fields(sessionmaker: Maker) -> None:
    async with sessionmaker() as s, s.begin():
        vid = await _venue(s, "Gary Danko")
        report = await record(s, _doc(HOURS), "test.json")
    assert report["Gary Danko"]["claims"] == 2  # type: ignore[index]

    fields = await _resolved(sessionmaker, vid)
    assert fields["opening_hours"].value["osm"] == "Th-Mo 17:00-22:00; Tu-We off"
    assert fields["release_rule"].value["days_ahead"] == 30
    async with sessionmaker() as s:
        methods = (
            await s.execute(select(Claim.method, Claim.evidence).where(Claim.venue_id == vid))
        ).all()
    assert {m for m, _ in methods} == {"llm"}
    assert all(e for _, e in methods), "the quote is kept as evidence"


async def test_recording_the_same_file_twice_adds_nothing(sessionmaker: Maker) -> None:
    async with sessionmaker() as s, s.begin():
        await _venue(s, "Gary Danko")
        await record(s, _doc(HOURS), "test.json")
    async with sessionmaker() as s, s.begin():
        again = await record(s, _doc(HOURS), "test.json")
    assert again["Gary Danko"]["claims"] == 0  # type: ignore[index]
    async with sessionmaker() as s:
        assert (await s.execute(select(func.count()).select_from(Claim))).scalar_one() == 2


async def test_unknown_and_ambiguous_names_are_reported_not_guessed(sessionmaker: Maker) -> None:
    fact = {
        "field": "cuisine",
        "value": {"groups": ["American"], "tags": ["american"]},
        "evidence": "x",
    }
    async with sessionmaker() as s, s.begin():
        sf = await _venue(s, "Causwells", "San Francisco")
        mp = await _venue(s, "Causwells", "Menlo Park")
        report = await record(
            s,
            _doc(
                {"name": "Nowhere Bistro", "url": "https://example.com", "facts": [fact]},
                {"name": "Causwells", "url": "https://causwells.com", "facts": [fact]},
            ),
            "test.json",
        )
    assert report["Nowhere Bistro"] == "venue not found"
    assert str(report["Causwells"]).startswith("ambiguous")
    assert not await _resolved(sessionmaker, sf) and not await _resolved(sessionmaker, mp)

    # Naming the city picks the right one.
    async with sessionmaker() as s, s.begin():
        await record(
            s,
            _doc(
                {
                    "name": "Causwells",
                    "city": "Menlo Park",
                    "url": "https://causwells.com",
                    "facts": [fact],
                }
            ),
            "test.json",
        )
    assert "cuisine" in await _resolved(sessionmaker, mp)
    assert not await _resolved(sessionmaker, sf)


@pytest.fixture
async def client(sessionmaker: Maker) -> httpx.AsyncClient:
    async with sessionmaker() as s, s.begin():
        vid = await _venue(s, "Gary Danko")
        src, _ = await upsert_source(
            s, kind="venue_site", url="http://www.garydanko.com/", content_sha256="test"
        )
        await add_claim(
            s,
            venue_id=vid,
            field=FieldName.BOOKING_URL,
            value={"url": DANKO_URL, "provider": "resy"},
            source_id=src,
            method=Method.REGEX,
            observed_at=datetime(2026, 12, 22, tzinfo=UTC),
            evidence="link on the restaurant's own site",
        )
        await reconcile_venue(s, vid)
        await record(s, _doc(HOURS), "test.json")
    app = create_app()
    app.state.sessionmaker = sessionmaker
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def _for_date(client: httpx.AsyncClient, day: str, at: str) -> dict[str, Any]:
    params = {"q": "gary danko", "date": day, "time": at, "seats": 4}
    page = (await client.get("/v1/venues", params=params)).json()
    assert page["total"] == 1
    return page["items"][0]["for_date"]


async def test_dated_resy_link_carries_date_party_and_time(client: httpx.AsyncClient) -> None:
    f = await _for_date(client, "2027-01-08", "19:30")
    assert f["book_url"] == f"{DANKO_URL}?date=2027-01-08&seats=4&time=1930"


async def test_open_state_follows_the_recorded_hours(client: httpx.AsyncClient) -> None:
    tuesday = await _for_date(client, "2027-01-05", "19:00")
    assert tuesday["open_state"] == "closed" and tuesday["open_at_time"] is False

    friday_dinner = await _for_date(client, "2027-01-08", "19:00")
    assert friday_dinner["open_state"] == "open" and friday_dinner["open_at_time"] is True

    friday_late = await _for_date(client, "2027-01-08", "22:30")
    assert friday_late["open_state"] == "open" and friday_late["open_at_time"] is False
