"""Writing provenance: sources, claims and audit entries."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.fields import FieldName, Method, validate_claim_value
from app.infra.models import AuditLog, Claim, Source


async def upsert_source(
    session: AsyncSession,
    *,
    kind: str,
    url: str,
    content_sha256: str,
    license: str | None = None,
    http_status: int | None = None,
    robots_allowed: bool | None = None,
) -> tuple[uuid.UUID, bool]:
    """Return (source_id, created). The same (kind, url, content hash) is one source forever."""
    stmt = (
        insert(Source)
        .values(
            kind=kind,
            url=url,
            content_sha256=content_sha256,
            license=license,
            http_status=http_status,
            robots_allowed=robots_allowed,
        )
        .on_conflict_do_nothing(constraint="uq_sources_identity")
        .returning(Source.id)
    )
    created_id = (await session.execute(stmt)).scalar_one_or_none()
    if created_id is not None:
        return created_id, True
    existing = (
        await session.execute(
            select(Source.id).where(
                Source.kind == kind, Source.url == url, Source.content_sha256 == content_sha256
            )
        )
    ).scalar_one()
    return existing, False


async def add_claim(
    session: AsyncSession,
    *,
    venue_id: uuid.UUID,
    field: FieldName,
    value: dict[str, Any],
    source_id: uuid.UUID,
    method: Method,
    observed_at: datetime,
    confidence: float = 0.5,
    evidence: str | None = None,
    meta: dict[str, Any] | None = None,
    actor: str = "system",
    source_ref: str = "",
) -> int | None:
    """Validate and insert a claim. Returns its id, or None if this record already said it."""
    clean = validate_claim_value(field, value, method)
    stmt = (
        insert(Claim)
        .values(
            venue_id=venue_id,
            field=str(field),
            value=clean,
            source_id=source_id,
            source_ref=source_ref,
            method=str(method),
            observed_at=observed_at,
            confidence=confidence,
            evidence=evidence[:300] if evidence else None,
            meta=meta or {},
            actor=actor,
        )
        .on_conflict_do_nothing(constraint="uq_claims_venue_field_source_ref")
        .returning(Claim.id)
    )
    claim_id: int | None = (await session.execute(stmt)).scalar_one_or_none()
    return claim_id


_SUPERSEDE_SQL = text(
    """
    UPDATE claims AS old SET superseded_by = new.id
    FROM claims AS new
    JOIN sources AS sn ON sn.id = new.source_id
    JOIN sources AS so ON so.kind = sn.kind AND so.url = sn.url AND so.id <> sn.id
    WHERE new.source_id = :source_id
      AND old.source_id = so.id
      AND old.venue_id = new.venue_id
      AND old.field = new.field
      AND old.superseded_by IS NULL
      AND so.fetched_at < sn.fetched_at
    """
)


async def supersede_older_versions(session: AsyncSession, source_id: uuid.UUID) -> int:
    """A new version of the same source (same kind + url) replaces the old version's claims,
    so a dataset update reads as an update rather than a conflict with itself."""
    result = await session.execute(_SUPERSEDE_SQL, {"source_id": source_id})
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def audit(
    session: AsyncSession,
    *,
    actor: str,
    action: str,
    entity: str,
    entity_id: str,
    diff: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditLog(actor=actor, action=action, entity=entity, entity_id=entity_id, diff=diff or {})
    )
