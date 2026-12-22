"""Review workflow: list discrepancies, record human claims, resolve discrepancies."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, date, datetime
from typing import Any, Literal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, HttpUrl, ValidationError
from sqlalchemy import func, select

from app.domain.city_centroids import known_cities, nearest_city
from app.domain.fields import ClaimRejected, FieldName, Method, Provider
from app.domain.urls import canonicalize_booking_url
from app.infra import queue
from app.infra.models import Discrepancy, Venue, VenueExternalId
from app.ingest.claims import add_claim, audit, upsert_source
from app.ingest.geocode import CensusGeocoder
from app.ingest.matching import normalize_name
from app.ingest.reconcile_job import reconcile_venue
from app.routes.deps import Reviewer, Session

router = APIRouter(tags=["verification"])


class DiscrepancyOut(BaseModel):
    id: int
    venue_id: uuid.UUID
    venue_name: str
    city: str
    field: str
    kind: str
    detail: str
    claim_ids: list[int]
    status: str
    created_at: datetime


class DiscrepancyPage(BaseModel):
    items: list[DiscrepancyOut]
    total: int


@router.get("/verification/discrepancies", response_model=DiscrepancyPage)
async def list_discrepancies(
    session: Session,
    status: str = "open",
    kind: str | None = None,
    field: str | None = None,
    city: str | None = None,
    venue_id: uuid.UUID | None = None,
    limit: int = 100,
    offset: int = 0,
) -> DiscrepancyPage:
    conds: list[Any] = [Discrepancy.status == status]
    if kind:
        conds.append(Discrepancy.kind == kind)
    if field:
        conds.append(Discrepancy.field == field)
    if city:
        conds.append(Venue.city.ilike(city))
    if venue_id:
        conds.append(Discrepancy.venue_id == venue_id)
    base = (
        select(Discrepancy, Venue.name, Venue.city)
        .join(Venue, Venue.id == Discrepancy.venue_id)
        .where(*conds)
    )
    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (
        await session.execute(
            base.order_by(Discrepancy.kind, Venue.city, Venue.name).limit(limit).offset(offset)
        )
    ).all()
    return DiscrepancyPage(
        total=total,
        items=[
            DiscrepancyOut(
                id=d.id,
                venue_id=d.venue_id,
                venue_name=name,
                city=city_,
                field=d.field,
                kind=d.kind,
                detail=d.detail,
                claim_ids=d.claim_ids,
                status=d.status,
                created_at=d.created_at,
            )
            for d, name, city_ in rows
        ],
    )


class ManualClaimIn(BaseModel):
    venue_id: uuid.UUID
    field: FieldName
    value: dict[str, Any]
    source_url: HttpUrl = Field(description="the page the reviewer looked at")
    note: str | None = Field(default=None, max_length=300)
    reviewer: str = Field(min_length=1, max_length=100)


class ManualClaimOut(BaseModel):
    claim_id: int | None
    reconcile: dict[str, Any]


@router.post("/claims", response_model=ManualClaimOut, status_code=201)
async def record_manual_claim(body: ManualClaimIn, session: Session, _: Reviewer) -> ManualClaimOut:
    """Record a fact a human verified by looking at a public page (e.g. Resy credit eligibility).

    Nothing here fetches the page: the reviewer looked at it in their own browser.
    """
    if await session.get(Venue, body.venue_id) is None:
        raise HTTPException(404, "venue not found")
    now = datetime.now(UTC)
    fingerprint = hashlib.sha256(
        f"{body.reviewer}|{body.source_url}|{now.isoformat()}".encode()
    ).hexdigest()
    source_id, _created = await upsert_source(
        session, kind="manual_check", url=str(body.source_url), content_sha256=fingerprint
    )
    try:
        claim_id = await add_claim(
            session,
            venue_id=body.venue_id,
            field=body.field,
            value=body.value,
            source_id=source_id,
            method=Method.HUMAN,
            observed_at=now,
            confidence=1.0,
            evidence=body.note,
            meta={"reviewer": body.reviewer},
            actor=body.reviewer,
        )
    except (ValidationError, ClaimRejected) as exc:
        raise HTTPException(422, str(exc)) from exc
    await audit(
        session,
        actor=body.reviewer,
        action="manual_claim",
        entity="venue",
        entity_id=str(body.venue_id),
        diff={"field": body.field, "value": body.value, "claim_id": claim_id},
    )
    result = await reconcile_venue(session, body.venue_id, now=now)
    await session.commit()
    return ManualClaimOut(claim_id=claim_id, reconcile=result)


class ResolveIn(BaseModel):
    action: Literal["dismiss", "acknowledge"]
    reviewer: str = Field(min_length=1, max_length=100)
    note: str | None = Field(default=None, max_length=300)


@router.post("/verification/discrepancies/{discrepancy_id}/resolve", response_model=DiscrepancyOut)
async def resolve_discrepancy(
    discrepancy_id: int, body: ResolveIn, session: Session, _: Reviewer
) -> DiscrepancyOut:
    """Close a discrepancy without changing data. To fix data, POST /v1/claims instead:
    the human claim wins resolution and reconcile auto-closes the discrepancy."""
    d = await session.get(Discrepancy, discrepancy_id)
    if d is None:
        raise HTTPException(404, "discrepancy not found")
    if d.status != "open":
        raise HTTPException(409, f"discrepancy is already {d.status}")
    venue = await session.get(Venue, d.venue_id)
    assert venue is not None
    d.status = "dismissed" if body.action == "dismiss" else "resolved"
    d.resolved_at = datetime.now(UTC)
    d.resolved_by = body.reviewer
    await audit(
        session,
        actor=body.reviewer,
        action=f"discrepancy.{body.action}",
        entity="discrepancy",
        entity_id=str(d.id),
        diff={"note": body.note},
    )
    await session.commit()
    return DiscrepancyOut(
        id=d.id,
        venue_id=d.venue_id,
        venue_name=venue.name,
        city=venue.city,
        field=d.field,
        kind=d.kind,
        detail=d.detail,
        claim_ids=d.claim_ids,
        status=d.status,
        created_at=d.created_at,
    )


class VerifyIn(BaseModel):
    venue_id: uuid.UUID


@router.post("/venues/verify", status_code=202)
async def verify_venue(body: VerifyIn, session: Session) -> dict[str, Any]:
    """Queue re-verification. Day 1: re-reconcile. Day 2: also fetch the venue's own website."""
    if await session.get(Venue, body.venue_id) is None:
        raise HTTPException(404, "venue not found")
    job_id = await queue.enqueue(session, "reconcile_venue", {"venue_id": str(body.venue_id)})
    await session.commit()
    return {"job_id": job_id}


class AddVenueIn(BaseModel):
    """A Resy restaurant our discovery missed, entered by someone who has seen its Resy page."""

    name: str = Field(min_length=1, max_length=200)
    resy_url: HttpUrl = Field(description="its resy.com venue page, copied from the browser")
    address: str = Field(min_length=5, max_length=300, description="street address, for the map")
    website: HttpUrl | None = None
    reviewer: str = Field(min_length=1, max_length=100)


class AddVenueOut(BaseModel):
    venue_id: uuid.UUID
    created: bool
    city: str
    geocoded: bool


@router.post("/venues", response_model=AddVenueOut, status_code=201)
async def add_venue(body: AddVenueIn, session: Session, _: Reviewer) -> AddVenueOut:
    """Add a missing Resy restaurant. Resy is never fetched: the URL is only parsed as text.

    The address is geocoded with the US Census geocoder; the city label comes from the
    coordinates, so the region and distance filters treat it like any other venue.
    """
    canon = canonicalize_booking_url(str(body.resy_url), date.today())
    if canon is None or canon.provider is not Provider.RESY or not canon.provider_venue_id:
        raise HTTPException(
            422, "paste the restaurant's resy.com page, e.g. resy.com/cities/…/venues/…"
        )
    now = datetime.now(UTC)
    ext = (
        await session.execute(
            select(VenueExternalId).where(
                VenueExternalId.system == "resy",
                VenueExternalId.external_id == canon.provider_venue_id,
            )
        )
    ).scalar_one_or_none()
    venue = await session.get(Venue, ext.venue_id) if ext else None
    created = venue is None
    if venue is None:
        venue = Venue(
            id=uuid.uuid4(),
            name=body.name.strip(),
            name_key=normalize_name(body.name),
            city="Bay Area",
            country="US",
            time_zone="America/Los_Angeles",
            website=str(body.website) if body.website else None,
            address=body.address.strip(),
        )
        session.add(venue)
        await session.flush()
        session.add(
            VenueExternalId(
                system="resy",
                external_id=canon.provider_venue_id,
                venue_id=venue.id,
                matched_by="manual",
            )
        )
    if venue.lat is None or venue.geocode_source == "city_centroid":
        async with httpx.AsyncClient(timeout=15) as client:
            try:
                point = await CensusGeocoder(client).geocode(venue)
            except httpx.HTTPError:
                point = None
        if point is not None:
            venue.lat, venue.lng, venue.geocode_source = point.lat, point.lng, point.source
            # The address names the city; centroids only break ties when it doesn't
            # (Santana Row is San Jose even though Campbell's centre is closer).
            named = [
                c
                for c, *_ in known_cities()
                if f", {c.lower()}," in f", {venue.address or ''},".lower()
            ]
            venue.city = max(named, key=len) if named else nearest_city(point.lat, point.lng)
    source_id, _created = await upsert_source(
        session,
        kind="manual_check",
        url=canon.url,
        content_sha256=hashlib.sha256(f"{body.reviewer}|{canon.url}|{now}".encode()).hexdigest(),
    )
    for field, value in (
        (FieldName.RESERVATION_PROVIDER, {"provider": "resy"}),
        (
            FieldName.BOOKING_URL,
            {"url": canon.url, "provider": "resy", "provider_venue_id": canon.provider_venue_id},
        ),
    ):
        await add_claim(
            session,
            venue_id=venue.id,
            field=field,
            value=value,
            source_id=source_id,
            method=Method.HUMAN,
            observed_at=now,
            confidence=1.0,
            evidence=f"{body.reviewer} saw it on Resy",
            meta={"reviewer": body.reviewer},
            actor=body.reviewer,
        )
    await audit(
        session,
        actor=body.reviewer,
        action="add_venue" if created else "confirm_venue",
        entity="venue",
        entity_id=str(venue.id),
        diff={"name": venue.name, "resy_url": canon.url, "address": venue.address},
    )
    await reconcile_venue(session, venue.id, now=now)
    await session.commit()
    return AddVenueOut(
        venue_id=venue.id, created=created, city=venue.city, geocoded=venue.lat is not None
    )
