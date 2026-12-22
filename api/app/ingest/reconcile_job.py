"""Persist reconciliation for one venue: upsert resolved_fields, open new discrepancies and
auto-close the ones whose underlying problem has gone away."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.reconcile import ClaimView, VenueContext, reconcile
from app.infra.models import Claim, Discrepancy, ResolvedField, Source, Venue

# Discrepancy kinds that reconcile owns (it may open and auto-close them).
# possible_duplicate is owned by matching and only closed by a human.
_RECONCILE_KINDS = ("conflict", "stale", "unverifiable", "invalid", "noncanonical_url")


async def reconcile_venue(
    session: AsyncSession, venue_id: uuid.UUID, now: datetime | None = None
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    venue = await session.get(Venue, venue_id)
    if venue is None:
        return {"skipped": "venue not found"}

    rows = (
        await session.execute(
            select(Claim, Source.kind)
            .join(Source, Source.id == Claim.source_id)
            .where(Claim.venue_id == venue_id)
        )
    ).all()
    claims = [
        ClaimView(
            id=c.id,
            field=c.field,
            value=c.value,
            method=c.method,
            confidence=c.confidence,
            observed_at=c.observed_at,
            source_id=c.source_id,
            source_kind=kind,
            meta=c.meta,
            superseded=c.superseded_by is not None,
        )
        for c, kind in rows
    ]
    resolutions, findings = reconcile(claims, VenueContext(time_zone=venue.time_zone), now)

    for r in resolutions:
        stmt = insert(ResolvedField).values(
            venue_id=venue_id,
            field=r.field,
            claim_id=r.claim_id,
            value=r.value,
            status=r.status,
            resolved_at=now,
        )
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=["venue_id", "field"],
                set_={
                    "claim_id": stmt.excluded.claim_id,
                    "value": stmt.excluded.value,
                    "status": stmt.excluded.status,
                    "resolved_at": stmt.excluded.resolved_at,
                },
            )
        )

    opened = 0
    for f in findings:
        result = await session.execute(
            insert(Discrepancy)
            .values(
                venue_id=venue_id,
                field=f.field,
                kind=f.kind,
                claim_ids=list(f.claim_ids),
                detail=f.detail,
            )
            .on_conflict_do_nothing()
            .returning(Discrepancy.id)
        )
        opened += int(result.scalar_one_or_none() is not None)

    # Auto-close open discrepancies that this run no longer finds.
    still = {(f.field, f.kind) for f in findings}
    open_rows = (
        await session.execute(
            select(Discrepancy.id, Discrepancy.field, Discrepancy.kind).where(
                and_(
                    Discrepancy.venue_id == venue_id,
                    Discrepancy.status == "open",
                    Discrepancy.kind.in_(_RECONCILE_KINDS),
                )
            )
        )
    ).all()
    to_close = [row.id for row in open_rows if (row.field, row.kind) not in still]
    if to_close:
        await session.execute(
            update(Discrepancy)
            .where(Discrepancy.id.in_(to_close))
            .values(status="resolved", resolved_at=now, resolved_by="system:reconcile")
        )

    return {
        "venue_id": str(venue_id),
        "fields": {r.field: r.status for r in resolutions},
        "discrepancies_opened": opened,
        "discrepancies_closed": len(to_close),
    }


async def reconcile_venue_job(session: AsyncSession, payload: dict[str, Any]) -> dict[str, Any]:
    return await reconcile_venue(session, uuid.UUID(payload["venue_id"]))
