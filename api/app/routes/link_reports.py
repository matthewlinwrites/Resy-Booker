"""Broken booking links. Anyone signed in can flag one; an admin fixes it or says it works.

An open report is a discrepancy of kind ``broken_link`` on the venue's booking_url: one per venue,
with a line for each thing people said. While it's open, the UI warns everyone about the link.
We never open the link ourselves.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import AdminUser, CurrentUser
from app.domain.fields import FieldName, Method
from app.infra.models import Discrepancy, ResolvedField, Venue, VenueExternalId
from app.ingest.claims import add_claim, audit, upsert_source
from app.ingest.reconcile_job import reconcile_venue
from app.routes.deps import Session
from app.routes.submissions import parse_resy_link
from app.routes.verification import BROKEN_LINK, close_link_reports, who

router = APIRouter(tags=["link reports"])

REASONS = {
    "not_loading": "the page doesn't load",
    "wrong_restaurant": "it opens a different restaurant",
    "not_on_resy": "the restaurant isn't on Resy any more",
}
MAX_DETAIL = 2000


class ReportIn(BaseModel):
    reason: Literal["not_loading", "wrong_restaurant", "not_on_resy"]


class ReportedOut(BaseModel):
    status: Literal["reported"] = "reported"


class LinkReportOut(BaseModel):
    id: int
    venue_id: uuid.UUID
    venue_name: str
    city: str
    website: str | None
    url: str | None  # the link as it is now
    reports: list[str]  # "Claire: the page doesn't load"
    created_at: datetime


async def _booking_url(session: AsyncSession, venue_id: uuid.UUID) -> ResolvedField | None:
    return await session.get(ResolvedField, (venue_id, FieldName.BOOKING_URL.value))


@router.post("/venues/{venue_id}/link-report", status_code=201)
async def report_link(
    venue_id: uuid.UUID, body: ReportIn, session: Session, user: CurrentUser
) -> ReportedOut:
    line = f"{who(user)}: {REASONS[body.reason]}"
    async with session.begin():
        if await session.get(Venue, venue_id) is None:
            raise HTTPException(404, "venue not found")
        link = await _booking_url(session, venue_id)
        if link is None:
            raise HTTPException(409, "There's no booking link here to report")
        added = await session.execute(
            insert(Discrepancy)
            .values(
                venue_id=venue_id,
                field=FieldName.BOOKING_URL.value,
                kind=BROKEN_LINK,
                claim_ids=[link.claim_id],
                detail=line,
            )
            .on_conflict_do_nothing()
            .returning(Discrepancy.id)
        )
        if added.scalar_one_or_none() is None:  # already flagged: add what this person saw
            q = (
                select(Discrepancy)
                .where(
                    Discrepancy.venue_id == venue_id,
                    Discrepancy.kind == BROKEN_LINK,
                    Discrepancy.status == "open",
                )
                .with_for_update()
            )
            d = (await session.execute(q)).scalar_one_or_none()
            if d is not None and line not in d.detail.split("\n"):
                d.detail = f"{d.detail}\n{line}"[:MAX_DETAIL]
        await audit(
            session,
            actor=who(user),
            action="report_link",
            entity="venue",
            entity_id=str(venue_id),
            diff={"reason": body.reason, "url": link.value.get("url")},
        )
    return ReportedOut()


@router.get("/link-reports")
async def list_link_reports(session: Session, _: AdminUser) -> list[LinkReportOut]:
    """Open reports, oldest first (admin only)."""
    rows = await session.execute(
        select(Discrepancy, Venue, ResolvedField)
        .join(Venue, Venue.id == Discrepancy.venue_id)
        .outerjoin(
            ResolvedField,
            (ResolvedField.venue_id == Venue.id)
            & (ResolvedField.field == FieldName.BOOKING_URL.value),
        )
        .where(Discrepancy.kind == BROKEN_LINK, Discrepancy.status == "open")
        .order_by(Discrepancy.id)
    )
    return [
        LinkReportOut(
            id=d.id,
            venue_id=v.id,
            venue_name=v.name,
            city=v.city,
            website=v.website,
            url=str(link.value["url"]) if link else None,
            reports=d.detail.split("\n"),
            created_at=d.created_at,
        )
        for d, v, link in rows.all()
    ]


class NewLink(BaseModel):
    action: Literal["new_link"]
    resy_url: HttpUrl


class LinkWorks(BaseModel):
    action: Literal["works"]  # the admin opened it and it's fine


class NotOnResy(BaseModel):
    action: Literal["not_on_resy"]  # takes the restaurant out of search


Decision = Annotated[NewLink | LinkWorks | NotOnResy, Field(discriminator="action")]


class DecidedOut(BaseModel):
    status: Literal["fixed", "dismissed"]


@router.post("/link-reports/{report_id}/resolve")
async def resolve_link_report(
    report_id: int, body: Decision, session: Session, admin: AdminUser
) -> DecidedOut:
    now = datetime.now(UTC)
    async with session.begin():
        d = await session.get(Discrepancy, report_id, with_for_update=True)
        if d is None or d.kind != BROKEN_LINK:
            raise HTTPException(404, "No such report")
        if d.status != "open":
            raise HTTPException(409, "This report was already dealt with")
        venue_id = d.venue_id
        old = await _booking_url(session, venue_id)
        old_url = str(old.value["url"]) if old else None
        if isinstance(body, LinkWorks):
            d.status, d.resolved_at, d.resolved_by = "dismissed", now, who(admin)
        elif isinstance(body, NewLink):
            url, resy_id = parse_resy_link(str(body.resy_url))
            if url == old_url:
                raise HTTPException(422, "That's the link people reported. Paste the new one.")
            await _own_resy_id(session, venue_id, resy_id)
            value = {"url": url, "provider": "resy", "provider_venue_id": resy_id}
            await _record(session, venue_id, FieldName.BOOKING_URL, value, url, who(admin), now)
        else:
            value = {"provider": "none"}
            page = old_url or "https://resy.com/"
            await _record(
                session, venue_id, FieldName.RESERVATION_PROVIDER, value, page, who(admin), now
            )
        await audit(
            session,
            actor=who(admin),
            action=f"link_report.{body.action}",
            entity="venue",
            entity_id=str(venue_id),
            diff={"old_url": old_url, **body.model_dump(mode="json", exclude={"action"})},
        )
    return DecidedOut(status="dismissed" if isinstance(body, LinkWorks) else "fixed")


async def _own_resy_id(session: AsyncSession, venue_id: uuid.UUID, resy_id: str) -> None:
    """Link the new Resy page to this venue, unless it belongs to another one."""
    await session.execute(
        insert(VenueExternalId)
        .values(system="resy", external_id=resy_id, venue_id=venue_id, matched_by="human")
        .on_conflict_do_nothing()
    )
    q = (
        select(Venue)
        .join(VenueExternalId, VenueExternalId.venue_id == Venue.id)
        .where(VenueExternalId.system == "resy", VenueExternalId.external_id == resy_id)
    )
    owner = (await session.execute(q)).scalar_one()
    if owner.id != venue_id:
        raise HTTPException(409, f"That's the Resy page for {owner.name} in {owner.city}")


async def _record(
    session: AsyncSession,
    venue_id: uuid.UUID,
    field: FieldName,
    value: dict[str, str],
    page: str,
    actor: str,
    now: datetime,
) -> None:
    source_id, _created = await upsert_source(
        session,
        kind="manual_check",
        url=page,
        content_sha256=hashlib.sha256(f"link-report|{actor}|{page}|{now}".encode()).hexdigest(),
    )
    claim_id = await add_claim(
        session,
        venue_id=venue_id,
        field=field,
        value=value,
        source_id=source_id,
        method=Method.HUMAN,
        observed_at=now,
        confidence=1.0,
        evidence="checked after someone reported the link",
        meta={"reviewer": actor},
        actor=actor,
    )
    await close_link_reports(session, venue_id, actor, claim_id, now)
    await reconcile_venue(session, venue_id, now=now)
