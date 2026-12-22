"""Resy Credit, crowdsourced and moderated.

Resy shows a badge on restaurants where the Amex Resy Credit works, and we never read Resy. So we
ask people who have just looked. Their answer waits here until an admin has checked it, and only
then changes the mark everyone sees. An admin's own answer counts as checked.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import AdminUser, CurrentUser, is_admin
from app.domain.fields import FieldName, Method
from app.infra.models import CreditReport, ResolvedField, User, Venue
from app.ingest.claims import add_claim, audit, upsert_source
from app.ingest.reconcile_job import reconcile_venue
from app.routes.deps import Session
from app.routes.verification import close_credit_reports, who

router = APIRouter(tags=["credit reports"])


class SeenIn(BaseModel):
    eligible: bool  # was the Resy Credit badge there?


class SeenOut(BaseModel):
    status: Literal["waiting", "recorded"]


@router.post("/venues/{venue_id}/credit-report", status_code=201)
async def report_credit(
    venue_id: uuid.UUID, body: SeenIn, session: Session, user: CurrentUser
) -> SeenOut:
    async with session.begin():
        venue = await session.get(Venue, venue_id)
        if venue is None:
            raise HTTPException(404, "venue not found")
        if is_admin(user):
            await _record(session, venue, body.eligible, user)
            return SeenOut(status="recorded")
        now = datetime.now(UTC)
        report = insert(CreditReport).values(
            venue_id=venue_id, user_id=user.id, eligible=body.eligible, created_at=now
        )
        await session.execute(  # answering again replaces your earlier answer
            report.on_conflict_do_update(
                index_elements=["venue_id", "user_id"],
                index_where=CreditReport.status == "open",
                set_={"eligible": body.eligible, "created_at": now},
            )
        )
        await audit(
            session,
            actor=who(user),
            action="report_credit",
            entity="venue",
            entity_id=str(venue_id),
            diff={"eligible": body.eligible},
        )
    return SeenOut(status="waiting")


class Answer(BaseModel):
    by: str
    eligible: bool
    at: datetime


class CreditReportOut(BaseModel):
    venue_id: uuid.UUID
    venue_name: str
    city: str
    url: str | None  # where to check
    current: str | None  # the mark everyone sees now
    answers: list[Answer]


@router.get("/credit-reports")
async def list_credit_reports(session: Session, _: AdminUser) -> list[CreditReportOut]:
    """Restaurants with answers waiting, longest-waiting first (admin only)."""
    rows = await session.execute(
        select(CreditReport, Venue, User)
        .join(Venue, Venue.id == CreditReport.venue_id)
        .join(User, User.id == CreditReport.user_id)
        .where(CreditReport.status == "open")
        .order_by(CreditReport.created_at, CreditReport.id)
    )
    out: dict[uuid.UUID, CreditReportOut] = {}
    for report, venue, user in rows.all():
        if venue.id not in out:
            mark = await session.get(ResolvedField, (venue.id, FieldName.RESY_CREDIT.value))
            out[venue.id] = CreditReportOut(
                venue_id=venue.id,
                venue_name=venue.name,
                city=venue.city,
                url=await _page(session, venue),
                current=str(mark.value["status"]) if mark else None,
                answers=[],
            )
        out[venue.id].answers.append(
            Answer(by=who(user), eligible=report.eligible, at=report.created_at)
        )
    return list(out.values())


class CheckedIn(BaseModel):
    eligible: bool | None  # what the admin saw; None closes the answers and leaves the mark alone


class CheckedOut(BaseModel):
    status: Literal["recorded", "dismissed"]


@router.post("/credit-reports/{venue_id}/resolve")
async def resolve_credit_reports(
    venue_id: uuid.UUID, body: CheckedIn, session: Session, admin: AdminUser
) -> CheckedOut:
    async with session.begin():
        venue = await session.get(Venue, venue_id)
        waiting = await session.scalar(
            select(func.count())
            .select_from(CreditReport)
            .where(CreditReport.venue_id == venue_id, CreditReport.status == "open")
        )
        if venue is None or not waiting:
            raise HTTPException(409, "Nothing is waiting for this restaurant")
        if body.eligible is not None:
            await _record(session, venue, body.eligible, admin)
            return CheckedOut(status="recorded")
        await close_credit_reports(session, venue_id, None, admin, datetime.now(UTC))
        await audit(
            session,
            actor=who(admin),
            action="credit_reports.dismiss",
            entity="venue",
            entity_id=str(venue_id),
            diff={},
        )
    return CheckedOut(status="dismissed")


async def _page(session: AsyncSession, venue: Venue) -> str | None:
    link = await session.get(ResolvedField, (venue.id, FieldName.BOOKING_URL.value))
    return str(link.value["url"]) if link else venue.website


async def _record(session: AsyncSession, venue: Venue, eligible: bool, admin: User) -> None:
    """Set the mark everyone sees, as checked by ``admin``, and close what was waiting."""
    page = await _page(session, venue)
    if page is None:
        raise HTTPException(409, "There's no booking page here to check")
    now, actor = datetime.now(UTC), who(admin)
    source_id, _created = await upsert_source(
        session,
        kind="manual_check",
        url=page,
        content_sha256=hashlib.sha256(f"credit|{actor}|{page}|{now}".encode()).hexdigest(),
    )
    value = {"status": "eligible" if eligible else "not_eligible"}
    claim_id = await add_claim(
        session,
        venue_id=venue.id,
        field=FieldName.RESY_CREDIT,
        value=value,
        source_id=source_id,
        method=Method.HUMAN,
        observed_at=now,
        confidence=1.0,
        evidence="looked for the Resy Credit badge on the booking page",
        meta={"reviewer": actor, "user_id": admin.id},
        actor=actor,
    )
    await close_credit_reports(session, venue.id, eligible, admin, now)
    await audit(
        session,
        actor=actor,
        action="credit_checked",
        entity="venue",
        entity_id=str(venue.id),
        diff={**value, "claim_id": claim_id},
    )
    await reconcile_venue(session, venue.id, now=now)
