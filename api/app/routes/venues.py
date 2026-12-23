from __future__ import annotations

import math
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, time
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import Float, and_, cast, exists, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import AdminUser
from app.domain.city_centroids import centroid_for
from app.domain.city_centroids import known_cities as known_bay_cities
from app.domain.fields import Provider
from app.domain.hours import open_on
from app.domain.regions import REGIONS
from app.domain.release import booking_window, opens_at
from app.domain.urls import deep_link
from app.infra.models import Claim, CreditReport, Discrepancy, ResolvedField, Source, Venue
from app.routes.deps import Session

router = APIRouter(tags=["venues"])


class ResolvedOut(BaseModel):
    value: dict[str, Any]
    status: str
    claim_id: int
    resolved_at: datetime


class BookingWindowOut(BaseModel):
    """What can be booked right now, computed from the resolved release rule in the venue's tz."""

    bookable_through: date
    next_release_at: datetime | None
    next_release_through: date | None
    time_known: bool
    rule_status: str  # status of the release_rule it was computed from (verified, conflict, ...)


class ForDateOut(BaseModel):
    """Can the diner's chosen date be booked yet? From the release rule, in the venue's tz."""

    date: date
    opens_at: datetime | None  # None when the rule (or its time) is unknown
    bookable_now: bool | None  # None when we can't tell
    book_url: str | None  # Resy page pre-filled with date and party size
    open_state: Literal["open", "closed", "unknown"] = "unknown"  # open that day at all?
    open_at_time: bool | None = None  # open at the requested time
    hours: str | None = None  # that day's hours, e.g. "5:30 PM–9 PM"
    hours_note: str | None = None  # one line for the diner: "Closed Mondays", "Christmas Day: …"
    holiday: str | None = None  # restaurants often close or change hours that day
    closed_that_date: bool = False  # announced by the restaurant for this very date


class VenueOut(BaseModel):
    id: uuid.UUID
    name: str
    city: str
    country: str | None
    time_zone: str | None
    website: str | None
    lat: float | None
    lng: float | None
    geocode_source: str | None
    fields: dict[str, ResolvedOut]
    open_discrepancies: int
    link_reported: bool = False  # someone flagged the booking link and nobody has checked it yet
    credit_checked_at: datetime | None = None  # when an admin last saw the Resy Credit badge or not
    credit_waiting: bool = False  # someone reported on the Resy Credit; an admin hasn't checked
    booking_window: BookingWindowOut | None = None
    distance_miles: float | None = None  # from the `near` city's centre, when one was given
    for_date: ForDateOut | None = None  # when a dining `date` was given


class VenuePage(BaseModel):
    items: list[VenueOut]
    total: int
    limit: int
    offset: int


async def _fields_for(
    session: AsyncSession, venue_ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[str, ResolvedOut]]:
    out: dict[uuid.UUID, dict[str, ResolvedOut]] = {vid: {} for vid in venue_ids}
    if not venue_ids:
        return out
    rows = (
        await session.execute(select(ResolvedField).where(ResolvedField.venue_id.in_(venue_ids)))
    ).scalars()
    for r in rows:
        out[r.venue_id][r.field] = ResolvedOut(
            value=r.value, status=r.status, claim_id=r.claim_id, resolved_at=r.resolved_at
        )
    return out


async def _open_counts(session: AsyncSession, venue_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not venue_ids:
        return {}
    rows = await session.execute(
        select(Discrepancy.venue_id, func.count())
        .where(Discrepancy.venue_id.in_(venue_ids), Discrepancy.status == "open")
        .group_by(Discrepancy.venue_id)
    )
    return {vid: int(n) for vid, n in rows.all()}


async def _reported(session: AsyncSession, venue_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    rows = await session.execute(
        select(Discrepancy.venue_id).where(
            Discrepancy.venue_id.in_(venue_ids),
            Discrepancy.kind == "broken_link",
            Discrepancy.status == "open",
        )
    )
    return set(rows.scalars())


async def _credit_checked(
    session: AsyncSession, venue_ids: list[uuid.UUID]
) -> dict[uuid.UUID, datetime]:
    rows = await session.execute(
        select(ResolvedField.venue_id, Claim.observed_at)
        .join(Claim, Claim.id == ResolvedField.claim_id)
        .where(ResolvedField.venue_id.in_(venue_ids), ResolvedField.field == "resy_credit")
    )
    return {venue_id: at for venue_id, at in rows.all()}


async def _credit_waiting(session: AsyncSession, venue_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    rows = await session.execute(
        select(CreditReport.venue_id).where(
            CreditReport.venue_id.in_(venue_ids), CreditReport.status == "open"
        )
    )
    return set(rows.scalars())


def _has_field(field: str, *conds: Any) -> Any:
    return exists().where(
        and_(ResolvedField.venue_id == Venue.id, ResolvedField.field == field, *conds)
    )


@router.get("/venues", response_model=VenuePage)
async def search_venues(
    session: Session,
    q: Annotated[str | None, Query(description="fuzzy name search")] = None,
    city: str | None = None,
    region: Annotated[str | None, Query(description="region key, e.g. california")] = None,
    provider: str | None = None,
    resy_credit: Literal["eligible", "not_eligible", "unknown"] | None = None,
    status: Annotated[
        str | None, Query(description="release_rule status, e.g. verified, unverifiable")
    ] = None,
    has_discrepancies: bool | None = None,
    link_reported: Annotated[
        bool | None, Query(description="someone flagged the booking link, not checked yet")
    ] = None,
    bbox: Annotated[str | None, Query(description="minLng,minLat,maxLng,maxLat")] = None,
    cuisine: Annotated[str | None, Query(description="cuisine group, e.g. Japanese")] = None,
    near: Annotated[str | None, Query(description="city to measure distance from")] = None,
    at: Annotated[
        str | None, Query(description="lat,lng to measure distance from (the diner's location)")
    ] = None,
    party: Annotated[
        int | None, Query(ge=1, le=40, description="party size the venue is known to seat")
    ] = None,
    walk_ins: Annotated[bool | None, Query(description="venue is known to take walk-ins")] = None,
    date_: Annotated[date | None, Query(alias="date", description="dining date")] = None,
    seats: Annotated[int, Query(ge=1, le=40, description="party size for booking links")] = 2,
    time_: Annotated[time | None, Query(alias="time", description="dining time, HH:MM")] = None,
    miles: Annotated[
        float, Query(ge=0, le=100, description="radius around `near`; 0 = inside that city only")
    ] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> VenuePage:
    conds: list[Any] = []
    order: list[Any] = []
    if q:
        sim = func.similarity(Venue.name, q)
        conds.append(or_(Venue.name.ilike(f"%{q}%"), cast(sim, Float) > 0.25))
        order.append(sim.desc())
    if city:
        conds.append(Venue.city.ilike(city))
    if region:
        if region not in REGIONS:
            raise HTTPException(422, f"unknown region; use one of {[*REGIONS]}")
        r = REGIONS[region]
        min_lng, min_lat, max_lng, max_lat = r.bbox
        if r.only is not None:
            # City labels are re-derived from coordinates on import, so the city list is exact.
            conds.append(func.lower(Venue.city).in_([c.lower() for c in r.cities()]))
        else:
            # Venues with real coordinates are placed by them; the rest by the city table.
            conds.append(
                or_(
                    and_(
                        Venue.geocode_source.in_(("osm", "overture", "census")),
                        Venue.lat.between(min_lat, max_lat),
                        Venue.lng.between(min_lng, max_lng),
                    ),
                    func.lower(Venue.city).in_([c.lower() for c in r.cities()]),
                )
            )
    if provider:
        conds.append(
            _has_field("reservation_provider", ResolvedField.value["provider"].astext == provider)
        )
    if resy_credit:
        if resy_credit == "unknown":
            conds.append(
                ~_has_field("resy_credit", ResolvedField.value["status"].astext != "unknown")
            )
        else:
            conds.append(
                _has_field("resy_credit", ResolvedField.value["status"].astext == resy_credit)
            )
    if status:
        conds.append(_has_field("release_rule", ResolvedField.status == status))
    if has_discrepancies is not None:
        open_exists = exists().where(
            and_(Discrepancy.venue_id == Venue.id, Discrepancy.status == "open")
        )
        conds.append(open_exists if has_discrepancies else ~open_exists)
    if link_reported is not None:
        flagged = exists().where(
            and_(
                Discrepancy.venue_id == Venue.id,
                Discrepancy.kind == "broken_link",
                Discrepancy.status == "open",
            )
        )
        conds.append(flagged if link_reported else ~flagged)
    if bbox:
        try:
            min_lng, min_lat, max_lng, max_lat = (float(x) for x in bbox.split(","))
        except ValueError as exc:
            raise HTTPException(422, "bbox must be minLng,minLat,maxLng,maxLat") from exc
        conds += [Venue.lng.between(min_lng, max_lng), Venue.lat.between(min_lat, max_lat)]

    origin: tuple[float, float] | None = None
    if at:
        try:
            lat0, lng0 = (float(x) for x in at.split(","))
        except ValueError as exc:
            raise HTTPException(422, "at must be lat,lng") from exc
        origin = (lat0, lng0)
        dist = _miles_sql(*origin)
        conds.append(Venue.lat.is_not(None))
        if miles > 0:
            conds.append(dist <= miles)
        order.insert(0, dist)
    elif near:
        origin = centroid_for(near, TZ_BAY)
        if origin is None:
            raise HTTPException(422, f"unknown city {near!r}; see /v1/filters for the list")
        if miles == 0:
            conds.append(Venue.city.ilike(near))
        else:
            dist = _miles_sql(*origin)
            conds += [Venue.lat.is_not(None), dist <= miles]
            order.insert(0, dist)
    if party is not None:
        size = ResolvedField.value
        conds.append(
            _has_field(
                "party_size",
                and_(
                    cast(size["min"].astext, Float) <= party,
                    cast(size["max"].astext, Float) >= party,
                ),
            )
        )
    if walk_ins is not None:
        conds.append(
            _has_field(
                "walk_ins",
                ResolvedField.value["accepted"].astext == ("true" if walk_ins else "false"),
            )
        )
    if cuisine:
        conds.append(_has_field("cuisine", ResolvedField.value["groups"].contains([cuisine])))

    base = select(Venue).where(*conds)
    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    venues = (
        (
            await session.execute(
                base.order_by(*order, Venue.city, Venue.name).limit(limit).offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return VenuePage(
        items=await venues_out(session, venues, origin, date_, party or seats, time_),
        total=total,
        limit=limit,
        offset=offset,
    )


async def venues_out(
    session: AsyncSession,
    venues: Sequence[Venue],
    origin: tuple[float, float] | None,
    dining_date: date | None,
    seats: int,
    at: time | None,
) -> list[VenueOut]:
    """Venues as the UI's cards need them, worked out for one dining date, time and party."""
    ids = [v.id for v in venues]
    fields = await _fields_for(session, ids)
    counts = await _open_counts(session, ids)
    reported = await _reported(session, ids)
    checked = await _credit_checked(session, ids)
    waiting = await _credit_waiting(session, ids)
    out = [
        _venue_out(v, fields[v.id], counts.get(v.id, 0), origin, dining_date, seats, at)
        for v in venues
    ]
    for o in out:
        o.link_reported = o.id in reported
        o.credit_checked_at = checked.get(o.id)
        o.credit_waiting = o.id in waiting
    return out


TZ_BAY = "America/Los_Angeles"
EARTH_MILES = 3958.8


def _miles_sql(lat0: float, lng0: float) -> Any:
    """Great-circle distance in miles from (lat0, lng0) to the venue, as a SQL expression."""
    rad = math.pi / 180
    dlat = (Venue.lat - lat0) * rad / 2
    dlng = (Venue.lng - lng0) * rad / 2
    a = func.power(func.sin(dlat), 2) + math.cos(lat0 * rad) * func.cos(
        Venue.lat * rad
    ) * func.power(func.sin(dlng), 2)
    return 2 * EARTH_MILES * func.asin(func.sqrt(a))


def _miles(lat0: float, lng0: float, lat: float, lng: float) -> float:
    rad = math.pi / 180
    a = (
        math.sin((lat - lat0) * rad / 2) ** 2
        + math.cos(lat0 * rad) * math.cos(lat * rad) * math.sin((lng - lng0) * rad / 2) ** 2
    )
    return 2 * EARTH_MILES * math.asin(math.sqrt(a))


def _venue_out(
    v: Venue,
    fields: dict[str, ResolvedOut],
    open_count: int,
    origin: tuple[float, float] | None = None,
    dining_date: date | None = None,
    seats: int = 2,
    at: time | None = None,
) -> VenueOut:
    dist = (
        round(_miles(*origin, v.lat, v.lng), 1)
        if origin and v.lat is not None and v.lng is not None
        else None
    )
    return VenueOut(
        id=v.id,
        name=v.name,
        city=v.city,
        country=v.country,
        time_zone=v.time_zone,
        website=v.website,
        lat=v.lat,
        lng=v.lng,
        geocode_source=v.geocode_source,
        fields=fields,
        open_discrepancies=open_count,
        booking_window=_window(v, fields),
        distance_miles=dist,
        for_date=_for_date(v, fields, dining_date, seats, at) if dining_date else None,
    )


def _for_date(
    v: Venue,
    fields: dict[str, ResolvedOut],
    d: date,
    seats: int,
    dining_time: time | None = None,
) -> ForDateOut:
    url = fields.get("booking_url")
    book = None
    platform = fields.get("reservation_provider")
    left_resy = platform is not None and platform.value.get("provider") == "none"
    if url and url.value.get("provider") == "resy" and not left_resy:
        u = str(url.value["url"])
        # Only resy.com pages take date/seats; a widget on the venue's own site is linked as is.
        book = deep_link(u, Provider.RESY, d, seats, dining_time) if "://resy.com/" in u else u
    rule = fields.get("release_rule")
    # opens_at uses midnight when the release time is unknown: the date is open once its
    # release day has started, which is the earliest it could be.
    at = opens_at(rule.value, v.time_zone, d) if rule is not None and v.time_zone else None
    hours_field = fields.get("opening_hours")
    o = open_on(hours_field.value if hours_field else None, d, dining_time)
    return ForDateOut(
        date=d,
        opens_at=at,
        bookable_now=(at <= datetime.now(UTC)) if at else None,
        book_url=book,
        open_state=o.state,
        open_at_time=o.at_time,
        hours=o.hours,
        hours_note=o.reason
        if hours_field
        else (f"{o.holiday}: may be closed" if o.holiday else None),
        holiday=o.holiday,
        closed_that_date=o.closed_that_date,
    )


def _window(v: Venue, fields: dict[str, ResolvedOut]) -> BookingWindowOut | None:
    rule = fields.get("release_rule")
    if rule is None or not v.time_zone:
        return None
    w = booking_window(rule.value, v.time_zone, datetime.now(UTC))
    if w is None:
        return None
    return BookingWindowOut(
        bookable_through=w.bookable_through,
        next_release_at=w.next_release_at,
        next_release_through=w.next_release_through,
        time_known=w.time_known,
        rule_status=rule.status,
    )


class OpensAtOut(BaseModel):
    dining_date: date
    opens_at: datetime | None  # None when the rule is unknown
    bookable_now: bool
    rule_status: str | None


@router.get("/venues/{venue_id}/opens", response_model=OpensAtOut)
async def venue_opens(
    venue_id: uuid.UUID, session: Session, date_: Annotated[date, Query(alias="date")]
) -> OpensAtOut:
    """When do tables for one dining date open at this venue?"""
    venue = await session.get(Venue, venue_id)
    if venue is None:
        raise HTTPException(404, "venue not found")
    fields = (await _fields_for(session, [venue_id]))[venue_id]
    rule = fields.get("release_rule")
    if rule is None or not venue.time_zone:
        return OpensAtOut(dining_date=date_, opens_at=None, bookable_now=False, rule_status=None)
    at = opens_at(rule.value, venue.time_zone, date_)
    now = datetime.now(UTC)
    return OpensAtOut(
        dining_date=date_,
        opens_at=at,
        bookable_now=at is not None and at <= now,
        rule_status=rule.status,
    )


class VenueName(BaseModel):
    id: uuid.UUID
    name: str
    city: str


@router.get("/venue-names")
async def venue_names(session: Session) -> list[VenueName]:
    """Every Resy restaurant in the area, for the UI's type-ahead."""
    allowed = [c.lower() for c in REGIONS["sf_south_bay"].cities()]
    rows = await session.execute(
        select(Venue.id, Venue.name, Venue.city)
        .where(
            func.lower(Venue.city).in_(allowed),
            _has_field("reservation_provider", ResolvedField.value["provider"].astext == "resy"),
        )
        .order_by(Venue.name)
    )
    return [VenueName(id=i, name=n, city=c) for i, n, c in rows.all()]


@router.get("/venues/{venue_id}", response_model=VenueOut)
async def get_venue(
    venue_id: uuid.UUID,
    session: Session,
    date_: Annotated[date | None, Query(alias="date", description="dining date")] = None,
    time_: Annotated[time | None, Query(alias="time", description="dining time, HH:MM")] = None,
    seats: Annotated[int, Query(ge=1, le=40)] = 2,
) -> VenueOut:
    venue = await session.get(Venue, venue_id)
    if venue is None:
        raise HTTPException(404, "venue not found")
    return (await venues_out(session, [venue], None, date_, seats, time_))[0]


class ClaimOut(BaseModel):
    id: int
    field: str
    value: dict[str, Any]
    method: str
    confidence: float
    observed_at: datetime
    actor: str
    evidence: str | None
    meta: dict[str, Any]
    superseded_by: int | None
    source_kind: str
    source_url: str
    source_license: str | None


@router.get("/venues/{venue_id}/claims", response_model=list[ClaimOut])
async def venue_claims(venue_id: uuid.UUID, session: Session, _: AdminUser) -> list[ClaimOut]:
    """Full provenance trail: every observation of every field, newest first. Admins only:
    it's how the data is checked, not something someone picking dinner needs."""
    rows = (
        await session.execute(
            select(Claim, Source)
            .join(Source, Source.id == Claim.source_id)
            .where(Claim.venue_id == venue_id)
            .order_by(Claim.field, Claim.observed_at.desc())
        )
    ).all()
    return [
        ClaimOut(
            id=c.id,
            field=c.field,
            value=c.value,
            method=c.method,
            confidence=c.confidence,
            observed_at=c.observed_at,
            actor=c.actor,
            evidence=c.evidence,
            meta=c.meta,
            superseded_by=c.superseded_by,
            source_kind=s.kind,
            source_url=s.url,
            source_license=s.license,
        )
        for c, s in rows
    ]


class FilterOption(BaseModel):
    value: str
    count: int


class FiltersOut(BaseModel):
    cities: list[str]  # cities in the active region, A to Z
    cuisines: list[FilterOption]


@router.get("/filters", response_model=FiltersOut)
async def filters(session: Session) -> FiltersOut:
    """Values for the UI's city and cuisine pickers."""
    allowed = set(REGIONS["sf_south_bay"].cities())
    cities = sorted(name for name, *_ in known_bay_cities() if name in allowed)
    groups = func.jsonb_array_elements_text(ResolvedField.value["groups"]).table_valued("value")
    rows = await session.execute(
        select(groups.c.value, func.count())
        .select_from(ResolvedField)
        .join(groups, true())
        .where(ResolvedField.field == "cuisine")
        .group_by(groups.c.value)
        .order_by(func.count().desc(), groups.c.value)
    )
    return FiltersOut(
        cities=cities, cuisines=[FilterOption(value=v, count=n) for v, n in rows.all()]
    )
