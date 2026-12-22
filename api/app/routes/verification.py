"""Review workflow: list discrepancies, record human claims, resolve discrepancies."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, HttpUrl, ValidationError
from sqlalchemy import func, select

from app.auth import AdminUser, CurrentUser, is_admin
from app.domain.fields import ClaimRejected, FieldName, Method
from app.infra import queue
from app.infra.models import Discrepancy, User, Venue
from app.ingest.claims import add_claim, audit, upsert_source
from app.ingest.reconcile_job import reconcile_venue
from app.routes.deps import Session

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
    _: AdminUser,  # the review queue is for admins only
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
    reviewer: str | None = Field(default=None, max_length=100, description="ignored: the account")


# What a signed-in person who isn't an admin may report: whether the Resy credit applied, as they
# saw it on Resy. Everything else (release windows, links, party sizes...) is an admin's call.
OPEN_TO_EVERYONE = {FieldName.RESY_CREDIT}


def who(user: User) -> str:
    return (user.display_name or user.email)[:100]


class ManualClaimOut(BaseModel):
    claim_id: int | None
    reconcile: dict[str, Any]


@router.post("/claims", response_model=ManualClaimOut, status_code=201)
async def record_manual_claim(
    body: ManualClaimIn, session: Session, user: CurrentUser
) -> ManualClaimOut:
    """Record a fact a human verified by looking at a public page (e.g. Resy credit eligibility).

    Nothing here fetches the page: the person looked at it in their own browser. Anyone signed in
    can report Resy credit; other fields need an admin. The claim is credited to the account.
    """
    if body.field not in OPEN_TO_EVERYONE and not is_admin(user):
        raise HTTPException(403, "Only an admin can record this")
    reviewer = who(user)
    if await session.get(Venue, body.venue_id) is None:
        raise HTTPException(404, "venue not found")
    now = datetime.now(UTC)
    fingerprint = hashlib.sha256(
        f"{reviewer}|{body.source_url}|{now.isoformat()}".encode()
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
            meta={"reviewer": reviewer, "user_id": user.id},
            actor=reviewer,
        )
    except (ValidationError, ClaimRejected) as exc:
        raise HTTPException(422, str(exc)) from exc
    await audit(
        session,
        actor=reviewer,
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
    reviewer: str | None = Field(default=None, max_length=100, description="ignored: the account")
    note: str | None = Field(default=None, max_length=300)


@router.post("/verification/discrepancies/{discrepancy_id}/resolve", response_model=DiscrepancyOut)
async def resolve_discrepancy(
    discrepancy_id: int, body: ResolveIn, session: Session, admin: AdminUser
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
    d.resolved_by = who(admin)
    await audit(
        session,
        actor=who(admin),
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
async def verify_venue(body: VerifyIn, session: Session, _: AdminUser) -> dict[str, Any]:
    """Queue re-verification. Day 1: re-reconcile. Day 2: also fetch the venue's own website."""
    if await session.get(Venue, body.venue_id) is None:
        raise HTTPException(404, "venue not found")
    job_id = await queue.enqueue(session, "reconcile_venue", {"venue_id": str(body.venue_id)})
    await session.commit()
    return {"job_id": job_id}
