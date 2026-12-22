"""Suggested restaurants. Anyone signed in can suggest one; it is listed once an admin approves.

A suggestion is kept apart from ``venues`` until then, so it can't show up in search, the map or
the counts. Resy is never fetched: the link is only parsed as text, and the admin opens it.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import AdminUser, CurrentUser
from app.domain.city_centroids import known_cities, nearest_city
from app.domain.fields import FieldName, Method, Provider
from app.domain.urls import canonicalize_booking_url
from app.infra.models import User, Venue, VenueExternalId, VenueSubmission
from app.ingest.claims import add_claim, audit, upsert_source
from app.ingest.geocode import CensusGeocoder
from app.ingest.matching import normalize_name
from app.ingest.reconcile_job import reconcile_venue
from app.routes.deps import Session

router = APIRouter(prefix="/submissions", tags=["submissions"])
RESY_PREFIX = "https://resy.com/"


class SubmissionIn(BaseModel):
    """A Resy restaurant our discovery missed, entered by someone who has seen its Resy page."""

    name: str = Field(min_length=1, max_length=200)
    resy_url: HttpUrl = Field(description="its resy.com venue page, copied from the browser")
    address: str = Field(min_length=5, max_length=300, description="street address, for the map")
    website: HttpUrl | None = None


class SubmissionOut(BaseModel):
    id: int
    name: str
    resy_url: str
    address: str
    website: str | None
    status: Literal["open", "approved", "rejected"]
    note: str | None
    submitted_by: str
    created_at: datetime
    venue_id: uuid.UUID | None


class ApprovedOut(SubmissionOut):
    city: str
    geocoded: bool  # False: the address wasn't found, so distance searches won't show it


class RejectIn(BaseModel):
    note: str | None = Field(default=None, max_length=300, description="shown to the submitter")


def _who(user: User) -> str:
    return user.display_name or user.email


def _out(s: VenueSubmission, submitter: User) -> SubmissionOut:
    return SubmissionOut(
        id=s.id,
        name=s.name,
        resy_url=s.resy_url,
        address=s.address,
        website=s.website,
        status=s.status,
        note=s.note,
        submitted_by=_who(submitter),
        created_at=s.created_at,
        venue_id=s.venue_id,
    )


async def _listed(session: AsyncSession, resy_id: str) -> Venue | None:
    q = (
        select(Venue)
        .join(VenueExternalId, VenueExternalId.venue_id == Venue.id)
        .where(VenueExternalId.system == "resy", VenueExternalId.external_id == resy_id)
    )
    return (await session.execute(q)).scalar_one_or_none()


def parse_resy_link(link: str) -> tuple[str, str]:
    """(canonical URL, Resy venue id) of a restaurant's resy.com page, or a 422 saying why not."""
    if not link.startswith(RESY_PREFIX):
        raise HTTPException(422, f"The Resy link must start with {RESY_PREFIX}")
    canon = canonicalize_booking_url(link, date.today())
    if canon is None or canon.provider is not Provider.RESY or not canon.provider_venue_id:
        raise HTTPException(
            422, "paste the restaurant's resy.com page, e.g. https://resy.com/cities/…/venues/…"
        )
    return canon.url, canon.provider_venue_id


@router.post("", status_code=201)
async def suggest(body: SubmissionIn, session: Session, user: CurrentUser) -> SubmissionOut:
    url, resy_id = parse_resy_link(str(body.resy_url))
    s = VenueSubmission(
        submitted_by=user.id,
        name=body.name.strip(),
        resy_url=url,
        resy_id=resy_id,
        address=body.address.strip(),
        website=str(body.website) if body.website else None,
    )
    try:
        async with session.begin():
            listed = await _listed(session, resy_id)
            if listed is not None:
                raise HTTPException(409, f"{listed.name} is already listed, in {listed.city}")
            session.add(s)
            await session.flush()
            await session.refresh(s)
    except IntegrityError as e:  # the one-open-per-restaurant index
        raise HTTPException(409, "This restaurant is already waiting for review") from e
    return _out(s, user)


@router.get("")
async def my_submissions(session: Session, user: CurrentUser) -> list[SubmissionOut]:
    """What you suggested, newest first."""
    q = (
        select(VenueSubmission)
        .where(VenueSubmission.submitted_by == user.id)
        .order_by(VenueSubmission.id.desc())
        .limit(20)
    )
    return [_out(s, user) for s in (await session.execute(q)).scalars()]


@router.get("/queue")
async def review_queue(
    session: Session,
    _: AdminUser,
    status: Annotated[Literal["open", "approved", "rejected"], Query()] = "open",
) -> list[SubmissionOut]:
    """Everyone's suggestions, oldest first (admin only)."""
    q = (
        select(VenueSubmission, User)
        .join(User, User.id == VenueSubmission.submitted_by)
        .where(VenueSubmission.status == status)
        .order_by(VenueSubmission.id)
        .limit(200)
    )
    return [_out(s, u) for s, u in (await session.execute(q)).all()]


async def _pending(session: AsyncSession, submission_id: int) -> tuple[VenueSubmission, User]:
    """Lock it, so two clicks (or two admins) can't both decide."""
    s = await session.get(VenueSubmission, submission_id, with_for_update=True)
    if s is None:
        raise HTTPException(404, "No such suggestion")
    if s.status != "open":
        raise HTTPException(409, f"This suggestion was already {s.status}")
    submitter = await session.get(User, s.submitted_by)
    assert submitter is not None  # foreign key
    return s, submitter


@router.post("/{submission_id}/approve")
async def approve(submission_id: int, session: Session, admin: AdminUser) -> ApprovedOut:
    async with session.begin():
        s, submitter = await _pending(session, submission_id)
        now = datetime.now(UTC)
        venue = await _list_venue(session, s, submitter, admin, now)
        s.status, s.venue_id = "approved", venue.id
        s.reviewed_by, s.reviewed_at = admin.id, now
        out = ApprovedOut(
            **_out(s, submitter).model_dump(), city=venue.city, geocoded=venue.lat is not None
        )
    return out


@router.post("/{submission_id}/reject")
async def reject(
    submission_id: int, body: RejectIn, session: Session, admin: AdminUser
) -> SubmissionOut:
    async with session.begin():
        s, submitter = await _pending(session, submission_id)
        s.status, s.note = "rejected", (body.note or "").strip() or None
        s.reviewed_by, s.reviewed_at = admin.id, datetime.now(UTC)
        await audit(
            session,
            actor=_who(admin),
            action="reject_submission",
            entity="venue_submission",
            entity_id=str(s.id),
            diff={"name": s.name, "resy_url": s.resy_url, "note": s.note},
        )
        out = _out(s, submitter)
    return out


async def _list_venue(
    session: AsyncSession, s: VenueSubmission, submitter: User, admin: User, now: datetime
) -> Venue:
    """Turn an approved suggestion into a venue with its Resy claims.

    The address is geocoded with the US Census geocoder; the city label comes from the address or
    coordinates, so the region and distance filters treat it like any other venue.
    """
    venue = await _listed(session, s.resy_id)  # an import may have found it in the meantime
    created = venue is None
    if venue is None:
        venue = Venue(
            id=uuid.uuid4(),
            name=s.name,
            name_key=normalize_name(s.name),
            city="Bay Area",
            country="US",
            time_zone="America/Los_Angeles",
            website=s.website,
            address=s.address,
        )
        session.add(venue)
        await session.flush()
        session.add(
            VenueExternalId(
                system="resy", external_id=s.resy_id, venue_id=venue.id, matched_by="manual"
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
        url=s.resy_url,
        content_sha256=hashlib.sha256(f"submission|{s.id}|{now}".encode()).hexdigest(),
    )
    for field, value in (
        (FieldName.RESERVATION_PROVIDER, {"provider": "resy"}),
        (
            FieldName.BOOKING_URL,
            {"url": s.resy_url, "provider": "resy", "provider_venue_id": s.resy_id},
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
            evidence=f"suggested by {_who(submitter)}, approved by {_who(admin)}",
            meta={"reviewer": _who(admin), "submission_id": s.id},
            actor=_who(admin),
        )
    await audit(
        session,
        actor=_who(admin),
        action="add_venue" if created else "confirm_venue",
        entity="venue",
        entity_id=str(venue.id),
        diff={"name": venue.name, "resy_url": s.resy_url, "submission_id": s.id},
    )
    await reconcile_venue(session, venue.id, now=now)
    return venue
