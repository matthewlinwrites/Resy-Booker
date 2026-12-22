"""Import Pearl's release-window CSV as claims.

Idempotent: the CSV version is one Source (keyed by content hash), each row yields at most one
claim per field for that source, and venues are matched before they are created. Re-running the
same file changes nothing; a new version of the file adds new claims alongside the old ones and
the reconciler decides what is current.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from dataclasses import dataclass
from dataclasses import field as dc_field
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.fields import FieldName, Method, RollingRule, UnknownRule
from app.domain.regions import ALL, Region, city_in_regions, get_regions
from app.domain.schedule import parse_schedule
from app.domain.urls import canonicalize_booking_url, is_editorial_url, is_platform_host
from app.infra import queue
from app.infra.models import Discrepancy, Venue, VenueExternalId
from app.ingest.claims import add_claim, audit, supersede_older_versions, upsert_source
from app.ingest.matching import Candidate, Decision, best_match, normalize_name
from app.ingest.pearl_csv import PEARL_CSV_URL, PEARL_LICENSE, PearlRow, parse_rows
from app.settings import settings

log = structlog.get_logger()


@dataclass
class PlannedClaim:
    field: FieldName
    value: dict[str, Any]
    evidence: str
    meta: dict[str, Any] = dc_field(default_factory=dict)
    confidence: float = 0.7


def plan_claims(row: PearlRow, line_no: int, today: date) -> list[PlannedClaim]:
    """Pure: which claims does one CSV row support?"""
    base_meta: dict[str, Any] = {
        "line": line_no,
        "review_status": row.review_status,
        "public_source_audit": row.public_source_audit,
        "verification_status": row.verification_status,
        "source_url": row.source_url,
    }
    evidence = f"Pearl CSV line {line_no}: {row.venue}, {row.city}"
    planned: list[PlannedClaim] = []

    if row.platform:
        planned.append(
            PlannedClaim(
                FieldName.RESERVATION_PROVIDER,
                {"provider": row.platform},
                evidence,
                dict(base_meta),
            )
        )

    if row.source_url:
        canonical = canonicalize_booking_url(row.source_url, today)
        if canonical is not None:
            planned.append(
                PlannedClaim(
                    FieldName.BOOKING_URL,
                    {
                        "url": canonical.url,
                        "provider": canonical.provider,
                        "provider_venue_id": canonical.provider_venue_id,
                    },
                    evidence,
                    {
                        **base_meta,
                        "original_url": row.source_url,
                        "url_issues": [vars(i) for i in canonical.issues],
                    },
                )
            )
        elif is_editorial_url(row.source_url):
            base_meta["editorial_source"] = True

    if row.schedule:
        rule = parse_schedule(row.schedule, row.release_time_local)
    elif row.days_ahead is not None:
        rule = RollingRule(days_ahead=row.days_ahead, time_local=row.release_time_local)
    else:
        rule = UnknownRule(note="source gives no release window")
    planned.append(
        PlannedClaim(
            FieldName.RELEASE_RULE,
            rule.model_dump(mode="json"),
            evidence,
            {**base_meta, "raw_schedule": row.schedule},
            # Pearl's review_status describes the release window, so only this claim carries it.
            confidence=row.confidence,
        )
    )
    return planned


def _observed_at(row: PearlRow) -> datetime:
    day = row.verified_on or row.last_reviewed
    if day is None:
        return datetime.now(UTC)
    return datetime.combine(day, time(0), tzinfo=UTC)


async def _find_by_external_id(
    session: AsyncSession, system: str, external_id: str
) -> Venue | None:
    stmt = (
        select(Venue)
        .join(VenueExternalId, VenueExternalId.venue_id == Venue.id)
        .where(VenueExternalId.system == system, VenueExternalId.external_id == external_id)
    )
    venue: Venue | None = (await session.execute(stmt)).scalar_one_or_none()
    return venue


async def _match_or_create(
    session: AsyncSession,
    row: PearlRow,
    candidates: list[Candidate[uuid.UUID]],
    venues_by_id: dict[uuid.UUID, Venue],
    planned: list[PlannedClaim],
    stats: dict[str, int],
) -> Venue:
    # 1. Exact: an external booking id we have already linked to a venue.
    booking = next((p for p in planned if p.field is FieldName.BOOKING_URL), None)
    if booking and booking.value.get("provider_venue_id"):
        found = await _find_by_external_id(
            session, booking.value["provider"], booking.value["provider_venue_id"]
        )
        if found is not None:
            stats["matched_exact"] += 1
            return found

    # 2. Fuzzy name match within the city.
    result = best_match(row.venue, row.city, candidates)
    if result.decision is Decision.AUTO and result.candidate is not None:
        stats["matched_fuzzy"] += 1
        venue = venues_by_id[result.candidate.ref]
        venue.time_zone = venue.time_zone or row.time_zone
        venue.country = venue.country or row.country
        return venue

    # 3. New venue (flagged for review when it looks like a near-duplicate).
    venue = Venue(
        id=uuid.uuid4(),
        name=row.venue,
        name_key=normalize_name(row.venue),
        city=row.city,
        country=row.country,
        time_zone=row.time_zone,
    )
    session.add(venue)
    await session.flush()
    venues_by_id[venue.id] = venue
    candidates.append(Candidate(venue.id, venue.name, venue.city))
    stats["venues_created"] += 1

    if result.decision is Decision.REVIEW and result.candidate is not None:
        stats["possible_duplicates"] += 1
        other = venues_by_id[result.candidate.ref]
        await session.execute(
            insert(Discrepancy)
            .values(
                venue_id=venue.id,
                field="identity",
                kind="possible_duplicate",
                claim_ids=[],
                detail=(
                    f"'{venue.name}' may be the same venue as '{other.name}' ({other.id}), "
                    f"name score {result.score:.0f}"
                ),
            )
            .on_conflict_do_nothing()
        )
    return venue


async def import_csv(
    session: AsyncSession,
    content: bytes,
    *,
    source_url: str = PEARL_CSV_URL,
    today: date | None = None,
    actor: str = "system",
    regions: list[Region] | None = None,
) -> dict[str, Any]:
    """Import Pearl's CSV. With regions, rows outside all of them are skipped (and counted)."""
    today = today or datetime.now(UTC).date()
    sha = hashlib.sha256(content).hexdigest()
    source_id, source_created = await upsert_source(
        session, kind="pearl_csv", url=source_url, content_sha256=sha, license=PEARL_LICENSE
    )
    rows, errors = parse_rows(content)
    in_region = [(n, r) for n, r in rows if city_in_regions(r.city, r.time_zone, regions)]
    skipped_outside_region = len(rows) - len(in_region)
    rows = in_region

    venues = list((await session.execute(select(Venue))).scalars())
    venues_by_id = {v.id: v for v in venues}
    candidates = [Candidate(v.id, v.name, v.city) for v in venues]

    stats: dict[str, int] = {
        "rows": len(rows),
        "rows_outside_region": skipped_outside_region,
        "row_errors": len(errors),
        "venues_created": 0,
        "matched_exact": 0,
        "matched_fuzzy": 0,
        "possible_duplicates": 0,
        "claims_created": 0,
        "claims_existing": 0,
        "reconcile_jobs": 0,
    }
    touched: set[uuid.UUID] = set()

    for line_no, row in rows:
        planned = plan_claims(row, line_no, today)
        venue = await _match_or_create(session, row, candidates, venues_by_id, planned, stats)
        touched.add(venue.id)

        if row.source_url and not is_platform_host(row.source_url) and not venue.website:
            venue.website = row.source_url

        for claim in planned:
            claim_id = await add_claim(
                session,
                venue_id=venue.id,
                field=claim.field,
                value=claim.value,
                source_id=source_id,
                method=Method.IMPORT,
                observed_at=_observed_at(row),
                confidence=claim.confidence,
                evidence=claim.evidence,
                meta=claim.meta,
                actor=actor,
                source_ref=f"line:{line_no}",
            )
            stats["claims_created" if claim_id else "claims_existing"] += 1

            if claim.field is FieldName.BOOKING_URL and claim.value.get("provider_venue_id"):
                await session.execute(
                    insert(VenueExternalId)
                    .values(
                        system=claim.value["provider"],
                        external_id=claim.value["provider_venue_id"],
                        venue_id=venue.id,
                        match_score=100.0,
                        matched_by="exact",
                    )
                    .on_conflict_do_nothing()
                )

    stats["claims_superseded"] = await supersede_older_versions(session, source_id)

    for venue_id in touched:
        job_id = await queue.enqueue(
            session,
            "reconcile_venue",
            {"venue_id": str(venue_id)},
            dedupe_key=f"reconcile:{venue_id}:{sha[:16]}",
        )
        stats["reconcile_jobs"] += int(job_id is not None)

    await audit(
        session,
        actor=actor,
        action="import_csv",
        entity="source",
        entity_id=str(source_id),
        diff={
            "sha256": sha,
            "source_created": source_created,
            "regions": [r.key for r in regions] if regions else [ALL],
            **stats,
            "errors": errors[:20],
        },
    )
    log.info("import_csv.done", source_id=str(source_id), **stats)
    return {
        "source_id": str(source_id),
        "sha256": sha,
        "regions": [r.key for r in regions] if regions else [ALL],
        **stats,
        "errors": errors[:20],
    }


async def import_csv_job(session: AsyncSession, payload: dict[str, Any]) -> dict[str, Any]:
    content = await asyncio.to_thread(Path(payload["path"]).read_bytes)
    regions = get_regions(payload.get("region", settings.region))
    return await import_csv(
        session, content, source_url=payload.get("source_url", PEARL_CSV_URL), regions=regions
    )
